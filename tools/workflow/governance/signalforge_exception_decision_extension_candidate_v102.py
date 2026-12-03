"""Isolated successor writer for one June 27 exception decision.

It anchors a candidate record to the accepted registry's verified sequence 18
but writes only below an explicit .isolated fixture root. It never mutates or
claims acceptance by the production registry.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import threading

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as accepted
from tools.workflow.governance import signalforge_exception_decision_extension_candidate_v101 as v101


VERSION = "signalforge-admin-exception-decision-candidate-v102"
GATE = v101.GATE
DECISION_TYPE = v101.DECISION_TYPE
ACCEPTED_REGISTRY_HEAD_SHA256 = v101.ACCEPTED_REGISTRY_HEAD_SHA256
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class CandidateDecisionError(RuntimeError):
    pass


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def verify_candidate_authorization(record: dict, authority: dict[str, str], *, evidence_hashes: dict[str, str]) -> dict:
    return v101.verify_candidate_authorization(record, authority, evidence_hashes=evidence_hashes)


def verify_accepted_anchor(repo: Path) -> dict:
    return v101.verify_accepted_anchor(repo)


def _thread_lock(path: Path) -> threading.Lock:
    key = str(path.resolve()).casefold()
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def _process_lock(path: Path):
    """Cross-process exclusive lock on the Windows production platform."""
    stream = path.open("a+b")
    stream.seek(0)
    if stream.read(1) == b"":
        stream.seek(0)
        stream.write(b"0")
        stream.flush()
        os.fsync(stream.fileno())
    stream.seek(0)
    try:
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
    except ImportError:  # pragma: no cover - isolated POSIX development
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
    return stream


def _unlock(stream) -> None:
    stream.seek(0)
    try:
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    except ImportError:  # pragma: no cover - isolated POSIX development
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    stream.close()


def _event(record: dict, *, repo: Path, evidence_hashes: dict[str, str]) -> dict:
    authority = accepted.load_adopted_authority(repo)
    verify_candidate_authorization(record, authority, evidence_hashes=evidence_hashes)
    anchor = verify_accepted_anchor(repo)
    if (anchor.get("event_count") != 18 or
            anchor.get("head_sha256") != ACCEPTED_REGISTRY_HEAD_SHA256 or
            anchor.get("pending_write_count") != 0):
        raise CandidateDecisionError("ACCEPTED_REGISTRY_ANCHOR_CHANGED")
    event = {
        "record_type": "SIGNALFORGE_ADMIN_EXCEPTION_EVENT",
        "registry_version": VERSION,
        "sequence": 19,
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
    return event


def append_fixture_decision(fixture_root: Path, record: dict, *, repo: Path,
                            evidence_hashes: dict[str, str], inject=lambda _stage: None) -> dict:
    """Atomically publish an idempotent candidate event in a fixture only."""
    root = Path(fixture_root).resolve()
    if (not any(parent.name == ".isolated" for parent in root.parents) or
            Path(fixture_root).is_symlink()):
        raise CandidateDecisionError("FIXTURE_ROOT_MUST_BE_ISOLATED")
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".candidate-registry.lock"
    with _thread_lock(lock_path):
        stream = _process_lock(lock_path)
        try:
            event = _event(record, repo=Path(repo).resolve(), evidence_hashes=evidence_hashes)
            raw = canonical(event) + b"\n"
            target = root / "exception_decision_00000019.json"
            pending = root / (".exception_decision_00000019." + hashlib.sha256(raw).hexdigest() + ".pending")
            if target.exists():
                if target.read_bytes() != raw:
                    raise CandidateDecisionError("CONFLICTING_FIXTURE_DECISION_EXISTS")
                return event
            if pending.exists():
                if pending.read_bytes() != raw:
                    raise CandidateDecisionError("INTERRUPTED_DECISION_WRITE_CORRUPT")
            else:
                with pending.open("xb") as output:
                    output.write(raw)
                    output.flush()
                    os.fsync(output.fileno())
                inject("after_pending_fsync")
            try:
                os.link(pending, target)
            except FileExistsError:
                if target.read_bytes() != raw:
                    raise CandidateDecisionError("CONCURRENT_CANDIDATE_DECISION_CONFLICT")
            inject("after_atomic_link")
            if target.read_bytes() != raw:
                raise CandidateDecisionError("CANDIDATE_DECISION_READBACK_MISMATCH")
            return event
        finally:
            _unlock(stream)
