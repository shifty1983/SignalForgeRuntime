"""Fixture-only successor lineage helpers for the June 27 exception candidate.

This module never admits a production lease, issues a permit, or executes live
historical work. It binds the previously verified accepted-prefix proof by
reference and deliberately keeps that prefix outside successor lease ownership,
checkpoint entries, and volume accounting.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from signalforge.runtime.storage_governance_v100 import canonical, digest
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception


PROOF_RELATIVE = Path("artifacts/current_run/sustain103_june27_exceptional_attempt_integration_candidate_v100/accepted_prefix_physical_proof_v100.json")
PROOF_SHA256 = "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a"
PREFIX_DIGEST = "807ff9d26d035576233148a2b581ca31bf343303f49b0954b3a518cc7ea17215"
FORMAT = "SUSTAIN103_SUCCESSOR_PREFIX_REFERENCE_FIXTURE_V100"


class SuccessorFixtureBlocked(RuntimeError):
    pass


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def consume_verified_prefix_fixture(*, repo_root: Path, fixture_root: Path,
                                    successor_root: Path,
                                    inject=lambda _stage: None) -> dict:
    """Record accepted-date ancestry without copying outputs or granting ownership."""
    repo = Path(repo_root).resolve()
    fixture = Path(fixture_root).resolve()
    root = Path(successor_root).resolve()
    if not any(parent.name == ".isolated" for parent in fixture.parents) or fixture not in root.parents:
        raise SuccessorFixtureBlocked("FIXTURE_ROOT_REQUIRED")
    proof_path = repo / PROOF_RELATIVE
    if _sha(proof_path) != PROOF_SHA256:
        raise SuccessorFixtureBlocked("PREFIX_PROOF_PHYSICAL_HASH_CHANGED")
    proof = json.loads(proof_path.read_text(encoding="utf-8-sig"))
    entries = proof.get("entries")
    if (proof.get("format") != exception.PREFIX_PROOF_FORMAT or
            proof.get("accepted_date_count") != 443 or not isinstance(entries, list) or len(entries) != 443 or
            proof.get("accepted_dates") != [row.get("date") for row in entries] or
            proof.get("prefix_sha256") != PREFIX_DIGEST or digest(entries) != PREFIX_DIGEST or
            proof.get("parent_plan_sha256") != exception.PARENT_PLAN_SHA256 or
            proof.get("source_binding_count") != 73 or
            proof.get("source_bindings_sha256") != exception.SOURCE_BINDINGS_SHA256 or
            entries[-1].get("date") != "2023-06-26"):
        raise SuccessorFixtureBlocked("PREFIX_PROOF_CONTRACT_INVALID")
    # Persist references only. Source bundles and their physical payloads are not
    # copied, rehashed, or registered as artifacts of the successor lease.
    dates = [{"date": row["date"],
              "receipt_path": row["receipt_path"], "receipt_sha256": row["receipt_sha256"],
              "bundle_path": row["bundle_path"], "batch_manifest_path": row["batch_manifest_path"],
              "batch_manifest_sha256": row["batch_manifest_sha256"],
              "checkpoint_path": row["checkpoint_path"], "checkpoint_generation": row["checkpoint_generation"],
              "lease_id": row["lease_id"], "accounting_receipt_sha256": row["accounting_receipt_sha256"]}
             for row in entries]
    body = {"format": FORMAT, "state": "REFERENCE_ONLY_NOT_LEASE_OWNED",
            "proof_path": str(proof_path), "proof_file_sha256": PROOF_SHA256,
            "proof_prefix_sha256": PREFIX_DIGEST, "parent_plan_sha256": exception.PARENT_PLAN_SHA256,
            "source_binding_count": 73, "source_bindings_sha256": exception.SOURCE_BINDINGS_SHA256,
            "accepted_date_count": 443, "accepted_dates": [row["date"] for row in dates],
            "source_checkpoint_generation": 3, "dates": dates,
            "copied_outputs": False, "payloads_rehashed": False,
            "successor_lease_owns_prefix": False, "successor_accounting_includes_prefix": False,
            "successor_checkpoint_accepts_prefix": False, "reconstruction_executed": False}
    body["record_sha256"] = digest(body)
    envelope = {"prefix_reference": body, "sha256": digest(body)}
    raw = canonical(envelope) + b"\n"
    root.mkdir(parents=True, exist_ok=True)
    target = root / "accepted_prefix_reference_v100.json"
    pending = root / (".accepted_prefix_reference." + hashlib.sha256(raw).hexdigest() + ".pending")
    if target.exists():
        if target.read_bytes() != raw:
            raise SuccessorFixtureBlocked("PREFIX_REFERENCE_CONFLICT")
        return {**envelope, "reused": True}
    if pending.exists():
        if pending.read_bytes() != raw:
            raise SuccessorFixtureBlocked("PREFIX_REFERENCE_PENDING_CORRUPT")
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
            raise SuccessorFixtureBlocked("PREFIX_REFERENCE_CONCURRENT_CONFLICT")
    inject("after_reference_link")
    if target.read_bytes() != raw:
        raise SuccessorFixtureBlocked("PREFIX_REFERENCE_READBACK_MISMATCH")
    return {**envelope, "reused": False}


def validate_exception_lineage_fixture(*, allocation: dict, prefix_reference: dict,
                                       expected_parent_attempt: str = exception.FAILED_ATTEMPT_ID) -> dict:
    """Verify fixture allocation and preserve the original failed-attempt identity."""
    body = allocation.get("exception")
    prefix = prefix_reference.get("prefix_reference")
    if not isinstance(body, dict) or body.get("record_sha256") != digest({k: v for k, v in body.items() if k != "record_sha256"}):
        raise SuccessorFixtureBlocked("EXCEPTION_ALLOCATION_HASH_INVALID")
    if (body.get("legacy_execution_phase") != "UNKNOWN_PHASE" or
            body.get("original_attempt", {}).get("attempt_id") != expected_parent_attempt or
            body.get("original_attempt", {}).get("attempts") != 1 or
            body.get("original_attempt", {}).get("max_attempts") != 1 or
            body.get("original_attempt", {}).get("retry_dates") != []):
        raise SuccessorFixtureBlocked("ORIGINAL_FAILURE_LINEAGE_CHANGED")
    new = body.get("exceptional_attempt", {})
    if new.get("parent_attempt_id") != expected_parent_attempt or new.get("sequence") != 1 or new.get("kind") != "OWNER_AUTHORIZED_EXCEPTION":
        raise SuccessorFixtureBlocked("EXCEPTIONAL_ATTEMPT_LINEAGE_INVALID")
    if not isinstance(prefix, dict) or prefix.get("state") != "REFERENCE_ONLY_NOT_LEASE_OWNED" or prefix.get("accepted_date_count") != 443:
        raise SuccessorFixtureBlocked("ACCEPTED_PREFIX_REFERENCE_INVALID")
    if body.get("accepted_prefix") != ["2023-06-21", "2023-06-23", "2023-06-26"] or prefix.get("accepted_dates", [])[-1] != "2023-06-26":
        raise SuccessorFixtureBlocked("ACCEPTED_PREFIX_LINEAGE_MISMATCH")
    return {"exceptional_attempt_id": new["attempt_id"], "parent_attempt_id": expected_parent_attempt,
            "original_attempt_count": 1, "original_retry_dates": [],
            "prefix_reference_sha256": prefix_reference["sha256"],
            "prefix_is_lease_owned": False, "fixture_only": True}


def build_successor_lineage_index_fixture(*, prefix_reference_path: Path, batches: list[dict],
                                          fixture_root: Path, destination: Path) -> dict:
    """Join reference ancestry to accepted successor leases without merging ledgers."""
    root = Path(fixture_root).resolve()
    dest = Path(destination).resolve()
    prefix_path = Path(prefix_reference_path).resolve()
    if not any(parent.name == ".isolated" for parent in root.parents) or root not in dest.parents:
        raise SuccessorFixtureBlocked("LINEAGE_INDEX_FIXTURE_ROOT_REQUIRED")
    prefix_envelope = json.loads(prefix_path.read_bytes())
    if prefix_envelope.get("sha256") != digest(prefix_envelope.get("prefix_reference")):
        raise SuccessorFixtureBlocked("PREFIX_REFERENCE_HASH_INVALID")
    prefix = prefix_envelope["prefix_reference"]
    accepted = set(prefix.get("accepted_dates", []))
    batch_rows = []
    successor_dates = set()
    for item in batches:
        lease = item["lease"]
        manifest_path = Path(item["manifest_path"]).resolve()
        ledger_path = Path(item["ledger_path"]).resolve()
        if lease.get("status") != "CLOSED":
            raise SuccessorFixtureBlocked("SUCCESSOR_LEASE_NOT_CLOSED")
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        if set(ledger.get("dates", {})) != set(lease.get("accounting", {})):
            raise SuccessorFixtureBlocked("SUCCESSOR_CHECKPOINT_ACCOUNTING_SET_MISMATCH")
        date_rows = []
        for date, entry in sorted(ledger["dates"].items()):
            if date in accepted or date in successor_dates:
                raise SuccessorFixtureBlocked("SUCCESSOR_DATE_OVERLAPS_PREFIX_OR_BATCH")
            account = lease["accounting"].get(date)
            if (entry.get("state") != "COMPLETE_ACCEPTED" or not account or
                    entry.get("receipt_sha256") != account.get("receipt_sha256")):
                raise SuccessorFixtureBlocked("SUCCESSOR_ACCEPTANCE_ACCOUNTING_CONFLICT")
            receipt_path = Path(entry["bundle"]) / "acceptance_receipt.json"
            receipt_sha = _sha(receipt_path)
            if receipt_sha != entry["receipt_sha256"]:
                raise SuccessorFixtureBlocked("SUCCESSOR_RECEIPT_HASH_MISMATCH")
            date_rows.append({"date": date, "receipt_path": str(receipt_path),
                              "receipt_sha256": receipt_sha,
                              "accounting_checkpoint_generation": account["checkpoint_generation"],
                              "checkpoint_bundle": entry["bundle"]})
            successor_dates.add(date)
        batch_rows.append({"batch_id": lease["permit"].get("run_id"),
                           "lease_id": next((key for key, value in item["state"]["leases"].items()
                                             if value.get("run_id") == lease.get("run_id")), None),
                           "permit_sha256": lease.get("permit_sha256"),
                           "manifest_path": str(manifest_path), "manifest_sha256": _sha(manifest_path),
                           "lease_state": lease.get("status"), "checkpoint_path": str(ledger_path),
                           "checkpoint_sha256": _sha(ledger_path),
                           "checkpoint_generation": ledger.get("generation"), "dates": date_rows})
    body = {"format": "SUSTAIN103_SUCCESSOR_LINEAGE_INDEX_FIXTURE_V100",
            "state": "FIXTURE_ACCEPTANCE_ONLY", "accepted_prefix_reference_path": str(prefix_path),
            "accepted_prefix_reference_sha256": _sha(prefix_path),
            "accepted_prefix_count": prefix["accepted_date_count"],
            "accepted_prefix_dates": prefix["accepted_dates"],
            "successor_dates": sorted(successor_dates), "successor_date_count": len(successor_dates),
            "batches": batch_rows,
            "prefix_lease_ownership_transferred": False,
            "prefix_accounting_copied": False,
            "prefix_checkpoint_entries_created": False,
            "original_stage_outputs_reconstructed": False}
    body["record_sha256"] = digest(body)
    envelope = {"lineage_index": body, "sha256": digest(body)}
    raw = canonical(envelope) + b"\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    pending = dest.with_name("." + dest.name + "." + hashlib.sha256(raw).hexdigest() + ".pending")
    if dest.exists():
        if dest.read_bytes() != raw:
            raise SuccessorFixtureBlocked("LINEAGE_INDEX_CONFLICT")
        return {**envelope, "reused": True}
    if pending.exists():
        if pending.read_bytes() != raw:
            raise SuccessorFixtureBlocked("LINEAGE_INDEX_PENDING_CORRUPT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    try:
        os.link(pending, dest)
    except FileExistsError:
        if dest.read_bytes() != raw:
            raise SuccessorFixtureBlocked("LINEAGE_INDEX_CONCURRENT_CONFLICT")
    if dest.read_bytes() != raw:
        raise SuccessorFixtureBlocked("LINEAGE_INDEX_READBACK_MISMATCH")
    return {**envelope, "reused": False}
