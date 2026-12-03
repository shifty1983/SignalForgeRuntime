from __future__ import annotations

import copy
import json
import shutil
import uuid
from contextlib import nullcontext
from pathlib import Path

import pytest

from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v116 as v116


CAMPAIGN_ROOT = Path(
    "artifacts/current_run/operator_historical_runs/"
    "standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
).resolve()
SOURCE_RUN = CAMPAIGN_ROOT / "run_2026-08-24"
DATE = "2026-08-24"


def _new_isolated_root() -> Path:
    root = Path.cwd() / ("_v116_isolated_" + uuid.uuid4().hex[:10])
    root.mkdir()
    return root


def _remove_isolated_root(root: Path) -> None:
    resolved = root.resolve()
    if resolved.parent != Path.cwd().resolve() or not resolved.name.startswith("_v116_isolated_"):
        raise RuntimeError("refusing to remove an unowned test fixture root")
    shutil.rmtree(resolved)


def _write(path: Path, data: bytes) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"path": str(path.resolve()), "bytes": path.stat().st_size,
            "sha256": v116._sha(path)}


def _write_json(path: Path, value: dict) -> dict:
    return _write(path, (json.dumps(value, ensure_ascii=True, sort_keys=True,
                                    separators=(",", ":")) + "\n").encode("utf-8"))


