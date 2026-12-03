from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

from tools.workflow.governance import signalforge_exception_decision_extension_candidate_v102 as extension
from tools.workflow.historical_replay import sustain103_exceptional_successor_production_candidate_v103 as candidate
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from signalforge.runtime.storage_governance_v100 import GIB, canonical

import test_sustain103_june27_exceptional_attempt_candidate_v100 as allocation_tests
import test_sustain103_exceptional_successor_controller_fixture_v100 as controller_tests


def _fixture_dir(label: str) -> Path:
    path = ROOT / ".isolated" / ("exceptional-v103-" + label + "-" + uuid.uuid4().hex)
    path.mkdir(parents=True)
    return path


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _write_json(path: Path, value: dict) -> None:
    _write(path, canonical(value) + b"\n")


def _candidate_event(auth: allocation_tests.ExceptionalAttemptCandidateTests, root: Path):
    return extension.append_fixture_decision(
        root, auth.decision, repo=ROOT, evidence_hashes=allocation_tests.HASHES
    )


def _rebind_case_to_v102_registry(case: controller_tests.Rehearsal, root: Path) -> None:
    auth = case.owner_fixture
    event = _candidate_event(auth, root)
    permit = allocation_tests.valid_permit(auth.decision, event)
    allocation = auth.allocate(event=event, permit=permit, root=root / "allocation")
    auth.event = event
    auth.permit = permit
    case.allocation = allocation
    case.exception_body = allocation["exception"]


def test_candidate_registry_extension_is_hash_bound_concurrent_and_non_authoritative():
    before = candidate.registry_extension.verify_accepted_anchor(ROOT)
    auth = allocation_tests.ExceptionalAttemptCandidateTests()
    auth.setUp()
    root = auth.fixture / "parallel_extension"
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            events = list(pool.map(lambda _: _candidate_event(auth, root), range(4)))
        assert all(event == events[0] for event in events)
        verified = candidate.verify_candidate_registry_event(
            repo_root=ROOT, owner_decision=auth.decision, event=events[0],
            evidence_hashes=allocation_tests.HASHES,
        )
        assert verified["candidate_sequence"] == 19
        assert verified["accepted_registry_modified"] is False
        assert candidate.registry_extension.verify_accepted_anchor(ROOT) == before
        corrupt = dict(events[0]); corrupt["decision"] = "REJECT"
        with pytest.raises(candidate.SuccessorCandidateBlocked, match="CANDIDATE_EXCEPTION_EVENT_OR_ANCHOR_MISMATCH"):
            candidate.verify_candidate_registry_event(
                repo_root=ROOT, owner_decision=auth.decision, event=corrupt,
                evidence_hashes=allocation_tests.HASHES,
            )
        wrong_owner = json.loads(json.dumps(auth.decision))
        wrong_owner["owner"]["full_identity"] = "Not the System Owner"
        with pytest.raises(candidate.SuccessorCandidateBlocked, match="CANDIDATE_EXCEPTION_AUTHORIZATION_INVALID"):
            candidate.verify_candidate_registry_event(
                repo_root=ROOT, owner_decision=wrong_owner, event=events[0],
                evidence_hashes=allocation_tests.HASHES,
            )
    finally:
        auth.tearDown()


