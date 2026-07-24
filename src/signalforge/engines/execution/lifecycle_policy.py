from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Iterable, Mapping, Optional, Sequence

SCHEMA_VERSION = "signalforge_lifecycle_policy_contract.v1"


class LifecycleKind(str, Enum):
    SCHEDULED_CLOSE_COMMON_DATE = "scheduled_close_common_date"
    HOLD_TO_EXPIRATION_PROXY = "hold_to_expiration_proxy"
    CALENDAR_CLOSE_BEFORE_FRONT_EXPIRY = "calendar_close_before_front_expiry"
    CALENDAR_FRONT_EXPIRY_THEN_CLOSE_BACK_LEG = (
        "calendar_front_expiry_then_close_back_leg"
    )
    DIAGONAL_CLOSE_BEFORE_FRONT_EXPIRY = "diagonal_close_before_front_expiry"
    DIAGONAL_FRONT_EXPIRY_THEN_CLOSE_BACK_OR_ROLL = (
        "diagonal_front_expiry_then_close_back_or_roll"
    )


class QuoteDateRule(str, Enum):
    EXACT_TARGET_COMMON_DATE = "exact_target_common_date"
    TARGET_THROUGH_BOUNDED_FORWARD_COMMON_DATE = (
        "target_through_bounded_forward_common_date"
    )
    FIRST_TRIGGER_COMMON_DATE = "first_trigger_common_date"
    EXPIRATION_EVENT = "expiration_event"
    MULTI_STAGE_STATE_MACHINE = "multi_stage_state_machine"


class SettlementSource(str, Enum):
    NONE = "none"
    OFFICIAL_SETTLEMENT = "official_settlement"
    UNDERLYING_EXPIRATION_CLOSE_PROXY = "underlying_expiration_close_proxy"


class LifecycleAuthorization(str, Enum):
    TRAINING_AUTHORIZED = "training_authorized"
    RESEARCH_ONLY = "research_only"
    CONTRACT_ONLY = "contract_only"


class OutcomeCardinality(str, Enum):
    ONE_PER_ENTRY_POLICY = "one_per_entry_policy"


@dataclass(frozen=True)
class StageContract:
    stage_id: str
    event: str
    valuation_rule: str
    required_positions: tuple[str, ...] = ()
    closes_positions: tuple[str, ...] = ()
    opens_positions: tuple[str, ...] = ()
    requires_common_quote_date: bool = True
    permits_assignment: bool = False
    permits_roll: bool = False

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.stage_id.strip():
            errors.append("stage_id_required")
        if not self.event.strip():
            errors.append("stage_event_required")
        if not self.valuation_rule.strip():
            errors.append("stage_valuation_rule_required")
        if self.permits_roll and not self.opens_positions:
            errors.append("roll_stage_requires_open_positions")
        return errors


