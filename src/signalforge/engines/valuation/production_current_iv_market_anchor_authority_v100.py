from __future__ import annotations

"""Production current-IV market-anchor authority.

For a finite observed current option row:

- positive vendor IV:
    preserve it unchanged.

- zero/nonpositive vendor IV with mark above the zero-vol model value:
    recover the unique positive current IV that reproduces the observed mark
    under the accepted BSM model.

- zero/nonpositive vendor IV with mark on the zero-vol model boundary:
    use current_iv = 0 exactly.

- zero/nonpositive vendor IV with mark below the zero-vol model value:
    use current_iv = 0 exactly and preserve the observed-market/model
    difference as a negative market-anchor residual.

The observed market mark is never modified. No epsilon floor, positive floor,
IV cap, or mark clamp is introduced.
"""

from dataclasses import dataclass
import math

from signalforge.engines.valuation.market_anchored_option_repricing_v100 import (
    black_scholes_merton_price,
)


AUTHORITY_VERSION = "1.0.0"

MODE_VENDOR_POSITIVE = "VENDOR_POSITIVE_IV"
MODE_RECOVERED_POSITIVE = "RECOVERED_POSITIVE_IV_FROM_OBSERVED_MARK"
MODE_ZERO_EXACT = "ZERO_CURRENT_IV_EXACT_MODEL_BOUNDARY"
MODE_ZERO_NEGATIVE_RESIDUAL = "ZERO_CURRENT_IV_NEGATIVE_MARKET_ANCHOR_RESIDUAL"

BOUND_TOL = 1e-10
ROOT_PRICE_TOL = 1e-8
ROOT_HIGH_INITIAL = 1.0
ROOT_HIGH_MAX = 20.0
ROOT_BISECTION_ITERS = 160


@dataclass(frozen=True)
class CurrentIVMarketAnchorInput:
    contract_id: str
    right: str
    strike: float
    current_spot: float
    current_dte_days: float
    raw_vendor_iv: float
    current_market_mark: float
    risk_free_rate: float = 0.0
    dividend_yield: float = 0.0


@dataclass(frozen=True)
class CurrentIVMarketAnchorResult:
    contract_id: str
    right: str
    strike: float
    current_spot: float
    current_dte_days: float
    raw_vendor_iv: float
    current_market_mark: float

    current_iv_used: float
    authority_mode: str

    current_model_value: float
    market_anchor_residual: float
    anchor_identity_error: float

    zero_vol_model_value: float
    zero_vol_mark_difference: float

    root_recovery_applied: bool
    zero_boundary_applied: bool


def _finite(name: str, value: object) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite real number")
    try:
        out = float(value)
    except Exception as exc:
        raise ValueError(f"{name} must be a finite real number") from exc
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def _right(value: object) -> str:
    text = str(value).strip().lower()
    if text in {"call", "c"}:
        return "call"
    if text in {"put", "p"}:
        return "put"
    raise ValueError(f"unsupported option right: {value!r}")


def _price(
    *,
    right: str,
    spot: float,
    strike: float,
    dte_days: float,
    iv: float,
    risk_free_rate: float,
    dividend_yield: float,
) -> float:
    value = black_scholes_merton_price(
        right=right,
        spot=spot,
        strike=strike,
        time_years=dte_days / 365.0,
        volatility=iv,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
    )
    value = _finite("model_price", value)
    if value < 0.0:
        raise ValueError("model price must be nonnegative")
    return value


