from __future__ import annotations

import hashlib
import json
import shutil
import uuid
import unittest
from pathlib import Path
from unittest import mock

from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as workflow


def put(path: Path, data: bytes = b"fixture-bytes") -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


class SingleOperatorWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(__file__).resolve().parent / "_operator_workflow_test_data" / uuid.uuid4().hex
        self.temp.mkdir(parents=True)
        self.base = self.temp / "operator_runs"
        self.base.mkdir()
        self.addCleanup(shutil.rmtree, self.temp)
        self.patches = [
            mock.patch.object(workflow, "RUNS_ROOT", self.base),
            mock.patch.object(workflow, "_preflight_capacity", return_value={"free_bytes": 1000, "floor_bytes": 1, "reserve_bytes": 1}),
            mock.patch.object(workflow, "_date_manifest", return_value=(Path(self.temp.name) / "manifest.json", {"decision_date": "2025-08-18"}, "manifest-sha")),
            mock.patch.object(workflow, "_source_identity", return_value={"fingerprint": "source-fingerprint", "sources": {"fixture": "source-sha"}}),
            mock.patch.object(workflow, "process_identity", return_value={"pid": 101, "creation_filetime": 2020}),
            mock.patch.object(workflow, "process_is_same", return_value=False),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _write_stage_7(self, root: Path):
        engine = root / "engine"
        engine.mkdir(parents=True, exist_ok=True)
        chain = engine / "historical_option_chain.jsonl"
        chain_sha = put(chain, b"chain")
        (engine / "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json").write_text(json.dumps({"decision_date": "2025-08-18", "output_path": str(chain), "output_sha256": chain_sha}), encoding="utf-8")
        (engine / "03_STATE.COMPLETE.json").write_text('{"status":"COMPLETE"}', encoding="utf-8")
        forecast = engine / "forecast.jsonl"
        forecast_sha = put(forecast, b"forecast")
        source = Path(self.temp.name) / "decision_date=2025-08-18" / "frozen_forecast.jsonl"
        put(source, b"forecast")
        (engine / "04_FORECAST.COMPLETE.json").write_text(json.dumps({"status": "COMPLETE", "reused": True, "source": str(source), "source_sha256": forecast_sha}), encoding="utf-8")
        opportunity = engine / "opportunity.jsonl"
        opportunity_sha = put(opportunity, b"opportunity")
        (engine / "05_OPPORTUNITY.COMPLETE.json").write_text(json.dumps({"decision_date": "2025-08-18", "output": {"path": str(opportunity), "sha256": opportunity_sha}}), encoding="utf-8")
        construction = engine / "construction.jsonl"
        construction_sha = put(construction, b"construction")
        (engine / "06_CONSTRUCTION.COMPLETE.json").write_text(json.dumps({"decision_date": "2025-08-18", "status": "COMPLETE", "output_path": str(construction), "output_sha256": construction_sha}), encoding="utf-8")
        eligible = engine / "surface_valuation_eligible.jsonl"
        eligible_sha = put(eligible, b"eligible")
        blocked = engine / "surface_non_valuatable.jsonl"
        blocked_sha = put(blocked, b"blocked")
        (engine / "07_SURFACE_ELIGIBILITY.COMPLETE.json").write_text(json.dumps({"decision_date": "2025-08-18", "status": "COMPLETE", "unclassified_count": 0, "eligible_output_path": str(eligible), "eligible_output_sha256": eligible_sha, "non_valuatable_output_path": str(blocked), "non_valuatable_output_sha256": blocked_sha}), encoding="utf-8")

    def _write_stage_13(self, root: Path):
        engine = root / "engine"
        outputs = {}
        for name, payload in (("corrected_forecast.jsonl", b"corrected"), ("surface_for_valuation.jsonl", b"surface"), ("multiplier_authority_slice.jsonl", b"multipliers"), ("valuation_stage08_12.jsonl", b"valuation")):
            outputs[name] = put(engine / name, payload)
        (engine / "08_12_VALUATION.COMPLETE.json").write_text(json.dumps({"decision_date": "2025-08-18", "status": "COMPLETE", "forecast_sha256": outputs["corrected_forecast.jsonl"], "surface_for_valuation_sha256": outputs["surface_for_valuation.jsonl"], "multiplier_authority_sha256": outputs["multiplier_authority_slice.jsonl"], "valuation_output_sha256": outputs["valuation_stage08_12.jsonl"]}), encoding="utf-8")
        pareto = engine / "pareto_dispositions.jsonl"
        pareto_sha = put(pareto, b"pareto")
        (engine / "13_PARETO_RETENTION.COMPLETE.json").write_text(json.dumps({"decision_date": "2025-08-18", "status": "COMPLETE", "pareto_output_path": str(pareto), "pareto_output_sha256": pareto_sha}), encoding="utf-8")

    def test_controlled_pause_resume_stage_accounting(self):
        def invoke(date, manifest, engine, stop_after):
            self.assertEqual(date, "2025-08-18")
            active = json.loads((engine.parent / "workflow_ledger_v100.json").read_text(encoding="utf-8"))
            if stop_after == 7:
                self.assertTrue(all(active["stages"][str(i)]["status"] == "RUNNING" for i in range(2, 8)))
                self._write_stage_7(engine.parent)
                return {"status": "STAGE_07_COMPLETE"}
            self.assertTrue(all(active["stages"][str(i)]["status"] == "COMPLETE_VERIFIED" for i in range(2, 8)))
            self.assertTrue(all(active["stages"][str(i)]["status"] == "RUNNING" for i in range(8, 14)))
            self._write_stage_7(engine.parent)
            self._write_stage_13(engine.parent)
            return {"status": "STAGE_13_COMPLETE"}

        root = self.base / "fixture-run"
        with mock.patch.object(workflow, "_invoke_engine", side_effect=invoke):
            paused = workflow.run("2025-08-18", root, stop_after_stage=7)
            self.assertEqual(paused["status"], "INTERRUPTED")
            self.assertTrue(all(paused["stages"][str(i)]["status"] == "COMPLETE_VERIFIED" for i in range(2, 8)))
            self.assertTrue(all(paused["stages"][str(i)]["status"] == "PENDING" for i in range(8, 14)))
            complete = workflow.resume(root)
        self.assertEqual(complete["status"], "COMPLETE_VERIFIED")
        self.assertEqual(complete["completion_class"], "ISOLATED_RESEARCH_ONLY_NOT_CANONICALLY_ACCEPTED")
        self.assertTrue(all(complete["stages"][str(i)]["status"] == "COMPLETE_VERIFIED" for i in range(2, 14)))

    def test_changed_output_is_preserved_before_recomputation(self):
        def invoke(date, manifest, engine, stop_after):
            self._write_stage_7(engine.parent)
            if stop_after == 13:
                self._write_stage_13(engine.parent)
                return {"status": "STAGE_13_COMPLETE"}
            return {"status": "STAGE_07_COMPLETE"}
        root = self.base / "corrupt-run"
        with mock.patch.object(workflow, "_invoke_engine", side_effect=invoke):
            workflow.run("2025-08-18", root, stop_after_stage=7)
            (root / "engine" / "construction.jsonl").write_bytes(b"tampered")
            resumed = workflow.resume(root)
        self.assertEqual(resumed["status"], "COMPLETE_VERIFIED")
        preserved = list((root / "recovery_evidence").rglob("construction.jsonl"))
        self.assertTrue(preserved)
        self.assertEqual(preserved[0].read_bytes(), b"tampered")

    def test_duplicate_run_root_is_rejected(self):
        root = self.base / "duplicate"
        root.mkdir()
        with self.assertRaisesRegex(workflow.WorkflowError, "OUTPUT_ROOT_ALREADY_EXISTS"):
            workflow.run("2025-08-18", root)

    def test_same_date_cannot_be_started_twice_under_another_root(self):
        def invoke(date, manifest, engine, stop_after):
            self._write_stage_7(engine.parent)
            return {"status": "STAGE_07_COMPLETE"}
        with mock.patch.object(workflow, "_invoke_engine", side_effect=invoke):
            workflow.run("2025-08-18", self.base / "first", stop_after_stage=7)
            with self.assertRaisesRegex(workflow.WorkflowError, "DATE_ALREADY_HAS_OPERATOR_RUN"):
                workflow.run("2025-08-18", self.base / "second", stop_after_stage=7)

    def test_outside_owned_root_is_rejected(self):
        with self.assertRaisesRegex(workflow.WorkflowError, "OUTPUT_ROOT_OUTSIDE_OPERATOR_RUNS"):
            workflow.ensure_owned_root(Path(self.temp.name) / "outside")

    def test_capacity_failure_is_fail_closed(self):
        self.patches[1].stop()
        with mock.patch.object(workflow.shutil, "disk_usage", return_value=mock.Mock(free=1)):
            with self.assertRaisesRegex(workflow.WorkflowError, "CAPACITY_FLOOR_OR_RESERVE_FAILED"):
                workflow._preflight_capacity(self.base)

    def test_interrupted_atomic_publication_retains_pending_evidence(self):
        target = self.base / "atomic.json"
        with mock.patch.object(workflow.os, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                workflow.atomic_json(target, {"safe": True})
        self.assertFalse(target.exists())
        pending = list(self.base.glob("atomic.json.pending.*"))
        self.assertEqual(len(pending), 1)
        self.assertEqual(json.loads(pending[0].read_text(encoding="utf-8")), {"safe": True})

    def test_cleanup_report_never_deletes(self):
        root = self.base / "cleanup"
        root.mkdir()
        ledger = {"schema": "test", "run_id": "cleanup", "decision_date": "2025-08-18", "stages": {}, "status": "COMPLETE_VERIFIED"}
        workflow._write_ledger(root, ledger)
        artifact = root / "engine" / "stage.bin"
        put(artifact)
        report = workflow.cleanup_report(root)
        self.assertFalse(report["automatic_deletion_performed"])
        self.assertTrue(report["cleanup_report_excluded_from_own_inventory"])
        self.assertFalse(any(row["path"].endswith("cleanup_report_v100.json") for row in report["files"]))
        self.assertTrue(artifact.exists())
        self.assertTrue(all(row["disposition_recommendation"].startswith("RETAIN") for row in report["files"]))

    def test_unknown_process_identity_is_treated_as_live(self):
        self.patches[5].stop()
        with mock.patch.object(workflow, "_win_process_matches", return_value=None):
            self.assertTrue(workflow.process_is_same({"pid": 123, "creation_filetime": 456}))
        with mock.patch.object(workflow, "_win_process_matches", return_value=False):
            self.assertFalse(workflow.process_is_same({"pid": 123, "creation_filetime": 456}))

    def test_run_failure_marks_inflight_stages_failed(self):
        def fail(date, manifest, engine, stop_after):
            raise RuntimeError("fixture-stage-stop")
        root = self.base / "failed-run"
        with mock.patch.object(workflow, "_invoke_engine", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "fixture-stage-stop"):
                workflow.run("2025-08-18", root, stop_after_stage=7)
        ledger = workflow._read_ledger(root)
        self.assertEqual(ledger["status"], "FAILED")
        self.assertTrue(all(ledger["stages"][str(i)]["status"] == "FAILED" for i in range(2, 8)))


if __name__ == "__main__":
    unittest.main()
