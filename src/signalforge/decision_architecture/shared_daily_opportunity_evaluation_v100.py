"""Shared point-in-time opportunity contract for new and incumbent structures.

This module normalizes evidence produced by existing engines. It does not search,
rank, optimize, allocate, simulate a fill, create portfolio state, or emit orders.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import date, datetime
from enum import Enum
import hashlib
import json
import math
import re
from typing import Any, Mapping, Sequence

from signalforge.decision_architecture.contracts import (
    DecisionContext,
    ForecastBundle,
    MarketState,
    Opportunity,
)
from signalforge.engines.opportunity.forecast_native import ForecastNativeOpportunityEngine
from signalforge.engines.portfolio_construction.current_incumbent_position_source_v100 import (
    validate_snapshot,
)
from signalforge.engines.valuation.forecast_conditioned_structure_valuation_v100 import (
    weighted_quantile,
)


CONTRACT_ID = "signalforge_shared_daily_opportunity_evaluation_v100"
CONTRACT_VERSION = "1.0.0"
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
FEATURE_ROLES = (
    "MARKET_BEHAVIOR",
    "ASSET_BEHAVIOR",
    "OPTIONS_BEHAVIOR",
    "STATE",
    "FORECAST",
    "OPPORTUNITY",
    "VALUATION",
    "EXECUTION",
    "PORTFOLIO",
)
NEW_ACTIONS = {"OPEN", "DO_NOTHING"}
INCUMBENT_ACTIONS = {"HOLD", "MANAGE", "REDUCE", "CLOSE", "REPLACE", "DO_NOTHING"}
CONSTRAINT_DOMAINS = {"RISK", "LIFECYCLE", "CONTRACT_AUTHORITY", "LIQUIDITY", "ORDER_STATE"}
VALUE_UNITS = {"PREMIUM_POINTS", "USD_VERIFIED", "UNAVAILABLE"}


class DecisionContractError(ValueError):
    """Raised when point-in-time evidence or a typed decision input is invalid."""


class EvidenceStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    MISSING = "MISSING"
    UNSUPPORTED = "UNSUPPORTED"


class AvailabilityBasis(str, Enum):
    OBSERVED_TIMESTAMP = "OBSERVED_TIMESTAMP"
    COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED = "COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED"
    MISSING = "MISSING"


@dataclass(frozen=True)
class EvidenceBinding:
    role: str
    source_id: str | None
    source_path: str | None
    source_sha256: str | None
    record_id: str | None
    observed_at: datetime | None
    effective_date: str | None
    available_at: datetime | None
    status: EvidenceStatus = EvidenceStatus.AVAILABLE
    availability_basis: AvailabilityBasis = AvailabilityBasis.OBSERVED_TIMESTAMP
    disposition: str | None = None

    def validate(self, decision_at: datetime, *, require_source: bool | None = None) -> None:
        status = EvidenceStatus(self.status)
        role = str(self.role).strip().upper()
        if not role:
            raise DecisionContractError("evidence_role_required")
        if status is EvidenceStatus.AVAILABLE:
            if not self.source_id or not self.source_path or not self.record_id:
                raise DecisionContractError(f"{role}:available_evidence_identity_required")
            if not self.source_sha256 or not SHA256_PATTERN.fullmatch(self.source_sha256.lower()):
                raise DecisionContractError(f"{role}:physical_sha256_required")
            if self.available_at is None:
                raise DecisionContractError(f"{role}:availability_boundary_required")
            if self.observed_at is None and self.effective_date is None:
                raise DecisionContractError(f"{role}:observed_timestamp_or_effective_date_required")
            if self.observed_at is not None:
                _aware(self.observed_at, f"{role}.observed_at")
                if self.observed_at > decision_at:
                    raise DecisionContractError(f"FUTURE_OBSERVATION:{role}")
            elif AvailabilityBasis(self.availability_basis) is not AvailabilityBasis.COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED:
                raise DecisionContractError(f"{role}:date_only_observation_requires_explicit_snapshot_boundary_assumption")
            if self.effective_date is not None:
                try:
                    effective_day = datetime.fromisoformat(self.effective_date[:10]).date()
                except ValueError as exc:
                    raise DecisionContractError(f"{role}:effective_date_invalid") from exc
                if effective_day > decision_at.date():
                    raise DecisionContractError(f"FUTURE_EFFECTIVE_DATE:{role}")
                if self.observed_at is not None and self.observed_at.date() != effective_day:
                    raise DecisionContractError(f"OBSERVATION_EFFECTIVE_DATE_MISMATCH:{role}")
            _aware(self.available_at, f"{role}.available_at")
            if self.available_at > decision_at:
                raise DecisionContractError(f"FUTURE_AVAILABILITY:{role}")
            if AvailabilityBasis(self.availability_basis) is AvailabilityBasis.MISSING:
                raise DecisionContractError(f"{role}:available_evidence_cannot_have_missing_availability_basis")
        else:
            if not str(self.disposition or "").strip():
                raise DecisionContractError(f"{role}:missing_or_unsupported_disposition_required")
            if require_source is True:
                raise DecisionContractError(f"{role}:required_evidence_{status.value.lower()}")


@dataclass(frozen=True)
class EconomicAmount:
    amount: float | None
    unit: str
    verified: bool
    authority: EvidenceBinding | None = None

    def validate(self, decision_at: datetime, field_name: str) -> None:
        unit = str(self.unit).strip().upper()
        if unit not in VALUE_UNITS:
            raise DecisionContractError(f"{field_name}:unsupported_economic_unit:{unit}")
        if self.amount is None:
            if self.verified:
                raise DecisionContractError(f"{field_name}:null_amount_cannot_be_verified")
            return
        if unit == "UNAVAILABLE":
            raise DecisionContractError(f"{field_name}:unavailable_unit_cannot_carry_amount")
        value = _finite(self.amount, field_name)
        if unit == "USD_VERIFIED":
            if not self.verified or self.authority is None:
                raise DecisionContractError(f"{field_name}:verified_dollar_authority_required")
            self.authority.validate(decision_at, require_source=True)
            if self.authority.role.upper() not in {"CONTRACT_MULTIPLIER_AUTHORITY", "ECONOMIC_DOLLAR_AUTHORITY"}:
                raise DecisionContractError(f"{field_name}:wrong_dollar_authority_role")
        elif self.verified:
            raise DecisionContractError(f"{field_name}:premium_points_are_not_verified_dollars")
        if not math.isfinite(value):
            raise DecisionContractError(f"{field_name}:nonfinite")


@dataclass(frozen=True)
class OutcomeScenario:
    scenario_id: str
    probability: float
    net_value: EconomicAmount


@dataclass(frozen=True)
class ConditionalOutcomeDistribution:
    scenarios: tuple[OutcomeScenario, ...]
    weighting_basis: str
    source: EvidenceBinding
    calibration_evidence: tuple[EvidenceBinding, ...] = ()
    calibration_mode: str = "CALIBRATION_ONLY_NO_PROBABILITY_REWEIGHTING"

    def validate(self, decision_at: datetime) -> None:
        self.source.validate(decision_at, require_source=True)
        if self.source.role.upper() != "VALUATION":
            raise DecisionContractError("outcome_distribution_source_must_be_valuation")
        if self.weighting_basis != "FORECAST_CONDITIONED_SCENARIO_WEIGHTS_ALREADY_APPLIED":
            raise DecisionContractError("SCENARIO_PROBABILITY_DOUBLE_COUNT_RISK")
        if self.calibration_mode != "CALIBRATION_ONLY_NO_PROBABILITY_REWEIGHTING":
            raise DecisionContractError("HISTORICAL_OUTCOMES_CANNOT_ADD_A_SECOND_PROBABILITY_WEIGHT")
        if not self.scenarios:
            raise DecisionContractError("outcome_scenarios_required")
        ids: set[str] = set()
        units: set[str] = set()
        total = 0.0
        for row in self.scenarios:
            scenario_id = str(row.scenario_id).strip()
            if not scenario_id or scenario_id in ids:
                raise DecisionContractError("scenario_identity_missing_or_duplicate")
            ids.add(scenario_id)
            probability = _finite(row.probability, "scenario_probability")
            if probability < 0.0 or probability > 1.0:
                raise DecisionContractError("scenario_probability_out_of_range")
            total += probability
            row.net_value.validate(decision_at, f"scenario[{scenario_id}].net_value")
            units.add(row.net_value.unit.upper())
        if abs(total - 1.0) > 1e-8:
            raise DecisionContractError("forecast_conditioned_scenario_probabilities_must_sum_to_one")
        if len(units) != 1:
            raise DecisionContractError("scenario_value_units_must_match")
        for ref in self.calibration_evidence:
            ref.validate(decision_at, require_source=True)
            if ref.role.upper() != "HISTORICAL_OUTCOME_CALIBRATION":
                raise DecisionContractError("historical_outcome_must_be_calibration_evidence")


@dataclass(frozen=True)
class ExecutionFeasibility:
    status: str
    evidence: EvidenceBinding
    model_class: str
    quote_cost: EconomicAmount | None = None
    fill_probability: float | None = None
    probability_calibration: EvidenceBinding | None = None

    def validate(self, decision_at: datetime) -> None:
        if self.status not in {"FEASIBLE", "INFEASIBLE", "UNRESOLVED", "NOT_ASSESSED"}:
            raise DecisionContractError("execution_feasibility_status_invalid")
        self.evidence.validate(decision_at)
        if self.evidence.role.upper() != "EXECUTION":
            raise DecisionContractError("execution_evidence_role_invalid")
        if self.fill_probability is not None:
            p = _finite(self.fill_probability, "fill_probability")
            if not (0.0 <= p <= 1.0) or self.probability_calibration is None:
                raise DecisionContractError("fill_probability_requires_calibrated_source_evidence")
            self.probability_calibration.validate(decision_at, require_source=True)
            if self.probability_calibration.role.upper() != "EMPIRICAL_FILL_CALIBRATION":
                raise DecisionContractError("fill_probability_source_is_not_empirical_calibration")
        if self.quote_cost is not None:
            self.quote_cost.validate(decision_at, "execution_quote_cost")
            if self.quote_cost.unit.upper() not in {"PREMIUM_POINTS", "USD_VERIFIED", "UNAVAILABLE"}:
                raise DecisionContractError("execution_quote_cost_unit_invalid")


@dataclass(frozen=True)
class ConstraintAssessment:
    domain: str
    constraint_id: str
    status: str
    evidence: EvidenceBinding | None = None
    reason: str | None = None

    def validate(self, decision_at: datetime) -> None:
        if self.domain not in CONSTRAINT_DOMAINS:
            raise DecisionContractError("constraint_domain_invalid")
        if self.status not in {"PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"}:
            raise DecisionContractError("constraint_status_invalid")
        if self.status in {"PASS", "FAIL"} and self.evidence is None:
            raise DecisionContractError("constraint_result_requires_evidence")
        if self.evidence is not None:
            self.evidence.validate(decision_at)
        if self.status == "UNKNOWN" and not self.reason:
            raise DecisionContractError("unknown_constraint_reason_required")


@dataclass(frozen=True)
class OpportunityAlternative:
    action: str
    outcome_distribution: ConditionalOutcomeDistribution | None
    execution: ExecutionFeasibility
    capital_requirement: EconomicAmount
    uncertainty: Mapping[str, Any] = field(default_factory=dict)
    constraints: tuple[ConstraintAssessment, ...] = ()
    action_policy_id: str | None = None
    current_liquidation_value: EconomicAmount | None = None
    liquidation_value_evidence: EvidenceBinding | None = None


@dataclass(frozen=True)
class CapitalConstraintContext:
    status: str
    source: EvidenceBinding
    available_capital: EconomicAmount | None
    available_buying_power: EconomicAmount | None
    risk_budget: EconomicAmount | None
    disposition: str | None = None

    def validate(self, decision_at: datetime) -> None:
        if self.status not in {"AVAILABLE", "PARTIAL", "UNAVAILABLE"}:
            raise DecisionContractError("capital_context_status_invalid")
        self.source.validate(decision_at)
        if self.source.role.upper() != "PORTFOLIO":
            raise DecisionContractError("capital_context_source_role_invalid")
        for name, amount in (("available_capital", self.available_capital),
                             ("available_buying_power", self.available_buying_power),
                             ("risk_budget", self.risk_budget)):
            if amount is not None:
                amount.validate(decision_at, name)
        if self.status == "UNAVAILABLE" and not self.disposition:
            raise DecisionContractError("capital_context_unavailable_disposition_required")


@dataclass(frozen=True)
class MarketObservationEvidence:
    kind: str
    binding: EvidenceBinding
    contract_id: str
    session_date: str
    bid: float | None = None
    ask: float | None = None
    midpoint: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None

    def validate(self, decision_at: datetime) -> None:
        if self.kind not in {"DAILY_OPTION_QUOTE", "INTRADAY_OPTION_QUOTE", "OPTION_OHLC_VOLUME"}:
            raise DecisionContractError("market_observation_kind_invalid")
        if not self.contract_id.strip() or not self.session_date.strip():
            raise DecisionContractError("market_observation_contract_and_session_required")
        try:
            session_day = date.fromisoformat(self.session_date[:10])
        except ValueError as exc:
            raise DecisionContractError("market_observation_session_invalid") from exc
        if session_day > decision_at.date():
            raise DecisionContractError("FUTURE_MARKET_OBSERVATION_SESSION")
        self.binding.validate(decision_at, require_source=True)
        if self.binding.effective_date is not None and self.binding.effective_date[:10] != self.session_date[:10]:
            raise DecisionContractError("MARKET_OBSERVATION_SESSION_BINDING_MISMATCH")
        required_role = "OPTION_OHLC_VOLUME" if self.kind == "OPTION_OHLC_VOLUME" else "OPTION_QUOTE_OBSERVATION"
        if self.binding.role.upper() != required_role:
            raise DecisionContractError("market_observation_binding_role_invalid")
        if self.kind == "OPTION_OHLC_VOLUME":
            prices = [_finite(v, f"ohlc_{n}") for n, v in (("open", self.open), ("high", self.high), ("low", self.low), ("close", self.close))]
            if min(prices) < 0.0 or prices[1] < max(prices[0], prices[3]) or prices[2] > min(prices[0], prices[3]):
                raise DecisionContractError("ohlc_price_relationship_invalid")
            if _finite(self.volume, "ohlc_volume") < 0.0:
                raise DecisionContractError("ohlc_volume_negative")
        else:
            bid, ask, mid = (_finite(self.bid, "quote_bid"), _finite(self.ask, "quote_ask"), _finite(self.midpoint, "quote_midpoint"))
            if bid < 0.0 or ask < bid or not bid <= mid <= ask:
                raise DecisionContractError("option_quote_market_invalid")


@dataclass(frozen=True)
class StructureLeg:
    contract_id: str
    expiration: str
    side: str
    quantity: float
    right: str
    strike: float

    def validate(self) -> None:
        if not all(str(v).strip() for v in (self.contract_id, self.expiration, self.side, self.right)):
            raise DecisionContractError("structure_leg_identity_fields_required")
        if self.side.upper() not in {"LONG", "SHORT"}:
            raise DecisionContractError("structure_leg_side_invalid")
        if self.right.lower() not in {"call", "put"}:
            raise DecisionContractError("structure_leg_right_invalid")
        if _finite(self.quantity, "leg_quantity") <= 0.0:
            raise DecisionContractError("leg_quantity_must_be_positive")
        if _finite(self.strike, "leg_strike") <= 0.0:
            raise DecisionContractError("leg_strike_must_be_positive")


@dataclass(frozen=True)
class NewStructureInput:
    candidate_id: str
    strategy_family: str
    legs: tuple[StructureLeg, ...]
    rule_compliant: bool
    construction_evidence: EvidenceBinding
    alternatives: tuple[OpportunityAlternative, ...]


@dataclass(frozen=True)
class ActualOrderState:
    order_id: str
    status: str
    evidence: EvidenceBinding
    actual: bool = True


@dataclass(frozen=True)
class ActualExecutionState:
    execution_id: str
    quantity: float
    price: float
    evidence: EvidenceBinding
    actual: bool = True


@dataclass(frozen=True)
class ExistingPositionInput:
    position_id: str
    snapshot: Mapping[str, Any]
    snapshot_evidence: EvidenceBinding
    order_state_evidence: EvidenceBinding
    execution_state_evidence: EvidenceBinding
    orders: tuple[ActualOrderState, ...]
    executions: tuple[ActualExecutionState, ...]
    legs: tuple[StructureLeg, ...]
    alternatives: tuple[OpportunityAlternative, ...]


@dataclass(frozen=True)
class DecisionEvaluationRequest:
    decision_event_id: str
    context: DecisionContext
    state: MarketState
    forecast: ForecastBundle
    feature_evidence: tuple[EvidenceBinding, ...]
    capital_context: CapitalConstraintContext
    new_structures: tuple[NewStructureInput, ...] = ()
    existing_positions: tuple[ExistingPositionInput, ...] = ()
    market_observations: tuple[MarketObservationEvidence, ...] = ()


@dataclass(frozen=True)
class OpportunityMetrics:
    status: str
    unit: str | None
    expected_net_value: float | None
    probability_of_profit: float | None
    downside_p05: float | None
    scenario_count: int
    disposition: str | None = None


@dataclass(frozen=True)
class AlternativeResult:
    action: str
    opportunity: OpportunityMetrics
    execution_status: str
    execution_model_class: str
    capital_requirement: EconomicAmount
    uncertainty: Mapping[str, Any]
    constraints: tuple[ConstraintAssessment, ...]
    current_liquidation_value: EconomicAmount | None
    liquidation_value_evidence: EvidenceBinding | None


@dataclass(frozen=True)
class ItemResult:
    item_id: str
    population: str
    symbol: str
    strategy_family: str | None
    shared_opportunity: Opportunity
    alternatives: tuple[AlternativeResult, ...]
    source_identity: str
    source_sha256: str
    item_evidence: tuple[EvidenceBinding, ...]


@dataclass(frozen=True)
class DecisionEvaluationResult:
    contract_id: str
    contract_version: str
    decision_event_id: str
    decision_at: datetime
    feature_evidence: tuple[EvidenceBinding, ...]
    capital_context: CapitalConstraintContext
    market_observations: tuple[MarketObservationEvidence, ...]
    items: tuple[ItemResult, ...]
    action_selected: bool = False
    portfolio_optimized: bool = False
    orders_emitted: bool = False


def _aware(value: datetime, field_name: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise DecisionContractError(f"{field_name}:timezone_aware_datetime_required")


def _finite(value: Any, field_name: str) -> float:
    if value is None or isinstance(value, bool):
        raise DecisionContractError(f"{field_name}:finite_number_required")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise DecisionContractError(f"{field_name}:finite_number_required") from exc
    if not math.isfinite(result):
        raise DecisionContractError(f"{field_name}:finite_number_required")
    return result


def _check_binding_roles(bindings: Sequence[EvidenceBinding], decision_at: datetime) -> dict[str, EvidenceBinding]:
    by_role: dict[str, EvidenceBinding] = {}
    for binding in bindings:
        binding.validate(decision_at)
        role = binding.role.upper()
        if role in by_role:
            raise DecisionContractError(f"duplicate_feature_evidence_role:{role}")
        by_role[role] = binding
    missing = sorted(set(FEATURE_ROLES) - set(by_role))
    extra = sorted(set(by_role) - set(FEATURE_ROLES))
    if missing or extra:
        raise DecisionContractError(f"feature_evidence_role_set_invalid:missing={missing}:extra={extra}")
    return by_role


def _metrics(distribution: ConditionalOutcomeDistribution | None, decision_at: datetime) -> OpportunityMetrics:
    if distribution is None:
        return OpportunityMetrics(
            status="UNAVAILABLE",
            unit=None,
            expected_net_value=None,
            probability_of_profit=None,
            downside_p05=None,
            scenario_count=0,
            disposition="NO_SUPPORTED_CONDITIONAL_OUTCOME_DISTRIBUTION",
        )
    distribution.validate(decision_at)
    if any(row.net_value.amount is None for row in distribution.scenarios):
        return OpportunityMetrics("UNAVAILABLE", None, None, None, None, len(distribution.scenarios), "SCENARIO_VALUE_MISSING")
    values = [(float(row.net_value.amount), float(row.probability)) for row in distribution.scenarios]
    units = {row.net_value.unit.upper() for row in distribution.scenarios}
    expected = sum(value * probability for value, probability in values)
    pop = sum(probability for value, probability in values if value > 0.0)
    p05 = weighted_quantile(values, 0.05)
    return OpportunityMetrics("AVAILABLE", next(iter(units)), expected, pop, p05, len(values))


def _validate_alternative(
    alt: OpportunityAlternative,
    population: str,
    decision_at: datetime,
) -> AlternativeResult:
    action = str(alt.action).strip().upper()
    allowed = NEW_ACTIONS if population == "NEW_STRUCTURE" else INCUMBENT_ACTIONS
    if action not in allowed:
        raise DecisionContractError(f"action_not_supported_for_population:{population}:{action}")
    if population == "INCUMBENT_POSITION" and action == "MANAGE" and not alt.action_policy_id:
        raise DecisionContractError("manage_action_requires_accepted_lifecycle_policy_identity")
    alt.execution.validate(decision_at)
    alt.capital_requirement.validate(decision_at, "capital_requirement")
    for constraint in alt.constraints:
        constraint.validate(decision_at)
    if (alt.current_liquidation_value is None) != (alt.liquidation_value_evidence is None):
        raise DecisionContractError("liquidation_value_and_source_binding_must_be_paired")
    if alt.current_liquidation_value is not None:
        alt.current_liquidation_value.validate(decision_at, "current_liquidation_value")
        alt.liquidation_value_evidence.validate(decision_at, require_source=True)
        if alt.liquidation_value_evidence.role.upper() not in {
            "CURRENT_LIQUIDATION_VALUATION", "OBSERVED_POSITION_MARK"
        }:
            raise DecisionContractError("liquidation_value_evidence_role_invalid")
    return AlternativeResult(
        action=action,
        opportunity=_metrics(alt.outcome_distribution, decision_at),
        execution_status=alt.execution.status,
        execution_model_class=alt.execution.model_class,
        capital_requirement=alt.capital_requirement,
        uncertainty=dict(alt.uncertainty),
        constraints=alt.constraints,
        current_liquidation_value=alt.current_liquidation_value,
        liquidation_value_evidence=alt.liquidation_value_evidence,
    )


def _validate_incumbent(item: ExistingPositionInput, decision_at: datetime) -> str:
    item.snapshot_evidence.validate(decision_at, require_source=True)
    item.order_state_evidence.validate(decision_at)
    item.execution_state_evidence.validate(decision_at)
    if item.snapshot_evidence.role.upper() != "PORTFOLIO_POSITION_SNAPSHOT":
        raise DecisionContractError("incumbent_position_snapshot_role_invalid")
    if item.order_state_evidence.role.upper() != "ACTUAL_ORDER_STATE":
        raise DecisionContractError("actual_order_state_role_invalid")
    if item.execution_state_evidence.role.upper() != "ACTUAL_EXECUTION_STATE":
        raise DecisionContractError("actual_execution_state_role_invalid")
    normalized = validate_snapshot(item.snapshot)
    is_simulated = normalized["environment"] == "SIMULATED"
    snapshot_time = _parse_aware_timestamp(normalized["as_of_timestamp"], "incumbent_snapshot.as_of_timestamp")
    if snapshot_time > decision_at:
        raise DecisionContractError("FUTURE_INCUMBENT_SNAPSHOT")
    if EvidenceStatus(item.order_state_evidence.status) is not EvidenceStatus.AVAILABLE:
        raise DecisionContractError("ACTUAL_ORDER_STATE_UNAVAILABLE")
    if EvidenceStatus(item.execution_state_evidence.status) is not EvidenceStatus.AVAILABLE:
        raise DecisionContractError("ACTUAL_EXECUTION_STATE_UNAVAILABLE")
    matches = [p for p in normalized["positions"] if p["position_id"] == item.position_id]
    if not matches:
        raise DecisionContractError("incumbent_position_missing_from_bound_snapshot")
    position = matches[0]
    snapshot_legs = position["legs"]
    for leg in item.legs:
        leg.validate()
    supplied = sorted((leg.contract_id, leg.side.upper(), float(leg.quantity)) for leg in item.legs)
    stored = sorted((leg["contract_identifier"], leg["side"], float(leg["current_contract_quantity"])) for leg in snapshot_legs)
    if supplied != stored:
        raise DecisionContractError("incumbent_leg_quantities_or_sides_mismatch_snapshot")
    for order in item.orders:
        if not order.actual and not is_simulated:
            raise DecisionContractError("hypothetical_order_cannot_be_incumbent_actual_order_state")
        order.evidence.validate(decision_at, require_source=True)
        if order.evidence.role.upper() != "ACTUAL_ORDER_STATE":
            raise DecisionContractError("order_record_source_role_invalid")
    for execution in item.executions:
        if not execution.actual and not is_simulated:
            raise DecisionContractError("modeled_fill_cannot_be_incumbent_actual_execution")
        _finite(execution.quantity, "actual_execution_quantity")
        _finite(execution.price, "actual_execution_price")
        execution.evidence.validate(decision_at, require_source=True)
        if execution.evidence.role.upper() != "ACTUAL_EXECUTION_STATE":
            raise DecisionContractError("execution_record_source_role_invalid")
    if not item.legs:
        raise DecisionContractError("incumbent_legs_required")
    return position["symbol"]


def _parse_aware_timestamp(value: str, field_name: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise DecisionContractError(f"{field_name}:timestamp_invalid") from exc
    _aware(timestamp, field_name)
    return timestamp


def evaluate(request: DecisionEvaluationRequest) -> DecisionEvaluationResult:
    """Validate shared evidence and normalize comparable alternatives without selection."""
    context = request.context
    _aware(context.as_of, "decision_context.as_of")
    if not str(request.decision_event_id).strip() or request.decision_event_id != context.decision_id:
        raise DecisionContractError("decision_event_identity_mismatch")
    if request.state.as_of != context.as_of or request.forecast.as_of != context.as_of:
        raise DecisionContractError("state_forecast_context_asof_mismatch")
    if request.state.symbol.upper() != context.symbol.upper() or request.forecast.symbol.upper() != context.symbol.upper():
        raise DecisionContractError("state_forecast_context_symbol_mismatch")
    bindings = _check_binding_roles(request.feature_evidence, context.as_of)
    request.capital_context.validate(context.as_of)
    if request.capital_context.source != bindings["PORTFOLIO"]:
        raise DecisionContractError("capital_context_and_portfolio_feature_binding_mismatch")
    if EvidenceStatus(bindings["STATE"].status) is not EvidenceStatus.AVAILABLE:
        raise DecisionContractError("decision_state_evidence_required")
    if EvidenceStatus(bindings["FORECAST"].status) is not EvidenceStatus.AVAILABLE:
        raise DecisionContractError("decision_forecast_evidence_required")
    if EvidenceStatus(bindings["OPPORTUNITY"].status) is EvidenceStatus.AVAILABLE and bindings["OPPORTUNITY"].source_id != "DERIVED_BY_FORECAST_NATIVE_OPPORTUNITY_ENGINE":
        raise DecisionContractError("opportunity_engine_identity_mismatch")
    if not request.new_structures and not request.existing_positions:
        raise DecisionContractError("at_least_one_decision_item_required")
    for observation in request.market_observations:
        observation.validate(context.as_of)

    engine = ForecastNativeOpportunityEngine()
    opportunity = engine.characterize(context, request.state, request.forecast)
    results: list[ItemResult] = []
    seen: set[tuple[str, str]] = set()

    for item in request.new_structures:
        item_id = str(item.candidate_id).strip()
        key = ("NEW_STRUCTURE", item_id)
        if not item_id or key in seen:
            raise DecisionContractError("new_candidate_identity_missing_or_duplicate")
        seen.add(key)
        if not item.rule_compliant:
            raise DecisionContractError("new_candidate_not_rule_compliant")
        item.construction_evidence.validate(context.as_of, require_source=True)
        if item.construction_evidence.role.upper() != "RULE_COMPLIANT_CONSTRUCTION":
            raise DecisionContractError("candidate_construction_evidence_role_invalid")
        if not item.strategy_family or not item.legs:
            raise DecisionContractError("candidate_family_and_legs_required")
        for leg in item.legs:
            leg.validate()
            if not leg.contract_id.upper().startswith(context.symbol.upper() + "|"):
                raise DecisionContractError("candidate_leg_symbol_context_mismatch")
        alternatives = tuple(_validate_alternative(a, "NEW_STRUCTURE", context.as_of) for a in item.alternatives)
        if not alternatives or len({a.action for a in alternatives}) != len(alternatives):
            raise DecisionContractError("candidate_alternatives_missing_or_duplicated")
        results.append(ItemResult(item_id, "NEW_STRUCTURE", context.symbol.upper(), item.strategy_family,
                                  opportunity, alternatives, item.construction_evidence.source_id or "",
                                  item.construction_evidence.source_sha256 or "",
                                  (item.construction_evidence,)))

    for item in request.existing_positions:
        item_id = str(item.position_id).strip()
        key = ("INCUMBENT_POSITION", item_id)
        if not item_id or key in seen:
            raise DecisionContractError("incumbent_position_identity_missing_or_duplicate")
        seen.add(key)
        position_symbol = _validate_incumbent(item, context.as_of)
        if position_symbol.upper() != context.symbol.upper():
            raise DecisionContractError("incumbent_position_symbol_context_mismatch")
        if any(not leg.contract_id.upper().startswith(context.symbol.upper() + "|") for leg in item.legs):
            raise DecisionContractError("incumbent_leg_symbol_context_mismatch")
        alternatives = tuple(_validate_alternative(a, "INCUMBENT_POSITION", context.as_of) for a in item.alternatives)
        if not alternatives or len({a.action for a in alternatives}) != len(alternatives):
            raise DecisionContractError("incumbent_alternatives_missing_or_duplicated")
        results.append(ItemResult(item_id, "INCUMBENT_POSITION", context.symbol.upper(), None,
                                  opportunity, alternatives, item.snapshot_evidence.source_id or "",
                                  item.snapshot_evidence.source_sha256 or "",
                                  (item.snapshot_evidence, item.order_state_evidence,
                                   item.execution_state_evidence,
                                   *(order.evidence for order in item.orders),
                                   *(execution.evidence for execution in item.executions))))

    supported_contracts = {
        leg.contract_id
        for item in (*request.new_structures, *request.existing_positions)
        for leg in item.legs
    }
    for observation in request.market_observations:
        if observation.contract_id not in supported_contracts:
            raise DecisionContractError("market_observation_contract_not_bound_to_decision_item")

    return DecisionEvaluationResult(
        contract_id=CONTRACT_ID,
        contract_version=CONTRACT_VERSION,
        decision_event_id=request.decision_event_id,
        decision_at=context.as_of,
        feature_evidence=tuple(request.feature_evidence),
        capital_context=request.capital_context,
        market_observations=tuple(request.market_observations),
        items=tuple(results),
    )


def canonical_payload(result: DecisionEvaluationResult) -> bytes:
    """Stable JSON representation preserving types and list ordering."""
    def convert(value: Any) -> Any:
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, datetime):
            return value.isoformat()
        if is_dataclass(value):
            return {k: convert(v) for k, v in asdict(value).items()}
        if isinstance(value, Mapping):
            return {str(k): convert(value[k]) for k in sorted(value, key=str)}
        if isinstance(value, (tuple, list)):
            return [convert(x) for x in value]
        return value
    return json.dumps(convert(result), sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def result_sha256(result: DecisionEvaluationResult) -> str:
    return hashlib.sha256(canonical_payload(result)).hexdigest()
