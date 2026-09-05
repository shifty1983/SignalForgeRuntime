from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Iterable

from . import forecast_conditioned_structure_valuation_v100 as _core
from . import production_market_anchored_repricing_v100 as _production_repricing
from . import production_forecast_conditioned_scenarios_v100 as _production_scenarios


ADAPTER_VERSION = "1.0.0"

BOUND_STRUCTURE_CORE_SHA256 = "ced8e4547dae4c6d44f9afe84a0905981901a85fa6fb65354b9456c789ec7517"
BOUND_REPRICING_ADAPTER_SHA256 = "0e120a991ab60b544f51ceccd0bd212eaa9a4beef606fd8e7781e76981ea9cb4"
BOUND_SCENARIO_ADAPTER_SHA256 = "2df0011709bef9f506064b0629c87a3082e0540e08feaabf15e03304f9e5859c"


class ProductionStructureValuationContractError(ValueError):
    pass


@dataclass(frozen=True)
class ProductionStructureLeg:
    contract_id: str
    side: str
    quantity: float
    entry_market_mark: float
    multiplier: float = 100.0

    def validate(self) -> None:
        if not str(self.contract_id).strip():
            raise ProductionStructureValuationContractError(
                "contract_id is required"
            )
        _core.normalize_side(self.side)
        if not math.isfinite(float(self.quantity)) or float(self.quantity) <= 0.0:
            raise ProductionStructureValuationContractError(
                "quantity must be finite and positive"
            )
        if not math.isfinite(float(self.entry_market_mark)) or float(self.entry_market_mark) < 0.0:
            raise ProductionStructureValuationContractError(
                "entry_market_mark must be finite and nonnegative"
            )
        if not math.isfinite(float(self.multiplier)) or float(self.multiplier) <= 0.0:
            raise ProductionStructureValuationContractError(
                "multiplier must be finite and positive"
            )


@dataclass(frozen=True)
class ProductionLegScenarioMark:
    contract_id: str
    disposition: str
    event_day: int
    event_underlying_price: float
    value_per_option: float
    scenario_iv_used: float | None
    iv_level_change_applied: float | None
    skew_coordinate_carried: float | None
    term_structure_coordinate_carried: float | None

    def validate(self) -> None:
        if not str(self.contract_id).strip():
            raise ProductionStructureValuationContractError(
                "contract_id is required"
            )
        disposition = str(self.disposition).strip().upper()
        if disposition not in {
            "REPRICED",
            "SETTLED_INTRINSIC",
            "SETTLED_OTHER",
        }:
            raise ProductionStructureValuationContractError(
                f"unsupported disposition: {self.disposition}"
            )
        if int(self.event_day) < 0:
            raise ProductionStructureValuationContractError(
                "event_day must be nonnegative"
            )
        if not math.isfinite(float(self.event_underlying_price)) or float(self.event_underlying_price) <= 0.0:
            raise ProductionStructureValuationContractError(
                "event_underlying_price must be finite and positive"
            )
        if not math.isfinite(float(self.value_per_option)) or float(self.value_per_option) < 0.0:
            raise ProductionStructureValuationContractError(
                "value_per_option must be finite and nonnegative"
            )

        for name, value in (
            ("scenario_iv_used", self.scenario_iv_used),
            ("iv_level_change_applied", self.iv_level_change_applied),
            ("skew_coordinate_carried", self.skew_coordinate_carried),
            ("term_structure_coordinate_carried", self.term_structure_coordinate_carried),
        ):
            if value is not None and not math.isfinite(float(value)):
                raise ProductionStructureValuationContractError(
                    f"{name} must be finite when provided"
                )

        if disposition == "REPRICED" and self.scenario_iv_used is None:
            raise ProductionStructureValuationContractError(
                "REPRICED marks require explicit contract-specific scenario_iv_used"
            )


