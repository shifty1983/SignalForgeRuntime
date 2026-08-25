from __future__ import annotations

from datetime import datetime, timezone

from signalforge.engines.forecasting.walkforward_calibration import (
    MetricAccumulator,
    ProbabilityAccumulator,
    build_sorted_indexes,
    completed_slice,
)


def test_completed_slice_excludes_target_end_equal_to_decision_time():
    as_of = datetime(2026, 7, 10, 23, 59, 59, tzinfo=timezone.utc)
    rows = []
    for target in (
        "2026-07-09T23:59:59Z",
        "2026-07-10T23:59:59Z",
        "2026-07-11T23:59:59Z",
    ):
        rows.append({
            "symbol": "SPY",
            "regime": "risk_on",
            "horizon_days": 5,
            "forward_return": 0.01,
            "_symbol": "SPY",
            "_regime": "risk_on",
            "_horizon": 5,
            "_feature_date": datetime(2026, 1, 1).date(),
            "_feature_dt": datetime(2026,1,1,tzinfo=timezone.utc),
            "_target_dt": datetime.fromisoformat(target.replace("Z","+00:00")),
        })
    idx = build_sorted_indexes(rows)
    eligible = completed_slice(idx, "global", 5, as_of)
    assert len(eligible) == 1


def test_metric_accumulators():
    m = MetricAccumulator()
    m.add(1.0, 2.0)
    m.add(3.0, 2.0)
    s = m.summary()
    assert s["mae"] == 1.0
    assert s["rmse"] == 1.0

    p = ProbabilityAccumulator()
    p.add(0.8, 0.1)
    p.add(0.2, -0.1)
    ps = p.summary()
    assert ps["n"] == 2
    assert ps["direction_accuracy"] == 1.0
