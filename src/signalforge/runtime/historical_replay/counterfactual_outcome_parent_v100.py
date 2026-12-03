"""Immutable parent and reason-coded child records for counterfactual outcomes.

This contract is deliberately independent of the selected-trade Stage15 outcome
consumer. It does not choose a horizon, infer a fill, or assign a return.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from typing import Any, Iterable


SCHEMA_VERSION = "counterfactual-outcome-parent/1.0.0"
HORIZON_POLICIES = {"FIXED_ELAPSED_DAYS", "STRATEGY_RULE_EVENT_TIME", "EXPIRATION_SETTLEMENT"}
ENTRY_STATES = {"AVAILABLE_MODELED", "MISSING", "INVALID"}
CONTRACT_STATES = {"VERIFIED_STANDARD", "VERIFIED_ADJUSTED", "UNRESOLVED", "INVALID"}


class ParentContractError(ValueError):
    pass


def horizon_target_timestamp(decision_timestamp: str, elapsed_calendar_days: int) -> datetime:
    """Return the UTC instant exactly N calendar days after a zoned decision time."""
    if isinstance(elapsed_calendar_days, bool) or not isinstance(elapsed_calendar_days, int) or elapsed_calendar_days <= 0:
        raise ParentContractError("elapsed_calendar_days_must_be_positive_integer")
    try:
        start = datetime.fromisoformat(decision_timestamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ParentContractError("decision_timestamp_invalid") from exc
    if start.tzinfo is None or start.utcoffset() is None:
        raise ParentContractError("decision_timestamp_timezone_required")
    return start.astimezone(timezone.utc) + timedelta(days=elapsed_calendar_days)


def select_observation_at_or_before(observations: Iterable[dict[str, Any]], target_timestamp: datetime) -> dict[str, Any] | None:
    """Select the last observed quote no later than target; never look forward.

    The caller must separately apply an accepted quote freshness and leg-sync
    policy before calling a structure complete.
    """
    if target_timestamp.tzinfo is None or target_timestamp.utcoffset() is None:
        raise ParentContractError("target_timestamp_timezone_required")
    eligible = []
    for row in observations:
        raw = row.get("timestamp")
        if not raw:
            continue
        try:
            timestamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            continue
        if timestamp.astimezone(timezone.utc) <= target_timestamp.astimezone(timezone.utc):
            eligible.append((timestamp, row))
    return max(eligible, key=lambda item: item[0])[1] if eligible else None


def classify_horizon_evidence(
    *, target_timestamp: datetime, expirations: Iterable[str],
    source_complete_through: datetime | None, selected_leg_observations: int,
) -> str:
    """Classify policy boundaries without fabricating an economic outcome."""
    if target_timestamp.tzinfo is None or target_timestamp.utcoffset() is None:
        raise ParentContractError("target_timestamp_timezone_required")
    exp_dates = []
    try:
        exp_dates = [date.fromisoformat(str(value)[:10]) for value in expirations]
    except ValueError as exc:
        raise ParentContractError("expiration_date_invalid") from exc
    if not exp_dates:
        return "CONTRACT_EXPIRATION_UNAVAILABLE"
    if any(datetime.combine(exp, datetime.min.time(), tzinfo=timezone.utc) <= target_timestamp.astimezone(timezone.utc) for exp in exp_dates):
        return "EXPIRATION_LIFECYCLE_REQUIRED"
    if source_complete_through is not None:
        if source_complete_through.tzinfo is None or source_complete_through.utcoffset() is None:
            raise ParentContractError("source_boundary_timezone_required")
        if source_complete_through.astimezone(timezone.utc) < target_timestamp.astimezone(timezone.utc):
            return "RIGHT_CENSORED"
    if selected_leg_observations <= 0:
        return "MISSING_FUTURE_MARKET_DATA"
    return "MARK_OBSERVATION_CANDIDATE"


def _canonical_sha(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class OutcomePolicy:
    policy_id: str
    policy_type: str
    horizon_days: int | None
    lifecycle_policy_id: str
    authority_id: str

    def validate(self) -> None:
        if not self.policy_id or self.policy_type not in HORIZON_POLICIES:
            raise ParentContractError("outcome_policy_identity_invalid")
        if self.policy_type == "FIXED_ELAPSED_DAYS":
            if isinstance(self.horizon_days, bool) or not isinstance(self.horizon_days, int) or self.horizon_days <= 0:
                raise ParentContractError("fixed_horizon_must_be_explicit_positive_days")
        elif self.horizon_days is not None:
            raise ParentContractError("non_fixed_policy_must_not_claim_fixed_horizon")
        if not self.lifecycle_policy_id or not self.authority_id:
            raise ParentContractError("outcome_policy_authority_required")


def build_candidate_parent(
    candidate: dict[str, Any], *, decision_date: str, source_archive_sha256: str,
    entry_state: str, contract_state: str, evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bind an unchanged construction identity and record entry/contract gaps."""
    if not candidate.get("candidate_key"):
        raise ParentContractError("candidate_key_required")
    try:
        date.fromisoformat(decision_date)
    except (TypeError, ValueError) as exc:
        raise ParentContractError("decision_date_invalid") from exc
    if len(source_archive_sha256) != 64 or any(c not in "0123456789abcdef" for c in source_archive_sha256.lower()):
        raise ParentContractError("source_archive_sha256_invalid")
    if entry_state not in ENTRY_STATES or contract_state not in CONTRACT_STATES:
        raise ParentContractError("candidate_evidence_state_invalid")
    # Hash source identity fields as supplied; no Stage06 candidate mutation.
    identity = {
        "decision_date": decision_date,
        "candidate_key": str(candidate["candidate_key"]),
        "strategy_family": candidate.get("strategy_family", candidate.get("strategy")),
        "construction_row_sha256": _canonical_sha(candidate),
        "source_archive_sha256": source_archive_sha256.lower(),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "COUNTERFACTUAL_CANDIDATE_PARENT",
        "identity": identity,
        "structure_identity": {
            "legs": candidate.get("legs", candidate.get("construction_reference", {}).get("legs")),
            "immutable": True,
        },
        "entry_evidence": {"state": entry_state, "reason_code": None if entry_state == "AVAILABLE_MODELED" else f"ENTRY_{entry_state}", **(evidence or {})},
        "contract_evidence": {"state": contract_state, "reason_code": None if contract_state.startswith("VERIFIED_") else f"CONTRACT_{contract_state}"},
        "outcomes": [],
        "parent_disposition": "PENDING_POLICY" if entry_state == "AVAILABLE_MODELED" and contract_state.startswith("VERIFIED_") else "PRESERVED_INELIGIBLE_WITH_EVIDENCE_GAP",
    }


