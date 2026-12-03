from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path.cwd() / "src"))
from signalforge.engines.forecasting.calibrated_multi_target import ChronologySafeForecastHistoryStore
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v114 as v114


CAMPAIGN_ROOT = Path(
    "artifacts/current_run/operator_historical_runs/"
    "standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
).resolve()
RUN_ROOT = CAMPAIGN_ROOT / "run_2026-08-24"
ENGINE_ROOT = RUN_ROOT / "engine"


def test_exact_august_24_fallback_forecast_evidence_passes_without_execution():
    manifest, plan, parent, plan_path, v113_record = v114._load_chain(CAMPAIGN_ROOT)
    transition = v114._record(CAMPAIGN_ROOT, manifest, plan, parent, plan_path, v113_record)
    outputs = v114._validate_generated_tail_forecast(ENGINE_ROOT, "2026-08-24", transition)
    assert [item.name for item in outputs] == ["04_FORECAST.COMPLETE.json", "forecast.jsonl"]


def test_appended_v114_transition_verifies_exact_predecessor_and_sources():
    manifest, plan, transition = v114._load_and_verify(CAMPAIGN_ROOT)
    assert transition["completed_prefix_count"] == 785
    assert transition["completed_prefix_evidence_canonical_sha256"] == "b19a413366a539cf99354c2e34f7d7862e25ec8aed84d5239874aa6c1ab87152"
    assert transition["successor_batch_adapter_sha256"] == v114._sha(Path(v114.__file__).resolve())
    assert transition["processing_started"] is False


def test_forecast_hash_mismatch_fails_closed():
    forecast = ENGINE_ROOT / "forecast.jsonl"
    with pytest.raises(v114.history.WorkflowError, match="STAGE_04_FALLBACK_FORECAST_HASH_MISMATCH"):
        v114._validate_forecast_file(forecast, "2026-08-24", "0" * 64)


def test_future_decision_date_rows_fail_closed():
    source = ENGINE_ROOT / "forecast.jsonl"
    target = Path(__file__).with_name("_v114_future_date_forecast.jsonl")
    try:
        with source.open("r", encoding="utf-8") as src, target.open("w", encoding="utf-8", newline="\n") as dst:
            first = True
            for line in src:
                row = json.loads(line)
                if first:
                    row["decision_date"] = "2026-08-25"
                    first = False
                dst.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")
        with pytest.raises(v114.history.WorkflowError, match="STAGE_04_FALLBACK_FORECAST_SCOPE_OR_CHRONOLOGY_INVALID"):
            v114._validate_forecast_file(target, "2026-08-24")
    finally:
        target.unlink(missing_ok=True)


def test_august_27_is_not_eligible_for_tail_fallback():
    manifest, plan, parent, plan_path, v113_record = v114._load_chain(CAMPAIGN_ROOT)
    transition = v114._record(CAMPAIGN_ROOT, manifest, plan, parent, plan_path, v113_record)
    with pytest.raises(v114.history.WorkflowError, match="STAGE_04_FALLBACK_DATE_NOT_AUTHORIZED"):
        v114._validate_generated_tail_forecast(ENGINE_ROOT, "2026-08-27", transition)


def test_v114_transition_rejects_changed_adapter_controller_and_prefix():
    manifest, plan, parent, plan_path, v113_record = v114._load_chain(CAMPAIGN_ROOT)
    record = v114._record(CAMPAIGN_ROOT, manifest, plan, parent, plan_path, v113_record)
    for key, value in (
        ("successor_batch_adapter_path", "C:/unexpected/adapter.py"),
        ("successor_batch_adapter_sha256", "1" * 64),
        ("single_date_controller_path", "C:/unexpected/controller.py"),
        ("single_date_controller_sha256", "2" * 64),
        ("parent_transition_physical_sha256", "3" * 64),
        ("completed_prefix_evidence_canonical_sha256", "4" * 64),
        ("forbidden_date", "2026-08-28"),
    ):
        altered = dict(record)
        altered[key] = value
        with pytest.raises(batch.BatchError, match="V114_BINDING_INVALID"):
            v114._verify_record(CAMPAIGN_ROOT, manifest, plan, parent, plan_path, v113_record, altered)


def test_future_target_observations_are_excluded_at_august_24_asof():
    rows = [
        {"symbol": "AAX", "regime": "risk_on", "horizon_days": 5,
         "feature_as_of": "2026-08-20T23:59:59+00:00", "target_end": "2026-08-23T23:59:59+00:00",
         "forward_return": 0.01},
        {"symbol": "AAX", "regime": "risk_on", "horizon_days": 5,
         "feature_as_of": "2026-08-24T10:00:00+00:00", "target_end": "2026-08-24T23:59:59+00:00",
         "forward_return": 0.02},
        {"symbol": "AAX", "regime": "risk_on", "horizon_days": 5,
         "feature_as_of": "2026-08-25T10:00:00+00:00", "target_end": "2026-08-26T23:59:59+00:00",
         "forward_return": 0.03},
    ]
    path = Path(__file__).with_name("_v114_chronology_history.jsonl")
    try:
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        store = ChronologySafeForecastHistoryStore.from_jsonl(path)
        as_of = datetime(2026, 8, 24, 23, 59, 59, tzinfo=timezone.utc)
        summary = store.summaries(as_of=as_of, symbol="AAX", regime="risk_on", horizon=5)
    finally:
        path.unlink(missing_ok=True)
    assert summary.global_["expected_return"].n == 1
    assert summary.max_target_dt < as_of

