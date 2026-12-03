"""Fixture-only candidate for a one-gate administrative deferral.

This module reads and validates the accepted v100 registry but can write only
under the package's explicit .isolated fixture directory. It has no production
append API and cannot activate or accept the deferred phase-journal policy.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any, Callable, Iterator

from tools.workflow.governance import signalforge_admin_decision_registry_v100 as v100


VERSION = "signalforge-admin-decision-registry-v101-deferral-candidate"
EVENT_TYPE = "SIGNALFORGE_ADMIN_GOVERNANCE_EVENT_V101_CANDIDATE"
ACTIVE_GATE = "ADMIN_OBSERVATION_ONLY_JOURNAL_POLICY_REVIEW_V100"
NEXT_GATE = "ADMIN_SUSTAIN103_JUNE27_EXCEPTION_POLICY_ACCEPTANCE_V100"
OWNER = "Tony Greener"
EXPECTED_SEQUENCE = 18
EXPECTED_HEAD = "1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd"
POLICY_PATH = "docs/recovery/sustain103_observation_only_phase_journal_approval_contract_v100.md"
POLICY_SHA256 = "e9945711867b57e5c4a938cb024da1175a9a96ec88e25c359c4b9adfaeee8db9"
POLICY_IDENTITY = {
    "gate_id": ACTIVE_GATE,
    "artifact_path": POLICY_PATH,
    "artifact_sha256": POLICY_SHA256,
    "status": "UNACCEPTED_INACTIVE",
}
_EVENT_FILE = re.compile(r"^(\d{8})_([0-9a-f]{32})\.json$")
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class DeferralError(RuntimeError):
    """Fail-closed candidate validation or fixture write error."""


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _repo_path(path: str, repo: Path) -> Path:
    candidate = (repo / path).resolve()
    if repo.resolve() not in candidate.parents:
        raise DeferralError("EVIDENCE_PATH_ESCAPES_REPOSITORY")
    return candidate


def _fixture_path(root: Path, repo: Path) -> Path:
    repo = repo.resolve()
    target = root.resolve()
    fixture_base = (Path(tempfile.gettempdir()) / ".isolated/signalforge_admin_registry_deferral_v101").resolve()
    if target == fixture_base or fixture_base not in target.parents or root.is_symlink():
        raise DeferralError("FIXTURE_ROOT_MUST_BE_UNDER_DEDICATED_ISOLATED_DIRECTORY")
    if (repo / "workflow/governance/decision_registry_v100").resolve() in target.parents:
        raise DeferralError("CANONICAL_REGISTRY_WRITE_FORBIDDEN")
    return target


def _lock_for(path: Path) -> threading.Lock:
    key = str(path.resolve()).casefold()
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


@contextmanager
def _process_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
            os.fsync(stream.fileno())
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:  # pragma: no cover - Windows is the qualification platform
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _accepted_anchor(repo: Path) -> dict[str, Any]:
    authority = v100.load_adopted_authority(repo)
    result = v100.verify_registry(repo / "workflow/governance/decision_registry_v100", authority, repo=repo)
    if (result["event_count"] != EXPECTED_SEQUENCE or result["head_sha256"] != EXPECTED_HEAD
            or result["pending_write_count"] != 0):
        raise DeferralError("ACCEPTED_REGISTRY_ANCHOR_MISMATCH")
    if result["events"][-1].get("next_admin_gate") != ACTIVE_GATE:
        raise DeferralError("ACTIVE_GATE_MISMATCH")
    return {"events": result["events"], "authority": authority,
            "sequence": result["event_count"], "head_sha256": result["head_sha256"]}


def _validate_owner_decision(record: dict[str, Any], *, anchor: dict[str, Any],
                             reason: str, reconsideration_condition: str) -> dict[str, Any]:
    if not isinstance(record, dict) or record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION":
        raise DeferralError("OWNER_DECISION_REQUIRED")
    body = dict(record)
    claimed = body.get("record_sha256")
    body["record_sha256"] = None
    if claimed != digest(body):
        raise DeferralError("OWNER_DECISION_HASH_INVALID")
    owner = record.get("owner", {})
    if owner.get("full_identity") != OWNER or owner.get("stable_owner_identifier") != OWNER:
        raise DeferralError("OWNER_IDENTITY_MISMATCH")
    expected_authority = {
        "charter_sha256": anchor["authority"]["charter_sha256"],
        "adoption_file_sha256": anchor["authority"]["adoption_file_sha256"],
        "adoption_record_sha256": anchor["authority"]["adoption_record_sha256"],
    }
    if record.get("authority") != expected_authority:
        raise DeferralError("CHARTER_AUTHORITY_BINDING_MISMATCH")
    if record.get("decision") != "DEFER" or record.get("decision_type") != "ADMIN_GATE_DEFERRAL":
        raise DeferralError("DEFERRAL_DECISION_REQUIRED")
    if not isinstance(record.get("decided_at_utc"), str) or not record["decided_at_utc"].endswith("Z"):
        raise DeferralError("OWNER_DECISION_TIMESTAMP_INVALID")
    scope = record.get("scope", {})
    exact = {
        "operation": "DEFER_ACTIVE_ADMIN_GATE",
        "registry_sequence": EXPECTED_SEQUENCE,
        "registry_head_sha256": EXPECTED_HEAD,
        "active_gate": ACTIVE_GATE,
        "successor_gate": NEXT_GATE,
        "reason": reason,
        "policy_identity": POLICY_IDENTITY,
        "reconsideration_condition": reconsideration_condition,
        "phase_journal_activation": False,
        "production_authority": False,
        "permit_issuance": False,
        "lease_creation": False,
        "historical_reconstruction": False,
    }
    if any(scope.get(key) != value for key, value in exact.items()):
        raise DeferralError("OWNER_DEFERRAL_SCOPE_MISMATCH")
    if not reason.strip() or not reconsideration_condition.strip():
        raise DeferralError("DEFERRAL_RATIONALE_OR_RECONSIDERATION_REQUIRED")
    if scope.get("owner_identity") != OWNER:
        raise DeferralError("OWNER_SCOPE_IDENTITY_MISMATCH")
    if anchor["authority"]["owner_identity"] != OWNER:
        raise DeferralError("ADOPTED_OWNER_MISMATCH")
    return record


def _validate_implementation_authorization(record: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(record, dict) or record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION":
        raise DeferralError("IMPLEMENTATION_AUTHORIZATION_REQUIRED")
    body = dict(record)
    claimed = body.get("record_sha256")
    body["record_sha256"] = None
    if claimed != digest(body):
        raise DeferralError("IMPLEMENTATION_AUTHORIZATION_HASH_INVALID")
    owner = record.get("owner", {})
    scope = record.get("scope", {})
    if (owner.get("full_identity") != OWNER or owner.get("stable_owner_identifier") != OWNER
            or record.get("decision") != "APPROVE"
            or record.get("decision_type") != "ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION"
            or scope.get("operation") != "DEVELOP_AND_TEST_ADMIN_GATE_DEFERRAL_V101"
            or scope.get("production_registry_write") is not False):
        raise DeferralError("IMPLEMENTATION_AUTHORIZATION_SCOPE_INVALID")
    return record


def _persist_support(root: Path, name: str, record: dict[str, Any]) -> dict[str, str]:
    support = root / "support"
    support.mkdir(parents=True, exist_ok=True)
    raw = canonical(record) + b"\n"
    path = support / name
    if path.exists():
        if path.read_bytes() != raw:
            raise DeferralError("CONFLICTING_FIXTURE_AUTHORIZATION")
    else:
        with path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    return {"path": str(path.resolve()), "file_sha256": sha256(raw), "record_sha256": record["record_sha256"]}


def _support_ref(root: Path, name: str, record: dict[str, Any]) -> dict[str, str]:
    """Read-only verification of a previously persisted fixture authorization."""
    path = root / "support" / name
    raw = canonical(record) + b"\n"
    if not path.is_file() or path.read_bytes() != raw:
        raise DeferralError("FIXTURE_AUTHORIZATION_MISSING_OR_CHANGED")
    return {"path": str(path.resolve()), "file_sha256": sha256(raw), "record_sha256": record["record_sha256"]}


def _event_body(*, sequence: int, event_type: str, previous_hash: str,
                authorization_ref: dict[str, str], authority: dict[str, str],
                owner_ref: dict[str, str], policy_ref: dict[str, str],
                owner_decision: dict[str, Any], reason: str,
                reconsideration_condition: str) -> dict[str, Any]:
    owner_event = event_type in {"OWNER_DECISION", "MARK_DEFERRED", "ADVANCE"}
    decision_type = "ADMIN_GATE_DEFERRAL" if owner_event else "ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION"
    occurred = owner_decision["decided_at_utc"]
    event_id = hashlib.sha256(f"{sequence}:{event_type}:{owner_decision['record_sha256']}".encode()).hexdigest()[:32]
    body: dict[str, Any] = {
        "record_type": EVENT_TYPE,
        "registry_version": VERSION,
        "sequence": sequence,
        "event_id": event_id,
        "event_type": event_type,
        "gate_id": ACTIVE_GATE,
        "decision_type": decision_type,
        "decision": "DEFER" if owner_event else None,
        "operation": "DEFER_ACTIVE_ADMIN_GATE",
        "scope_class": "ADMINISTRATIVE_ONLY",
        "occurred_at_utc": occurred,
        "owner_identity": OWNER,
        "stable_owner_identifier": OWNER,
        "authority": authority,
        "authorization": authorization_ref,
        "previous_record_sha256": previous_hash,
        "record_sha256": None,
        "evidence": [
            {"path": POLICY_IDENTITY["artifact_path"], "sha256": policy_ref["sha256"]},
            {"path": "workflow/governance/decision_registry_v100/00000018_2ca2d29f5c154544863a9db25b4876b4.json",
             "sha256": EXPECTED_EVENT18_FILE_SHA256},
        ],
    }
    if event_type in {"OWNER_DECISION", "MARK_DEFERRED", "ADVANCE"}:
        body["deferral"] = {
            "status": "DEFERRED_NOT_ACCEPTED",
            "active_gate": ACTIVE_GATE,
            "successor_gate": NEXT_GATE,
            "reason": reason,
            "policy_identity": POLICY_IDENTITY,
            "reconsideration_condition": reconsideration_condition,
            "owner_decision_record_sha256": owner_ref["record_sha256"],
            "anchored_registry_sequence": EXPECTED_SEQUENCE,
            "anchored_registry_head_sha256": EXPECTED_HEAD,
            "phase_journal_activation": False,
            "production_authority": False,
        }
    if event_type == "ADVANCE":
        body["next_admin_gate"] = NEXT_GATE
    body["record_sha256"] = digest(body)
    return body


EXPECTED_EVENT18_FILE_SHA256 = "f18e9be58d24facb239a0bd1f602921d7a6799c5313fb76c49f879e6c3978e8d"
_SUFFIX_TYPES = ["GATE_OPENED", "GATE_CLOSED", "GATE_DOCUMENTED", "OWNER_DECISION", "MARK_DEFERRED", "ADVANCE"]


def initialize_fixture(fixture_root: Path, *, repo: Path | None = None) -> dict[str, Any]:
    """Copy the accepted 18-event prefix byte-for-byte into a dedicated fixture."""
    repo = (repo or v100.repository_root()).resolve()
    root = _fixture_path(Path(fixture_root), repo)
    anchor = _accepted_anchor(repo)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise DeferralError("FIXTURE_ROOT_NOT_EMPTY")
    source = repo / "workflow/governance/decision_registry_v100"
    for event in anchor["events"]:
        event_file = source / f"{event['sequence']:08d}_{event['event_id']}.json"
        target = root / event_file.name
        target.write_bytes(event_file.read_bytes())
    return verify_fixture_prefix(root, repo=repo)


def verify_fixture_prefix(fixture_root: Path, *, repo: Path | None = None) -> dict[str, Any]:
    repo = (repo or v100.repository_root()).resolve()
    root = _fixture_path(Path(fixture_root), repo)
    anchor = _accepted_anchor(repo)
    source = repo / "workflow/governance/decision_registry_v100"
    for event in anchor["events"]:
        name = f"{event['sequence']:08d}_{event['event_id']}.json"
        if not (root / name).is_file() or (root / name).read_bytes() != (source / name).read_bytes():
            raise DeferralError("ACCEPTED_PREFIX_BYTES_CHANGED")
    expected_names = {f"{event['sequence']:08d}_{event['event_id']}.json" for event in anchor["events"]}
    found = {p.name for p in root.iterdir() if _EVENT_FILE.fullmatch(p.name)}
    if not expected_names.issubset(found):
        raise DeferralError("FIXTURE_PREFIX_EVENT_SET_MISMATCH")
    return {"event_count": EXPECTED_SEQUENCE, "head_sha256": EXPECTED_HEAD,
            "pending_write_count": len(list(root.glob(".pending-*.json"))),
            "prefix_bytes_identical": True}


def _event_files(root: Path) -> list[tuple[int, str, Path]]:
    files = []
    for path in root.iterdir():
        match = _EVENT_FILE.fullmatch(path.name)
        if match:
            files.append((int(match.group(1)), match.group(2), path))
        elif path.suffix == ".json" and not path.name.startswith(".") and path.parent == root:
            raise DeferralError(f"UNRECOGNIZED_FIXTURE_RECORD:{path.name}")
    return sorted(files)


def _make_expected_events(root: Path, owner_decision: dict[str, Any], implementation_auth: dict[str, Any],
                           *, reason: str, reconsideration_condition: str, repo: Path) -> list[dict[str, Any]]:
    anchor = _accepted_anchor(repo)
    _validate_owner_decision(owner_decision, anchor=anchor, reason=reason,
                             reconsideration_condition=reconsideration_condition)
    _validate_implementation_authorization(implementation_auth)
    owner_ref = _support_ref(root, "owner_deferral_authorization.json", owner_decision)
    impl_ref = _support_ref(root, "implementation_authorization.json", implementation_auth)
    policy_bytes = _repo_path(POLICY_PATH, repo).read_bytes()
    if sha256(policy_bytes) != POLICY_SHA256:
        raise DeferralError("POLICY_IDENTITY_HASH_MISMATCH")
    policy_ref = {"path": POLICY_PATH, "sha256": POLICY_SHA256}
    authority = {key: anchor["authority"][key] for key in (
        "owner_identity", "stable_owner_identifier", "charter_sha256", "adoption_file_sha256", "adoption_record_sha256")}
    previous = EXPECTED_HEAD
    result = []
    for offset, event_type in enumerate(_SUFFIX_TYPES, start=1):
        sequence = EXPECTED_SEQUENCE + offset
        auth_ref = owner_ref if event_type in {"OWNER_DECISION", "MARK_DEFERRED", "ADVANCE"} else impl_ref
        event = _event_body(sequence=sequence, event_type=event_type, previous_hash=previous,
                            authorization_ref=auth_ref, authority=authority, owner_ref=owner_ref,
                            policy_ref=policy_ref, owner_decision=owner_decision, reason=reason,
                            reconsideration_condition=reconsideration_condition)
        result.append(event)
        previous = event["record_sha256"]
    return result


def _verify_auth_ref(event: dict[str, Any], root: Path, owner_decision: dict[str, Any],
                     implementation_auth: dict[str, Any]) -> None:
    ref = event["authorization"]
    expected_record = owner_decision if event["event_type"] in {"OWNER_DECISION", "MARK_DEFERRED", "ADVANCE"} else implementation_auth
    path = Path(ref["path"])
    raw = path.read_bytes()
    if sha256(raw) != ref["file_sha256"] or raw != canonical(expected_record) + b"\n":
        raise DeferralError("AUTHORIZATION_REFERENCE_MISMATCH")
    if ref["record_sha256"] != expected_record.get("record_sha256"):
        raise DeferralError("AUTHORIZATION_DIGEST_MISMATCH")
    if root.resolve() not in path.resolve().parents:
        raise DeferralError("FIXTURE_AUTHORIZATION_PATH_ESCAPE")


def verify_fixture_deferral(fixture_root: Path, owner_decision: dict[str, Any], implementation_auth: dict[str, Any],
                            *, reason: str, reconsideration_condition: str,
                            repo: Path | None = None) -> dict[str, Any]:
    repo = (repo or v100.repository_root()).resolve()
    root = _fixture_path(Path(fixture_root), repo)
    prefix = verify_fixture_prefix(root, repo=repo)
    expected = _make_expected_events(root, owner_decision, implementation_auth,
                                     reason=reason, reconsideration_condition=reconsideration_condition, repo=repo)
    all_files = _event_files(root)
    suffix = [(seq, event_id, path) for seq, event_id, path in all_files if seq > EXPECTED_SEQUENCE]
    if len(suffix) != len(expected):
        raise DeferralError("DEFERRAL_SEQUENCE_INCOMPLETE")
    previous = EXPECTED_HEAD
    for index, ((sequence, event_id, path), exp) in enumerate(zip(suffix, expected)):
        raw = path.read_bytes()
        try:
            record = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DeferralError("DEFERRAL_EVENT_CORRUPT") from exc
        if raw != canonical(record) + b"\n":
            raise DeferralError("DEFERRAL_EVENT_NOT_CANONICAL")
        if record != exp or sequence != exp["sequence"] or event_id != exp["event_id"]:
            raise DeferralError("DEFERRAL_EVENT_BINDING_MISMATCH")
        if record["previous_record_sha256"] != previous or record["record_sha256"] != digest({**record, "record_sha256": None}):
            raise DeferralError("DEFERRAL_CHAIN_INVALID")
        _verify_auth_ref(record, root, owner_decision, implementation_auth)
        previous = record["record_sha256"]
    pending = list(root.glob(".pending-*.json"))
    if pending:
        raise DeferralError("PENDING_DEFERRAL_WRITE_REMAINS")
    if expected[-2]["deferral"]["status"] != "DEFERRED_NOT_ACCEPTED":
        raise DeferralError("DEFERRED_STATUS_INVALID")
    return {"event_count": EXPECTED_SEQUENCE + len(expected), "head_sha256": previous,
            "pending_write_count": 0, "accepted_prefix_bytes_identical": True,
            "deferred_gate": ACTIVE_GATE, "deferred_status": "DEFERRED_NOT_ACCEPTED",
            "next_gate": NEXT_GATE, "phase_journal_activation": False,
            "events": expected}


def append_fixture_deferral(fixture_root: Path, owner_decision: dict[str, Any], implementation_auth: dict[str, Any],
                            *, reason: str, reconsideration_condition: str,
                            repo: Path | None = None, inject: Callable[[str], None] = lambda _stage: None) -> dict[str, Any]:
    """Append the fixed deferral sequence in an isolated fixture only."""
    repo = (repo or v100.repository_root()).resolve()
    root = _fixture_path(Path(fixture_root), repo)
    root.mkdir(parents=True, exist_ok=True)
    with _lock_for(root):
        with _process_lock(root / ".writer.lock"):
            anchor = _accepted_anchor(repo)
            _validate_owner_decision(owner_decision, anchor=anchor, reason=reason,
                                     reconsideration_condition=reconsideration_condition)
            _validate_implementation_authorization(implementation_auth)
            _persist_support(root, "owner_deferral_authorization.json", owner_decision)
            _persist_support(root, "implementation_authorization.json", implementation_auth)
            expected = _make_expected_events(root, owner_decision, implementation_auth,
                                             reason=reason, reconsideration_condition=reconsideration_condition, repo=repo)
            verify_fixture_prefix(root, repo=repo)
            files = _event_files(root)
            anchor = _accepted_anchor(repo)
            source = repo / "workflow/governance/decision_registry_v100"
            prefix = {f"{e['sequence']:08d}_{e['event_id']}.json" for e in anchor["events"]}
            if {p.name for _, _, p in files if p.name in prefix} != prefix:
                raise DeferralError("ACCEPTED_PREFIX_EVENT_SET_MISMATCH")
            existing_suffix = [(seq, event_id, path) for seq, event_id, path in files if seq > EXPECTED_SEQUENCE]
            if len(existing_suffix) > len(expected):
                raise DeferralError("UNEXPECTED_DEFERRAL_EVENT")
            for index, (sequence, event_id, path) in enumerate(existing_suffix):
                expected_event = expected[index]
                if (sequence != expected_event["sequence"] or event_id != expected_event["event_id"]
                        or path.read_bytes() != canonical(expected_event) + b"\n"):
                    raise DeferralError("EXISTING_DEFERRAL_SUFFIX_CONFLICT")
            for event in expected:
                name = f"{event['sequence']:08d}_{event['event_id']}.json"
                target = root / name
                raw = canonical(event) + b"\n"
                pending = root / f".pending-{event['event_id']}.json"
                if target.exists():
                    if target.read_bytes() != raw:
                        raise DeferralError("CONFLICTING_DEFERRAL_EVENT_EXISTS")
                    if pending.exists():
                        if pending.read_bytes() != raw:
                            raise DeferralError("PENDING_DEFERRAL_EVENT_CORRUPT")
                        pending.unlink()
                    continue
                if pending.exists():
                    if pending.read_bytes() != raw:
                        raise DeferralError("PENDING_DEFERRAL_EVENT_CORRUPT")
                else:
                    with pending.open("xb") as stream:
                        stream.write(raw)
                        stream.flush()
                        os.fsync(stream.fileno())
                    inject(f"after_pending_fsync_{event['sequence']}")
                try:
                    os.link(pending, target)
                except FileExistsError:
                    if target.read_bytes() != raw:
                        raise DeferralError("CONCURRENT_DEFERRAL_CONFLICT")
                inject(f"after_publish_{event['sequence']}")
                if target.read_bytes() != raw:
                    raise DeferralError("DEFERRAL_EVENT_READBACK_MISMATCH")
                pending.unlink()
            return verify_fixture_deferral(root, owner_decision, implementation_auth,
                                           reason=reason, reconsideration_condition=reconsideration_condition,
                                           repo=repo)
