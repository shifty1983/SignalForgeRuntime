from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import uuid
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from signalforge.runtime.storage_governance_v100 import digest
from tools.workflow.historical_replay import sustain103_exceptional_successor_interfaces_v101 as api

PROOF = ROOT / "artifacts/current_run/sustain103_june27_exceptional_attempt_integration_candidate_v100/accepted_prefix_physical_proof_v100.json"
PARENT = ROOT / "artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json"
STORAGE = ROOT / "artifacts/storage_governance/3638523009/admission_state_v100.json"


def pins():
    parent = json.loads(PARENT.read_text(encoding="utf-8-sig"))["manifest"]
    return parent["plan"]["source_pins"]


def isolated(name):
    path = ROOT / ".isolated" / ("successor-v101-" + name + "-" + uuid.uuid4().hex)
    path.mkdir(parents=True)
    return path


def create_reference(tmp_path):
    fixture = isolated("prefix")
    target = fixture / "lineage" / "accepted_prefix_reference_v101.json"
    envelope = api.create_prefix_reference(repo_root=ROOT, proof_path=PROOF,
        source_pins=pins(), storage_state_path=STORAGE, destination=target, fixture_root=fixture)
    return fixture, target, envelope


def test_physical_443_date_prefix_verified_without_archive_payload_rehash():
    result = api.verify_prefix_evidence(repo_root=ROOT, proof_path=PROOF,
        source_pins=pins(), storage_state_path=STORAGE)
    assert result["accepted_date_count"] == 443
    assert (result["first_date"], result["last_date"]) == ("2021-09-08", "2023-06-26")
    assert result["source_binding_count"] == 73
    assert result["sealed_payloads_rehashed"] is False
    assert result["outputs_copied"] is False
    assert result["lease_ownership_transferred"] is False
    assert result["referenced_control_records_verified"] > 443
    view = api.open_accepted_prefix_view(repo_root=ROOT, proof_path=PROOF,
        source_pins=pins(), storage_state_path=STORAGE)
    assert len(view["inherited"]) == 443
    assert view["inherited"][-1]["date"] == "2023-06-26"
    assert view["lease_owned"] is False


def test_prefix_reference_interruption_is_idempotent_and_reference_only():
    fixture = isolated("interruption")
    target = fixture / "lineage" / "prefix.json"
    def interrupt(stage):
        if stage == "after_pending_fsync":
            raise RuntimeError("injected interruption")
    with pytest.raises(RuntimeError, match="injected interruption"):
        api.create_prefix_reference(repo_root=ROOT, proof_path=PROOF, source_pins=pins(),
            storage_state_path=STORAGE, destination=target, fixture_root=fixture, inject=interrupt)
    resumed = api.create_prefix_reference(repo_root=ROOT, proof_path=PROOF, source_pins=pins(),
        storage_state_path=STORAGE, destination=target, fixture_root=fixture)
    reused = api.create_prefix_reference(repo_root=ROOT, proof_path=PROOF, source_pins=pins(),
        storage_state_path=STORAGE, destination=target, fixture_root=fixture)
    assert resumed["prefix_reference"]["accepted_date_count"] == 443
    assert reused["reused"] is True
    body = reused["prefix_reference"]
    assert body["successor_lease_owns_prefix"] is False
    assert body["successor_accounting_includes_prefix"] is False
    assert body["successor_checkpoint_contains_prefix"] is False
    assert body["outputs_copied"] is False


def test_prefix_reference_rejects_changed_source_pins_and_tampered_digest():
    _, target, envelope = create_reference(None)
    changed = dict(pins())
    changed[next(iter(changed))] = "0" * 64
    with pytest.raises(api.SuccessorInterfaceBlocked, match="SOURCE_BINDING_SET_INVALID"):
        api.verify_prefix_reference(target, source_pins=changed)
    bad = json.loads(target.read_text())
    bad["prefix_reference"]["accepted_dates"].pop()
    target.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(api.SuccessorInterfaceBlocked, match="PREFIX_REFERENCE_BINDING_INVALID"):
        api.verify_prefix_reference(target, source_pins=pins())


def test_history_view_keeps_inherited_references_outside_successor_ledger():
    fixture, target, envelope = create_reference(None)
    owned_root = fixture / "lease-owned"
    bundle = owned_root / "accepted" / "2023-06-27" / "attempt-x"
    bundle.mkdir(parents=True)
    receipt_bytes = b'{"decision_date":"2023-06-27"}\n'
    (bundle / "acceptance_receipt.json").write_bytes(receipt_bytes)
    receipt_sha = hashlib.sha256(receipt_bytes).hexdigest()
    permit = {"scope": "BOUNDED_BATCH", "dates": ["2023-06-27"], "expires_epoch": 9999999999}
    lease = {"status": "CLOSED", "owned_root": str(owned_root), "permit": permit,
        "permit_sha256": digest(permit),
        "accounting": {"2023-06-27": {"receipt_sha256": receipt_sha}}}
    checkpoint = {"generation": 1, "dates": {"2023-06-27": {"state": "COMPLETE_ACCEPTED",
        "receipt_sha256": receipt_sha, "bundle": str(bundle)}}}
    view = api.build_history_view(prefix_reference_path=target, source_pins=pins(), lease_id="successor-lease", lease=lease,
                                  checkpoint=checkpoint)
    assert view["inherited"]["count"] == 443
    assert view["inherited"]["lease_owned"] is False
    assert view["inherited"]["native_checkpoint_entries"] is False
    assert view["successor_owned"]["dates"] == ["2023-06-27"]
    assert len(view["effective_accepted_dates"]) == 444
    assert view["overlap_count"] == 0


