"""Fixture-only candidate for a separately numbered June 27 exception.

This module cannot write production admission state, issue permits, update the
accepted controller, or launch historical work. Its receipt and prefix-import
helpers are development artifacts pending policy/source acceptance.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid

from tools.workflow.governance import signalforge_exception_decision_extension_candidate_v101 as decision_api


DATE = "2023-06-27"
CONTINUATION = "sustain103"
BATCH_ID = "sustain103_0056"
LEASE_ID = "2b50fecb297b4d40bceb468eda1d5284"
PARENT_PLAN_SHA256 = "b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c"
FAILED_ATTEMPT_ID = "b6d0a70da88a4888903ee5d6734b9158"
FAILED_STOP_SHA256 = "d0af399b69543920cfb212158ba7a9b72be7a725c6af056d2cef8de078ee1adb"
SOURCE_BINDINGS_SHA256 = "ff268c60785520caf0ad1089590ff6c593a50ccfb4bf7eb7e8a44edab85ff457"
SOURCE_BINDING_COUNT = 73
ACCEPTED_PREFIX_SHA256 = "807ff9d26d035576233148a2b581ca31bf343303f49b0954b3a518cc7ea17215"
ACCEPTED_PREFIX = ("2023-06-21", "2023-06-23", "2023-06-26")
ACCEPTED_RECEIPTS = {
    "2023-06-21": "9c4f3a06dd619c9e0d5b103d536d76477add480a2b340c219add2610578c0e57",
    "2023-06-23": "639b1337f9225538ea887632177c52ec3feb998988df38cbb44a9bba0a5eb054",
    "2023-06-26": "ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a",
}
REMAINING_BATCH_DATES = ("2023-06-27", "2023-06-28", "2023-06-29", "2023-06-30", "2023-07-03")
FORMAT = "SUSTAIN103_JUNE27_EXCEPTIONAL_ATTEMPT_CANDIDATE_V100"
PREFIX_PROOF_FORMAT = "SUSTAIN103_ACCEPTED_PREFIX_PHYSICAL_PROOF_V100"


class ExceptionBlocked(RuntimeError):
    pass


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def bundle_inventory(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ExceptionBlocked("PREFIX_BUNDLE_SYMLINK_FORBIDDEN")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = file_sha(path)
    if not result:
        raise ExceptionBlocked("PREFIX_BUNDLE_EMPTY")
    return result


def verify_accepted_prefix_live(*, repo_root: Path, parent_manifest_path: Path,
                                storage_state_path: Path, checkpoint_root: Path,
                                expected_parent_plan_sha256: str = PARENT_PLAN_SHA256) -> dict:
    """Read-only verification of the accepted sustain103 prefix.

    This intentionally hashes acceptance receipts and governance manifests only.
    It does not walk/hash the sealed stage-output archives, copy them, or treat a
    reference manifest as a new lease checkpoint or accounting record.
    """
    repo = Path(repo_root).resolve()
    parent_path = Path(parent_manifest_path).resolve()
    storage_path = Path(storage_state_path).resolve()
    cp_root = Path(checkpoint_root).resolve()

    def read_envelope(path: Path) -> tuple[dict, dict]:
        if not path.is_file() or path.is_symlink():
            raise ExceptionBlocked("PREFIX_GOVERNANCE_ENVELOPE_MISSING_OR_LINKED")
        envelope = json.loads(path.read_text(encoding="utf-8-sig"))
        body = envelope.get("manifest")
        if not isinstance(body, dict) or envelope.get("sha256") != digest(body):
            raise ExceptionBlocked("PREFIX_GOVERNANCE_ENVELOPE_HASH_INVALID")
        return envelope, body

    parent_envelope, parent = read_envelope(parent_path)
    if parent.get("plan_sha256") != expected_parent_plan_sha256 or \
            digest(parent.get("plan", {})) != expected_parent_plan_sha256:
        raise ExceptionBlocked("PREFIX_PARENT_PLAN_BINDING_CHANGED")
    parent_pins = parent.get("plan", {}).get("source_pins")
    if not isinstance(parent_pins, dict) or len(parent_pins) != SOURCE_BINDING_COUNT or \
            digest(parent_pins) != SOURCE_BINDINGS_SHA256:
        raise ExceptionBlocked("PREFIX_SOURCE_BINDING_SET_CHANGED")
    parent_completed = parent.get("completed")
    if not isinstance(parent_completed, dict) or len(parent_completed) != 440:
        raise ExceptionBlocked("PREFIX_PARENT_ACCEPTED_COUNT_CHANGED")
    listed_batches = {str(Path(item).resolve()) for item in parent.get("batches", [])}
    if len(listed_batches) != len(parent.get("batches", [])) or len(listed_batches) != 56:
        raise ExceptionBlocked("PREFIX_PARENT_BATCH_INDEX_INVALID")

    storage_envelope = json.loads(storage_path.read_text(encoding="utf-8-sig"))
    storage_state = storage_envelope.get("state")
    if not isinstance(storage_state, dict):
        raise ExceptionBlocked("PREFIX_STORAGE_STATE_MISSING")
    if storage_envelope.get("sha256") != digest(storage_state):
        raise ExceptionBlocked("PREFIX_STORAGE_STATE_HASH_INVALID")
    current_leases = storage_state.get("leases", {})
    if not isinstance(current_leases, dict):
        raise ExceptionBlocked("PREFIX_STORAGE_LEASE_INDEX_INVALID")

    closed_root = storage_path.parent / "closed_leases"
    closed_by_id: dict[str, tuple[Path, dict]] = {}
    if closed_root.is_dir():
        for archive_path in closed_root.glob("*.json"):
            if archive_path.is_symlink():
                raise ExceptionBlocked("PREFIX_CLOSED_LEASE_LINKED")
            archive = json.loads(archive_path.read_text(encoding="utf-8-sig"))
            lease_id = archive.get("lease_id")
            lease = archive.get("lease")
            if not isinstance(lease_id, str) or not isinstance(lease, dict):
                continue
            if archive.get("lease_sha256") != digest(lease):
                raise ExceptionBlocked("PREFIX_CLOSED_LEASE_HASH_INVALID:" + lease_id)
            if archive_path.name != lease_id + "_" + digest(lease) + ".json":
                raise ExceptionBlocked("PREFIX_CLOSED_LEASE_FILENAME_BINDING_INVALID:" + lease_id)
            if lease_id in closed_by_id:
                raise ExceptionBlocked("PREFIX_DUPLICATE_CLOSED_LEASE:" + lease_id)
            closed_by_id[lease_id] = (archive_path, archive)

    cache: dict[Path, tuple[dict, dict]] = {}
    entries: dict[str, dict] = {}
    identity_values: set[tuple[str, str, str, str]] = set()

    def verify_date(date: str, parent_row: dict, batch_path: Path,
                    batch: dict, *, allow_active_lease: bool = False) -> None:
        if date in entries:
            raise ExceptionBlocked("PREFIX_DUPLICATE_DATE:" + date)
        if batch.get("plan", {}).get("source_pins") != parent_pins or \
                batch.get("plan_sha256") != digest(batch.get("plan", {})):
            raise ExceptionBlocked("PREFIX_BATCH_SOURCE_OR_PLAN_BINDING_CHANGED:" + date)
        completed = batch.get("completed", {}).get(date)
        if not isinstance(completed, dict):
            raise ExceptionBlocked("PREFIX_BATCH_DATE_NOT_COMPLETE:" + date)
        if parent_row and completed.get("receipt_sha256") != parent_row.get("receipt_sha256"):
            raise ExceptionBlocked("PREFIX_PARENT_CHILD_RECEIPT_MISMATCH:" + date)

        bundle = Path(completed.get("bundle", "")).resolve()
        accepted_root = (repo / "artifacts" / "historical_recovery" /
                         "stage02_to_stage13_v100" / "g536" / batch_path.parent.name /
                         "accepted" / date).resolve()
        if not bundle.is_relative_to(accepted_root) or not bundle.is_dir() or bundle.is_symlink():
            raise ExceptionBlocked("PREFIX_ACCEPTED_BUNDLE_SCOPE_INVALID:" + date)
        receipt_path = bundle / "acceptance_receipt.json"
        if not receipt_path.is_file() or receipt_path.is_symlink():
            raise ExceptionBlocked("PREFIX_RECEIPT_MISSING_OR_LINKED:" + date)
        raw = receipt_path.read_bytes()
        receipt_sha256 = hashlib.sha256(raw).hexdigest()
        if receipt_sha256 != completed.get("receipt_sha256"):
            raise ExceptionBlocked("PREFIX_RECEIPT_HASH_MISMATCH:" + date)
        receipt = json.loads(raw)
        checks = receipt.get("required_checks")
        if receipt.get("decision_date") != date or not isinstance(checks, dict) or \
                not checks or not all(value is True for value in checks.values()):
            raise ExceptionBlocked("PREFIX_RECEIPT_ACCEPTANCE_CONTRACT_INVALID:" + date)
        identity = (receipt.get("core_sha256", ""), receipt.get("manifest_sha256", ""),
                    receipt.get("qualification_package_sha256", ""),
                    receipt.get("storage_policy_sha256", ""))
        if not all(identity) or receipt.get("execution_mode") != "PRODUCTION_SINGLE_PASS_ORACLE_VERIFIED":
            raise ExceptionBlocked("PREFIX_RECEIPT_SOURCE_IDENTITY_INVALID:" + date)
        identity_values.add(identity)

        lease_id = batch.get("lease")
        lease = current_leases.get(lease_id)
        lease_archive_path = None
        if lease is None or (lease.get("status") == "CLOSED" and not lease.get("accounting")):
            archived = closed_by_id.get(lease_id)
            if archived:
                lease_archive_path, archive = archived
                lease = archive["lease"]
        if not isinstance(lease, dict):
            raise ExceptionBlocked("PREFIX_LEASE_EVIDENCE_MISSING:" + date)
        date_state = lease.get("dates", {}).get(date, {})
        accounting = lease.get("accounting", {}).get(date)
        if date_state.get("state") != "COMPLETE_ACCEPTED" or not isinstance(accounting, dict):
            raise ExceptionBlocked("PREFIX_ACCOUNTING_OR_ATTEMPT_NOT_ACCEPTED:" + date)
        if accounting.get("receipt_sha256") != receipt_sha256 or \
                accounting.get("actual_retained_bytes") != completed.get("actual_retained_bytes") or \
                accounting.get("actual_owned_allocated_bytes") != completed.get("actual_owned_allocated_bytes"):
            raise ExceptionBlocked("PREFIX_ACCOUNTING_BINDING_MISMATCH:" + date)

        ledger_path = cp_root / batch_path.parent.name / "recovery_ledger_v100.json"
        if not ledger_path.is_file() or ledger_path.is_symlink():
            raise ExceptionBlocked("PREFIX_CHECKPOINT_MISSING:" + date)
        ledger = json.loads(ledger_path.read_text(encoding="utf-8-sig"))
        checkpoint = ledger.get("dates", {}).get(date)
        generation = ledger.get("generation")
        if not isinstance(generation, int) or not isinstance(checkpoint, dict) or \
                checkpoint.get("state") != "COMPLETE_ACCEPTED" or \
                checkpoint.get("receipt_sha256") != receipt_sha256 or \
                Path(checkpoint.get("bundle", "")).resolve() != bundle or \
                not isinstance(accounting.get("checkpoint_generation"), int) or \
                accounting["checkpoint_generation"] > generation:
            raise ExceptionBlocked("PREFIX_CHECKPOINT_BINDING_MISMATCH:" + date)

        entries[date] = {
            "date": date,
            "batch_id": batch_path.parent.name,
            "batch_manifest_path": str(batch_path),
            "batch_manifest_sha256": file_sha(batch_path),
            "batch_plan_sha256": batch.get("plan_sha256"),
            "lease_id": lease_id,
            "lease_record_sha256": digest(lease),
            "lease_archive_path": str(lease_archive_path) if lease_archive_path else None,
            "lease_archive_file_sha256": file_sha(lease_archive_path) if lease_archive_path else None,
            "checkpoint_path": str(ledger_path),
            "checkpoint_file_sha256": file_sha(ledger_path),
            "checkpoint_generation": generation,
            "date_checkpoint_generation": accounting["checkpoint_generation"],
            "accounting_receipt_sha256": accounting["receipt_sha256"],
            "bundle_path": str(bundle),
            "receipt_path": str(receipt_path),
            "receipt_sha256": receipt_sha256,
            "source_identity": {
                "core_sha256": identity[0], "manifest_sha256": identity[1],
                "qualification_package_sha256": identity[2], "storage_policy_sha256": identity[3],
            },
        }

    for date, parent_row in sorted(parent_completed.items()):
        batch_path = Path(parent_row.get("batch", "")).resolve()
        if str(batch_path) not in listed_batches:
            raise ExceptionBlocked("PREFIX_PARENT_BATCH_REFERENCE_UNBOUND:" + date)
        if not batch_path.is_relative_to(repo / "artifacts" / "current_run" /
                                         "536_capacity_capped_production_recovery_batch_v100" / "batches"):
            raise ExceptionBlocked("PREFIX_BATCH_PATH_OUT_OF_SCOPE:" + date)
        if batch_path not in cache:
            cache[batch_path] = read_envelope(batch_path)
        _, batch = cache[batch_path]
        verify_date(date, parent_row, batch_path, batch)

    batch_path = (repo / "artifacts" / "current_run" /
                  "536_capacity_capped_production_recovery_batch_v100" /
                  "batches" / "sustain103_0056" / "batch_manifest.json").resolve()
    if batch_path not in cache:
        cache[batch_path] = read_envelope(batch_path)
    _, batch = cache[batch_path]
    for date in sorted(batch.get("completed", {})):
        if date not in entries:
            verify_date(date, None, batch_path, batch, allow_active_lease=True)

    ordered_dates = sorted(entries)
    if len(entries) != 443 or len(set(ordered_dates)) != 443:
        raise ExceptionBlocked("PREFIX_ACCEPTED_DATE_COUNT_INVALID")
    if len(identity_values) != 1:
        raise ExceptionBlocked("PREFIX_SOURCE_IDENTITY_DIVERGENCE")
    return {
        "format": PREFIX_PROOF_FORMAT,
        "authority": "read-only references to existing COMPLETE_ACCEPTED evidence",
        "parent_manifest_path": str(parent_path),
        "parent_manifest_file_sha256": file_sha(parent_path),
        "parent_plan_sha256": expected_parent_plan_sha256,
        "source_binding_count": len(parent_pins),
        "source_bindings_sha256": digest(parent_pins),
        "accepted_date_count": len(entries),
        "accepted_dates": ordered_dates,
        "source_identity": {
            "core_sha256": next(iter(identity_values))[0],
            "manifest_sha256": next(iter(identity_values))[1],
            "qualification_package_sha256": next(iter(identity_values))[2],
            "storage_policy_sha256": next(iter(identity_values))[3],
        },
        "entries": [entries[date] for date in ordered_dates],
        "prefix_sha256": digest([entries[date] for date in ordered_dates]),
        "outputs_copied": False,
        "reconstruction_executed": False,
        "new_lease_checkpoint_created": False,
        "controller_accepted": False,
    }


def import_accepted_prefix_references_fixture(proof: dict, *, repo_root: Path,
                                              parent_manifest_path: Path,
                                              storage_state_path: Path,
                                              checkpoint_root: Path,
                                              new_lineage_root: Path,
                                              fixture_root: Path, fixture_mode: bool = False,
                                              inject=lambda _stage: None) -> dict:
    """Atomically record read-only prefix ancestry in an isolated lineage.

    The manifest is not a new lease checkpoint, accounting entry, publication,
    or controller acceptance. The original accepted bundles remain in place.
    """
    root = Path(new_lineage_root).resolve()
    fixture = Path(fixture_root).resolve()
    if not fixture_mode or fixture not in root.parents or \
            not any(parent.name == ".isolated" for parent in root.parents):
        raise ExceptionBlocked("FIXTURE_MODE_REQUIRED")
    verified = verify_accepted_prefix_live(
        repo_root=repo_root, parent_manifest_path=parent_manifest_path,
        storage_state_path=storage_state_path, checkpoint_root=checkpoint_root)
    if proof != verified:
        raise ExceptionBlocked("PREFIX_PROOF_NO_LONGER_MATCHES_DURABLE_EVIDENCE")
    if proof.get("format") != PREFIX_PROOF_FORMAT or \
            proof.get("parent_plan_sha256") != PARENT_PLAN_SHA256 or \
            proof.get("source_bindings_sha256") != SOURCE_BINDINGS_SHA256:
        raise ExceptionBlocked("PREFIX_PROOF_BINDING_INVALID")
    entries = proof.get("entries")
    if not isinstance(entries, list) or len(entries) != 443 or \
            proof.get("accepted_date_count") != 443 or \
            proof.get("prefix_sha256") != digest(entries):
        raise ExceptionBlocked("PREFIX_PROOF_DIGEST_OR_COUNT_INVALID")
    dates = [entry.get("date") for entry in entries]
    if dates != sorted(set(dates)) or dates != proof.get("accepted_dates") or \
            dates[-1] != "2023-06-26":
        raise ExceptionBlocked("PREFIX_PROOF_DATE_ORDER_INVALID")
    for entry in entries:
        receipt_path = Path(entry["receipt_path"])
        batch_path = Path(entry["batch_manifest_path"])
        checkpoint_path = Path(entry["checkpoint_path"])
        if file_sha(receipt_path) != entry["receipt_sha256"] or \
                file_sha(batch_path) != entry["batch_manifest_sha256"] or \
                file_sha(checkpoint_path) != entry["checkpoint_file_sha256"]:
            raise ExceptionBlocked("PREFIX_EVIDENCE_CHANGED:" + entry["date"])
        archive_path = entry.get("lease_archive_path")
        if archive_path and file_sha(Path(archive_path)) != entry.get("lease_archive_file_sha256"):
            raise ExceptionBlocked("PREFIX_LEASE_ARCHIVE_CHANGED:" + entry["date"])
    body = {
        "format": "SUSTAIN103_ACCEPTED_PREFIX_REFERENCE_IMPORT_V100",
        "state": "REFERENCE_ONLY_NOT_ACCEPTED",
        "parent_plan_sha256": PARENT_PLAN_SHA256,
        "source_binding_count": SOURCE_BINDING_COUNT,
        "source_bindings_sha256": SOURCE_BINDINGS_SHA256,
        "accepted_date_count": len(entries),
        "accepted_dates": dates,
        "prefix_proof_sha256": proof["prefix_sha256"],
        "entries": entries,
        "stage_outputs_copied": False,
        "historical_reconstruction_executed": False,
        "new_lease_checkpoint_created": False,
        "new_lease_accounting_created": False,
        "controller_accepted": False,
    }
    body["record_sha256"] = digest(body)
    envelope = {"reference_import": body, "sha256": digest(body)}
    path = root / "accepted_prefix_reference_import_v100.json"
    raw = canonical(envelope) + b"\n"
    root.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = json.loads(path.read_bytes())
        if existing != envelope:
            raise ExceptionBlocked("CONFLICTING_PREFIX_REFERENCE_IMPORT_EXISTS")
        return {**existing, "reused_existing_import": True}
    pending = root / (".accepted_prefix_reference_import." + hashlib.sha256(raw).hexdigest() + ".pending")
    if pending.exists():
        if pending.read_bytes() != raw:
            raise ExceptionBlocked("PREFIX_IMPORT_PENDING_EVIDENCE_CORRUPT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        inject("after_pending_fsync")
    try:
        os.link(pending, path)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ExceptionBlocked("CONFLICTING_PREFIX_REFERENCE_IMPORT_EXISTS")
    inject("after_atomic_publish")
    if json.loads(path.read_bytes()) != envelope:
        raise ExceptionBlocked("PREFIX_IMPORT_READBACK_MISMATCH")
    return envelope


def verify_live_processes(lease: dict, process_identity) -> None:
    owner = lease.get("owner") or {}
    if owner.get("pid"):
        if not isinstance(owner.get("start"), (str, int)):
            raise ExceptionBlocked("CONTROLLER_IDENTITY_INCOMPLETE")
        current = process_identity(owner["pid"])
        if current is not None and current.get("start") == owner["start"]:
            raise ExceptionBlocked("CONTROLLER_STILL_OWNED")
    workers = lease.get("workers", [])
    if not isinstance(workers, list):
        raise ExceptionBlocked("WORKER_REGISTRATION_CORRUPT")
    for identity in workers:
        if not isinstance(identity, dict):
            raise ExceptionBlocked("WORKER_REGISTRATION_CORRUPT")
        if identity.get("pid"):
            if not isinstance(identity.get("start"), (str, int)):
                raise ExceptionBlocked("WORKER_IDENTITY_INCOMPLETE")
            current = process_identity(identity["pid"])
            if current is not None and current.get("start") == identity["start"]:
                raise ExceptionBlocked("WORKER_STILL_OWNED")


def validate_legacy_context(context: dict, *, process_identity, expected_hashes: dict[str, str]) -> dict:
    """Fail-closed validation; UNKNOWN_PHASE is preserved as a positive fact."""
    parent, batch, lease = (context[k] for k in ("parent", "batch", "lease"))
    attempt = lease.get("dates", {}).get(DATE, {})
    require = lambda condition, reason: None if condition else (_ for _ in ()).throw(ExceptionBlocked(reason))
    require(parent.get("phase") == "FAILED_BLOCKED" and
            parent.get("plan_sha256") == PARENT_PLAN_SHA256 and
            parent.get("active_batch") == context.get("batch_manifest_path"), "ORIGINAL_PARENT_BINDING_CHANGED")
    require(batch.get("phase") == "FAILED_BLOCKED" and batch.get("active_date") == DATE and
            batch.get("lease") == LEASE_ID and batch.get("plan_sha256") == context.get("batch_plan_sha256"),
            "ORIGINAL_BATCH_BINDING_CHANGED")
    require(lease.get("run_id") == "capacity_capped_v100_sustain103_0056" and
            lease.get("status") == "FAILED_BLOCKED" and lease.get("active_date") is None,
            "ORIGINAL_LEASE_BINDING_CHANGED")
    require(attempt.get("attempt_id") == FAILED_ATTEMPT_ID and attempt.get("attempts") == 1 and
            attempt.get("state") == "FAILED_BLOCKED", "ORIGINAL_ATTEMPT_CHANGED")
    permit = lease.get("permit", {})
    require(permit.get("max_attempts") == 1 and permit.get("retry_dates") == [], "ORIGINAL_ATTEMPT_POLICY_CHANGED")
    require(context.get("legacy_phase") == "UNKNOWN_PHASE", "LEGACY_PHASE_RECLASSIFICATION_FORBIDDEN")
    require(context.get("stop_sha256") == FAILED_STOP_SHA256, "STOP_EVIDENCE_CHANGED")
    require(context.get("failure_class") == "ModuleNotFoundError" and
            "zstandard" in str(context.get("failure_detail", "")), "FAILURE_CLASS_UNSUPPORTED")
    require(context.get("registered_worker_sha256") == digest(lease.get("workers", [])),
            "WORKER_REGISTRATION_EVIDENCE_CHANGED")
    require(context.get("source_binding_count") == SOURCE_BINDING_COUNT and
            context.get("source_bindings_sha256") == SOURCE_BINDINGS_SHA256 and
            expected_hashes == context.get("source_hashes"), "SOURCE_BINDINGS_CHANGED")
    require(tuple(context.get("accepted_prefix", ())) == ACCEPTED_PREFIX, "ACCEPTED_PREFIX_CHANGED")
    require(context.get("accepted_receipts") == ACCEPTED_RECEIPTS, "ACCEPTED_RECEIPTS_CHANGED")
    require(context.get("june27_outputs_present") is False and
            context.get("june27_publication_present") is False and
            context.get("june27_accounting_present") is False and
            context.get("june27_checkpoint_present") is False, "JUNE27_CONFLICTING_OUTPUTS")
    require(context.get("original_failure_evidence_sha256") == expected_hashes.get("failure_evidence"),
            "FAILURE_EVIDENCE_BINDING_CHANGED")
    verify_live_processes(lease, process_identity)
    return {"attempt": copy.deepcopy(attempt), "permit": copy.deepcopy(permit),
            "original_lease_sha256": digest(lease), "original_parent_sha256": digest(parent),
            "original_batch_sha256": digest(batch)}


def exception_permit_binding(permit: dict) -> dict:
    """Stable decision/attempt scope shared by allocation and final permit.

    The final permit adds the allocation receipt digest. Excluding only that
    back-reference avoids a hash cycle while keeping the receipt's intent
    binding exact.
    """
    keys = ("permit_id", "scope", "run_id", "dates", "expires_epoch", "max_attempts",
            "retry_dates", "parent_plan_sha256", "source_sha256", "exception_decision_type",
            "owner_decision_sha256", "registry_event_sha256", "exception_attempt_id",
            "accepted_prefix_sha256")
    return {key: permit.get(key) for key in keys}


def verify_candidate_permit(permit: dict, *, now_epoch: int, expected_sources: dict[str, str],
                            expected_owner_decision_sha256: str | None = None,
                            expected_registry_event_sha256: str | None = None,
                            expected_exception_attempt_id: str | None = None,
                            allocation_record: dict | None = None) -> None:
    if permit.get("scope") != "BOUNDED_BATCH" or permit.get("dates") != list(REMAINING_BATCH_DATES):
        raise ExceptionBlocked("EXCEPTION_PERMIT_SCOPE_INVALID")
    if permit.get("max_attempts") != 1 or permit.get("retry_dates") != []:
        raise ExceptionBlocked("EXCEPTION_PERMIT_RETRY_POLICY_INVALID")
    if permit.get("expires_epoch", 0) <= now_epoch:
        raise ExceptionBlocked("EXCEPTION_PERMIT_EXPIRED")
    if permit.get("parent_plan_sha256") != PARENT_PLAN_SHA256 or permit.get("source_sha256") != expected_sources:
        raise ExceptionBlocked("EXCEPTION_PERMIT_BINDING_INVALID")
    if permit.get("exception_decision_type") != decision_api.DECISION_TYPE:
        raise ExceptionBlocked("EXCEPTION_PERMIT_DECISION_BINDING_INVALID")
    identity_expectations = (
        ("owner_decision_sha256", expected_owner_decision_sha256),
        ("registry_event_sha256", expected_registry_event_sha256),
        ("exception_attempt_id", expected_exception_attempt_id),
        ("accepted_prefix_sha256", ACCEPTED_PREFIX_SHA256),
    )
    for key, expected in identity_expectations:
        if expected is not None and permit.get(key) != expected:
            raise ExceptionBlocked("EXCEPTION_PERMIT_IDENTITY_BINDING_INVALID:" + key)
    if allocation_record is not None:
        allocation = allocation_record.get("exception", {})
        if (allocation_record.get("sha256") != digest(allocation) or
                allocation.get("record_sha256") != digest({k: v for k, v in allocation.items() if k != "record_sha256"}) or
                permit.get("exception_allocation_sha256") != allocation_record.get("sha256") or
                allocation.get("permit_binding") != exception_permit_binding(permit) or
                allocation.get("permit_binding_sha256") != digest(exception_permit_binding(permit)) or
                allocation.get("owner_decision_sha256") != permit.get("owner_decision_sha256") or
                allocation.get("registry_event_sha256") != permit.get("registry_event_sha256") or
                allocation.get("exceptional_attempt", {}).get("attempt_id") != permit.get("exception_attempt_id")):
            raise ExceptionBlocked("EXCEPTION_PERMIT_ALLOCATION_BINDING_INVALID")


def allocate_fixture_exception(*, context: dict, owner_decision: dict, candidate_event: dict,
                               permit: dict, authority: dict[str, str], source_hashes: dict[str, str],
                               fixture_root: Path, repo: Path, now_epoch: int,
                               process_identity, fixture_mode: bool = False,
                               inject=lambda _stage: None) -> dict:
    """Create only a fixture receipt; no live lease/manifest/permit is changed."""
    root = fixture_root.resolve()
    if not fixture_mode or not any(parent.name == ".isolated" for parent in root.parents):
        raise ExceptionBlocked("FIXTURE_MODE_REQUIRED")
    evidence = validate_legacy_context(context, process_identity=process_identity,
                                       expected_hashes=source_hashes)
    decision_api.verify_candidate_authorization(owner_decision, authority, evidence_hashes=source_hashes)
    if candidate_event.get("decision_type") != decision_api.DECISION_TYPE or \
            candidate_event.get("authorization_record_sha256") != owner_decision.get("record_sha256") or \
            candidate_event.get("accepted_registry_head_sha256") != decision_api.ACCEPTED_REGISTRY_HEAD_SHA256 or \
            candidate_event.get("accepted_registry_sequence") != 18 or candidate_event.get("sequence") != 19 or \
            candidate_event.get("gate_id") != decision_api.GATE or candidate_event.get("decision") != "APPROVE" or \
            candidate_event.get("owner_identity") != authority.get("owner_identity") or \
            candidate_event.get("stable_owner_identifier") != authority.get("stable_owner_identifier") or \
            candidate_event.get("source_sha256") != source_hashes:
        raise ExceptionBlocked("EXCEPTION_DECISION_EVENT_INVALID")
    event_for_hash = dict(candidate_event)
    event_hash = event_for_hash.get("record_sha256")
    event_for_hash["record_sha256"] = None
    if event_hash != digest(event_for_hash):
        raise ExceptionBlocked("EXCEPTION_DECISION_EVENT_HASH_INVALID")
    required = context.get("capacity_required_bytes")
    available = context.get("capacity_available_bytes")
    floor = context.get("storage_floor_bytes")
    reserve = context.get("storage_reserve_bytes")
    if not all(isinstance(x, int) and x >= 0 for x in (required, available, floor, reserve)) or \
            available < max(required, floor + reserve):
        raise ExceptionBlocked("CAPACITY_OR_STORAGE_FLOOR_DENIED")
    event_id = candidate_event.get("event_id")
    if not isinstance(event_id, str) or len(event_id) != 32:
        raise ExceptionBlocked("EXCEPTION_DECISION_EVENT_ID_INVALID")
    exceptional_attempt_id = hashlib.sha256(
        (event_id + "|" + FAILED_ATTEMPT_ID + "|" + PARENT_PLAN_SHA256 + "|" + DATE).encode()
    ).hexdigest()[:32]
    verify_candidate_permit(
        permit, now_epoch=now_epoch, expected_sources=source_hashes,
        expected_owner_decision_sha256=owner_decision["record_sha256"],
        expected_registry_event_sha256=candidate_event["record_sha256"],
        expected_exception_attempt_id=exceptional_attempt_id)
    permit_binding = exception_permit_binding(permit)
    body = {
        "format": FORMAT,
        "exception_id": digest({"event_id": event_id, "failed_attempt_id": FAILED_ATTEMPT_ID,
                                "exceptional_attempt_id": exceptional_attempt_id}),
        "continuation": CONTINUATION,
        "batch_id": BATCH_ID,
        "original_lease_id": LEASE_ID,
        "original_plan_sha256": PARENT_PLAN_SHA256,
        "date": DATE,
        "legacy_execution_phase": "UNKNOWN_PHASE",
        "original_attempt": {"attempt_id": FAILED_ATTEMPT_ID, "attempts": 1,
                              "max_attempts": 1, "retry_dates": [], "state": "FAILED_BLOCKED"},
        "original_evidence": evidence,
            "original_worker_registrations": copy.deepcopy(context["lease"].get("workers", [])),
            "original_controller_identity": copy.deepcopy(context["lease"].get("owner", {})),
            "original_failure_class": context["failure_class"],
        "failure_evidence_sha256": context["original_failure_evidence_sha256"],
        "stop_sha256": context["stop_sha256"],
        "source_hashes": source_hashes,
        "source_bindings_sha256": SOURCE_BINDINGS_SHA256,
        "source_binding_count": SOURCE_BINDING_COUNT,
        "accepted_prefix": list(ACCEPTED_PREFIX),
        "accepted_receipts": ACCEPTED_RECEIPTS,
        "exceptional_attempt": {"attempt_id": exceptional_attempt_id,
                                "sequence": 1, "kind": "OWNER_AUTHORIZED_EXCEPTION",
                                "parent_attempt_id": FAILED_ATTEMPT_ID,
                                "state": "ALLOCATED_NOT_EXECUTABLE"},
        "owner_decision_sha256": owner_decision["record_sha256"],
        "registry_event_sha256": candidate_event["record_sha256"],
        "permit_binding": permit_binding,
        "permit_binding_sha256": digest(permit_binding),
        "permit_id": permit.get("permit_id"),
        "permit_issued": False,
        "live_execution_authorized": False,
        "production_executed": False,
    }
    body["record_sha256"] = digest(body)
    envelope = {"exception": body, "sha256": digest(body)}
    path = root / "exceptional_attempt_v100.json"
    raw = canonical(envelope) + b"\n"
    root.mkdir(parents=True, exist_ok=True)
    pending = root / (".exceptional_attempt." + hashlib.sha256(raw).hexdigest() + ".pending")
    if path.exists():
        existing = json.loads(path.read_bytes())
        if existing != envelope:
            raise ExceptionBlocked("CONFLICTING_EXCEPTION_RECEIPT_EXISTS")
        return existing
    if pending.exists():
        if pending.read_bytes() != raw:
            raise ExceptionBlocked("INTERRUPTED_EXCEPTION_WRITE_CORRUPT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        inject("after_pending_fsync")
    try:
        os.link(pending, path)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ExceptionBlocked("CONFLICTING_EXCEPTION_RECEIPT_EXISTS")
    inject("after_atomic_publish")
    if json.loads(path.read_bytes()) != envelope:
        raise ExceptionBlocked("EXCEPTION_RECEIPT_READBACK_MISMATCH")
    return envelope


def import_accepted_prefix_fixture(entries: list[dict], *, new_owned_root: Path,
                                   fixture_root: Path, expected_receipts: dict[str, str] | None = None,
                                   fixture_mode: bool = False,
                                   inject=lambda _stage: None) -> dict:
    """Copy immutable prefix references into a fixture root; never assert lease acceptance."""
    root = new_owned_root.resolve()
    fixture = fixture_root.resolve()
    if (not fixture_mode or fixture not in root.parents or
            not any(parent.name == ".isolated" for parent in fixture.parents)):
        raise ExceptionBlocked("PREFIX_IMPORT_FIXTURE_ROOT_REQUIRED")
    expected = expected_receipts or ACCEPTED_RECEIPTS
    accepted_dates = tuple(expected)
    if not accepted_dates or list(accepted_dates) != sorted(set(accepted_dates)):
        raise ExceptionBlocked("PREFIX_EXPECTED_DATE_ORDER_INVALID")
    manifest_path = root / "prefix_reference_manifest_v100.json"
    if root.exists():
        try:
            existing = json.loads(manifest_path.read_bytes())
        except (OSError, json.JSONDecodeError) as exc:
            raise ExceptionBlocked("PREFIX_IMPORT_EXISTING_ROOT_CONFLICT") from exc
        if (existing.get("format") == "ACCEPTED_PREFIX_REFERENCE_ONLY_V100" and
                existing.get("controller_accepted") is False and existing.get("checkpoint_generation") == 3 and
                tuple(existing.get("dates", {})) == accepted_dates and
                all(existing["dates"][d].get("receipt_sha256") == expected[d] for d in accepted_dates) and
                all(file_sha(Path(existing["dates"][d]["bundle"]) / "acceptance_receipt.json") == expected[d]
                    for d in accepted_dates)):
            return {"checkpoint_generation": existing.get("checkpoint_generation"), "dates": list(accepted_dates),
                    "receipt_hashes": dict(expected), "reconstruction_executed": False,
                    "controller_accepted": False,
                    "root": str(root), "reused_existing_import": True}
        raise ExceptionBlocked("PREFIX_IMPORT_EXISTING_ROOT_CONFLICT")
    if [entry.get("date") for entry in entries] != list(accepted_dates):
        raise ExceptionBlocked("PREFIX_ORDER_OR_DATE_MISMATCH")
    stage = root.with_name(root.name + ".pending." + uuid.uuid4().hex)
    try:
        stage.mkdir(parents=True)
        dates = {}
        for entry in entries:
            date = entry["date"]
            if entry.get("state") != "COMPLETE_ACCEPTED" or entry.get("receipt_sha256") != expected.get(date):
                raise ExceptionBlocked("PREFIX_ACCEPTANCE_BINDING_INVALID")
            source = Path(entry["bundle_path"]).resolve()
            if root == source or root in source.parents or source in root.parents:
                raise ExceptionBlocked("PREFIX_SOURCE_DESTINATION_OVERLAP")
            receipt = source / "acceptance_receipt.json"
            if not source.is_dir() or not receipt.is_file() or file_sha(receipt) != expected[date]:
                raise ExceptionBlocked("PREFIX_RECEIPT_HASH_INVALID")
            inventory = bundle_inventory(source)
            if entry.get("bundle_inventory_sha256") != digest(inventory):
                raise ExceptionBlocked("PREFIX_BUNDLE_INVENTORY_HASH_INVALID")
            if not isinstance(entry.get("attempt_id"), str) or not entry["attempt_id"]:
                raise ExceptionBlocked("PREFIX_ATTEMPT_ID_INVALID")
            target = stage / "prefix_reference" / date / entry["attempt_id"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source, target)
            copied = target / "acceptance_receipt.json"
            if file_sha(copied) != expected[date] or bundle_inventory(target) != inventory:
                raise ExceptionBlocked("PREFIX_COPY_HASH_INVALID")
            dates[date] = {"state": "COMPLETE_ACCEPTED", "attempts": 1,
                           "attempt_id": entry["attempt_id"], "receipt_sha256": expected[date],
                           # Persist the post-rename location, not the private
                           # staging path, so idempotent verification survives
                           # a successful atomic promotion.
                           "bundle": str(root / "prefix_reference" / date / entry["attempt_id"]),
                           "bundle_inventory_sha256": digest(inventory)}
            inject("after_bundle_copy")
        generations = sorted({entry.get("checkpoint_generation", 3) for entry in entries})
        if any(not isinstance(generation, int) or generation < 1 for generation in generations):
            raise ExceptionBlocked("PREFIX_CHECKPOINT_GENERATION_INVALID")
        reference = {"format": "ACCEPTED_PREFIX_REFERENCE_ONLY_V100",
                  "checkpoint_generation": max(generations), "dates": dates,
                  "imported_without_reconstruction": True,
                  "source_checkpoint_generations": generations,
                  "controller_accepted": False,
                  "live_execution_authorized": False}
        staged_manifest = stage / "prefix_reference_manifest_v100.json"
        ledger_raw = canonical(reference) + b"\n"
        with staged_manifest.open("xb") as stream:
            stream.write(ledger_raw)
            stream.flush()
            os.fsync(stream.fileno())
        inject("after_manifest_fsync")
        os.rename(stage, root)
        inject("after_atomic_rename")
        return {"checkpoint_generation": reference["checkpoint_generation"], "dates": list(dates),
                "receipt_hashes": dict(expected), "reconstruction_executed": False,
                "controller_accepted": False,
                "root": str(root), "reused_existing_import": False}
    except BaseException:
        # Preserve an interrupted stage as fixture evidence; never clean evidence.
        raise

