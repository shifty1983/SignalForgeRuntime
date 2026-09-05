from __future__ import annotations

from dataclasses import dataclass
import hashlib
import inspect
import math
from pathlib import Path
from typing import Any, Mapping

from . import market_anchored_option_repricing_v100 as _kernel


ADAPTER_VERSION = "1.0.1"
EXPECTED_KERNEL_SHA256 = "c4683daa327439493fedde6fa05436ccfe83a5d3c6b7f67d5a84b62c3b1bc3ce"

EXPECTED_REPRICING_INPUT_PARAMETERS = (
    "contract_id",
    "right",
    "strike",
    "current_spot",
    "current_dte",
    "current_iv",
    "current_market_mark",
    "valuation_days_forward",
    "scenario_spot",
    "scenario_iv",
    "risk_free_rate",
    "dividend_yield",
)


class ProductionRepricingContractError(ValueError):
    pass


@dataclass(frozen=True)
class ProductionRepricingRequest:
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

    def validate(self) -> None:
        if not str(self.contract_id).strip():
            raise ProductionRepricingContractError(
                "contract_id is required"
            )

        normalized = str(self.right).strip().upper()
        if normalized not in {"C", "CALL", "P", "PUT"}:
            raise ProductionRepricingContractError(
                f"unsupported option right: {self.right}"
            )

        if self.strike <= 0:
            raise ProductionRepricingContractError(
                "strike must be positive"
            )
        if self.current_spot <= 0 or self.scenario_spot <= 0:
            raise ProductionRepricingContractError(
                "current_spot and scenario_spot must be positive"
            )
        if self.current_dte < 0:
            raise ProductionRepricingContractError(
                "current_dte must be nonnegative"
            )
        if self.valuation_days_forward < 0:
            raise ProductionRepricingContractError(
                "valuation_days_forward must be nonnegative"
            )
        if self.current_iv < 0 or self.scenario_iv < 0:
            raise ProductionRepricingContractError(
                "current_iv and scenario_iv must be nonnegative"
            )

        for name, value in (
            ("strike", self.strike),
            ("current_spot", self.current_spot),
            ("current_dte", self.current_dte),
            ("current_iv", self.current_iv),
            ("current_market_mark", self.current_market_mark),
            ("valuation_days_forward", self.valuation_days_forward),
            ("scenario_spot", self.scenario_spot),
            ("scenario_iv", self.scenario_iv),
            ("risk_free_rate", self.risk_free_rate),
            ("dividend_yield", self.dividend_yield),
        ):
            if not math.isfinite(float(value)):
                raise ProductionRepricingContractError(
                    f"{name} must be finite"
                )


@dataclass(frozen=True)
class ProductionRepricingResult:
    contract_id: str
    status: str
    valuation_days_forward: float
    remaining_dte: float
    current_market_mark: float
    current_model_value: float | None
    market_anchor_residual: float | None
    scenario_model_value: float | None
    scenario_intrinsic_value: float | None
    scenario_market_anchored_mark: float | None
    settlement_required: bool
    kernel_result: Any


def _normalize_right(value: str) -> str:
    v = str(value).strip().upper()
    if v in {"CALL", "C"}:
        return "call"
    if v in {"PUT", "P"}:
        return "put"
    raise ProductionRepricingContractError(
        f"unsupported option right: {value}"
    )


def _kernel_input_signature_names() -> tuple[str, ...]:
    return tuple(inspect.signature(_kernel.RepricingInput).parameters)


def validate_kernel_contract() -> tuple[str, ...]:
    blockers: list[str] = []

    names = _kernel_input_signature_names()
    if names != EXPECTED_REPRICING_INPUT_PARAMETERS:
        blockers.append(
            "RepricingInput parameter drift: "
            f"{names} != {EXPECTED_REPRICING_INPUT_PARAMETERS}"
        )

    try:
        sig = inspect.signature(_kernel.market_anchored_reprice)
        if tuple(sig.parameters) != ("inp",):
            blockers.append(
                "market_anchored_reprice signature drift: "
                f"{sig}"
            )
    except Exception as exc:
        blockers.append(
            f"market_anchored_reprice signature error:"
            f"{type(exc).__name__}:{exc}"
        )

    return tuple(blockers)


def build_kernel_input(
    request: ProductionRepricingRequest,
):
    request.validate()

    blockers = validate_kernel_contract()
    if blockers:
        raise ProductionRepricingContractError(
            "; ".join(blockers)
        )

    return _kernel.RepricingInput(
        contract_id=str(request.contract_id),
        right=_normalize_right(request.right),
        strike=float(request.strike),
        current_spot=float(request.current_spot),
        current_dte=float(request.current_dte),
        current_iv=float(request.current_iv),
        current_market_mark=float(request.current_market_mark),
        valuation_days_forward=float(
            request.valuation_days_forward
        ),
        scenario_spot=float(request.scenario_spot),
        scenario_iv=float(request.scenario_iv),
        risk_free_rate=float(request.risk_free_rate),
        dividend_yield=float(request.dividend_yield),
    )


def production_market_anchored_reprice(
    request: ProductionRepricingRequest,
) -> ProductionRepricingResult:
    inp = build_kernel_input(request)
    out = _kernel.market_anchored_reprice(inp)

    return ProductionRepricingResult(
        contract_id=out.contract_id,
        status=out.status,
        valuation_days_forward=out.valuation_days_forward,
        remaining_dte=out.remaining_dte,
        current_market_mark=out.current_market_mark,
        current_model_value=out.current_model_value,
        market_anchor_residual=out.market_anchor_residual,
        scenario_model_value=out.scenario_model_value,
        scenario_intrinsic_value=out.scenario_intrinsic_value,
        scenario_market_anchored_mark=(
            out.scenario_market_anchored_mark
        ),
        settlement_required=out.settlement_required,
        kernel_result=out,
    )


LOCKED_PRODUCTION_BOUNDARIES: Mapping[str, bool] = {
    "kernel_mutated_by_adapter": False,
    "adapter_uses_days_not_years": True,
    "adapter_passes_physical_residual": False,
    "kernel_owns_market_anchor_residual": True,
    "execution_fill_dependency_allowed": False,
    "historical_expectancy_dependency_allowed": False,
    "strategy_family_eligibility_dependency_allowed": False,
    "portfolio_dependency_allowed": False,
    "scenario_generation_owned_by_adapter": False,
    "structure_valuation_owned_by_adapter": False,
    "repricing_is_internal_valuation_capability": True,
}
