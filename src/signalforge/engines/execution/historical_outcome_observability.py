"""Classification contract for historical executable-outcome observability.

This module is intentionally independent of artifact I/O.  It defines the
row-level categories and fail-closed training-eligibility rules used before
walk-forward expectancy may consume executable historical outcomes.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import Any, Mapping, Sequence

SCHEMA_VERSION = "signalforge_historical_outcome_observability.v1"

COMPLETE_EXISTING = "complete_existing_executable_outcome"
COMPLETE_RECOVERED = "complete_recovered_extended_common_quote"
RIGHT_CENSORED = "right_censored_by_dataset_end"
INVALID_CONSTRUCTION_HORIZON = "invalid_construction_horizon"
RECOVERABLE_EXTENDED_QUOTE_GAP = "recoverable_extended_common_quote_gap"
LATE_QUOTE_GAP = "late_quote_gap_not_training_eligible"
NO_QUOTE_BEFORE_EXPIRATION = "no_common_quote_before_expiration"
ASYNCHRONOUS_QUOTES_ONLY = "asynchronous_leg_quotes_without_common_date"
MISSING_OPTION_HISTORY = "missing_option_quote_history"
EXECUTION_PRICE_KIND_FLIP = "execution_price_kind_flip"
INVALID_RISK_DENOMINATOR = "invalid_or_near_zero_executable_risk_denominator"
MISSING_DECISION_OR_HORIZON = "missing_decision_date_or_holding_period"
QUOTE_DISCONTINUITY_UNRESOLVED = "quote_discontinuity_unresolved"
INVALID_BID_ASK_QUOTE = "invalid_or_crossed_bid_ask_quote"
OTHER_PARTIAL = "other_partial_outcome"

TRAINING_ELIGIBLE_CATEGORIES = frozenset({COMPLETE_EXISTING, COMPLETE_RECOVERED})


@dataclass(frozen=True)
class OutcomeObservabilityPolicy:
    original_search_days: int = 10
    recovery_extension_days: int = 5
    minimum_executable_risk_capital_dollars: float = 1.0

    def validate(self) -> None:
        if self.original_search_days < 0:
            raise ValueError("original_search_days must be nonnegative")
        if self.recovery_extension_days < 0:
            raise ValueError("recovery_extension_days must be nonnegative")
        if (
            not math.isfinite(self.minimum_executable_risk_capital_dollars)
            or self.minimum_executable_risk_capital_dollars <= 0
        ):
            raise ValueError("minimum_executable_risk_capital_dollars must be positive")

    def contract(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


def parse_date(value: Any) -> date | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def earliest_expiration(selected_legs: Sequence[Mapping[str, Any]]) -> date | None:
    expirations = [parse_date(leg.get("expiration")) for leg in selected_legs]
    valid = [value for value in expirations if value is not None]
    return min(valid) if valid else None


def target_exit_date(row: Mapping[str, Any]) -> date | None:
    explicit = parse_date(row.get("target_exit_date"))
    if explicit is not None:
        return explicit
    decision = parse_date(row.get("decision_date") or row.get("date"))
    horizon = number(row.get("holding_period_days"))
    if decision is None or horizon is None or not float(horizon).is_integer():
        return None
    return decision + timedelta(days=int(horizon))


def risk_capital_dollars(row: Mapping[str, Any]) -> float | None:
    direct = number(row.get("executable_risk_capital_per_contract_dollars"))
    if direct is not None:
        return direct
    policy_id = str(row.get("training_execution_policy_id") or "").strip()
    outcomes = row.get("execution_policy_outcomes") or {}
    if isinstance(outcomes, Mapping) and policy_id:
        policy = outcomes.get(policy_id) or {}
        if isinstance(policy, Mapping):
            direct = number(policy.get("executable_risk_capital_per_contract_dollars"))
            if direct is not None:
                return direct
    points = number(row.get("risk_capital"))
    return points * 100.0 if points is not None else None


def classify_existing_row(
    row: Mapping[str, Any],
    *,
    policy: OutcomeObservabilityPolicy,
) -> dict[str, Any] | None:
    """Classify rows whose existing state is decisive without quote search."""
    policy.validate()
    state = str(row.get("data_state") or "").strip()
    if state == "complete":
        risk = risk_capital_dollars(row)
        eligible = risk is not None and risk >= policy.minimum_executable_risk_capital_dollars
        return {
            "observability_category": COMPLETE_EXISTING if eligible else INVALID_RISK_DENOMINATOR,
            "training_eligible": eligible,
            "executable_risk_capital_per_contract_dollars": risk,
        }
    if state == "partial_bid_ask_quote_missing":
        return {
            "observability_category": INVALID_BID_ASK_QUOTE,
            "training_eligible": False,
        }
    if state == "partial_execution_price_kind_flip":
        return {
            "observability_category": EXECUTION_PRICE_KIND_FLIP,
            "training_eligible": False,
        }
    if "risk_capital" in state or "denominator" in state:
        return {
            "observability_category": INVALID_RISK_DENOMINATOR,
            "training_eligible": False,
            "executable_risk_capital_per_contract_dollars": risk_capital_dollars(row),
        }
    return None


def classify_quote_missing_context(
    row: Mapping[str, Any],
    *,
    dataset_max_date: date | None,
    common_quote_dates_after_target: Sequence[date],
    every_leg_has_history: bool,
    every_leg_has_post_target_quote: bool,
    policy: OutcomeObservabilityPolicy,
) -> dict[str, Any]:
    """Classify a quote-missing row from deterministic observability facts.

    `common_quote_dates_after_target` must contain dates on which every leg has
    a valid quote.  Recovery itself is performed by the adapter only after this
    function identifies a date inside the bounded extension window.
    """
    policy.validate()
    target = target_exit_date(row)
    legs = [leg for leg in row.get("selected_legs") or [] if isinstance(leg, Mapping)]
    expiration = earliest_expiration(legs)
    if target is None:
        return {"observability_category": MISSING_DECISION_OR_HORIZON, "training_eligible": False}
    if expiration is not None and target > expiration:
        return {
            "observability_category": INVALID_CONSTRUCTION_HORIZON,
            "training_eligible": False,
            "target_exit_date": target.isoformat(),
            "earliest_expiration": expiration.isoformat(),
        }
    original_end = target + timedelta(days=policy.original_search_days)
    recovery_end = original_end + timedelta(days=policy.recovery_extension_days)
    if expiration is not None:
        recovery_end = min(recovery_end, expiration)
    if dataset_max_date is not None and dataset_max_date < min(original_end, expiration or original_end):
        return {
            "observability_category": RIGHT_CENSORED,
            "training_eligible": False,
            "target_exit_date": target.isoformat(),
            "dataset_max_date": dataset_max_date.isoformat(),
            "original_search_end_date": original_end.isoformat(),
        }
    if not every_leg_has_history:
        return {"observability_category": MISSING_OPTION_HISTORY, "training_eligible": False}

    dates = sorted(set(common_quote_dates_after_target))
    extended = [value for value in dates if original_end < value <= recovery_end]
    if extended:
        return {
            "observability_category": RECOVERABLE_EXTENDED_QUOTE_GAP,
            "training_eligible": False,
            "recovery_quote_date": extended[0].isoformat(),
            "target_exit_date": target.isoformat(),
            "original_search_end_date": original_end.isoformat(),
            "recovery_search_end_date": recovery_end.isoformat(),
        }
    later = [value for value in dates if value > recovery_end and (expiration is None or value <= expiration)]
    if later:
        return {
            "observability_category": LATE_QUOTE_GAP,
            "training_eligible": False,
            "first_late_common_quote_date": later[0].isoformat(),
            "target_exit_date": target.isoformat(),
            "recovery_search_end_date": recovery_end.isoformat(),
        }
    if every_leg_has_post_target_quote:
        return {
            "observability_category": ASYNCHRONOUS_QUOTES_ONLY,
            "training_eligible": False,
            "target_exit_date": target.isoformat(),
        }
    if expiration is not None and dataset_max_date is not None and dataset_max_date >= expiration:
        return {
            "observability_category": NO_QUOTE_BEFORE_EXPIRATION,
            "training_eligible": False,
            "target_exit_date": target.isoformat(),
            "earliest_expiration": expiration.isoformat(),
        }
    return {
        "observability_category": QUOTE_DISCONTINUITY_UNRESOLVED,
        "training_eligible": False,
        "target_exit_date": target.isoformat(),
        "dataset_max_date": dataset_max_date.isoformat() if dataset_max_date else None,
        "earliest_expiration": expiration.isoformat() if expiration else None,
    }
