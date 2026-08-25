from __future__ import annotations

from datetime import datetime, timezone

import pytest

from signalforge.decision_architecture.contracts import (
    DecisionContext,
    ForecastBundle,
    MarketState,
    Opportunity,
)
from signalforge.decision_architecture.interfaces import OpportunityEngine
from signalforge.engines.opportunity.forecast_native import (
    ForecastNativeOpportunityEngine,
)


def _context():
    as_of = datetime(2026, 7, 10, 23, 59, 59, tzinfo=timezone.utc)
    return DecisionContext(
        as_of=as_of,
        symbol="SPY",
        decision_id="v1519-test",
        feature_snapshot={},
        market_snapshot={},
        option_chain={},
        portfolio_snapshot={},
        metadata={},
    )


def _state(context):
    return MarketState(
        as_of=context.as_of,
        symbol=context.symbol,
        regime="growth_expansion|inflation_rising|rates_rising|liquidity_expanding|risk_on|credit_improving",
        features={"regime.regime_score": 1.25, "option_market.atm_iv": 0.22},
        confidence=1.0,
        provenance={"authority": "weekly_asof_state"},
    )


def _forecast(context):
    return ForecastBundle(
        as_of=context.as_of,
        symbol=context.symbol,
        expected_return=0.04,
        probability_up=0.70,
        expected_absolute_move=0.08,
        realized_volatility=0.25,
        implied_volatility_change=-0.01,
        iv_realized_spread=-0.03,
        skew_forecast=-0.04,
        term_structure_forecast=0.02,
        downside_tail=-0.11,
        upside_tail=0.14,
        drawdown_before_upside=0.05,
        timing={"median_days": 12},
        distribution={"p10": -0.11, "p90": 0.14},
        auxiliary={"horizon_days": 20},
        provenance={"engine": "v148"},
    )


def test_protocol_and_exact_contract():
    engine = ForecastNativeOpportunityEngine()
    assert isinstance(engine, OpportunityEngine)

    context = _context()
    state = _state(context)
    forecast = _forecast(context)
    result = engine.characterize(context, state, forecast)

    assert isinstance(result, Opportunity)
    assert result.as_of == context.as_of
    assert result.symbol == "SPY"


def test_descriptive_mappings_are_threshold_free():
    context = _context()
    result = ForecastNativeOpportunityEngine().characterize(
        context, _state(context), _forecast(context)
    )

    assert result.score is None
    assert result.directionality == pytest.approx(0.40)
    assert result.magnitude == pytest.approx(0.08)
    assert result.volatility_edge == pytest.approx(0.03)
    assert result.convexity_preference is None
    assert result.timing_urgency is None
    assert result.tail_asymmetry is None


def test_preserves_forecast_state_and_provenance():
    context = _context()
    result = ForecastNativeOpportunityEngine().characterize(
        context, _state(context), _forecast(context)
    )

    assert result.features["forecast.expected_return"] == pytest.approx(0.04)
    assert result.features["forecast.skew_forecast"] == pytest.approx(-0.04)
    assert result.features["forecast.term_structure_forecast"] == pytest.approx(0.02)
    assert result.features["state.features"]["option_market.atm_iv"] == pytest.approx(0.22)
    assert result.features["forecast.timing"]["median_days"] == 12
    assert result.features["forecast.provenance"]["engine"] == "v148"
    assert result.provenance["strategy_family_logic"] == "none"


def test_probability_directionality_endpoints():
    context = _context()
    state = _state(context)
    fc = _forecast(context)

    for p, expected in ((0.0, -1.0), (0.5, 0.0), (1.0, 1.0)):
        modified = ForecastBundle(
            as_of=fc.as_of,
            symbol=fc.symbol,
            expected_return=fc.expected_return,
            probability_up=p,
            expected_absolute_move=fc.expected_absolute_move,
            realized_volatility=fc.realized_volatility,
            implied_volatility_change=fc.implied_volatility_change,
            iv_realized_spread=fc.iv_realized_spread,
            skew_forecast=fc.skew_forecast,
            term_structure_forecast=fc.term_structure_forecast,
            downside_tail=fc.downside_tail,
            upside_tail=fc.upside_tail,
            drawdown_before_upside=fc.drawdown_before_upside,
            timing=fc.timing,
            distribution=fc.distribution,
            auxiliary=fc.auxiliary,
            provenance=fc.provenance,
        )
        result = ForecastNativeOpportunityEngine().characterize(
            context, state, modified
        )
        assert result.directionality == pytest.approx(expected)


def test_mismatched_chronology_fails_closed():
    context = _context()
    state = _state(context)
    forecast = _forecast(context)

    other_context = DecisionContext(
        as_of=datetime(2026, 7, 11, 23, 59, 59, tzinfo=timezone.utc),
        symbol="SPY",
        decision_id="other",
        feature_snapshot={},
        market_snapshot={},
        option_chain={},
        portfolio_snapshot={},
        metadata={},
    )

    with pytest.raises(ValueError):
        ForecastNativeOpportunityEngine().characterize(
            other_context, state, forecast
        )
