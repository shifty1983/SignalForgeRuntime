from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import unittest
import uuid
from unittest.mock import patch

from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single
from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as accepted_store


REPO = Path(__file__).resolve().parents[2]
AUDIT = REPO / "artifacts" / "current_run" / "historical_storage_retention_audit_20261111"
PREFIX = batch.ACCEPTED_PREFIX_REFERENCE
ISOLATED_SOURCE = (REPO / "artifacts" / "current_run" / "operator_historical_runs" /
                   "batch_2023-07-03_to_2023-07-06_20261111" / "run_2023-07-03")


def _rebase_ledger(source_root: Path, destination_root: Path) -> None:
    # The source run may now carry a valid Zstandard receipt. These tests need
    # a disposable raw-only copy. Rehydrate only the disposable copy from its
    # copied, hash-bound archives before discarding that copy's archive metadata.
    receipt_path = destination_root / retention.ZSTD_RECEIPT_NAME
    if receipt_path.is_file():
        receipt = retention._read_zstd_receipt(receipt_path)
        for row in receipt.get("files", []):
            raw = destination_root / row["logical_relative_path"]
            if not raw.exists():
                accepted_store.materialize_record(
                    destination_root / row["archive_relative_path"], raw,
                    row["raw_sha256"], row["raw_bytes"],
                )
    shutil.rmtree(destination_root / "storage_archives_v101", ignore_errors=True)
    for name in (retention.ZSTD_RECEIPT_NAME, retention.ZSTD_JOURNAL_NAME, retention.ZSTD_LOCK_NAME):
        path = destination_root / name
        if path.exists():
            path.unlink()
    path = destination_root / "workflow_ledger_v100.json"
    ledger = json.loads(path.read_text(encoding="utf-8"))
    old = str(source_root.resolve())
    new = str(destination_root.resolve())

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
        checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        checkpoint = replace(checkpoint)
        checkpoint_path.write_text(json.dumps(checkpoint, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        checkpoint_identity = str(checkpoint_path.resolve())
        for output in stage.get("outputs", []):
            if str(Path(output["path"]).resolve()) == checkpoint_identity:
                output["bytes"] = checkpoint_path.stat().st_size
                output["sha256"] = single.sha256(checkpoint_path)
    ledger.pop("ledger_sha256", None)
    ledger["ledger_sha256"] = single.canonical_sha(ledger)
    path.write_text(json.dumps(ledger, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")


class HistoricalStorageRetentionTests(unittest.TestCase):
    def test_unpublished_archive_journal_rebinds_only_with_exact_outputs_and_empty_archive_root(self) -> None:
        root = Path("tests") / (".zstd-journal-rebind-" + uuid.uuid4().hex[:10])
        root.mkdir(parents=True, exist_ok=False)
        try:
            deep_root = root / ("d" * 100)
            logical_relative = "engine/a.jsonl"
            logical_path = str(deep_root / logical_relative)
            raw = b"verified-jsonl"
            digest = retention.hashlib.sha256(logical_relative.encode("utf-8")).hexdigest()
            compact = retention._zstd_archive_name(deep_root, logical_relative)
            old_row = {
                "logical_path": logical_path, "logical_relative_path": logical_relative,
                "raw_sha256": retention.hashlib.sha256(raw).hexdigest(), "raw_bytes": len(raw),
                "stage_ids": [2], "first_reference_stage": 2, "codec": "zstd", "codec_level": 3,
                "archive_relative_path": f"{retention.ZSTD_ARCHIVE_DIR}/{digest}.zst", "status": "PENDING",
            }
            current_row = {**old_row, "archive_relative_path": f"{retention.ZSTD_ARCHIVE_DIR}/{compact}"}
            journal = {"status": "ARCHIVING", "inventory_id": "old-plan-hash", "files": [old_row]}
            archive_root = deep_root / retention.ZSTD_ARCHIVE_DIR
            changed = retention._reconcile_unpublished_archive_journal(
                journal, [current_row], "new-plan-hash", archive_root
            )
            self.assertTrue(changed)
            self.assertEqual("new-plan-hash", journal["inventory_id"])
            self.assertEqual(current_row["archive_relative_path"], journal["files"][0]["archive_relative_path"])
            self.assertEqual(1, len(journal["recovery_history"]))
            self.assertEqual(0, journal["recovery_history"][0]["archive_artifact_count_before_transition"])

            conflict_root = root / "conflict"
            conflict_archive_root = conflict_root / retention.ZSTD_ARCHIVE_DIR
            conflict_archive_root.mkdir(parents=True)
            (conflict_archive_root / "unexpected.zst").write_bytes(b"published")
            conflicting = {"status": "ARCHIVING", "inventory_id": "old-plan-hash", "files": [old_row]}
            with self.assertRaisesRegex(retention.RetentionError, "HAS_ARCHIVE_ARTIFACTS"):
                retention._reconcile_unpublished_archive_journal(
                    conflicting, [current_row], "new-plan-hash", conflict_archive_root
                )
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_zstd_archive_paths_compact_only_when_deep_windows_root_requires_it(self) -> None:
        root = Path("tests") / (".archive-path-" + uuid.uuid4().hex[:10])
        logical = "engine/forecast.jsonl"
        digest = retention.hashlib.sha256(logical.encode("utf-8")).hexdigest()
        shallow_name = retention._zstd_archive_name(root.resolve(), logical)
        self.assertEqual(digest + ".zst", shallow_name)
        self.assertIn(Path(retention.ZSTD_ARCHIVE_DIR) / (digest + ".zst"),
                      retention._expected_zstd_archive_relative_paths(root.resolve(), logical))
        shallow_final = root.resolve() / retention.ZSTD_ARCHIVE_DIR / shallow_name
        self.assertLessEqual(len(str(retention._pending_archive_path(shallow_final))),
                             retention.MAX_WINDOWS_PATH_CHARS)

        deep_root = root / ("d" * 100)
        compact_name = retention._zstd_archive_name(deep_root, logical)
        self.assertEqual(digest[:retention.SHORT_ARCHIVE_HASH_HEX] + ".zst", compact_name)
        self.assertEqual({Path(retention.ZSTD_ARCHIVE_DIR) / compact_name},
                         retention._expected_zstd_archive_relative_paths(deep_root, logical))
        deep_final = deep_root.resolve() / retention.ZSTD_ARCHIVE_DIR / compact_name
        pending = retention._pending_archive_path(deep_final)
        self.assertLessEqual(len(str(deep_final)), retention.MAX_WINDOWS_PATH_CHARS)
        self.assertLessEqual(len(str(pending)), retention.MAX_WINDOWS_PATH_CHARS)

    def test_existing_inventory_has_443_reference_only_and_7_isolated_dates(self) -> None:
        path = REPO / "artifacts/current_run/historical_storage_lifecycle_v100/existing_450_date_compression_inventory_v103.json"
        value = retention._read_bound_json(path, "canonical_sha256")
        self.assertEqual(450, value["date_count"])
        accepted = [row for row in value["dates"] if row["class"] == "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY"]
        isolated = [row for row in value["dates"] if row["class"] == "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED"]
        self.assertEqual(443, len(accepted))
        self.assertEqual(7, len(isolated))
        self.assertTrue(all(not row["eligible_files"] for row in accepted))
        self.assertEqual(77, value["eligible_file_count"])
        self.assertFalse(value["apply_performed"])

    @unittest.skipUnless(os.name == "nt", "real NTFS compression requires Windows")
    def test_real_copy_interruption_resume_hashes_and_original_validators(self) -> None:
        self.assertTrue(ISOLATED_SOURCE.is_dir())
        base = REPO / "artifacts" / "current_run" / "historical_storage_lifecycle_v100" / "test_copies"
        base.mkdir(parents=True, exist_ok=True)
        clone = base / ("isolated_2023-07-03_" + uuid.uuid4().hex[:10])
        shutil.copytree(ISOLATED_SOURCE, clone, copy_function=shutil.copy2)
        _rebase_ledger(ISOLATED_SOURCE, clone)
        manifest_path, _payload, manifest_sha = single._date_manifest("2023-07-03")
        self.assertEqual("COMPLETE_VERIFIED", batch._date_snapshot(clone, "2023-07-03", manifest_sha)["status"])
        before_ledger = single._read_ledger(clone)
        expected = {str(Path(out["path"]).resolve()): out["sha256"]
                    for stage in before_ledger["stages"].values() for out in stage.get("outputs", [])}
        def original_file_metrics():
            rows = {}
            for path in clone.rglob("*"):
                if not path.is_file() or path.name == "storage_retention_journal_v100.json":
                    continue
                rows[path.relative_to(clone).as_posix()] = {
                    "logical_bytes": path.stat().st_size, "sha256": single.sha256(path),
                    "allocated_bytes": retention.allocated_bytes(path),
                }
            return rows

        before_files = original_file_metrics()
        before_root_logical = sum(row["logical_bytes"] for row in before_files.values())
        before_root_allocated = sum(row["allocated_bytes"] for row in before_files.values())
        journal_path = clone / "storage_retention_journal_v100.json"

        def interrupt_after_one(_index: int) -> None:
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            retention.compress_completed_run(clone, "2023-07-03", manifest_sha, journal_path,
                                             inventory_id="TEST_COPY_ONLY", after_file=interrupt_after_one)
        interrupted = retention._read_bound_json(journal_path, "canonical_sha256")
        self.assertEqual("RUNNING", interrupted["status"])
        self.assertEqual(1, sum(row["status"] == "COMPRESSED_VERIFIED" for row in interrupted["files"]))

        result = retention.compress_completed_run(clone, "2023-07-03", manifest_sha, journal_path,
                                                  inventory_id="TEST_COPY_ONLY")
        self.assertEqual("COMPLETE_VERIFIED", result["status"])
        self.assertEqual("PASS", result["post_validator"])
        self.assertEqual("COMPLETE_VERIFIED", batch._date_snapshot(clone, "2023-07-03", manifest_sha)["status"])
        after_ledger = single._read_ledger(clone)
        actual = {str(Path(out["path"]).resolve()): single.sha256(Path(out["path"]))
                  for stage in after_ledger["stages"].values() for out in stage.get("outputs", [])}
        self.assertEqual(expected, actual)
        self.assertEqual("COMPLETE_VERIFIED", after_ledger["status"])
        after_files = original_file_metrics()
        after_root_logical = sum(row["logical_bytes"] for row in after_files.values())
        after_root_allocated = sum(row["allocated_bytes"] for row in after_files.values())
        self.assertEqual(before_files.keys(), after_files.keys())
        self.assertEqual({key: {"logical_bytes": value["logical_bytes"], "sha256": value["sha256"]}
                          for key, value in before_files.items()},
                         {key: {"logical_bytes": value["logical_bytes"], "sha256": value["sha256"]}
                          for key, value in after_files.items()})
        self.assertEqual(before_root_logical, after_root_logical)
        self.assertLess(after_root_allocated, before_root_allocated)

        second = retention.compress_completed_run(clone, "2023-07-03", manifest_sha, journal_path,
                                                  inventory_id="TEST_COPY_ONLY")
        self.assertEqual(result["total_allocated_savings_bytes"], second["total_allocated_savings_bytes"])
        self.assertEqual("PASS", second["post_validator"])

        if second["files"]:
            shared_source = Path(second["files"][0]["path"])
            shared_link = base / ("hardlink_probe_" + uuid.uuid4().hex[:8] + shared_source.suffix)
            os.link(shared_source, shared_link)
            _checked, current_outputs = retention._run_root_output_map(clone, "2023-07-03", manifest_sha)
            eligible, skipped = retention._eligible_output_rows(clone, current_outputs)
            self.assertNotIn(str(shared_source.resolve()), {row["path"] for row in eligible})
            self.assertTrue(any(row.get("reason") == "HARDLINKED_FILE_NOT_SUPPORTED" and
                                row.get("path") == str(shared_source.resolve()) for row in skipped))

        grouped: dict[str, dict[str, int]] = {}
        for row in second["files"]:
            stage_key = "STAGE_" + str(min(row["stages"])).zfill(2)
            group = grouped.setdefault(stage_key, {"files": 0, "logical_bytes": 0, "allocated_before_bytes": 0,
                                                   "allocated_after_bytes": 0, "savings_bytes": 0})
            group["files"] += 1
            group["logical_bytes"] += row["logical_bytes"]
            group["allocated_before_bytes"] += row.get("before_allocated_bytes", row.get("after_allocated_bytes", 0))
            group["allocated_after_bytes"] += row["after_allocated_bytes"]
            group["savings_bytes"] += max(0, row.get("before_allocated_bytes", row.get("after_allocated_bytes", 0)) - row["after_allocated_bytes"])
        report = {"schema": "signalforge_historical_storage_compression_measurement_v100",
                  "scope": "isolated 2023-07-03 byte-copy only", "source_run": str(ISOLATED_SOURCE),
                  "test_copy": str(clone), "pre_validator": "PASS", "post_single_date_validator": "PASS",
                  "post_batch_snapshot_validator": "PASS", "file_count": len(second["files"]),
                  "logical_bytes_before_after_equal": before_root_logical == after_root_logical,
                  "root_logical_bytes_before": before_root_logical, "root_logical_bytes_after": after_root_logical,
                  "root_allocated_bytes_before": before_root_allocated, "root_allocated_bytes_after": after_root_allocated,
                  "root_allocated_savings_bytes": before_root_allocated - after_root_allocated,
                  "allocated_ratio_after_over_before": after_root_allocated / before_root_allocated,
                  "file_results": second["files"], "stage_measurements_attributed_by_first_reference_stage": grouped,
                  "skipped_artifact_classes": second.get("skipped_outputs", []),
                  "payload_hashes_unchanged": True, "reconstruction_or_production": False}
        report_path = base.parent / "isolated_copy_compression_measurement_v100.json"
        report_path.write_text(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def test_accepted_bundle_copy_remains_zstd_and_passes_original_validator(self) -> None:
        envelope = json.loads(PREFIX.read_text(encoding="utf-8-sig"))["prefix_reference"]
        date_row = next(row for row in envelope["dates"] if row["date"] == "2021-09-08")
        source = Path(date_row["bundle_path"])
        copy_root = AUDIT / "test_copies" / "accepted_2021-09-08_bundle"
        self.assertTrue(copy_root.is_dir())
        receipt = json.loads((copy_root / "acceptance_receipt.json").read_text(encoding="utf-8-sig"))
        receipt_hash = single.sha256(copy_root / "acceptance_receipt.json")
        self.assertEqual(date_row["receipt_sha256"], receipt_hash)
        source_payload = next(source.glob("*.json"))
        expected_manifest = receipt["manifest_sha256"]
        verified = accepted_store.verify_bundle(copy_root, expected_manifest, "2021-09-08")
        source_files = {path.relative_to(source).as_posix(): single.sha256(path)
                        for path in source.rglob("*") if path.is_file()}
        copied_files = {path.relative_to(copy_root).as_posix(): single.sha256(path)
                        for path in copy_root.rglob("*") if path.is_file()}
        self.assertEqual(source_files, copied_files)
        self.assertEqual(date_row["receipt_sha256"], receipt_hash)
        self.assertTrue(all(path.suffix.lower() == ".zst" for path in copy_root.iterdir() if path.is_file() and path.name != "acceptance_receipt.json"))
        self.assertTrue(source_payload.exists())
        self.assertGreater(len(verified["artifacts"]), 0)

    def test_existing_history_apply_requires_explicit_apply_switch(self) -> None:
        with self.assertRaisesRegex(retention.RetentionError, "EXPLICIT_APPLY_FLAG_REQUIRED"):
            retention.apply_existing_history_inventory(Path("missing_inventory.json"), Path("missing_journal_root"), apply=False)

    def test_atomic_journal_replacement_retries_transient_windows_access_denial(self) -> None:
        root = REPO / "artifacts" / "current_run" / "historical_storage_lifecycle_v100" / ("atomic_retry_test_" + uuid.uuid4().hex[:8])
        root.mkdir(parents=True, exist_ok=False)
        target = root / "journal.json"
        target.write_text("old\n", encoding="utf-8")
        original = os.replace
        calls = 0

        def transient_denial(source, destination):
            nonlocal calls
            calls += 1
            if calls <= 2:
                raise PermissionError("fixture transient sharing denial")
            return original(source, destination)

        with patch.object(retention.os, "replace", side_effect=transient_denial), \
             patch.object(retention.time, "sleep"):
            retention._write_json(target, {"status": "new", "count": 1})
        self.assertEqual(3, calls)
        self.assertEqual({"status": "new", "count": 1}, json.loads(target.read_text(encoding="utf-8")))

    def test_existing_history_progress_resumes_after_interruption_without_reprocessing_prefix(self) -> None:
        audit_path = AUDIT / "file_inventory.jsonl"
        root = REPO / "artifacts" / "current_run" / "historical_storage_lifecycle_v100" / ("progress_test_" + uuid.uuid4().hex[:8])
        root.mkdir(parents=True, exist_ok=False)
        inventory_path = root / "fixture_inventory.json"
        accepted_dates = [{"date": f"accepted-{index:03d}", "class": "CANONICAL_COMPLETE_ACCEPTED_REFERENCE_ONLY",
                           "root": "fixture-accepted", "eligible_files": []} for index in range(443)]
        isolated_dates = [{"date": f"isolated-{index:03d}", "class": "COMPLETE_VERIFIED_ISOLATED_NOT_CANONICALLY_ACCEPTED",
                           "root": str(root / f"run-{index}"), "source_manifest_sha256": "b" * 64,
                           "ledger_physical_sha256": "a" * 64, "ledger_canonical_sha256": "c" * 64,
                           "eligible_files": []} for index in range(7)]
        inventory = {"schema": retention.INVENTORY_SCHEMA, "policy_id": retention.POLICY_ID,
                     "date_count": 450, "accepted_date_count": 443, "isolated_date_count": 7,
                     "source_audit_inventory_path": str(audit_path), "source_audit_inventory_sha256": retention._sha(audit_path),
                     "accepted_prefix_physical_sha256": "d" * 64, "accepted_prefix_canonical_sha256": "e" * 64,
                     "dates": accepted_dates + isolated_dates, "apply_performed": False}
        inventory["canonical_sha256"] = retention._canonical(inventory)
        retention._write_json(inventory_path, inventory)
        calls = []

        def fake_compress(run_root, date_value, manifest_sha, journal_path, **kwargs):
            calls.append(date_value)
            if len(calls) == 1:
                raise KeyboardInterrupt()
            journal_path.parent.mkdir(parents=True, exist_ok=True)
            journal_path.write_text("fixture journal\n", encoding="utf-8")
            return {"status": "COMPLETE_VERIFIED", "files": [], "total_allocated_savings_bytes": 0,
                    "post_validator": "PASS"}

        fake_usage = type("Usage", (), {"free": 200 * 1024**3})()
        with patch.object(batch, "GLOBAL_LOCK_PATH", root / "batch.lock"), \
             patch.object(retention, "filesystem_name", return_value="NTFS"), \
             patch.object(retention.shutil, "disk_usage", return_value=fake_usage), \
             patch.object(retention, "_verify_inventory_baseline_before_apply"), \
             patch.object(single, "_read_ledger", return_value={"status": "COMPLETE_VERIFIED", "ledger_sha256": "c" * 64}), \
             patch.object(single, "_verify_completed"), \
             patch.object(retention, "_run_root_output_map", return_value=({}, {})), \
             patch.object(retention, "_eligible_output_rows", return_value=([], [])), \
             patch.object(retention, "compress_completed_run", side_effect=fake_compress), \
             patch.object(retention, "_sha", side_effect=lambda p: retention.single.sha256(p) if Path(p).name != "workflow_ledger_v100.json" else "a" * 64):
            with self.assertRaises(KeyboardInterrupt):
                retention.apply_existing_history_inventory(inventory_path, root / "journals", apply=True)
            progress_path = root / "journals" / ("existing_history_progress_" + inventory["canonical_sha256"][:16] + ".json")
            progress = retention._read_bound_json(progress_path, "canonical_sha256")
            self.assertEqual(443, progress["completed_date_count"])
            self.assertTrue(all(row["status"] == "REFERENCE_ONLY_VERIFIED" for row in progress["dates"]))
            first_call_count = len(calls)
            completed = retention.apply_existing_history_inventory(inventory_path, root / "journals", apply=True)
        self.assertEqual(1, first_call_count)
        self.assertEqual(8, len(calls))
        self.assertEqual(7, completed["dates_processed"])
        self.assertEqual("COMPRESSION_COMPLETE_VERIFIED", completed["decision"])
        self.assertEqual(0, completed["accepted_prefix_dates_mutated"])
        final = retention._read_bound_json(Path(completed["progress_path"]), "canonical_sha256")
        self.assertEqual("COMPLETE_VERIFIED", final["status"])
        self.assertEqual(450, final["completed_date_count"])

    def test_ineligible_journal_scope_hash_mismatch_capacity_and_filesystem_fail_closed(self) -> None:
        run_root = REPO / "artifacts/current_run/historical_storage_lifecycle_v100/test_copies"
        existing_clone = next(run_root.glob("isolated_2023-07-03_*"), None)
        if existing_clone is None:
            self.skipTest("real copy test has not produced its isolated fixture")
        manifest_path, _payload, manifest_sha = single._date_manifest("2023-07-03")
        outside = run_root.parent / "outside_journal_v100.json"
        with patch.object(retention, "filesystem_name", return_value="NTFS"), patch.object(retention.shutil, "which", return_value="compact.exe"), patch.object(retention.shutil, "disk_usage", return_value=type("U", (), {"free": 200 * 1024**3})()):
            with self.assertRaisesRegex(retention.RetentionError, "JOURNAL_OUTSIDE_DECLARED_SCOPE"):
                retention.compress_completed_run(existing_clone, "2023-07-03", manifest_sha, outside,
                                                 inventory_id="NEGATIVE")

        fake_output = next((existing_clone / "engine").glob("*.jsonl"))
        wrong = "0" * 64
        with patch.object(retention, "filesystem_name", return_value="NTFS"), patch.object(retention.shutil, "which", return_value="compact.exe"), patch.object(retention.shutil, "disk_usage", return_value=type("U", (), {"free": 200 * 1024**3})()), patch.object(retention, "_run_root_output_map", return_value=({}, {str(fake_output.resolve()): {"path": str(fake_output), "expected_sha256": wrong, "logical_bytes": 10, "stages": [2]}})), patch.object(retention, "_attributes", return_value=0):
            with self.assertRaisesRegex(retention.RetentionError, "OUTPUT_CHANGED_BEFORE_RETENTION"):
                retention._eligible_output_rows(existing_clone, {str(fake_output.resolve()): {"path": str(fake_output), "expected_sha256": wrong, "logical_bytes": 10, "stages": [2]}})
        with patch.object(retention, "filesystem_name", return_value="NTFS"), patch.object(retention.shutil, "which", return_value="compact.exe"), patch.object(retention.shutil, "disk_usage", return_value=type("U", (), {"free": 1})()):
            with self.assertRaisesRegex(retention.RetentionError, "STORAGE_FLOOR_RESERVE_FAILED"):
                retention.compress_completed_run(existing_clone, "2023-07-03", manifest_sha,
                                                 existing_clone / "capacity_journal.json", inventory_id="NEGATIVE")

        with patch.object(retention, "filesystem_name", return_value="REFS"):
            with self.assertRaisesRegex(retention.RetentionError, "UNSUPPORTED_FILESYSTEM"):
                retention.compress_completed_run(existing_clone, "2023-07-03", manifest_sha,
                                                 existing_clone / "filesystem_journal.json", inventory_id="NEGATIVE")


if __name__ == "__main__":
    unittest.main()
