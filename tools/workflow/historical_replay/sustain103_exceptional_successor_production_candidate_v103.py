"""Narrow successor-boundary candidate for the sustain103 June 27 exception.

This file is a qualification candidate only. It does not write the accepted
registry, create a live lease, issue a permit, change a manifest, or start the
v103 controller. The admitted batch still uses the original controller and
storage lifecycle after separate policy, source, exception, permit, and live
execution decisions are accepted.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as accepted_registry
from tools.workflow.governance import signalforge_exception_decision_extension_candidate_v102 as registry_extension
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception
from tools.workflow.historical_replay import sustain103_exceptional_successor_interfaces_v101 as interfaces
from signalforge.runtime.storage_governance_v100 import process_identity


ACCEPTED_REGISTRY_SEQUENCE = 18
ACCEPTED_REGISTRY_HEAD_SHA256 = "1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd"
EXCEPTION_SEQUENCE = ACCEPTED_REGISTRY_SEQUENCE + 1
EXCEPTIONAL_BATCH_DATES = tuple(exception.REMAINING_BATCH_DATES)
REQUIRED_STORAGE_FLOOR_BYTES = 70 * 1024**3
REQUIRED_STORAGE_RESERVE_BYTES = 5 * 1024**3
PEAK_RESERVATION_BYTES = 12 * 1024**3
FORMAT = "SUSTAIN103_EXCEPTIONAL_SUCCESSOR_PRODUCTION_CANDIDATE_V103"


class SuccessorCandidateBlocked(RuntimeError):
    """A candidate binding or recovery precondition failed closed."""


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_json(path: Path, error: str) -> dict[str, Any]:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise SuccessorCandidateBlocked(error)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SuccessorCandidateBlocked(error) from exc
    if not isinstance(value, dict):
        raise SuccessorCandidateBlocked(error)
    return value


def require_isolated_root(path: Path) -> Path:
    """Accept candidate writes only beneath an explicit .isolated directory."""
    resolved = Path(path).resolve()
    if not any(parent.name == ".isolated" for parent in resolved.parents):
        raise SuccessorCandidateBlocked("ISOLATED_CANDIDATE_ROOT_REQUIRED")
    if Path(path).is_symlink():
        raise SuccessorCandidateBlocked("CANDIDATE_ROOT_SYMLINK_FORBIDDEN")
    return resolved


def verify_candidate_registry_event(*, repo_root: Path, owner_decision: dict[str, Any],
                                    event: dict[str, Any], evidence_hashes: dict[str, str]) -> dict[str, Any]:
    """Verify the one proposed extension event against accepted sequence 18.

    The event remains a candidate receipt. This routine never appends to the
    accepted production registry and never describes the current registry as
    accepting EXCEPTIONAL_ATTEMPT_AUTHORIZATION.
    """
    repo = Path(repo_root).resolve()
    authority = accepted_registry.load_adopted_authority(repo)
    try:
        registry_extension.verify_candidate_authorization(
            owner_decision, authority, evidence_hashes=evidence_hashes
        )
        anchor = registry_extension.verify_accepted_anchor(repo)
    except Exception as exc:
        raise SuccessorCandidateBlocked("CANDIDATE_EXCEPTION_AUTHORIZATION_INVALID") from exc
    body = dict(event)
    recorded = body.get("record_sha256")
    body["record_sha256"] = None
    if (anchor.get("event_count") != ACCEPTED_REGISTRY_SEQUENCE or
            anchor.get("head_sha256") != ACCEPTED_REGISTRY_HEAD_SHA256 or
            anchor.get("pending_write_count") != 0 or
            event.get("record_type") != "SIGNALFORGE_ADMIN_EXCEPTION_EVENT" or
            event.get("registry_version") != registry_extension.VERSION or
            event.get("sequence") != EXCEPTION_SEQUENCE or
            event.get("previous_record_sha256") != ACCEPTED_REGISTRY_HEAD_SHA256 or
            event.get("accepted_registry_sequence") != ACCEPTED_REGISTRY_SEQUENCE or
            event.get("accepted_registry_head_sha256") != ACCEPTED_REGISTRY_HEAD_SHA256 or
            event.get("event_type") != "OWNER_DECISION" or
            event.get("gate_id") != registry_extension.GATE or
            event.get("decision_type") != registry_extension.DECISION_TYPE or
            event.get("decision") != "APPROVE" or
            event.get("scope_class") != "RECOVERY_EXCEPTION_ONLY" or
            event.get("live_execution_authorized") is not False or
            event.get("permit_issued") is not False or
            event.get("authorization_record_sha256") != owner_decision.get("record_sha256") or
            event.get("source_sha256") != evidence_hashes or
            event.get("owner_identity") != authority.get("owner_identity") or
            event.get("stable_owner_identifier") != authority.get("stable_owner_identifier") or
            event.get("charter_sha256") != authority.get("charter_sha256") or
            recorded != _digest(body)):
        raise SuccessorCandidateBlocked("CANDIDATE_EXCEPTION_EVENT_OR_ANCHOR_MISMATCH")
    return {"event": event, "accepted_registry_sequence": ACCEPTED_REGISTRY_SEQUENCE,
            "accepted_registry_head_sha256": ACCEPTED_REGISTRY_HEAD_SHA256,
            "candidate_sequence": EXCEPTION_SEQUENCE, "accepted_registry_modified": False}


def validate_exceptional_batch(*, repo_root: Path, fixture_root: Path,
                               owner_decision: dict[str, Any], event: dict[str, Any],
                               allocation: dict[str, Any], permit: dict[str, Any],
                               evidence_hashes: dict[str, str], capacity: dict[str, int],
                               prefix_reference_path: Path, now_epoch: int | None = None) -> dict[str, Any]:
    """Validate the exceptional batch contract without allocating a live lease."""
    root = require_isolated_root(fixture_root)
    reference_path = Path(prefix_reference_path).resolve()
    if not reference_path.is_relative_to(root) or reference_path.is_symlink():
        raise SuccessorCandidateBlocked("PREFIX_REFERENCE_OUTSIDE_ISOLATED_ROOT")
    expected_now = int(time.time()) if now_epoch is None else int(now_epoch)
    if (permit.get("scope") != "BOUNDED_BATCH" or
            permit.get("dates") != list(EXCEPTIONAL_BATCH_DATES) or
            permit.get("max_attempts") != 1 or permit.get("retry_dates") != [] or
            permit.get("expires_epoch", 0) <= expected_now or
            permit.get("parent_plan_sha256") != exception.PARENT_PLAN_SHA256 or
            permit.get("exception_decision_type") != registry_extension.DECISION_TYPE or
            permit.get("source_sha256") != evidence_hashes or
            permit.get("exception_allocation_sha256") != allocation.get("sha256") or
            permit.get("owner_decision_sha256") != owner_decision.get("record_sha256") or
            permit.get("registry_event_sha256") != event.get("record_sha256") or
            permit.get("exception_attempt_id") != allocation.get("exception", {}).get("exceptional_attempt", {}).get("attempt_id") or
            permit.get("accepted_prefix_sha256") != exception.ACCEPTED_PREFIX_SHA256):
        raise SuccessorCandidateBlocked("EXCEPTIONAL_BATCH_PERMIT_BINDING_INVALID")
    try:
        exception.verify_candidate_permit(
            permit, now_epoch=expected_now, expected_sources=evidence_hashes,
            expected_owner_decision_sha256=owner_decision.get("record_sha256"),
            expected_registry_event_sha256=event.get("record_sha256"),
            expected_exception_attempt_id=allocation.get("exception", {}).get("exceptional_attempt", {}).get("attempt_id"),
            allocation_record=allocation,
        )
    except Exception as exc:
        raise SuccessorCandidateBlocked("EXCEPTIONAL_BATCH_PERMIT_REJECTED") from exc
    self_hash = _sha(reference_path)
    if permit.get("prefix_reference_sha256") and permit["prefix_reference_sha256"] != self_hash:
        raise SuccessorCandidateBlocked("PREFIX_REFERENCE_PERMIT_HASH_MISMATCH")
    try:
        envelope = json.loads(reference_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SuccessorCandidateBlocked("PREFIX_REFERENCE_INVALID") from exc
    prefix = envelope.get("prefix_reference", {})
    prefix_digest = prefix.get("prefix_sha256", prefix.get("proof_prefix_sha256"))
    outputs_copied = prefix.get("outputs_copied", prefix.get("copied_outputs"))
    checkpoint_not_inherited = prefix.get(
        "successor_checkpoint_contains_prefix",
        prefix.get("successor_checkpoint_accepts_prefix"),
    )
    if (envelope.get("sha256") != _digest(prefix) or
            prefix.get("accepted_date_count") != 443 or
            prefix_digest != exception.ACCEPTED_PREFIX_SHA256 or
            prefix.get("accepted_dates", [])[-1:] != ["2023-06-26"] or
            outputs_copied is not False or
            prefix.get("successor_lease_owns_prefix") is not False or
            prefix.get("successor_accounting_includes_prefix") is not False or
            checkpoint_not_inherited is not False):
        raise SuccessorCandidateBlocked("PREFIX_REFERENCE_CONTRACT_INVALID")
    free = capacity.get("available_bytes", -1)
    floor = capacity.get("hard_floor_bytes", -1)
    reserve = capacity.get("reserve_bytes", -1)
    peak = capacity.get("peak_reservation_bytes", -1)
    required = capacity.get("required_free_bytes", -1)
    if (not all(isinstance(v, int) for v in (free, floor, reserve, peak, required)) or
            floor < REQUIRED_STORAGE_FLOOR_BYTES or reserve < REQUIRED_STORAGE_RESERVE_BYTES or
            peak < PEAK_RESERVATION_BYTES or required < floor + reserve + peak or free < required):
        raise SuccessorCandidateBlocked("CAPACITY_OR_STORAGE_FLOOR_INSUFFICIENT")
    registry = verify_candidate_registry_event(
        repo_root=repo_root, owner_decision=owner_decision, event=event,
        evidence_hashes=evidence_hashes,
    )
    return {
        "format": FORMAT,
        "state": "ISOLATED_CANDIDATE_VALIDATED_NOT_ADMITTED",
        "continuation": exception.CONTINUATION,
        "batch_id": exception.BATCH_ID,
        "date_scope": list(EXCEPTIONAL_BATCH_DATES),
        "original_failed_attempt_id": exception.FAILED_ATTEMPT_ID,
        "new_exceptional_attempt_id": permit["exception_attempt_id"],
        "original_attempt_count": 1,
        "original_max_attempts": 1,
        "original_retry_dates": [],
        "accepted_prefix_count": 443,
        "accepted_prefix_reference_sha256": self_hash,
        "prefix_outputs_copied": False,
        "prefix_reconstructed": False,
        "original_registry_modified": False,
        "live_lease_created": False,
        "live_permit_issued": False,
        "live_execution_authorized": False,
        "registry_candidate": registry,
    }


def validate_fixture_controller_manifest(*, repo_root: Path, fixture_root: Path,
                                         manifest_path: Path, owner_decision_path: Path,
                                         event_path: Path, allocation_path: Path,
                                         prefix_reference_path: Path,
                                         controller_path: Path,
                                         evidence_hashes: dict[str, str],
                                         now_epoch: int | None = None) -> dict[str, Any]:
    """Preflight hook used only by the isolated Windows controller rehearsal.

    The original v103 main/controller/worker CLI remains the execution owner;
    this hook supplies no worker, lifecycle, reconstruction, or publication
    implementation. Synthetic output remains explicitly fixture-only.
    """
    root = require_isolated_root(fixture_root)
    paths = [Path(p).resolve() for p in
             (manifest_path, owner_decision_path, event_path, allocation_path, prefix_reference_path)]
    if any(not path.is_relative_to(root) or path.is_symlink() for path in paths):
        raise SuccessorCandidateBlocked("FIXTURE_EVIDENCE_OUTSIDE_ISOLATED_ROOT")
    envelope = _read_json(paths[0], "FIXTURE_BATCH_MANIFEST_INVALID")
    manifest = envelope.get("manifest")
    if (not isinstance(manifest, dict) or envelope.get("sha256") != _digest(manifest) or
            manifest.get("plan_sha256") != _digest(manifest.get("plan")) or
            manifest.get("phase") != "PREFLIGHT_READY" or manifest.get("lease") is not None or
            manifest.get("recovery_executed") is not False):
        raise SuccessorCandidateBlocked("FIXTURE_BATCH_MANIFEST_BINDING_INVALID")
    plan = manifest["plan"]
    permit = plan.get("permit", {})
    if (plan.get("permit_sha256") != _digest(permit) or
            not isinstance(permit.get("run_id"), str) or not permit.get("run_id") or
            permit.get("controller_sha256") != _sha(Path(controller_path).resolve())):
        raise SuccessorCandidateBlocked("FIXTURE_CONTROLLER_BINDING_INVALID")
    owner = _read_json(paths[1], "FIXTURE_OWNER_DECISION_INVALID")
    event = _read_json(paths[2], "FIXTURE_REGISTRY_EVENT_INVALID")
    allocation = _read_json(paths[3], "FIXTURE_ALLOCATION_INVALID")
    prefix_envelope = _read_json(paths[4], "FIXTURE_PREFIX_REFERENCE_INVALID")
    prefix = prefix_envelope.get("prefix_reference", {})
    if (prefix_envelope.get("sha256") != _digest(prefix) or
            prefix.get("format") != "SUSTAIN103_SUCCESSOR_PREFIX_REFERENCE_FIXTURE_V100" or
            prefix.get("state") != "REFERENCE_ONLY_NOT_LEASE_OWNED" or
            prefix.get("accepted_date_count") != 443 or
            prefix.get("proof_prefix_sha256") != exception.ACCEPTED_PREFIX_SHA256 or
            prefix.get("source_binding_count") != exception.SOURCE_BINDING_COUNT or
            prefix.get("source_bindings_sha256") != exception.SOURCE_BINDINGS_SHA256 or
            prefix.get("accepted_dates", [])[-1:] != ["2023-06-26"] or
            prefix.get("copied_outputs") is not False or prefix.get("payloads_rehashed") is not False or
            prefix.get("successor_lease_owns_prefix") is not False or
            prefix.get("successor_accounting_includes_prefix") is not False or
            prefix.get("successor_checkpoint_accepts_prefix") is not False or
            _sha(paths[4]) != permit.get("prefix_reference_sha256")):
        raise SuccessorCandidateBlocked("FIXTURE_PREFIX_REFERENCE_CONTRACT_INVALID")
    lineage = permit.get("lineage_kind")
    now = int(time.time()) if now_epoch is None else int(now_epoch)
    if lineage == "JUNE27_EXCEPTION_FIXTURE":
        if plan.get("dates") != list(EXCEPTIONAL_BATCH_DATES):
            raise SuccessorCandidateBlocked("FIXTURE_EXCEPTION_DATE_SCOPE_INVALID")
        registry = verify_candidate_registry_event(
            repo_root=repo_root, owner_decision=owner, event=event,
            evidence_hashes=evidence_hashes,
        )
        try:
            exception.verify_candidate_permit(
                permit, now_epoch=now, expected_sources=evidence_hashes,
                expected_owner_decision_sha256=owner.get("record_sha256"),
                expected_registry_event_sha256=event.get("record_sha256"),
                expected_exception_attempt_id=permit.get("exception_attempt_id"),
                allocation_record=allocation,
            )
        except Exception as exc:
            raise SuccessorCandidateBlocked("FIXTURE_EXCEPTION_PERMIT_INVALID") from exc
        if (permit.get("exception_allocation_sha256") != allocation.get("sha256") or
                permit.get("exception_attempt_id") != allocation.get("exception", {}).get("exceptional_attempt", {}).get("attempt_id") or
                permit.get("permit_issued") is True or permit.get("live_execution_authorized") is True):
            raise SuccessorCandidateBlocked("FIXTURE_EXCEPTION_ALLOCATION_BINDING_INVALID")
        return {"state": "FIXTURE_ONLY_PREWORKER_VALIDATED", "lineage_kind": lineage,
                "dates": list(plan["dates"]), "exception_attempt_id": permit["exception_attempt_id"],
                "registry_event_sequence": registry["candidate_sequence"],
                "prefix_count": 443, "prefix_ownership_transferred": False,
                "live_execution_authorized": False}
    if lineage == "STANDARD_V103_PERMIT":
        if (permit.get("expires_epoch", 0) <= now or
                permit.get("max_attempts") != 1 or permit.get("retry_dates") != [] or
                permit.get("dates") != plan.get("dates") or
                permit.get("exception_decision_type") is not None or
                permit.get("exception_allocation_sha256") is not None or
                permit.get("exception_attempt_id") is not None or
                permit.get("owner_decision_sha256") is not None or
                permit.get("registry_event_sha256") is not None):
            raise SuccessorCandidateBlocked("FIXTURE_STANDARD_BATCH_PERMIT_INVALID")
        return {"state": "FIXTURE_ONLY_STANDARD_BATCH_VALIDATED", "lineage_kind": lineage,
                "dates": list(plan["dates"]), "prefix_count": 443,
                "exception_authority_carried_forward": False,
                "live_execution_authorized": False}
    raise SuccessorCandidateBlocked("FIXTURE_LINEAGE_KIND_UNSUPPORTED")


def validate_standard_batch_transition(*, prior_lease_id: str, prior_permit: dict[str, Any],
                                       prior_checkpoint_sha256: str, next_lease_id: str,
                                       next_permit: dict[str, Any],
                                       prefix_reference_sha256: str,
                                       now_epoch: int | None = None) -> dict[str, Any]:
    """Require a fresh ordinary v103 permit after the exceptional batch."""
    now = int(time.time()) if now_epoch is None else int(now_epoch)
    if (not prior_lease_id or not next_lease_id or prior_lease_id == next_lease_id or
            prior_permit.get("lineage_kind") != "JUNE27_EXCEPTION_FIXTURE" or
            next_permit.get("lineage_kind") != "STANDARD_V103_PERMIT" or
            not next_permit.get("permit_id") or
            next_permit.get("permit_id") == prior_permit.get("permit_id") or
            next_permit.get("scope") != "BOUNDED_BATCH" or
            not isinstance(next_permit.get("dates"), list) or not next_permit["dates"] or
            next_permit.get("expires_epoch", 0) <= now or
            next_permit.get("max_attempts") != 1 or next_permit.get("retry_dates") != [] or
            next_permit.get("prefix_reference_sha256") != prefix_reference_sha256 or
            next_permit.get("predecessor_checkpoint_sha256") != prior_checkpoint_sha256 or
            any(next_permit.get(key) for key in (
                "exception_attempt_id", "exception_allocation_sha256", "owner_decision_sha256",
                "registry_event_sha256", "exception_decision_type"))):
        raise SuccessorCandidateBlocked("STANDARD_BATCH_BOUNDARY_BINDING_INVALID")
    return {"accepted": True, "prior_lease_id": prior_lease_id,
            "next_lease_id": next_lease_id, "next_permit_id": next_permit["permit_id"],
            "exception_authority_carried_forward": False,
            "accepted_prefix_reference_sha256": prefix_reference_sha256}


def validate_fixture_worker_authority(*, repo_root: Path, fixture_root: Path,
                                      state_path: Path, lease_id: str, date: str,
                                      owner_decision_path: Path, event_path: Path,
                                      allocation_path: Path, prefix_reference_path: Path,
                                      evidence_hashes: dict[str, str],
                                      identity: dict[str, Any] | None = None,
                                      parent_identity: dict[str, Any] | None = None,
                                      now_epoch: int | None = None) -> dict[str, Any]:
    """Check controller/worker identity and lineage before fixture worker entry."""
    root = require_isolated_root(fixture_root)
    state_file = Path(state_path).resolve() / "admission_state_v100.json"
    if not state_file.is_relative_to(root):
        raise SuccessorCandidateBlocked("FIXTURE_STORAGE_STATE_OUTSIDE_ROOT")
    state_envelope = _read_json(state_file, "FIXTURE_STORAGE_STATE_INVALID")
    state = state_envelope.get("state")
    if not isinstance(state, dict) or state_envelope.get("sha256") != _digest(state):
        raise SuccessorCandidateBlocked("FIXTURE_STORAGE_STATE_HASH_INVALID")
    lease = state.get("leases", {}).get(lease_id)
    if not isinstance(lease, dict):
        raise SuccessorCandidateBlocked("FIXTURE_WORKER_LEASE_MISSING")
    current = identity or process_identity()
    parent = parent_identity or process_identity(os.getppid())
    permit = lease.get("permit", {})
    now = int(time.time()) if now_epoch is None else int(now_epoch)
    if (lease.get("status") not in ("RUNNING", "BETWEEN_DATES") or
            lease.get("active_date") != date or lease.get("owner") != parent or
            current.get("pid") == parent.get("pid") or
            not isinstance(current.get("start"), (str, int)) or
            permit.get("scope") != "BOUNDED_BATCH" or
            lease.get("permit_sha256") != _digest(permit) or
            permit.get("expires_epoch", 0) <= now or date not in permit.get("dates", []) or
            permit.get("max_attempts") != 1 or permit.get("retry_dates") != []):
        raise SuccessorCandidateBlocked("FIXTURE_WORKER_OR_CONTROLLER_IDENTITY_INVALID")
    if permit.get("lineage_kind") == "JUNE27_EXCEPTION_FIXTURE":
        owner = _read_json(owner_decision_path, "FIXTURE_OWNER_DECISION_INVALID")
        event = _read_json(event_path, "FIXTURE_REGISTRY_EVENT_INVALID")
        allocation = _read_json(allocation_path, "FIXTURE_ALLOCATION_INVALID")
        verify_candidate_registry_event(
            repo_root=repo_root, owner_decision=owner, event=event,
            evidence_hashes=evidence_hashes,
        )
        try:
            exception.verify_candidate_permit(
                permit, now_epoch=now, expected_sources=evidence_hashes,
                expected_owner_decision_sha256=owner.get("record_sha256"),
                expected_registry_event_sha256=event.get("record_sha256"),
                expected_exception_attempt_id=permit.get("exception_attempt_id"),
                allocation_record=allocation,
            )
        except Exception as exc:
            raise SuccessorCandidateBlocked("FIXTURE_WORKER_EXCEPTION_AUTHORITY_INVALID") from exc
        prefix = Path(prefix_reference_path).resolve()
        if (not prefix.is_relative_to(root) or prefix.is_symlink() or
                _sha(prefix) != permit.get("prefix_reference_sha256")):
            raise SuccessorCandidateBlocked("FIXTURE_WORKER_PREFIX_BINDING_INVALID")
    elif permit.get("lineage_kind") == "STANDARD_V103_PERMIT":
        if any(permit.get(key) for key in (
                "exception_attempt_id", "exception_allocation_sha256",
                "owner_decision_sha256", "registry_event_sha256")):
            raise SuccessorCandidateBlocked("FIXTURE_WORKER_STANDARD_AUTHORITY_CONTAMINATED")
    else:
        raise SuccessorCandidateBlocked("FIXTURE_WORKER_LINEAGE_INVALID")
    return {"worker_identity": current, "controller_identity": parent,
            "lease_id": lease_id, "date": date, "lineage_kind": permit["lineage_kind"],
            "process_start_identity_verified": True, "worker_registration_still_owned_by_v103": True}


def route_successor_date_acceptance(controller: Any, *, lease: str, date: str,
                                    marker: Path, proof: dict[str, Any]) -> Any:
    """Use the existing exact-controller guard and original v103 accept method."""
    return interfaces.accept_successor_date(
        controller, lease=lease, date=date, marker=Path(marker), proof=proof
    )


def verify_live_prefix_references(*, repo_root: Path, proof_path: Path,
                                  source_pins: dict[str, str],
                                  storage_state_path: Path,
                                  prefix_reference_path: Path) -> dict[str, Any]:
    """Revalidate all 443 accepted control references without copying payloads."""
    proof = interfaces.verify_prefix_evidence(
        repo_root=repo_root, proof_path=proof_path, source_pins=source_pins,
        storage_state_path=storage_state_path, verify_receipt_files=True,
    )
    prefix = interfaces.verify_prefix_reference(Path(prefix_reference_path), source_pins=source_pins)
    body = prefix["prefix_reference"]
    if (proof.get("accepted_date_count") != 443 or
            proof.get("last_date") != "2023-06-26" or
            body.get("proof_sha256") != proof.get("proof_sha256") or
            body.get("prefix_sha256") != exception.ACCEPTED_PREFIX_SHA256 or
            body.get("outputs_copied") is not False or
            body.get("successor_lease_owns_prefix") is not False or
            body.get("successor_accounting_includes_prefix") is not False or
            body.get("successor_checkpoint_contains_prefix") is not False):
        raise SuccessorCandidateBlocked("PRODUCTION_PREFIX_REFERENCE_INVALID")
    return {**proof, "prefix_reference_path": str(Path(prefix_reference_path).resolve()),
            "prefix_reference_sha256": prefix["sha256"],
            "prefix_ownership_transferred": False}


def validate_required_live_authorities(*, policy_acceptance: dict[str, Any] | None,
                                      implementation_qualification: dict[str, Any] | None,
                                      exception_decision: dict[str, Any] | None,
                                      permit: dict[str, Any] | None,
                                      continuation_authorization: dict[str, Any] | None) -> None:
    """Fail closed until all five separately governed live gates exist.

    This candidate does not create any of these records. Each must be accepted
    through the approved administrative registry and bind the final source
    package, plan, lease, and their predecessor evidence.
    """
    required = (policy_acceptance, implementation_qualification,
                exception_decision, permit, continuation_authorization)
    if any(not isinstance(item, dict) for item in required):
        raise SuccessorCandidateBlocked("SEPARATE_LIVE_AUTHORITY_REQUIRED")
    expected = (
        "POLICY_ACCEPTANCE", "SOURCE_QUALIFICATION", "EXCEPTIONAL_ATTEMPT_AUTHORIZATION",
        "BOUNDED_BATCH", "LIVE_PRODUCTION_CONTINUATION",
    )
    actual = tuple(item.get("decision_type", item.get("scope")) for item in required)
    if actual != expected:
        raise SuccessorCandidateBlocked("LIVE_AUTHORITY_TYPE_OR_ORDER_INVALID")
    if (policy_acceptance.get("decision") != "APPROVE" or policy_acceptance.get("accepted") is not True or
            implementation_qualification.get("decision") != "APPROVE" or
            implementation_qualification.get("accepted") is not True or
            exception_decision.get("decision") != "APPROVE" or
            exception_decision.get("accepted") is not True or
            continuation_authorization.get("decision") != "APPROVE" or
            continuation_authorization.get("authorized") is not True or
            permit.get("issued") is not True):
        raise SuccessorCandidateBlocked("LIVE_AUTHORITY_NOT_ACCEPTED")
    for item in required:
        binding = item.get("source_sha256")
        if not isinstance(binding, dict) or not binding or any(
                not isinstance(name, str) or not isinstance(value, str) or
                not re.fullmatch(r"[0-9a-f]{64}", value) for name, value in binding.items()):
            raise SuccessorCandidateBlocked("LIVE_AUTHORITY_SOURCE_BINDING_INVALID")
    if (exception_decision.get("scope", {}).get("failed_attempt_id") != exception.FAILED_ATTEMPT_ID or
            exception_decision.get("scope", {}).get("failed_phase") != "UNKNOWN_PHASE" or
            exception_decision.get("scope", {}).get("ordinary_attempt_count") != 1 or
            exception_decision.get("scope", {}).get("max_attempts") != 1 or
            exception_decision.get("scope", {}).get("retry_dates") != []):
        raise SuccessorCandidateBlocked("LIVE_EXCEPTION_SCOPE_INVALID")
    if permit.get("expires_epoch", 0) <= int(time.time()):
        raise SuccessorCandidateBlocked("LIVE_PERMIT_EXPIRED")


def verify_legacy_failure_context(context: dict[str, Any], *,
                                  expected_hashes: dict[str, str],
                                  process_identity: Any) -> dict[str, Any]:
    """Preserve FAILED_BLOCKED/UNKNOWN_PHASE and require no live old owner."""
    try:
        result = exception.validate_legacy_context(
            context, process_identity=process_identity, expected_hashes=expected_hashes
        )
    except Exception as exc:
        raise SuccessorCandidateBlocked("LEGACY_FAILURE_EVIDENCE_INVALID") from exc
    return {**result, "legacy_phase": "UNKNOWN_PHASE", "original_attempt_reused": False}

