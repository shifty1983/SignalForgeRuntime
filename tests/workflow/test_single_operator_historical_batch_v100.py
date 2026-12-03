from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
import uuid
import unittest
from unittest.mock import patch

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single


class HistoricalBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        self.base = repo_root / "artifacts" / "current_run" / ("_batch_testdata_" + uuid.uuid4().hex[:12])
        self.base.mkdir()
        self.runs = self.base / "runs"
        self.runs.mkdir()
        self.index = self.base / "source_index.json"
        self.manifests = {}
        dates = ("2023-07-03", "2023-07-05", "2023-07-06")
        rows = []
        for date_value in dates:
            path = self.base / (date_value + ".json")
            payload = {"decision_date": date_value, "future_bindings": 0, "cross_date_bindings": 0}
            path.write_text(json.dumps(payload), encoding="utf-8")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            rows.append({"decision_date": date_value, "path": str(path), "sha256": digest, "status": "READY_FOR_FULL_MATERIALIZATION"})
            self.manifests[date_value] = (path, payload, digest)
        self.index.write_text(json.dumps({"manifests": rows}), encoding="utf-8")
        self._run_calls: list[str] = []
        self._resume_calls: list[str] = []
        self._install_patches()

    def tearDown(self) -> None:
        for item in reversed(self._patches):
            item.stop()

    def _install_patches(self) -> None:
        self._patches = [
            patch.object(single, "RUNS_ROOT", self.runs),
            patch.object(single, "SOURCE_INDEX", self.index),
            patch.object(single, "_date_manifest", side_effect=lambda value: self.manifests[value]),
            patch.object(single, "_preflight_capacity", return_value={"free_bytes": 200 * 1024**3, "floor_bytes": 70 * 1024**3, "reserve_bytes": 5 * 1024**3}),
            patch.object(batch, "GLOBAL_LOCK_PATH", self.runs / ".batch.lock"),
            patch.object(single, "process_identity", return_value={"pid": os.getpid(), "creation_filetime": 1}),
            patch.object(single, "process_is_same", return_value=False),
        ]
        for item in self._patches:
            item.start()

    def _write_ledger(self, run_root: Path, date_value: str, status: str = "COMPLETE_VERIFIED") -> None:
        run_root.mkdir(parents=True, exist_ok=True)
        stages = {str(i): {"status": "COMPLETE_VERIFIED" if status == "COMPLETE_VERIFIED" else "PENDING", "outputs": []} for i in range(2, 14)}
        path, _payload, digest = self.manifests[date_value]
        ledger = {"schema": "signalforge_single_operator_historical_workflow_v100", "run_id": run_root.name, "decision_date": date_value, "run_root": str(run_root), "engine_root": str(run_root / "engine"), "source_manifest": str(path), "source_manifest_sha256": digest, "manifest_payload_identity": single.canonical_sha(_payload), "source_identity": {}, "status": status, "stages": stages}
        ledger["ledger_sha256"] = single.canonical_sha(ledger)
        (run_root / "workflow_ledger_v100.json").write_text(json.dumps(ledger), encoding="utf-8")

    def _read_ledger(self, run_root: Path) -> dict:
        data = json.loads((run_root / "workflow_ledger_v100.json").read_text(encoding="utf-8"))
        digest = data.pop("ledger_sha256")
        self.assertEqual(digest, single.canonical_sha(data))
        data["ledger_sha256"] = digest
        return data

    def test_deep_run_root_uses_windows_safe_recovery_evidence_paths(self) -> None:
        run_root = self.runs
        while len(str(run_root.resolve())) < 183:
            missing = 183 - len(str(run_root.resolve()))
            run_root = run_root / ("d" + "x" * max(0, missing - 2))
            run_root.mkdir()
        legacy_evidence = run_root / "recovery_evidence" / ("stage_02_onward_" + "f" * 32)
        self.assertGreater(len(str(legacy_evidence.resolve())), 248)
        engine_root = run_root / "engine"
        engine_root.mkdir()
        ledger = {
            "engine_root": str(engine_root),
            "stages": {str(stage): {"status": "FAILED" if stage == 2 else "PENDING", "outputs": []}
                       for stage in range(2, 14)},
            "recovery_actions": [],
        }
        single._preserve_and_restart_from_earliest_unverified(run_root, ledger)
        evidence = Path(ledger["stages"]["2"]["preserved_evidence"])
        self.assertTrue(evidence.is_dir())
        self.assertLessEqual(len(str(evidence)), 240)
        self.assertEqual(len(ledger["recovery_actions"]), 1)

    def _seed_composite_files(self, run_root: Path, *, include_marker: bool = True) -> dict[str, bytes]:
        engine = run_root / "engine"
        engine.mkdir(parents=True, exist_ok=True)
        values = {}
        for index, name in enumerate(single.STAGE_FILES[8]):
            if name == single.STAGE_FILES[8][0] and not include_marker:
                continue
            payload = (f"fixture-{index}-" + name).encode("ascii")
            (engine / name).write_bytes(payload)
            values[name] = payload
        return values

    def _composite_ledger(self, run_root: Path) -> dict:
        return {
            "decision_date": "2023-07-03",
            "engine_root": str(run_root / "engine"),
            "stages": {str(stage): {"stage": single.STAGE_NAMES[stage], "status": "FAILED", "outputs": []}
                       for stage in range(2, 14)},
            "recovery_actions": [],
        }

    def test_composite_recovery_uses_windows_safe_paths_and_preserves_legacy_directory(self) -> None:
        run_root = self.runs
        while len(str(run_root.resolve())) < 182:
            run_root = run_root / ("d" + "x" * max(1, 182 - len(str(run_root.resolve())) - 1))
        legacy = run_root / "recovery_evidence" / ("stage_08_12_composite_" + "a" * 16)
        legacy.mkdir(parents=True)
        payloads = self._seed_composite_files(run_root)
        ledger = self._composite_ledger(run_root)

        single._preserve_composite_stage_for_rerun(run_root, ledger)

        self.assertTrue(legacy.is_dir())
        evidence = Path(ledger["stages"]["8"]["preserved_evidence"])
        self.assertLessEqual(max(len(str(evidence / name)) for name in payloads),
                             single.COMPOSITE_RECOVERY_MAX_PATH_CHARS)
        for name, payload in payloads.items():
            self.assertEqual(payload, (evidence / name).read_bytes())
            self.assertFalse((run_root / "engine" / name).exists())
        self.assertEqual("INTERRUPTED", ledger["stages"]["8"]["status"])

    def test_composite_recovery_missing_marker_fails_without_manufacturing_completion(self) -> None:
        run_root = self.runs
        payloads = self._seed_composite_files(run_root, include_marker=False)
        ledger = self._composite_ledger(run_root)
        with self.assertRaisesRegex(single.WorkflowError, "COMPLETION_MARKER_MISSING"):
            single._preserve_composite_stage_for_rerun(run_root, ledger)
        self.assertFalse((run_root / "engine" / single.STAGE_FILES[8][0]).exists())
        self.assertEqual(payloads[single.STAGE_FILES[8][1]],
                         (run_root / "engine" / single.STAGE_FILES[8][1]).read_bytes())
        self.assertFalse((run_root / "recovery_evidence").exists())

    def test_composite_recovery_resumes_after_move_before_journal_update_and_is_idempotent(self) -> None:
        run_root = self.runs
        payloads = self._seed_composite_files(run_root)
        ledger = self._composite_ledger(run_root)
        original_write = single._write_composite_recovery_journal
        journal_writes = 0

        def interrupt_after_first_move(path, value):
            nonlocal journal_writes
            journal_writes += 1
            if journal_writes == 2:
                raise OSError("simulated interruption after atomic file move")
            return original_write(path, value)

        with patch.object(single, "_write_composite_recovery_journal", side_effect=interrupt_after_first_move):
            with self.assertRaisesRegex(OSError, "simulated interruption"):
                single._preserve_composite_stage_for_rerun(run_root, ledger)

        recovery_root = run_root / "recovery_evidence"
        journal_path = single._incomplete_composite_recovery_journals(recovery_root)[0]
        journal = single._read_composite_recovery_journal(journal_path, run_root)
        single._finish_composite_recovery_journal(journal_path, journal, run_root)
        single._record_composite_recovery_action(run_root, ledger, journal_path, journal)
        evidence = Path(journal["evidence_root"])
        for name, payload in payloads.items():
            self.assertEqual(payload, (evidence / name).read_bytes())
        complete_bytes = journal_path.read_bytes()
        single._finish_composite_recovery_journal(journal_path, journal, run_root)
        self.assertEqual(complete_bytes, journal_path.read_bytes())
        self.assertEqual(1, len(ledger["recovery_actions"]))
        self.assertEqual([], single._incomplete_composite_recovery_journals(recovery_root))

    def test_resume_reconciles_partial_composite_move_before_engine_invocation(self) -> None:
        run_root = self.runs / "resume_after_composite_recovery"
        payloads = self._seed_composite_files(run_root)
        self._write_ledger(run_root, "2023-07-03", status="FAILED")
        ledger = self._read_ledger(run_root)
        manifest_path, payload, manifest_sha = self.manifests["2023-07-03"]
        ledger.update(decision_date="2023-07-03", status="FAILED",
                      manifest_payload_identity=single.canonical_sha(payload), source_identity={})
        single._write_ledger(run_root, ledger)

        original_write = single._write_composite_recovery_journal
        writes = 0

        def interrupt_after_first_move(path, value):
            nonlocal writes
            writes += 1
            if writes == 2:
                raise OSError("simulated interrupted recovery publication")
            return original_write(path, value)

        with patch.object(single, "_write_composite_recovery_journal", side_effect=interrupt_after_first_move):
            with self.assertRaisesRegex(OSError, "interrupted recovery publication"):
                single._preserve_composite_stage_for_rerun(run_root, ledger)

        def mark_verified(_run_root, active_ledger, through):
            for stage in range(2, through + 1):
                active_ledger["stages"][str(stage)]["status"] = "COMPLETE_VERIFIED"

        def fake_engine(_date, _manifest, engine_root, _stop_after, *, storage_guard=None):
            self.assertFalse((engine_root / single.STAGE_FILES[8][0]).exists())
            self.assertEqual(set(payloads), {p.name for p in (run_root / "recovery_evidence").rglob("*") if p.is_file() and p.name in payloads})
            return {"status": "STAGE_13_COMPLETE"}

        source_identity = {"sources": {}, "fingerprint": "fixture"}
        with patch.object(single, "_date_manifest", return_value=(manifest_path, payload, manifest_sha)), \
                patch.object(single, "_source_identity", return_value=source_identity), \
                patch.object(single, "_same_calculation_identity", return_value=True), \
                patch.object(single, "_preflight_capacity", return_value={"free_bytes": 200 * 1024**3}), \
                patch.object(single, "_acquire", return_value=run_root / "operator.lock.json"), \
                patch.object(single, "_release"), \
                patch.object(single, "_verify_completed"), \
                patch.object(single, "_record_completed_stages", side_effect=mark_verified), \
                patch.object(single, "_invoke_engine", side_effect=fake_engine) as invoke:
            resumed = single.resume(run_root)

        self.assertEqual("COMPLETE_VERIFIED", resumed["status"])
        self.assertEqual(1, invoke.call_count)
        self.assertTrue(any(action.get("action") == "PRESERVE_AND_RERUN_COMPOSITE_STAGE_08_12"
                            for action in resumed["recovery_actions"]))

    def test_composite_recovery_rejects_source_identity_change_after_journaling(self) -> None:
        run_root = self.runs
        self._seed_composite_files(run_root)
        ledger = self._composite_ledger(run_root)
        original_finish = single._finish_composite_recovery_journal
        captured = {}

        def stop_after_journal(path, journal, root):
            captured["path"] = path
            captured["journal"] = journal
            raise OSError("stop before recovery move")

        with patch.object(single, "_finish_composite_recovery_journal", side_effect=stop_after_journal):
            with self.assertRaisesRegex(OSError, "stop before recovery move"):
                single._preserve_composite_stage_for_rerun(run_root, ledger)
        journal_path = captured["path"]
        journal = single._read_composite_recovery_journal(journal_path, run_root)
        changed = run_root / "engine" / single.STAGE_FILES[8][1]
        changed.write_bytes(b"changed-after-recovery-inventory")
        with self.assertRaisesRegex(single.WorkflowError, "SOURCE_TARGET_IDENTITY_CONFLICT"):
            original_finish(journal_path, journal, run_root)

    def test_composite_recovery_rejects_malformed_journal(self) -> None:
        run_root = self.runs
        self._seed_composite_files(run_root)
        ledger = self._composite_ledger(run_root)
        captured = {}

        def stop_after_journal(path, journal, root):
            captured["path"] = path
            raise OSError("stop before recovery move")

        with patch.object(single, "_finish_composite_recovery_journal", side_effect=stop_after_journal):
            with self.assertRaisesRegex(OSError, "stop before recovery move"):
                single._preserve_composite_stage_for_rerun(run_root, ledger)
        journal_path = captured["path"]
        journal_path.write_text("{malformed", encoding="ascii")
        with self.assertRaisesRegex(single.WorkflowError, "JOURNAL_MALFORMED"):
            single._incomplete_composite_recovery_journals(journal_path.parent)

    def _fake_run(self, date_value: str, run_root: Path, *, stop_after_stage: int = 13) -> dict:
        self._run_calls.append(date_value)
        self._write_ledger(run_root, date_value)
        return self._read_ledger(run_root)

    def _fake_resume(self, run_root: Path) -> dict:
        ledger = self._read_ledger(run_root)
        self._resume_calls.append(ledger["decision_date"])
        self._write_ledger(run_root, ledger["decision_date"], "COMPLETE_VERIFIED")
        return self._read_ledger(run_root)

    def _fixture_stage_output(self, engine: Path, name: str, payload: bytes) -> tuple[Path, str]:
        path = engine / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return path, hashlib.sha256(payload).hexdigest()

    def _seed_valid_stage02_07(self, run_root: Path, date_value: str) -> dict:
        engine = run_root / "engine"
        engine.mkdir(parents=True, exist_ok=True)
        date_text = date_value
        _path, _payload, manifest_sha = self.manifests[date_value]
        stage_outputs = {}

        checkpoint, chain_sha = self._fixture_stage_output(engine, "historical_option_chain.jsonl", b"fixture option chain\n")
        (engine / single.STAGE_FILES[2][0]).write_text(json.dumps({"decision_date": date_text, "output_path": str(checkpoint), "output_sha256": chain_sha}), encoding="utf-8")
        stage_outputs[2] = single._expected_stage_outputs(2, engine)
        (engine / single.STAGE_FILES[3][0]).write_text(json.dumps({"decision_date": date_text, "status": "COMPLETE"}), encoding="utf-8")
        stage_outputs[3] = single._expected_stage_outputs(3, engine)

        source = self.base / ("decision_date=" + date_text) / "accepted_forecast.jsonl"
        source.parent.mkdir(parents=True, exist_ok=True)
        source_payload = b"fixture frozen forecast\n"
        source.write_bytes(source_payload)
        source_sha = hashlib.sha256(source_payload).hexdigest()
        (engine / "forecast.jsonl").write_bytes(source_payload)
        (engine / single.STAGE_FILES[4][0]).write_text(json.dumps({"decision_date": date_text, "status": "COMPLETE", "reused": True, "source": str(source), "source_sha256": source_sha}), encoding="utf-8")
        stage_outputs[4] = single._expected_stage_outputs(4, engine)

        opportunity, opportunity_sha = self._fixture_stage_output(engine, "opportunity.jsonl", b"fixture opportunity\n")
        (engine / single.STAGE_FILES[5][0]).write_text(json.dumps({"decision_date": date_text, "output": {"path": str(opportunity), "sha256": opportunity_sha}}), encoding="utf-8")
        stage_outputs[5] = single._expected_stage_outputs(5, engine)
        construction, construction_sha = self._fixture_stage_output(engine, "construction.jsonl", b"fixture construction\n")
        (engine / single.STAGE_FILES[6][0]).write_text(json.dumps({"decision_date": date_text, "status": "COMPLETE", "output_path": str(construction), "output_sha256": construction_sha}), encoding="utf-8")
        stage_outputs[6] = single._expected_stage_outputs(6, engine)
        eligible, eligible_sha = self._fixture_stage_output(engine, "surface_valuation_eligible.jsonl", b"fixture eligible\n")
        nonvaluatable, nonvaluatable_sha = self._fixture_stage_output(engine, "surface_non_valuatable.jsonl", b"fixture non-valuatable\n")
        (engine / single.STAGE_FILES[7][0]).write_text(json.dumps({"decision_date": date_text, "status": "COMPLETE", "unclassified_count": 0, "eligible_output_path": str(eligible), "eligible_output_sha256": eligible_sha, "non_valuatable_output_path": str(nonvaluatable), "non_valuatable_output_sha256": nonvaluatable_sha}), encoding="utf-8")
        stage_outputs[7] = single._expected_stage_outputs(7, engine)

        identity = {"fingerprint": "fixture-calculation-identity", "sources": {"controller": "old-controller", "orchestrator": "fixture-orchestrator", "source_index": "fixture-index", "date_source_manifest": manifest_sha, "multiplier_registry": "fixture-multiplier"}}
        ledger = {"schema": "signalforge_single_operator_historical_workflow_v100", "run_id": run_root.name, "decision_date": date_text, "run_root": str(run_root), "engine_root": str(engine), "source_manifest": str(self.manifests[date_value][0]), "source_manifest_sha256": manifest_sha, "manifest_payload_identity": single.canonical_sha(self.manifests[date_value][1]), "source_identity": identity, "status": "INTERRUPTED", "stages": {str(i): {"stage": single.STAGE_NAMES[i], "status": "COMPLETE_VERIFIED" if i <= 7 else "PENDING", "started_utc": "fixture-start", "verified_utc": "fixture-verified" if i <= 7 else None, "outputs": [{"path": str(p), "bytes": p.stat().st_size, "sha256": single.sha256(p)} for p in stage_outputs[i]] if i <= 7 else []} for i in range(2, 14)}}
        ledger["ledger_sha256"] = single.canonical_sha(ledger)
        (run_root / "workflow_ledger_v100.json").write_text(json.dumps(ledger), encoding="utf-8")
        return identity

    def _fixture_finish_stage08_13(self, date_value: str, _manifest: Path, engine: Path, _stop_after: int) -> dict:
        names = single.STAGE_FILES[8][1:]
        outputs = [self._fixture_stage_output(engine, name, ("fixture-" + name).encode())[1] for name in names]
        fields = {"forecast_sha256": outputs[0], "surface_for_valuation_sha256": outputs[1], "multiplier_authority_sha256": outputs[2], "valuation_output_sha256": outputs[3]}
        (engine / single.STAGE_FILES[8][0]).write_text(json.dumps({"decision_date": date_value, "status": "COMPLETE", **fields}), encoding="utf-8")
        pareto, pareto_sha = self._fixture_stage_output(engine, single.STAGE_FILES[13][1], b"fixture pareto\n")
        (engine / single.STAGE_FILES[13][0]).write_text(json.dumps({"decision_date": date_value, "status": "COMPLETE", "pareto_output_path": str(pareto), "pareto_output_sha256": pareto_sha}), encoding="utf-8")
        return {"status": "STAGE_13_COMPLETE"}

    def test_calendar_selects_ready_dates_and_skips_non_sessions(self) -> None:
        rows = json.loads(self.index.read_text(encoding="utf-8"))["manifests"]
        rows.insert(1, {"decision_date": "2023-07-04", "status": "NO_READY_SOURCE"})
        self.index.write_text(json.dumps({"manifests": rows}), encoding="utf-8")
        _digest, selected = batch._date_rows("2023-07-03", "2023-07-06")
        self.assertEqual(["2023-07-03", "2023-07-05", "2023-07-06"], [row["date"] for row in selected])

    def test_full_inventory_classification_keeps_acceptance_isolation_and_source_gaps_distinct(self) -> None:
        accepted = {"2023-06-26"}
        isolated = {"2023-07-06"}
        cases = [
            ("2023-06-26", "READY_FOR_FULL_MATERIALIZATION", "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY"),
            ("2023-06-27", "READY_FOR_FULL_MATERIALIZATION", "PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE"),
            ("2023-07-06", "READY_FOR_FULL_MATERIALIZATION", "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED"),
            ("2023-07-07", "READY_FOR_FULL_MATERIALIZATION", "PENDING_FULL_CAMPAIGN"),
            ("2023-07-08", "NO_READY_SOURCE", "SOURCE_CALENDAR_NOT_READY_OR_OUTSIDE_CAMPAIGN"),
            ("2026-08-27", "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE", "BLOCKED_SOURCE_EVIDENCE"),
        ]
        for value_date, status, expected in cases:
            with self.subTest(date=value_date):
                self.assertEqual(expected, batch._inventory_classification(value_date, status, accepted, isolated, "2026-08-26"))

    def test_alternate_date_exception_records_physical_mismatch_and_loader_gap(self) -> None:
        manifest = self.base / "2026-08-27.json"
        manifest.write_text(json.dumps({"status": "READY_WITH_GENUINE_SOURCE_GAP"}), encoding="utf-8")
        actual = hashlib.sha256(manifest.read_bytes()).hexdigest()
        row = {
            "decision_date": "2026-08-27",
            "status": "READY_FOR_FULL_MATERIALIZATION_ALTERNATE_CANONICAL_SOURCE",
            "path": "2026-08-27.json",
            "sha256": "b" * 64,
            "alternate_source_binding": {"source_classification": "ALTERNATE"},
        }
        with patch.object(single, "ROOT", self.base):
            evidence = batch._unresolved_source_record(row)
        self.assertEqual(actual, evidence["current_manifest_physical_sha256"])
        self.assertNotEqual(row["sha256"], evidence["current_manifest_physical_sha256"])
        self.assertEqual("READY_WITH_GENUINE_SOURCE_GAP", evidence["manifest_status"])
        self.assertEqual(
            ["SOURCE_MANIFEST_PHYSICAL_HASH_MISMATCH",
             "SOURCE_MANIFEST_REPORTS_GENUINE_SOURCE_GAP",
             "EXISTING_SINGLE_DATE_LOADER_REJECTS_ALTERNATE_READY_STATUS"],
            evidence["blockers"],
        )
        self.assertFalse(evidence["scheduled"])

    def test_run_batch_persists_each_date_and_resume_reuses_completed_dates(self) -> None:
        with patch.object(single, "run", side_effect=self._fake_run), patch.object(single, "_verify_completed"):
            result = batch.run_batch("2023-07-03", "2023-07-06", self.runs / "batch_test")
        self.assertEqual("COMPLETE_VERIFIED", result["status"])
        self.assertEqual(["2023-07-03", "2023-07-05", "2023-07-06"], self._run_calls)
        self.assertTrue(all(row["status"] == "COMPLETE_VERIFIED" for row in result["dates"]))
        with patch.object(single, "_read_ledger", side_effect=self._read_ledger), patch.object(single, "_verify_completed"):
            resumed = batch.resume_batch(self.runs / "batch_test")
        self.assertEqual("COMPLETE_VERIFIED", resumed["status"])
        self.assertEqual(3, len(self._run_calls))

    def test_interrupted_date_resumes_through_original_controller(self) -> None:
        root = self.runs / "batch_interrupt"

        def interrupt(date_value: str, run_root: Path, *, stop_after_stage: int = 13) -> None:
            self._run_calls.append(date_value)
            self._write_ledger(run_root, date_value, "PENDING")
            raise KeyboardInterrupt()

        with patch.object(single, "run", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                batch.run_batch("2023-07-03", "2023-07-03", root)
        state = batch._read_manifest(root)
        self.assertEqual("INTERRUPTED", state["status"])
        self.assertEqual("INTERRUPTED", state["dates"][0]["status"])
        self.assertEqual({"PENDING"}, set(state["dates"][0]["stage_statuses"].values()))
        with patch.object(single, "_read_ledger", side_effect=self._read_ledger), patch.object(single, "resume", side_effect=self._fake_resume), patch.object(single, "_verify_completed"):
            completed = batch.resume_batch(root)
        self.assertEqual(["2023-07-03"], self._resume_calls)
        self.assertEqual("COMPLETE_VERIFIED", completed["dates"][0]["status"])
        self.assertEqual(12, len(completed["dates"][0]["stage_outputs"]))

    def test_batch_resume_calls_real_single_date_resume_and_reuses_verified_prefix(self) -> None:
        root = self.runs / "batch_real_resume_fixture"
        seeded_identity = {}

        def interrupt_after_seed(date_value: str, run_root: Path, *, stop_after_stage: int = 13) -> None:
            seeded_identity.update(self._seed_valid_stage02_07(run_root, date_value))
            raise KeyboardInterrupt()

        with patch.object(single, "run", side_effect=interrupt_after_seed):
            with self.assertRaises(KeyboardInterrupt):
                batch.run_batch("2023-07-03", "2023-07-03", root)
        ledger_before = self._read_ledger(root / "run_2023-07-03")
        prefix_before = {stage: ledger_before["stages"][str(stage)]["outputs"] for stage in range(2, 8)}
        started_before = {stage: ledger_before["stages"][str(stage)]["started_utc"] for stage in range(2, 8)}
        current_identity = {"fingerprint": "fixture-calculation-identity", "sources": {**seeded_identity["sources"], "controller": "new-controller"}}
        with patch.object(single, "_source_identity", return_value=current_identity), patch.object(single, "_invoke_engine", side_effect=self._fixture_finish_stage08_13):
            completed = batch.resume_batch(root)
        ledger_after = self._read_ledger(root / "run_2023-07-03")
        self.assertEqual("COMPLETE_VERIFIED", completed["status"])
        self.assertEqual(prefix_before, {stage: ledger_after["stages"][str(stage)]["outputs"] for stage in range(2, 8)})
        self.assertEqual(started_before, {stage: ledger_after["stages"][str(stage)]["started_utc"] for stage in range(2, 8)})
        self.assertTrue(all(ledger_after["stages"][str(stage)]["status"] == "COMPLETE_VERIFIED" for stage in range(2, 14)))

    def test_calendar_or_manifest_change_fails_closed_on_resume(self) -> None:
        with patch.object(single, "run", side_effect=self._fake_run), patch.object(single, "_verify_completed"):
            batch.run_batch("2023-07-03", "2023-07-03", self.runs / "batch_changed")
        self.index.write_text(self.index.read_text(encoding="utf-8") + " ", encoding="utf-8")
        with self.assertRaisesRegex(batch.BatchError, "SOURCE_CALENDAR_CHANGED"):
            batch.resume_batch(self.runs / "batch_changed")

    def test_concurrent_batch_lock_is_rejected(self) -> None:
        with batch._controller_lock():
            with self.assertRaisesRegex(batch.BatchError, "ANOTHER_HISTORICAL_BATCH_CONTROLLER"):
                with batch._controller_lock():
                    pass

    def test_cleanup_report_inventories_without_deleting(self) -> None:
        with patch.object(single, "run", side_effect=self._fake_run), patch.object(single, "_verify_completed"):
            batch.run_batch("2023-07-03", "2023-07-03", self.runs / "batch_cleanup")
        report = batch.batch_cleanup_report(self.runs / "batch_cleanup")
        self.assertFalse(report["automatic_deletion_performed"])
        self.assertGreater(report["files_inventoried"], 0)
        supplied = report.pop("canonical_sha256")
        self.assertEqual(supplied, single.canonical_sha(report))
        self.assertTrue((self.runs / "batch_cleanup" / "run_2023-07-03" / "workflow_ledger_v100.json").is_file())

    def test_capacity_failure_is_recorded_and_stops_before_date_run(self) -> None:
        root = self.runs / "batch_capacity"
        with patch.object(single, "_preflight_capacity", side_effect=single.WorkflowError("CAPACITY_FLOOR_OR_RESERVE_FAILED")), patch.object(single, "run", side_effect=self._fake_run):
            with self.assertRaisesRegex(single.WorkflowError, "CAPACITY_FLOOR_OR_RESERVE_FAILED"):
                batch.run_batch("2023-07-03", "2023-07-03", root)
        state = batch._read_manifest(root)
        self.assertEqual("FAILED", state["status"])
        self.assertEqual("CAPACITY_FLOOR_OR_RESERVE_FAILED", state["failure"]["message"])
        self.assertEqual([], self._run_calls)
        self.assertFalse((root / "run_2023-07-03").exists())

    def test_existing_batch_root_cannot_be_reused_for_a_second_run(self) -> None:
        root = self.runs / "batch_duplicate"
        with patch.object(single, "run", side_effect=self._fake_run), patch.object(single, "_verify_completed"):
            batch.run_batch("2023-07-03", "2023-07-03", root)
            with self.assertRaisesRegex(single.WorkflowError, "OUTPUT_ROOT_ALREADY_EXISTS"):
                batch.run_batch("2023-07-03", "2023-07-03", root)
        self.assertEqual(["2023-07-03"], self._run_calls)

    def test_campaign_storage_pause_then_resume_uses_same_plan_and_date(self) -> None:
        root = self.runs / "campaign_pause_resume"
        plan_path = self.base / "campaign_plan.json"
        plan_path.write_text("{}", encoding="utf-8")
        plan = {
            "campaign_id": "fixture_campaign",
            "campaign_start_date": "2023-07-03",
            "campaign_end_date": "2023-07-03",
            "source_calendar_sha256": hashlib.sha256(self.index.read_bytes()).hexdigest(),
            "campaign_manifest_canonical_sha256": single.canonical_sha({}),
            "campaign_date_count": 1,
            "campaign_dates": [{"date": "2023-07-03", "calendar_status": "READY_FOR_FULL_MATERIALIZATION", "source_manifest": str(self.manifests["2023-07-03"][0]), "source_manifest_sha256": self.manifests["2023-07-03"][2], "source_payload_identity": single.canonical_sha(self.manifests["2023-07-03"][1])}],
            "accepted_prefix_date_count": 443,
            "isolated_verified_runs": [{} for _ in range(7)],
            "classification_counts": {"PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE": 78},
            "source_calendar_date_count": 1317,
            "full_inventory_ready": False,
            "standard_ready_scope_launchable": True,
            "overall_source_calendar_complete": False,
            "blocked_source_date_count": 1,
            "unresolved_source_date_count": 1,
            "unresolved_source_dates": [{"date": "2026-08-27", "classification": "BLOCKED_SOURCE_EVIDENCE", "scheduled": False}],
            "unsupported_source_date_count": 0,
            "unsupported_source_dates": [],
            "storage_profile": {"conservative_per_date_budget_bytes": 1000},
        }
        with patch.object(batch, "_load_campaign_plan", return_value=(plan, plan["campaign_dates"])), \
             patch.object(batch.shutil, "disk_usage", return_value=SimpleNamespace(free=single.CAPACITY_FLOOR_BYTES + single.CAPACITY_RESERVE_BYTES + 999)), \
             patch.object(single, "run", side_effect=self._fake_run):
            paused = batch.run_batch(None, None, root, campaign_manifest=plan_path)
        self.assertEqual("STORAGE_PAUSED", paused["status"])
        self.assertEqual([], self._run_calls)
        self.assertEqual("2023-07-03", paused["storage_pause"]["date"])
        self.assertEqual("PENDING", paused["dates"][0]["status"])

        with patch.object(batch, "_load_campaign_plan", return_value=(plan, plan["campaign_dates"])), \
             patch.object(batch.shutil, "disk_usage", return_value=SimpleNamespace(free=200 * 1024**3)), \
             patch.object(single, "_read_ledger", side_effect=self._read_ledger), \
             patch.object(single, "_verify_completed"), patch.object(single, "run", side_effect=self._fake_run):
            resumed = batch.resume_batch(root)
        self.assertEqual("COMPLETE_WITH_BLOCKED_SOURCE_EXCEPTIONS", resumed["status"])
        self.assertEqual(["2023-07-03"], self._run_calls)
        self.assertEqual(1, resumed["storage_summary"]["newly_completed_dates"])
        self.assertEqual(0, resumed["storage_summary"]["remaining_campaign_dates"])
        self.assertFalse(resumed["storage_summary"]["overall_source_calendar_complete"])
        self.assertEqual(1, resumed["storage_summary"]["blocked_source_dates"])
        self.assertGreater(resumed["dates"][0]["actual_storage_bytes_on_disk"], 0)
        status = batch.batch_status(root)
        self.assertEqual("COMPLETE_WITH_BLOCKED_SOURCE_EXCEPTIONS", status["status"])
        self.assertFalse(status["overall_source_calendar_complete"])
        self.assertEqual(1, status["campaign_summary"]["blocked_source_dates"])
        self.assertEqual({"COMPLETE_VERIFIED": 1}, status["date_status_counts"])

    def test_floor_is_only_campaign_capacity_blocker_even_when_estimate_exceeds_old_cap(self) -> None:
        root = self.runs / "campaign_floor_only"
        plan_path = self.base / "campaign_floor_only.json"
        plan_path.write_text("{}", encoding="utf-8")
        date_path, payload, manifest_sha = self.manifests["2023-07-03"]
        plan = {
            "campaign_id": "fixture_floor_only",
            "campaign_start_date": "2023-07-03", "campaign_end_date": "2023-07-03",
            "source_calendar_sha256": hashlib.sha256(self.index.read_bytes()).hexdigest(),
            "campaign_manifest_canonical_sha256": single.canonical_sha({}), "campaign_date_count": 1,
            "campaign_dates": [{"date": "2023-07-03", "calendar_status": "READY_FOR_FULL_MATERIALIZATION",
                                "source_manifest": str(date_path), "source_manifest_sha256": manifest_sha,
                                "source_payload_identity": single.canonical_sha(payload)}],
            "accepted_prefix_date_count": 443, "isolated_verified_runs": [{} for _ in range(7)],
            "classification_counts": {"PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE": 78},
            "source_calendar_date_count": 1317, "standard_ready_scope_launchable": True,
            "overall_source_calendar_complete": False, "blocked_source_date_count": 1,
            "unresolved_source_date_count": 1,
            "unresolved_source_dates": [{"date": "2026-08-27", "classification": "BLOCKED_SOURCE_EVIDENCE"}],
            "storage_profile": {"conservative_per_date_budget_bytes": 1000,
                                "conservative_retained_per_date_budget_bytes": 1000,
                                "estimated_campaign_storage_bytes": 60 * 1024**3,
                                "maximum_archive_bytes_per_date": 20 * 1024**3,
                                "compression_policy": batch.ZSTD_COMPRESSION_POLICY,
                                "raw_removal_after_archive": True},
        }
        called = []
        with patch.object(batch, "_load_campaign_plan", return_value=(plan, plan["campaign_dates"])), \
             patch.object(batch.shutil, "disk_usage", return_value=SimpleNamespace(free=200 * 1024**3)), \
             patch.object(batch, "_execute_next", side_effect=lambda _root, manifest: called.append(manifest) or manifest):
            result = batch.run_batch(None, None, root, campaign_manifest=plan_path)
        self.assertEqual(1, len(called))
        self.assertNotEqual("STORAGE_PAUSED", result["status"])
        self.assertNotIn("maximum_disk_use_bytes", result)
        self.assertEqual(60 * 1024**3, plan["storage_profile"]["estimated_campaign_storage_bytes"])
        self.assertEqual([], self._run_calls)

    def test_floor_only_v110_campaign_persists_reporting_baseline_and_reuses_it_on_resume(self) -> None:
        root = self.runs / "campaign_volume_baseline"
        plan_path = self.base / "campaign_volume_baseline.json"
        plan_path.write_text("fixture v110 plan\n", encoding="utf-8")
        date_path, payload, manifest_sha = self.manifests["2023-07-03"]
        campaign = {
            "schema": batch.CAMPAIGN_SCHEMA_ZSTD_V110,
            "campaign_id": "fixture_v110_floor_campaign",
            "campaign_manifest_canonical_sha256": "c" * 64,
            "standard_ready_scope_launchable": True,
            "campaign_start_date": "2023-07-03", "campaign_end_date": "2023-07-03",
            "source_calendar_sha256": hashlib.sha256(self.index.read_bytes()).hexdigest(),
            "campaign_date_count": 1,
            "campaign_dates": [{"date": "2023-07-03", "calendar_status": "READY_FOR_FULL_MATERIALIZATION",
                                "source_manifest": str(date_path), "source_manifest_sha256": manifest_sha,
                                "source_payload_identity": single.canonical_sha(payload)}],
            "accepted_prefix_date_count": 443, "isolated_verified_runs": [{} for _ in range(7)],
            "classification_counts": {"PRE_START_READY_SOURCE_DATES_OUT_OF_SCOPE": 78},
            "source_calendar_date_count": 1317, "unresolved_source_date_count": 1,
            "unresolved_source_dates": [{"date": "2026-08-27", "classification": "BLOCKED_SOURCE_EVIDENCE"}],
            "blocked_source_date_count": 1, "overall_source_calendar_complete": False,
            "storage_profile": {"compression_policy": batch.ZSTD_COMPRESSION_POLICY,
                                "storage_policy": "C_VOLUME_MINIMUM_FREE_SPACE_FLOOR_ONLY_V101",
                                "volume_baseline_policy": "CAPTURE_ON_RUNBATCH_AND_PRESERVE_ACROSS_RESUME_FOR_REPORTING_ONLY",
                                "minimum_volume_free_bytes": 75 * 1024**3,
                                "maximum_archive_bytes_per_date": 20 * 1024**3,
                                "raw_removal_after_archive": True,
                                "conservative_per_date_budget_bytes": 4096,
                                "conservative_retained_per_date_budget_bytes": 2048},
        }
        rows = campaign["campaign_dates"]
        with patch.object(batch, "GLOBAL_LOCK_PATH", self.base / "v110_global.lock"), \
             patch.object(batch, "_load_campaign_plan", return_value=(campaign, rows)), \
             patch.object(batch, "_execute_next", side_effect=lambda _root, manifest: manifest), \
             patch.object(batch.volume_budget, "capture", wraps=batch.volume_budget.capture) as capture:
            first = batch.run_batch(None, None, root, campaign_manifest=plan_path)
            baseline = first["volume_budget"]["baseline_free_bytes"]
            self.assertGreater(baseline, 0)
            self.assertNotIn("maximum_growth_bytes", first["volume_budget"])
            resumed = batch.resume_batch(root)
        self.assertEqual(1, capture.call_count)
        self.assertEqual(baseline, resumed["volume_budget"]["baseline_free_bytes"])
        self.assertEqual("2023-07-03", resumed["dates"][0]["date"])

    def test_v109_cumulative_cap_manifest_is_not_reinterpreted_as_floor_only(self) -> None:
        path = self.base / "old_v109.json"
        value = {"schema": "signalforge_standard_ready_historical_stage02_13_campaign_manifest_v109",
                 "canonical_acceptance": False}
        value["campaign_manifest_canonical_sha256"] = batch._canonical_sha(value)
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(batch.BatchError, "CAMPAIGN_MANIFEST_IDENTITY_INVALID"):
            batch._load_campaign_plan(path)

    def test_prepare_cli_has_no_cumulative_growth_or_campaign_root_cap_options(self) -> None:
        import contextlib
        import io

        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as caught:
            batch.main(["--help"])
        self.assertEqual(0, caught.exception.code)
        help_text = output.getvalue()
        self.assertNotIn("maximum-volume-growth", help_text)
        self.assertNotIn("maximum-disk-use", help_text)
        self.assertIn("75 GiB minimum C:", help_text)

    def test_standard_ready_subset_launch_rejects_unsupported_calendar_status_before_output(self) -> None:
        root = self.runs / "campaign_unresolved_source"
        plan_path = self.base / "blocked_campaign_plan.json"
        plan_path.write_text("{}", encoding="utf-8")
        blocked = {
            "standard_ready_scope_launchable": False,
            "unresolved_source_dates": [{"date": "2026-08-27", "classification": "BLOCKED_SOURCE_EVIDENCE"}],
            "unsupported_source_dates": [{"date": "2024-01-01", "status": "UNSUPPORTED"}],
        }
        with patch.object(batch, "_load_campaign_plan", return_value=(blocked, [])):
            with self.assertRaisesRegex(batch.BatchError, "STANDARD_READY_CAMPAIGN_SCOPE_INVALID"):
                batch.run_batch(None, None, root, campaign_manifest=plan_path)
        self.assertFalse(root.exists())

    def test_opt_in_retention_runs_after_verified_date_and_is_bound_to_campaign(self) -> None:
        plan_path = self.base / "compression_campaign.json"
        plan_path.write_text("fixture plan identity\n", encoding="utf-8")
        date_path, payload, digest = self.manifests["2023-07-03"]
        campaign = {
            "campaign_id": "fixture_compression_campaign",
            "campaign_start_date": "2023-07-03",
            "campaign_end_date": "2023-07-03",
            "campaign_date_count": 1,
            "source_calendar_sha256": single.sha256(self.index),
            "campaign_manifest_canonical_sha256": "a" * 64,
            "standard_ready_scope_launchable": True,
            "campaign_dates": [{"date": "2023-07-03", "calendar_status": "READY_FOR_FULL_MATERIALIZATION",
                                "source_manifest": str(date_path), "source_manifest_sha256": digest,
                                "source_payload_identity": single.canonical_sha(payload)}],
            "storage_profile": {"compression_policy": "NTFS_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V100",
                                "conservative_per_date_budget_bytes": 100},
            "accepted_prefix_date_count": 0, "isolated_verified_runs": [],
            "classification_counts": {}, "source_calendar_date_count": 1,
            "unresolved_source_date_count": 0, "unresolved_source_dates": [],
            "overall_source_calendar_complete": True,
        }
        calls = []

        def retention_after_validation(_root: Path, manifest: dict, row: dict, run_root: Path) -> None:
            ledger = self._read_ledger(run_root)
            self.assertEqual("COMPLETE_VERIFIED", ledger["status"])
            self.assertEqual("COMPLETE_VERIFIED", row["status"])
            calls.append((row["date"], manifest["compression_policy"]))

        with patch.object(batch, "_load_campaign_plan", return_value=(campaign, campaign["campaign_dates"])), \
             patch.object(single, "run", side_effect=self._fake_run), \
             patch.object(single, "_verify_completed"), \
             patch.object(batch, "_apply_completed_retention", side_effect=retention_after_validation):
            result = batch.run_batch(None, None, self.runs / "compression_opt_in", campaign_manifest=plan_path)
        self.assertEqual("COMPLETE_VERIFIED", result["status"])
        self.assertEqual([("2023-07-03", "NTFS_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V100")], calls)
        self.assertEqual("NTFS_LEDGER_LISTED_JSONL_AFTER_COMPLETE_VERIFIED_V100", result["compression_policy"])

    def test_batch_progress_atomic_replace_retries_transient_windows_access_denial(self) -> None:
        path = self.base / "atomic_progress.json"
        path.write_text("old\n", encoding="utf-8")
        original = os.replace
        calls = 0

        def transient_denial(source, destination):
            nonlocal calls
            calls += 1
            if calls <= 2:
                raise PermissionError("fixture transient sharing denial")
            return original(source, destination)

        with patch.object(batch.os, "replace", side_effect=transient_denial), patch.object(batch.time, "sleep"):
            batch._atomic_json(path, {"status": "new", "date_count": 450})
        self.assertEqual(3, calls)
        self.assertEqual({"status": "new", "date_count": 450}, json.loads(path.read_text(encoding="utf-8")))

    def test_isolated_control_only_transition_preserves_calculation_identity(self) -> None:
        historical = {
            **batch.ISOLATED_RUN_CONTROL_PREDECESSOR,
            "stage_02_HISTORICAL_OPTION_CHAIN": "a" * 64,
            "stage_13_PARETO_RETENTION": "b" * 64,
            "source_index": "c" * 64,
        }
        current = {**historical,
                   "controller": "1" * 64,
                   "orchestrator": "2" * 64}
        record = batch._verified_control_only_transition("2023-07-03", historical, current)
        self.assertEqual(["controller", "orchestrator"], record["changed_source_keys"])
        self.assertTrue(record["all_other_shared_source_identities_unchanged"])
        self.assertFalse(record["historical_outputs_reclassified"])

    def test_isolated_control_only_transition_rejects_calculation_or_unpinned_control_change(self) -> None:
        historical = {
            **batch.ISOLATED_RUN_CONTROL_PREDECESSOR,
            "stage_02_HISTORICAL_OPTION_CHAIN": "a" * 64,
            "source_index": "c" * 64,
        }
        current = {**historical, "controller": "1" * 64, "orchestrator": "2" * 64}
        current["stage_02_HISTORICAL_OPTION_CHAIN"] = "d" * 64
        with self.assertRaisesRegex(batch.BatchError, "ENGINE_OR_SHARED_SOURCE_IDENTITY_MISMATCH"):
            batch._verified_control_only_transition("2023-07-03", historical, current)
        current = {**historical, "controller": "1" * 64, "orchestrator": "2" * 64}
        historical["orchestrator"] = "e" * 64
        with self.assertRaisesRegex(batch.BatchError, "ENGINE_OR_SHARED_SOURCE_IDENTITY_MISMATCH"):
            batch._verified_control_only_transition("2023-07-03", historical, current)


if __name__ == "__main__":
    unittest.main()