def _build_isolated_aug24(root: Path) -> tuple[Path, Path, dict, dict]:
    """Use the real August 24 Forecast and source identity with tiny other outputs."""
    source_ledger = json.loads((SOURCE_RUN / "workflow_ledger_v100.json").read_text(encoding="utf-8"))
    run_root = root / f"run_{DATE}"
    engine = run_root / "engine"
    engine.mkdir(parents=True)
    actual_engine = SOURCE_RUN / "engine"

    stage_files: dict[int, list[dict]] = {}
    opt = engine / "historical_option_chain.jsonl"
    opt_item = _write(opt, b'{"fixture":"option-chain"}\n')
    stage_files[2] = [_write_json(engine / "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json", {
        "decision_date": DATE, "output_path": str(opt.resolve()), "output_sha256": opt_item["sha256"]
    }), opt_item]
    stage_files[3] = [_write_json(engine / "03_STATE.COMPLETE.json", {"status": "COMPLETE"})]

    forecast = engine / "forecast.jsonl"
    retention_receipt = json.loads((SOURCE_RUN / retention.ZSTD_RECEIPT_NAME).read_text(encoding="utf-8"))
    forecast_archive = next(row for row in retention_receipt["files"]
                            if row["logical_relative_path"] == "engine/forecast.jsonl")
    archive_path = SOURCE_RUN / forecast_archive["archive_relative_path"]
    with archive_path.open("rb") as archive_stream:
        with retention.zstd_store.zstd.ZstdDecompressor().stream_reader(archive_stream) as reader:
            forecast.write_bytes(reader.read())
    assert v116._sha(forecast) == forecast_archive["raw_sha256"]
    stage_files[4] = [_write(engine / "04_FORECAST.COMPLETE.json",
                             (actual_engine / "04_FORECAST.COMPLETE.json").read_bytes()),
                      {"path": str(forecast.resolve()), "bytes": forecast.stat().st_size,
                       "sha256": v116._sha(forecast)}]

    opportunity = engine / "opportunity.jsonl"
    opportunity_item = _write(opportunity, b'{"fixture":"opportunity"}\n')
    opportunity_marker = json.loads((actual_engine / "05_OPPORTUNITY.COMPLETE.json").read_text(encoding="utf-8"))
    opportunity_marker["forecast_input"]["path"] = str(forecast.resolve())
    opportunity_marker["forecast_input"]["sha256"] = v116._sha(forecast)
    opportunity_marker["output"]["path"] = str(opportunity.resolve())
    opportunity_marker["output"]["sha256"] = opportunity_item["sha256"]
    stage_files[5] = [_write_json(engine / "05_OPPORTUNITY.COMPLETE.json", opportunity_marker), opportunity_item]

    construction = engine / "construction.jsonl"
    construction_item = _write(construction, b'{"fixture":"construction"}\n')
    stage_files[6] = [_write_json(engine / "06_CONSTRUCTION.COMPLETE.json", {
        "status": "COMPLETE", "decision_date": DATE, "output_path": str(construction.resolve()),
        "output_sha256": construction_item["sha256"]
    }), construction_item]

    eligible = engine / "surface_valuation_eligible.jsonl"
    nonvaluatable = engine / "surface_non_valuatable.jsonl"
    eligible_item = _write(eligible, b'{"fixture":"eligible"}\n')
    nonvaluatable_item = _write(nonvaluatable, b"")
    stage_files[7] = [_write_json(engine / "07_SURFACE_ELIGIBILITY.COMPLETE.json", {
        "status": "COMPLETE", "decision_date": DATE, "unclassified_count": 0,
        "eligible_output_path": str(eligible.resolve()), "eligible_output_sha256": eligible_item["sha256"],
        "non_valuatable_output_path": str(nonvaluatable.resolve()),
        "non_valuatable_output_sha256": nonvaluatable_item["sha256"],
    }), eligible_item, nonvaluatable_item]

    valuation_names = ["corrected_forecast.jsonl", "surface_for_valuation.jsonl",
                       "multiplier_authority_slice.jsonl", "valuation_stage08_12.jsonl"]
    valuation_items = [_write(engine / name, (f'{{"fixture":"{name}"}}\n').encode("ascii"))
                       for name in valuation_names]
    valuation_record = {
        "status": "COMPLETE", "decision_date": DATE,
        "forecast_sha256": valuation_items[0]["sha256"],
        "surface_for_valuation_sha256": valuation_items[1]["sha256"],
        "multiplier_authority_sha256": valuation_items[2]["sha256"],
        "valuation_output_sha256": valuation_items[3]["sha256"],
    }
    valuation_marker = _write_json(engine / "08_12_VALUATION.COMPLETE.json", valuation_record)
    for stage in range(8, 13):
        stage_files[stage] = [valuation_marker, *valuation_items]

    pareto = engine / "pareto_dispositions.jsonl"
    pareto_item = _write(pareto, b'{"fixture":"pareto"}\n')
    stage_files[13] = [_write_json(engine / "13_PARETO_RETENTION.COMPLETE.json", {
        "status": "COMPLETE", "decision_date": DATE,
        "pareto_output_path": str(pareto.resolve()), "pareto_output_sha256": pareto_item["sha256"]
    }), pareto_item]

    ledger = copy.deepcopy(source_ledger)
    ledger.update({"run_root": str(run_root.resolve()), "engine_root": str(engine.resolve()),
                   "status": "COMPLETE_VERIFIED", "active_process": None, "error": None})
    ledger["stages"] = {}
    for stage in range(2, 14):
        ledger["stages"][str(stage)] = {
            "stage": v116.forecast_compat.history.STAGE_NAMES[stage],
            "status": "COMPLETE_VERIFIED", "outputs": stage_files[stage],
            "implementation_fingerprint": ledger["source_identity"]["fingerprint"],
        }
    v116.forecast_compat.history._write_ledger(run_root, ledger)

    date_manifest_sha = ledger["source_manifest_sha256"]
    campaign = root
    progress = {
        "schema": batch.SCHEMA, "batch_id": "isolated_aug24_status_retention_fixture",
        "batch_root": str(campaign.resolve()), "status": "RETENTION_BLOCKED", "active_date": DATE,
        "active_process": None, "last_completed_date": DATE, "failure": None,
        "retention_failure": {"date": DATE, "type": "WorkflowError",
                               "message": "STAGE_04_FROZEN_FORECAST_REUSE_UNVERIFIED"},
        "dates": [{"date": DATE, "status": "COMPLETE_VERIFIED",
                    "source_manifest_sha256": date_manifest_sha, "output_root": str(run_root.resolve()),
                    "failure": None}],
        "compression_policy": batch.ZSTD_COMPRESSION_POLICY,
        "maximum_archive_bytes_per_date": 20 * 1024**3,
        "remove_raw_after_archive": True,
    }
    batch._write_manifest(campaign, progress)
    v114_record = json.loads((CAMPAIGN_ROOT / "batch_runtime_transition_v114.json").read_text(encoding="utf-8"))
    return campaign, run_root, v114_record, progress


