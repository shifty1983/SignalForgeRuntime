from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
import shutil
import uuid
from unittest.mock import patch

from tools.workflow.historical_replay import (
    canonical_full_range_historical_decision_data_orchestrator_v100 as orchestrator,
    guarded_stage_output_writer_v101 as v101,
    guarded_stage_output_writer_v102 as v102,
    lossless_full_chain_storage_v100 as zstd_store,
)


class _CountingStream:
    def __init__(self, stream, metrics):
        self._stream = stream
        self._metrics = metrics

    def write(self, data):
        self._metrics["physical_writes"] += 1
        self._metrics["physical_bytes"] += len(data)
        self._metrics.setdefault("write_sizes", []).append(len(data))
        return self._stream.write(data)

    def flush(self):
        self._metrics["flushes"] += 1
        return self._stream.flush()

    def close(self):
        self._metrics["close_calls"] = self._metrics.get("close_calls", 0) + 1
        return self._stream.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._stream.close()
        return False

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _count_pending_opens(module, metrics):
    original = module._ORIGINAL_PATH_OPEN

    def counted(path, mode="r", *args, **kwargs):
        stream = original(path, mode, *args, **kwargs)
        if Path(path).name.endswith(".pending") and any(flag in mode for flag in ("w", "x", "a", "+")):
            return _CountingStream(stream, metrics)
        return stream

    return patch.object(module, "_ORIGINAL_PATH_OPEN", counted)