@dataclass(frozen=True)
class ProductionStructureScenarioRequest:
    family_id: str
    request_id: str
    scenario_id: str
    scenario_probability: float
    legs: tuple[ProductionStructureLeg, ...]
    leg_marks: tuple[ProductionLegScenarioMark, ...]

    def validate(self) -> None:
        if not str(self.family_id).strip():
            raise ProductionStructureValuationContractError(
                "family_id is required"
            )
        if not str(self.request_id).strip():
            raise ProductionStructureValuationContractError(
                "request_id is required"
            )
        if not str(self.scenario_id).strip():
            raise ProductionStructureValuationContractError(
                "scenario_id is required"
            )

        probability = float(self.scenario_probability)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            raise ProductionStructureValuationContractError(
                "scenario_probability must be finite and in [0,1]"
            )

        if not self.legs:
            raise ProductionStructureValuationContractError(
                "at least one leg is required"
            )

        for leg in self.legs:
            leg.validate()
        for mark in self.leg_marks:
            mark.validate()

        leg_ids = [leg.contract_id for leg in self.legs]
        mark_ids = [mark.contract_id for mark in self.leg_marks]

        if len(leg_ids) != len(set(leg_ids)):
            raise ProductionStructureValuationContractError(
                "duplicate contract_id in legs"
            )
        if len(mark_ids) != len(set(mark_ids)):
            raise ProductionStructureValuationContractError(
                "duplicate contract_id in leg_marks"
            )
        if set(leg_ids) != set(mark_ids):
            raise ProductionStructureValuationContractError(
                "legs and leg_marks must have exact contract_id parity"
            )


def build_structure_scenario_valuation(
    request: ProductionStructureScenarioRequest,
) -> _core.StructureScenarioValuation:
    request.validate()

    marks = {
        mark.contract_id: mark
        for mark in request.leg_marks
    }

    entry_cashflow = 0.0
    future_cashflow = 0.0
    leg_results: list[_core.LegScenarioValuation] = []

    for leg in request.legs:
        mark = marks[leg.contract_id]
        side = _core.normalize_side(leg.side)

        entry_signed = _core.signed_entry_cashflow(
            side=side,
            quantity=float(leg.quantity),
            market_mark=float(leg.entry_market_mark),
            multiplier=float(leg.multiplier),
        )
        future_signed = _core.signed_future_cashflow(
            side=side,
            quantity=float(leg.quantity),
            exit_or_settlement_value=float(mark.value_per_option),
            multiplier=float(leg.multiplier),
        )

        entry_cashflow += float(entry_signed)
        future_cashflow += float(future_signed)

        leg_results.append(
            _core.LegScenarioValuation(
                contract_id=leg.contract_id,
                side=side,
                quantity=float(leg.quantity),
                disposition=str(mark.disposition).strip().upper(),
                event_day=int(mark.event_day),
                event_underlying_price=float(mark.event_underlying_price),
                value_per_option=float(mark.value_per_option),
                signed_future_cashflow=float(future_signed),
                scenario_iv_used=(
                    None
                    if mark.scenario_iv_used is None
                    else float(mark.scenario_iv_used)
                ),
                iv_level_change_applied=(
                    None
                    if mark.iv_level_change_applied is None
                    else float(mark.iv_level_change_applied)
                ),
                skew_coordinate_carried=(
                    None
                    if mark.skew_coordinate_carried is None
                    else float(mark.skew_coordinate_carried)
                ),
                term_structure_coordinate_carried=(
                    None
                    if mark.term_structure_coordinate_carried is None
                    else float(mark.term_structure_coordinate_carried)
                ),
            )
        )

    pnl = float(entry_cashflow + future_cashflow)

    return _core.StructureScenarioValuation(
        family_id=str(request.family_id),
        request_id=str(request.request_id),
        scenario_id=str(request.scenario_id),
        scenario_probability=float(request.scenario_probability),
        entry_cashflow=float(entry_cashflow),
        future_cashflow=float(future_cashflow),
        pnl=pnl,
        leg_results=tuple(leg_results),
    )


def aggregate_structure_metrics(
    scenario_values: Iterable[_core.StructureScenarioValuation],
) -> dict[str, Any]:
    return _core.aggregate_structure_metrics(scenario_values)


LOCKED_PRODUCTION_BOUNDARIES = {
    "structure_core_byte_identical": True,
    "production_repricing_adapter_bound": True,
    "production_scenario_adapter_bound": True,
    "structure_adapter_generates_scenarios": False,
    "structure_adapter_reprices_contracts": False,
    "structure_adapter_resolves_contract_specific_iv": False,
    "repriced_leg_requires_explicit_contract_specific_scenario_iv": True,
    "settled_leg_may_have_no_scenario_iv": True,
    "forecast_physical_surface_binding_deferred": True,
    "forecast_physical_coordinates": (
        "atm_iv_30d",
        "skew_25delta",
        "atm_term_slope",
    ),
    "historical_expectancy_consumed": False,
    "strategy_family_eligibility_consumed": False,
    "execution_fill_consumed": False,
    "portfolio_state_consumed": False,
}
