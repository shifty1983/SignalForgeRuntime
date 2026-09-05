from __future__ import annotations

from dataclasses import asdict, dataclass
from math import erf, exp, isfinite, log, sqrt
from typing import Any

ENGINE_ID = "signalforge_market_anchored_option_repricing_v100"
ENGINE_VERSION = "1.0.0"


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + erf(x / sqrt(2.0)))


def intrinsic_value(*, right: str, spot: float, strike: float) -> float:
    r = str(right).strip().lower()
    if r == "call":
        return max(spot - strike, 0.0)
    if r == "put":
        return max(strike - spot, 0.0)
    raise ValueError(f"unsupported option right: {right!r}")


def black_scholes_merton_price(
    *,
    right: str,
    spot: float,
    strike: float,
    time_years: float,
    volatility: float,
    risk_free_rate: float = 0.0,
    dividend_yield: float = 0.0,
) -> float:
    """
    European BSM theoretical value.

    This is the deterministic change kernel used by the market-anchored
    repricer. It is NOT asserted to be the observable market price of an
    American equity/ETF option.
    """
    vals = (
        spot, strike, time_years, volatility,
        risk_free_rate, dividend_yield,
    )
    if not all(isfinite(float(x)) for x in vals):
        raise ValueError("all pricing inputs must be finite")
    if spot <= 0 or strike <= 0:
        raise ValueError("spot and strike must be positive")

    r = str(right).strip().lower()
    if r not in {"call", "put"}:
        raise ValueError(f"unsupported option right: {right!r}")

    t = max(float(time_years), 0.0)
    sigma = max(float(volatility), 0.0)

    if t <= 0.0 or sigma <= 0.0:
        return intrinsic_value(right=r, spot=float(spot), strike=float(strike))

    s = float(spot)
    k = float(strike)
    rf = float(risk_free_rate)
    q = float(dividend_yield)

    denom = sigma * sqrt(t)
    d1 = (
        log(s / k) + (rf - q + 0.5 * sigma * sigma) * t
    ) / denom
    d2 = d1 - denom

    if r == "call":
        value = (
            s * exp(-q * t) * _norm_cdf(d1)
            - k * exp(-rf * t) * _norm_cdf(d2)
        )
    else:
        value = (
            k * exp(-rf * t) * _norm_cdf(-d2)
            - s * exp(-q * t) * _norm_cdf(-d1)
        )

    return max(float(value), 0.0)


@dataclass(frozen=True)
class RepricingInput:
    contract_id: str
    right: str
    strike: float

    current_spot: float
    current_dte: float
    current_iv: float
    current_market_mark: float

    valuation_days_forward: float
    scenario_spot: float
    scenario_iv: float

    risk_free_rate: float = 0.0
    dividend_yield: float = 0.0


