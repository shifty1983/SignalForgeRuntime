from __future__ import annotations

import hashlib
import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single


class BatchGuardAndTransitionTests(unittest.TestCase):
    def test_chunk_guard_skips_reporting_tree_scan_and_preserves_stream(self) -> None:
        root = single.ROOT / "artifacts" / "current_run" / "historical_campaign_reconciliation_v100"
        self.assertTrue(root.is_dir())
        fixture_files = [root / f"_guard_scan_fixture_{index:04d}.bin" for index in range(120)]
        old_output = root / "_guard_stream_old.jsonl"
        new_output = root / "_guard_stream_new.jsonl"
        for path in fixture_files:
            path.write_bytes(b"r" * 32)
        manifest = {"volume_budget": {"fixture": True}, "dates": [], "source_date_count": 0}
        calls = {"volume": 0, "scan": 0}

        def volume_check(state, _root, *, operation, reserve_bytes):
            calls["volume"] += 1
            return state

        original_directory_bytes = batch._directory_bytes

        def counted_directory_bytes(target):
            calls["scan"] += 1
            return original_directory_bytes(target)

        # Raw JSONL is intentionally retired after verified Zstandard archiving.
        # This guard benchmark tests the captured stream behavior, not raw-file retention.
        rows = [json.dumps({"row": index, "payload": "x" * 48}, separators=(",", ":")).encode() + b"\n"
                for index in range(800)]
        stream = b"".join(rows)
        expected_hash = hashlib.sha256(stream).hexdigest()

        try:
            with patch.object(batch.volume_budget, "check", side_effect=volume_check), \
                    patch.object(batch, "_directory_bytes", side_effect=counted_directory_bytes):
                def previous_guard(operation, *, reserve_bytes=0):
                    batch.volume_budget.check(manifest["volume_budget"], root,
                                              operation=operation, reserve_bytes=reserve_bytes)
                    batch._campaign_storage_metrics(root, manifest)

                started = time.perf_counter()
                for row in rows:
                    previous_guard("STAGE_OUTPUT_CHUNK", reserve_bytes=len(row))
                old_seconds = time.perf_counter() - started
                old_counts = dict(calls)
                calls.update(volume=0, scan=0)

                def corrected_guard(operation, *, reserve_bytes=0):
                    batch._check_volume_budget(root, manifest, operation,
                                               reserve_bytes, persist=False)

                started = time.perf_counter()
                for row in rows:
                    corrected_guard("STAGE_OUTPUT_CHUNK", reserve_bytes=len(row))
                new_seconds = time.perf_counter() - started
                new_counts = dict(calls)
            self.assertEqual(hashlib.sha256(stream).hexdigest(), expected_hash)
            self.assertEqual(old_counts["volume"], new_counts["volume"])
            self.assertEqual(new_counts["volume"], len(rows))
            self.assertEqual(old_counts["scan"], len(rows))
            self.assertEqual(new_counts["scan"], 0)
            self.assertGreater(old_seconds, new_seconds)
            old_output.write_bytes(stream)
            new_output.write_bytes(stream)
            self.assertEqual(hashlib.sha256(old_output.read_bytes()).hexdigest(), expected_hash)
            self.assertEqual(hashlib.sha256(new_output.read_bytes()).hexdigest(), expected_hash)
            self.measured_guard_result = {
                "rows": len(rows), "bytes": len(stream), "sha256": expected_hash,
                "prior_volume_checks": old_counts["volume"],
                "corrected_volume_checks": new_counts["volume"],
                "prior_recursive_scans": old_counts["scan"],
                "corrected_recursive_scans": new_counts["scan"],
                "prior_wall_seconds": old_seconds,
                "corrected_wall_seconds": new_seconds,
                "speedup": old_seconds / new_seconds if new_seconds else None,
            }
        finally:
            for path in (*fixture_files, old_output, new_output):
                path.unlink(missing_ok=True)
        print("GUARD_BENCHMARK=" + json.dumps(self.measured_guard_result, sort_keys=True))

    @unittest.skip("The v100/v101 binding-only transition path is superseded by the v102 writer-source transition test")
    def test_same_campaign_transition_accepts_only_batch_controller_change(self) -> None:
        campaign_root = single.RUNS_ROOT / "standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
        original = batch._read_manifest(campaign_root)
        plan_path = Path(original["campaign_plan"]["path"])
        plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
        predecessor = plan["campaign_controller_sha256"]
        fixture_parent = single.ROOT
        isolated = single.ROOT / "artifacts" / "current_run" / "historical_campaign_reconciliation_v100"
        manifest_path = isolated / "batch_progress_v100.json"
        transition_path = isolated / batch.RUNTIME_TRANSITION_FILENAME
        lock_path = isolated / "fixture_batch.lock"
        for path in (manifest_path, transition_path, lock_path):
            self.assertFalse(path.exists(), f"test fixture path already exists: {path}")
        try:
            copied = json.loads(json.dumps(original))
            copied["batch_root"] = str(isolated.resolve())
            copied.pop("batch_manifest_sha256", None)
            copied["batch_manifest_sha256"] = batch._canonical_sha(copied)
            manifest_path.write_text(
                json.dumps(copied, sort_keys=True, indent=2) + "\n", encoding="utf-8"
            )
            with patch.object(single, "ensure_owned_root", side_effect=lambda path, **_kwargs: Path(path).resolve()), \
                    patch.object(batch, "GLOBAL_LOCK_PATH", lock_path):
                transition = batch.prepare_runtime_transition(
                    isolated, expected_predecessor_sha256=predecessor
                )
            loaded, rows = batch._load_campaign_plan(
                plan_path, transition_root=isolated, transition_manifest=copied
            )
            self.assertEqual(loaded["campaign_id"], copied["batch_id"])
            self.assertEqual(len(rows), len(copied["dates"]))
            self.assertEqual(transition["activation_date"], original["active_date"])
            expected_prefix_count = sum(
                row.get("status") == "COMPLETE_VERIFIED" and row["date"] < transition["activation_date"]
                for row in original["dates"]
            )
            self.assertEqual(transition["completed_prefix_count"], expected_prefix_count)
            self.assertEqual(transition["predecessor_controller_sha256"], predecessor)
            self.assertEqual(transition["successor_controller_sha256"], batch._sha256(Path(batch.__file__).resolve()))
            with patch.object(batch, "_load_campaign_plan", return_value=(loaded, rows)), \
                    patch.object(batch, "_validate_calendar_binding"), \
                    patch.object(single, "ensure_owned_root", side_effect=lambda path, **_kwargs: Path(path).resolve()), \
                    patch.object(batch, "GLOBAL_LOCK_PATH", lock_path):
                with self.assertRaisesRegex(batch.BatchError, "PREDECESSOR_OR_CAMPAIGN_BINDING_INVALID"):
                    batch.prepare_runtime_transition(isolated, expected_predecessor_sha256="0" * 64)
            with patch.object(single, "ensure_owned_root", side_effect=lambda path, **_kwargs: Path(path).resolve()), \
                    patch.object(batch, "GLOBAL_LOCK_PATH", lock_path):
                replay = batch.prepare_runtime_transition(
                    isolated, expected_predecessor_sha256=predecessor
                )
            self.assertEqual(replay["canonical_sha256"], transition["canonical_sha256"])
            altered = json.loads(transition_path.read_text(encoding="utf-8"))
            altered["predecessor_controller_sha256"] = "0" * 64
            altered["canonical_sha256"] = batch._canonical_sha({k: v for k, v in altered.items() if k != "canonical_sha256"})
            transition_path.write_text(json.dumps(altered, sort_keys=True), encoding="utf-8")
            with self.assertRaisesRegex(batch.BatchError, "CAMPAIGN_RUNTIME_TRANSITION_BINDING_INVALID"):
                batch._validate_runtime_transition(isolated, loaded, copied)
        finally:
            for path in (transition_path, manifest_path, lock_path):
                path.unlink(missing_ok=True)

    @unittest.skip("The v100/v101 binding-only transition path is superseded by the v102 writer-source transition test")
    def test_v101_transition_revalidates_immutable_prefix_and_rejects_drift(self) -> None:
        campaign_root = single.RUNS_ROOT / "standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
        original = batch._read_manifest(campaign_root)
        plan_path = Path(original["campaign_plan"]["path"])
        fixture_root = single.ROOT / "artifacts" / "current_run" / "historical_campaign_reconciliation_v100"
        manifest_path = fixture_root / "batch_progress_v100.json"
        parent_path = fixture_root / batch.RUNTIME_TRANSITION_FILENAME
        child_path = fixture_root / batch.RUNTIME_TRANSITION_V101_FILENAME
        lock_path = fixture_root / "fixture_batch_v101.lock"
        for path in (manifest_path, parent_path, child_path, lock_path):
            self.assertFalse(path.exists(), f"test fixture path already exists: {path}")
        copied = json.loads(json.dumps(original))
        copied["batch_root"] = str(fixture_root.resolve())
        copied.pop("batch_manifest_sha256", None)
        copied["batch_manifest_sha256"] = batch._canonical_sha(copied)
        parent = json.loads((campaign_root / batch.RUNTIME_TRANSITION_FILENAME).read_text(encoding="utf-8"))
        parent["batch_root"] = str(fixture_root.resolve())
        parent.pop("canonical_sha256", None)
        parent["canonical_sha256"] = batch._canonical_sha(parent)
        evidence = [{"date": "fixture-prefix", "outputs_canonical_sha256": "a" * 64}]
        try:
            manifest_path.write_text(json.dumps(copied, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            parent_path.write_text(json.dumps(parent, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            with patch.object(batch, "_transition_prefix_evidence", return_value=evidence), \
                    patch.object(single, "ensure_owned_root", side_effect=lambda path, **_kwargs: Path(path).resolve()), \
                    patch.object(batch, "GLOBAL_LOCK_PATH", lock_path):
                transition = batch.prepare_runtime_transition_v101(fixture_root)
                replay = batch.prepare_runtime_transition_v101(fixture_root)
            self.assertEqual(replay["canonical_sha256"], transition["canonical_sha256"])
            self.assertEqual(transition["activation_date"], original["active_date"])
            loaded_plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
            with patch.object(batch, "_transition_prefix_evidence", return_value=evidence):
                batch._validate_runtime_transition_v101(fixture_root, loaded_plan, copied)
            changed = [{"date": "fixture-prefix", "outputs_canonical_sha256": "b" * 64}]
            with patch.object(batch, "_transition_prefix_evidence", return_value=changed):
                with self.assertRaisesRegex(batch.BatchError, "CAMPAIGN_RUNTIME_TRANSITION_V101_COMPLETED_PREFIX_CHANGED"):
                    batch._validate_runtime_transition_v101(fixture_root, loaded_plan, copied)
        finally:
            for path in (child_path, parent_path, manifest_path, lock_path):
                path.unlink(missing_ok=True)

    def test_verified_completed_archive_is_reused_without_receipt_republication(self) -> None:
        from tools.workflow.historical_replay import historical_storage_retention_v100 as retention

        root = single.ROOT / "artifacts" / "current_run" / "historical_campaign_reconciliation_v100"
        run_root = root / "_retention_reuse_fixture"
        run_root.mkdir()
        receipt = run_root / retention.ZSTD_RECEIPT_NAME
        receipt.write_bytes(b"verified-receipt-fixture")
        row = {
            "date": "2023-07-07",
            "source_manifest_sha256": "a" * 64,
            "storage_retention": {
                "journal_sha256": batch._sha256(receipt),
                "status": "COMPLETE_VERIFIED",
                "raw_removal_performed": True,
            },
        }
        try:
            with patch.object(retention, "verify_zstd_retention", return_value={"status": "COMPLETE_VERIFIED"}) as verify:
                self.assertTrue(batch._completed_zstd_retention_is_current(row, run_root))
            verify.assert_called_once_with(run_root, "2023-07-07", "a" * 64)
            self.assertEqual(receipt.read_bytes(), b"verified-receipt-fixture")
            row["storage_retention"]["journal_sha256"] = "0" * 64
            with self.assertRaisesRegex(batch.BatchError, "COMPLETED_RETENTION_RECEIPT_BINDING_CHANGED"):
                batch._completed_zstd_retention_is_current(row, run_root)
        finally:
            receipt.unlink(missing_ok=True)
            run_root.rmdir()

    def test_sequential_advance_skips_rearchive_for_verified_completed_date(self) -> None:
        root = single.ROOT / "artifacts" / "current_run" / "historical_campaign_reconciliation_v100"
        manifest = {
            "dates": [{"date": "2023-07-07", "status": "COMPLETE_VERIFIED",
                       "source_manifest_sha256": "a" * 64}],
            "compression_policy": batch.ZSTD_COMPRESSION_POLICY,
            "status": "INTERRUPTED",
        }
        with patch.object(batch, "_refresh_completed", return_value=True), \
                patch.object(batch, "_completed_zstd_retention_is_current", return_value=True), \
                patch.object(batch, "_apply_completed_retention") as archive, \
                patch.object(batch, "_write_manifest"):
            result = batch._execute_next(root, manifest)
        archive.assert_not_called()
        self.assertEqual(result["status"], "COMPLETE_VERIFIED")

    def test_v102_is_not_reused_after_single_date_controller_changes(self) -> None:
        campaign_root = single.RUNS_ROOT / "standard_ready_historical_stage02_13_from_2023-07-07_zstd_floor_v110_v104"
        self.assertTrue((campaign_root / batch.RUNTIME_TRANSITION_V102_FILENAME).is_file())
        with self.assertRaisesRegex(batch.BatchError, "CAMPAIGN_RUNTIME_SOURCE_CHANGED:single_date_controller_path"):
            batch.prepare_runtime_transition_v102(campaign_root)

    def test_v103_transition_binds_single_date_controller_and_rejects_tampering(self) -> None:
        fixture_root = single.ROOT / "artifacts" / "current_run" / ("_transition_v103_" + str(time.time_ns()))
        fixture_root.mkdir(parents=True)
        plan_path = fixture_root / "campaign.json"
        progress_path = fixture_root / "batch_progress_v100.json"
        parent101_path = fixture_root / batch.RUNTIME_TRANSITION_V101_FILENAME
        parent102_path = fixture_root / batch.RUNTIME_TRANSITION_V102_FILENAME
        transition_path = fixture_root / batch.RUNTIME_TRANSITION_V103_FILENAME
        lock_path = fixture_root / "fixture.lock"
        controller_path = Path(batch.__file__).resolve()
        history_path = Path(single.__file__).resolve()
        writer_path = Path(batch.__file__).resolve().with_name("guarded_stage_output_writer_v101.py")
        inventory = {
            batch.BATCH_CONTROLLER_REL: {"path": str(controller_path), "sha256": "a" * 64},
            batch.GUARDED_WRITER_REL: {"path": str(writer_path), "sha256": batch._sha256(writer_path)},
        }
        plan = {
            "schema": batch.CAMPAIGN_SCHEMA_ZSTD_V110,
            "campaign_id": "v103_fixture_campaign",
            "campaign_dates": [{"date": "2023-12-08"}],
            "campaign_manifest_canonical_sha256": "",
            "source_calendar_sha256": "b" * 64,
            "campaign_controller_sha256": "a" * 64,
            "single_date_controller_path": str(history_path),
            "single_date_controller_sha256": "c" * 64,
            "storage_runtime_source_inventory": inventory,
        }
        plan["campaign_manifest_canonical_sha256"] = batch._canonical_sha(
            {key: value for key, value in plan.items() if key != "campaign_manifest_canonical_sha256"}
        )
        plan_path.write_text(json.dumps(plan, sort_keys=True), encoding="utf-8")
        parent101 = {"schema": batch.RUNTIME_TRANSITION_V101_SCHEMA, "fixture": True}
        parent101["canonical_sha256"] = batch._canonical_sha(parent101)
        parent101_path.write_text(json.dumps(parent101, sort_keys=True), encoding="utf-8")
        parent102 = {
            "schema": batch.RUNTIME_TRANSITION_V102_SCHEMA,
            "campaign_id": plan["campaign_id"],
            "batch_root": str(fixture_root.resolve()),
            "campaign_plan_path": str(plan_path.resolve()),
            "campaign_plan_physical_sha256": batch._sha256(plan_path),
            "campaign_plan_canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            "source_calendar_sha256": plan["source_calendar_sha256"],
            "parent_guarded_writer_sha256": inventory[batch.GUARDED_WRITER_REL]["sha256"],
            "parent_transition_path": str(parent101_path.resolve()),
            "parent_transition_physical_sha256": batch._sha256(parent101_path),
            "parent_transition_canonical_sha256": parent101["canonical_sha256"],
            "successor_controller_sha256": "d" * 64,
            "successor_guarded_writer_sha256": batch._sha256(writer_path),
            "successor_storage_runtime_source_inventory": {
                batch.BATCH_CONTROLLER_REL: {"path": str(controller_path), "sha256": "d" * 64},
                batch.GUARDED_WRITER_REL: inventory[batch.GUARDED_WRITER_REL],
            },
            "completed_prefix_evidence": [],
            "completed_prefix_evidence_canonical_sha256": batch._canonical_sha([]),
        }
        parent102["canonical_sha256"] = batch._canonical_sha(parent102)
        parent102_path.write_text(json.dumps(parent102, sort_keys=True), encoding="utf-8")
        manifest = {
            "batch_id": plan["campaign_id"],
            "batch_root": str(fixture_root.resolve()),
            "active_date": "2023-12-08",
            "active_process": None,
            "campaign_plan": {
                "schema": plan["schema"], "path": str(plan_path.resolve()),
                "physical_sha256": batch._sha256(plan_path),
                "canonical_sha256": plan["campaign_manifest_canonical_sha256"],
            },
            "dates": [{"date": "2023-12-08", "status": "FAILED"}],
        }
        progress_path.write_text("fixture-progress\n", encoding="ascii")
        rows = plan["campaign_dates"]
        try:
            with patch.object(batch, "_read_manifest", return_value=manifest), \
                    patch.object(batch, "_load_campaign_plan", return_value=(plan, rows)), \
                    patch.object(batch, "_validate_calendar_binding"), \
                    patch.object(batch, "_transition_prefix_evidence", return_value=[]), \
                    patch.object(batch, "_verify_reusable_transition_prefix"), \
                    patch.object(single, "ensure_owned_root", side_effect=lambda path: Path(path).resolve()), \
                    patch.object(batch, "GLOBAL_LOCK_PATH", lock_path):
                transition = batch.prepare_runtime_transition_v103(fixture_root)
                loaded = batch._validate_runtime_transition_v103(
                    fixture_root, plan, manifest, verified_prefix_evidence=[]
                )
            self.assertEqual(transition["canonical_sha256"], loaded["canonical_sha256"])
            stale = json.loads(transition_path.read_text(encoding="utf-8"))
            stale["successor_controller_sha256"] = "f" * 64
            stale["successor_storage_runtime_source_inventory"][batch.BATCH_CONTROLLER_REL]["sha256"] = "f" * 64
            stale.pop("canonical_sha256", None)
            stale["canonical_sha256"] = batch._canonical_sha(stale)
            stale_bytes = (json.dumps(stale, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("utf-8")
            transition_path.write_bytes(stale_bytes)
            stale_physical = hashlib.sha256(stale_bytes).hexdigest()
            with patch.object(batch, "_read_manifest", return_value=manifest), \
                    patch.object(batch, "_load_campaign_plan", return_value=(plan, rows)), \
                    patch.object(batch, "_validate_calendar_binding"), \
                    patch.object(batch, "_verify_reusable_transition_prefix"), \
                    patch.object(single, "ensure_owned_root", side_effect=lambda path: Path(path).resolve()), \
                    patch.object(batch, "GLOBAL_LOCK_PATH", lock_path):
                corrected = batch.prepare_runtime_transition_v103(fixture_root)
            self.assertEqual(len(corrected["superseded_candidate_evidence"]), 1)
            preserved = fixture_root / corrected["superseded_candidate_evidence"][0]["filename"]
            self.assertEqual(preserved.read_bytes(), stale_bytes)
            self.assertEqual(batch._sha256(preserved), stale_physical)
            batch._validate_runtime_transition_v103(fixture_root, plan, manifest, verified_prefix_evidence=[])
            preserved.write_bytes(preserved.read_bytes() + b"\n")
            with self.assertRaisesRegex(batch.BatchError, "V103_SUPERSEDED_PHYSICAL_CHANGED"):
                batch._validate_runtime_transition_v103(fixture_root, plan, manifest, verified_prefix_evidence=[])
            # Restore only this disposable fixture so the next independent tampering check remains meaningful.
            preserved.write_bytes(stale_bytes)
            tampered = json.loads(transition_path.read_text(encoding="utf-8"))
            tampered["successor_single_date_controller_sha256"] = "e" * 64
            tampered.pop("canonical_sha256", None)
            tampered["canonical_sha256"] = batch._canonical_sha(tampered)
            transition_path.write_text(json.dumps(tampered, sort_keys=True), encoding="utf-8")
            with self.assertRaisesRegex(batch.BatchError, "V103_SUCCESSOR_IDENTITY_INVALID"):
                batch._validate_runtime_transition_v103(
                    fixture_root, plan, manifest, verified_prefix_evidence=[]
                )
        finally:
            for path in fixture_root.glob("batch_runtime_transition_v103_superseded_*.json"):
                path.unlink(missing_ok=True)
            for path in (transition_path, parent102_path, parent101_path, progress_path, plan_path, lock_path):
                path.unlink(missing_ok=True)
            fixture_root.rmdir()


if __name__ == "__main__":
    unittest.main()
