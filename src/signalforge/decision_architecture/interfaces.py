from __future__ import annotations

from typing import Protocol, Sequence, runtime_checkable

from .contracts import (
    CandidateDecision,
    DecisionContext,
    ExecutionAssessment,
    ForecastBundle,
    MarketState,
    Opportunity,
    PortfolioDecision,
    StructureCandidate,
)


@runtime_checkable
class StateEngine(Protocol):
    def estimate_state(self, context: DecisionContext) -> MarketState:
        """Estimate state using only information visible at context.as_of."""
        ...


@runtime_checkable
class ForecastingEngine(Protocol):
    def forecast(self, context: DecisionContext, state: MarketState) -> ForecastBundle:
        """Forecast payoff drivers; do not choose a strategy family."""
        ...


@runtime_checkable
class OpportunityEngine(Protocol):
    def characterize(
        self,
        context: DecisionContext,
        state: MarketState,
        forecasts: ForecastBundle,
    ) -> Opportunity:
        """Convert state + forecasts into a strategy-independent opportunity."""
        ...


@runtime_checkable
class ConstructionEngine(Protocol):
    def construct(
        self,
        context: DecisionContext,
        opportunity: Opportunity,
    ) -> Sequence[StructureCandidate]:
        """Generate/search rule-compliant structures and geometries."""
        ...


@runtime_checkable
class ExecutionEngine(Protocol):
    def assess(
        self,
        context: DecisionContext,
        candidate: StructureCandidate,
    ) -> ExecutionAssessment:
        """Assess fill/cost/capacity independently from payoff desirability."""
        ...


@runtime_checkable
class PortfolioEngine(Protocol):
    def allocate(
        self,
        context: DecisionContext,
        candidates: Sequence[CandidateDecision],
    ) -> PortfolioDecision:
        """Choose/rank/size candidates under portfolio constraints."""
        ...
