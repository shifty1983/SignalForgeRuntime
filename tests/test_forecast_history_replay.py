from __future__ import annotations

from datetime import datetime, timezone

from signalforge.engines.forecasting.history_replay import (
    build_indexes,
    exact_engine_cohort,
)


def _row(symbol, regime, target_end, horizon=20):
    return {
        "symbol": symbol,
        "regime": regime,
        "feature_as_of": "2025-01-01T23:59:59Z",
        "target_end": target_end,
        "horizon_days": horizon,
        "forward_return": 0.01,
        "_symbol": symbol,
        "_horizon": horizon,
        "_feature_dt": datetime(2025, 1, 1, 23, 59, 59, tzinfo=timezone.utc),
        "_target_dt": datetime.fromisoformat(target_end.replace("Z", "+00:00")),
    }


def test_index_excludes_incomplete_future_target_windows():
    as_of = datetime(2026, 7, 10, 23, 59, 59, tzinfo=timezone.utc)
    rows = [
        _row("SPY", "risk_on", "2026-07-09T23:59:59Z"),
        _row("SPY", "risk_on", "2026-07-10T23:59:59Z"),
        _row("SPY", "risk_on", "2026-07-11T23:59:59Z"),
    ]
    idx = build_indexes(rows, as_of)
    assert len(idx["completed"]) == 1


def test_exact_cohort_prefers_symbol_regime_when_minimum_met():
    as_of = datetime(2026, 7, 10, 23, 59, 59, tzinfo=timezone.utc)
    rows = [
        _row("SPY", "risk_on", "2026-07-01T23:59:59Z")
        for _ in range(30)
    ]
    rows += [
        _row("QQQ", "risk_on", "2026-07-01T23:59:59Z")
        for _ in range(100)
    ]
    idx = build_indexes(rows, as_of)
    cohort, name = exact_engine_cohort(idx, "SPY", "risk_on", 20, 30)
    assert name == "symbol_regime"
    assert len(cohort) == 30
