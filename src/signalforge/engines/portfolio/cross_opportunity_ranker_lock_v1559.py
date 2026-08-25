from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Mapping, Any

VERSION: Final[str] = "1.5.59"
LOCKED_CROSS_OPPORTUNITY_RANKER_ID: Final[str] = "expectancy_probability"
LOCK_SCOPE: Final[str] = "initial_bounded_same_expiry_allocator_validation"
SOURCE_EVIDENCE_VERSION: Final[str] = "1.5.58"


@dataclass(frozen=True)
class LockedCrossOpportunityRanker:
    ranker_id: str
    scope: str
    score_field: str
    score_direction: str
    tie_break: tuple[str, ...]
    numeric_thresholds: tuple[str, ...]
    source_evidence_version: str


_LOCK = LockedCrossOpportunityRanker(
    ranker_id=LOCKED_CROSS_OPPORTUNITY_RANKER_ID,
    scope=LOCK_SCOPE,
    score_field="hierarchical_probability_positive",
    score_direction="descending",
    tie_break=("symbol_ascending", "horizon_days_ascending"),
    numeric_thresholds=(),
    source_evidence_version=SOURCE_EVIDENCE_VERSION,
)


def locked_cross_opportunity_ranker() -> LockedCrossOpportunityRanker:
    return _LOCK


def score_locked_opportunity(row: Mapping[str, Any]) -> float:
    value = row.get("hierarchical_probability_positive")
    if value is None:
        raise ValueError("Locked cross-opportunity ranker requires hierarchical_probability_positive.")
    return float(value)
