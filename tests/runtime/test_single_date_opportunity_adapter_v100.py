from __future__ import annotations

from pathlib import Path

from signalforge.runtime.historical_replay.single_date_opportunity_adapter_v100 import (
    load_single_date_forecasts,
    load_single_date_state,
)


REPO = Path(__file__).resolve().parents[2]
FORECAST = (
    REPO
    / "artifacts/current_run/17_explicit_historical_forecast_v1445mftfiddaeccbambqr"
    / "forecast_2026_07_10_v1445mftfiddaeccbambqr.jsonl"
)
STATE = (
    REPO
    / "artifacts/current_run/01_state/unified_feature_history"
    / "signalforge_historical_regime_asset_options_alignment_rows.jsonl"
)


def test_accepted_forecast_is_exact_single_date_grain() -> None:
    rows, stats = load_single_date_forecasts(FORECAST, "2026-07-10")
    assert len(rows) == 965
    assert stats["exact_193x5_grain"] is True
    assert stats["duplicate_symbol_horizon_count"] == 0


def test_accepted_state_has_exact_forecast_symbol_coverage() -> None:
    forecasts, _ = load_single_date_forecasts(FORECAST, "2026-07-10")
    selected, stats = load_single_date_state(STATE, "2026-07-10")
    assert stats["symbol_count"] == 193
    assert stats["duplicate_symbol_count"] == 0
    assert {row["symbol"] for row in forecasts} == set(selected)
