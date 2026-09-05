from __future__ import annotations

"""Production nonnegative scenario-IV physical-admissibility resolver.

This module is additive. It preserves the accepted contract-specific
ATM + term + skew deformation and applies the separately accepted physical
admissibility projection only after the raw finite scenario IV has been
computed:

    finite raw_scenario_iv > 0  -> scenario_iv_used = raw_scenario_iv
    finite raw_scenario_iv <= 0 -> scenario_iv_used = 0.0 exactly
    nonfinite raw_scenario_iv    -> reject fail-closed

No epsilon floor, positive floor, cap, mark adjustment, or Forecast-surface
mutation is authorized here.
"""

from dataclasses import dataclass
import math

from signalforge.engines.valuation.production_contract_specific_scenario_iv_v100 import (
    ContractScenarioIVInput,
)


POLICY_NAME = "exact_zero_nonnegative_scenario_iv_physical_admissibility_boundary"
POLICY_VERSION = "1.0.445mftfiddaeccbad"
RESOLVER_VERSION = "1.0.0"


@dataclass(frozen=True)
class NonnegativeContractScenarioIVResult:
    contract_id: str
    option_type: str
    contract_delta: float
    remaining_dte_days: float

    scenario_atm_iv: float
    scenario_atm_reference_dte_days: float
    scenario_skew_25delta: float
    scenario_atm_term_slope_per_year: float

    u_raw: float
    u_bounded: float
    skew_residual_iv: float
    term_residual_iv: float

    raw_scenario_iv: float
    scenario_iv_used: float
    boundary_projection_applied: bool

    # Compatibility surface for existing downstream callers.
    @property
    def scenario_iv(self) -> float:
        return self.scenario_iv_used


def _finite_float(name: str, value: object) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite real number")
    try:
        out = float(value)
    except Exception as exc:
        raise ValueError(f"{name} must be a finite real number") from exc
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def _normalize_option_type(value: object) -> str:
    text = str(value).strip().lower()
    if text in {"call", "c"}:
        return "call"
    if text in {"put", "p"}:
        return "put"
    raise ValueError(f"unsupported option_type: {value!r}")


def resolve_contract_scenario_iv_nonnegative(
    request: ContractScenarioIVInput,
) -> NonnegativeContractScenarioIVResult:
    """Resolve contract-specific scenario IV with an exact zero boundary.

    The raw calculation intentionally matches the accepted v100 production
    contract-specific scenario-IV semantics. The physical boundary projection
    is then applied additively and explicitly.
    """

    option_type = _normalize_option_type(request.option_type)
    delta = _finite_float("contract_delta", request.contract_delta)
    remaining_dte = _finite_float(
        "remaining_dte_days", request.remaining_dte_days
    )
    scenario_atm_iv = _finite_float(
        "scenario_atm_iv", request.scenario_atm_iv
    )
    reference_dte = _finite_float(
        "scenario_atm_reference_dte_days",
        request.scenario_atm_reference_dte_days,
    )
    scenario_skew = _finite_float(
        "scenario_skew_25delta", request.scenario_skew_25delta
    )
    scenario_term = _finite_float(
        "scenario_atm_term_slope_per_year",
        request.scenario_atm_term_slope_per_year,
    )

    if reference_dte <= 0.0:
        raise ValueError(
            "scenario_atm_reference_dte_days must be positive"
        )

    if option_type == "call":
        u_raw = (delta - 0.50) / 0.25
    else:
        u_raw = (delta + 0.50) / 0.25

    u_bounded = max(-1.0, min(1.0, u_raw))

    skew_residual = 0.5 * scenario_skew * u_bounded
    term_residual = scenario_term * (
        (remaining_dte - reference_dte) / 365.0
    )

    raw_scenario_iv = (
        scenario_atm_iv
        + term_residual
        + skew_residual
    )

    if not math.isfinite(raw_scenario_iv):
        raise ValueError(
            "resolved raw scenario IV is nonfinite; fail-closed"
        )

    boundary_applied = raw_scenario_iv <= 0.0
    scenario_iv_used = (
        0.0 if boundary_applied else raw_scenario_iv
    )

    return NonnegativeContractScenarioIVResult(
        contract_id=str(request.contract_id),
        option_type=option_type,
        contract_delta=delta,
        remaining_dte_days=remaining_dte,
        scenario_atm_iv=scenario_atm_iv,
        scenario_atm_reference_dte_days=reference_dte,
        scenario_skew_25delta=scenario_skew,
        scenario_atm_term_slope_per_year=scenario_term,
        u_raw=u_raw,
        u_bounded=u_bounded,
        skew_residual_iv=skew_residual,
        term_residual_iv=term_residual,
        raw_scenario_iv=raw_scenario_iv,
        scenario_iv_used=scenario_iv_used,
        boundary_projection_applied=boundary_applied,
    )


# Deliberately explicit alias for future production orchestration.
resolve_contract_scenario_iv = resolve_contract_scenario_iv_nonnegative