def _recover_positive_iv(
    *,
    right: str,
    spot: float,
    strike: float,
    dte_days: float,
    market_mark: float,
    risk_free_rate: float,
    dividend_yield: float,
) -> float:
    lo = 0.0
    lo_price = _price(
        right=right,
        spot=spot,
        strike=strike,
        dte_days=dte_days,
        iv=lo,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
    )
    if market_mark <= lo_price + BOUND_TOL:
        raise ValueError(
            "positive-IV inversion requested without mark above zero-vol value"
        )

    hi = ROOT_HIGH_INITIAL
    hi_price = _price(
        right=right,
        spot=spot,
        strike=strike,
        dte_days=dte_days,
        iv=hi,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
    )

    while hi_price < market_mark and hi < ROOT_HIGH_MAX:
        hi *= 2.0
        hi_price = _price(
            right=right,
            spot=spot,
            strike=strike,
            dte_days=dte_days,
            iv=hi,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
        )

    if hi_price < market_mark - ROOT_PRICE_TOL:
        raise ValueError(
            "observed market mark cannot be bracketed by an admissible "
            "nonnegative BSM volatility"
        )

    for _ in range(ROOT_BISECTION_ITERS):
        mid = 0.5 * (lo + hi)
        mid_price = _price(
            right=right,
            spot=spot,
            strike=strike,
            dte_days=dte_days,
            iv=mid,
            risk_free_rate=risk_free_rate,
            dividend_yield=dividend_yield,
        )
        if mid_price < market_mark:
            lo = mid
        else:
            hi = mid

    iv = 0.5 * (lo + hi)
    reconstructed = _price(
        right=right,
        spot=spot,
        strike=strike,
        dte_days=dte_days,
        iv=iv,
        risk_free_rate=risk_free_rate,
        dividend_yield=dividend_yield,
    )
    if not math.isclose(
        reconstructed,
        market_mark,
        rel_tol=1e-10,
        abs_tol=ROOT_PRICE_TOL,
    ):
        raise ValueError(
            "recovered current IV does not reproduce observed market mark"
        )
    return iv


def resolve_current_iv_market_anchor(
    request: CurrentIVMarketAnchorInput,
) -> CurrentIVMarketAnchorResult:
    contract_id = str(request.contract_id)
    right = _right(request.right)
    strike = _finite("strike", request.strike)
    spot = _finite("current_spot", request.current_spot)
    dte = _finite("current_dte_days", request.current_dte_days)
    raw_iv = _finite("raw_vendor_iv", request.raw_vendor_iv)
    mark = _finite("current_market_mark", request.current_market_mark)
    rate = _finite("risk_free_rate", request.risk_free_rate)
    dividend = _finite("dividend_yield", request.dividend_yield)

    if strike <= 0.0:
        raise ValueError("strike must be positive")
    if spot <= 0.0:
        raise ValueError("current_spot must be positive")
    if dte <= 0.0:
        raise ValueError("current_dte_days must be positive")
    if mark < 0.0:
        raise ValueError("current_market_mark must be nonnegative")

    zero_model = _price(
        right=right,
        spot=spot,
        strike=strike,
        dte_days=dte,
        iv=0.0,
        risk_free_rate=rate,
        dividend_yield=dividend,
    )

    if raw_iv > 0.0:
        current_iv = raw_iv
        mode = MODE_VENDOR_POSITIVE
        root_recovery = False
        zero_boundary = False
    else:
        mark_diff = mark - zero_model
        if mark_diff > BOUND_TOL:
            current_iv = _recover_positive_iv(
                right=right,
                spot=spot,
                strike=strike,
                dte_days=dte,
                market_mark=mark,
                risk_free_rate=rate,
                dividend_yield=dividend,
            )
            mode = MODE_RECOVERED_POSITIVE
            root_recovery = True
            zero_boundary = False
        elif abs(mark_diff) <= BOUND_TOL:
            current_iv = 0.0
            mode = MODE_ZERO_EXACT
            root_recovery = False
            zero_boundary = True
        else:
            current_iv = 0.0
            mode = MODE_ZERO_NEGATIVE_RESIDUAL
            root_recovery = False
            zero_boundary = True

    model_value = _price(
        right=right,
        spot=spot,
        strike=strike,
        dte_days=dte,
        iv=current_iv,
        risk_free_rate=rate,
        dividend_yield=dividend,
    )
    residual = mark - model_value
    anchor_error = (model_value + residual) - mark

    if not math.isclose(
        model_value + residual,
        mark,
        rel_tol=0.0,
        abs_tol=1e-12,
    ):
        raise ValueError("current market-anchor identity failed")

    return CurrentIVMarketAnchorResult(
        contract_id=contract_id,
        right=right,
        strike=strike,
        current_spot=spot,
        current_dte_days=dte,
        raw_vendor_iv=raw_iv,
        current_market_mark=mark,
        current_iv_used=current_iv,
        authority_mode=mode,
        current_model_value=model_value,
        market_anchor_residual=residual,
        anchor_identity_error=anchor_error,
        zero_vol_model_value=zero_model,
        zero_vol_mark_difference=mark - zero_model,
        root_recovery_applied=root_recovery,
        zero_boundary_applied=zero_boundary,
    )


resolve_current_iv = resolve_current_iv_market_anchor
