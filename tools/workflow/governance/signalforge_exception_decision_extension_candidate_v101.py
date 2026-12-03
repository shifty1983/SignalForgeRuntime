"""Non-authoritative fixture extension for a narrowly scoped exception decision.

The accepted v100 registry is intentionally untouched. This candidate records
only under an explicitly supplied isolated fixture directory and anchors its
decision to the verified accepted registry head. It is not a production API.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as accepted


VERSION = "signalforge-admin-exception-decision-candidate-v101"
GATE = "ADMIN_SUSTAIN103_JUNE27_EXCEPTIONAL_ATTEMPT_POLICY_V100"
DECISION_TYPE = "EXCEPTIONAL_ATTEMPT_AUTHORIZATION"
DATE = "2023-06-27"
CONTINUATION = "sustain103"
BATCH_ID = "sustain103_0056"
LEASE_ID = "2b50fecb297b4d40bceb468eda1d5284"
PARENT_PLAN_SHA256 = "b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c"
FAILED_ATTEMPT_ID = "b6d0a70da88a4888903ee5d6734b9158"
ACCEPTED_REGISTRY_HEAD_SHA256 = "1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd"


class CandidateDecisionError(RuntimeError):
    pass


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def verify_candidate_authorization(record: dict, authority: dict[str, str], *, evidence_hashes: dict[str, str]) -> dict:
    """Validate a fixture decision with the future, narrowly scoped contract."""
    if not isinstance(record, dict) or record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION":
        raise CandidateDecisionError("OWNER_DECISION_REQUIRED")
    body = dict(record)
    recorded = body.get("record_sha256")
    body["record_sha256"] = None
    if recorded != digest(body):
        raise CandidateDecisionError("OWNER_DECISION_HASH_INVALID")
    owner = record.get("owner", {})
    if (owner.get("full_identity") != authority.get("owner_identity") or
            owner.get("stable_owner_identifier") != authority.get("stable_owner_identifier")):
        raise CandidateDecisionError("OWNER_IDENTITY_MISMATCH")
    if record.get("decision") != "APPROVE" or record.get("decision_type") != DECISION_TYPE:
        raise CandidateDecisionError("EXCEPTION_DECISION_TYPE_OR_RESULT_INVALID")
    scope = record.get("scope", {})
    exact = {
        "scope_class": "RECOVERY_EXCEPTION_ONLY",
        "operation": "AUTHORIZE_ONE_SEPARATELY_NUMBERED_JUNE27_ATTEMPT",
        "continuation": CONTINUATION,
        "batch_id": BATCH_ID,
        "lease_id": LEASE_ID,
        "parent_plan_sha256": PARENT_PLAN_SHA256,
        "date": DATE,
        "failed_attempt_id": FAILED_ATTEMPT_ID,
        "failed_phase": "UNKNOWN_PHASE",
        "ordinary_attempt_count": 1,
        "max_attempts": 1,
        "retry_dates": [],
        "live_execution_authorized": False,
        "permit_issued": False,
    }
    if any(scope.get(key) != value for key, value in exact.items()):
        raise CandidateDecisionError("EXCEPTION_SCOPE_MISMATCH")
    if scope.get("source_sha256") != evidence_hashes:
        raise CandidateDecisionError("EXCEPTION_SOURCE_BINDING_MISMATCH")
    if (set(evidence_hashes) != {"failure_evidence", "worker_launcher", "batch_controller", "storage_governance"} or
            any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                for value in evidence_hashes.values())):
        raise CandidateDecisionError("EXCEPTION_SOURCE_INVENTORY_INVALID")
    if not isinstance(record.get("decided_at_utc"), str) or not record["decided_at_utc"].endswith("Z"):
        raise CandidateDecisionError("OWNER_DECISION_TIMESTAMP_INVALID")
    if not re.fullmatch(r"[0-9a-f]{64}", record.get("record_sha256", "")):
        raise CandidateDecisionError("OWNER_DECISION_HASH_INVALID")
    return record


def verify_accepted_anchor(repo: Path) -> dict:
    authority = accepted.load_adopted_authority(repo)
    state = accepted.verify_registry(
        repo / "workflow/governance/decision_registry_v100", authority, repo=repo
    )
    if state["head_sha256"] != ACCEPTED_REGISTRY_HEAD_SHA256 or state["pending_write_count"] != 0:
        raise CandidateDecisionError("ACCEPTED_REGISTRY_ANCHOR_CHANGED")
    return {"event_count": state["event_count"], "head_sha256": state["head_sha256"],
            "pending_write_count": state["pending_write_count"]}


def append_fixture_decision(fixture_root: Path, record: dict, *, repo: Path,
                            evidence_hashes: dict[str, str]) -> dict:
    """Write one hash-chained candidate event in a caller-owned test fixture only."""
    repo = repo.resolve()
    root = fixture_root.resolve()
    # Candidate fixtures may live in an OS temp directory when repository
    # fixture folders are ACL-restricted. The explicit .isolated ancestor is
    # the boundary; the accepted registry is only read for its anchor.
    if not any(parent.name == ".isolated" for parent in root.parents):
        raise CandidateDecisionError("FIXTURE_ROOT_MUST_BE_ISOLATED")
    authority = accepted.load_adopted_authority(repo)
    verify_candidate_authorization(record, authority, evidence_hashes=evidence_hashes)
    anchor = verify_accepted_anchor(repo)
    event = {
        "record_type": "SIGNALFORGE_ADMIN_EXCEPTION_EVENT",
        "registry_version": VERSION,
        "sequence": anchor["event_count"] + 1,
        "event_id": hashlib.sha256((record["decision_id"] + record["record_sha256"]).encode()).hexdigest()[:32],
        "event_type": "OWNER_DECISION",
        "gate_id": GATE,
        "decision_type": DECISION_TYPE,
        "decision": "APPROVE",
        "scope_class": "RECOVERY_EXCEPTION_ONLY",
        "owner_identity": authority["owner_identity"],
        "stable_owner_identifier": authority["stable_owner_identifier"],
        "charter_sha256": authority["charter_sha256"],
        "accepted_registry_head_sha256": anchor["head_sha256"],
        "accepted_registry_sequence": anchor["event_count"],
        "authorization_record_sha256": record["record_sha256"],
        "source_sha256": evidence_hashes,
        "live_execution_authorized": False,
        "permit_issued": False,
        "previous_record_sha256": anchor["head_sha256"],
        "record_sha256": None,
    }
    event["record_sha256"] = digest(event)
    raw = canonical(event) + b"\n"
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"exception_decision_{event['sequence']:08d}.json"
    pending = root / (".exception_decision_00000001." + hashlib.sha256(raw).hexdigest() + ".pending")
    if target.exists():
        existing = json.loads(target.read_bytes())
        if existing != event:
            raise CandidateDecisionError("CONFLICTING_FIXTURE_DECISION_EXISTS")
        return existing
    if pending.exists():
        if pending.read_bytes() != raw:
            raise CandidateDecisionError("INTERRUPTED_DECISION_WRITE_CORRUPT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            import os
            os.fsync(stream.fileno())
    try:
        os.link(pending, target)
    except FileExistsError:
        if target.read_bytes() != raw:
            raise CandidateDecisionError("CONFLICTING_FIXTURE_DECISION_EXISTS")
    return event

