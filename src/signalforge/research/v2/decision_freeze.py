"""Prospective Research V2 decision-freeze authority.

The freeze event is additive timing/lineage metadata.  It deliberately excludes
candidate, valuation, execution, risk, and outcome information.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from .evidence import canonical_semantic_hash


SCHEMA_VERSION = "2.1.0"
PRODUCER = "signalforge.research.v2.decision_freeze"
PRODUCER_VERSION = "1.0.0"
_FORBIDDEN = frozenset({
    "candidate_key", "system_id", "operator_id", "structure_hash",
    "valuation_request_id", "execution_attempt_id", "risk", "outcome",
})


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("decision cutoff must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _utc(value).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class DecisionFreezeEvent:
    decision_freeze_event_id: str
    decision_event_id: str
    decision_cutoff_timestamp: str
    accepted_state_snapshot_id: str
    accepted_forecast_output_ids: tuple[str, ...]
    accepted_opportunity_output_ids: tuple[str, ...]
    underlying: str
    horizon_days: int
    producer: str
    producer_version: str
    semantic_hash: str
    predecessor_authority_refs: tuple[str, ...]
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_type": "signalforge_decision_freeze_event",
            "schema_version": self.schema_version,
            "decision_freeze_event_id": self.decision_freeze_event_id,
            "decision_event_id": self.decision_event_id,
            "decision_cutoff_timestamp": self.decision_cutoff_timestamp,
            "accepted_state_snapshot_id": self.accepted_state_snapshot_id,
            "accepted_forecast_output_ids": list(self.accepted_forecast_output_ids),
            "accepted_opportunity_output_ids": list(self.accepted_opportunity_output_ids),
            "underlying": self.underlying,
            "horizon_days": self.horizon_days,
            "producer": self.producer,
            "producer_version": self.producer_version,
            "semantic_hash": self.semantic_hash,
            "predecessor_authority_refs": list(self.predecessor_authority_refs),
        }


class DecisionFreezeOwner:
    """Canonical owner for the single prospective freeze event."""

    def __init__(self, *, producer_version: str = PRODUCER_VERSION) -> None:
        self.producer_version = producer_version
        self._committed: dict[str, DecisionFreezeEvent] = {}

    def commit(
        self,
        *,
        decision_event_id: str,
        state_snapshot_id: str,
        forecast_output_ids: tuple[str, ...] | list[str],
        opportunity_output_ids: tuple[str, ...] | list[str],
        underlying: str,
        horizon_days: int,
        predecessor_authority_refs: tuple[str, ...] | list[str],
        accepted_opportunity: bool = True,
        commit_timestamp: datetime | None = None,
    ) -> DecisionFreezeEvent:
        if not accepted_opportunity:
            raise ValueError("decision freeze requires accepted Opportunity output")
        if not decision_event_id or not state_snapshot_id or not underlying:
            raise ValueError("freeze identity/context is incomplete")
        if horizon_days <= 0:
            raise ValueError("horizon_days must be positive")
        cutoff = _utc(commit_timestamp or datetime.now(timezone.utc))
        semantic_payload = {
            "decision_event_id": decision_event_id,
            "accepted_state_snapshot_id": state_snapshot_id,
            "accepted_forecast_output_ids": sorted(map(str, forecast_output_ids)),
            "accepted_opportunity_output_ids": sorted(map(str, opportunity_output_ids)),
            "underlying": underlying,
            "horizon_days": int(horizon_days),
            "producer": PRODUCER,
            "producer_version": self.producer_version,
            "predecessor_authority_refs": sorted(map(str, predecessor_authority_refs)),
            "schema_version": SCHEMA_VERSION,
        }
        semantic_hash = canonical_semantic_hash(semantic_payload)
        event_id = "decision_freeze_event_id:" + canonical_semantic_hash({"decision_event_id": decision_event_id})
        prior = self._committed.get(decision_event_id)
        if prior is not None:
            if prior.semantic_hash != semantic_hash:
                raise ValueError("duplicate decision_event_id has conflicting freeze semantics")
            raise ValueError("duplicate decision freeze event")
        event = DecisionFreezeEvent(
            decision_freeze_event_id=event_id,
            decision_event_id=decision_event_id,
            decision_cutoff_timestamp=_iso(cutoff),
            accepted_state_snapshot_id=state_snapshot_id,
            accepted_forecast_output_ids=tuple(sorted(map(str, forecast_output_ids))),
            accepted_opportunity_output_ids=tuple(sorted(map(str, opportunity_output_ids))),
            underlying=underlying,
            horizon_days=int(horizon_days),
            producer=PRODUCER,
            producer_version=self.producer_version,
            semantic_hash=semantic_hash,
            predecessor_authority_refs=tuple(sorted(map(str, predecessor_authority_refs))),
        )
        self._committed[decision_event_id] = event
        return event


def validate_freeze_payload(payload: Mapping[str, Any]) -> list[str]:
    errors = []
    if payload.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version_mismatch")
    for key in _FORBIDDEN:
        if key in payload:
            errors.append(f"forbidden_freeze_field:{key}")
    if not str(payload.get("decision_cutoff_timestamp", "")).endswith("Z"):
        errors.append("cutoff_is_not_canonical_utc")
    return errors
