from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence


Scalar = bool | int | float | str | None


@dataclass(frozen=True)
class DecisionContext:
    """Chronology-safe context shared by all six layers.

    The context carries *what is visible now*. It must not contain future outcomes.
    """

    as_of: datetime
    symbol: str
    decision_id: str
    feature_snapshot: Mapping[str, Any] = field(default_factory=dict)
    market_snapshot: Mapping[str, Any] = field(default_factory=dict)
    option_chain: Sequence[Mapping[str, Any]] = field(default_factory=tuple)
    portfolio_snapshot: Mapping[str, Any] = field(default_factory=dict)
    metadata: Mapping[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class MarketState:
    as_of: datetime
    symbol: str
    regime: str | None = None
    features: Mapping[str, Any] = field(default_factory=dict)
    confidence: float | None = None
    provenance: Mapping[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class ForecastBundle:
    as_of: datetime
    symbol: str
    expected_return: float | None = None
    probability_up: float | None = None
    expected_absolute_move: float | None = None
    realized_volatility: float | None = None
    implied_volatility_change: float | None = None
    iv_realized_spread: float | None = None
    skew_forecast: float | None = None
    term_structure_forecast: float | None = None
    downside_tail: float | None = None
    upside_tail: float | None = None
    drawdown_before_upside: float | None = None
    timing: Mapping[str, Any] = field(default_factory=dict)
    distribution: Mapping[str, Any] = field(default_factory=dict)
    auxiliary: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class Opportunity:
    as_of: datetime
    symbol: str
    score: float | None = None
    directionality: float | None = None
    magnitude: float | None = None
    convexity_preference: float | None = None
    volatility_edge: float | None = None
    timing_urgency: float | None = None
    tail_asymmetry: float | None = None
    features: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class StructureCandidate:
    candidate_id: str
    as_of: datetime
    symbol: str
    strategy_family: str
    legs: Sequence[Mapping[str, Any]]
    geometry: Mapping[str, Any] = field(default_factory=dict)
    rule_compliant: bool = True
    construction_score: float | None = None
    expected_payoff_features: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class ExecutionAssessment:
    candidate_id: str
    executable: bool
    fill_probability: float | None = None
    expected_slippage: float | None = None
    expected_cost: float | None = None
    capacity: float | None = None
    execution_confidence: float | None = None
    features: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class CandidateDecision:
    candidate: StructureCandidate
    execution: ExecutionAssessment
    expected_return: float | None = None
    probability_of_profit: float | None = None
    expected_tail_loss: float | None = None
    convexity: float | None = None
    exposures: Mapping[str, float] = field(default_factory=dict)
    ranking_features: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PortfolioDecision:
    as_of: datetime
    selected: Sequence[CandidateDecision] = field(default_factory=tuple)
    quantities: Mapping[str, float] = field(default_factory=dict)
    rejected: Mapping[str, str] = field(default_factory=dict)
    portfolio_metrics: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Scalar] = field(default_factory=dict)


@dataclass(frozen=True)
class SixLayerDecisionResult:
    context: DecisionContext
    state: MarketState
    forecasts: ForecastBundle
    opportunity: Opportunity
    candidates: Sequence[StructureCandidate]
    assessed_candidates: Sequence[CandidateDecision]
    portfolio: PortfolioDecision