def test_v115_status_compat_reports_completed_date_and_retention_blocker_on_isolated_evidence(monkeypatch):
    root = _new_isolated_root()
    try:
        campaign, _run_root, transition, _progress = _build_isolated_aug24(root)
        monkeypatch.setattr(v116.forecast_compat.history, "ensure_owned_root", lambda path, **_: Path(path))
        result = v116._batch_status(campaign, transition)
        assert result["completed_verified_date_count"] == 1
        assert result["dates"][0]["status"] == "COMPLETE_VERIFIED"
        assert result["retention_blocked"] is True
        assert result["retention_failure"]["message"] == "STAGE_04_FROZEN_FORECAST_REUSE_UNVERIFIED"
        assert result["campaign_process_state"]["any_campaign_process_alive"] is False
    finally:
        _remove_isolated_root(root)


def test_v116_resume_plan_loader_uses_frozen_identity_then_restores_v103(monkeypatch):
    manifest = batch._read_manifest(CAMPAIGN_ROOT)
    _manifest, _plan, transition, _v115 = v116._load_parent(CAMPAIGN_ROOT)
    original_loader = batch._load_campaign_plan
    selected_controllers = []

    def observing_loader(*args, **kwargs):
        selected_controllers.append(Path(batch.single.__file__).resolve())
        return original_loader(*args, **kwargs)

    monkeypatch.setattr(batch, "_load_campaign_plan", observing_loader)
    restore = v116._install_compatibility(transition)
    try:
        plan, _rows = batch._load_campaign_plan(
            Path(manifest["campaign_plan"]["path"]), transition_root=CAMPAIGN_ROOT,
            transition_manifest=manifest, allow_transition_successor_preparation=True,
        )
        assert plan["single_date_controller_path"] == str(v116.predecessor.v113.frozen_plan_single.__file__)
        assert selected_controllers == [Path(v116.predecessor.v113.frozen_plan_single.__file__).resolve()]
        assert Path(batch.single.__file__).resolve() == Path(v116.forecast_compat.history.__file__).resolve()
    finally:
        restore()


def test_v116_resume_cli_keeps_frozen_plan_loader_and_v103_runtime(monkeypatch):
    manifest = batch._read_manifest(CAMPAIGN_ROOT)
    transition = v116._read_canonical(CAMPAIGN_ROOT / v116.forecast_compat.FILENAME, "TEST_V114")
    observed = []

    def stopped_predecessor(argv):
        assert argv[0] == "resume-batch"
        assert Path(batch.single.__file__).resolve() == Path(v116.forecast_compat.history.__file__).resolve()
        plan, _rows = batch._load_campaign_plan(
            Path(manifest["campaign_plan"]["path"]), transition_root=CAMPAIGN_ROOT,
            transition_manifest=manifest, allow_transition_successor_preparation=True,
        )
        observed.append(plan["campaign_id"])
        assert Path(batch.single.__file__).resolve() == Path(v116.forecast_compat.history.__file__).resolve()
        return 17

    monkeypatch.setattr(v116.predecessor, "_resume", stopped_predecessor)
    result = v116.main(["resume-batch", "--output-root", str(CAMPAIGN_ROOT)])
    assert result == 17
    assert observed == [manifest["batch_id"]]
    assert Path(batch.single.__file__).resolve() == Path(v116.predecessor.v113.frozen_plan_single.__file__).resolve()


