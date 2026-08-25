"""Stable six-layer decision architecture contracts for SignalForge.

This package is intentionally behavior-free except for orchestration. Existing engines are
adapted behind these interfaces rather than rewritten here.
"""

from .contracts import (
    DecisionContext,
    MarketState,
    ForecastBundle,
    Opportunity,
    StructureCandidate,
    ExecutionAssessment,
    CandidateDecision,
    PortfolioDecision,
    SixLayerDecisionResult,
)
from .interfaces import (
    StateEngine,
    ForecastingEngine,
    OpportunityEngine,
    ConstructionEngine,
    ExecutionEngine,
    PortfolioEngine,
)
from .pipeline import SixLayerDecisionPipeline

__all__ = [
    "DecisionContext",
    "MarketState",
    "ForecastBundle",
    "Opportunity",
    "StructureCandidate",
    "ExecutionAssessment",
    "CandidateDecision",
    "PortfolioDecision",
    "SixLayerDecisionResult",
    "StateEngine",
    "ForecastingEngine",
    "OpportunityEngine",
    "ConstructionEngine",
    "ExecutionEngine",
    "PortfolioEngine",
    "SixLayerDecisionPipeline",
]
