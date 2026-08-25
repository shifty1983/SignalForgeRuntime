from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .contracts import (
    CandidateDecision,
    DecisionContext,
    SixLayerDecisionResult,
)
from .interfaces import (
    ConstructionEngine,
    ExecutionEngine,
    ForecastingEngine,
    OpportunityEngine,
    PortfolioEngine,
    StateEngine,
)


CandidateDecisionBuilder = Callable[..., CandidateDecision]


def _default_candidate_decision_builder(*, candidate, execution, forecasts, opportunity):
    return CandidateDecision(
        candidate=candidate,
        execution=execution,
        expected_return=forecasts.expected_return,
        probability_of_profit=None,
        expected_tail_loss=forecasts.downside_tail,
        convexity=opportunity.convexity_preference,
        ranking_features={
            "opportunity_score": opportunity.score,
            "execution_confidence": execution.execution_confidence,
        },
    )


@dataclass
class SixLayerDecisionPipeline:
    """Pure six-layer orchestration.

    This class performs no artifact discovery, no backtest chronology, and no historical
    outcome lookup. The caller supplies a chronology-safe DecisionContext.
    """

    state_engine: StateEngine
    forecasting_engine: ForecastingEngine
    opportunity_engine: OpportunityEngine
    construction_engine: ConstructionEngine
    execution_engine: ExecutionEngine
    portfolio_engine: PortfolioEngine
    candidate_decision_builder: CandidateDecisionBuilder = _default_candidate_decision_builder

    def decide(self, context: DecisionContext) -> SixLayerDecisionResult:
        state = self.state_engine.estimate_state(context)
        forecasts = self.forecasting_engine.forecast(context, state)
        opportunity = self.opportunity_engine.characterize(context, state, forecasts)
        candidates = tuple(self.construction_engine.construct(context, opportunity))

        assessed = []
        for candidate in candidates:
            execution = self.execution_engine.assess(context, candidate)
            assessed.append(
                self.candidate_decision_builder(
                    candidate=candidate,
                    execution=execution,
                    forecasts=forecasts,
                    opportunity=opportunity,
                )
            )

        portfolio = self.portfolio_engine.allocate(context, tuple(assessed))

        return SixLayerDecisionResult(
            context=context,
            state=state,
            forecasts=forecasts,
            opportunity=opportunity,
            candidates=candidates,
            assessed_candidates=tuple(assessed),
            portfolio=portfolio,
        )
