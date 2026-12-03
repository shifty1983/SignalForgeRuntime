from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import unittest
import uuid
from unittest.mock import patch

from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as zstd_store
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single


REPO = Path(__file__).resolve().parents[2]
DATE = "2023-07-03"
ISOLATED_SOURCE = (REPO / "artifacts/current_run/operator_historical_runs/"
                   "batch_2023-07-03_to_2023-07-06_20261111/run_2023-07-03")
JUNE26_PARITY_SOURCE = REPO / "artifacts/current_run/operator_historical_runs/run_2023-06-26_parity_20261111"


def _rebase_ledger(source_root: Path, destination_root: Path) -> None:
    # Test copies model a raw completed run even after the real source run has
    # been archived by the operator workflow. Remove only copied retention
    # metadata before rebinding the copied ledger.
    shutil.rmtree(destination_root / "storage_archives_v101", ignore_errors=True)
    for name in (retention.ZSTD_RECEIPT_NAME, retention.ZSTD_JOURNAL_NAME, retention.ZSTD_LOCK_NAME):
        path = destination_root / name
        if path.exists():
            path.unlink()
    ledger_path = destination_root / "workflow_ledger_v100.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    old, new = str(source_root.resolve()), str(destination_root.resolve())

    def replace(value):
        if isinstance(value, str):
            return value.replace(old, new)
        if isinstance(value, list):
            return [replace(item) for item in value]
        if isinstance(value, dict):
            return {key: replace(item) for key, item in value.items()}
        return value

    ledger = replace(ledger)
    for stage_text, stage in ledger["stages"].items():
        checkpoint_path = destination_root / "engine" / single.STAGE_FILES[int(stage_text)][0]
        checkpoint = replace(json.loads(checkpoint_path.read_text(encoding="utf-8")))
        checkpoint_path.write_text(json.dumps(checkpoint, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        checkpoint_identity = str(checkpoint_path.resolve())
        for output in stage.get("outputs", []):
            if str(Path(output["path"]).resolve()) == checkpoint_identity:
                output["bytes"] = checkpoint_path.stat().st_size
                output["sha256"] = single.sha256(checkpoint_path)
    ledger.pop("ledger_sha256", None)
    ledger["ledger_sha256"] = single.canonical_sha(ledger)
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")


@unittest.skipUnless(os.name == "nt", "Windows historical retention integration")
class HistoricalZstdResumeTests(unittest.TestCase):
    def setUp(self) -> None:
        if not ISOLATED_SOURCE.is_dir():
            self.skipTest("verified isolated source date is unavailable")
        base = Path(os.environ.get("SF_ZSTD_TEST_ROOT", REPO / "sf_zstd_test_root_20261112"))
        if base.is_symlink() or not base.is_dir():
            self.skipTest("precreated writable isolated test root is unavailable")
        self.root = base / ("case_" + uuid.uuid4().hex[:10])
        self.root.mkdir()
        self.batch_root = self.root / "batch"
        self.run_root = self.batch_root / ("run_" + DATE)
        self.run_root.parent.mkdir(parents=True)
        shutil.copytree(ISOLATED_SOURCE, self.run_root, copy_function=shutil.copy2)
        _rebase_ledger(ISOLATED_SOURCE, self.run_root)
        self.manifest_path, _payload, self.manifest_sha = single._date_manifest(DATE)

    def tearDown(self) -> None:
        shutil.rmtree(self.root)

    def _build_resume_manifest(self) -> None:
        calendar_hash, rows = batch._date_rows(DATE, DATE)
        row = rows[0]
        row.update({"status": "COMPLETE_VERIFIED", "output_root": str(self.run_root.resolve())})
        manifest = {
            "schema": batch.SCHEMA, "batch_id": "fixture_zstd_batch_v101",
            "batch_root": str(self.batch_root.resolve()), "start_date": DATE, "end_date": DATE,
            "source_calendar_path": str(single.SOURCE_INDEX.resolve()),
            "source_calendar_sha256": calendar_hash, "dates": [row], "status": "INTERRUPTED",
            "active_date": DATE, "active_process": None, "last_completed_date": None,
            "failure": None, "recovery_history": [], "compression_policy": batch.ZSTD_COMPRESSION_POLICY,
            "maximum_disk_use_bytes": None, "maximum_archive_bytes_per_date": 20 * 1024**3,
            "remove_raw_after_archive": True,
        }
        batch._write_manifest(self.batch_root, manifest)

    def test_june26_parity_evidence_zstd_copy_and_original_validators(self) -> None:
        self.assertTrue(JUNE26_PARITY_SOURCE.is_dir(), "June 26 parity evidence is unavailable")
        source_ledger = single._read_ledger(JUNE26_PARITY_SOURCE)
        self.assertEqual("2023-06-26", source_ledger["decision_date"])
        self.assertEqual("COMPLETE_VERIFIED", source_ledger["status"])
        single._verify_completed(source_ledger)
        manifest_path, _payload, manifest_sha = single._date_manifest("2023-06-26")

        copy_root = self.root / "june26_parity_copy"
        shutil.copytree(JUNE26_PARITY_SOURCE, copy_root, copy_function=shutil.copy2)
        _rebase_ledger(JUNE26_PARITY_SOURCE, copy_root)
        copied = single._read_ledger(copy_root)
        single._verify_completed(copied)
        before = {str(Path(output["path"]).resolve()): output["sha256"]
                  for stage in copied["stages"].values() for output in stage.get("outputs", [])}

        receipt = retention.archive_completed_run_zstd(
            copy_root, "2023-06-26", manifest_sha,
            inventory_id="fixture_june26_parity_v101",
        )
        removed = retention.remove_archived_raw_outputs(
            copy_root, "2023-06-26", manifest_sha, explicit_apply=True,
        )
        self.assertEqual("RAW_REMOVAL_VERIFIED", removed["status"])
        archived_ledger = single._read_ledger(copy_root)
        single._verify_completed(archived_ledger)

        workspace = self.root / "june26_rehydrated"
        materialized = retention.materialize_zstd_outputs(
            copy_root, "2023-06-26", manifest_sha, workspace,
        )
        for path in copy_root.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(copy_root)
            if relative.parts[0] == retention.ZSTD_ARCHIVE_DIR or path.suffix.lower() == ".jsonl":
                continue
            target = workspace / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        _rebase_ledger(copy_root, workspace)
        for stage in range(2, 14):
            self.assertTrue(single._expected_stage_outputs(stage, workspace / "engine"), stage)
        self.assertEqual(len(receipt["files"]), materialized["file_count"])
        jsonl_before = sum(Path(path).suffix.lower() == ".jsonl" for path in before)
        self.assertEqual(jsonl_before, len(receipt["files"]) + len(receipt["skipped_outputs"]))

        report = {
            "schema": "signalforge_june26_parity_zstd_copy_validation_v101",
            "date": "2023-06-26", "decision": "JUNE26_PARITY_COPY_ARCHIVED_REHYDRATED_VALID",
            "source_run_root": str(JUNE26_PARITY_SOURCE), "fixture_copy_root": str(copy_root),
            "source_manifest_path": str(manifest_path), "source_manifest_sha256": manifest_sha,
            "original_ledger_physical_sha256": single.sha256(JUNE26_PARITY_SOURCE / "workflow_ledger_v100.json"),
            "copied_archive_file_count": len(receipt["files"]),
            "raw_jsonl_bytes": sum(row["raw_bytes"] for row in receipt["files"]),
            "zstd_archive_bytes": sum(row["stored_bytes"] for row in receipt["files"]),
            "rehydrated_original_stage_validators_passed": 12,
            "fixture_copy_only_raw_removal": True,
            "original_parity_evidence_modified": False,
            "canonical_acceptance_changed": False,
        }
        report["canonical_sha256"] = single.canonical_sha(report)
        report_path = REPO / "artifacts/current_run/historical_zstd_retention_v101/june26_parity_copy_result_v101.json"
        report_path.write_text(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def test_zstd_archive_receipt_delete_resume_rehydrate_and_original_validators(self) -> None:
        manifest = single._read_ledger(self.run_root)
        single._verify_completed(manifest)
        prearchive_root_bytes = retention._directory_logical_bytes(self.run_root)
        original_outputs = {
            str(Path(output["path"]).resolve()): (output["bytes"], output["sha256"])
            for stage in manifest["stages"].values() for output in stage.get("outputs", [])
            if Path(output["path"]).suffix.lower() == ".jsonl"
        }
        inventory_id = "fixture_zstd_batch_v101"

        def interrupt_before(phase: str, index: int) -> None:
            if phase == "before_archive" and index == 1:
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            retention.archive_completed_run_zstd(
                self.run_root, DATE, self.manifest_sha, inventory_id=inventory_id,
                failure_hook=interrupt_before,
            )
        self.assertFalse((self.run_root / retention.ZSTD_RECEIPT_NAME).exists())
        self.assertTrue(all(Path(path).is_file() for path in original_outputs))

        def interrupt_midstream(phase: str, _index: int) -> None:
            if phase == "during_archive":
                raise KeyboardInterrupt()

        archive_budget_checks: list[int] = []
        with self.assertRaises(KeyboardInterrupt):
            retention.archive_completed_run_zstd(
                self.run_root, DATE, self.manifest_sha, inventory_id=inventory_id,
                failure_hook=interrupt_midstream, space_guard=archive_budget_checks.append,
            )
        self.assertGreater(archive_budget_checks[0], 0)  # raw-size reservation before staging
        self.assertTrue(archive_budget_checks[1:])
        self.assertGreater(archive_budget_checks[1], 0)  # reserve remaining archive envelope after chunk writes
        self.assertLess(archive_budget_checks[1], 20 * 1024**3)
        pending_archives = list((self.run_root / retention.ZSTD_ARCHIVE_DIR).rglob("*.pending"))
        self.assertTrue(pending_archives)
        self.assertGreater(pending_archives[0].stat().st_size, 0)
        self.assertTrue(all(Path(path).is_file() for path in original_outputs))

        def interrupt_during(phase: str, index: int) -> None:
            if phase == "after_archive" and index == 1:
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            retention.archive_completed_run_zstd(
                self.run_root, DATE, self.manifest_sha, inventory_id=inventory_id,
                failure_hook=interrupt_during,
            )
        self.assertFalse((self.run_root / retention.ZSTD_RECEIPT_NAME).exists())
        journal = retention._read_zstd_journal(self.run_root / retention.ZSTD_JOURNAL_NAME)
        self.assertEqual(1, sum(row.get("status") == "ARCHIVED_VERIFIED" for row in journal["files"]))

        def interrupt_after(phase: str, _index: int) -> None:
            if phase == "after_receipt":
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            retention.archive_completed_run_zstd(
                self.run_root, DATE, self.manifest_sha, inventory_id=inventory_id,
                failure_hook=interrupt_after,
            )
        receipt_path = self.run_root / retention.ZSTD_RECEIPT_NAME
        receipt = retention._read_zstd_receipt(receipt_path)
        self.assertEqual("COMPLETE_VERIFIED", receipt["status"])
        self.assertEqual(manifest["ledger_sha256"], receipt["ledger_canonical_sha256"])
        self.assertEqual(set(original_outputs), {row["logical_path"] for row in receipt["files"]})
        self.assertTrue(all(Path(path).is_file() for path in original_outputs))
        self.assertTrue(all(row["codec"] == "zstd" and row["codec_level"] == 3 for row in receipt["files"]))
        raw_bytes = sum(row["raw_bytes"] for row in receipt["files"])
        archive_bytes = sum(row["stored_bytes"] for row in receipt["files"])
        self.assertGreater(raw_bytes, archive_bytes)

        # Exercise the real CLI as an idempotent replay, without touching source dates.
        output = io.StringIO()
        args = ["archive-completed-date-zstd", "--run-root", str(self.run_root), "--date", DATE,
                "--source-manifest-sha256", self.manifest_sha, "--inventory-id", inventory_id]
        with contextlib.redirect_stdout(output):
            self.assertEqual(0, retention.main(args))
        cli_result = json.loads(output.getvalue())
        self.assertEqual("ZSTD_ARCHIVE_VERIFIED_RAW_RETAINED", cli_result["decision"])
        receipt_hash = retention._sha(receipt_path)

        with self.assertRaisesRegex(retention.RetentionError, "EXPLICIT_RAW_REMOVAL_APPLY_REQUIRED"):
            retention.remove_archived_raw_outputs(self.run_root, DATE, self.manifest_sha)
        def interrupt_retirement(phase: str, index: int) -> None:
            if phase == "after_raw_unlink" and index == 1:
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            retention.remove_archived_raw_outputs(
                self.run_root, DATE, self.manifest_sha, explicit_apply=True,
                failure_hook=interrupt_retirement,
            )
        retirement = retention._read_bound_json(self.run_root / retention.RAW_RETIREMENT_JOURNAL_NAME,
                                                 "canonical_sha256")
        self.assertEqual("REMOVED", retirement["files"][0]["status"])
        self.assertEqual("PENDING", retirement["files"][1]["status"])
        retention.verify_zstd_retention(self.run_root, DATE, self.manifest_sha)
        removal = retention.remove_archived_raw_outputs(
            self.run_root, DATE, self.manifest_sha, explicit_apply=True
        )
        post_removal_run_root_bytes = retention._directory_logical_bytes(self.run_root)
        self.assertEqual("RAW_REMOVAL_VERIFIED", removal["status"])
        self.assertGreater(removal["removed_count"], 0)
        self.assertNotEqual(receipt_hash, retention._sha(receipt_path))
        completed_retirement = retention._read_bound_json(
            self.run_root / retention.RAW_RETIREMENT_JOURNAL_NAME, "canonical_sha256")
        self.assertEqual("COMPLETE_VERIFIED", completed_retirement["status"])
        self.assertTrue(all(item["status"] == "REMOVED" for item in completed_retirement["files"]))
        archived_ledger = single._read_ledger(self.run_root)
        single._verify_completed(archived_ledger)
        self.assertEqual("COMPLETE_VERIFIED", batch._date_snapshot(self.run_root, DATE, self.manifest_sha)["status"])

        # Rehydrate bytes to a new controlled workspace and run every original stage output validator.
        workspace = self.root / "rehydrated"
        self._build_resume_manifest()
        materialize_stdout = io.StringIO()
        with patch.object(single, "RUNS_ROOT", self.root), \
             patch.object(batch, "GLOBAL_LOCK_PATH", self.root / "fixture_batch_lock"), \
             contextlib.redirect_stdout(materialize_stdout):
            volume_state = batch.volume_budget.capture(self.batch_root)
            progress = batch._read_manifest(self.batch_root)
            progress["volume_budget"] = volume_state
            batch._write_manifest(self.batch_root, progress)
            self.assertEqual(0, retention.main([
                "materialize-zstd-date", "--run-root", str(self.run_root), "--date", DATE,
                "--source-manifest-sha256", self.manifest_sha, "--workspace-root", str(workspace),
                "--campaign-output-root", str(self.batch_root),
            ]))
        materialized = json.loads(materialize_stdout.getvalue())
        self.assertEqual(len(receipt["files"]), materialized["file_count"])
        for path in self.run_root.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(self.run_root)
            if relative.parts[0] == retention.ZSTD_ARCHIVE_DIR:
                continue
            if path.suffix.lower() == ".jsonl":
                continue
            target = workspace / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        _rebase_ledger(self.run_root, workspace)
        for stage in range(2, 14):
            self.assertTrue(single._expected_stage_outputs(stage, workspace / "engine"), stage)

        # ResumeBatch is the real lifecycle consumer. It must validate and reuse this
        # complete archived date without invoking either historical engine entrypoint.
        lock = self.root / "isolated_batch_controller.lock"
        stdout = io.StringIO()
        with patch.object(single, "RUNS_ROOT", self.root), \
             patch.object(batch, "GLOBAL_LOCK_PATH", lock), \
             patch.object(single, "run", side_effect=AssertionError("completed date reconstructed")), \
             patch.object(single, "resume", side_effect=AssertionError("completed date resumed")), \
             contextlib.redirect_stdout(stdout):
            self.assertEqual(0, batch.main(["resume-batch", "--output-root", str(self.batch_root)]))
        result = json.loads(stdout.getvalue())
        self.assertEqual("COMPLETE_VERIFIED", result["decision"])
        self.assertEqual(1, result["completed_dates"])

        with patch.object(single, "RUNS_ROOT", self.root):
            cleanup = single.cleanup_report(self.run_root)
        self.assertFalse(cleanup["automatic_deletion_performed"])
        self.assertTrue(any(row["classification"] == "ZSTD_ARCHIVE_REQUIRED_FOR_COMPLETED_DATE_VERIFICATION"
                            for row in cleanup["files"]))

        with self.assertRaisesRegex(retention.RetentionError, "ZSTD_RETENTION_RECEIPT_LEDGER_BINDING_MISMATCH"):
            retention.verify_zstd_retention(self.run_root, DATE, "0" * 64)
        checkpoint = self.run_root / "engine" / single.STAGE_FILES[2][0]
        checkpoint_bytes = checkpoint.read_bytes()
        checkpoint.write_bytes(checkpoint_bytes + b" ")
        with self.assertRaisesRegex(retention.RetentionError, "ZSTD_UNARCHIVED_CHECKPOINT_OR_OUTPUT_MISSING"):
            retention.verify_zstd_retention(self.run_root, DATE, self.manifest_sha)
        checkpoint.write_bytes(checkpoint_bytes)

        archive_path = self.run_root / receipt["files"][0]["archive_relative_path"]
        long_path_final = (
            Path(r"C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\operator_historical_runs")
            / "consecutive_batch_2023-06-28_to_2023-06-30_20261111" / "run_2023-06-28"
            / "storage_archives_v101" / (("a" * 64) + ".zst")
        )
        legacy_pending = long_path_final.with_name(long_path_final.name + ".pending." + ("0" * 32))
        self.assertGreater(len(str(legacy_pending)), 260)
        self.assertLessEqual(len(str(retention._pending_archive_path(long_path_final))), 260)
        original_archive = archive_path.read_bytes()
        archive_path.write_bytes(original_archive[:-1] + bytes([original_archive[-1] ^ 1]))
        with self.assertRaisesRegex(retention.RetentionError, "ZSTD_ARCHIVE_STORED_IDENTITY_MISMATCH"):
            retention.verify_zstd_retention(self.run_root, DATE, self.manifest_sha)
        archive_path.write_bytes(original_archive)
        archive_path.unlink()
        with self.assertRaisesRegex(retention.RetentionError, "ZSTD_ARCHIVE_MISSING_OR_LINKED"):
            retention.verify_zstd_retention(self.run_root, DATE, self.manifest_sha)

        report = {
            "schema": "signalforge_historical_zstd_retention_integration_report_v101",
            "decision": "HISTORICAL_ZSTD_RETENTION_AND_RESUME_VERIFIED",
            "scope": "one disposable copy of isolated 2023-07-03; no original outputs modified",
            "date": DATE,
            "source_manifest_sha256": self.manifest_sha,
            "source_run_root": str(ISOLATED_SOURCE),
            "fixture_run_root": str(self.run_root),
            "archive_policy": retention.ZSTD_POLICY_ID,
            "zstd_codec": "Zstandard level 3",
            "unique_jsonl_file_count": len(receipt["files"]),
            "measured_raw_jsonl_bytes": raw_bytes,
            "measured_zstd_archive_bytes": archive_bytes,
            "measured_archive_ratio": archive_bytes / raw_bytes,
            "measured_prearchive_run_root_bytes": prearchive_root_bytes,
            "measured_peak_run_root_logical_bytes_during_streaming_archive": receipt["peak_owned_logical_bytes_during_archive"],
            "measured_run_root_bytes_after_raw_removal": post_removal_run_root_bytes,
            "measured_rehydration_workspace_bytes": materialized["logical_bytes"],
            "projected_788_date_raw_jsonl_bytes_from_one_date_sample": raw_bytes * 788,
            "projected_788_date_zstd_archive_bytes_from_one_date_sample": archive_bytes * 788,
            "projection_status": "SINGLE_DATE_SAMPLE_ONLY_NOT_A_CAPACITY_GUARANTEE",
            "archive_validated": True,
            "archive_interruption_cases": ["before_first_archive", "during_partial_archive_stream", "after_first_archive_before_receipt", "after_receipt_before_caller_return"],
            "raw_removal_requires_explicit_apply": True,
            "raw_removal_executed_on_disposable_copy_only": True,
            "resume_batch_reused_archived_date_without_reconstruction": True,
            "original_stage_validators_passed_after_rehydration": 12,
            "canonical_history_modified": False,
            "campaign_launched": False,
        }
        report["canonical_sha256"] = single.canonical_sha(report)
        report_path = REPO / "artifacts/current_run/historical_zstd_retention_v101/zstd_retention_integration_report_v101.json"
        if report_path.parent.is_dir():
            report_path.write_text(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
