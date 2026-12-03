"""Fixture-only Windows tests for the retirement-aware bounded preflight.

The real preflight main/preflight/capacity path is exercised against isolated
storage state. Frozen production inputs are replaced only at explicit fixture
boundaries; no production permit, lease, worker, or historical output is used.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import io
import inspect
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
sys.dont_write_bytecode = True

from signalforge.runtime.storage_governance_v100 import GIB, NativeFile, canonical, digest, sha
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import (
    DispositionVolumeGovernance,
    held,
)
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch


class RetirementAwarePreflightTests(unittest.TestCase):
    def setUp(self):
        # Keep native file/receipt paths short enough for the Windows reader.
        self.root = ROOT / "artifacts/srjpf" / uuid.uuid4().hex[:8]
        self.root.mkdir(parents=True, exist_ok=False)
        self.state_root = self.root / "storage"
        self.free = [200 * GIB]
        self.g = DispositionVolumeGovernance(
            self.state_root, fixture_mode=True, free_provider=lambda: self.free[0]
        )
        dead = {"pid": 2147483647, "start": 1}
        self.retired_id = uuid.uuid4().hex
        self.failed = {
            "status": "FAILED_BLOCKED", "run_id": "fixture-retired-june27",
            "active_date": None, "owner": dead, "workers": [],
            "permit": {"dates": ["2023-06-27"], "max_attempts": 1, "retry_dates": []},
            "dates": {"2023-06-27": {"state": "FAILED_BLOCKED", "attempts": 1}},
            "accounting": {}, "publication": None, "peak_cap": 12 * GIB,
            "allocated_bytes": GIB, "stop_remaining": 64 * 1024**2,
            "retained_bytes": 0, "artifacts": {}, "owned_root": str(self.root / "failed"),
        }
        self.closed_id = uuid.uuid4().hex
        self.closed = {
            "status": "CLOSED", "run_id": "fixture-closed", "active_date": None,
            "owner": dead, "workers": [], "permit": {"dates": ["2023-06-20"]},
            "dates": {"2023-06-20": {"state": "COMPLETE_ACCEPTED"}},
            "accounting": {"2023-06-20": {"receipt_sha256": "a" * 64}},
            "publication": {"state": "PUBLISHED"}, "peak_cap": 10 * GIB,
            "allocated_bytes": 2 * GIB, "stop_remaining": 32 * 1024**2,
            "retained_bytes": 2 * GIB, "artifacts": {},
        }
        self.active_id = uuid.uuid4().hex
        self.active = {
            "status": "RUNNING", "run_id": "fixture-active", "active_date": "2023-06-28",
            "owner": dead, "workers": [], "permit": {"dates": ["2023-06-28"]},
            "dates": {"2023-06-28": {"state": "RESERVED", "attempts": 1}},
            "accounting": {}, "publication": None, "peak_cap": 8 * GIB,
            "allocated_bytes": 2 * GIB, "stop_remaining": 16 * 1024**2,
            "retained_bytes": 0, "artifacts": {},
        }
        with self.g.transaction() as state:
            state["leases"][self.retired_id] = copy.deepcopy(self.failed)
            state["leases"][self.closed_id] = copy.deepcopy(self.closed)
            state["leases"][self.active_id] = copy.deepcopy(self.active)
        self.plan = {
            "lease_id": self.retired_id,
            "original_lease_sha256": digest(self.failed),
            "released_logical_bytes": held(self.failed),
            "volume_id": self.g.volume_id,
            "policy_sha256": self.g.policy.sha256,
            "implementation_sha256": sha(Path(__import__(
                "signalforge.runtime.storage_governance_failed_lease_disposition_v100", fromlist=["__file__"]
            ).__file__)),
            "replacement_coverage": {"2023-06-27": {
                "accepted": True, "identity_match": True, "raw_hash_reader_verification": True,
            }},
            "forensic_evidence_verified": True,
            "no_active_recovery_reference": True,
            "allocation_intents_settled": True,
        }
        self.g.retire_failed(
            self.retired_id, self.plan, plan_sha256=digest(self.plan), authorize=True,
            verify_eligibility=lambda _lease: copy.deepcopy(self.plan),
        )
        self.state_before_read = sha(self.g.state_path)

    def tearDown(self):
        # Preserve test-owned fixture evidence for inspection; never touch live
        # storage state or repository ACLs.
        pass

    def test_retired_and_closed_holds_excluded_active_and_failed_holds_preserved(self):
        with self.g.transaction() as state:
            state["leases"]["unretired-failed"] = dict(
                self.failed, run_id="fixture-unretired-failed", peak_cap=6 * GIB,
                allocated_bytes=2 * GIB, stop_remaining=8 * 1024**2,
            )
        snapshot = self.g.snapshot()
        self.assertEqual(snapshot["leases"][self.retired_id]["status"], "FAILED_BLOCKED")
        self.assertEqual(snapshot["leases"][self.closed_id]["status"], "CLOSED")
        self.assertEqual(snapshot["leases"][self.active_id]["status"], "RUNNING")
        expected_holds = (
            held(self.active)
            + held({**self.failed, "peak_cap": 6 * GIB, "allocated_bytes": 2 * GIB,
                    "stop_remaining": 8 * 1024**2})
        )
        required = self.g._required(snapshot, extra=batch.PEAK_CAP + self.g.policy.stop_budget)
        self.assertEqual(
            required,
            self.g.policy.hard_floor + self.g.policy.reserve + self.g.policy.margin
            + self.g.policy.control_allowance + batch.PEAK_CAP + self.g.policy.stop_budget
            + expected_holds,
        )
        self.assertEqual(self.g.policy.hard_floor, 70 * GIB)
        self.assertEqual(self.g.policy.reserve, 5 * GIB)
        self.assertTrue(self.g._free() >= required)

    def test_retirement_does_not_authorize_retry_or_reopen(self):
        with self.assertRaisesRegex(RuntimeError, "RETIRED_LEASE_OPERATION_DENIED"):
            self.g.reserve_date(self.retired_id, "2023-06-27", retry=True)
        with self.assertRaisesRegex(RuntimeError, "RETIRED_LEASE_OPERATION_DENIED"):
            self.g.attach_worker(self.retired_id)
        after = self.g.index_snapshot()["leases"][self.retired_id]
        self.assertEqual(after, self.failed)
        self.assertEqual(after["dates"]["2023-06-27"]["attempts"], 1)
        self.assertEqual(sha(self.g.state_path), self.state_before_read)

    def test_repeated_retirement_aware_reads_are_idempotent_and_legacy_guard_remains(self):
        first = self.g.snapshot()
        first_hash = sha(self.g.state_path)
        self.assertEqual(self.g.snapshot(), first)
        self.assertEqual(sha(self.g.state_path), first_hash)
        with self.assertRaisesRegex(RuntimeError, "FAILED_RETIREMENT_READER_UPGRADE_REQUIRED"):
            ProductionVolumeGovernance(self.state_root, fixture_mode=True,
                                       free_provider=lambda: self.free[0])

    def test_missing_corrupt_and_unverified_receipts_fail_closed(self):
        ref = self.g.index_snapshot()["failed_lease_retirements"][self.retired_id]
        receipt = Path(ref["path"])
        original = receipt.read_bytes()
        receipt.write_bytes(original + b"corrupt")
        with self.assertRaisesRegex(RuntimeError, "RETIREMENT_RECEIPT_HASH_CONFLICT"):
            self.g.index_snapshot()
        receipt.write_bytes(original)
        preserved = receipt.with_suffix(".missing")
        receipt.rename(preserved)
        with self.assertRaises(OSError):
            self.g.index_snapshot()
        preserved.rename(receipt)
        # A digest-valid state pointer that claims a different receipt identity
        # must still be rejected by the governed reader.
        env = json.loads(self.g.state_path.read_text(encoding="utf-8"))
        env["state"]["failed_lease_retirements"][self.retired_id]["file_sha256"] = "0" * 64
        env["sha256"] = digest(env["state"])
        self.g.state_path.write_bytes(canonical(env))
        with self.assertRaisesRegex(RuntimeError, "RETIREMENT_RECEIPT_HASH_CONFLICT"):
            DispositionVolumeGovernance(
                self.state_root, fixture_mode=True, free_provider=lambda: self.free[0]
            ).snapshot()

    def test_malformed_and_conflicting_receipt_bindings_fail_closed(self):
        envelope = json.loads(self.g.state_path.read_text(encoding="utf-8"))
        ref = envelope["state"]["failed_lease_retirements"][self.retired_id]
        receipt = Path(ref["path"])
        original_receipt = receipt.read_bytes()
        malformed_value = json.loads(original_receipt)
        malformed_value["execution_authorized"] = False
        malformed = canonical(malformed_value)
        receipt.write_bytes(malformed)
        with NativeFile(receipt, self.state_root, pin=True) as handle:
            ref.update(file_sha256=handle.hash(), file_id=handle.info["file_id"],
                       allocated_bytes=handle.info["allocated_bytes"])
        envelope["sha256"] = digest(envelope["state"])
        self.g.state_path.write_bytes(canonical(envelope))
        with self.assertRaisesRegex(RuntimeError, "RETIREMENT_RECEIPT_SCHEMA_CONFLICT"):
            DispositionVolumeGovernance(
                self.state_root, fixture_mode=True, free_provider=lambda: self.free[0]
            ).snapshot()

        receipt.write_bytes(original_receipt)
        envelope = json.loads(self.g.state_path.read_text(encoding="utf-8"))
        envelope["state"]["failed_lease_retirements"][self.retired_id]["path"] += ".other"
        envelope["sha256"] = digest(envelope["state"])
        self.g.state_path.write_bytes(canonical(envelope))
        with self.assertRaisesRegex(RuntimeError, "RETIREMENT_PATH_CONFLICT"):
            DispositionVolumeGovernance(
                self.state_root, fixture_mode=True, free_provider=lambda: self.free[0]
            ).snapshot()

    def test_actual_preflight_main_selects_only_june27_with_fixture_inputs(self):
        fixture_root = self.root / "repo"
        out = fixture_root / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100"
        (fixture_root / "artifacts/current_run/terminal_output").mkdir(parents=True)
        rows = [
            {"decision_date": "2023-06-26", "binding": {"fixture": "accepted"}},
            {"decision_date": "2023-06-27", "binding": {"fixture": "june27"}},
            {"decision_date": "2023-06-28", "binding": {"fixture": "later-date"}},
        ]
        # A real preflight intentionally rejects any unrelated live lease.
        # Keep the active-reservation accounting case in its dedicated test,
        # and close this fixture lease so the actual CLI reaches date selection.
        with self.g.transaction() as state:
            state["leases"][self.active_id]["status"] = "CLOSED"
        self.state_before_read = sha(self.g.state_path)
        before_state = self.g.snapshot()
        with (
            patch.object(batch, "ROOT", fixture_root),
            patch.object(batch, "OUT", out),
            patch.object(batch, "state_governance", return_value=self.g),
            patch.object(batch, "verify_predecessor", return_value=("fixture-inventory", {"fixture.py": "1" * 64})),
            patch.object(batch, "frozen_rows", return_value=rows),
            patch.object(batch, "verified_accepted_dates", return_value={"2023-06-26": {"kind": "FIXTURE_ACCEPTED"}}),
            patch.object(batch, "qualification", return_value={"fixture-payload": "2" * 64}),
        ):
            with patch.object(sys, "argv", ["capacity_capped_production_recovery_batch_v100.py",
                    "--preflight", "--batch-id", "sustain103-june27-canary", "--max-dates", "1"]):
                with contextlib.redirect_stdout(io.StringIO()):
                    code = batch.main()
        self.assertEqual(code, 0)
        manifest_path = out / "batches/sustain103-june27-canary/batch_manifest.json"
        envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = envelope["manifest"]
        self.assertEqual(envelope["sha256"], digest(manifest))
        self.assertEqual(manifest["phase"], "PREFLIGHT_READY")
        self.assertEqual(manifest["selected_dates"], ["2023-06-27"])
        self.assertEqual(manifest["plan"]["dates"], ["2023-06-27"])
        self.assertEqual(manifest["plan"]["permit"]["dates"], ["2023-06-27"])
        self.assertEqual(manifest["plan"]["permit"]["max_attempts"], 1)
        self.assertEqual(manifest["plan"]["permit"]["retry_dates"], [])
        self.assertFalse(manifest["recovery_executed"])
        self.assertIsNone(manifest["lease"])
        self.assertEqual(self.g.snapshot(), before_state)
        self.assertEqual(sha(self.g.state_path), self.state_before_read)

    def test_state_governance_wires_existing_retirement_aware_constructor(self):
        fixture_root = self.root / "repo"
        state_root = fixture_root / "artifacts/storage_governance/fixture-volume"
        state_root.mkdir(parents=True)
        (state_root / "admission_state_v100.json").write_text("{}", encoding="utf-8")

        class NativeFixture:
            def __init__(self, *_args, **_kwargs):
                self.info = {"volume_id": "fixture-volume"}
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False

        sentinel = object()
        with (
            patch.object(batch, "ROOT", fixture_root),
            patch.object(batch, "NativeFile", NativeFixture),
            patch.object(batch, "DispositionVolumeGovernance", return_value=sentinel) as ctor,
        ):
            self.assertIs(batch.state_governance(), sentinel)
        ctor.assert_called_once_with(state_root)

    def test_worker_child_uses_retirement_aware_reader_too(self):
        source = inspect.getsource(batch.worker)
        self.assertIn("DispositionVolumeGovernance(args.state)", source)
        self.assertNotIn("ProductionVolumeGovernance(args.state)", source)


if __name__ == "__main__":
    unittest.main()
