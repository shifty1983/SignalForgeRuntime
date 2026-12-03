from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v113 as v113


CAMPAIGN_ROOT = Path(
    "artifacts/current_run/operator_historical_runs/"
    "standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
).resolve()


def _actual_transition_context():
    parent = json.loads((CAMPAIGN_ROOT / v113.PARENT_FILENAME).read_text(encoding="utf-8"))
    plan_path = (Path.cwd() / v113.PLAN_REL).resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    return parent, {
        "campaign_id": plan["campaign_id"],
        "campaign_manifest_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
    }


def test_v113_accepts_exact_v112_controller_binding():
    parent, plan = _actual_transition_context()
    record = v113._record(CAMPAIGN_ROOT, plan, parent)
    verified = v113._verify_record(CAMPAIGN_ROOT, plan, parent, record)
    assert verified["completed_prefix_count"] == 785
    assert verified["predecessor_single_date_controller_path"] == str(v113.CONTROLLER_PATH)
    assert verified["successor_single_date_controller_path"] == str(v113.CONTROLLER_PATH)
    assert verified["successor_single_date_controller_sha256"] == v113._sha(v113.CONTROLLER_PATH)


def test_published_v113_sidecar_is_canonical_and_bound_to_actual_sources():
    parent, plan = _actual_transition_context()
    path = CAMPAIGN_ROOT / v113.FILENAME
    record = v113._read_canonical(path, "V113_TEST_TRANSITION")
    verified = v113._verify_record(CAMPAIGN_ROOT, plan, parent, record)
    assert v113._sha(path) == v113._sha(CAMPAIGN_ROOT / v113.FILENAME)
    assert verified["parent_transition_physical_sha256"] == v113.PARENT_PHYSICAL_SHA256


@pytest.mark.parametrize(
    "key,value",
    [
        ("predecessor_single_date_controller_path", "C:/unexpected/controller.py"),
        ("predecessor_single_date_controller_sha256", "0" * 64),
        ("successor_single_date_controller_path", "C:/unexpected/controller.py"),
        ("successor_single_date_controller_sha256", "1" * 64),
        ("successor_batch_adapter_path", "C:/unexpected/adapter.py"),
        ("successor_batch_adapter_sha256", "2" * 64),
        ("parent_transition_path", "C:/stale/batch_runtime_transition_v112.json"),
        ("parent_transition_physical_sha256", "3" * 64),
        ("parent_transition_canonical_sha256", "4" * 64),
        ("completed_prefix_count", 784),
        ("completed_prefix_evidence_canonical_sha256", "5" * 64),
    ],
)
def test_v113_rejects_unexpected_bindings(key, value):
    parent, plan = _actual_transition_context()
    record = v113._record(CAMPAIGN_ROOT, plan, parent)
    record[key] = value
    with pytest.raises(batch.BatchError, match="V113_BINDING_INVALID"):
        v113._verify_record(CAMPAIGN_ROOT, plan, parent, record)


def test_v113_rejects_tampered_parent_prefix():
    parent, plan = _actual_transition_context()
    record = v113._record(CAMPAIGN_ROOT, plan, parent)
    parent["completed_prefix_evidence"][0]["ledger_physical_sha256"] = "f" * 64
    with pytest.raises(batch.BatchError, match="V113_BINDING_INVALID"):
        v113._verify_record(CAMPAIGN_ROOT, plan, parent, record)


def test_resume_loads_frozen_plan_as_v100_then_restores_v103_execution_context():
    root = Path("isolated-campaign-root").resolve()
    manifest = {"campaign_id": "test"}
    plan = {"campaign_id": "test"}
    selections = []
    original_single = batch.single
    original_loader = batch._load_campaign_plan

    def plan_loader(path, *args, **kwargs):
        selections.append(batch.single)
        assert batch.single is v113.frozen_plan_single
        return {}, []

    def fake_main(argv):
        assert batch.single is v113.successor_single
        assert batch._load_campaign_plan(Path("frozen-plan.json")) == ({}, [])
        assert batch.single is v113.successor_single
        return 0

    with (
        patch.object(v113.batch, "_read_manifest", return_value=manifest),
        patch.object(v113, "_load_plan", return_value=(plan, [])),
        patch.object(v113, "_verify", return_value={"schema": v113.SCHEMA}),
        patch.object(v113.batch, "_load_campaign_plan", side_effect=plan_loader),
        patch.object(v113.batch, "main", side_effect=fake_main),
    ):
        assert v113._resume(["resume-batch", "--output-root", str(root)]) == 0

    assert selections == [v113.frozen_plan_single]
    assert batch.single is original_single
    assert batch._load_campaign_plan is original_loader

