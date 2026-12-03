"""Canonical, fail-closed Research V2 provenance envelope and validator."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

from .evidence import TIMING_CLASSES, canonical_json, canonical_semantic_hash


AUTHORITY_CLASSES = (
    "COMPLETE",
    "PARTIAL",
    "MISSING",
    "DERIVABLE_WITH_ACCEPTED_LINEAGE",
    "PROSPECTIVE_ONLY",
    "HISTORICALLY_IRRECOVERABLE",
    "NOT_APPLICABLE",
)


@dataclass(frozen=True)
class ProvenanceEnvelope:
    provenance_schema_version: str
    producer: str
    producer_version: str
    schema_version: str
    native_grain: tuple[str, ...]
    physical_source_refs: tuple[Mapping[str, Any], ...]
    predecessor_ids: tuple[Mapping[str, Any], ...]
    output_identity: Mapping[str, Any]
    authority_class: str
    timing_authority_class: str
    semantic_payload: Mapping[str, Any]
    semantic_hash: str
    row_count: int = 0
    decision_freeze_event_id: str | None = None
    predictor_eligibility_class: str | None = None
    historical_status: str | None = None

    def canonical_payload(self) -> dict[str, Any]:
        sources = sorted(
            [dict(value) for value in self.physical_source_refs],
            key=lambda value: (str(value.get("source_role", "")), str(value.get("path", ""))),
        )
        predecessors = sorted(
            [dict(value) for value in self.predecessor_ids],
            key=lambda value: (str(value.get("source_role", "")), str(value.get("identity", ""))),
        )
        return {
            "provenance_schema_version": self.provenance_schema_version,
            "producer": self.producer,
            "producer_version": self.producer_version,
            "schema_version": self.schema_version,
            "native_grain": list(self.native_grain),
            "physical_source_refs": sources,
            "predecessor_ids": predecessors,
            "output_identity": dict(self.output_identity),
            "authority_class": self.authority_class,
            "timing_authority_class": self.timing_authority_class,
            "semantic_payload": dict(self.semantic_payload),
            "row_count": self.row_count,
            "decision_freeze_event_id": self.decision_freeze_event_id,
            "predictor_eligibility_class": self.predictor_eligibility_class,
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json(self.canonical_payload())

    def computed_semantic_hash(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()


def _source_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_provenance(
    evidence: ProvenanceEnvelope,
    repository_root: Path,
    *,
    expected_authority: str | None = None,
    require_physical_sources: bool = True,
) -> list[str]:
    errors: list[str] = []
    if evidence.authority_class not in AUTHORITY_CLASSES:
        errors.append("unknown_authority_class")
    if expected_authority and evidence.authority_class != expected_authority:
        errors.append("authority_class_mismatch")
    if not evidence.producer or not evidence.producer_version or not evidence.schema_version:
        errors.append("missing_producer_version_or_schema")
    if not evidence.native_grain or evidence.row_count < 0:
        errors.append("invalid_native_grain_or_row_count")
    if evidence.timing_authority_class not in TIMING_CLASSES and evidence.timing_authority_class != "TIMING_AUTHORITY_INSUFFICIENT":
        errors.append("unknown_timing_authority_class")
    if evidence.predictor_eligibility_class == "ELIGIBLE" and evidence.timing_authority_class in {"OUTCOME_ONLY", "TIMING_AUTHORITY_INSUFFICIENT"}:
        errors.append("ineligible_timing_claimed_eligible")
    if evidence.authority_class == "HISTORICALLY_IRRECOVERABLE":
        if evidence.producer == "CurrentRuntime":
            errors.append("current_producer_assigned_to_historical_artifact")
        return errors
    if require_physical_sources and not evidence.physical_source_refs:
        errors.append("missing_physical_source_reference")
    seen_sources: set[tuple[str, str]] = set()
    for source in evidence.physical_source_refs:
        role = str(source.get("source_role", ""))
        raw_path = str(source.get("path", ""))
        expected_sha = str(source.get("sha256", "")).lower()
        key = (role, raw_path)
        if role == "unconsumed":
            errors.append("downstream_claims_unconsumed_source")
        if key in seen_sources:
            errors.append("duplicate_physical_source_reference")
        seen_sources.add(key)
        if not raw_path or len(expected_sha) != 64:
            errors.append("missing_physical_source_sha")
            continue
        path = (repository_root / raw_path).resolve() if not Path(raw_path).is_absolute() else Path(raw_path)
        try:
            if not path.is_file() or _source_sha(path) != expected_sha:
                errors.append("physical_source_sha_mismatch")
        except OSError:
            errors.append("physical_source_unreadable")
    seen_predecessors: set[tuple[str, str]] = set()
    for predecessor in evidence.predecessor_ids:
        role = str(predecessor.get("source_role", ""))
        identity = str(predecessor.get("identity", ""))
        semantic_hash = str(predecessor.get("semantic_hash", ""))
        key = (role, identity)
        if not role or not identity or len(semantic_hash) != 64:
            errors.append("missing_predecessor_identity_or_hash")
        if key in seen_predecessors:
            errors.append("ambiguous_many_to_many_lineage")
        seen_predecessors.add(key)
    if not evidence.output_identity:
        errors.append("missing_output_identity")
    if evidence.computed_semantic_hash() != evidence.semantic_hash.lower():
        errors.append("semantic_hash_mismatch")
    if evidence.authority_class == "COMPLETE" and not evidence.predecessor_ids and evidence.producer not in {"State", "Surface"}:
        errors.append("missing_predecessor_identity")
    return sorted(set(errors))


def physical_sha(path: Path) -> str:
    return _source_sha(path)
