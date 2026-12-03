"""Single-purpose additive source-qualification subgate for the June 27 preflight.

This successor preserves the accepted 42-event chain and active canary-admission
gate. It can append only one child qualification lifecycle under that gate; its
ADVANCE returns to the same admission gate. It is not a general gate scheduler.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

# Direct PowerShell execution from repository root is a supported operator
# surface; make imports independent of an externally configured PYTHONPATH.
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO_ROOT), str(REPO_ROOT / "src")]

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_admin_decision_registry_v100 as v100

OWNER = "Tony Greener"
CHARTER = v102.CHARTER
BASE_SEQUENCE = 42
BASE_HEAD = "015f0e588eda4d7e08e30fe657c4eee621b3f0d3af6ebce5ca54bf330fc0a34a"
PARENT_GATE = v102.GATE_ADMISSION
GATE_ADMISSION = v102.GATE_ADMISSION
GATE_POLICY = v102.GATE_POLICY
GATE_SOURCE = v102.GATE_SOURCE
GATE_EXCEPTION = v102.GATE_EXCEPTION
GATE = "ADMIN_SUSTAIN103_JUNE27_RETIREMENT_PREFLIGHT_SOURCE_QUALIFICATION_V100"
NEXT_GATE = PARENT_GATE
RECORD_TYPE = "SIGNALFORGE_ADMIN_GOVERNANCE_EVENT_V103"
REGISTRY_VERSION = "signalforge-admin-registry-v103-june27-retirement-preflight-source"
SHA = re.compile(r"^[0-9a-f]{64}$")
EVENT_FILE = re.compile(r"^(\d{8})_([0-9a-f]{32})\.json$")
EVENTS = ("GATE_OPENED", "GATE_CLOSED", "GATE_DOCUMENTED", "OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE")
DECISION_TYPE = "SOURCE_QUALIFICATION"
OPERATION = "QUALIFY_SUSTAIN103_JUNE27_RETIREMENT_AWARE_PREFLIGHT_SOURCE"
DATE = "2023-06-27"
BATCH_ID = "sustain103-june27-canary"
CONTROLLER = "tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py"
OLD_CONTROLLER_SHA256 = "291179ad2f9145cab900991e7dd891bdbbddb7877f5d6aea647126c018d0ca86"
BASE_EFFECTIVE_SOURCE_MAP_SHA256 = "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4"


class RegistryV103Blocked(RuntimeError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json(path: Path, code: str) -> dict[str, Any]:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise RegistryV103Blocked(code)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryV103Blocked(code) from exc
    if not isinstance(value, dict):
        raise RegistryV103Blocked(code)
    return value


def _base42(repo: Path, root: Path) -> dict[str, Any]:
    """Verify the unchanged v100/v102 prefix without asking v102 to parse v103."""
    pref = v102._prefix(repo, root)
    events = list(pref["events"])
    previous = events[-1]["record_sha256"]
    active_gate = events[-1].get("next_admin_gate")
    files = pref["files"]
    if len(files) < BASE_SEQUENCE:
        raise RegistryV103Blocked("ACCEPTED_42_EVENT_PREFIX_REQUIRED")
    for sequence, event_id, path in files[len(events):BASE_SEQUENCE]:
        raw = path.read_bytes()
        try:
            event = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryV103Blocked("BASE_EVENT_CORRUPT") from exc
        if (raw != v102.canonical(event) + b"\n" or
            event.get("record_type") != v102.RECORD_TYPE or
            event.get("registry_version") != v102.VERSION or
            event.get("sequence") != sequence or event.get("event_id") != event_id or
            event.get("previous_record_sha256") != previous or
            event.get("record_sha256") != digest({**event, "record_sha256": None})):
            raise RegistryV103Blocked("BASE_EVENT_CHAIN_INVALID")
        v102._validate_order(events, event, active_gate)
        v102._verify_event_evidence(repo, event)
        events.append(event)
        previous = event["record_sha256"]
        if event.get("event_type") == "ADVANCE":
            active_gate = event.get("next_admin_gate")
    if (len(events) != BASE_SEQUENCE or previous != BASE_HEAD or
        active_gate != PARENT_GATE):
        raise RegistryV103Blocked("CURRENT_ADMISSION_ANCHOR_MISMATCH")
    if any(item[0] != i + 1 for i, item in enumerate(files[:BASE_SEQUENCE])):
        raise RegistryV103Blocked("BASE_SEQUENCE_GAP")
    return {"events": events, "files": files, "active_gate": active_gate,
            "head_sha256": previous, "event_count": BASE_SEQUENCE,
            "authority": pref["authority"]}


def _scope_decision(path: Path, repo: Path) -> tuple[dict[str, Any], dict[str, str]]:
    path = Path(path).resolve()
    if repo not in path.parents:
        raise RegistryV103Blocked("OWNER_DECISION_OUTSIDE_REPOSITORY")
    record = _read_json(path, "OWNER_DECISION_INVALID")
    if (record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
        record.get("record_sha256") != digest({**record, "record_sha256": None})):
        raise RegistryV103Blocked("OWNER_DECISION_DIGEST_INVALID")
    owner = record.get("owner", {})
    scope = record.get("scope", {})
    if (owner.get("full_identity") != OWNER or owner.get("stable_owner_identifier") != OWNER or
        CHARTER not in owner.get("role", "") or
        record.get("decision_type") != DECISION_TYPE or record.get("decision") != "APPROVE" or
        scope.get("operation") != OPERATION or scope.get("scope_class") != "ADMINISTRATIVE_ONLY" or
        scope.get("gate_id") != GATE or scope.get("parent_gate_id") != PARENT_GATE or
        scope.get("next_admin_gate") != NEXT_GATE or
        scope.get("registry_sequence") != BASE_SEQUENCE or
        scope.get("registry_head_sha256") != BASE_HEAD or
        scope.get("batch_id") != BATCH_ID or scope.get("dates") != [DATE] or
        scope.get("max_dates") != 1 or scope.get("production_authority_granted") is not False or
        scope.get("effective_source_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256 or
        scope.get("live_production_authorized") is not False or
        scope.get("permit_issuance_authorized") is not False or
        scope.get("lease_activation_authorized") is not False):
        raise RegistryV103Blocked("OWNER_DECISION_SCOPE_INVALID")
    evidence = scope.get("evidence_sha256")
    if not isinstance(evidence, dict) or not evidence:
        raise RegistryV103Blocked("OWNER_EVIDENCE_INVENTORY_INVALID")
    for relative, expected in evidence.items():
        if not isinstance(relative, str) or not SHA.fullmatch(str(expected)):
            raise RegistryV103Blocked("OWNER_EVIDENCE_HASH_FORMAT_INVALID")
        target = (repo / relative).resolve()
        if (repo not in target.parents or target.is_symlink() or not target.is_file() or
            sha(target) != expected):
            raise RegistryV103Blocked("OWNER_EVIDENCE_HASH_MISMATCH:" + relative)
    expected_transition = scope.get("source_transition", {})
    if (expected_transition.get("path") != CONTROLLER or
        expected_transition.get("previous_sha256") != OLD_CONTROLLER_SHA256 or
        not SHA.fullmatch(str(expected_transition.get("successor_sha256", ""))) or
        expected_transition.get("successor_sha256") not in evidence.values()):
        raise RegistryV103Blocked("SOURCE_TRANSITION_SCOPE_INVALID")
    return record, {"path": path.relative_to(repo).as_posix(), "sha256": sha(path)}


def _events_for(decision: dict[str, Any], decision_ref: dict[str, str], first: int,
                previous: str) -> list[dict[str, Any]]:
    events = []
    for offset, kind in enumerate(EVENTS):
        sequence = first + offset
        event_id = hashlib.sha256(f"{decision['decision_id']}:{sequence}:{kind}".encode()).hexdigest()[:32]
        event = {
            "record_type": RECORD_TYPE, "registry_version": REGISTRY_VERSION,
            "sequence": sequence, "event_id": event_id, "event_type": kind,
            "gate_id": GATE, "parent_gate_id": PARENT_GATE, "next_admin_gate": NEXT_GATE if kind == "ADVANCE" else None,
            "decision_type": DECISION_TYPE, "decision": "APPROVE",
            "scope_class": "ADMINISTRATIVE_ONLY", "owner_identity": OWNER,
            "stable_owner_identifier": OWNER, "charter_sha256": CHARTER,
            "owner_decision_id": decision["decision_id"],
            "owner_decision_record_sha256": decision["record_sha256"],
            "owner_decision_file": decision_ref,
            "evidence_sha256": decision["scope"]["evidence_sha256"],
            "live_production_authorized": False, "permit_issuance_authorized": False,
            "lease_activation_authorized": False,
            "previous_record_sha256": previous, "record_sha256": None,
        }
        event["record_sha256"] = digest(event)
        events.append(event)
        previous = event["record_sha256"]
    return events


def _suffix(root: Path) -> list[tuple[int, str, Path]]:
    try:
        files = v102._event_files(root)
    except Exception as exc:
        raise RegistryV103Blocked("REGISTRY_EVENT_INVENTORY_INVALID") from exc
    if len(files) < BASE_SEQUENCE:
        raise RegistryV103Blocked("ACCEPTED_42_EVENT_PREFIX_REQUIRED")
    return files[BASE_SEQUENCE:]


def verify_registry(registry_root: Path, *, repo: Path | None = None) -> dict[str, Any]:
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(registry_root).resolve()
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    isolated_roots = ((repo / "artifacts/current_run/.isolated").resolve(),
                      (repo / "artifacts/srjpf").resolve())
    if root != canonical_root and not any(base == root or base in root.parents for base in isolated_roots):
        raise RegistryV103Blocked("REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED")
    base = _base42(repo, root)
    suffix = _suffix(root)
    pending = sorted(root.glob(".pending-*.json"))
    if pending:
        raise RegistryV103Blocked("PENDING_APPEND_REQUIRES_EXACT_RECOVERY")
    if len(suffix) == 0:
        return {**base, "pending_write_count": 0, "source_transition_accepted": False,
                "events": base["events"]}
    if len(suffix) != len(EVENTS):
        raise RegistryV103Blocked("SOURCE_TRANSITION_LIFECYCLE_INCOMPLETE")
    previous = BASE_HEAD
    events = list(base["events"])
    decision = None
    for offset, (sequence, event_id, path) in enumerate(suffix):
        raw = path.read_bytes()
        try:
            event = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryV103Blocked("SOURCE_TRANSITION_EVENT_CORRUPT") from exc
        kind = EVENTS[offset]
        if (raw != canonical(event) + b"\n" or event.get("record_type") != RECORD_TYPE or
            event.get("registry_version") != REGISTRY_VERSION or event.get("sequence") != sequence or
            event.get("event_id") != event_id or event.get("event_type") != kind or
            event.get("gate_id") != GATE or event.get("parent_gate_id") != PARENT_GATE or
            event.get("previous_record_sha256") != previous or
            event.get("record_sha256") != digest({**event, "record_sha256": None}) or
            event.get("owner_identity") != OWNER or event.get("stable_owner_identifier") != OWNER or
            event.get("charter_sha256") != CHARTER or event.get("decision_type") != DECISION_TYPE or
            event.get("decision") != "APPROVE" or event.get("scope_class") != "ADMINISTRATIVE_ONLY" or
            event.get("live_production_authorized") is not False or
            event.get("permit_issuance_authorized") is not False or
            event.get("lease_activation_authorized") is not False):
            raise RegistryV103Blocked("SOURCE_TRANSITION_EVENT_BINDING_INVALID")
        if kind == "ADVANCE" and event.get("next_admin_gate") != PARENT_GATE:
            raise RegistryV103Blocked("SOURCE_TRANSITION_PARENT_GATE_NOT_RESTORED")
        if kind != "ADVANCE" and event.get("next_admin_gate") is not None:
            raise RegistryV103Blocked("SUBGATE_EVENT_UNEXPECTED_TARGET")
        ref = event.get("owner_decision_file", {})
        decision_path = (repo / str(ref.get("path", ""))).resolve()
        if (repo not in decision_path.parents or not decision_path.is_file() or
            decision_path.is_symlink() or sha(decision_path) != ref.get("sha256")):
            raise RegistryV103Blocked("SOURCE_TRANSITION_OWNER_RECORD_REFERENCE_INVALID")
        current, current_ref = _scope_decision(decision_path, repo)
        if current_ref != ref or current.get("decision_id") != event.get("owner_decision_id") or current.get("record_sha256") != event.get("owner_decision_record_sha256"):
            raise RegistryV103Blocked("SOURCE_TRANSITION_OWNER_RECORD_MISMATCH")
        if event.get("evidence_sha256") != current["scope"]["evidence_sha256"]:
            raise RegistryV103Blocked("SOURCE_TRANSITION_EVIDENCE_BINDING_MISMATCH")
        if decision is None:
            decision = current
        elif current != decision:
            raise RegistryV103Blocked("SOURCE_TRANSITION_DECISION_CHANGED")
        events.append(event)
        previous = event["record_sha256"]
    return {"event_count": BASE_SEQUENCE + len(EVENTS), "head_sha256": previous,
            "active_gate": PARENT_GATE, "pending_write_count": 0,
            "source_transition_accepted": True, "events": events,
            "source_transition_decision": decision}


def append_source_qualification(registry_root: Path, decision_path: Path, *,
                                repo: Path | None = None, live_authorized: bool = False,
                                inject=lambda _stage: None) -> dict[str, Any]:
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(registry_root).resolve()
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    isolated_roots = ((repo / "artifacts/current_run/.isolated").resolve(),
                      (repo / "artifacts/srjpf").resolve())
    is_live = root == canonical_root
    if root != canonical_root and not any(base == root or base in root.parents for base in isolated_roots):
        raise RegistryV103Blocked("REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED")
    if is_live and not live_authorized:
        raise RegistryV103Blocked("EXPLICIT_LIVE_REGISTRY_AUTHORIZATION_REQUIRED")
    if not root.is_dir():
        raise RegistryV103Blocked("EXISTING_REGISTRY_ROOT_REQUIRED")
    decision, decision_ref = _scope_decision(decision_path, repo)
    import msvcrt
    lock_path = root / ".writer-v102.lock"
    with v102._local_guard:
        lock = v102._local_locks.setdefault(str(root).casefold(), __import__("threading").RLock())
    with lock:
        stream = v102._lock(lock_path)
        try:
            # Re-read the decision and all bound evidence after taking the
            # writer lock so a concurrent replacement cannot pass a stale
            # pre-lock validation and then be committed.
            locked_decision, locked_ref = _scope_decision(decision_path, repo)
            if locked_decision != decision or locked_ref != decision_ref:
                raise RegistryV103Blocked("OWNER_DECISION_CHANGED_DURING_LOCK_ACQUISITION")
            base = _base42(repo, root)
            suffix = _suffix(root)
            expected = _events_for(decision, decision_ref, BASE_SEQUENCE + 1, BASE_HEAD)
            committed = []
            for offset, item in enumerate(suffix):
                sequence, event_id, path = item
                if offset >= len(expected) or sequence != expected[offset]["sequence"] or event_id != expected[offset]["event_id"] or path.read_bytes() != canonical(expected[offset]) + b"\n":
                    raise RegistryV103Blocked("SOURCE_TRANSITION_SUFFIX_CONFLICT")
                committed.append(expected[offset])
            pending = sorted(root.glob(".pending-*.json"))
            if len(pending) > 1:
                raise RegistryV103Blocked("MULTIPLE_PENDING_SOURCE_EVENTS")
            if pending:
                index = len(committed)
                if index >= len(expected) or pending[0].name != f".pending-{expected[index]['event_id']}.json" or pending[0].read_bytes() != canonical(expected[index]) + b"\n":
                    raise RegistryV103Blocked("PENDING_SOURCE_EVENT_NOT_AUTHORIZED")
            elif len(committed) == len(expected):
                result = verify_registry(root, repo=repo)
                return {"status": "ALREADY_APPENDED", "event_count": result["event_count"], "head_sha256": result["head_sha256"], "active_gate": result["active_gate"]}
            for event in expected[len(committed):]:
                v102._publish(root, event, inject=inject)
            result = verify_registry(root, repo=repo)
            return {"status": "APPENDED", "event_count": result["event_count"],
                    "head_sha256": result["head_sha256"], "active_gate": result["active_gate"],
                    "pending_write_count": 0}
        finally:
            v102._unlock(stream)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="June 27-only retirement-aware source qualification subgate")
    parser.add_argument("operation", choices=("verify", "qualify-retirement-preflight-source"))
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--decision", type=Path)
    parser.add_argument("--live-authorized", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.operation == "verify":
            result = verify_registry(args.registry, repo=args.repo)
        else:
            if args.decision is None:
                raise RegistryV103Blocked("OWNER_DECISION_REQUIRED")
            result = append_source_qualification(args.registry, args.decision,
                    repo=args.repo, live_authorized=args.live_authorized)
        print(json.dumps(result, sort_keys=True))
        return 0
    except RegistryV103Blocked as exc:
        print(json.dumps({"decision": "BLOCKED", "blocker": str(exc)}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
