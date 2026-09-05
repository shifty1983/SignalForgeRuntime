from __future__ import annotations

from dataclasses import dataclass
import math


POLICY_NAME = "forecast_target_delta_anchored_contract_specific_scenario_iv"
POLICY_VERSION = "1.0.0"

CALL_ATM_TARGET_DELTA = 0.50
CALL_25D_TARGET_DELTA = 0.25
PUT_ATM_TARGET_DELTA = -0.50
PUT_25D_TARGET_DELTA = -0.25


@dataclass(frozen=True)
class ContractScenarioIVInput:
    contract_id: str
    option_type: str
    contract_delta: float
    remaining_dte_days: float

    # Already-resolved physical scenario surface.
    scenario_atm_iv: float
    scenario_atm_reference_dte_days: float
    scenario_skew_25delta: float
    scenario_atm_term_slope_per_year: float


@dataclass(frozen=True)
class ContractScenarioIVResult:
    contract_id: str
    option_type: str
    contract_delta: float
    remaining_dte_days: float

    normalized_wing_coordinate_raw: float
    normalized_wing_coordinate_bounded: float

    atm_iv_component: float
    term_residual_iv: float
    skew_residual_iv: float

    scenario_iv: float

    policy_name: str = POLICY_NAME
    policy_version: str = POLICY_VERSION


def _finite(name: str, value: float) -> float:
    x = float(value)
    if not math.isfinite(x):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return x


def _normalize_option_type(value: str) -> str:
    s = str(value).strip().lower()
    if s in {"call", "c"}:
        return "call"
    if s in {"put", "p"}:
        return "put"
    raise ValueError(f"unsupported option_type: {value!r}")


def clamp(value: float, lo: float, hi: float) -> float:
    x = _finite("value", value)
    lower = _finite("lo", lo)
    upper = _finite("hi", hi)
    if lower > upper:
        raise ValueError("lo must be <= hi")
    return min(max(x, lower), upper)


def normalized_wing_coordinate(
    *,
    option_type: str,
    contract_delta: float,
) -> float:
    """
    Forecast semantic target-delta coordinate.

    call +0.50 -> 0
    call +0.25 -> -1
    put  -0.50 -> 0
    put  -0.25 -> +1

    This coordinate intentionally does not use selected proxy-contract deltas
    as denominators. Sparse chains can select the same proxy contract for ATM
    and 25d targets.
    """
    right = _normalize_option_type(option_type)
    delta = _finite("contract_delta", contract_delta)

    if right == "call":
        return (delta - CALL_ATM_TARGET_DELTA) / (
            CALL_ATM_TARGET_DELTA - CALL_25D_TARGET_DELTA
        )

    return (delta - PUT_ATM_TARGET_DELTA) / (
        PUT_25D_TARGET_DELTA - PUT_ATM_TARGET_DELTA
    )


def bounded_normalized_wing_coordinate(
    *,
    option_type: str,
    contract_delta: float,
) -> float:
    return clamp(
        normalized_wing_coordinate(
            option_type=option_type,
            contract_delta=contract_delta,
        ),
        -1.0,
        +1.0,
    )


def skew_residual_iv(
    *,
    option_type: str,
    contract_delta: float,
    scenario_skew_25delta: float,
) -> float:
    """
    Bounded 25d-anchor-preserving skew residual.

    residual = 0.5 * scenario_skew_25delta * clamp(u, -1, +1)

    Therefore:
      call 25d residual = -skew/2
      put  25d residual = +skew/2
      put - call        = scenario_skew_25delta
      ATM residual      = 0
    """
    skew = _finite("scenario_skew_25delta", scenario_skew_25delta)
    u = bounded_normalized_wing_coordinate(
        option_type=option_type,
        contract_delta=contract_delta,
    )
    return 0.5 * skew * u


def term_residual_iv(
    *,
    remaining_dte_days: float,
    reference_dte_days: float,
    scenario_atm_term_slope_per_year: float,
) -> float:
    """
    Minimal annualized ATM term-slope deformation.

    The caller supplies the already-authoritative physical-surface reference
    maturity. This core does not invent whether the upstream scenario surface
    is anchored to an exact 30-day semantic reference or to another explicitly
    bound reference maturity.

    residual = slope_per_year * ((remaining_dte - reference_dte) / 365)
    """
    remaining = _finite("remaining_dte_days", remaining_dte_days)
    reference = _finite("reference_dte_days", reference_dte_days)
    slope = _finite(
        "scenario_atm_term_slope_per_year",
        scenario_atm_term_slope_per_year,
    )

    if remaining < 0.0:
        raise ValueError(
            "remaining_dte_days must be >= 0 for repriced contracts"
        )
    if reference < 0.0:
        raise ValueError("reference_dte_days must be >= 0")

    return slope * ((remaining - reference) / 365.0)


def resolve_contract_scenario_iv(
    inp: ContractScenarioIVInput,
) -> ContractScenarioIVResult:
    """
    Resolve a contract-specific scenario IV from an already-resolved physical
    scenario surface.

    Ownership boundaries:
      - does not build Forecast scenarios
      - does not choose/interpolate Forecast horizons
      - does not construct the symbol/horizon physical target surface
      - does not reprice the option
      - does not aggregate structures
      - does not rank candidates

    No IV floor or cap is invented. A non-positive result is rejected
    fail-closed so downstream repricing never receives an invalid volatility.
    """
    if not str(inp.contract_id).strip():
        raise ValueError("contract_id is required")

    right = _normalize_option_type(inp.option_type)
    delta = _finite("contract_delta", inp.contract_delta)
    remaining = _finite("remaining_dte_days", inp.remaining_dte_days)
    atm = _finite("scenario_atm_iv", inp.scenario_atm_iv)
    reference_dte = _finite(
        "scenario_atm_reference_dte_days",
        inp.scenario_atm_reference_dte_days,
    )
    skew = _finite(
        "scenario_skew_25delta",
        inp.scenario_skew_25delta,
    )
    slope = _finite(
        "scenario_atm_term_slope_per_year",
        inp.scenario_atm_term_slope_per_year,
    )

    if atm <= 0.0:
        raise ValueError("scenario_atm_iv must be > 0")

    u_raw = normalized_wing_coordinate(
        option_type=right,
        contract_delta=delta,
    )
    u_bounded = clamp(u_raw, -1.0, +1.0)

    term_residual = term_residual_iv(
        remaining_dte_days=remaining,
        reference_dte_days=reference_dte,
        scenario_atm_term_slope_per_year=slope,
    )
    skew_residual = 0.5 * skew * u_bounded

    scenario_iv = atm + term_residual + skew_residual

    if not math.isfinite(scenario_iv):
        raise ValueError("resolved scenario IV is non-finite")
    if scenario_iv <= 0.0:
        raise ValueError(
            "resolved scenario IV is non-positive; no IV floor/cap policy "
            "has been authorized"
        )

    return ContractScenarioIVResult(
        contract_id=str(inp.contract_id),
        option_type=right,
        contract_delta=delta,
        remaining_dte_days=remaining,
        normalized_wing_coordinate_raw=u_raw,
        normalized_wing_coordinate_bounded=u_bounded,
        atm_iv_component=atm,
        term_residual_iv=term_residual,
        skew_residual_iv=skew_residual,
        scenario_iv=scenario_iv,
    )
