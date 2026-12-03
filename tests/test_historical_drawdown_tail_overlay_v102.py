from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v102 as orchestrator
from signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100 import CorrectedHistoricalForecastResolver


CAMPAIGN = ROOT / "artifacts/current_run/operator_historical_runs/standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
OVERLAY = ROOT / "artifacts/current_run/191_historical_forecast_drawdown_overlay_v100/drawdown_overlay.jsonl"
MODEL_BINDING = ROOT / "artifacts/current_run/04_v148_model_map_binding_v1224/frozen_v148_model_map_binding_summary_v1224.json"


def _real_model_map() -> dict[str, str]:
    binding = json.loads(MODEL_BINDING.read_text(encoding="utf-8"))
    return json.loads(Path(binding["bound_model_map"]["path"]).read_text(encoding="utf-8"))["model_map"]


def test_aug24_exact_forecast_rows_recover_missing_overlay_key():
    forecast_path = CAMPAIGN / "run_2026-08-24/engine/forecast.jsonl"
    rows = [json.loads(line) for line in forecast_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    resolver = CorrectedHistoricalForecastResolver(
        orchestrator.ACCEPTED_FORECAST_ROOT, OVERLAY,
    )
    key = ("2026-08-24", "AAXJ", 5)
    assert key not in resolver.sidecar
    with pytest.raises(KeyError) as error:
        resolver.resolve(next(row for row in rows if (row["decision_date"], row["symbol"], row["horizon_days"]) == key))
    assert error.value.args == (key,)

    recovered = orchestrator.build_tail_drawdown_overlay("2026-08-24", rows)
    assert len(rows) == len(recovered) == 965
    assert recovered[key] == pytest.approx(-0.012049555709803395, abs=0.0)
    prior = resolver.sidecar[("2026-08-21", "AAXJ", 5)]
    assert recovered[key] == prior
    descriptor, temporary_name = tempfile.mkstemp(prefix="tail_overlay_v102_", suffix=".jsonl", dir=ROOT / "tests")
    os.close(descriptor)
    isolated = Path(temporary_name)
    try:
        with isolated.open("w", encoding="utf-8", newline="\n") as stream:
            for source in rows:
                result = json.loads(json.dumps(source))
                result_key = (result["decision_date"], result["symbol"], int(result["horizon_days"]))
                result["forecast"]["drawdown_before_upside"] = recovered[result_key]
                stream.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
        isolated_rows = [json.loads(line) for line in isolated.read_text(encoding="utf-8").splitlines()]
        assert len(isolated_rows) == 965
        assert next(row for row in isolated_rows if (row["decision_date"], row["symbol"], int(row["horizon_days"])) == key)["forecast"]["drawdown_before_upside"] == prior
    finally:
        isolated.unlink(missing_ok=True)


def test_tail_computation_excludes_same_day_and_future_targets_for_all_authorized_dates():
    model_map = _real_model_map()
    forecast_rows = []
    history = [
        ("2026-08-20", "AAXJ", "REGIME", 5, -0.02),
        ("2026-08-24", "AAXJ", "REGIME", 5, -0.80),
        ("2026-08-25", "AAXJ", "REGIME", 5, -0.90),
    ]
    expected = {
        "2026-08-24": -0.02,
        "2026-08-25": (-0.02 - 0.80) / 2,
        "2026-08-26": (-0.02 - 0.80 - 0.90) / 3,
    }
    for decision_date in expected:
        forecast_rows = [{
            "decision_date": decision_date,
            "symbol": "AAXJ",
            "horizon_days": 5,
            "regime": "REGIME",
            "provenance": {"chronology_rule": "target_end_strictly_before_decision_as_of"},
        }]
        result = orchestrator.compute_tail_drawdown_overlay(
            decision_date, forecast_rows, history, model_map,
            lambda _policy, global_stats, _symbol, _regime, _symbol_regime:
                global_stats[0] / global_stats[1] if global_stats[1] else None,
        )
        assert result[(decision_date, "AAXJ", 5)] == pytest.approx(expected[decision_date])


def test_aug27_is_outside_candidate_fallback_scope():
    with pytest.raises(RuntimeError, match="tail_drawdown_overlay_date_not_authorized:2026-08-27"):
        orchestrator.compute_tail_drawdown_overlay(
            "2026-08-27", [], [], {}, lambda *_args: None,
        )


def test_missing_overlay_outside_tail_remains_fail_closed():
    resolver = CorrectedHistoricalForecastResolver(
        orchestrator.ACCEPTED_FORECAST_ROOT, OVERLAY,
    )
    row = {
        "decision_date": "2026-08-20", "symbol": "TAIL_TEST_MISSING", "horizon_days": 5,
        "forecast": {"drawdown_before_upside": -0.01},
    }
    with pytest.raises(KeyError):
        resolver.resolve(row)