def test_candidate_registry_interruption_duplicate_and_corruption_recovery():
    auth = allocation_tests.ExceptionalAttemptCandidateTests()
    auth.setUp()
    try:
        root = auth.fixture / "interrupted_extension"
        def stop_after_fsync(stage):
            if stage == "after_pending_fsync":
                raise RuntimeError("candidate interruption")
        with pytest.raises(RuntimeError, match="candidate interruption"):
            extension.append_fixture_decision(
                root, auth.decision, repo=ROOT, evidence_hashes=allocation_tests.HASHES,
                inject=stop_after_fsync,
            )
        resumed = extension.append_fixture_decision(
            root, auth.decision, repo=ROOT, evidence_hashes=allocation_tests.HASHES,
        )
        duplicate = extension.append_fixture_decision(
            root, auth.decision, repo=ROOT, evidence_hashes=allocation_tests.HASHES,
        )
        assert resumed == duplicate
        assert (root / "exception_decision_00000019.json").is_file()

        corrupt_root = auth.fixture / "corrupt_extension"
        with pytest.raises(RuntimeError):
            extension.append_fixture_decision(
                corrupt_root, auth.decision, repo=ROOT, evidence_hashes=allocation_tests.HASHES,
                inject=stop_after_fsync,
            )
        pending = next(corrupt_root.glob("*.pending"))
        pending.write_bytes(b"corrupt")
        with pytest.raises(extension.CandidateDecisionError, match="INTERRUPTED_DECISION_WRITE_CORRUPT"):
            extension.append_fixture_decision(
                corrupt_root, auth.decision, repo=ROOT, evidence_hashes=allocation_tests.HASHES,
            )
        with pytest.raises(extension.v101.CandidateDecisionError, match="EXCEPTION_SOURCE_BINDING_MISMATCH"):
            extension.append_fixture_decision(
                auth.fixture / "wrong_sources", auth.decision, repo=ROOT,
                evidence_hashes={"failure_evidence": "0" * 64},
            )
    finally:
        auth.tearDown()


def test_exceptional_batch_validator_binds_prefix_permit_attempt_capacity_and_owner():
    case = controller_tests.Rehearsal(); case.setup()
    try:
        _rebind_case_to_v102_registry(case, case.root / "candidate_registry_v102")
        auth = case.owner_fixture
        reference_path = case.prefix_root / "accepted_prefix_reference_v100.json"
        event = auth.event
        allocation = case.allocation
        permit = dict(auth.permit)
        permit.update(allocation["exception"]["permit_binding"])
        permit["exception_allocation_sha256"] = allocation["sha256"]
        permit["exception_attempt_id"] = allocation["exception"]["exceptional_attempt"]["attempt_id"]
        permit["prefix_reference_sha256"] = hashlib.sha256(reference_path.read_bytes()).hexdigest()
        capacity = {"available_bytes": 120 * GIB, "hard_floor_bytes": 70 * GIB,
                    "reserve_bytes": 5 * GIB, "peak_reservation_bytes": 12 * GIB,
                    "required_free_bytes": 87 * GIB}
        result = candidate.validate_exceptional_batch(
            repo_root=ROOT, fixture_root=case.root,
            owner_decision=auth.decision, event=event, allocation=allocation,
            permit=permit, evidence_hashes=allocation_tests.HASHES,
            capacity=capacity, prefix_reference_path=reference_path,
            now_epoch=int(time.time()),
        )
        assert result["state"] == "ISOLATED_CANDIDATE_VALIDATED_NOT_ADMITTED"
        assert result["accepted_prefix_count"] == 443
        assert result["prefix_outputs_copied"] is False
        assert result["prefix_reconstructed"] is False
        assert result["original_attempt_count"] == result["original_max_attempts"] == 1
        assert result["original_retry_dates"] == []
        assert result["live_lease_created"] is result["live_permit_issued"] is False

        for update, reason in (
            (lambda p: p.update(dates=["2023-06-28"]), "EXCEPTIONAL_BATCH_PERMIT_BINDING_INVALID"),
            (lambda p: p.update(expires_epoch=1), "EXCEPTIONAL_BATCH_PERMIT_BINDING_INVALID"),
            (lambda p: p.update(source_sha256={"changed": "0" * 64}), "EXCEPTIONAL_BATCH_PERMIT_BINDING_INVALID"),
        ):
            bad = dict(permit); update(bad)
            with pytest.raises(candidate.SuccessorCandidateBlocked, match=reason):
                candidate.validate_exceptional_batch(
                    repo_root=ROOT, fixture_root=case.root,
                    owner_decision=auth.decision, event=event, allocation=allocation,
                    permit=bad, evidence_hashes=allocation_tests.HASHES,
                    capacity=capacity, prefix_reference_path=reference_path,
                    now_epoch=int(time.time()),
                )
        with pytest.raises(candidate.SuccessorCandidateBlocked, match="CAPACITY_OR_STORAGE_FLOOR_INSUFFICIENT"):
            candidate.validate_exceptional_batch(
                repo_root=ROOT, fixture_root=case.root,
                owner_decision=auth.decision, event=event, allocation=allocation,
                permit=permit, evidence_hashes=allocation_tests.HASHES,
                capacity={**capacity, "available_bytes": 80 * GIB},
                prefix_reference_path=reference_path, now_epoch=int(time.time()),
            )
    finally:
        case.owner_fixture.tearDown()


