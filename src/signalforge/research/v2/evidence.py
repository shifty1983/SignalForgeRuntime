"""Reusable, side-effect-free Research V2 identity and evidence contracts."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence


TIMING_CLASSES = (
    "PRE_DECISION",
    "DECISION_TIME",
    "CONSTRUCTION_TIME",
    "VALUATION_TIME",
    "ENTRY_EXECUTION_TIME",
    "POST_ENTRY_OBSERVATION",
    "EXIT_TIME",
    "OUTCOME_ONLY",
)
CARDINALITIES = ("one_to_one", "one_to_many", "many_to_one")
IDENTITY_TYPES = (
    "decision_event_id",
    "state_snapshot_id",
    "forecast_request_id",
    "forecast_output_id",
    "opportunity_request_id",
    "opportunity_output_id",
    "construction_request_id",
    "candidate_key",
    "system_id",
    "operator_id",
    "valuation_request_id",
    "execution_attempt_id",
    "trade_instance_id",
    "realized_path_id",
    "structure_hash",
)


def _normal(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("non-finite numbers are not canonicalizable")
        return format(value, ".17g")
    if dataclasses.is_dataclass(value):
        return _normal(dataclasses.asdict(value))
    if isinstance(value, Mapping):
        return {str(k): _normal(value[k]) for k in sorted(value, key=lambda x: str(x))}
    if isinstance(value, (list, tuple)):
        return [_normal(item) for item in value]
    return value


def canonical_json(value: Any) -> bytes:
    return json.dumps(_normal(value), ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")


def canonical_semantic_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


@dataclass(frozen=True)
class CanonicalIdentity:
    identity_type: str
    value: str
    ownership: str
    predecessor: str | None = None

    def __post_init__(self) -> None:
        if self.identity_type not in IDENTITY_TYPES:
            raise ValueError(f"unsupported identity type: {self.identity_type}")
        if self.ownership not in {"GENERATED_HERE", "INHERITED_FROM_PREDECESSOR"}:
            raise ValueError("invalid identity ownership")
        if not self.value or not isinstance(self.value, str):
            raise ValueError("identity value must be non-empty text")
        if self.ownership == "INHERITED_FROM_PREDECESSOR" and not self.predecessor:
            raise ValueError("inherited identity requires predecessor")


@dataclass(frozen=True)
class EvidenceEnvelope:
    artifact_type: str
    schema_version: str
    producer: str
    producer_version: str
    source_artifacts: tuple[str, ...]
    source_shas: tuple[str, ...]
    predecessor_authority: tuple[str, ...]
    physical_sha256: str
    semantic_hash: str
    native_grain: tuple[str, ...]
    row_count: int
    decision_date_min: str
    decision_date_max: str
    event_timestamp: str | None
    availability_timestamp: str | None
    timing_class: str
    predictor_eligible: bool | None
    lineage: tuple[tuple[str, str], ...]

    def artifact_metadata(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in dataclasses.asdict(self) if k not in {"lineage", "predictor_eligible"}}

    def row_metadata(self) -> dict[str, Any]:
        return {"lineage": dict(self.lineage), "predictor_eligible": self.predictor_eligible}


def predictor_eligible(availability_timestamp: datetime | None, cutoff: datetime) -> bool:
    if availability_timestamp is None:
        return False
    if availability_timestamp.tzinfo is None or cutoff.tzinfo is None:
        raise ValueError("eligibility timestamps must be timezone-aware")
    return availability_timestamp.astimezone(timezone.utc) <= cutoff.astimezone(timezone.utc)


def structure_hash(legs: Sequence[Mapping[str, Any]], root: str | None = None) -> str:
    ordered = []
    for index, leg in enumerate(legs):
        ordered.append({
            "leg_index": index,
            "root": root,
            "right": leg.get("right"),
            "side": leg.get("side"),
            "strike": leg.get("strike"),
            "expiration": leg.get("expiration"),
            "quantity": leg.get("quantity"),
            "multiplier": leg.get("multiplier"),
        })
    return canonical_semantic_hash(ordered)


def validate_envelope(envelope: EvidenceEnvelope, cutoff: datetime | None = None) -> list[str]:
    errors: list[str] = []
    if not envelope.artifact_type or not envelope.schema_version or not envelope.producer or not envelope.producer_version:
        errors.append("missing producer/schema envelope component")
    if envelope.timing_class not in TIMING_CLASSES:
        errors.append("unsupported timing_class")
    if envelope.row_count < 0 or not envelope.native_grain:
        errors.append("invalid row count or native grain")
    if len(envelope.source_artifacts) != len(envelope.source_shas):
        errors.append("source artifact/hash cardinality mismatch")
    if cutoff is not None and envelope.availability_timestamp is None and envelope.predictor_eligible:
        errors.append("unsupported availability cannot be predictor eligible")
    return errors


def validate_grain(declared: Sequence[str], rows: Iterable[Mapping[str, Any]]) -> list[str]:
    keys = tuple(declared)
    if not keys:
        return ["native grain is empty"]
    missing = [key for key in keys if any(key not in row for row in rows)]
    return [f"grain field missing: {key}" for key in missing]


def validate_relationship(left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]], keys: Sequence[str], cardinality: str) -> list[str]:
    if cardinality not in CARDINALITIES:
        return ["unsupported cardinality"]
    left_keys = [tuple(row.get(k) for k in keys) for row in left]
    right_keys = [tuple(row.get(k) for k in keys) for row in right]
    errors = []
    if cardinality == "one_to_one" and (len(set(left_keys)) != len(left_keys) or len(set(right_keys)) != len(right_keys)):
        errors.append("one-to-one duplicate identity")
    if cardinality == "many_to_one" and len(set(right_keys)) != len(right_keys):
        errors.append("many-to-one right-side duplicate identity")
    if cardinality == "one_to_many" and len(set(left_keys)) != len(left_keys):
        errors.append("one-to-many left-side duplicate identity")
    return errors


def validate_no_fuzzy_join(binding: Mapping[str, Any]) -> list[str]:
    forbidden = {"nearest_timestamp", "same_date", "output_similarity", "mfe_pnl_disambiguation", "operator_as_system"}
    errors = [f"fuzzy binding prohibited: {key}" for key in forbidden if binding.get(key)]
    if not binding.get("identity_fields") or not binding.get("lineage_bridge") or binding.get("cardinality") not in CARDINALITIES:
        errors.append("exact identity, lineage bridge, and declared cardinality are required")
    return errors


def validate_schema_evolution(old: int, new: int, change: str) -> list[str]:
    if change in {"identity", "grain", "breaking"} and new <= old:
        return ["identity/grain/breaking changes require a major version"]
    if change not in {"additive", "semantic", "identity", "grain", "breaking"}:
        return ["unsupported schema change"]
    return []


def value_parity(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]], economic_fields: Sequence[str]) -> list[str]:
    if len(before) != len(after):
        return ["row count mismatch"]
    errors = []
    for index, (left, right) in enumerate(zip(before, after)):
        for field in economic_fields:
            if left.get(field) != right.get(field):
                errors.append(f"row {index} economic field changed: {field}")
    return errors
