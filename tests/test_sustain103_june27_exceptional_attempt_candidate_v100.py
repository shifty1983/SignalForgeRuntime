from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as accepted_registry
from tools.workflow.governance import signalforge_exception_decision_extension_candidate_v101 as registry_candidate
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as recovery


AUTHORITY = accepted_registry.load_adopted_authority(ROOT)
HASHES = {
    "failure_evidence": "1" * 64,
    "worker_launcher": "2" * 64,
    "batch_controller": "3" * 64,
    "storage_governance": "4" * 64,
}


def sealed_record(value: dict) -> dict:
    record = copy.deepcopy(value)
    record["record_sha256"] = None
    record["record_sha256"] = recovery.digest(record)
    return record


def owner_decision() -> dict:
    return sealed_record({
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "record_version": "v100-candidate",
        "decision_id": "SG-EXCEPTION-TEST-0001",
        "decision_type": registry_candidate.DECISION_TYPE,
        "decision": "APPROVE",
        "decided_at_utc": "2026-10-25T12:00:00Z",
        "owner": {"full_identity": AUTHORITY["owner_identity"],
                  "stable_owner_identifier": AUTHORITY["stable_owner_identifier"]},
        "scope": {
            "scope_class": "RECOVERY_EXCEPTION_ONLY",
            "operation": "AUTHORIZE_ONE_SEPARATELY_NUMBERED_JUNE27_ATTEMPT",
            "continuation": recovery.CONTINUATION,
            "batch_id": recovery.BATCH_ID,
            "lease_id": recovery.LEASE_ID,
            "parent_plan_sha256": recovery.PARENT_PLAN_SHA256,
            "date": recovery.DATE,
            "failed_attempt_id": recovery.FAILED_ATTEMPT_ID,
            "failed_phase": "UNKNOWN_PHASE",
            "ordinary_attempt_count": 1,
            "max_attempts": 1,
            "retry_dates": [],
            "source_sha256": HASHES,
            "live_execution_authorized": False,
            "permit_issued": False,
        },
    })


def context() -> dict:
    original_attempt = {"attempt_id": recovery.FAILED_ATTEMPT_ID,
                        "attempts": 1, "state": "FAILED_BLOCKED"}
    return {
        "parent": {"phase": "FAILED_BLOCKED", "plan_sha256": recovery.PARENT_PLAN_SHA256,
                   "active_batch": "fixture/batch.json"},
        "batch": {"phase": "FAILED_BLOCKED", "active_date": recovery.DATE,
                  "lease": recovery.LEASE_ID, "plan_sha256": "b" * 64},
        "batch_manifest_path": "fixture/batch.json",
        "batch_plan_sha256": "b" * 64,
        "lease": {"run_id": "capacity_capped_v100_sustain103_0056",
                  "status": "FAILED_BLOCKED", "active_date": None,
                  "owner": {"pid": 81001, "start": 101},
                  "workers": [{"pid": 81002, "start": 202}],
                  "dates": {recovery.DATE: original_attempt},
                  "permit": {"max_attempts": 1, "retry_dates": []}},
        "legacy_phase": "UNKNOWN_PHASE",
        "failure_class": "ModuleNotFoundError",
        "failure_detail": "No module named 'zstandard'",
        "stop_sha256": recovery.FAILED_STOP_SHA256,
        "source_binding_count": recovery.SOURCE_BINDING_COUNT,
        "source_bindings_sha256": recovery.SOURCE_BINDINGS_SHA256,
        "source_hashes": HASHES,
        "accepted_prefix": list(recovery.ACCEPTED_PREFIX),
        "accepted_receipts": recovery.ACCEPTED_RECEIPTS,
        "june27_outputs_present": False,
        "june27_publication_present": False,
        "june27_accounting_present": False,
        "june27_checkpoint_present": False,
        "original_failure_evidence_sha256": HASHES["failure_evidence"],
        "registered_worker_sha256": recovery.digest([{"pid": 81002, "start": 202}]),
        "capacity_required_bytes": 10,
        "capacity_available_bytes": 100,
        "storage_floor_bytes": 70,
        "storage_reserve_bytes": 5,
    }


