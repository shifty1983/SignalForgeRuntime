from datetime import datetime, timezone

from signalforge.decision_architecture import (
    CandidateDecision,
    DecisionContext,
    ExecutionAssessment,
    ForecastBundle,
    MarketState,
    Opportunity,
    PortfolioDecision,
    SixLayerDecisionPipeline,
    StructureCandidate,
)


class State:
    def estimate_state(self, context):
        return MarketState(as_of=context.as_of, symbol=context.symbol, regime="test")


class Forecast:
    def forecast(self, context, state):
        assert state.regime == "test"
        return ForecastBundle(
            as_of=context.as_of,
            symbol=context.symbol,
            expected_return=0.01,
            downside_tail=-0.03,
        )


class OpportunityLayer:
    def characterize(self, context, state, forecasts):
        assert forecasts.expected_return == 0.01
        return Opportunity(
            as_of=context.as_of,
            symbol=context.symbol,
            score=1.0,
            convexity_preference=0.5,
        )


class Construction:
    def construct(self, context, opportunity):
        assert opportunity.score == 1.0
        return [
            StructureCandidate(
                candidate_id="c1",
                as_of=context.as_of,
                symbol=context.symbol,
                strategy_family="test_family",
                legs=(),
            )
        ]


class Execution:
    def assess(self, context, candidate):
        return ExecutionAssessment(
            candidate_id=candidate.candidate_id,
            executable=True,
            execution_confidence=0.9,
        )


class Portfolio:
    def allocate(self, context, candidates):
        assert len(candidates) == 1
        return PortfolioDecision(
            as_of=context.as_of,
            selected=tuple(candidates),
            quantities={"c1": 1.0},
        )


def test_six_layer_pipeline_call_contract():
    pipeline = SixLayerDecisionPipeline(
        state_engine=State(),
        forecasting_engine=Forecast(),
        opportunity_engine=OpportunityLayer(),
        construction_engine=Construction(),
        execution_engine=Execution(),
        portfolio_engine=Portfolio(),
    )

    context = DecisionContext(
        as_of=datetime(2026, 1, 2, 15, 30, tzinfo=timezone.utc),
        symbol="SPY",
        decision_id="test-decision",
    )
    result = pipeline.decide(context)

    assert result.state.regime == "test"
    assert result.forecasts.expected_return == 0.01
    assert result.opportunity.score == 1.0
    assert len(result.candidates) == 1
    assert len(result.assessed_candidates) == 1
    assert result.portfolio.quantities["c1"] == 1.0
