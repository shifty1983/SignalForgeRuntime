from __future__ import annotations

from dataclasses import dataclass

from .interfaces import (
    ConstructionEngine,
    ExecutionEngine,
    ForecastingEngine,
    OpportunityEngine,
    PortfolioEngine,
    StateEngine,
)
from .pipeline import SixLayerDecisionPipeline


@dataclass(frozen=True)
class EngineRegistry:
    """Explicit engine binding.

    No layer is discovered from artifacts, stage numbers, or filesystem history.
    """

    state: StateEngine
    forecasting: ForecastingEngine
    opportunity: OpportunityEngine
    construction: ConstructionEngine
    execution: ExecutionEngine
    portfolio: PortfolioEngine

    def pipeline(self) -> SixLayerDecisionPipeline:
        return SixLayerDecisionPipeline(
            state_engine=self.state,
            forecasting_engine=self.forecasting,
            opportunity_engine=self.opportunity,
            construction_engine=self.construction,
            execution_engine=self.execution,
            portfolio_engine=self.portfolio,
        )
