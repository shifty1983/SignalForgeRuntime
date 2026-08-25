from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from signalforge.decision_architecture.contracts import DecisionContext, MarketState
from signalforge.decision_architecture.interfaces import ForecastingEngine
from signalforge.engines.forecasting.calibrated_multi_target import (
    CalibratedMultiTargetForecastingEngine,
    ChronologySafeForecastHistoryStore,
)


AS_OF = datetime(2026, 7, 10, 23, 59, 59, tzinfo=timezone.utc)


def _write_history(path: Path):
    rows = []
    for i in range(80):
        target = AS_OF - timedelta(days=100-i)
        rows.append({
            "symbol": "SPY",
            "regime": "risk_on",
            "horizon_days": 20,
            "feature_as_of": (target - timedelta(days=20)).isoformat(),
            "target_end": target.isoformat(),
            "forward_return": 0.01 if i % 2 == 0 else -0.005,
            "forward_absolute_move": 0.02,
            "forward_realized_volatility": 0.20,
            "forward_implied_volatility_change": 0.01,
            "forward_iv_realized_spread": 0.03,
            "forward_skew": 0.04,
            "forward_term_structure": 0.02,
            "forward_drawdown_before_upside": -0.03,
        })
    # Must be excluded because target_end equals as_of.
    rows.append({
        **rows[-1],
        "target_end": AS_OF.isoformat(),
        "forward_return": 99.0,
    })
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")


def test_calibrated_engine_protocol_and_chronology(tmp_path: Path):
    history = tmp_path / "history.jsonl"
    _write_history(history)
    store = ChronologySafeForecastHistoryStore.from_jsonl(history)

    model_map = {}
    targets = (
        "probability_up", "expected_return", "expected_absolute_move",
        "realized_volatility", "implied_volatility_change",
        "iv_realized_spread", "skew_forecast",
        "term_structure_forecast", "drawdown_before_upside",
    )
    for target in targets:
        model_map[f"{target}:20"] = "global"

    engine = CalibratedMultiTargetForecastingEngine(store, model_map)
    assert isinstance(engine, ForecastingEngine)

    context = DecisionContext(
        as_of=AS_OF,
        symbol="SPY",
        decision_id="test",
        metadata={"forecast_horizon_days": 20},
    )
    state = MarketState(as_of=AS_OF, symbol="SPY", regime="risk_on")
    fc = engine.forecast(context, state)

    assert fc.expected_return < 1.0
    assert fc.probability_up == pytest.approx(0.5)
    assert fc.skew_forecast == pytest.approx(0.04)
    assert fc.provenance["strategy_selection_used"] is False
    assert fc.provenance["chronology_rule"] == "target_end_strictly_before_decision_as_of"


def test_frozen_expected_return_policy_is_global_all_horizons():
    frozen = Path(__file__).parents[1] / "src" / "signalforge" / "engines" / "forecasting" / "calibrated_model_map_v148.json"
    obj = json.loads(frozen.read_text(encoding="utf-8"))
    model_map = obj["model_map"]
    for horizon in (5, 10, 20, 40, 60):
        assert model_map[f"expected_return:{horizon}"] == "global"
