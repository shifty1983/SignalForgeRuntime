from __future__ import annotations

from signalforge.runtime.historical_replay.single_date_construction_adapter_v100 import (
    EXPECTED_HORIZONS,
    forecast_rows_from_opportunity,
    scheduling_context,
)


def _opportunity_rows() -> list[dict]:
    return [{
        "symbol": "SPY",
        "horizon_days": horizon,
        "opportunity": {
            "directionality": 0.1,
            "magnitude": 0.2,
            "volatility_edge": -0.3,
        },
        "features": {
            "forecast.probability_up": 0.55,
            "forecast.expected_return": 0.01,
            "forecast.expected_absolute_move": 0.2,
            "forecast.upside_tail": 0.3,
            "forecast.downside_tail": -0.3,
            "forecast.drawdown_before_upside": -0.1,
        },
    } for horizon in EXPECTED_HORIZONS]


def test_opportunity_binds_forecast_inputs_without_expectancy() -> None:
    bound = forecast_rows_from_opportunity(_opportunity_rows())
    assert [row["horizon_days"] for row in bound] == list(EXPECTED_HORIZONS)
    assert all("historical_expectancy" not in row["forecast"] for row in bound)
    assert all(row["forecast"]["expected_absolute_move"] == 0.2 for row in bound)


def test_scheduler_context_has_exact_five_horizon_projection() -> None:
    context = scheduling_context("SPY", _opportunity_rows())
    assert context.symbol == "SPY"
    assert tuple(row["horizon"] for row in context.projection) == EXPECTED_HORIZONS
    assert len(context.fingerprint) == 64