def build_outcome_child(parent: dict[str, Any], policy: OutcomePolicy, *,
                        outcome_availability_timestamp: str | None = None,
                        censoring_status: str = "NOT_EVALUATED",
                        reason_code: str | None = None,
                        valuation_method: str = "UNASSIGNED",
                        result: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a distinct horizon/policy child; unavailable results remain null."""
    policy.validate()
    identity = parent["identity"]
    if result and (parent["entry_evidence"]["state"] != "AVAILABLE_MODELED" or not parent["contract_evidence"]["state"].startswith("VERIFIED_")):
        raise ParentContractError("cannot_attach_return_without_entry_and_contract_evidence")
    if result is None and not reason_code:
        reason_code = "OWNER_HORIZON_OR_POLICY_DECISION_REQUIRED"
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "COUNTERFACTUAL_OUTCOME_CHILD",
        "identity": {**identity, "outcome_policy_id": policy.policy_id, "horizon_days": policy.horizon_days},
        "policy": {"policy_type": policy.policy_type, "lifecycle_policy_id": policy.lifecycle_policy_id, "authority_id": policy.authority_id},
        "entry_availability": parent["entry_evidence"]["state"],
        "outcome_availability_timestamp": outcome_availability_timestamp,
        "censoring_status": censoring_status,
        "reason_code": reason_code,
        "valuation_method": valuation_method,
        "result": result,
    }


def attach_outcomes(parent: dict[str, Any], policies: Iterable[OutcomePolicy]) -> dict[str, Any]:
    """Return a copy with separately keyed children; never mutate candidate data."""
    children = [build_outcome_child(parent, policy) for policy in policies]
    keys = [(x["identity"]["outcome_policy_id"], x["identity"]["horizon_days"]) for x in children]
    if len(keys) != len(set(keys)):
        raise ParentContractError("duplicate_outcome_policy_horizon")
    result = dict(parent)
    result["outcomes"] = children
    result["parent_disposition"] = "PENDING_OWNER_POLICY" if children and all(x["reason_code"] == "OWNER_HORIZON_OR_POLICY_DECISION_REQUIRED" for x in children) else parent["parent_disposition"]
    return result