@dataclass(frozen=True)
class LifecyclePolicyContract:
    policy_id: str
    lifecycle_kind: LifecycleKind
    authorization: LifecycleAuthorization
    strategy_scopes: tuple[str, ...]
    quote_date_rule: QuoteDateRule
    fill_policy_id: str
    fee_policy_id: str
    outcome_cardinality: OutcomeCardinality = OutcomeCardinality.ONE_PER_ENTRY_POLICY
    requires_common_package_date: bool = True
    max_prior_calendar_days: int = 0
    max_forward_calendar_days: int = 0
    settlement_source: SettlementSource = SettlementSource.NONE
    stages: tuple[StageContract, ...] = ()
    assignment_policy: str = "not_modeled"
    roll_policy: str = "not_modeled"
    availability_rule: str = "outcome_available_strictly_before_scored_decision_date"
    valid_outcome_states: tuple[str, ...] = ("complete",)
    excluded_outcome_states: tuple[str, ...] = (
        "invalid_quote",
        "missing_common_quote_date",
        "unmodeled_lifecycle",
        "invalid_risk_capital",
    )
    negative_outcomes_retained: bool = True
    official_settlement_claimed: bool = False
    notes: tuple[str, ...] = ()
    schema_version: str = SCHEMA_VERSION

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.policy_id.strip():
            errors.append("policy_id_required")
        if ".v" not in self.policy_id:
            errors.append("policy_id_must_be_versioned")
        if not self.strategy_scopes:
            errors.append("strategy_scope_required")
        if not self.fill_policy_id.strip():
            errors.append("fill_policy_id_required")
        if not self.fee_policy_id.strip():
            errors.append("fee_policy_id_required")
        if self.max_prior_calendar_days < 0 or self.max_forward_calendar_days < 0:
            errors.append("quote_window_must_be_nonnegative")
        if self.outcome_cardinality != OutcomeCardinality.ONE_PER_ENTRY_POLICY:
            errors.append("outcome_cardinality_must_be_one_per_entry_policy")
        if not self.negative_outcomes_retained:
            errors.append("negative_outcomes_must_be_retained")
        if "strictly_before" not in self.availability_rule:
            errors.append("availability_rule_must_be_prior_only")

        expiration_kinds = {
            LifecycleKind.HOLD_TO_EXPIRATION_PROXY,
            LifecycleKind.CALENDAR_FRONT_EXPIRY_THEN_CLOSE_BACK_LEG,
            LifecycleKind.DIAGONAL_FRONT_EXPIRY_THEN_CLOSE_BACK_OR_ROLL,
        }
        if self.lifecycle_kind in expiration_kinds and self.settlement_source == SettlementSource.NONE:
            errors.append("expiration_lifecycle_requires_settlement_source")
        if self.settlement_source == SettlementSource.UNDERLYING_EXPIRATION_CLOSE_PROXY:
            if self.authorization == LifecycleAuthorization.TRAINING_AUTHORIZED:
                errors.append("expiration_close_proxy_cannot_be_training_authorized")
            if self.official_settlement_claimed:
                errors.append("proxy_cannot_claim_official_settlement")
        if self.settlement_source == SettlementSource.OFFICIAL_SETTLEMENT:
            if not self.official_settlement_claimed:
                errors.append("official_settlement_source_requires_claim_flag")
        elif self.official_settlement_claimed:
            errors.append("official_settlement_claim_without_official_source")

        multi_stage_kinds = {
            LifecycleKind.CALENDAR_FRONT_EXPIRY_THEN_CLOSE_BACK_LEG,
            LifecycleKind.DIAGONAL_FRONT_EXPIRY_THEN_CLOSE_BACK_OR_ROLL,
        }
        if self.lifecycle_kind in multi_stage_kinds:
            if self.quote_date_rule != QuoteDateRule.MULTI_STAGE_STATE_MACHINE:
                errors.append("multi_stage_lifecycle_requires_state_machine_rule")
            if len(self.stages) < 2:
                errors.append("multi_stage_lifecycle_requires_two_or_more_stages")
        if self.quote_date_rule == QuoteDateRule.MULTI_STAGE_STATE_MACHINE and not self.stages:
            errors.append("state_machine_rule_requires_stages")

        if self.roll_policy != "not_modeled":
            if not any(stage.permits_roll for stage in self.stages):
                errors.append("roll_policy_requires_explicit_roll_stage")
        if self.assignment_policy != "not_modeled":
            if not any(stage.permits_assignment for stage in self.stages):
                errors.append("assignment_policy_requires_explicit_assignment_stage")

        for stage in self.stages:
            errors.extend(f"{stage.stage_id}:{item}" for item in stage.validate())
        stage_ids = [stage.stage_id for stage in self.stages]
        if len(stage_ids) != len(set(stage_ids)):
            errors.append("stage_ids_must_be_unique")

        return sorted(set(errors))

    @property
    def is_valid(self) -> bool:
        return not self.validate()

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["lifecycle_kind"] = self.lifecycle_kind.value
        payload["authorization"] = self.authorization.value
        payload["quote_date_rule"] = self.quote_date_rule.value
        payload["outcome_cardinality"] = self.outcome_cardinality.value
        payload["settlement_source"] = self.settlement_source.value
        return payload