def test_v113_and_v116_transition_validation_rejects_path_hash_and_prefix_tampering():
    manifest, plan, v114_record, v115_record = v116._load_parent(CAMPAIGN_ROOT)
    transition116 = v116._read_canonical(CAMPAIGN_ROOT / v116.FILENAME, "TEST_V116")
    v116._verify_record(CAMPAIGN_ROOT, manifest, plan, v114_record, v115_record, transition116)
    stale_v116 = copy.deepcopy(transition116)
    stale_v116["parent_transition_canonical_sha256"] = "0" * 64
    with pytest.raises(batch.BatchError, match="V116_BINDING_INVALID"):
        v116._verify_record(CAMPAIGN_ROOT, manifest, plan, v114_record, v115_record, stale_v116)

    v113 = v116.predecessor.v113
    parent = v113._read_canonical(CAMPAIGN_ROOT / v113.PARENT_FILENAME, "TEST_V112")
    record = v113._read_canonical(CAMPAIGN_ROOT / v113.FILENAME, "TEST_V113")

    altered_path = copy.deepcopy(record)
    altered_path["successor_single_date_controller_path"] = str(Path(v113.__file__).resolve())
    with pytest.raises(batch.BatchError, match="V113_BINDING_INVALID"):
        v113._verify_record(CAMPAIGN_ROOT, plan, parent, altered_path)

    altered_hash = copy.deepcopy(record)
    altered_hash["successor_single_date_controller_sha256"] = "0" * 64
    with pytest.raises(batch.BatchError, match="V113_BINDING_INVALID"):
        v113._verify_record(CAMPAIGN_ROOT, plan, parent, altered_hash)

    altered_prefix = copy.deepcopy(record)
    altered_prefix["completed_prefix_evidence_canonical_sha256"] = "0" * 64
    with pytest.raises(batch.BatchError, match="V113_BINDING_INVALID"):
        v113._verify_record(CAMPAIGN_ROOT, plan, parent, altered_prefix)

    stale_parent = copy.deepcopy(record)
    stale_parent["parent_transition_canonical_sha256"] = "0" * 64
    with pytest.raises(batch.BatchError, match="V113_BINDING_INVALID"):
        v113._verify_record(CAMPAIGN_ROOT, plan, parent, stale_parent)

    evidence = copy.deepcopy(parent["completed_prefix_evidence"])
    evidence[0]["source_manifest_sha256"] = "0" * 64
    with pytest.raises(batch.BatchError, match="RUNTIME_TRANSITION_REUSED_PREFIX_DATE_BINDING_CHANGED"):
        batch._verify_reusable_transition_prefix(
            CAMPAIGN_ROOT, manifest, v113.predecessor.ACTIVATION_DATE, evidence
        )


def test_frozen_plan_loader_rejects_altered_controller_path_on_a_disposable_plan(monkeypatch):
    root = _new_isolated_root()
    try:
        source_plan = json.loads(Path(CAMPAIGN_ROOT / "../full_historical_campaign_zstd_v110_floor_only"
                                     / "campaign_v110_v111_pathfix.json").resolve().read_text(encoding="utf-8-sig"))
        source_plan["single_date_controller_path"] = str(Path(v116.forecast_compat.history.__file__).resolve())
        source_plan["single_date_controller_sha256"] = v116._sha(Path(v116.forecast_compat.history.__file__))
        source_plan.pop("campaign_manifest_canonical_sha256")
        source_plan["campaign_manifest_canonical_sha256"] = batch._canonical_sha(source_plan)
        plan_path = root / "altered_campaign_plan.json"
        plan_path.write_text(json.dumps(source_plan), encoding="utf-8")
        monkeypatch.setattr(v116.predecessor.v113, "PLAN_REL", plan_path.relative_to(Path.cwd()))
        original = batch.single
        batch.single = v116.predecessor.v113.frozen_plan_single
        try:
            with pytest.raises(batch.BatchError, match="CAMPAIGN_EXECUTION_SOURCE_IDENTITIES_CHANGED"):
                batch._load_campaign_plan(plan_path, transition_root=CAMPAIGN_ROOT,
                                          allow_transition_successor_preparation=True)
        finally:
            batch.single = original
    finally:
        _remove_isolated_root(root)


