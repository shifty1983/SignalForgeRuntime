"""Candidate interfaces for an exceptional successor; no production authority.

The accepted prefix is represented by immutable receipt/control-record
references. It is never copied into a successor lease, its accounting ledger,
or its native checkpoint. Successor-owned dates continue through the original
v103 controller and lifecycle acceptance method.

This module is an unaccepted development candidate. It cannot allocate a live
exceptional attempt, admit a permit, or start a controller.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any

from signalforge.runtime.storage_governance_v100 import canonical, digest, process_identity, sha
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception


PROOF_SHA256 = "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a"
PREFIX_SHA256 = "807ff9d26d035576233148a2b581ca31bf343303f49b0954b3a518cc7ea17215"
REFERENCE_FORMAT = "SUSTAIN103_SUCCESSOR_PREFIX_REFERENCE_V101"
VIEW_FORMAT = "SUSTAIN103_SUCCESSOR_HISTORY_VIEW_V101"
SOURCE_BINDINGS_SHA256 = exception.SOURCE_BINDINGS_SHA256
SOURCE_BINDING_COUNT = exception.SOURCE_BINDING_COUNT


class SuccessorInterfaceBlocked(RuntimeError):
    pass


def _physical_sha(path: Path) -> str:
    return sha(Path(path))


def _read_json(path: Path, code: str) -> dict[str, Any]:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise SuccessorInterfaceBlocked(code)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SuccessorInterfaceBlocked(code) from exc
    if not isinstance(value, dict):
        raise SuccessorInterfaceBlocked(code)
    return value


def verify_prefix_evidence(*, repo_root: Path, proof_path: Path,
                           source_pins: dict[str, str],
                           storage_state_path: Path,
                           verify_receipt_files: bool = True) -> dict[str, Any]:
    """Verify the accepted-prefix proof and referenced control evidence.

    Receipt files, manifests, and checkpoint ledgers are checked by their
    recorded hashes. Sealed Stage 02-13 archive payloads are intentionally not
    opened or rehashed: the accepted proof does not claim that verification.
    """
    repo = Path(repo_root).resolve()
    proof_file = Path(proof_path).resolve()
    if not proof_file.is_relative_to(repo) or proof_file.is_symlink():
        raise SuccessorInterfaceBlocked("PREFIX_PROOF_PATH_INVALID")
    if _physical_sha(proof_file) != PROOF_SHA256:
        raise SuccessorInterfaceBlocked("PREFIX_PROOF_PHYSICAL_HASH_CHANGED")
    proof = _read_json(proof_file, "PREFIX_PROOF_INVALID")
    entries = proof.get("entries")
    if (proof.get("format") != exception.PREFIX_PROOF_FORMAT or
            proof.get("accepted_date_count") != 443 or not isinstance(entries, list) or len(entries) != 443 or
            proof.get("accepted_dates") != [row.get("date") for row in entries] or
            proof.get("prefix_sha256") != PREFIX_SHA256 or digest(entries) != PREFIX_SHA256 or
            proof.get("parent_plan_sha256") != exception.PARENT_PLAN_SHA256 or
            proof.get("source_binding_count") != SOURCE_BINDING_COUNT or
            proof.get("source_bindings_sha256") != SOURCE_BINDINGS_SHA256 or
            proof.get("reconstruction_executed") is not False or
            proof.get("outputs_copied") is not False or
            proof.get("controller_accepted") is not False or
            proof.get("new_lease_checkpoint_created") is not False or
            entries[-1].get("date") != "2023-06-26"):
        raise SuccessorInterfaceBlocked("PREFIX_PROOF_CONTRACT_INVALID")
    if (not isinstance(source_pins, dict) or len(source_pins) != SOURCE_BINDING_COUNT or
            digest(source_pins) != SOURCE_BINDINGS_SHA256 or
            any(not isinstance(k, str) or not isinstance(v, str) or len(v) != 64 for k, v in source_pins.items())):
        raise SuccessorInterfaceBlocked("SOURCE_BINDING_SET_INVALID")
    # This map is historical provenance, not a demand that every historical
    # source byte still be the current executable. Any new controller plan
    # independently enforces its own accepted physical source pins in the
    # original v103 admission path. Do not rewrite this inherited map.

    parent_path = Path(proof.get("parent_manifest_path", "")).resolve()
    if (not parent_path.is_relative_to(repo) or
            _physical_sha(parent_path) != proof.get("parent_manifest_file_sha256")):
        raise SuccessorInterfaceBlocked("PARENT_MANIFEST_REFERENCE_MISMATCH")
    parent_envelope = _read_json(parent_path, "PARENT_MANIFEST_INVALID")
    parent = parent_envelope.get("manifest")
    if (not isinstance(parent, dict) or parent_envelope.get("sha256") != digest(parent) or
            parent.get("plan_sha256") != exception.PARENT_PLAN_SHA256 or
            digest(parent.get("plan", {})) != exception.PARENT_PLAN_SHA256 or
            parent.get("plan", {}).get("source_pins") != source_pins):
        raise SuccessorInterfaceBlocked("PARENT_PLAN_OR_SOURCE_BINDING_MISMATCH")
    parent_completed = parent.get("completed")
    parent_batches = {str(Path(item).resolve()) for item in parent.get("batches", [])}
    if (not isinstance(parent_completed, dict) or len(parent_completed) != 440 or
            len(parent_batches) != 56 or
            set(parent_completed).union({"2023-06-21", "2023-06-23", "2023-06-26"}) !=
            {row.get("date") for row in entries}):
        raise SuccessorInterfaceBlocked("PARENT_ACCEPTED_PREFIX_INDEX_MISMATCH")

    state_envelope = _read_json(Path(storage_state_path), "PREFIX_STORAGE_STATE_INVALID")
    storage_state = state_envelope.get("state")
    if not isinstance(storage_state, dict) or state_envelope.get("sha256") != digest(storage_state):
        raise SuccessorInterfaceBlocked("PREFIX_STORAGE_STATE_HASH_INVALID")
    lease_records: dict[str, dict[str, Any]] = storage_state.get("leases", {})
    closed_root = Path(storage_state_path).resolve().parent / "closed_leases"

    # Verify referenced control evidence with bounded de-duplication. No bundle
    # payload inventory is walked here; only receipts and governance metadata.
    checked: set[tuple[str, str]] = set()
    if verify_receipt_files:
        for row in entries:
            for path_field, hash_field, error in (
                ("receipt_path", "receipt_sha256", "PREFIX_RECEIPT_HASH_MISMATCH"),
                ("batch_manifest_path", "batch_manifest_sha256", "PREFIX_BATCH_MANIFEST_HASH_MISMATCH"),
                ("checkpoint_path", "checkpoint_file_sha256", "PREFIX_CHECKPOINT_HASH_MISMATCH"),
            ):
                path = Path(row.get(path_field, "")).resolve()
                expected = row.get(hash_field)
                key = (str(path), str(expected))
                if key in checked:
                    continue
                checked.add(key)
                if not path.is_relative_to(repo) or path.is_symlink() or not path.is_file() or _physical_sha(path) != expected:
                    raise SuccessorInterfaceBlocked(error + ":" + row.get("date", "?"))
            batch_envelope = _read_json(Path(row["batch_manifest_path"]), "PREFIX_BATCH_MANIFEST_INVALID")
            batch = batch_envelope.get("manifest")
            if (not isinstance(batch, dict) or batch_envelope.get("sha256") != digest(batch) or
                    str(Path(row["batch_manifest_path"]).resolve()) not in parent_batches or
                    batch.get("plan_sha256") != row.get("batch_plan_sha256") or
                    batch.get("plan", {}).get("source_pins") != source_pins or
                    batch.get("completed", {}).get(row["date"], {}).get("receipt_sha256") != row["receipt_sha256"]):
                raise SuccessorInterfaceBlocked("PREFIX_BATCH_ACCEPTANCE_REFERENCE_MISMATCH:" + row["date"])
            parent_row = parent_completed.get(row["date"])
            if parent_row and parent_row.get("receipt_sha256") != row["receipt_sha256"]:
                raise SuccessorInterfaceBlocked("PREFIX_PARENT_CHILD_RECEIPT_MISMATCH:" + row["date"])
            lease_record = lease_records.get(row["lease_id"])
            if (lease_record is None or
                    (lease_record.get("status") == "CLOSED" and not lease_record.get("accounting"))) and row.get("lease_archive_path"):
                archive_path = Path(row["lease_archive_path"])
                archive = _read_json(archive_path, "PREFIX_LEASE_ARCHIVE_INVALID")
                lease_record = archive.get("lease")
                if (archive_path.resolve() != (closed_root / (row["lease_id"] + "_" + row["lease_record_sha256"] + ".json")).resolve() or
                        archive.get("lease_id") != row["lease_id"] or
                        archive.get("lease_sha256") != row["lease_record_sha256"] or
                        row.get("lease_archive_file_sha256") != _physical_sha(archive_path)):
                    raise SuccessorInterfaceBlocked("PREFIX_LEASE_ARCHIVE_BINDING_MISMATCH:" + row["date"])
            if not isinstance(lease_record, dict) or digest(lease_record) != row.get("lease_record_sha256"):
                raise SuccessorInterfaceBlocked("PREFIX_LEASE_RECORD_BINDING_MISMATCH:" + row["date"])
            date_state = lease_record.get("dates", {}).get(row["date"], {})
            account = lease_record.get("accounting", {}).get(row["date"])
            if (date_state.get("state") != "COMPLETE_ACCEPTED" or not isinstance(account, dict) or
                    account.get("receipt_sha256") != row["receipt_sha256"] or
                    account.get("checkpoint_generation") != row["date_checkpoint_generation"]):
                raise SuccessorInterfaceBlocked("PREFIX_LEASE_ACCOUNTING_MISMATCH:" + row["date"])
            checkpoint = _read_json(Path(row["checkpoint_path"]), "PREFIX_CHECKPOINT_INVALID")
            checkpoint_row = checkpoint.get("dates", {}).get(row["date"])
            if (not isinstance(checkpoint_row, dict) or checkpoint_row.get("state") != "COMPLETE_ACCEPTED" or
                    checkpoint_row.get("receipt_sha256") != row["receipt_sha256"] or
                    Path(checkpoint_row.get("bundle", "")).resolve() != Path(row["bundle_path"]).resolve() or
                    checkpoint.get("generation") != row["checkpoint_generation"]):
                raise SuccessorInterfaceBlocked("PREFIX_CHECKPOINT_ACCEPTANCE_MISMATCH:" + row["date"])
            receipt = _read_json(Path(row["receipt_path"]), "PREFIX_RECEIPT_INVALID")
            bundle = Path(row["bundle_path"]).resolve()
            accepted_root = (repo / "artifacts/historical_recovery/stage02_to_stage13_v100/g536" /
                             row["batch_id"] / "accepted" / row["date"]).resolve()
            if (receipt.get("decision_date") != row["date"] or
                    receipt.get("execution_mode") != "PRODUCTION_SINGLE_PASS_ORACLE_VERIFIED" or
                    not bundle.is_relative_to(accepted_root) or
                    Path(row["receipt_path"]).resolve() != bundle / "acceptance_receipt.json" or
                    row.get("accounting_receipt_sha256") != row["receipt_sha256"] or
                    receipt.get("core_sha256") != row["source_identity"].get("core_sha256") or
                    receipt.get("manifest_sha256") != row["source_identity"].get("manifest_sha256") or
                    receipt.get("qualification_package_sha256") != row["source_identity"].get("qualification_package_sha256") or
                    receipt.get("storage_policy_sha256") != row["source_identity"].get("storage_policy_sha256") or
                    not isinstance(receipt.get("required_checks"), dict) or
                    not receipt["required_checks"] or not all(v is True for v in receipt["required_checks"].values())):
                raise SuccessorInterfaceBlocked("PREFIX_RECEIPT_ACCEPTANCE_INVALID:" + row["date"])
    return {
        "proof_path": str(proof_file), "proof_sha256": PROOF_SHA256,
        "prefix_sha256": PREFIX_SHA256, "accepted_date_count": 443,
        "first_date": entries[0]["date"], "last_date": entries[-1]["date"],
        "source_binding_count": SOURCE_BINDING_COUNT,
        "source_bindings_sha256": SOURCE_BINDINGS_SHA256,
        "referenced_control_records_verified": len(checked) + len({row["lease_id"] for row in entries}),
        "sealed_payloads_rehashed": False,
        "outputs_copied": False, "lease_ownership_transferred": False,
    }


def open_accepted_prefix_view(*, repo_root: Path, proof_path: Path,
                              source_pins: dict[str, str],
                              storage_state_path: Path) -> dict[str, Any]:
    """Read-only controller view of the inherited accepted prefix.

    The original receipt/lease/checkpoint identities remain the accounting
    authority. The returned rows are references only and must never be added
    to the successor lease's date ledger or checkpoint.
    """
    verified = verify_prefix_evidence(repo_root=repo_root, proof_path=proof_path,
        source_pins=source_pins, storage_state_path=storage_state_path)
    proof = _read_json(Path(proof_path), "PREFIX_PROOF_INVALID")
    rows = [{key: row[key] for key in (
        "date", "batch_id", "lease_id", "lease_record_sha256", "batch_manifest_path",
        "batch_manifest_sha256", "checkpoint_path", "checkpoint_file_sha256",
        "checkpoint_generation", "accounting_receipt_sha256", "bundle_path",
        "receipt_path", "receipt_sha256", "source_identity")}
        for row in proof["entries"]]
    return {
        "format": VIEW_FORMAT, "inherited": rows,
        "accepted_date_count": verified["accepted_date_count"],
        "first_date": verified["first_date"], "last_date": verified["last_date"],
        "prefix_sha256": verified["prefix_sha256"],
        "source_binding_count": verified["source_binding_count"],
        "source_bindings_sha256": verified["source_bindings_sha256"],
        "lease_owned": False, "successor_accounting_includes_prefix": False,
        "successor_checkpoint_contains_prefix": False,
        "outputs_copied": False, "sealed_payloads_rehashed": False,
    }


def create_prefix_reference(*, repo_root: Path, proof_path: Path,
                            source_pins: dict[str, str], storage_state_path: Path,
                            destination: Path,
                            fixture_root: Path,
                            inject=lambda _stage: None) -> dict[str, Any]:
    """Create an interruption-safe reference record in an isolated fixture.

    The fixture-root restriction is deliberate: registry/policy/permit
    acceptance is outstanding, so a production path is not writable here.
    """
    fixture = Path(fixture_root).resolve()
    target = Path(destination).resolve()
    if not any(parent.name == ".isolated" for parent in fixture.parents) or target == fixture or fixture not in target.parents:
        raise SuccessorInterfaceBlocked("FIXTURE_ROOT_REQUIRED")
    verified = verify_prefix_evidence(repo_root=repo_root, proof_path=proof_path,
                                      source_pins=source_pins, storage_state_path=storage_state_path)
    proof = _read_json(Path(proof_path), "PREFIX_PROOF_INVALID")
    dates = []
    for row in proof["entries"]:
        dates.append({key: row[key] for key in (
            "date", "batch_id", "batch_manifest_path", "batch_manifest_sha256",
            "batch_plan_sha256", "lease_id", "lease_record_sha256", "lease_archive_path",
            "lease_archive_file_sha256", "checkpoint_path", "checkpoint_file_sha256",
            "checkpoint_generation", "date_checkpoint_generation", "accounting_receipt_sha256",
            "bundle_path", "receipt_path", "receipt_sha256", "source_identity")})
    body = {
        "format": REFERENCE_FORMAT, "classification": "INHERITED_COMPLETE_ACCEPTED_REFERENCE_ONLY",
        "proof_path": str(Path(proof_path).resolve()), "proof_sha256": verified["proof_sha256"],
        "prefix_sha256": PREFIX_SHA256, "parent_plan_sha256": exception.PARENT_PLAN_SHA256,
        "source_binding_count": SOURCE_BINDING_COUNT,
        "source_bindings_sha256": SOURCE_BINDINGS_SHA256,
        "accepted_date_count": 443, "accepted_dates": [row["date"] for row in dates],
        "dates": dates, "accounting_owner": "ORIGINAL_ACCEPTED_LEASES",
        "successor_lease_owns_prefix": False, "successor_accounting_includes_prefix": False,
        "successor_checkpoint_contains_prefix": False, "outputs_copied": False,
        "sealed_payloads_rehashed": False, "reconstruction_executed": False,
        "referenced_control_records_verified": verified["referenced_control_records_verified"],
    }
    body["record_sha256"] = digest(body)
    envelope = {"prefix_reference": body, "sha256": digest(body)}
    raw = canonical(envelope) + b"\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = target.with_name("." + target.name + "." + hashlib.sha256(raw).hexdigest() + ".pending")
    if target.exists():
        if target.read_bytes() != raw:
            raise SuccessorInterfaceBlocked("PREFIX_REFERENCE_CONFLICT")
        return {**envelope, "reused": True}
    if pending.exists():
        if pending.read_bytes() != raw:
            raise SuccessorInterfaceBlocked("PREFIX_REFERENCE_PENDING_CORRUPT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        inject("after_pending_fsync")
    try:
        os.link(pending, target)
    except FileExistsError:
        if target.read_bytes() != raw:
            raise SuccessorInterfaceBlocked("PREFIX_REFERENCE_CONCURRENT_CONFLICT")
    inject("after_atomic_link")
    if target.read_bytes() != raw:
        raise SuccessorInterfaceBlocked("PREFIX_REFERENCE_READBACK_MISMATCH")
    return {**envelope, "reused": False}


def verify_prefix_reference(path: Path, *, source_pins: dict[str, str]) -> dict[str, Any]:
    envelope = _read_json(Path(path), "PREFIX_REFERENCE_INVALID")
    body = envelope.get("prefix_reference")
    if (not isinstance(body, dict) or envelope.get("sha256") != digest(body) or
            body.get("record_sha256") != digest({k: v for k, v in body.items() if k != "record_sha256"}) or
            body.get("format") != REFERENCE_FORMAT or
            body.get("classification") != "INHERITED_COMPLETE_ACCEPTED_REFERENCE_ONLY" or
            body.get("accepted_date_count") != 443 or len(body.get("dates", [])) != 443 or
            body.get("accepted_dates") != [row.get("date") for row in body.get("dates", [])] or
            body.get("accepted_dates", [])[-1:] != ["2023-06-26"] or
            body.get("parent_plan_sha256") != exception.PARENT_PLAN_SHA256 or
            body.get("source_binding_count") != SOURCE_BINDING_COUNT or
            body.get("source_bindings_sha256") != SOURCE_BINDINGS_SHA256 or
            body.get("successor_lease_owns_prefix") is not False or
            body.get("successor_accounting_includes_prefix") is not False or
            body.get("successor_checkpoint_contains_prefix") is not False or
            body.get("outputs_copied") is not False):
        raise SuccessorInterfaceBlocked("PREFIX_REFERENCE_BINDING_INVALID")
    if len(source_pins) != SOURCE_BINDING_COUNT or digest(source_pins) != SOURCE_BINDINGS_SHA256:
        raise SuccessorInterfaceBlocked("SOURCE_BINDING_SET_INVALID")
    return {"prefix_reference": body, "sha256": envelope["sha256"], "reused": True}


def build_history_view(*, prefix_reference_path: Path, source_pins: dict[str, str],
                       lease_id: str, lease: dict[str, Any], checkpoint: dict[str, Any],
                       now_epoch: int | None = None) -> dict[str, Any]:
    """Join ancestry with a lease-native checkpoint without merging ownership."""
    prefix = verify_prefix_reference(prefix_reference_path, source_pins=source_pins)["prefix_reference"]
    permit = lease.get("permit", {})
    owned_dates = sorted(checkpoint.get("dates", {}).keys())
    inherited = set(prefix["accepted_dates"])
    allowed = set(permit.get("dates", []))
    status = lease.get("status")
    accounting = lease.get("accounting", {})
    now = int(time.time()) if now_epoch is None else now_epoch
    if (not lease_id or status not in ("RUNNING", "BETWEEN_DATES", "CLOSED") or
            permit.get("scope") != "BOUNDED_BATCH" or
            lease.get("permit_sha256") != digest(permit) or
            not isinstance(permit.get("expires_epoch"), int) or
            (status != "CLOSED" and permit["expires_epoch"] <= now) or
            (status in ("RUNNING", "BETWEEN_DATES") and lease.get("owner") != process_identity()) or
            not allowed or not set(owned_dates).issubset(allowed) or inherited.intersection(allowed) or
            inherited.intersection(owned_dates)):
        raise SuccessorInterfaceBlocked("SUCCESSOR_LEASE_OR_DATE_SCOPE_INVALID")
    if set(accounting) != set(owned_dates):
        raise SuccessorInterfaceBlocked("SUCCESSOR_ACCOUNTING_CHECKPOINT_SET_MISMATCH")
    for date in owned_dates:
        entry = checkpoint["dates"][date]
        account = accounting.get(date)
        if (entry.get("state") != "COMPLETE_ACCEPTED" or not isinstance(account, dict) or
                entry.get("receipt_sha256") != account.get("receipt_sha256")):
            raise SuccessorInterfaceBlocked("SUCCESSOR_NATIVE_ACCEPTANCE_MISMATCH:" + date)
        bundle = Path(entry.get("bundle", "")).resolve()
        owned_root = Path(lease.get("owned_root", "")).resolve()
        receipt = bundle / "acceptance_receipt.json"
        if (not bundle.is_relative_to(owned_root / "accepted" / date) or
                not receipt.is_file() or receipt.is_symlink() or
                _physical_sha(receipt) != account["receipt_sha256"]):
            raise SuccessorInterfaceBlocked("SUCCESSOR_RECEIPT_REFERENCE_INVALID:" + date)
    body = {
        "format": VIEW_FORMAT, "inherited": {
            "dates": prefix["accepted_dates"], "count": prefix["accepted_date_count"],
            "reference_sha256": verify_prefix_reference(prefix_reference_path, source_pins=source_pins)["sha256"],
            "accounting_owner": "ORIGINAL_ACCEPTED_LEASES", "lease_owned": False,
            "native_checkpoint_entries": False,
        },
        "successor_owned": {
            "lease_id": lease_id, "dates": owned_dates, "count": len(owned_dates),
            "permit_dates": sorted(allowed), "checkpoint_generation": checkpoint.get("generation"),
            "native_checkpoint_entries": True,
        },
        "effective_accepted_dates": sorted(inherited.union(owned_dates)),
        "overlap_count": len(inherited.intersection(owned_dates)),
    }
    body["sha256"] = digest(body)
    return body


def accept_successor_date(controller: Any, *, lease: str, date: str,
                          marker: Path, proof: dict[str, Any]) -> Any:
    """Route a real successor marker through untouched original v103 acceptance.

    This is intentionally not a fixture adapter: test lifecycle subclasses,
    worker callbacks, and injected validators are rejected. Permit and
    exceptional-decision approval remain external, mandatory admission gates.
    """
    from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as v103
    from tools.workflow.historical_replay import production_storage_governed_recovery_lifecycle_v100 as lifecycle
    if (type(controller) is not v103.BatchController or
            controller.life_factory is not v103.DateOwnedScratchRecoveryLifecycle or
            controller.worker_runner is not v103.fresh_worker or
            controller.select is not v103.base.GovernedRecoveryLifecycle.frozen_selection):
        raise SuccessorInterfaceBlocked("ORIGINAL_PRODUCTION_CONTROLLER_REQUIRED")
    manifest = controller.m
    plan = manifest.get("plan", {})
    permit = plan.get("permit", {})
    permit_sha = digest(permit)
    if (manifest.get("phase") != "RUNNING" or manifest.get("lease") != lease or
            manifest.get("plan_sha256") != digest(plan) or
            plan.get("permit_sha256") != permit_sha or
            permit.get("controller_sha256") != sha(Path(v103.__file__)) or
            permit.get("scope") != "BOUNDED_BATCH" or
            permit.get("dates") != plan.get("dates") or
            permit.get("expires_epoch", 0) <= time.time()):
        raise SuccessorInterfaceBlocked("SUCCESSOR_PLAN_OR_PERMIT_BINDING_INVALID")
    manifest_path = Path(controller.path)
    if not manifest_path.is_file() or v103.load_manifest(manifest_path) != manifest:
        raise SuccessorInterfaceBlocked("SUCCESSOR_CONTROLLER_MANIFEST_NOT_DURABLE")
    for relative, expected in plan.get("source_pins", {}).items():
        source = (Path(v103.ROOT) / relative).resolve()
        if not source.is_relative_to(Path(v103.ROOT).resolve()) or not source.is_file() or _physical_sha(source) != expected:
            raise SuccessorInterfaceBlocked("SUCCESSOR_SOURCE_BINDING_CHANGED:" + relative)
    state = controller.g.snapshot()
    owner_lease = state.get("leases", {}).get(lease)
    if (not isinstance(owner_lease, dict) or owner_lease.get("active_date") != date or
            owner_lease.get("status") not in ("RUNNING", "BETWEEN_DATES") or
            owner_lease.get("owner") != process_identity() or
            owner_lease.get("permit") != permit or owner_lease.get("permit_sha256") != permit_sha or
            date not in plan.get("dates", [])):
        raise SuccessorInterfaceBlocked("SUCCESSOR_DATE_NOT_ACTIVE_UNDER_LEASE")
    # Call the original controller's qualified acceptance path. That path
    # performs the original lifecycle result, archive, reader, publish, receipt,
    # accounting, checkpoint, and cleanup checks.
    return controller.accept_worker(lease, date, Path(marker), proof)
