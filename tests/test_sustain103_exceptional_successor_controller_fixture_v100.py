"""Isolated Windows main -> original v103 controller -> worker CLI rehearsal.

The controller, fresh_worker subprocess launcher, worker() CLI, attach_worker,
native storage archive/promotion, checkpoint, accounting, and scratch release
are original methods. Synthetic production bytes and the exceptional-attempt
identity mapping are explicit fixture adapters only.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
import zstandard

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

from signalforge.runtime.storage_governance_v100 import GIB, canonical, digest, sha
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance, MODE
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base
from tools.workflow.historical_replay import production_storage_governed_recovery_lifecycle_v100 as production_life
from tools.workflow.historical_replay import production_date_owned_scratch_release_v100 as scratch_life
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception
from tools.workflow.historical_replay import sustain103_exceptional_successor_fixture_v100 as successor
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
_exception_spec = importlib.util.spec_from_file_location(
    "exception_candidate_fixture_tests",
    ROOT / "tests" / "test_sustain103_june27_exceptional_attempt_candidate_v100.py")
exception_tests = importlib.util.module_from_spec(_exception_spec)
_exception_spec.loader.exec_module(exception_tests)


WRAPPER_SOURCE = r'''import os, sys
from pathlib import Path
ROOT=Path(os.environ['SF_REPO_ROOT']).resolve()
sys.path[:0]=[str(ROOT),str(ROOT/'src'),str(ROOT/'tests')]
from sustain103_exceptional_successor_worker_fixture_v100 import install_worker_fixture
batch=install_worker_fixture(Path(__file__),out=Path(os.environ['SF_FIXTURE_OUT']))
raise SystemExit(batch.main())
'''


def _write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _load(path: Path):
    envelope = json.loads(path.read_text(encoding="utf-8-sig"))
    assert envelope["sha256"] == digest(envelope["manifest"])
    return envelope["manifest"]


class Rehearsal:
    def setup(self):
        assert Path(sys.executable).resolve() == PYTHON.resolve()
        # Keep native Windows paths short; storage identities are still unique.
        self.root = ROOT / ".isolated" / ("s-e2e-" + uuid.uuid4().hex[:8])
        self.root.mkdir(parents=True)
        self.wrapper = self.root / "v103_fixture_controller.py"
        _write(self.wrapper, WRAPPER_SOURCE.encode("ascii"))
        self.state = self.root / "state"
        self.out = self.root / "controller_out"
        self.identity_dir = self.root / "worker_identities"
        self.identity_dir.mkdir()
        # Fixture authorization is built through the existing exceptional
        # candidate mechanism and never appended to the accepted registry.
        auth = exception_tests.ExceptionalAttemptCandidateTests()
        auth.setUp()
        self.allocation = auth.allocate(root=auth.fixture / "integration_allocation")
        self.exception_body = self.allocation["exception"]
        self.prefix_root = self.root / "lineage" / "prefix"
        imported = successor.consume_verified_prefix_fixture(
            repo_root=ROOT, fixture_root=self.root, successor_root=self.prefix_root)
        self.prefix_import = imported["prefix_reference"]
        self.prefix_validation = successor.validate_exception_lineage_fixture(
            allocation=self.allocation, prefix_reference=imported)
        self.owner_fixture = auth
        proof = json.loads((ROOT / successor.PROOF_RELATIVE).read_text(encoding="utf-8-sig"))
        accepted_last = next(row for row in proof["entries"] if row["date"] == "2023-06-26")
        protected = {
            "parent": ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
            "batch": ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/sustain103_0056/batch_manifest.json",
            "admission": ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
            "checkpoint": ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0056/recovery_ledger_v100.json",
            "stop": ROOT / "artifacts/storage_governance/3638523009/stop_2b50fecb_1457c367.json",
            "june26_receipt": Path(accepted_last["receipt_path"]),
        }
        self.protected_live_hashes = {name: sha(path) for name, path in protected.items()}
        Native = ProductionVolumeGovernance
        self.g = Native(self.state, fixture_mode=True, free_provider=lambda: 200 * GIB)
        self.inventory = self.root / "batch_inventory.json"
        inventory = {"manifest_sha256": base.MANIFEST_SHA, "execution_mode": MODE,
                     "protected_hashes": {"candidate_scope": digest({"source_bindings": 73,
                         "source_binding_sha256": exception.SOURCE_BINDINGS_SHA256})}}
        _write(self.inventory, canonical(inventory) + b"\n")
        self.inventory_ref = {"path": str(self.inventory), "sha256": sha(self.inventory)}

    def _plan(self, *, batch_id, dates, run_id, lineage):
        output = self.out / "batches" / batch_id / "batch_manifest.json"
        output.parent.mkdir(parents=True)
        binding = {date: {"producer_configuration_group": "fixture-successor"} for date in dates}
        permit = {
            "run_id": run_id, "scope": "BOUNDED_BATCH", "dates": dates,
            "manifest_sha256": base.MANIFEST_SHA, "call_inputs_sha256": base.CALLS_SHA,
            "binding_sha256": digest(binding), "policy_sha256": self.g.policy.sha256,
            "retained_cap": batch.RETAINED_CAP,
            "date_caps": {date: batch.DATE_CAP for date in dates},
            "phase_caps": dict(batch.PHASE_CAPS), "max_attempts": 1, "retry_dates": [],
            "expires_epoch": time.time() + 3600, "known_writers": True,
            "controller_sha256": sha(self.wrapper), "execution_mode": MODE, "extent_bytes": 4 * 1024**2,
            "determinism_qualification_sha256": production_life.QUALIFICATION_SHA,
            "extent_writer_sha256": sha(ROOT / "src/signalforge/runtime/storage_governed_extent_writer_v100.py"),
            "production_lifecycle_sha256": sha(ROOT / "tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py"),
            "scratch_release_adapter_sha256": sha(ROOT / "tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py"),
            "batch_inventory": self.inventory_ref,
            "lineage_kind": lineage["kind"],
            "parent_plan_sha256": exception.PARENT_PLAN_SHA256,
            "source_binding_count": 73,
            "source_bindings_sha256": exception.SOURCE_BINDINGS_SHA256,
            "prefix_reference_sha256": sha(self.prefix_root / "accepted_prefix_reference_v100.json"),
            "exception_allocation_sha256": self.allocation["sha256"] if lineage["kind"] == "JUNE27_EXCEPTION_FIXTURE" else None,
            "exception_attempt_id": self.exception_body["exceptional_attempt"]["attempt_id"] if lineage["kind"] == "JUNE27_EXCEPTION_FIXTURE" else None,
            "predecessor_checkpoint_sha256": lineage.get("predecessor_checkpoint_sha256"),
        }
        if lineage["kind"] == "JUNE27_EXCEPTION_FIXTURE":
            # Freeze the same exception/run/decision scope committed by the
            # allocation receipt, then bind the final permit back to that
            # receipt without creating a digest cycle.
            permit.update(self.allocation["exception"]["permit_binding"])
            permit["exception_allocation_sha256"] = self.allocation["sha256"]
            exception.verify_candidate_permit(permit, now_epoch=int(time.time()),
                expected_sources=exception_tests.HASHES, allocation_record=self.allocation)
        # Expiry and capacity are exercised by the original storage admission.
        permit["permit_sha256"] = digest(permit)
        plan = {"batch_id": batch_id, "dates": dates, "limit": len(dates), "permit": permit,
                "permit_sha256": digest(permit), "owned_root": str(self.root / "owned" / batch_id),
                "source_pins": {}, "predecessor_package_sha256": "0" * 64,
                "whole_history_authorized": False}
        manifest = {"plan": plan, "plan_sha256": digest(plan), "phase": "PREFLIGHT_READY",
                    "selected_dates": dates, "blockers": [], "completed": {}, "lease": None,
                    "active_date": None, "recovery_executed": False, "whole_history_authorized": False}
        _write(output, canonical({"manifest": manifest, "sha256": digest(manifest)}) + b"\n")
        return output, manifest, plan

    def _run(self, *, batch_id, dates, run_id, lineage, exceptional=False):
        path, manifest, plan = self._plan(batch_id=batch_id, dates=dates, run_id=run_id, lineage=lineage)
        env = os.environ.copy()
        env.update({"SF_REPO_ROOT": str(ROOT), "SF_FIXTURE_STATE": str(self.state), "SF_FIXTURE_OUT": str(self.out),
                    "SF_FIXTURE_IDENTITY_DIR": str(self.identity_dir)})
        if exceptional:
            env["SF_EXCEPTIONAL_ATTEMPT_ID"] = self.exception_body["exceptional_attempt"]["attempt_id"]
            env["SF_EXCEPTIONAL_PARENT_ATTEMPT"] = exception.FAILED_ATTEMPT_ID
        cmd = [str(PYTHON), "-B", str(self.wrapper), "--execute", "--batch", str(path),
               "--plan-sha256", digest(plan)]
        proc = subprocess.run(cmd, cwd=ROOT, env=env, text=True, encoding="utf-8",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        return proc, path, manifest, plan


def test_real_v103_controller_worker_publication_and_batch_boundary():
    case = Rehearsal(); case.setup()
    dates = list(exception.REMAINING_BATCH_DATES)
    first, path, manifest, plan = case._run(batch_id="b56_fixture", dates=dates,
        run_id="exceptional-successor-0056-fixture", lineage={"kind": "JUNE27_EXCEPTION_FIXTURE"}, exceptional=True)
    assert first.returncode == 0, first.stdout[-5000:]
    completed = _load(path)
    assert completed["phase"] == "COMPLETE" and sorted(completed["completed"]) == dates
    lease_id = completed["lease"]
    state = case.g.snapshot()
    lease = state["leases"][lease_id]
    assert lease["status"] == "CLOSED" and lease["permit"]["dates"] == dates
    assert set(lease["accounting"]) == set(dates) and all(
        row["state"] == "COMPLETE_ACCEPTED" for row in lease["dates"].values())
    exceptional_row = lease["dates"]["2023-06-27"]
    assert exceptional_row["attempts"] == 1
    assert exceptional_row["attempt_id"] == case.exception_body["exceptional_attempt"]["attempt_id"]
    assert exceptional_row["exceptional_lineage"] == {"sequence": 1,
        "parent_attempt_id": exception.FAILED_ATTEMPT_ID,
        "kind": "OWNER_AUTHORIZED_EXCEPTION_FIXTURE_ONLY"}
    ledger_path = Path(lease["owned_root"]) / "recovery_ledger_v100.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["generation"] == 5 and set(ledger["dates"]) == set(dates)
    assert not (Path(lease["owned_root"]) / "prefix_reference").exists()
    prefix = json.loads((case.prefix_root / "accepted_prefix_reference_v100.json").read_text())
    assert prefix["prefix_reference"]["accepted_date_count"] == 443
    assert prefix["prefix_reference"]["successor_lease_owns_prefix"] is False
    assert prefix["prefix_reference"]["payloads_rehashed"] is False
    assert set(lease["accounting"]).isdisjoint(prefix["prefix_reference"]["accepted_dates"])
    # Every date was launched by fresh_worker() as a separate .venv child,
    # registered by actual attach_worker(), and imported zstandard there.
    # fresh_worker consumes the metric line internally; child identity is
    # persisted in each accepted fixture receipt and proves the subprocess.
    assert first.stdout == ""
    for date in dates:
        row = lease["dates"][date]
        receipt_path = Path(ledger["dates"][date]["bundle"]) / "acceptance_receipt.json"
        receipt = json.loads(receipt_path.read_text())
        worker_record = receipt["artifacts"]["worker/worker_result_production_v100.json"]
        archive = receipt_path.parent / worker_record["physical_archive"]
        with archive.open("rb") as stream:
            with zstandard.ZstdDecompressor().stream_reader(stream) as decoded:
                data = decoded.read()
        worker = json.loads(data)
        assert worker["decision_date"] == date and worker["worker_process_identity"]["pid"] != os.getpid()
        assert worker["worker_process_identity"] == worker["registered_worker_identity"]
        assert worker["controller_process_identity"] == lease["owner"]
        launcher = json.loads((case.identity_dir / (date + ".json")).read_text())
        assert launcher["launcher_process_identity"] == launcher["lease_controller_identity"] == worker["controller_process_identity"]
        assert worker["worker_parent_process_identity"]["pid"] != worker["worker_process_identity"]["pid"]
        assert Path(worker["python_executable"]).resolve() == PYTHON.resolve()
        assert worker["zstandard_version"] == zstandard.__version__
        assert Path(worker["zstandard_module"]).resolve().is_relative_to((ROOT / ".venv").resolve())
        assert Path(receipt_path.parent).is_relative_to(Path(lease["owned_root"]) / "accepted" / date)

    # Resume after a complete run is idempotent: no new attempts, workers,
    # publications, receipt hashes, accounting, or checkpoint generation.
    before = case.g.snapshot()
    second = subprocess.run([str(PYTHON), "-B", str(case.wrapper), "--execute", "--resume", "--batch", str(path),
                            "--plan-sha256", digest(plan)], cwd=ROOT,
        env={**os.environ, "SF_REPO_ROOT": str(ROOT), "SF_FIXTURE_STATE": str(case.state),
             "SF_FIXTURE_OUT": str(case.out), "SF_FIXTURE_IDENTITY_DIR": str(case.identity_dir)},
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    assert second.returncode == 0, second.stdout[-4000:]
    after = case.g.snapshot()
    assert before == after

    # Batch 0057 returns to the original v103 bounded permit/controller path,
    # with a new lease and permit and a separate reference to batch 0056's head.
    next_date = "2023-07-05"
    previous_head = sha(ledger_path)
    second_proc, next_path, _, next_plan = case._run(batch_id="b57_fixture",
        dates=[next_date], run_id="standard-successor-0057-fixture",
        lineage={"kind": "STANDARD_V103_PERMIT", "predecessor_checkpoint_sha256": previous_head})
    assert second_proc.returncode == 0, second_proc.stdout[-5000:]
    next_manifest = _load(next_path)
    next_lease_id = next_manifest["lease"]
    assert next_lease_id != lease_id
    next_lease = case.g.snapshot()["leases"][next_lease_id]
    assert next_lease["permit"]["dates"] == [next_date] and next_lease["status"] == "CLOSED"
    assert next_lease["permit"]["lineage_kind"] == "STANDARD_V103_PERMIT"
    assert next_lease["permit"]["prefix_reference_sha256"] == plan["permit"]["prefix_reference_sha256"]
    assert next_lease["accounting"][next_date]["receipt_sha256"] == next_manifest["completed"][next_date]["receipt_sha256"]
    state_after_boundary = case.g.snapshot()
    lineage_path = case.root / "lineage" / "successor_lineage_index_v100.json"
    lineage_args = {"prefix_reference_path": case.prefix_root / "accepted_prefix_reference_v100.json",
        "fixture_root": case.root, "destination": lineage_path,
        "batches": [
            {"lease": lease, "state": state_after_boundary,
             "manifest_path": path, "ledger_path": ledger_path},
            {"lease": next_lease, "state": state_after_boundary,
             "manifest_path": next_path,
             "ledger_path": Path(next_lease["owned_root"]) / "recovery_ledger_v100.json"},
        ]}
    lineage = successor.build_successor_lineage_index_fixture(**lineage_args)
    assert lineage["lineage_index"]["accepted_prefix_count"] == 443
    assert lineage["lineage_index"]["successor_dates"] == sorted(dates + [next_date])
    assert lineage["lineage_index"]["prefix_lease_ownership_transferred"] is False
    assert successor.build_successor_lineage_index_fixture(**lineage_args)["reused"] is True
    current_hashes = {
        "parent": ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json",
        "batch": ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/sustain103_0056/batch_manifest.json",
        "admission": ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json",
        "checkpoint": ROOT / "artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0056/recovery_ledger_v100.json",
        "stop": ROOT / "artifacts/storage_governance/3638523009/stop_2b50fecb_1457c367.json",
        "june26_receipt": Path(json.loads((ROOT / successor.PROOF_RELATIVE).read_text(encoding="utf-8-sig"))["entries"][-1]["receipt_path"]),
    }
    assert {name: sha(path) for name, path in current_hashes.items()} == case.protected_live_hashes


def test_prefix_reference_interruption_reuse_and_corruption_fail_closed():
    case = Rehearsal(); case.setup()
    interrupted = case.root / "lineage" / "interrupted-prefix"
    def stop(stage):
        if stage == "after_pending_fsync":
            raise RuntimeError("fixture interruption")
    with pytest.raises(RuntimeError, match="fixture interruption"):
        successor.consume_verified_prefix_fixture(repo_root=ROOT, fixture_root=case.root,
            successor_root=interrupted, inject=stop)
    resumed = successor.consume_verified_prefix_fixture(repo_root=ROOT, fixture_root=case.root,
        successor_root=interrupted)
    reused = successor.consume_verified_prefix_fixture(repo_root=ROOT, fixture_root=case.root,
        successor_root=interrupted)
    assert resumed["prefix_reference"]["accepted_date_count"] == 443
    assert reused["reused"] is True
    bad = case.root / "lineage" / "corrupt-prefix"
    bad.mkdir(parents=True)
    # Corrupt proof bytes are rejected before any controller or lease admission.
    changed_proof = case.root / "bad_proof.json"
    changed_proof.write_bytes(b"{}")
    original_relative = successor.PROOF_RELATIVE
    successor.PROOF_RELATIVE = Path("bad_proof.json")
    try:
        with pytest.raises(successor.SuccessorFixtureBlocked, match="PREFIX_PROOF_PHYSICAL_HASH_CHANGED"):
            successor.consume_verified_prefix_fixture(repo_root=case.root, fixture_root=case.root,
                successor_root=bad)
    finally:
        successor.PROOF_RELATIVE = original_relative


def test_fixture_authorization_rejects_invalid_lineage_and_original_attempt_is_not_rewritten():
    case = Rehearsal(); case.setup()
    # The committed fixture reference is independently read and validated.
    imported = json.loads((case.prefix_root / "accepted_prefix_reference_v100.json").read_text())
    assert successor.validate_exception_lineage_fixture(allocation=case.allocation,
        prefix_reference=imported)["fixture_only"] is True
    bad = json.loads(json.dumps(case.allocation))
    bad["exception"]["original_attempt"]["attempts"] = 2
    with pytest.raises(successor.SuccessorFixtureBlocked, match="EXCEPTION_ALLOCATION_HASH_INVALID"):
        successor.validate_exception_lineage_fixture(allocation=bad, prefix_reference=imported)
    assert case.exception_body["original_attempt"] == {"attempt_id": exception.FAILED_ATTEMPT_ID,
        "attempts": 1, "max_attempts": 1, "retry_dates": [], "state": "FAILED_BLOCKED"}


def test_invalid_permit_source_and_capacity_fail_before_controller_launch():
    # Existing candidate validator is exercised against exact exceptional scope.
    for mutate, reason in (
        (lambda p: p.update(expires_epoch=0), "EXCEPTION_PERMIT_EXPIRED"),
        (lambda p: p.update(source_sha256={"wrong": "0" * 64}), "EXCEPTION_PERMIT_BINDING_INVALID"),
        (lambda p: p.update(dates=["2023-06-28"]), "EXCEPTION_PERMIT_SCOPE_INVALID"),
    ):
        permit = {"scope": "BOUNDED_BATCH", "dates": list(exception.REMAINING_BATCH_DATES),
                  "max_attempts": 1, "retry_dates": [], "expires_epoch": int(time.time()) + 60,
                  "parent_plan_sha256": exception.PARENT_PLAN_SHA256,
                  "source_sha256": exception_tests.HASHES,
                  "exception_decision_type": exception_tests.registry_candidate.DECISION_TYPE}
        mutate(permit)
        with pytest.raises(exception.ExceptionBlocked, match=reason):
            exception.verify_candidate_permit(permit, now_epoch=int(time.time()),
                expected_sources=exception_tests.HASHES)
