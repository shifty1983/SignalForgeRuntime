from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from signalforge.engines.forecasting.history_from_daily_state import (
    DailyStatePoint,
    materialize,
    validate_history,
)


def test_history_materialization_is_strategy_independent_and_chronological(tmp_path: Path):
    daily = {
        "SPY": [
            DailyStatePoint(date(2026, 1, 1), 100.0, 0.20, 0.03, 0.02),
            DailyStatePoint(date(2026, 1, 6), 105.0, 0.22, 0.04, 0.01),
            DailyStatePoint(date(2026, 1, 12), 110.0, 0.25, 0.05, 0.03),
        ]
    }
    out = tmp_path / "history.jsonl"
    stats = materialize(
        daily_state=daily,
        output_path=out,
        horizons=(5,),
        regime_days=(date(2025, 12, 31),),
        regime_labels=("risk_on",),
    )
    assert stats["row_count"] == 2
    assert stats["coverage"]["regime"] == 1.0
    assert stats["coverage"]["forward_implied_volatility_change"] == 1.0

    validation = validate_history(out)
    assert validation["is_ready"] is True

    rows = [__import__("json").loads(line) for line in out.read_text().splitlines()]
    assert rows[0]["forward_return"] == pytest.approx(0.05)
    assert abs(rows[0]["forward_implied_volatility_change"] - 0.02) < 1e-12
    assert rows[0]["forward_skew"] == 0.04
    assert rows[0]["provenance"]["strategy_outcomes_used"] is False
    assert rows[0]["feature_as_of"] < rows[0]["target_end"]

