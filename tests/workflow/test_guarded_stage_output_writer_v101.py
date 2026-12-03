from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
import unittest
import uuid

from tools.workflow.historical_replay import guarded_stage_output_writer_v101 as writer
from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v100 as orchestrator
from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as zstd_store
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as single
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay.historical_volume_budget_v100 import VolumeBudgetExceeded
from unittest.mock import patch


class GuardedStageOutputWriterTests(unittest.TestCase):
    def setUp(self):
        self.root = Path("tests") / (".stage-write-" + uuid.uuid4().hex[:10])
        self.root.mkdir(parents=True)
        self.calls = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def guard(self, operation, *, reserve_bytes):
        self.calls.append((operation, reserve_bytes))
        if reserve_bytes + 75 * 1024**3 > 80 * 1024**3:
            raise VolumeBudgetExceeded("MINIMUM_VOLUME_FREE_SPACE_FLOOR_RESERVATION_UNAVAILABLE")

    def test_floor_margin_is_reserved_before_stage_open_and_each_chunk(self):
        target = self.root / "large.jsonl"
        with writer.guarded_stage_output_writes(self.root, self.guard):
            with target.open("w", encoding="utf-8") as stream:
                stream.write("x" * (writer.CHUNK_BYTES + 3))
        chunk_calls = [reserve for operation, reserve in self.calls if operation.startswith("STAGE_OUTPUT_CHUNK")]
        expected_chunks = (writer.CHUNK_BYTES + 3 + (writer.CHUNK_BYTES // 4) - 1) // (writer.CHUNK_BYTES // 4)
        self.assertEqual(len(chunk_calls), expected_chunks)
        self.assertTrue(all(value >= writer.CHECK_MARGIN_BYTES for value in chunk_calls))
        self.assertEqual(target.stat().st_size, writer.CHUNK_BYTES + 3)

    def test_output_that_exceeds_floor_keeps_old_final_and_pending_evidence(self):
        target = self.root / "existing.jsonl"
        target.write_bytes(b"accepted-old")

        def fail_on_chunk(operation, *, reserve_bytes):
            if operation.startswith("STAGE_OUTPUT_CHUNK"):
                raise VolumeBudgetExceeded("MINIMUM_VOLUME_FREE_SPACE_FLOOR_RESERVATION_UNAVAILABLE")

        with self.assertRaises(VolumeBudgetExceeded):
            with writer.guarded_stage_output_writes(self.root, fail_on_chunk):
                with target.open("wb") as stream:
                    stream.write(b"replacement")
        self.assertEqual(target.read_bytes(), b"accepted-old")
        pending = self.root / writer.PENDING_DIRNAME
        self.assertEqual(len(list(pending.glob("*.pending"))), 1)
        recovered = writer.recover_pending_outputs(self.root)
        self.assertEqual(recovered["status"], "STAGE_OUTPUT_PENDING_RECOVERED")
        self.assertEqual(target.read_bytes(), b"accepted-old")

    def test_interrupted_large_write_recovers_and_resumes_without_duplicate_bytes(self):
        target = self.root / "resume.jsonl"
        payload = b"a" * (writer.CHUNK_BYTES * 2 + 11)

        class Interrupted(BaseException):
            pass

        count = 0

        def interrupt_after_one_chunk(operation, *, reserve_bytes):
            nonlocal count
            if operation.startswith("STAGE_OUTPUT_CHUNK"):
                count += 1
                if count == 2:
                    raise Interrupted()

        with self.assertRaises(Interrupted):
            with writer.guarded_stage_output_writes(self.root, interrupt_after_one_chunk):
                with target.open("wb") as stream:
                    stream.write(payload)
        self.assertFalse(target.exists())
        writer.recover_pending_outputs(self.root)
        with writer.guarded_stage_output_writes(self.root, self.guard):
            with target.open("wb") as stream:
                stream.write(payload)
        self.assertEqual(target.read_bytes(), payload)

    def test_long_windows_engine_root_uses_short_recoverable_pending_names(self):
        engine_root = self.root
        index = 0
        while len(str((engine_root / writer.PENDING_DIRNAME / ("f" * 64 + ".intent.json.tmp")).resolve())) <= 260:
            engine_root = engine_root / (f"deep_{index:02d}_" + "x" * 10)
            engine_root.mkdir()
            index += 1
        target = engine_root / "stage_output.jsonl"
        payload = b"long-path-recovery\n"
        interrupted = False

        def interrupt_first_chunk(operation, *, reserve_bytes):
            nonlocal interrupted
            if operation.startswith("STAGE_OUTPUT_CHUNK") and not interrupted:
                interrupted = True
                raise VolumeBudgetExceeded("TEST_INTERRUPTION_AFTER_INTENT")

        with self.assertRaises(VolumeBudgetExceeded):
            with writer.guarded_stage_output_writes(engine_root, interrupt_first_chunk):
                with target.open("wb") as stream:
                    stream.write(payload)

        pending_root = engine_root / writer.PENDING_DIRNAME
        intents = list(pending_root.glob("*.intent.json"))
        pending_files = list(pending_root.glob("*.pending"))
        self.assertEqual(len(intents), 1)
        self.assertEqual(len(pending_files), 1)
        self.assertLessEqual(len(str(intents[0].with_name(intents[0].name + ".tmp"))), writer.MAX_PENDING_PATH_CHARS)
        intent = json.loads(intents[0].read_text(encoding="utf-8"))
        self.assertEqual(intent["identity"], hashlib.sha256(b"stage_output.jsonl").hexdigest())
        self.assertEqual(Path(intent["pending"]).resolve(), pending_files[0].resolve())

        recovered = writer.recover_pending_outputs(engine_root)
        self.assertEqual(recovered["status"], "STAGE_OUTPUT_PENDING_RECOVERED")
        self.assertFalse(target.exists())
        with writer.guarded_stage_output_writes(engine_root, self.guard):
            with target.open("wb") as stream:
                stream.write(payload)
        self.assertEqual(target.read_bytes(), payload)
        self.assertEqual(list(pending_root.glob("*.intent.json")), [])

    def test_atomic_replacement_keeps_old_target_until_verified_promotion(self):
        target = self.root / "replace.jsonl"
        target.write_bytes(b"old-value")
        with writer.guarded_stage_output_writes(self.root, self.guard):
            with target.open("w", encoding="utf-8") as stream:
                stream.write("new-value")
                stream.flush()
                self.assertEqual(target.read_bytes(), b"old-value")
        self.assertEqual(target.read_bytes(), b"new-value")
        intent_files = list((self.root / writer.PENDING_DIRNAME).glob("*.intent.json"))
        self.assertEqual(intent_files, [])

    def test_intent_replace_retries_only_winerror_5_and_32_with_existing_target(self):
        intent = self.root / writer.PENDING_DIRNAME / "existing.intent.json"
        intent.parent.mkdir()
        intent.write_text('{"state":"OLD"}\n', encoding="utf-8")
        payload = {"schema": writer.SCHEMA, "state": "READY_TO_PROMOTE"}
        original_replace = writer.os.replace
        observed = {"calls": 0}

        def fail_sharing_conflicts_twice(source, destination):
            observed["calls"] += 1
            if observed["calls"] <= 2:
                error = PermissionError(5 if observed["calls"] == 1 else 32, "simulated Windows sharing conflict")
                error.winerror = 5 if observed["calls"] == 1 else 32
                raise error
            return original_replace(source, destination)

        with patch.object(writer.os, "replace", side_effect=fail_sharing_conflicts_twice):
            writer._atomic_intent(intent, payload, self.guard)
        self.assertEqual(observed["calls"], 3)
        self.assertEqual(json.loads(intent.read_text(encoding="utf-8")), payload)
        self.assertFalse(intent.with_name(intent.name + ".tmp").exists())

    def test_intent_replace_retry_fails_if_destination_identity_changes(self):
        intent = self.root / writer.PENDING_DIRNAME / "collision.intent.json"
        intent.parent.mkdir()
        intent.write_text('{"state":"ORIGINAL"}\n', encoding="utf-8")
        original_replace = writer.os.replace
        calls = 0

        def collide_then_deny(source, destination):
            nonlocal calls
            calls += 1
            if calls == 1:
                Path(destination).write_text('{"state":"UNAUTHORIZED_CHANGE"}\n', encoding="utf-8")
                error = PermissionError(5, "simulated transient deny after collision")
                error.winerror = 5
                raise error
            return original_replace(source, destination)

        with patch.object(writer.os, "replace", side_effect=collide_then_deny):
            with self.assertRaisesRegex(writer.StoragePendingRecoveryError,
                                        "STAGE_OUTPUT_REPLACE_IDENTITIES_CHANGED_DURING_RETRY"):
                writer._atomic_intent(intent, {"state": "NEW"}, self.guard)
        self.assertEqual(json.loads(intent.read_text(encoding="utf-8"))["state"], "UNAUTHORIZED_CHANGE")
        self.assertTrue(intent.with_name(intent.name + ".tmp").is_file())

    def test_intent_replace_exhausts_bounded_access_denied_retries_without_overwrite(self):
        intent = self.root / writer.PENDING_DIRNAME / "persistent-deny.intent.json"
        intent.parent.mkdir()
        original = b'{"state":"OLD"}\n'
        intent.write_bytes(original)
        calls = 0

        def always_access_denied(_source, _destination):
            nonlocal calls
            calls += 1
            error = PermissionError(5, "simulated persistent Windows access denial")
            error.winerror = 5
            raise error

        with patch.object(writer.os, "replace", side_effect=always_access_denied):
            with self.assertRaises(PermissionError):
                writer._atomic_intent(intent, {"state": "NEW"}, self.guard)
        self.assertEqual(calls, len(writer._REPLACE_RETRY_DELAYS_SECONDS) + 1)
        self.assertEqual(intent.read_bytes(), original)
        self.assertTrue(intent.with_name(intent.name + ".tmp").is_file())

    def test_intent_unlink_retries_winerror32_and_reports_bounded_attempt_count(self):
        intent = self.root / writer.PENDING_DIRNAME / "committed.intent.json"
        intent.parent.mkdir()
        intent.write_bytes(b'{"state":"READY_TO_PROMOTE"}\n')
        expected = writer._identity_from_bytes(intent.read_bytes())
        original_unlink = Path.unlink
        calls = 0

        def fail_sharing_twice(path, *args, **kwargs):
            nonlocal calls
            if path == intent:
                calls += 1
                if calls <= 2:
                    error = PermissionError(32, "simulated Windows sharing violation", str(path))
                    error.winerror = 32
                    raise error
            return original_unlink(path, *args, **kwargs)

        started = time.perf_counter()
        with patch.object(Path, "unlink", new=fail_sharing_twice):
            attempts = writer._windows_unlink(intent, expected_identity=expected)
        elapsed = time.perf_counter() - started
        self.assertEqual(calls, 3)
        self.assertEqual(attempts, 3)
        self.assertGreaterEqual(elapsed, sum(writer._REPLACE_RETRY_DELAYS_SECONDS[:2]))
        self.assertFalse(intent.exists())

    def test_intent_unlink_exhaustion_preserves_journal_and_identity(self):
        intent = self.root / writer.PENDING_DIRNAME / "locked.intent.json"
        intent.parent.mkdir()
        original = b'{"state":"READY_TO_PROMOTE"}\n'
        intent.write_bytes(original)
        expected = writer._identity_from_bytes(original)
        original_unlink = Path.unlink
        calls = 0

        def always_sharing_violation(path, *args, **kwargs):
            nonlocal calls
            if path == intent:
                calls += 1
                error = PermissionError(32, "simulated persistent Windows sharing violation", str(path))
                error.winerror = 32
                raise error
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", new=always_sharing_violation):
            with self.assertRaises(PermissionError):
                writer._windows_unlink(intent, expected_identity=expected)
        self.assertEqual(calls, len(writer._REPLACE_RETRY_DELAYS_SECONDS) + 1)
        self.assertEqual(intent.read_bytes(), original)
        self.assertEqual(writer._file_identity(intent), expected)

    def test_intent_unlink_rejects_identity_change_between_retry_attempts(self):
        intent = self.root / writer.PENDING_DIRNAME / "changed.intent.json"
        intent.parent.mkdir()
        original = b'{"state":"READY_TO_PROMOTE"}\n'
        intent.write_bytes(original)
        expected = writer._identity_from_bytes(original)
        original_unlink = Path.unlink
        calls = 0

        def change_after_sharing_violation(path, *args, **kwargs):
            nonlocal calls
            if path == intent:
                calls += 1
                if calls == 1:
                    intent.write_bytes(b'{"state":"ALTERED"}\n')
                    error = PermissionError(32, "simulated lock followed by mutation", str(path))
                    error.winerror = 32
                    raise error
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", new=change_after_sharing_violation):
            with self.assertRaisesRegex(writer.StoragePendingRecoveryError, "STAGE_OUTPUT_UNLINK_IDENTITY_CHANGED"):
                writer._windows_unlink(intent, expected_identity=expected)
        self.assertEqual(calls, 1)
        self.assertEqual(intent.read_bytes(), b'{"state":"ALTERED"}\n')

    def test_recovery_retries_cleanup_after_already_promoted_exact_target(self):
        engine = self.root / "jan05-recovery-copy" / "engine"
        pending_root = engine / writer.PENDING_DIRNAME
        pending_root.mkdir(parents=True)
        target = engine / "08_12_VALUATION.COMPLETE.json"
        marker = b'{"status":"COMPLETE","decision_date":"2024-01-05"}\n'
        target.write_bytes(marker)
        relative = target.relative_to(engine).as_posix()
        identity = hashlib.sha256(relative.encode("utf-8")).hexdigest()
        token = identity[:writer.SHORT_ID_HEX_CHARS]
        intent_path = pending_root / f"{token}.intent.json"
        intent = {
            "schema": writer.SCHEMA, "target": str(target.resolve()),
            "target_relative": relative, "pending": str((pending_root / f"{token}.pending").resolve()),
            "identity": identity, "state": "READY_TO_PROMOTE", "previous_target": None,
            "new_target": writer._identity_from_bytes(marker), "created_utc": "2026-01-05T00:00:00Z",
        }
        intent_path.write_text(json.dumps(intent, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
        original_unlink = Path.unlink
        calls = 0

        def delay_intent_cleanup(path, *args, **kwargs):
            nonlocal calls
            if path.resolve() == intent_path.resolve():
                calls += 1
                if calls <= 2:
                    error = PermissionError(32, "simulated antivirus/indexer sharing window", str(path))
                    error.winerror = 32
                    raise error
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", new=delay_intent_cleanup):
            result = writer.recover_pending_outputs(engine)
        self.assertEqual(result["reconciled_commits"], 1)
        self.assertEqual(calls, 3)
        self.assertEqual(target.read_bytes(), marker)
        self.assertFalse(intent_path.exists())
        self.assertFalse((pending_root / f"{token}.pending").exists())

    def test_ready_intent_temp_recovery_promotes_only_hash_verified_checkpoint(self):
        engine = self.root / "engine"
        pending_root = engine / writer.PENDING_DIRNAME
        pending_root.mkdir(parents=True)
        target = engine / "08_12_VALUATION.COMPLETE.json"
        relative = target.relative_to(engine).as_posix()
        identity = hashlib.sha256(relative.encode("utf-8")).hexdigest()
        token = identity[:writer.SHORT_ID_HEX_CHARS]
        pending = pending_root / f"{token}.pending"
        outputs = {
            "corrected_forecast.jsonl": b"forecast\n",
            "surface_for_valuation.jsonl": b"surface\n",
            "multiplier_authority_slice.jsonl": b"multipliers\n",
            "valuation_stage08_12.jsonl": b"valuation\n",
        }
        hashes = {}
        for name, content in outputs.items():
            path = engine / name
            path.write_bytes(content)
            hashes[name] = hashlib.sha256(content).hexdigest()
        marker_value = {
            "status": "COMPLETE", "decision_date": "2023-12-08",
            "forecast_sha256": hashes["corrected_forecast.jsonl"],
            "surface_for_valuation_sha256": hashes["surface_for_valuation.jsonl"],
            "multiplier_authority_sha256": hashes["multiplier_authority_slice.jsonl"],
            "valuation_output_sha256": hashes["valuation_stage08_12.jsonl"],
        }
        marker = (json.dumps(marker_value, sort_keys=True, separators=(",", ":")) + "\n").encode()
        pending.write_bytes(marker)
        old_intent = {
            "schema": writer.SCHEMA, "target": str(target.resolve()),
            "target_relative": relative, "pending": str(pending.resolve()),
            "identity": identity, "state": "WRITING", "previous_target": None,
            "created_utc": "2026-11-14T21:14:15Z",
        }
        intent_path = pending_root / f"{token}.intent.json"
        intent_path.write_text(json.dumps(old_intent, sort_keys=True) + "\n", encoding="utf-8")
        ready_intent = dict(old_intent, state="READY_TO_PROMOTE",
                            new_target={"bytes": len(marker), "sha256": hashlib.sha256(marker).hexdigest()})
        intent_tmp = intent_path.with_name(intent_path.name + ".tmp")
        intent_tmp.write_text(json.dumps(ready_intent, sort_keys=True) + "\n", encoding="utf-8")

        result = writer.recover_pending_outputs(engine)
        self.assertEqual(result["reconciled_commits"], 1)
        self.assertEqual(target.read_bytes(), marker)
        self.assertEqual(len(single._expected_stage_outputs(8, engine)), 5)
        self.assertFalse(pending.exists())
        self.assertFalse(intent_path.exists())
        self.assertFalse(intent_tmp.exists())

    def test_ready_recovery_rejects_existing_target_collision_without_mutation(self):
        engine = self.root / "collision-engine"
        pending_root = engine / writer.PENDING_DIRNAME
        pending_root.mkdir(parents=True)
        target = engine / "stage.COMPLETE.json"
        target.write_bytes(b"existing-target")
        relative = target.relative_to(engine).as_posix()
        identity = hashlib.sha256(relative.encode("utf-8")).hexdigest()
        token = identity[:writer.SHORT_ID_HEX_CHARS]
        pending = pending_root / f"{token}.pending"
        pending.write_bytes(b"new-content")
        old = {"schema": writer.SCHEMA, "target": str(target.resolve()),
               "target_relative": relative, "pending": str(pending.resolve()),
               "identity": identity, "state": "WRITING", "previous_target": None,
               "created_utc": "2026-11-14T21:14:15Z"}
        intent_path = pending_root / f"{token}.intent.json"
        intent_path.write_text(json.dumps(old, sort_keys=True) + "\n", encoding="utf-8")
        ready = dict(old, state="READY_TO_PROMOTE",
                     new_target={"bytes": len(b"new-content"),
                                 "sha256": hashlib.sha256(b"new-content").hexdigest()})
        intent_path.with_name(intent_path.name + ".tmp").write_text(
            json.dumps(ready, sort_keys=True) + "\n", encoding="utf-8")
        before = target.read_bytes()
        with self.assertRaisesRegex(writer.StoragePendingRecoveryError,
                                    "STAGE_OUTPUT_INTENT_TEMP_CONTENT_NOT_READY"):
            writer.recover_pending_outputs(engine)
        self.assertEqual(target.read_bytes(), before)
        self.assertTrue(pending.exists())
        self.assertTrue(intent_path.exists())

    def test_path_write_bytes_memoryview_is_chunk_guarded_and_byte_exact(self):
        target = self.root / "path-write-bytes.jsonl"
        payload = bytes(range(256)) * (writer.CHUNK_BYTES // 256 + 7)
        with writer.guarded_stage_output_writes(self.root, self.guard):
            written = target.write_bytes(payload)
        self.assertEqual(written, len(payload))
        self.assertEqual(target.read_bytes(), payload)
        self.assertEqual(hashlib.sha256(target.read_bytes()).digest(), hashlib.sha256(payload).digest())
        chunks = [reserve for operation, reserve in self.calls if operation.startswith("STAGE_OUTPUT_CHUNK")]
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(writer.CHECK_MARGIN_BYTES <= reserve <= writer.CHECK_MARGIN_BYTES + writer.CHUNK_BYTES
                            for reserve in chunks))

    def test_binary_buffer_protocol_supports_bytearray_and_rejects_non_buffers(self):
        target = self.root / "buffer-protocol.bin"
        payload = bytearray(b"binary-buffer")
        with writer.guarded_stage_output_writes(self.root, self.guard):
            with target.open("wb") as stream:
                self.assertEqual(stream.write(payload), len(payload))
        self.assertEqual(target.read_bytes(), bytes(payload))

        with writer.guarded_stage_output_writes(self.root, self.guard):
            with (self.root / "invalid-buffer.bin").open("wb") as stream:
                with self.assertRaisesRegex(TypeError, "binary buffer"):
                    stream.write(object())

    def test_multiple_producer_outputs_check_shared_volume_before_each_output(self):
        free = 81 * 1024**3
        observed = []

        def shared_guard(operation, *, reserve_bytes):
            nonlocal free
            observed.append((operation, free, reserve_bytes))
            if free - reserve_bytes < 75 * 1024**3:
                raise VolumeBudgetExceeded("MINIMUM_VOLUME_FREE_SPACE_FLOOR_RESERVATION_UNAVAILABLE")
            if operation.startswith("STAGE_OUTPUT_CHUNK"):
                free -= reserve_bytes - writer.CHECK_MARGIN_BYTES

        with writer.guarded_stage_output_writes(self.root, shared_guard):
            for name in ("one.jsonl", "two.jsonl"):
                with (self.root / name).open("wb") as stream:
                    stream.write(b"x" * 1024)
        self.assertEqual(len([row for row in observed if row[0].startswith("STAGE_OUTPUT_CHUNK")]), 2)
        self.assertTrue(all(row[2] >= writer.CHECK_MARGIN_BYTES for row in observed))

    def test_streaming_jsonl_is_byte_identical_to_previous_serialization(self):
        rows = [{"b": 2, "a": 1}, {"unicode": "plain", "value": 3.5}, {"empty": []}]
        legacy = self.root / "legacy.jsonl"
        legacy.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows), encoding="utf-8")
        expected = legacy.read_bytes()
        target = self.root / "rows.jsonl"
        with writer.guarded_stage_output_writes(self.root, self.guard):
            orchestrator.write_jsonl(target, iter(rows))
        self.assertEqual(target.read_bytes(), expected)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(),
                         hashlib.sha256(expected).hexdigest())

    def test_write_outside_engine_root_is_not_claimed_as_guarded(self):
        outside = self.root.parent / (self.root.name + "-outside.json")
        try:
            with writer.guarded_stage_output_writes(self.root, self.guard):
                outside.write_text("outside", encoding="utf-8")
            self.assertEqual(outside.read_text(encoding="utf-8"), "outside")
            self.assertEqual(self.calls, [])
        finally:
            outside.unlink(missing_ok=True)

    def test_unguarded_descriptor_and_truncation_escape_hatches_are_rejected(self):
        target = self.root / "no_escape.jsonl"
        with writer.guarded_stage_output_writes(self.root, self.guard):
            with target.open("w", encoding="utf-8") as stream:
                with self.assertRaises(OSError):
                    stream.fileno()
                with self.assertRaises(OSError):
                    stream.truncate(1)
                stream.write("safe")
        self.assertEqual(target.read_text(encoding="utf-8"), "safe")

    def test_rehydration_guard_reserves_remaining_output_at_each_bounded_chunk(self):
        raw_a, raw_b = b"abcd", b"uvwxyz"
        receipt = {"files": [
            {"logical_relative_path": "a.jsonl", "archive_relative_path": "archives/a.zst",
             "raw_sha256": hashlib.sha256(raw_a).hexdigest(), "raw_bytes": len(raw_a),
             "stored_sha256": "a" * 64},
            {"logical_relative_path": "b.jsonl", "archive_relative_path": "archives/b.zst",
             "raw_sha256": hashlib.sha256(raw_b).hexdigest(), "raw_bytes": len(raw_b),
             "stored_sha256": "b" * 64},
        ]}
        calls = []

        def guard(reserve):
            calls.append(reserve)

        def materialize(_archive, destination, _sha, _size, **kwargs):
            payload = raw_a if destination.name == "a.jsonl" else raw_b
            callback = kwargs["progress_callback"]
            callback(min(2, len(payload)))
            if len(payload) > 2:
                callback(len(payload))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
            return destination

        workspace = self.root / "rehydrated"
        with patch.object(retention, "verify_zstd_retention", return_value=receipt), \
             patch.object(zstd_store, "materialize_record", side_effect=materialize):
            result = retention.materialize_zstd_outputs(self.root, "2023-01-03", "c" * 64,
                                                        workspace, space_guard=guard)
        self.assertEqual(result["status"], "REHYDRATION_VERIFIED")
        self.assertEqual(calls, [10, 8, 6, 4, 0])

    def test_single_date_controller_records_floor_stop_as_resumable_interruption(self):
        run_root = self.root / "run-ledger"
        with patch.object(single, "ensure_owned_root", side_effect=lambda path, **_kwargs: Path(path)), \
             patch.object(single, "_existing_date_run", return_value=None), \
             patch.object(single, "_date_manifest", return_value=(self.root / "manifest.json", {"date": "2023-07-07"}, "d" * 64)), \
             patch.object(single, "_source_identity", return_value={"sources": {"controller": "a" * 64}}), \
             patch.object(single, "_preflight_capacity", return_value={"status": "PASS"}), \
             patch.object(single, "_acquire", return_value=None), \
             patch.object(single, "_release"), \
             patch.object(single, "_invoke_engine", side_effect=VolumeBudgetExceeded("floor reached")):
            with self.assertRaises(VolumeBudgetExceeded):
                single.run("2023-07-07", run_root, storage_guard=self.guard)
        ledger = json.loads((run_root / "workflow_ledger_v100.json").read_text(encoding="utf-8"))
        self.assertEqual(ledger["status"], "INTERRUPTED")
        self.assertEqual(ledger["termination"], "STORAGE_PAUSED_MINIMUM_FREE_SPACE_FLOOR")
        self.assertTrue(all(row["status"] != "FAILED" for row in ledger["stages"].values()))

    def test_batch_progress_manifest_is_chunk_checked_and_atomic_on_pause(self):
        target = self.root / "batch_progress.json"
        target.write_bytes(b"previous-progress")
        values = {"events": ["x" * 100 for _ in range(90_000)]}
        checks = []

        def collect(remaining):
            checks.append(remaining)

        batch._atomic_json(target, values, write_guard=collect)
        self.assertTrue(checks)
        self.assertGreater(len(checks), 1)
        self.assertGreater(checks[0], checks[-1])
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), values)

        def fail(_remaining):
            raise VolumeBudgetExceeded("MINIMUM_VOLUME_FREE_SPACE_FLOOR_RESERVATION_UNAVAILABLE")

        prior = target.read_bytes()
        with self.assertRaises(VolumeBudgetExceeded):
            batch._atomic_json(target, {"next": "pending"}, write_guard=fail)
        self.assertEqual(target.read_bytes(), prior)
        self.assertTrue(list(self.root.glob("batch_progress.json.pending.*")))

    def test_single_operator_engine_invocation_installs_the_guard_for_producer_paths(self):
        calls = []

        class Loader:
            def exec_module(self, module):
                def run(_date, _manifest, engine_root, _registry, **kwargs):
                    (engine_root / "controller-wired.jsonl").write_text("guarded\n", encoding="utf-8")
                    return {"status": "STAGE_13_COMPLETE", "guard_supplied": "storage_guard" in kwargs}
                module.run_historical_decision_date = run

        fake_spec = type("Spec", (), {"name": "fake_orchestrator", "loader": Loader()})()

        def guard(operation, *, reserve_bytes):
            calls.append((operation, reserve_bytes))

        with patch.object(single.importlib.util, "spec_from_file_location", return_value=fake_spec), \
             patch.object(single.importlib.util, "module_from_spec", side_effect=lambda _spec: type("Module", (), {})()):
            result = single._invoke_engine("2023-07-07", self.root / "manifest.json", self.root, 13,
                                           storage_guard=guard)
        self.assertEqual(result["status"], "STAGE_13_COMPLETE")
        self.assertTrue(result["guard_supplied"])
        self.assertTrue(any(operation.startswith("STAGE_OUTPUT_CHUNK") for operation, _reserve in calls))
        self.assertEqual((self.root / "controller-wired.jsonl").read_text(encoding="utf-8"), "guarded\n")


if __name__ == "__main__":
    unittest.main()