def test_batch_boundary_requires_new_standard_lease_and_permit():
    prior_permit = {"lineage_kind": "JUNE27_EXCEPTION_FIXTURE", "permit_id": "exception-fixture"}
    next_permit = {"lineage_kind": "STANDARD_V103_PERMIT", "permit_id": "standard-0057",
                   "scope": "BOUNDED_BATCH", "dates": ["2023-07-05"],
                   "expires_epoch": int(time.time()) + 600, "max_attempts": 1,
                   "retry_dates": [], "prefix_reference_sha256": "a" * 64,
                   "predecessor_checkpoint_sha256": "b" * 64}
    result = candidate.validate_standard_batch_transition(
        prior_lease_id="lease-0056", prior_permit=prior_permit,
        prior_checkpoint_sha256="b" * 64, next_lease_id="lease-0057",
        next_permit=next_permit, prefix_reference_sha256="a" * 64,
    )
    assert result["accepted"] is True
    assert result["exception_authority_carried_forward"] is False
    with pytest.raises(candidate.SuccessorCandidateBlocked, match="STANDARD_BATCH_BOUNDARY_BINDING_INVALID"):
        candidate.validate_standard_batch_transition(
            prior_lease_id="lease-0056", prior_permit=prior_permit,
            prior_checkpoint_sha256="b" * 64, next_lease_id="lease-0056",
            next_permit=next_permit, prefix_reference_sha256="a" * 64,
        )
    carried = {**next_permit, "exception_attempt_id": "should-not-cross"}
    with pytest.raises(candidate.SuccessorCandidateBlocked, match="STANDARD_BATCH_BOUNDARY_BINDING_INVALID"):
        candidate.validate_standard_batch_transition(
            prior_lease_id="lease-0056", prior_permit=prior_permit,
            prior_checkpoint_sha256="b" * 64, next_lease_id="lease-0057",
            next_permit=carried, prefix_reference_sha256="a" * 64,
        )


def test_live_authority_gate_requires_distinct_accepted_decisions_and_permit():
    with pytest.raises(candidate.SuccessorCandidateBlocked, match="SEPARATE_LIVE_AUTHORITY_REQUIRED"):
        candidate.validate_required_live_authorities(
            policy_acceptance=None, implementation_qualification=None,
            exception_decision=None, permit=None, continuation_authorization=None,
        )