def valid_permit(decision: dict, event: dict) -> dict:
    event_id = event["event_id"]
    attempt_id = hashlib.sha256((event_id + "|" + recovery.FAILED_ATTEMPT_ID + "|" +
        recovery.PARENT_PLAN_SHA256 + "|" + recovery.DATE).encode()).hexdigest()[:32]
    return {"scope": "BOUNDED_BATCH", "run_id": "exceptional-successor-0056-fixture",
            "dates": list(recovery.REMAINING_BATCH_DATES), "expires_epoch": int(time.time()) + 3600,
            "max_attempts": 1, "retry_dates": [],
            "parent_plan_sha256": recovery.PARENT_PLAN_SHA256,
            "source_sha256": HASHES,
            "exception_decision_type": registry_candidate.DECISION_TYPE,
            "permit_id": "fixture-permit-not-issued",
            "owner_decision_sha256": decision["record_sha256"],
            "registry_event_sha256": event["record_sha256"],
            "exception_attempt_id": attempt_id,
            "accepted_prefix_sha256": recovery.ACCEPTED_PREFIX_SHA256}


class ExceptionalAttemptCandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = ROOT / ".isolated" / ("june27-exception-test-" + uuid.uuid4().hex)
        self.temp.mkdir(parents=True)
        self.fixture_parent = self.temp / ".isolated"
        self.fixture_parent.mkdir()
        self.fixture = self.fixture_parent / "run"
        self.fixture.mkdir()
        self.decision = owner_decision()
        self.registry_root = self.fixture / "registry-candidate"
        self.event = registry_candidate.append_fixture_decision(
            self.registry_root, self.decision, repo=ROOT, evidence_hashes=HASHES
        )
        self.assertEqual((self.event["accepted_registry_sequence"], self.event["sequence"]), (18, 19))
        self.assertTrue((self.registry_root / "exception_decision_00000019.json").is_file())
        self.context = context()
        self.permit = valid_permit(self.decision, self.event)

    def tearDown(self):
        try:
            shutil.rmtree(self.temp)
        except PermissionError:
            pass

    def allocate(self, *, inject=lambda _stage: None, ctx=None, decision=None,
                 event=None, permit=None, root=None):
        return recovery.allocate_fixture_exception(
            context=ctx or self.context,
            owner_decision=decision or self.decision,
            candidate_event=event or self.event,
            permit=permit or self.permit,
            authority=AUTHORITY,
            source_hashes=HASHES,
            fixture_root=root or self.fixture / "allocation",
            repo=ROOT,
            now_epoch=1000,
            process_identity=lambda pid: None,
            fixture_mode=True,
            inject=inject,
        )

    def test_owner_decision_is_exactly_scoped_and_current_registry_does_not_accept_it(self):
        verified = registry_candidate.verify_candidate_authorization(
            self.decision, AUTHORITY, evidence_hashes=HASHES
        )
        self.assertEqual(verified["scope"]["failed_phase"], "UNKNOWN_PHASE")
        self.assertEqual(self.event["accepted_registry_head_sha256"], registry_candidate.ACCEPTED_REGISTRY_HEAD_SHA256)
        bad = copy.deepcopy(self.decision)
        bad["scope"]["date"] = "2023-06-28"
        with self.assertRaisesRegex(registry_candidate.CandidateDecisionError, "SCOPE_MISMATCH|HASH_INVALID"):
            registry_candidate.verify_candidate_authorization(bad, AUTHORITY, evidence_hashes=HASHES)
        # The accepted v100 registry remains unchanged and explicitly rejects
        # the new decision type; this candidate is not production authority.
        with self.assertRaisesRegex(accepted_registry.RegistryError, "DECISION_TYPE_FORBIDDEN|DECISION_TYPE_NOT_SUPPORTED"):
            accepted_registry._validate_event_shape({
                "event_type": "OWNER_DECISION", "gate_id": registry_candidate.GATE,
                "decision_type": registry_candidate.DECISION_TYPE,
                "scope_class": "ADMINISTRATIVE_ONLY", "occurred_at_utc": "2026-10-25T00:00:00Z",
                "authority": {k: AUTHORITY.get(k) for k in (
                    "owner_identity", "stable_owner_identifier", "charter_sha256",
                    "adoption_file_sha256", "adoption_record_sha256")}}, AUTHORITY)

    def test_new_attempt_has_distinct_lineage_and_original_record_is_unchanged(self):
        before = copy.deepcopy(self.context["lease"]["dates"][recovery.DATE])
        record = self.allocate()
        body = record["exception"]
        new = body["exceptional_attempt"]
        self.assertNotEqual(new["attempt_id"], before["attempt_id"])
        self.assertEqual(new["parent_attempt_id"], before["attempt_id"])
        self.assertEqual(body["original_attempt"], {
            "attempt_id": recovery.FAILED_ATTEMPT_ID, "attempts": 1,
            "max_attempts": 1, "retry_dates": [], "state": "FAILED_BLOCKED"})
        self.assertEqual(body["legacy_execution_phase"], "UNKNOWN_PHASE")
        self.assertFalse(body["live_execution_authorized"])
        self.assertFalse(body["permit_issued"])
        self.assertEqual(self.context["lease"]["dates"][recovery.DATE], before)

    def test_final_permit_is_bound_to_exact_owner_event_attempt_prefix_and_allocation_receipt(self):
        allocation = self.allocate()
        final_permit = copy.deepcopy(self.permit)
        final_permit["exception_allocation_sha256"] = allocation["sha256"]
        recovery.verify_candidate_permit(final_permit, now_epoch=int(time.time()),
            expected_sources=HASHES, expected_owner_decision_sha256=self.decision["record_sha256"],
            expected_registry_event_sha256=self.event["record_sha256"],
            expected_exception_attempt_id=allocation["exception"]["exceptional_attempt"]["attempt_id"],
            allocation_record=allocation)
        for key, value in (("owner_decision_sha256", "0" * 64),
                           ("registry_event_sha256", "1" * 64),
                           ("exception_attempt_id", "2" * 32),
                           ("accepted_prefix_sha256", "3" * 64),
                           ("exception_allocation_sha256", "4" * 64)):
            bad = copy.deepcopy(final_permit); bad[key] = value
            with self.assertRaisesRegex(recovery.ExceptionBlocked,
                    "EXCEPTION_PERMIT_IDENTITY_BINDING_INVALID|EXCEPTION_PERMIT_ALLOCATION_BINDING_INVALID"):
                recovery.verify_candidate_permit(bad, now_epoch=int(time.time()),
                    expected_sources=HASHES, allocation_record=allocation)

    def test_allocation_is_idempotent_and_interrupted_write_recovers_exactly(self):
        fault_root = self.fixture / "interrupted"
        def interrupt(stage):
            if stage == "after_pending_fsync":
                raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.allocate(root=fault_root, inject=interrupt)
        pending = list(fault_root.glob("*.pending")) + list(fault_root.glob(".*.pending"))
        self.assertTrue(pending)
        first = self.allocate(root=fault_root)
        second = self.allocate(root=fault_root)
        self.assertEqual(first, second)
        self.assertTrue((fault_root / "exceptional_attempt_v100.json").is_file())

    def test_original_failure_stop_registration_and_unknown_phase_are_mandatory(self):
        for mutate, expected in [
            (lambda c: c.update(legacy_phase="RECONSTRUCTION_NOT_ENTERED"), "LEGACY_PHASE_RECLASSIFICATION_FORBIDDEN"),
            (lambda c: c.update(stop_sha256="0" * 64), "STOP_EVIDENCE_CHANGED"),
            (lambda c: c["lease"]["dates"][recovery.DATE].update(attempts=2), "ORIGINAL_ATTEMPT_CHANGED"),
            (lambda c: c["lease"]["permit"].update(retry_dates=[recovery.DATE]), "ORIGINAL_ATTEMPT_POLICY_CHANGED"),
            (lambda c: c.update(june27_outputs_present=True), "JUNE27_CONFLICTING_OUTPUTS"),
            (lambda c: c.update(failure_class="PermissionError"), "FAILURE_CLASS_UNSUPPORTED"),
            (lambda c: c["lease"]["workers"].append({"pid": 81003, "start": 303}), "WORKER_REGISTRATION_EVIDENCE_CHANGED"),
        ]:
            changed = copy.deepcopy(self.context); mutate(changed)
            with self.assertRaisesRegex(recovery.ExceptionBlocked, expected):
                self.allocate(ctx=changed)
        active = copy.deepcopy(self.context)
        with self.assertRaisesRegex(recovery.ExceptionBlocked, "WORKER_STILL_OWNED"):
            recovery.validate_legacy_context(active,
                process_identity=lambda pid: {"pid": pid, "start": 202} if pid == 81002 else None,
                expected_hashes=HASHES)
        # A reused PID with a different start identity is not the historical
        # registered process and must not be mistaken for its live owner.
        recovery.validate_legacy_context(copy.deepcopy(self.context),
            process_identity=lambda pid: {"pid": pid, "start": 999} if pid in (81001, 81002) else None,
            expected_hashes=HASHES)
        with self.assertRaisesRegex(recovery.ExceptionBlocked, "CONTROLLER_STILL_OWNED"):
            recovery.validate_legacy_context(copy.deepcopy(self.context),
                process_identity=lambda pid: {"pid": pid, "start": 101} if pid == 81001 else None,
                expected_hashes=HASHES)

    def test_wrong_owner_hash_decision_event_and_permit_are_rejected(self):
        bad_owner = copy.deepcopy(self.decision); bad_owner["owner"]["full_identity"] = "other"
        with self.assertRaisesRegex(registry_candidate.CandidateDecisionError, "HASH_INVALID|OWNER_IDENTITY_MISMATCH"):
            self.allocate(decision=bad_owner)
        bad_event = copy.deepcopy(self.event); bad_event["decision_type"] = "SOURCE_QUALIFICATION"
        with self.assertRaisesRegex(recovery.ExceptionBlocked, "DECISION_EVENT_INVALID"):
            self.allocate(event=bad_event)
        for changes, reason in [
            ({"expires_epoch": 1000}, "EXCEPTION_PERMIT_EXPIRED"),
            ({"retry_dates": [recovery.DATE]}, "EXCEPTION_PERMIT_RETRY_POLICY_INVALID"),
            ({"dates": ["2023-06-27"]}, "EXCEPTION_PERMIT_SCOPE_INVALID"),
            ({"parent_plan_sha256": "0" * 64}, "EXCEPTION_PERMIT_BINDING_INVALID"),
        ]:
            permit = valid_permit(self.decision, self.event); permit.update(changes)
            with self.assertRaisesRegex(recovery.ExceptionBlocked, reason):
                self.allocate(permit=permit)

    def test_capacity_floor_and_source_binding_gates_fail_closed(self):
        changed = copy.deepcopy(self.context); changed["capacity_available_bytes"] = 74
        with self.assertRaisesRegex(recovery.ExceptionBlocked, "CAPACITY_OR_STORAGE_FLOOR_DENIED"):
            self.allocate(ctx=changed)
        changed = copy.deepcopy(self.context); changed["source_binding_count"] = 72
        with self.assertRaisesRegex(recovery.ExceptionBlocked, "SOURCE_BINDINGS_CHANGED"):
            self.allocate(ctx=changed)

    def test_prefix_import_copies_only_accepted_dates_and_is_idempotent(self):
        entries = []
        for date in recovery.ACCEPTED_PREFIX:
            bundle = self.temp / "source" / date
            bundle.mkdir(parents=True)
            receipt = bundle / "acceptance_receipt.json"
            receipt.write_bytes(("accepted:" + date).encode())
            expected = hashlib.sha256(receipt.read_bytes()).hexdigest()
            inventory = recovery.bundle_inventory(bundle)
            entries.append({"date": date, "state": "COMPLETE_ACCEPTED",
                            "attempt_id": "accepted-" + date, "receipt_sha256": expected,
                            "bundle_path": str(bundle), "bundle_inventory_sha256": recovery.digest(inventory)})
        expected = {e["date"]: e["receipt_sha256"] for e in entries}
        target = self.fixture / "new-run" / "owned"
        result = recovery.import_accepted_prefix_fixture(
            entries, new_owned_root=target, fixture_root=self.fixture,
            expected_receipts=expected, fixture_mode=True)
        self.assertEqual(result["checkpoint_generation"], 3)
        self.assertFalse(result["reconstruction_executed"])
        self.assertFalse(result["controller_accepted"])
        self.assertEqual(recovery.import_accepted_prefix_fixture(
            entries, new_owned_root=target, fixture_root=self.fixture,
            expected_receipts=expected, fixture_mode=True), result | {"reused_existing_import": True})
        self.assertFalse((target / "accepted" / recovery.DATE).exists())
        manifest = json.loads((target / "prefix_reference_manifest_v100.json").read_bytes())
        self.assertFalse(manifest["controller_accepted"])
        self.assertFalse((target / "recovery_ledger_v100.json").exists())

    def test_prefix_import_interrupted_after_rename_is_reused(self):
        entries = []
        for date in recovery.ACCEPTED_PREFIX:
            bundle = self.temp / ("bundle-" + date)
            bundle.mkdir()
            receipt = bundle / "acceptance_receipt.json"
            receipt.write_bytes(("receipt:" + date).encode())
            entries.append({"date": date, "state": "COMPLETE_ACCEPTED", "attempt_id": "a-" + date,
                            "receipt_sha256": hashlib.sha256(receipt.read_bytes()).hexdigest(),
                            "bundle_path": str(bundle),
                            "bundle_inventory_sha256": recovery.digest(recovery.bundle_inventory(bundle))})
        expected = {entry["date"]: entry["receipt_sha256"] for entry in entries}
        target = self.fixture / "interrupted-prefix"
        def interrupt(stage):
            if stage == "after_atomic_rename":
                raise RuntimeError("post-rename interruption")
        with self.assertRaisesRegex(RuntimeError, "post-rename interruption"):
            recovery.import_accepted_prefix_fixture(entries, new_owned_root=target,
                fixture_root=self.fixture, expected_receipts=expected, fixture_mode=True, inject=interrupt)
        reused = recovery.import_accepted_prefix_fixture(entries, new_owned_root=target,
            fixture_root=self.fixture, expected_receipts=expected, fixture_mode=True)
        self.assertTrue(reused["reused_existing_import"])
        self.assertFalse(reused["controller_accepted"])

    def test_prefix_reference_handles_443_entry_fixture_without_claiming_acceptance(self):
        entries = []
        expected = {}
        start = datetime.date(2021, 1, 1)
        for index in range(443):
            date = (start + datetime.timedelta(days=index)).isoformat()
            bundle = self.temp / ("prefix-" + str(index))
            bundle.mkdir()
            receipt = bundle / "acceptance_receipt.json"
            receipt.write_bytes(("fixture-receipt:" + date).encode())
            receipt_hash = hashlib.sha256(receipt.read_bytes()).hexdigest()
            expected[date] = receipt_hash
            entries.append({"date": date, "state": "COMPLETE_ACCEPTED", "attempt_id": "a-" + str(index),
                            "receipt_sha256": receipt_hash, "bundle_path": str(bundle),
                            "checkpoint_generation": 3,
                            "bundle_inventory_sha256": recovery.digest(recovery.bundle_inventory(bundle))})
        result = recovery.import_accepted_prefix_fixture(
            entries, new_owned_root=self.fixture / "prefix443", fixture_root=self.fixture,
            expected_receipts=expected, fixture_mode=True)
        self.assertEqual(len(result["dates"]), 443)
        self.assertFalse(result["controller_accepted"])

    def test_live_accepted_prefix_has_443_physical_receipt_accounting_checkpoint_bindings(self):
        proof = recovery.verify_accepted_prefix_live(
            repo_root=ROOT,
            parent_manifest_path=ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
            storage_state_path=ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
            checkpoint_root=ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536",
        )
        self.assertEqual(proof["accepted_date_count"], 443)
        self.assertEqual(len(proof["entries"]), 443)
        self.assertEqual(len({entry["date"] for entry in proof["entries"]}), 443)
        self.assertEqual(proof["source_binding_count"], 73)
        self.assertEqual(proof["source_bindings_sha256"], recovery.SOURCE_BINDINGS_SHA256)
        self.assertEqual(proof["accepted_dates"][-1], "2023-06-26")
        self.assertEqual(proof["entries"][-1]["receipt_sha256"],
                         recovery.ACCEPTED_RECEIPTS["2023-06-26"])
        self.assertFalse(proof["outputs_copied"])
        self.assertFalse(proof["reconstruction_executed"])
        self.assertFalse(proof["new_lease_checkpoint_created"])
        self.assertFalse(proof["controller_accepted"])

    def test_live_accepted_prefix_reference_import_is_atomic_idempotent_and_non_authoritative(self):
        proof = recovery.verify_accepted_prefix_live(
            repo_root=ROOT,
            parent_manifest_path=ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
            storage_state_path=ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
            checkpoint_root=ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536",
        )
        target = self.fixture / "successor-lineage"

        def interrupt(stage):
            if stage == "after_pending_fsync":
                raise RuntimeError("fixture interruption")

        with self.assertRaisesRegex(RuntimeError, "fixture interruption"):
            recovery.import_accepted_prefix_references_fixture(
                proof, repo_root=ROOT,
                parent_manifest_path=ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
                storage_state_path=ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
                checkpoint_root=ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536",
                new_lineage_root=target, fixture_root=self.fixture,
                fixture_mode=True, inject=interrupt)
        first = recovery.import_accepted_prefix_references_fixture(
            proof, repo_root=ROOT,
            parent_manifest_path=ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
            storage_state_path=ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
            checkpoint_root=ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536",
            new_lineage_root=target, fixture_root=self.fixture, fixture_mode=True)
        second = recovery.import_accepted_prefix_references_fixture(
            proof, repo_root=ROOT,
            parent_manifest_path=ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
            storage_state_path=ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
            checkpoint_root=ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536",
            new_lineage_root=target, fixture_root=self.fixture, fixture_mode=True)
        self.assertEqual(first["reference_import"]["accepted_date_count"], 443)
        self.assertEqual(first["reference_import"]["accepted_dates"][-1], "2023-06-26")
        self.assertFalse(first["reference_import"]["stage_outputs_copied"])
        self.assertFalse(first["reference_import"]["new_lease_checkpoint_created"])
        self.assertFalse(first["reference_import"]["new_lease_accounting_created"])
        self.assertFalse(first["reference_import"]["controller_accepted"])
        self.assertTrue(second["reused_existing_import"])
        self.assertTrue((target / "accepted_prefix_reference_import_v100.json").is_file())

    def test_prefix_import_rejects_wrong_receipt_and_incomplete_bundle(self):
        entry = {"date": recovery.ACCEPTED_PREFIX[0], "state": "COMPLETE_ACCEPTED",
                 "attempt_id": "accepted", "receipt_sha256": "0" * 64,
                 "bundle_path": str(self.temp), "bundle_inventory_sha256": "0" * 64}
        with self.assertRaisesRegex(recovery.ExceptionBlocked, "PREFIX_ORDER_OR_DATE_MISMATCH"):
            recovery.import_accepted_prefix_fixture([entry], new_owned_root=self.fixture / "new",
                fixture_root=self.fixture, fixture_mode=True)

    def test_registry_candidate_is_idempotent_and_rejects_corruption(self):
        reused = registry_candidate.append_fixture_decision(
            self.registry_root, self.decision, repo=ROOT, evidence_hashes=HASHES)
        self.assertEqual(reused, self.event)
        damaged = copy.deepcopy(self.decision)
        damaged["record_sha256"] = "0" * 64
        with self.assertRaisesRegex(registry_candidate.CandidateDecisionError, "HASH_INVALID"):
            registry_candidate.verify_candidate_authorization(damaged, AUTHORITY, evidence_hashes=HASHES)

    def test_windows_venv_import_and_process_identity(self):
        code = (
            "import os,sys,zstandard;sys.path.insert(0,'src');"
            "from signalforge.runtime.storage_governance_v100 import process_identity;"
            "i=process_identity();assert i and i['pid']==os.getpid();"
            "assert '.venv' in sys.executable.lower();print('OK',sys.executable,i['pid'],i['start'])"
        )
        result = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
