from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from signalforge.decision_architecture.contracts import DecisionContext, MarketState
from signalforge.engines.forecasting import (
    ChronologySafeEmpiricalForecastingEngine,
    ForecastHistoryError,
)


AS_OF = datetime(2026, 7, 10, 20, 0, tzinfo=timezone.utc)


def _row(
    *,
    symbol="SPY",
    regime="risk_on",
    days_back=60,
    horizon_days=20,
    forward_return=0.10,
    target_end_offset=-1,
):
    feature_as_of = AS_OF - timedelta(days=days_back)
    target_end = AS_OF + timedelta(days=target_end_offset)
    return {
        "symbol": symbol,
        "feature_as_of": feature_as_of,
        "target_end": target_end,
        "horizon_days": horizon_days,
        "regime": regime,
        "forward_return": forward_return,
        "forward_absolute_move": abs(forward_return),
        "forward_realized_volatility": 0.20,
        "forward_implied_volatility_change": -0.01,
        "forward_iv_realized_spread": 0.03,
        "forward_skew": -0.05,
        "forward_term_structure": 0.02,
        "forward_drawdown_before_upside": -0.04,
    }


def _context(rows):
    return DecisionContext(
        as_of=AS_OF,
        symbol="SPY",
        decision_id="forecast-test",
        feature_snapshot={"forecast_history_rows": rows},
        metadata={"forecast_horizon_days": 20},
    )


def _state(regime="risk_on"):
    return MarketState(as_of=AS_OF, symbol="SPY", regime=regime)


def test_future_or_incomplete_targets_are_excluded():
    rows = [
        _row(forward_return=0.10, target_end_offset=-1),
        _row(forward_return=-0.90, target_end_offset=1),
    ]
    result = ChronologySafeEmpiricalForecastingEngine(
        minimum_sample_count=1
    ).forecast(_context(rows), _state())

    assert result.expected_return == pytest.approx(0.10)
    assert result.probability_up == pytest.approx(1.0)
    assert result.distribution["sample_count"] == 1


def test_exact_symbol_regime_cohort_is_preferred_when_sample_minimum_met():
    rows = [
        _row(forward_return=0.10, target_end_offset=-10),
        _row(forward_return=0.20, target_end_offset=-9),
        _row(symbol="QQQ", forward_return=-0.50, target_end_offset=-8),
        _row(regime="risk_off", forward_return=-0.70, target_end_offset=-7),
    ]
    result = ChronologySafeEmpiricalForecastingEngine(
        minimum_sample_count=2
    ).forecast(_context(rows), _state("risk_on"))

    assert result.expected_return == pytest.approx(0.15)
    assert result.probability_up == pytest.approx(1.0)
    assert result.auxiliary["conditioning_cohort"] == "symbol_regime"


def test_engine_populates_strategy_independent_forecast_bundle_fields():
    rows = [
        _row(forward_return=-0.10, target_end_offset=-10),
        _row(forward_return=0.20, target_end_offset=-9),
        _row(forward_return=0.30, target_end_offset=-8),
    ]
    result = ChronologySafeEmpiricalForecastingEngine(
        minimum_sample_count=1
    ).forecast(_context(rows), _state())

    assert result.expected_return == pytest.approx((-.10 + .20 + .30) / 3)
    assert result.probability_up == pytest.approx(2 / 3)
    assert result.expected_absolute_move is not None
    assert result.realized_volatility == pytest.approx(0.20)
    assert result.implied_volatility_change == pytest.approx(-0.01)
    assert result.iv_realized_spread == pytest.approx(0.03)
    assert result.skew_forecast == pytest.approx(-0.05)
    assert result.term_structure_forecast == pytest.approx(0.02)
    assert result.downside_tail is not None
    assert result.upside_tail is not None
    assert result.drawdown_before_upside == pytest.approx(-0.04)
    assert result.timing["horizon_days"] == 20
    assert result.provenance["strategy_selection_used"] is False
    assert result.provenance["outcome_filter_used"] is False


def test_missing_history_fails_closed():
    context = DecisionContext(
        as_of=AS_OF,
        symbol="SPY",
        decision_id="missing-history",
    )
    with pytest.raises(ForecastHistoryError, match="forecast_history_rows"):
        ChronologySafeEmpiricalForecastingEngine().forecast(context, _state())