@dataclass(frozen=True)
class RepricingResult:
    engine_id: str
    engine_version: str
    contract_id: str
    status: str

    right: str
    strike: float
    valuation_days_forward: float
    remaining_dte: float

    current_market_mark: float
    current_model_value: float | None
    market_anchor_residual: float | None

    scenario_spot: float
    scenario_iv: float
    scenario_model_value: float | None
    scenario_intrinsic_value: float | None
    scenario_market_anchored_mark: float | None

    settlement_required: bool
    notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def market_anchored_reprice(inp: RepricingInput) -> RepricingResult:
    """
    Market-anchored deterministic mark-to-market repricing.

    Baseline:
        current_model = BSM(current observed inputs)
        residual      = current_market_mark - current_model

    Scenario:
        scenario_model = BSM(scenario inputs at remaining DTE)
        scenario_mark  = max(
            scenario_intrinsic,
            scenario_model + residual,
            0
        )

    Therefore the zero-horizon/current-input baseline reproduces the
    current observed market mark exactly (subject only to intrinsic floor).

    If valuation time is AFTER expiration, no mark is fabricated; the caller
    must settle that leg at its own expiration under the scenario path.
    """
    right = str(inp.right).strip().lower()
    if right not in {"call", "put"}:
        raise ValueError(f"unsupported option right: {inp.right!r}")

    required = (
        inp.strike,
        inp.current_spot,
        inp.current_dte,
        inp.current_iv,
        inp.current_market_mark,
        inp.valuation_days_forward,
        inp.scenario_spot,
        inp.scenario_iv,
        inp.risk_free_rate,
        inp.dividend_yield,
    )
    if not all(isfinite(float(x)) for x in required):
        raise ValueError("repricing inputs must be finite")
    if inp.strike <= 0 or inp.current_spot <= 0 or inp.scenario_spot <= 0:
        raise ValueError("spot and strike inputs must be positive")
    if inp.current_dte < 0:
        raise ValueError("current_dte must be nonnegative")
    if inp.valuation_days_forward < 0:
        raise ValueError("valuation_days_forward must be nonnegative")
    if inp.current_iv < 0 or inp.scenario_iv < 0:
        raise ValueError("volatility inputs must be nonnegative")
    if inp.current_market_mark < 0:
        raise ValueError("current market mark must be nonnegative")

    remaining = float(inp.current_dte) - float(inp.valuation_days_forward)

    if remaining < 0.0:
        return RepricingResult(
            engine_id=ENGINE_ID,
            engine_version=ENGINE_VERSION,
            contract_id=inp.contract_id,
            status="expired_before_valuation_time",
            right=right,
            strike=float(inp.strike),
            valuation_days_forward=float(inp.valuation_days_forward),
            remaining_dte=remaining,
            current_market_mark=float(inp.current_market_mark),
            current_model_value=None,
            market_anchor_residual=None,
            scenario_spot=float(inp.scenario_spot),
            scenario_iv=float(inp.scenario_iv),
            scenario_model_value=None,
            scenario_intrinsic_value=None,
            scenario_market_anchored_mark=None,
            settlement_required=True,
            notes=(
                "valuation time occurs after contract expiration",
                "settle leg at its own expiration under the scenario path",
            ),
        )

    current_model = black_scholes_merton_price(
        right=right,
        spot=float(inp.current_spot),
        strike=float(inp.strike),
        time_years=float(inp.current_dte) / 365.0,
        volatility=float(inp.current_iv),
        risk_free_rate=float(inp.risk_free_rate),
        dividend_yield=float(inp.dividend_yield),
    )
    residual = float(inp.current_market_mark) - current_model

    scenario_model = black_scholes_merton_price(
        right=right,
        spot=float(inp.scenario_spot),
        strike=float(inp.strike),
        time_years=max(remaining, 0.0) / 365.0,
        volatility=float(inp.scenario_iv),
        risk_free_rate=float(inp.risk_free_rate),
        dividend_yield=float(inp.dividend_yield),
    )
    scenario_intrinsic = intrinsic_value(
        right=right,
        spot=float(inp.scenario_spot),
        strike=float(inp.strike),
    )
    anchored = max(
        0.0,
        scenario_intrinsic,
        scenario_model + residual,
    )

    notes = [
        "current market mark is the anchor",
        "BSM is used as a deterministic change kernel, not asserted market truth",
    ]
    if remaining == 0:
        notes.append("valuation occurs at expiration; intrinsic floor applies")

    return RepricingResult(
        engine_id=ENGINE_ID,
        engine_version=ENGINE_VERSION,
        contract_id=inp.contract_id,
        status="repriced",
        right=right,
        strike=float(inp.strike),
        valuation_days_forward=float(inp.valuation_days_forward),
        remaining_dte=remaining,
        current_market_mark=float(inp.current_market_mark),
        current_model_value=current_model,
        market_anchor_residual=residual,
        scenario_spot=float(inp.scenario_spot),
        scenario_iv=float(inp.scenario_iv),
        scenario_model_value=scenario_model,
        scenario_intrinsic_value=scenario_intrinsic,
        scenario_market_anchored_mark=anchored,
        settlement_required=False,
        notes=tuple(notes),
    )