@dataclass(frozen=True)
class LifecycleOutcomeIdentity:
    entry_id: str
    policy_id: str

    def stable_id(self) -> str:
        material = json.dumps(
            {"entry_id": self.entry_id, "policy_id": self.policy_id},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return "lifecycle_outcome_" + hashlib.sha256(material).hexdigest()[:24]


@dataclass(frozen=True)
class LifecycleOutcomeRecord:
    entry_id: str
    policy_id: str
    strategy: str
    symbol: str
    decision_date: str
    outcome_availability_date: str
    adjusted_return: Optional[float]
    data_state: str
    exclusion_reason: str = ""
    outcome_date: str = ""
    leg_quote_dates: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def outcome_id(self) -> str:
        return LifecycleOutcomeIdentity(self.entry_id, self.policy_id).stable_id()

    def validate_against(self, contract: LifecyclePolicyContract) -> list[str]:
        errors: list[str] = []
        if self.policy_id != contract.policy_id:
            errors.append("outcome_policy_id_mismatch")
        if not self.entry_id.strip():
            errors.append("entry_id_required")
        if not self.strategy.strip():
            errors.append("strategy_required")
        if not self.decision_date:
            errors.append("decision_date_required")
        if not self.outcome_availability_date:
            errors.append("outcome_availability_date_required")
        if self.data_state in contract.valid_outcome_states:
            if self.adjusted_return is None or not math.isfinite(float(self.adjusted_return)):
                errors.append("valid_outcome_requires_finite_return")
            if self.exclusion_reason:
                errors.append("valid_outcome_cannot_have_exclusion_reason")
            if contract.requires_common_package_date and len(set(self.leg_quote_dates)) > 1:
                errors.append("valid_outcome_requires_common_package_date")
        else:
            if not self.exclusion_reason:
                errors.append("excluded_outcome_requires_reason")
        return sorted(set(errors))


def validate_unique_outcomes(
    outcomes: Iterable[LifecycleOutcomeRecord],
) -> list[str]:
    seen: set[tuple[str, str]] = set()
    errors: list[str] = []
    for row in outcomes:
        key = (row.entry_id, row.policy_id)
        if key in seen:
            errors.append(f"duplicate_entry_policy:{row.entry_id}:{row.policy_id}")
        seen.add(key)
    return sorted(set(errors))


def default_lifecycle_policy_catalog() -> tuple[LifecyclePolicyContract, ...]:
    scheduled = LifecyclePolicyContract(
        policy_id="scheduled_close_common_date.planning_25pct_fees.v1",
        lifecycle_kind=LifecycleKind.SCHEDULED_CLOSE_COMMON_DATE,
        authorization=LifecycleAuthorization.TRAINING_AUTHORIZED,
        strategy_scopes=("same_expiration",),
        quote_date_rule=QuoteDateRule.TARGET_THROUGH_BOUNDED_FORWARD_COMMON_DATE,
        fill_policy_id="planning_25pct_adverse_half_spread_fees_v1",
        fee_policy_id="per_contract_leg_side_075_min_leg_order_100_v1",
        requires_common_package_date=True,
        max_prior_calendar_days=0,
        max_forward_calendar_days=10,
        settlement_source=SettlementSource.NONE,
        notes=(
            "One common all-leg package date per entry.",
            "Every finite positive, zero, and negative return is retained.",
        ),
    )
    expiration_proxy = LifecyclePolicyContract(
        policy_id="hold_to_expiration_underlying_close_proxy.planning_entry_fees.v1",
        lifecycle_kind=LifecycleKind.HOLD_TO_EXPIRATION_PROXY,
        authorization=LifecycleAuthorization.RESEARCH_ONLY,
        strategy_scopes=("same_expiration",),
        quote_date_rule=QuoteDateRule.EXPIRATION_EVENT,
        fill_policy_id="planning_25pct_adverse_half_spread_entry_only_v1",
        fee_policy_id="entry_side_per_contract_leg_side_075_min_leg_order_100_v1",
        requires_common_package_date=False,
        settlement_source=SettlementSource.UNDERLYING_EXPIRATION_CLOSE_PROXY,
        notes=(
            "Research proxy only; not official settlement.",
            "Must remain separate from scheduled-close outcomes.",
        ),
    )
    calendar_before_front = LifecyclePolicyContract(
        policy_id="calendar_close_before_front_expiry_common_date.planning_25pct_fees.v1",
        lifecycle_kind=LifecycleKind.CALENDAR_CLOSE_BEFORE_FRONT_EXPIRY,
        authorization=LifecycleAuthorization.CONTRACT_ONLY,
        strategy_scopes=("calendar_spread",),
        quote_date_rule=QuoteDateRule.EXACT_TARGET_COMMON_DATE,
        fill_policy_id="planning_25pct_adverse_half_spread_fees_v1",
        fee_policy_id="per_contract_leg_side_075_min_leg_order_100_v1",
        requires_common_package_date=True,
        settlement_source=SettlementSource.NONE,
        notes=("Implementation pending exit-path audit.",),
    )
    diagonal_before_front = LifecyclePolicyContract(
        policy_id="diagonal_close_before_front_expiry_common_date.planning_25pct_fees.v1",
        lifecycle_kind=LifecycleKind.DIAGONAL_CLOSE_BEFORE_FRONT_EXPIRY,
        authorization=LifecycleAuthorization.CONTRACT_ONLY,
        strategy_scopes=("diagonal_spread",),
        quote_date_rule=QuoteDateRule.EXACT_TARGET_COMMON_DATE,
        fill_policy_id="planning_25pct_adverse_half_spread_fees_v1",
        fee_policy_id="per_contract_leg_side_075_min_leg_order_100_v1",
        requires_common_package_date=True,
        settlement_source=SettlementSource.NONE,
        notes=("Implementation pending exit-path audit.",),
    )
    return scheduled, expiration_proxy, calendar_before_front, diagonal_before_front


def validate_policy_catalog(
    catalog: Sequence[LifecyclePolicyContract],
) -> list[str]:
    errors: list[str] = []
    ids = [contract.policy_id for contract in catalog]
    if len(ids) != len(set(ids)):
        errors.append("policy_ids_must_be_unique")
    for contract in catalog:
        errors.extend(f"{contract.policy_id}:{item}" for item in contract.validate())
    return sorted(set(errors))
