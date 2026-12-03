"""Scoped production-capable successor writer for the admin registry.

Events 1-18 remain the byte-exact v100 prefix. This version supports only the
journal-gate deferral and the fixed June 27 exception-policy, source, and
authorization gates. Live writes require an explicit owner decision file and
--live-authorized. Tests operate on a copied prefix below an isolated root.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
from typing import Any

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as v100

VERSION = "signalforge-admin-decision-registry-v102-successor"
RECORD_TYPE = "SIGNALFORGE_ADMIN_GOVERNANCE_EVENT_V102"
OWNER = "Tony Greener"
CHARTER = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
PARENT_PLAN_SHA256 = "b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c"
ACCEPTED_PREFIX_SHA256 = "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a"
EFFECTIVE_SOURCE_MAP_SHA256 = "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4"
SOURCE_BINDINGS_SHA256 = "ff268c60785520caf0ad1089590ff6c593a50ccfb4bf7eb7e8a44edab85ff457"
ANCHOR_SEQUENCE = 18
ANCHOR_HEAD = "1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd"
GATE_DEFERRAL = "ADMIN_OBSERVATION_ONLY_JOURNAL_POLICY_REVIEW_V100"
GATE_POLICY = "ADMIN_SUSTAIN103_JUNE27_EXCEPTION_POLICY_ACCEPTANCE_V100"
GATE_SOURCE = "ADMIN_SUSTAIN103_JUNE27_EXCEPTION_SOURCE_QUALIFICATION_V100"
GATE_EXCEPTION = "ADMIN_SUSTAIN103_JUNE27_EXCEPTION_ATTEMPT_AUTHORIZATION_V100"
GATE_ADMISSION = "ADMIN_SUSTAIN103_JUNE27_CANARY_ADMISSION_V100"
OPS = {
    "defer-journal": (GATE_DEFERRAL, "ADMIN_GATE_DEFERRAL", "DEFER", GATE_POLICY, True),
    "accept-exception-policy": (GATE_POLICY, "POLICY_ACCEPTANCE", "APPROVE", GATE_SOURCE, False),
    "qualify-exception-source": (GATE_SOURCE, "SOURCE_QUALIFICATION", "APPROVE", GATE_EXCEPTION, False),
    "authorize-june27-exception": (GATE_EXCEPTION, "EXCEPTIONAL_ATTEMPT_AUTHORIZATION", "APPROVE", GATE_ADMISSION, False),
}
EVENT_FILE = re.compile(r"^(\d{8})_([0-9a-f]{32})\.json$")
SHA = re.compile(r"^[0-9a-f]{64}$")
_local_locks: dict[str, threading.RLock] = {}
_local_guard = threading.Lock()


class RegistrySuccessorError(RuntimeError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _event_files(root: Path) -> list[tuple[int, str, Path]]:
    rows = []
    if not root.exists():
        return rows
    for path in root.iterdir():
        match = EVENT_FILE.fullmatch(path.name)
        if match:
            if path.is_symlink() or not path.is_file():
                raise RegistrySuccessorError("EVENT_NOT_REGULAR_FILE")
            rows.append((int(match.group(1)), match.group(2), path))
        elif path.name.startswith(".pending-"):
            continue
        elif path.name.startswith(".writer"):
            continue
        elif path.name.endswith(".json"):
            raise RegistrySuccessorError("UNKNOWN_REGISTRY_RECORD:" + path.name)
    return sorted(rows)


def _prefix(repo: Path, root: Path) -> dict[str, Any]:
    canonical_root = repo / "workflow/governance/decision_registry_v100"
    authority = v100.load_adopted_authority(repo)
    actual = _event_files(root)
    original = _event_files(canonical_root)
    if (len(original) < ANCHOR_SEQUENCE or len(actual) < ANCHOR_SEQUENCE or
            list(canonical_root.glob(".pending-*.json"))):
        raise RegistrySuccessorError("ACCEPTED_PREFIX_COUNT_INVALID")
    accepted_events = []
    previous = None
    for sequence, event_id, path in original[:ANCHOR_SEQUENCE]:
        if sequence != len(accepted_events) + 1:
            raise RegistrySuccessorError("ACCEPTED_PREFIX_SEQUENCE_INVALID")
        raw = path.read_bytes()
        try:
            event = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistrySuccessorError("ACCEPTED_PREFIX_RECORD_CORRUPT") from exc
        if (raw != v100._canonical(event) + b"\n" or
            event.get("record_type") != v100.EVENT_TYPE or
            event.get("registry_version") != v100.REGISTRY_VERSION or
            event.get("sequence") != sequence or event.get("event_id") != event_id or
            event.get("previous_record_sha256") != previous or
            event.get("record_sha256") != v100._record_digest(event, "record_sha256")):
            raise RegistrySuccessorError("ACCEPTED_PREFIX_RECORD_BINDING_INVALID")
        v100._validate_event_shape(event, authority)
        v100._validate_transition(accepted_events, event)
        v100._verify_event_evidence(event, authority, repo_root=repo, fixture_mode=False)
        accepted_events.append(event)
        previous = event["record_sha256"]
    if previous != ANCHOR_HEAD:
        raise RegistrySuccessorError("ACCEPTED_REGISTRY_ANCHOR_CHANGED")
    for left, right in zip(actual[:ANCHOR_SEQUENCE], original):
        if left[:2] != right[:2] or left[2].read_bytes() != right[2].read_bytes():
            raise RegistrySuccessorError("ACCEPTED_PREFIX_BYTES_CHANGED")
    return {"events": accepted_events, "files": actual, "authority": authority}


def _validate_order(events: list[dict[str, Any]], event: dict[str, Any], active_gate: str) -> None:
    gate = event.get("gate_id")
    if gate not in {GATE_DEFERRAL, GATE_POLICY, GATE_SOURCE, GATE_EXCEPTION} or gate != active_gate:
        raise RegistrySuccessorError("GATE_SKIP_OR_TARGET_INVALID")
    same = [row for row in events if row.get("gate_id") == gate]
    last = same[-1]["event_type"] if same else None
    defer = gate == GATE_DEFERRAL
    expected = {
        None: "GATE_OPENED",
        "GATE_OPENED": "GATE_CLOSED",
        "GATE_CLOSED": "GATE_DOCUMENTED",
        "GATE_DOCUMENTED": "OWNER_DECISION",
        "OWNER_DECISION": "MARK_DEFERRED" if defer else "MARK_ACCEPTED",
        "MARK_DEFERRED": "ADVANCE",
        "MARK_ACCEPTED": "ADVANCE",
    }.get(last)
    if event.get("event_type") != expected:
        raise RegistrySuccessorError("GATE_LIFECYCLE_INVALID")
    expected_type = OPS[{
        GATE_DEFERRAL: "defer-journal",
        GATE_POLICY: "accept-exception-policy",
        GATE_SOURCE: "qualify-exception-source",
        GATE_EXCEPTION: "authorize-june27-exception",
    }[gate]][1]
    expected_decision = "DEFER" if defer else "APPROVE"
    if event.get("event_type") == "OWNER_DECISION" and (
        event.get("decision_type") != expected_type or event.get("decision") != expected_decision
    ):
        raise RegistrySuccessorError("DECISION_TYPE_OR_RESULT_INVALID")
    if event.get("event_type") == "MARK_DEFERRED" and event.get("disposition") != "DEFERRED_NOT_ACCEPTED":
        raise RegistrySuccessorError("DEFERRED_STATUS_INVALID")
    if event.get("event_type") == "MARK_ACCEPTED":
        decisions = [row for row in same if row.get("event_type") == "OWNER_DECISION"]
        if not decisions or decisions[-1].get("decision") != "APPROVE":
            raise RegistrySuccessorError("OWNER_APPROVAL_REQUIRED")
    if event.get("event_type") == "ADVANCE" and (
        event.get("decision") != expected_decision or
        event.get("next_admin_gate") != OPS[{
            GATE_DEFERRAL: "defer-journal",
            GATE_POLICY: "accept-exception-policy",
            GATE_SOURCE: "qualify-exception-source",
            GATE_EXCEPTION: "authorize-june27-exception",
        }[gate]][3]
    ):
        raise RegistrySuccessorError("ARBITRARY_GATE_ADVANCE_REJECTED")


def _verify(root: Path, repo: Path, *, allow_pending: bool) -> dict[str, Any]:
    prefix = _prefix(repo, root)
    events = list(prefix["events"])
    previous = ANCHOR_HEAD
    current_gate = events[-1].get("next_admin_gate")
    for sequence, event_id, path in prefix["files"][ANCHOR_SEQUENCE:]:
        if sequence != len(events) + 1:
            raise RegistrySuccessorError("REGISTRY_SEQUENCE_GAP")
        raw = path.read_bytes()
        try:
            event = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistrySuccessorError("REGISTRY_EVENT_CORRUPT") from exc
        if raw != canonical(event) + b"\n" or event.get("record_type") != RECORD_TYPE or event.get("registry_version") != VERSION:
            raise RegistrySuccessorError("REGISTRY_EVENT_FORMAT_INVALID")
        if (event.get("sequence") != sequence or event.get("event_id") != event_id or
                event.get("previous_record_sha256") != previous or
                event.get("record_sha256") != digest({**event, "record_sha256": None})):
            raise RegistrySuccessorError("REGISTRY_EVENT_CHAIN_INVALID")
        if (event.get("owner_identity") != OWNER or event.get("stable_owner_identifier") != OWNER or
                event.get("charter_sha256") != CHARTER or event.get("scope_class") != "ADMINISTRATIVE_ONLY" or
                event.get("phase_journal_activation") is not False or event.get("live_production_authorized") is not False):
            raise RegistrySuccessorError("REGISTRY_EVENT_AUTHORITY_INVALID")
        _verify_event_evidence(repo, event)
        _validate_order(events, event, current_gate)
        events.append(event)
        previous = event["record_sha256"]
        if event["event_type"] == "ADVANCE":
            current_gate = event["next_admin_gate"]
    pending = sorted(root.glob(".pending-*.json")) if root.exists() else []
    if pending and not allow_pending:
        raise RegistrySuccessorError("PENDING_APPEND_REQUIRES_EXACT_RECOVERY")
    return {"event_count": len(events), "head_sha256": previous, "active_gate": current_gate,
            "pending_paths": pending, "pending_write_count": len(pending), "events": events,
            "deferred_not_accepted": any(e.get("event_type") == "MARK_DEFERRED" and
                                           e.get("disposition") == "DEFERRED_NOT_ACCEPTED" for e in events)}


def verify_registry(root: Path, *, repo: Path | None = None) -> dict[str, Any]:
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(root).resolve()
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    temp = Path(os.environ.get("TEMP", os.environ.get("TMP", "C:/Temp"))).resolve() / ".isolated"
    if root != canonical_root and temp not in root.parents:
        raise RegistrySuccessorError("REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED")
    return _verify(root, repo, allow_pending=False)


def _verify_event_evidence(repo: Path, event: dict[str, Any]) -> None:
    ref = event.get("owner_decision_file")
    if not isinstance(ref, dict) or not isinstance(ref.get("path"), str) or not SHA.fullmatch(str(ref.get("sha256", ""))):
        raise RegistrySuccessorError("OWNER_DECISION_REFERENCE_INVALID")
    decision_path = (repo / ref["path"]).resolve()
    if repo not in decision_path.parents or decision_path.is_symlink() or not decision_path.is_file() or _sha(decision_path) != ref["sha256"]:
        raise RegistrySuccessorError("OWNER_DECISION_EVIDENCE_CHANGED")
    try:
        raw = decision_path.read_bytes()
        record = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistrySuccessorError("OWNER_DECISION_EVIDENCE_CORRUPT") from exc
    if (raw != canonical(record) + b"\n" or
            record.get("record_sha256") != digest({**record, "record_sha256": None}) or
            record.get("decision_id") != event.get("owner_decision_id") or
            record.get("record_sha256") != event.get("owner_decision_record_sha256") or
            _decision_evidence_hashes(record) != event.get("evidence_sha256")):
        raise RegistrySuccessorError("OWNER_DECISION_EVIDENCE_BINDING_INVALID")
    gate = event.get("gate_id")
    operation = next((name for name, spec in OPS.items() if spec[0] == gate), None)
    if operation is None:
        raise RegistrySuccessorError("OWNER_DECISION_GATE_UNKNOWN")
    loaded, _ = _load_decision(decision_path, repo, operation)
    if loaded != record:
        raise RegistrySuccessorError("OWNER_DECISION_SCHEMA_OR_SCOPE_INVALID")
    scope = record.get("scope", {})
    source_hashes = scope.get("source_sha256", {})
    evidence = scope.get("evidence", [])
    references = {str(item.get("path")): item.get("sha256") for item in evidence if isinstance(item, dict)}
    references.update(source_hashes)
    for relative, expected in references.items():
        evidence_path = (repo / relative).resolve()
        if (repo not in evidence_path.parents or evidence_path.is_symlink() or not evidence_path.is_file() or
                _sha(evidence_path) != expected):
            raise RegistrySuccessorError("OWNER_DECISION_SOURCE_EVIDENCE_CHANGED:" + str(relative))


def _decision_evidence_hashes(record: dict[str, Any]) -> dict[str, str]:
    scope = record.get("scope", {})
    evidence = scope.get("evidence", [])
    source_hashes = scope.get("source_sha256", {})
    result = {}
    if isinstance(evidence, list):
        for item in evidence:
            if isinstance(item, dict) and isinstance(item.get("path"), str):
                result[item["path"]] = item.get("sha256")
    if isinstance(source_hashes, dict):
        result.update(source_hashes)
    return result


def _load_decision(path: Path, repo: Path, operation: str) -> tuple[dict[str, Any], dict[str, str]]:
    gate, decision_type, decision, target, defer = OPS[operation]
    try:
        raw = Path(path).read_bytes()
        record = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistrySuccessorError("OWNER_DECISION_INVALID") from exc
    if raw != canonical(record) + b"\n" or record.get("record_sha256") != digest({**record, "record_sha256": None}):
        raise RegistrySuccessorError("OWNER_DECISION_DIGEST_INVALID")
    scope = record.get("scope", {})
    owner = record.get("owner", {})
    hashes = _decision_evidence_hashes(record)
    if (record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
        owner.get("full_identity") != OWNER or owner.get("stable_owner_identifier") != OWNER or
        not isinstance(owner.get("authority"), str) or not owner.get("authority") or
        record.get("decision_type") != decision_type or record.get("decision") != decision or
        not record.get("decision_id") or not isinstance(record.get("decided_at_utc"), str) or
        scope.get("charter_sha256") != CHARTER or CHARTER not in owner.get("role", "") or
        scope.get("operation") != operation or scope.get("gate_id") != gate or
        scope.get("next_admin_gate") != target or scope.get("scope_class") != "ADMINISTRATIVE_ONLY" or
        scope.get("production_authority_granted") is not False or
        not isinstance(scope.get("registry_sequence"), int) or
        not re.fullmatch(r"[0-9a-f]{64}", str(scope.get("registry_head_sha256", "")))):
        raise RegistrySuccessorError("OWNER_DECISION_BINDING_MISMATCH")
    if defer and (scope.get("policy_status") != "UNACCEPTED_INACTIVE" or scope.get("phase_journal_activation") is not False or
                  scope.get("current_gate") != gate or scope.get("successor_gate") != target or
                  not str(scope.get("reason", "")).strip() or not str(scope.get("reconsideration_condition", "")).strip()):
        raise RegistrySuccessorError("DEFERRAL_SCOPE_INVALID")
    if operation == "accept-exception-policy":
        if (scope.get("phase_journal_activation") is not False or
                not SHA.fullmatch(str(scope.get("amendment_sha256", ""))) or
                not SHA.fullmatch(str(scope.get("prefix_erratum_sha256", ""))) or
                not str(scope.get("policy_amendment_id", "")).strip() or
                scope["amendment_sha256"] not in hashes.values() or
                scope["prefix_erratum_sha256"] not in hashes.values()):
            raise RegistrySuccessorError("EXCEPTION_POLICY_ACCEPTANCE_SCOPE_INVALID")
    if operation == "qualify-exception-source":
        for name in ("candidate_zip_sha256", "source_inventory_sha256", "effective_source_map_sha256",
                     "forecast_binding_sha256", "accepted_prefix_proof_sha256"):
            if not SHA.fullmatch(str(scope.get(name, ""))) or scope[name] not in hashes.values():
                raise RegistrySuccessorError("EXCEPTION_SOURCE_QUALIFICATION_SCOPE_INVALID:" + name)
    if operation == "authorize-june27-exception" and (
        scope.get("historical_date") != "2023-06-27" or
        scope.get("failed_attempt_id") != "b6d0a70da88a4888903ee5d6734b9158" or
        scope.get("failed_phase") != "UNKNOWN_PHASE" or scope.get("ordinary_attempt_count") != 1 or
        scope.get("max_attempts") != 1 or scope.get("retry_dates") != [] or
            scope.get("parent_plan_sha256") != PARENT_PLAN_SHA256 or
            scope.get("source_binding_count") != 73 or
            scope.get("source_bindings_sha256") != SOURCE_BINDINGS_SHA256 or
            scope.get("effective_source_map_sha256") != EFFECTIVE_SOURCE_MAP_SHA256 or
            scope.get("accepted_prefix_proof_sha256") != ACCEPTED_PREFIX_SHA256 or
            not all(SHA.fullmatch(str(scope.get(name, ""))) and scope[name] in hashes.values()
                    for name in ("failed_attempt_evidence_sha256", "original_stop_sha256", "original_lease_evidence_sha256")) or
        not re.fullmatch(r"[0-9a-f]{32}", str(scope.get("exception_attempt_id", ""))) or
        scope.get("exception_attempt_id") == "b6d0a70da88a4888903ee5d6734b9158"):
        raise RegistrySuccessorError("EXCEPTIONAL_ATTEMPT_SCOPE_INVALID")
    paths = list(hashes)
    if not hashes or len(paths) != len(set(paths)):
        raise RegistrySuccessorError("OWNER_EVIDENCE_INVENTORY_INVALID")
    for rel, expected_hash in hashes.items():
        evidence = (repo / rel).resolve()
        if repo not in evidence.parents or evidence.is_symlink() or not evidence.is_file() or _sha(evidence) != expected_hash:
            raise RegistrySuccessorError("OWNER_EVIDENCE_HASH_MISMATCH:" + rel)
    decision_path = Path(path).resolve()
    if repo not in decision_path.parents:
        raise RegistrySuccessorError("OWNER_DECISION_OUTSIDE_REPOSITORY")
    return record, {"path": decision_path.relative_to(repo).as_posix(), "sha256": hashlib.sha256(raw).hexdigest()}


def _events_for(operation: str, decision: dict[str, Any], decision_ref: dict[str, str],
                first_sequence: int, previous: str) -> list[dict[str, Any]]:
    gate, decision_type, result, next_gate, defer = OPS[operation]
    kinds = ("GATE_OPENED", "GATE_CLOSED", "GATE_DOCUMENTED", "OWNER_DECISION",
             "MARK_DEFERRED" if defer else "MARK_ACCEPTED", "ADVANCE")
    events = []
    for offset, kind in enumerate(kinds):
        event_id = hashlib.sha256(f"{decision['decision_id']}:{first_sequence+offset}:{kind}".encode()).hexdigest()[:32]
        event = {
            "record_type": RECORD_TYPE, "registry_version": VERSION,
            "sequence": first_sequence + offset, "event_id": event_id, "event_type": kind,
            "gate_id": gate, "decision_type": decision_type, "decision": result,
            "scope_class": "ADMINISTRATIVE_ONLY", "owner_identity": OWNER,
            "stable_owner_identifier": OWNER, "charter_sha256": CHARTER,
            "owner_decision_id": decision["decision_id"], "owner_decision_record_sha256": decision["record_sha256"],
            "owner_decision_file": decision_ref, "evidence_sha256": _decision_evidence_hashes(decision),
            "next_admin_gate": next_gate if kind == "ADVANCE" else None,
            "disposition": "DEFERRED_NOT_ACCEPTED" if kind == "MARK_DEFERRED" else None,
            "phase_journal_activation": False, "live_production_authorized": False,
            "previous_record_sha256": previous, "record_sha256": None,
        }
        event["record_sha256"] = digest(event)
        events.append(event)
        previous = event["record_sha256"]
    return events


def _lock(path: Path):
    import msvcrt
    stream = path.open("a+b")
    if stream.seek(0, os.SEEK_END) == 0:
        stream.write(b"0"); stream.flush(); os.fsync(stream.fileno())
    stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
    return stream


def _unlock(stream) -> None:
    import msvcrt
    stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1); stream.close()


def _publish(root: Path, event: dict[str, Any], inject=lambda _stage: None) -> None:
    raw = canonical(event) + b"\n"
    target = root / f"{event['sequence']:08d}_{event['event_id']}.json"
    pending = root / f".pending-{event['event_id']}.json"
    if target.exists():
        if target.read_bytes() != raw:
            raise RegistrySuccessorError("EVENT_ID_CONFLICT")
        if pending.exists():
            if pending.read_bytes() != raw:
                raise RegistrySuccessorError("PENDING_EVENT_CONFLICT")
            pending.unlink()
        return
    if pending.exists():
        if pending.read_bytes() != raw:
            raise RegistrySuccessorError("PENDING_EVENT_CONFLICT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        inject(f"after_pending_fsync_{event['sequence']}")
    if target.exists():
        if target.read_bytes() != raw:
            raise RegistrySuccessorError("CONCURRENT_EVENT_CONFLICT")
    elif os.name == "nt":
        try:
            # Reuse the accepted registry's write-through, no-replace publish.
            v100._move_file_write_through(pending, target)
        except OSError as exc:
            if not target.is_file() or target.read_bytes() != raw:
                raise RegistrySuccessorError("DURABLE_EVENT_PUBLISH_FAILED") from exc
    else:  # pragma: no cover - production qualification is Windows-specific
        try:
            os.rename(pending, target)
            with target.open("rb") as stream:
                os.fsync(stream.fileno())
        except OSError as exc:
            if not target.is_file() or target.read_bytes() != raw:
                raise RegistrySuccessorError("DURABLE_EVENT_PUBLISH_FAILED") from exc
    inject(f"after_publish_{event['sequence']}")
    if target.read_bytes() != raw:
        raise RegistrySuccessorError("EVENT_READBACK_MISMATCH")
    pending.unlink(missing_ok=True)


def append_decision(operation: str, registry_root: Path, decision_path: Path, *,
                    repo: Path | None = None, live_authorized: bool = False,
                    inject=lambda _stage: None) -> dict[str, Any]:
    if operation not in OPS:
        raise RegistrySuccessorError("OPERATION_NOT_SUPPORTED")
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(registry_root).resolve()
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    temp = Path(os.environ.get("TEMP", os.environ.get("TMP", "C:/Temp"))).resolve() / ".isolated"
    is_live = root == canonical_root
    if root != canonical_root and temp not in root.parents:
        raise RegistrySuccessorError("REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED")
    if is_live and not live_authorized:
        raise RegistrySuccessorError("EXPLICIT_LIVE_REGISTRY_AUTHORIZATION_REQUIRED")
    root.mkdir(parents=True, exist_ok=True)
    with _local_guard:
        local_lock = _local_locks.setdefault(str(root).casefold(), threading.RLock())
    with local_lock:
      lock = _lock(root / ".writer-v102.lock")
      try:
        decision, decision_ref = _load_decision(decision_path, repo, operation)
        verified = _verify(root, repo, allow_pending=True)
        anchor_sequence = decision["scope"]["registry_sequence"]
        anchor_hash = decision["scope"]["registry_head_sha256"]
        if anchor_sequence < ANCHOR_SEQUENCE or anchor_sequence > verified["event_count"]:
            raise RegistrySuccessorError("DECISION_ANCHOR_SEQUENCE_INVALID")
        anchor = verified["events"][anchor_sequence - 1]
        if anchor.get("record_sha256") != anchor_hash:
            raise RegistrySuccessorError("STALE_REGISTRY_HEAD")
        gate, _, _, _, _ = OPS[operation]
        expected = _events_for(operation, decision, decision_ref, anchor_sequence + 1, anchor_hash)
        committed = [e for e in verified["events"] if e.get("sequence", 0) > anchor_sequence]
        if len(committed) > len(expected):
            # A fully completed earlier decision is idempotent even after later gates;
            # any different record at its sequence remains a conflict.
            if len(committed) >= len(expected) and all(a == b for a, b in zip(committed, expected)):
                return {"status": "ALREADY_APPENDED", "event_count": verified["event_count"],
                        "head_sha256": verified["head_sha256"], "active_gate": verified["active_gate"]}
            raise RegistrySuccessorError("UNEXPECTED_DECISION_SUFFIX")
        if any(actual != wanted for actual, wanted in zip(committed, expected)):
            raise RegistrySuccessorError("DECISION_SUFFIX_CONFLICT")
        if anchor_sequence == verified["event_count"] and verified["active_gate"] != gate:
            raise RegistrySuccessorError("DECISION_GATE_NOT_ACTIVE")
        pending = verified["pending_paths"]
        if len(pending) > 1:
            raise RegistrySuccessorError("MULTIPLE_PENDING_EVENTS")
        if pending:
            idx = len(committed)
            # A crash may occur after hard-link publication but before pending
            # cleanup. In that case the exact event is already in the chain;
            # remove only the byte-identical redundant pending name.
            if idx and pending[0].name == f".pending-{expected[idx - 1]['event_id']}.json":
                prior_path = root / f"{expected[idx - 1]['sequence']:08d}_{expected[idx - 1]['event_id']}.json"
                if pending[0].read_bytes() != canonical(expected[idx - 1]) + b"\n" or not prior_path.is_file() or prior_path.read_bytes() != pending[0].read_bytes():
                    raise RegistrySuccessorError("PENDING_EVENT_NOT_AUTHORIZED_FOR_RECOVERY")
                pending[0].unlink()
                pending = []
            elif idx >= len(expected) or pending[0].name != f".pending-{expected[idx]['event_id']}.json" or pending[0].read_bytes() != canonical(expected[idx]) + b"\n":
                raise RegistrySuccessorError("PENDING_EVENT_NOT_AUTHORIZED_FOR_RECOVERY")
        for event in expected[len(committed):]:
            _publish(root, event, inject=inject)
        result = verify_registry(root, repo=repo)
        return {"status": "APPENDED", "event_count": result["event_count"],
                "head_sha256": result["head_sha256"], "active_gate": result["active_gate"],
                "pending_write_count": result["pending_write_count"],
                "deferred_not_accepted": result["deferred_not_accepted"]}
      finally:
        _unlock(lock)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Append a fixed, hash-bound administrative decision lifecycle")
    parser.add_argument("operation", choices=tuple(OPS))
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--decision", type=Path, required=True)
    parser.add_argument("--live-authorized", action="store_true")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(append_decision(args.operation, args.registry, args.decision,
              repo=args.repo, live_authorized=args.live_authorized), sort_keys=True))
        return 0
    except RegistrySuccessorError as exc:
        print(json.dumps({"decision": "BLOCKED", "blocker": str(exc)}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