@pytest.mark.parametrize("mutate,reason", [
    (lambda l, c: l["accounting"].clear(), "SUCCESSOR_ACCOUNTING_CHECKPOINT_SET_MISMATCH"),
    (lambda l, c: c["dates"]["2023-06-27"].update(receipt_sha256="0" * 64), "SUCCESSOR_NATIVE_ACCEPTANCE_MISMATCH"),
    (lambda l, c: l["permit"].update(dates=["2023-06-26"]), "SUCCESSOR_LEASE_OR_DATE_SCOPE_INVALID"),
])
def test_history_view_rejects_missing_or_inconsistent_successor_acceptance(mutate, reason):
    fixture, target, _ = create_reference(None)
    owned_root = fixture / "lease-owned"
    bundle = owned_root / "accepted" / "2023-06-27" / "attempt-x"
    bundle.mkdir(parents=True)
    receipt = bundle / "acceptance_receipt.json"
    receipt.write_bytes(b"receipt")
    receipt_sha = hashlib.sha256(receipt.read_bytes()).hexdigest()
    permit = {"scope": "BOUNDED_BATCH", "dates": ["2023-06-27"], "expires_epoch": 9999999999}
    lease = {"status": "CLOSED", "owned_root": str(owned_root), "permit": permit,
        "permit_sha256": digest(permit),
        "accounting": {"2023-06-27": {"receipt_sha256": receipt_sha}}}
    checkpoint = {"generation": 1, "dates": {"2023-06-27": {"state": "COMPLETE_ACCEPTED",
        "receipt_sha256": receipt_sha, "bundle": str(bundle)}}}
    mutate(lease, checkpoint)
    with pytest.raises(api.SuccessorInterfaceBlocked, match=reason):
        api.build_history_view(prefix_reference_path=target, source_pins=pins(), lease_id="successor-lease", lease=lease,
                               checkpoint=checkpoint)


def test_history_view_rejects_missing_receipt_and_duplicate_prefix_date():
    fixture, target, _ = create_reference(None)
    owned_root = fixture / "lease-owned"
    bundle = owned_root / "accepted" / "2023-06-27" / "attempt-x"
    bundle.mkdir(parents=True)
    receipt = bundle / "acceptance_receipt.json"
    receipt.write_bytes(b"receipt")
    receipt_sha = hashlib.sha256(receipt.read_bytes()).hexdigest()
    permit = {"scope": "BOUNDED_BATCH", "dates": ["2023-06-27"], "expires_epoch": 9999999999}
    lease = {"status": "CLOSED", "owned_root": str(owned_root), "permit": permit,
        "permit_sha256": digest(permit),
        "accounting": {"2023-06-27": {"receipt_sha256": receipt_sha}}}
    checkpoint = {"generation": 1, "dates": {"2023-06-27": {"state": "COMPLETE_ACCEPTED",
        "receipt_sha256": receipt_sha, "bundle": str(bundle)}}}
    receipt.unlink()
    with pytest.raises(api.SuccessorInterfaceBlocked, match="SUCCESSOR_RECEIPT_REFERENCE_INVALID"):
        api.build_history_view(prefix_reference_path=target, source_pins=pins(), lease_id="successor-lease",
                               lease=lease, checkpoint=checkpoint)
    permit["dates"] = ["2023-06-26"]
    lease["permit_sha256"] = digest(permit)
    with pytest.raises(api.SuccessorInterfaceBlocked, match="SUCCESSOR_LEASE_OR_DATE_SCOPE_INVALID"):
        api.build_history_view(prefix_reference_path=target, source_pins=pins(), lease_id="successor-lease",
                               lease=lease, checkpoint=checkpoint)


def test_history_view_rejects_expired_permit_and_stale_owner():
    fixture, target, _ = create_reference(None)
    permit = {"scope": "BOUNDED_BATCH", "dates": ["2023-06-27"], "expires_epoch": 100}
    lease = {"status": "RUNNING", "owned_root": str(fixture / "owned"),
        "permit": permit, "permit_sha256": digest(permit), "owner": {"pid": -1, "start": -1},
        "accounting": {}}
    checkpoint = {"generation": 0, "dates": {}}
    with pytest.raises(api.SuccessorInterfaceBlocked, match="SUCCESSOR_LEASE_OR_DATE_SCOPE_INVALID"):
        api.build_history_view(prefix_reference_path=target, source_pins=pins(), lease_id="lease",
                               lease=lease, checkpoint=checkpoint, now_epoch=101)
    permit["expires_epoch"] = int(time.time()) + 3600
    lease["permit_sha256"] = digest(permit)
    with pytest.raises(api.SuccessorInterfaceBlocked, match="SUCCESSOR_LEASE_OR_DATE_SCOPE_INVALID"):
        api.build_history_view(prefix_reference_path=target, source_pins=pins(), lease_id="lease",
                               lease=lease, checkpoint=checkpoint)


def test_production_acceptance_seam_rejects_fixture_controller_and_never_accepts_fixture_bytes():
    from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as v103
    class FakeGovernance:
        def snapshot(self):
            return {"leases": {"lease": {"active_date": "2023-06-27", "status": "RUNNING"}}}
    controller = object.__new__(v103.BatchController)
    controller.g = FakeGovernance()
    controller.m = {"plan": {"dates": ["2023-06-27"]}}
    controller.life_factory = lambda *a, **k: None
    controller.worker_runner = lambda *a, **k: None
    controller.select = lambda *a, **k: None
    with pytest.raises(api.SuccessorInterfaceBlocked, match="ORIGINAL_PRODUCTION_CONTROLLER_REQUIRED"):
        api.accept_successor_date(controller, lease="lease", date="2023-06-27",
            marker=Path("fixture-worker-result.json"), proof={})

