"""Pure classification rules for historical exit-lifecycle timing gaps."""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime
from typing import Any, Mapping

SCHEMA_VERSION = "signalforge_historical_exit_lifecycle_audit.v1"

CALENDAR_ALIGNMENT = "calendar_alignment_prior_trading_day_candidate"
BOUNDED_PRIOR_CLOSE = "bounded_prior_close_policy_candidate"
SAME_EXPIRATION_CESSATION = "same_expiration_quote_cessation_review"
MULTI_EXPIRATION_STATE_MACHINE = "multi_expiration_state_machine_required"
LATE_COMMON_QUOTE = "late_common_quote_policy_review"
PRICE_KIND_POLICY = "execution_price_kind_policy_required"
UNRESOLVED = "lifecycle_timing_unresolved"

SETTLEMENT_CAPABLE_STRATEGIES = frozenset({
    "long_call", "long_put", "bull_call_debit_spread", "bear_put_debit_spread",
    "call_credit_spread", "put_credit_spread", "iron_condor", "iron_butterfly",
})

@dataclass(frozen=True)
class LifecycleAuditPolicy:
    bounded_prior_close_days: int = 3
    def contract(self) -> dict[str, Any]:
        return asdict(self)


def _date(value: Any):
    text = str(value or "")[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def classify_lifecycle_row(row: Mapping[str, Any], *, policy: LifecycleAuditPolicy) -> dict[str, Any]:
    root = str(row.get("root_cause") or "")
    strategy = str(row.get("strategy") or "")
    lifecycle_type = str(row.get("lifecycle_type") or "")
    target = _date(row.get("target_exit_date"))
    gap = row.get("execution_nearest_before_days")
    try:
        gap_days = int(gap) if gap not in (None, "") else None
    except (TypeError, ValueError):
        gap_days = None
    target_weekday = target.weekday() if target else None
    target_is_weekend = target_weekday in (5, 6) if target_weekday is not None else False

    base = {
        "target_weekday": target_weekday,
        "target_is_weekend": target_is_weekend,
        "nearest_prior_common_quote_gap_days": gap_days,
        "settlement_capable_strategy": strategy in SETTLEMENT_CAPABLE_STRATEGIES,
    }
    if root == "execution_price_kind_flip_not_continuity":
        return {**base, "lifecycle_audit_category": PRICE_KIND_POLICY,
                "recommended_implementation": "define_executable_debit_credit_transition_policy"}
    if lifecycle_type == "multi_expiration":
        return {**base, "lifecycle_audit_category": MULTI_EXPIRATION_STATE_MACHINE,
                "recommended_implementation": "build_front_expiration_and_residual_back_leg_state_machine"}
    if root in {"execution_quote_after_allowed_window", "upstream_quote_after_allowed_window_not_retained"}:
        return {**base, "lifecycle_audit_category": LATE_COMMON_QUOTE,
                "recommended_implementation": "retain_excluded_and_ablate_late_close_policy_separately"}
    if root == "execution_quotes_end_before_target":
        if gap_days is not None and gap_days <= policy.bounded_prior_close_days and target_is_weekend:
            return {**base, "lifecycle_audit_category": CALENDAR_ALIGNMENT,
                    "recommended_implementation": "define_previous_trading_session_for_nontrading_target"}
        if gap_days is not None and gap_days <= policy.bounded_prior_close_days:
            return {**base, "lifecycle_audit_category": BOUNDED_PRIOR_CLOSE,
                    "recommended_implementation": "ablate_prior_common_close_up_to_three_calendar_days"}
        if strategy in SETTLEMENT_CAPABLE_STRATEGIES:
            return {**base, "lifecycle_audit_category": SAME_EXPIRATION_CESSATION,
                    "recommended_implementation": "audit_expiration_settlement_as_distinct_lifecycle_not_target_quote_imputation"}
    return {**base, "lifecycle_audit_category": UNRESOLVED,
            "recommended_implementation": "manual_lifecycle_rule_review"}
