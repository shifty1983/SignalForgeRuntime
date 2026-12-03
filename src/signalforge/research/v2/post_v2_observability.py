"""Additive P0 post-V2 research observability contracts.

The contracts in this module describe research evidence around production rows.
They do not select, reorder, price, execute, or mutate economic records.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping, Sequence

from .evidence import canonical_semantic_hash, structure_hash, value_parity


FIELD_ROLES = (
    "PRE_DECISION_PREDICTOR_ELIGIBLE",
    "DECISION_OUTPUT",
    "ENTRY_TIME_INPUT",
    "POST_ENTRY_INPUT",
    "COUNTERFACTUAL_RESPONSE_ONLY",
    "ACTUAL_EXECUTION_ONLY",
    "OUTCOME_ONLY",
    "METADATA_ONLY",
)
DECISION_CUTS = (
    "PRE_CONSTRUCTION_DECISION_FREEZE",
    "ENTRY_DECISION_CUTOFF",
    "POST_ENTRY_MANAGEMENT_CUTOFF",
)
REQUIRED_CANDIDATE_FIELDS = (
    "decision_event_id", "construction_request_id", "candidate_key", "system_id",
    "operator_id", "structure_hash", "horizon_days", "exact_legs",
    "candidate_eligibility_state",
)
REQUIRED_DISPOSITION_FIELDS = (
    "candidate_key", "decision_event_id", "selected", "disposition", "stage",
    "reason", "predecessor_identity",
)


@dataclass(frozen=True)
class CandidateDisposition:
    candidate_key: str
    decision_event_id: str
    selected: bool
    disposition: str
    stage: str
    reason: str
    predecessor_identity: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_key": self.candidate_key,
            "decision_event_id": self.decision_event_id,
            "selected": self.selected,
            "disposition": self.disposition,
            "stage": self.stage,
            "reason": self.reason,
            "predecessor_identity": self.predecessor_identity,
        }


@dataclass(frozen=True)
class CounterfactualObservation:
    """Metadata-only future branch skeleton; it carries no economics."""

    candidate_key: str
    decision_event_id: str
    role_class: str = "COUNTERFACTUAL_RESPONSE_ONLY"
    actual_execution: bool = False

    def __post_init__(self) -> None:
        if self.role_class != "COUNTERFACTUAL_RESPONSE_ONLY":
            raise ValueError("counterfactual role is fixed")
        if self.actual_execution:
            raise ValueError("counterfactual cannot be actual execution")


def canonical_candidate_identity(row: Mapping[str, Any]) -> dict[str, Any]:
    missing = [key for key in REQUIRED_CANDIDATE_FIELDS if key not in row]
    if missing:
        raise ValueError("missing candidate fields: " + ",".join(missing))
    if not all(str(row[key]) for key in REQUIRED_CANDIDATE_FIELDS if key != "exact_legs"):
        raise ValueError("candidate identity contains an empty field")
    if int(row["horizon_days"]) <= 0:
        raise ValueError("horizon_days must be positive")
    return {key: row[key] for key in REQUIRED_CANDIDATE_FIELDS}


def overlay_candidate_metadata(
    row: Mapping[str, Any],
    *,
    decision_event_id: str,
    construction_request_id: str,
    structure_hash_value: str,
) -> dict[str, Any]:
    """Return an additive research view without changing the source row."""
    if not decision_event_id or not construction_request_id or not structure_hash_value:
        raise ValueError("candidate lineage is incomplete")
    output = dict(row)
    output.update({
        "decision_event_id": decision_event_id,
        "construction_request_id": construction_request_id,
        "structure_hash": structure_hash_value,
    })
    return output


def validate_candidate_dispositions(
    candidates: Sequence[Mapping[str, Any]],
    dispositions: Sequence[Mapping[str, Any]],
) -> list[str]:
    errors: list[str] = []
    candidate_keys = [str(row.get("candidate_key", "")) for row in candidates]
    disposition_keys = [str(row.get("candidate_key", "")) for row in dispositions]
    if len(candidate_keys) != len(set(candidate_keys)):
        errors.append("duplicate_candidate_identity")
    if len(disposition_keys) != len(set(disposition_keys)):
        errors.append("duplicate_disposition")
    if set(candidate_keys) != set(disposition_keys):
        errors.append("candidate_disposition_cardinality_mismatch")
    by_key = {str(row.get("candidate_key")): row for row in candidates}
    for row in dispositions:
        missing = [key for key in REQUIRED_DISPOSITION_FIELDS if key not in row]
        if missing:
            errors.append("disposition_missing_fields:" + ",".join(missing))
            continue
        candidate = by_key.get(str(row["candidate_key"]))
        if candidate is None:
            errors.append("disposition_without_candidate")
            continue
        if str(row["decision_event_id"]) != str(candidate.get("decision_event_id")):
            errors.append("disposition_decision_lineage_mismatch")
        if str(row["predecessor_identity"]) != str(row["candidate_key"]):
            errors.append("disposition_predecessor_identity_mismatch")
    return sorted(set(errors))


def validate_field_role(role: str, *, timing_class: str, predictor_eligible: bool) -> list[str]:
    errors: list[str] = []
    if role not in FIELD_ROLES:
        errors.append("unknown_field_role")
    if predictor_eligible and role != "PRE_DECISION_PREDICTOR_ELIGIBLE":
        errors.append("role_promoted_to_predictor")
    if role == "OUTCOME_ONLY" and predictor_eligible:
        errors.append("outcome_predictor_leakage")
    if role == "POST_ENTRY_INPUT" and timing_class in {"PRE_DECISION", "DECISION_TIME"}:
        errors.append("post_entry_promoted_pre_decision")
    return errors


def validate_decision_cut(cut: str) -> list[str]:
    return [] if cut in DECISION_CUTS else ["unknown_decision_cut"]


def deterministic_observability_hash(value: Any) -> str:
    return canonical_semantic_hash(value)


def parity_errors(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]], economic_fields: Sequence[str]) -> list[str]:
    return value_parity(before, after, economic_fields)


__all__ = [
    "CandidateDisposition", "CounterfactualObservation", "DECISION_CUTS",
    "FIELD_ROLES", "REQUIRED_CANDIDATE_FIELDS", "REQUIRED_DISPOSITION_FIELDS",
    "canonical_candidate_identity", "deterministic_observability_hash",
    "overlay_candidate_metadata", "parity_errors", "structure_hash",
    "validate_candidate_dispositions", "validate_decision_cut", "validate_field_role",
]