class GuardedStageOutputWriterV102Tests(unittest.TestCase):
    def setUp(self):
        self.root = Path("tests") / (".writer-v102-" + uuid.uuid4().hex[:10])
        self.root.mkdir()

    def tearDown(self):
        shutil.rmtree(self.root)

    @staticmethod
    def _guard(calls):
        def guard(operation, *, reserve_bytes):
            calls.append((operation, reserve_bytes))
        return guard

    def _produce(self, module, base, rows):
        root = base / module.__name__.rsplit("_", 1)[-1]
        root.mkdir(parents=True)
        target = root / "rows.jsonl"
        io_counts = {"physical_writes": 0, "physical_bytes": 0, "flushes": 0, "close_calls": 0,
                     "write_sizes": []}
        guard_calls = []
        started = time.perf_counter()
        with _count_pending_opens(module, io_counts):
            with module.guarded_stage_output_writes(root, self._guard(guard_calls)):
                orchestrator.write_jsonl(target, iter(rows))
        elapsed = time.perf_counter() - started
        chunk_checks = sum(op.startswith("STAGE_OUTPUT_CHUNK:") for op, _ in guard_calls)
        payload = target.read_bytes()
        io_counts["physical_bytes"] = len(payload)
        return {
            "path": target,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "bytes": len(payload),
            "elapsed_seconds": elapsed,
            "chunk_checks": chunk_checks,
            **io_counts,
        }

    def test_jsonl_is_byte_identical_with_fewer_physical_writes_checks_and_flushes(self):
        rows = (
            {"id": i, "date": "2023-07-27", "value": i / 7,
             "payload": "x" * 72, "unicode": "café"}
            for i in range(30000)
        )
        # Materialize once so both implementations receive identical records.
        rows = list(rows)
        baseline = self._produce(v101, self.root, rows)
        buffered = self._produce(v102, self.root, rows)

        self.assertEqual(baseline["sha256"], buffered["sha256"])
        self.assertEqual(baseline["bytes"], buffered["bytes"])
        self.assertEqual(baseline["physical_bytes"], buffered["physical_bytes"])
        self.assertEqual(baseline["physical_writes"], 30000)
        self.assertEqual(baseline["chunk_checks"], 30000)
        self.assertEqual(buffered["physical_writes"], 2)
        self.assertEqual(buffered["chunk_checks"], 2)
        self.assertLessEqual(max(buffered["write_sizes"]), v102.CHUNK_BYTES)
        self.assertLessEqual(buffered["physical_writes"], baseline["physical_writes"])
        self.assertLessEqual(buffered["flushes"], baseline["flushes"])
        self.assertGreater(baseline["elapsed_seconds"], 0)
        self.assertGreater(buffered["elapsed_seconds"], 0)
        print("WRITER_CONTROLLED_METRICS " + json.dumps({
            "baseline": {k: baseline[k] for k in ("physical_writes", "chunk_checks", "flushes", "bytes", "elapsed_seconds")},
            "buffered": {k: buffered[k] for k in ("physical_writes", "chunk_checks", "flushes", "bytes", "elapsed_seconds")},
            "speedup": round(baseline["elapsed_seconds"] / buffered["elapsed_seconds"], 2),
            "sha256": buffered["sha256"],
            "maximum_buffered_physical_write_bytes": max(buffered["write_sizes"]),
        }, sort_keys=True))

        archive_path = buffered["path"].with_suffix(".jsonl.zst")
        archived = zstd_store.archive(buffered["path"], archive_path, buffered["sha256"], 16 * 1024**2)
        decoded_sha, decoded_bytes = zstd_store.decoded_digest(archive_path, buffered["bytes"])
        self.assertEqual(decoded_sha, buffered["sha256"])
        self.assertEqual(decoded_bytes, buffered["bytes"])
        self.assertEqual(archived["raw_sha256"], buffered["sha256"])

    def test_buffered_writer_never_exceeds_guarded_chunk_and_preserves_old_target_on_pause(self):
        root = self.root / "interrupt"
        root.mkdir()
        target = root / "result.jsonl"
        target.write_bytes(b"previous-accepted-bytes")
        payload = "a" * (v102.CHUNK_BYTES + 8192)
        chunk_checks = 0

        def pause_after_first_chunk(operation, *, reserve_bytes):
            nonlocal chunk_checks
            if operation.startswith("STAGE_OUTPUT_CHUNK:"):
                chunk_checks += 1
                self.assertLessEqual(reserve_bytes - v102.CHECK_MARGIN_BYTES, v102.CHUNK_BYTES)
                if chunk_checks == 2:
                    from tools.workflow.historical_replay.historical_volume_budget_v100 import VolumeBudgetExceeded
                    raise VolumeBudgetExceeded("STORAGE_PAUSED_TEST")

        with self.assertRaisesRegex(Exception, "STORAGE_PAUSED_TEST"):
            with v102.guarded_stage_output_writes(root, pause_after_first_chunk):
                with target.open("w", encoding="utf-8", newline="") as stream:
                    stream.write(payload)
        self.assertTrue(stream._stream.closed, f"pending handle must close after STORAGE_PAUSED; writer_closed={stream._closed}; type={type(stream)!r}; exit={stream.__exit__!r}")
        self.assertEqual(target.read_bytes(), b"previous-accepted-bytes")
        recovered = v102.recover_pending_outputs(root)
        self.assertEqual(recovered["status"], "STAGE_OUTPUT_PENDING_RECOVERED")
        self.assertEqual(target.read_bytes(), b"previous-accepted-bytes")

    def test_pending_buffer_is_not_promoted_on_interruption_and_resume_is_exact(self):
        root = self.root / "resume"
        root.mkdir()
        target = root / "resume.jsonl"
        rows = [{"n": i, "text": "r" * 180} for i in range(30000)]
        expected_path = root / "expected.jsonl"
        with expected_path.open("w", encoding="utf-8") as expected_stream:
            expected_stream.writelines(json.dumps(row, sort_keys=True) + "\n" for row in rows)
        expected = expected_path.read_bytes()

        class SimulatedStop(BaseException):
            pass

        calls = 0

        def stop_when_buffer_commits(operation, *, reserve_bytes):
            nonlocal calls
            if operation.startswith("STAGE_OUTPUT_CHUNK:"):
                calls += 1
                if calls == 2:
                    raise SimulatedStop()

        with self.assertRaises(SimulatedStop):
            with v102.guarded_stage_output_writes(root, stop_when_buffer_commits):
                orchestrator.write_jsonl(target, iter(rows))
        self.assertFalse(target.exists())
        v102.recover_pending_outputs(root)
        with v102.guarded_stage_output_writes(root, self._guard([])):
            orchestrator.write_jsonl(target, iter(rows))
        self.assertEqual(target.read_bytes(), expected)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), hashlib.sha256(expected).hexdigest())

    def test_explicit_text_newline_modes_match_path_open(self):
        text = "one\ntwo\nthree\r\n"
        for index, newline in enumerate((None, "", "\n", "\r", "\r\n")):
            with self.subTest(newline=newline):
                expected = self.root / f"expected-{index}.txt"
                actual = self.root / f"actual-{index}.txt"
                with expected.open("w", encoding="utf-8", newline=newline) as stream:
                    stream.write(text)
                with v102.guarded_stage_output_writes(self.root, self._guard([])):
                    with actual.open("w", encoding="utf-8", newline=newline) as stream:
                        stream.write(text)
                self.assertEqual(actual.read_bytes(), expected.read_bytes())


if __name__ == "__main__":
    unittest.main()