def test_windows_subprocess_gate_wraps_actual_v103_controller_worker_and_boundary():
    case = controller_tests.Rehearsal(); case.setup()
    original_wrapper = case.wrapper
    try:
        _rebind_case_to_v102_registry(case, case.root / "candidate_registry_v102")
        evidence_dir = case.root / "candidate_authorization"
        owner_path = evidence_dir / "owner_decision.json"
        event_path = evidence_dir / "candidate_event.json"
        allocation_path = evidence_dir / "allocation.json"
        prefix_path = case.prefix_root / "accepted_prefix_reference_v100.json"
        _write_json(owner_path, case.owner_fixture.decision)
        _write_json(event_path, case.owner_fixture.event)
        _write_json(allocation_path, case.allocation)
        wrapper = case.root / "v103_candidate_gate_wrapper.py"
        code = f'''import json, os, sys
from pathlib import Path
ROOT=Path(os.environ["SF_REPO_ROOT"]).resolve()
sys.path[:0]=[str(ROOT),str(ROOT/"src"),str(ROOT/"tests")]
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from tools.workflow.historical_replay import sustain103_exceptional_successor_production_candidate_v103 as candidate
from tools.workflow.governance import signalforge_exception_decision_extension_candidate_v101 as extension
from sustain103_exceptional_successor_worker_fixture_v100 import install_worker_fixture
args=sys.argv[1:]
if "--worker" not in args:
    batch_path=Path(args[args.index("--batch")+1]).resolve()
    permit=batch.load_manifest(batch_path)["plan"]["permit"]
    kind=permit.get("lineage_kind")
    if kind == "JUNE27_EXCEPTION_FIXTURE":
        owner=Path(os.environ["SF_CANDIDATE_OWNER"]).resolve()
        event=Path(os.environ["SF_CANDIDATE_EVENT"]).resolve()
        allocation=Path(os.environ["SF_CANDIDATE_ALLOCATION"]).resolve()
        prefix=Path(os.environ["SF_CANDIDATE_PREFIX"]).resolve()
        hashes=json.loads(owner.read_text())["scope"]["source_sha256"]
        candidate.validate_fixture_controller_manifest(repo_root=ROOT, fixture_root=Path(os.environ["SF_FIXTURE_OUT"]).parent,
            manifest_path=batch_path, owner_decision_path=owner, event_path=event, allocation_path=allocation,
            prefix_reference_path=prefix, controller_path=Path(__file__), evidence_hashes=hashes)
batch=install_worker_fixture(Path(__file__),out=Path(os.environ["SF_FIXTURE_OUT"]))
raise SystemExit(batch.main())
'''
        _write(wrapper, code.encode("ascii"))
        case.wrapper = wrapper
        for name, value in (("SF_CANDIDATE_OWNER", owner_path), ("SF_CANDIDATE_EVENT", event_path),
                            ("SF_CANDIDATE_ALLOCATION", allocation_path), ("SF_CANDIDATE_PREFIX", prefix_path)):
            os.environ[name] = str(value)
        dates = list(exception.REMAINING_BATCH_DATES)
        proc, manifest_path, _, _ = case._run(
            batch_id="v103candidate056", dates=dates,
            run_id="candidate-exception-0056", lineage={"kind": "JUNE27_EXCEPTION_FIXTURE"}, exceptional=True,
        )
        assert proc.returncode == 0, proc.stdout[-4000:]
        completed = controller_tests._load(manifest_path)
        assert completed["phase"] == "COMPLETE"
        assert sorted(completed["completed"]) == dates
        prior_permit = completed["plan"]["permit"]
        first_lease = completed["lease"]
        first_ledger = Path(case.g.snapshot()["leases"][first_lease]["owned_root"]) / "recovery_ledger_v100.json"
        first_head = controller_tests.sha(first_ledger)

        # Subsequent work returns to an ordinary permit and a distinct lease.
        standard_dates = ["2023-07-05"]
        next_proc, next_path, _, _ = case._run(
            batch_id="v103candidate057", dates=standard_dates,
            run_id="standard-successor-0057", lineage={
                "kind": "STANDARD_V103_PERMIT", "predecessor_checkpoint_sha256": first_head},
        )
        assert next_proc.returncode == 0, next_proc.stdout[-4000:]
        next_manifest = controller_tests._load(next_path)
        next_lease = next_manifest["lease"]
        assert next_lease != first_lease
        lease = case.g.snapshot()["leases"][next_lease]
        assert lease["status"] == "CLOSED"
        assert lease["permit"]["lineage_kind"] == "STANDARD_V103_PERMIT"
        assert lease["permit"].get("exception_attempt_id") is None
        assert set(lease["accounting"]) == set(standard_dates)
        boundary = candidate.validate_standard_batch_transition(
            prior_lease_id=first_lease, prior_permit=prior_permit,
            prior_checkpoint_sha256=first_head, next_lease_id=next_lease,
            next_permit={**lease["permit"], "permit_id": lease["permit"].get("run_id")},
            prefix_reference_sha256=hashlib.sha256(prefix_path.read_bytes()).hexdigest(),
        )
        assert boundary["exception_authority_carried_forward"] is False
    finally:
        case.wrapper = original_wrapper
        for name in ("SF_CANDIDATE_OWNER", "SF_CANDIDATE_EVENT", "SF_CANDIDATE_ALLOCATION", "SF_CANDIDATE_PREFIX"):
            os.environ.pop(name, None)
        case.owner_fixture.tearDown()