def test_retention_recovery_and_status_cli_run_only_against_the_isolated_campaign_copy(monkeypatch, capsys):
    root = _new_isolated_root()
    try:
        campaign, run_root, transition, progress = _build_isolated_aug24(root)
        source_receipt = json.loads((SOURCE_RUN / retention.ZSTD_RECEIPT_NAME).read_text(encoding="utf-8"))
        forecast_archive = next(row for row in source_receipt["files"]
                                if row["logical_relative_path"] == "engine/forecast.jsonl")
        monkeypatch.setattr(v116.forecast_compat.history, "ensure_owned_root", lambda path, **_: Path(path))
        original_metrics = batch._campaign_storage_metrics
        monkeypatch.setattr(batch, "_campaign_storage_metrics", lambda *_args, **_kwargs: {})
        monkeypatch.setattr(batch, "_controller_lock", nullcontext)
        monkeypatch.setattr(v116, "_load_and_verify", lambda _root: ({}, {}, transition, {}, {}))
        assert v116.main(["recover-retention", "--output-root", str(campaign), "--date", DATE]) == 0
        result = json.loads(capsys.readouterr().out)
        monkeypatch.setattr(batch, "_campaign_storage_metrics", original_metrics)
        receipt = run_root / retention.ZSTD_RECEIPT_NAME
        journal = run_root / retention.ZSTD_JOURNAL_NAME
        retirement = run_root / retention.RAW_RETIREMENT_JOURNAL_NAME
        assert receipt.is_file() and journal.is_file() and retirement.is_file()
        verified = retention.verify_zstd_retention(run_root, DATE, progress["dates"][0]["source_manifest_sha256"])
        assert verified["status"] == "COMPLETE_VERIFIED"
        assert verified["raw_removal_performed"] is True
        assert result["campaign_status"] == "INTERRUPTED"
        assert result["next_pending_dates"] == []
        assert not (run_root / "engine" / "forecast.jsonl").exists()
        source_archive = SOURCE_RUN / forecast_archive["archive_relative_path"]
        assert source_archive.is_file()

        isolated_receipt = json.loads(receipt.read_text(encoding="utf-8"))
        isolated_forecast_record = next(row for row in isolated_receipt["files"]
                                        if row["logical_relative_path"] == "engine/forecast.jsonl")
        isolated_forecast_archive = run_root / isolated_forecast_record["archive_relative_path"]
        archived_bytes = isolated_forecast_archive.read_bytes()
        isolated_forecast_archive.write_bytes(archived_bytes + b"tamper")
        with pytest.raises(retention.RetentionError, match="ZSTD_ARCHIVE_STORED_IDENTITY_MISMATCH"):
            retention.verify_zstd_retention(run_root, DATE, progress["dates"][0]["source_manifest_sha256"])
        isolated_forecast_archive.write_bytes(archived_bytes)

        assert v116.main(["batch-status", "--output-root", str(campaign)]) == 0
        status = json.loads(capsys.readouterr().out)
        assert status["completed_verified_date_count"] == 1
        assert status["dates"][0]["status"] == "COMPLETE_VERIFIED"
        assert status["retention_blocked"] is False
        assert status["retention_failure"] is None

    finally:
        _remove_isolated_root(root)


def test_v114_tail_bridge_does_not_relax_ordinary_date_frozen_forecast_checks():
    root = _new_isolated_root()
    try:
        _campaign, _run_root, transition, _progress = _build_isolated_aug24(root)
        ordinary = root / "run_2026-08-21"
        ordinary_engine = ordinary / "engine"
        ordinary_engine.mkdir(parents=True)
        (ordinary_engine / "04_FORECAST.COMPLETE.json").write_text(
            '{"result_type":"dict","status":"COMPLETE"}', encoding="utf-8"
        )
        (ordinary_engine / "forecast.jsonl").write_text("{}\n", encoding="utf-8")
        v116.forecast_compat.history._write_ledger(ordinary, {
            "decision_date": "2026-08-21", "run_root": str(ordinary.resolve()), "stages": {},
        })
        restore = v116._install_compatibility(transition)
        try:
            with pytest.raises(v116.forecast_compat.history.WorkflowError,
                               match="STAGE_04_FALLBACK_DATE_NOT_AUTHORIZED"):
                v116.forecast_compat.history._expected_stage_outputs(
                    4, ordinary / "engine"
                )
        finally:
            restore()
    finally:
        _remove_isolated_root(root)
