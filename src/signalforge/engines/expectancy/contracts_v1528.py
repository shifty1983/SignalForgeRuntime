from __future__ import annotations

"""Fresh expectancy-evidence contracts for the post-Construction architecture.

Expectancy is evidence attached to a rule-compliant candidate.  It is never
an eligibility decision and never removes a candidate from Construction.
"""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class StructureOutcomePolicy:
    horizon_days: int
    entry_long_price: str = "ask"
    entry_short_price: str = "bid"
    exit_long_price: str = "bid"
    exit_short_price: str = "ask"
    future_quote_mode: str = "first_quote_on_or_after_target"
    future_quote_tolerance_calendar_days: int = 3
    expiration_fallback: str = "intrinsic_value_from_underlying"
    contract_multiplier: float = 100.0


@dataclass(frozen=True)
class StructureOutcomeEvidence:
    candidate_key: str
    symbol: str
    family_id: str
    entry_date: date
    horizon_days: int
    target_date: date
    realized_exit_date: date | None
    outcome_status: str
    gross_entry_cashflow: float | None = None
    gross_exit_cashflow: float | None = None
    realized_pnl: float | None = None
    return_on_debit: float | None = None
    return_on_defined_risk: float | None = None
    positive_outcome: bool | None = None
    label_coverage: float | None = None
    features: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExpectancyCohortKey:
    family_id: str
    horizon_days: int
    geometry_signature: str
    conditioning_signature: str | None = None


@dataclass(frozen=True)
class ExpectancyEvidence:
    """Descriptive historical evidence for one current candidate.

    There is intentionally no `eligible`, `selected`, `pass`, or `reject`
    field in this contract.
    """

    candidate_id: str
    as_of: datetime
    history_cutoff: datetime
    cohort: ExpectancyCohortKey
    sample_size: int
    labeled_fraction: float | None
    probability_positive: float | None
    mean_pnl: float | None
    median_pnl: float | None
    mean_return_on_debit: float | None
    mean_return_on_defined_risk: float | None
    downside_quantile: float | None
    upside_quantile: float | None
    standard_error: float | None
    confidence: float | None
    features: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CandidateExpectancyAttachment:
    candidate_id: str
    evidence: Sequence[ExpectancyEvidence]
    ranking_features: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Any] = field(default_factory=dict)
