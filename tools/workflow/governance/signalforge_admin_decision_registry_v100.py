"""Fixture-first append-only administrative governance decision registry.

The module deliberately has no CLI and never creates the production registry on
import. Production activation requires separate policy acceptance.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:  # Windows is the production platform; POSIX is retained for isolated tests.
    import msvcrt
except ImportError:  # pragma: no cover - platform-specific
    msvcrt = None
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None


REGISTRY_VERSION = "signalforge-admin-decision-registry-v100"
EVENT_TYPE = "SIGNALFORGE_ADMIN_GOVERNANCE_EVENT"
ALLOWED_EVENTS = {
    "GATE_OPENED",
    "GATE_CLOSED",
    "GATE_DOCUMENTED",
    "OWNER_DECISION",
    "MARK_ACCEPTED",
    "ADVANCE",
}
ALLOWED_DECISIONS = {
    "POLICY_ACCEPTANCE",
    "CHARTER_ADOPTION_RECOGNITION",
    "SOURCE_QUALIFICATION",
}
SUPPLEMENT_BOOTSTRAP_GATE = "ADMIN_REGISTRY_SUPPLEMENT_V100"
SUPPLEMENT_ACCEPTANCE_OPERATION = (
    "ACCEPT_SIGNALFORGE_ADMINISTRATIVE_GOVERNANCE_REGISTRY_SUPPLEMENT_V100"
)
FIXTURE_SUPPORTING_RECORDS = {
    "independent_technical_review_v100.json",
    "owner_acceptance_decision_v100.json",
    "validation_report.json",
    "bootstrap_decision_type_compatibility_validation_v100.json",
}
FORBIDDEN_DECISIONS = {
    "PERMIT_ISSUANCE",
    "LIVE_PRODUCTION_CONTINUATION",
    "RECOVERY_DISPOSITION",
    "RETRY_AUTHORIZATION",
    "WORKER_REENTRY",
}
_EVENT_RE = re.compile(r"^(\d{8})_([0-9a-f]{32})\.json$")
_STAGE_OR_LIVE_RE = re.compile(r"(^|_)(STAGE|PHASE|PERMIT|PRODUCTION|RETRY|REENTRY)(_|$)", re.I)


class RegistryError(RuntimeError):
    """Fail-closed registry validation or write error."""


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _record_digest(record: dict[str, Any], field: str) -> str:
    payload = dict(record)
    payload[field] = None
    return _sha(_canonical(payload))


def _utc(value: str) -> bool:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() == timezone.utc.utcoffset(parsed)


def repository_root() -> Path:
    return Path(__file__).resolve().parents[3]


def load_adopted_authority(repo: Path | None = None) -> dict[str, str]:
    """Verify and expose the existing charter adoption; never edits it."""
    root = (repo or repository_root()).resolve()
    charter_rel = Path("docs/recovery/signalforge_single_owner_governance_charter_v100.md")
    adoption_rel = Path(
        "artifacts/current_run/signalforge_single_owner_governance_charter_v100/"
        "charter_adoption_decision_v101.json"
    )
    charter_bytes = (root / charter_rel).read_bytes()
    adoption_bytes = (root / adoption_rel).read_bytes()
    adoption = json.loads(adoption_bytes)
    if _sha(charter_bytes) != adoption.get("charter", {}).get("sha256"):
        raise RegistryError("CHARTER_HASH_MISMATCH")
    if adoption.get("record_sha256") != _record_digest(adoption, "record_sha256"):
        raise RegistryError("ADOPTION_RECORD_HASH_MISMATCH")
    if not (
        adoption.get("status") == "ADOPTED_PROSPECTIVE"
        and adoption.get("decision_type") == "CHARTER_ADOPTION"
        and adoption.get("decision") == "APPROVE"
    ):
        raise RegistryError("CHARTER_ADOPTION_NOT_VALID")
    owner = adoption.get("owner", {})
    identity = owner.get("full_identity")
    stable_id = owner.get("stable_owner_identifier")
    if not identity or not stable_id or identity != stable_id:
        raise RegistryError("OWNER_IDENTITY_INCOMPLETE")
    return {
        "owner_identity": identity,
        "stable_owner_identifier": stable_id,
        "charter_path": charter_rel.as_posix(),
        "charter_sha256": _sha(charter_bytes),
        "adoption_path": adoption_rel.as_posix(),
        "adoption_file_sha256": _sha(adoption_bytes),
        "adoption_record_sha256": adoption["record_sha256"],
        "adoption_decision_id": adoption["decision_id"],
        "adoption_decided_at_utc": adoption["decided_at_utc"],
    }


def _check_root(root: Path, repo: Path, fixture_mode: bool) -> Path:
    target = root.resolve()
    current = (repo / "workflow" / "current").resolve()
    if target == current or current in target.parents or target in current.parents:
        raise RegistryError("TRADING_WORKFLOW_PATH_FORBIDDEN")
    if fixture_mode:
        fixture_parent = (repo / "artifacts" / "current_run").resolve()
        designated_fixture = (fixture_parent / "signalforge_admin_governance_registry_v100").resolve()
        if target != designated_fixture:
            raise RegistryError("FIXTURE_ROOT_MUST_BE_DESIGNATED_RUN_ARTIFACT_DIRECTORY")
        return target
    expected = (repo / "workflow" / "governance" / "decision_registry_v100").resolve()
    if target != expected:
        raise RegistryError("PRODUCTION_REGISTRY_ROOT_MISMATCH")
    return target


@contextmanager
def _writer_lock(root: Path) -> Iterator[None]:
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".writer.lock"
    with lock_path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
            os.fsync(stream.fileno())
        stream.seek(0)
        if os.name == "nt":
            assert msvcrt is not None
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:  # pragma: no cover - exercised only on non-Windows test runners
            assert fcntl is not None
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _event_files(root: Path, *, fixture_mode: bool = False) -> list[tuple[int, str, Path]]:
    found: list[tuple[int, str, Path]] = []
    if not root.exists():
        return found
    for path in root.iterdir():
        match = _EVENT_RE.fullmatch(path.name)
        if match:
            found.append((int(match.group(1)), match.group(2), path))
        elif (
            path.suffix == ".json"
            and not path.name.startswith(".")
            and not (fixture_mode and path.name in FIXTURE_SUPPORTING_RECORDS)
        ):
            raise RegistryError(f"UNRECOGNIZED_REGISTRY_RECORD:{path.name}")
    return sorted(found)


def verify_registry(
    registry_root: Path,
    authority: dict[str, str],
    *,
    repo: Path | None = None,
    fixture_mode: bool = False,
) -> dict[str, Any]:
    root = _check_root(registry_root, (repo or repository_root()).resolve(), fixture_mode)
    events = []
    previous = None
    files = _event_files(root, fixture_mode=fixture_mode)
    for expected_sequence, (sequence, event_id, path) in enumerate(files, start=1):
        if sequence != expected_sequence:
            raise RegistryError("REGISTRY_SEQUENCE_GAP")
        raw = path.read_bytes()
        try:
            record = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryError("REGISTRY_RECORD_CORRUPT") from exc
        if raw != _canonical(record) + b"\n":
            raise RegistryError("REGISTRY_RECORD_NOT_CANONICAL")
        if record.get("record_type") != EVENT_TYPE or record.get("registry_version") != REGISTRY_VERSION:
            raise RegistryError("REGISTRY_RECORD_TYPE_INVALID")
        if record.get("sequence") != sequence or record.get("event_id") != event_id:
            raise RegistryError("REGISTRY_FILENAME_MISMATCH")
        if record.get("previous_record_sha256") != previous:
            raise RegistryError("REGISTRY_CHAIN_MISMATCH")
        if record.get("record_sha256") != _record_digest(record, "record_sha256"):
            raise RegistryError("REGISTRY_RECORD_HASH_MISMATCH")
        _validate_event_shape(record, authority)
        _validate_transition(events, record)
        _verify_event_evidence(record, authority, repo_root=(repo or repository_root()).resolve(), fixture_mode=fixture_mode)
        events.append(record)
        previous = record["record_sha256"]
    pending = sorted(root.glob(".pending-*.json")) if root.exists() else []
    return {
        "event_count": len(events),
        "head_sha256": previous,
        "pending_write_count": len(pending),
        "events": events,
    }


def _validate_event_shape(record: dict[str, Any], authority: dict[str, str]) -> None:
    kind = record.get("event_type")
    if kind not in ALLOWED_EVENTS:
        raise RegistryError("EVENT_TYPE_FORBIDDEN")
    gate = record.get("gate_id", "")
    if not gate.startswith("ADMIN_") or _STAGE_OR_LIVE_RE.search(gate):
        raise RegistryError("NON_ADMIN_GATE_FORBIDDEN")
    if record.get("scope_class") != "ADMINISTRATIVE_ONLY":
        raise RegistryError("NON_ADMIN_SCOPE_FORBIDDEN")
    if record.get("decision_type") in FORBIDDEN_DECISIONS:
        raise RegistryError("DECISION_TYPE_FORBIDDEN")
    if record.get("decision_type") not in ALLOWED_DECISIONS and kind == "OWNER_DECISION":
        raise RegistryError("DECISION_TYPE_NOT_SUPPORTED")
    if record.get("decision_type") == "POLICY_ACCEPTANCE" and gate != SUPPLEMENT_BOOTSTRAP_GATE:
        raise RegistryError("POLICY_ACCEPTANCE_BOOTSTRAP_SCOPE_INVALID")
    for key in ("owner_identity", "stable_owner_identifier", "charter_sha256", "adoption_file_sha256", "adoption_record_sha256"):
        expected = "owner_identity" if key == "owner_identity" else key
        if record.get("authority", {}).get(key) != authority.get(expected):
            raise RegistryError(f"AUTHORITY_BINDING_MISMATCH:{key}")
    if not _utc(record.get("occurred_at_utc")):
        raise RegistryError("EVENT_TIMESTAMP_INVALID")
    if kind == "ADVANCE":
        next_gate = record.get("next_admin_gate", "")
        if not next_gate.startswith("ADMIN_") or _STAGE_OR_LIVE_RE.search(next_gate):
            raise RegistryError("TRADING_STAGE_ADVANCE_FORBIDDEN")
    if kind == "OWNER_DECISION" and record.get("decision_type") == "CHARTER_ADOPTION_RECOGNITION":
        if record.get("adoption_decision_id") != authority.get("adoption_decision_id"):
            raise RegistryError("ADOPTION_IDENTITY_MISMATCH")
        if record.get("adoption_decided_at_utc") != authority.get("adoption_decided_at_utc"):
            raise RegistryError("ADOPTION_TIMESTAMP_REWRITE_FORBIDDEN")
        if datetime.fromisoformat(record["occurred_at_utc"].replace("Z", "+00:00")) < datetime.fromisoformat(authority["adoption_decided_at_utc"].replace("Z", "+00:00")):
            raise RegistryError("ADOPTION_RECOGNITION_CANNOT_BE_BACKDATED")


def _validate_authorization(
    authorization_path: Path,
    authority: dict[str, str],
    *,
    repo: Path,
    fixture_mode: bool,
) -> tuple[dict[str, Any], dict[str, str]]:
    raw = authorization_path.read_bytes()
    try:
        record = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryError("OWNER_AUTHORIZATION_RECORD_MALFORMED") from exc
    if not isinstance(record, dict):
        raise RegistryError("OWNER_AUTHORIZATION_RECORD_MALFORMED")
    if record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION":
        raise RegistryError("OWNER_AUTHORIZATION_REQUIRED")
    if record.get("record_sha256") != _record_digest(record, "record_sha256"):
        raise RegistryError("OWNER_AUTHORIZATION_HASH_INVALID")
    owner = record.get("owner", {})
    if not isinstance(owner, dict):
        raise RegistryError("OWNER_IDENTITY_MISMATCH")
    if owner.get("full_identity") != authority["owner_identity"] or owner.get("stable_owner_identifier") != authority["stable_owner_identifier"]:
        raise RegistryError("OWNER_IDENTITY_MISMATCH")
    if record.get("decision") not in {"APPROVE", "REJECT"}:
        raise RegistryError("OWNER_DECISION_INVALID")
    scope = record.get("scope", {})
    if not isinstance(scope, dict):
        raise RegistryError("OWNER_DECISION_SCOPE_INVALID")
    if scope.get("scope_class") != "ADMINISTRATIVE_ONLY" or scope.get("production_authority_granted") is not False:
        raise RegistryError("OWNER_DECISION_SCOPE_INVALID")
    evidence = scope.get("evidence", [])
    if not isinstance(evidence, list):
        raise RegistryError("OWNER_AUTHORIZATION_EVIDENCE_INVALID")
    evidence_paths: set[str] = set()
    for item in evidence:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("path"), str)
            or not isinstance(item.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
            or item["path"] in evidence_paths
        ):
            raise RegistryError("OWNER_AUTHORIZATION_EVIDENCE_INVALID")
        evidence_paths.add(item["path"])
    expected_evidence = {
        authority["charter_path"]: authority["charter_sha256"],
        authority["adoption_path"]: authority["adoption_file_sha256"],
    }
    actual_evidence = {e.get("path"): e.get("sha256") for e in evidence}
    for path, digest in expected_evidence.items():
        if actual_evidence.get(path) != digest:
            raise RegistryError("OWNER_AUTHORIZATION_MISSING_ADOPTION_BINDING")
    source_hashes = scope.get("source_sha256")
    if not isinstance(source_hashes, dict) or not source_hashes:
        raise RegistryError("OWNER_AUTHORIZATION_SOURCE_BINDING_INVALID")
    for path_text, expected_digest in source_hashes.items():
        if (
            not isinstance(path_text, str)
            or not isinstance(expected_digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_digest)
        ):
            raise RegistryError("OWNER_AUTHORIZATION_SOURCE_BINDING_INVALID")
        path = _resolve_reference(path_text, repo, fixture_mode)
        try:
            actual_digest = _sha(path.read_bytes())
        except OSError as exc:
            raise RegistryError("OWNER_AUTHORIZATION_SOURCE_MISSING") from exc
        if actual_digest != expected_digest:
            raise RegistryError("OWNER_AUTHORIZATION_SOURCE_HASH_MISMATCH")
    for item in evidence:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise RegistryError("OWNER_AUTHORIZATION_EVIDENCE_INVALID")
        path = _resolve_reference(item["path"], repo, fixture_mode)
        try:
            actual_digest = _sha(path.read_bytes())
        except OSError as exc:
            raise RegistryError("OWNER_AUTHORIZATION_EVIDENCE_MISSING") from exc
        if actual_digest != item.get("sha256"):
            raise RegistryError("OWNER_AUTHORIZATION_EVIDENCE_HASH_MISMATCH")
    decision_type = record.get("decision_type")
    if decision_type not in {
        "ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION",
        "POLICY_ACCEPTANCE",
        "CHARTER_ADOPTION_RECOGNITION",
        "SOURCE_QUALIFICATION",
    }:
        raise RegistryError("OWNER_AUTHORIZATION_TYPE_FORBIDDEN")
    if decision_type == "POLICY_ACCEPTANCE" and (
        scope.get("operation") != SUPPLEMENT_ACCEPTANCE_OPERATION
    ):
        raise RegistryError("POLICY_ACCEPTANCE_BOOTSTRAP_SCOPE_INVALID")
    try:
        relative = authorization_path.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        if not fixture_mode:
            raise RegistryError("AUTHORIZATION_PATH_OUTSIDE_REPOSITORY")
        relative = str(authorization_path.resolve())
    return record, {
        "path": relative,
        "file_sha256": _sha(raw),
        "record_sha256": record["record_sha256"],
    }


def _resolve_reference(path_text: str, repo: Path, fixture_mode: bool) -> Path:
    ref = Path(path_text)
    if ref.is_absolute():
        if not fixture_mode:
            raise RegistryError("ABSOLUTE_EVIDENCE_PATH_FORBIDDEN")
        return ref.resolve()
    resolved = (repo / ref).resolve()
    if repo.resolve() not in resolved.parents and resolved != repo.resolve():
        raise RegistryError("EVIDENCE_PATH_ESCAPES_REPOSITORY")
    return resolved


def _verify_event_evidence(
    record: dict[str, Any], authority: dict[str, str], *, repo_root: Path, fixture_mode: bool
) -> None:
    auth_ref = record.get("authorization", {})
    auth_path = _resolve_reference(auth_ref.get("path", ""), repo_root, fixture_mode)
    try:
        auth_raw = auth_path.read_bytes()
        auth_record = json.loads(auth_raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryError("OWNER_AUTHORIZATION_EVIDENCE_MISSING") from exc
    if _sha(auth_raw) != auth_ref.get("file_sha256"):
        raise RegistryError("OWNER_AUTHORIZATION_FILE_HASH_MISMATCH")
    if auth_record.get("record_sha256") != _record_digest(auth_record, "record_sha256"):
        raise RegistryError("OWNER_AUTHORIZATION_HASH_INVALID")
    if auth_record.get("record_sha256") != auth_ref.get("record_sha256"):
        raise RegistryError("OWNER_AUTHORIZATION_RECORD_HASH_MISMATCH")
    verified_auth, verified_ref = _validate_authorization(
        auth_path, authority, repo=repo_root, fixture_mode=fixture_mode
    )
    if verified_ref != auth_ref:
        raise RegistryError("OWNER_AUTHORIZATION_REFERENCE_MISMATCH")
    if verified_auth.get("scope", {}).get("operation") != record.get("operation"):
        raise RegistryError("OWNER_AUTHORIZATION_OPERATION_MISMATCH")
    _validate_event_authorization(record, auth_record)
    refs = record.get("evidence", [])
    if not isinstance(refs, list):
        raise RegistryError("EVIDENCE_LIST_INVALID")
    for ref in refs:
        p = _resolve_reference(ref.get("path", ""), repo_root, fixture_mode)
        try:
            digest = _sha(p.read_bytes())
        except OSError as exc:
            raise RegistryError("LINKED_EVIDENCE_MISSING") from exc
        if digest != ref.get("sha256"):
            raise RegistryError("LINKED_EVIDENCE_HASH_MISMATCH")


def _validate_event_authorization(event: dict[str, Any], authorization: dict[str, Any]) -> None:
    """Recheck event-specific owner authority when reading or recovering a record."""
    kind = event.get("event_type")
    decision_type = authorization.get("decision_type")
    decision = authorization.get("decision")
    if kind == "OWNER_DECISION":
        if decision != event.get("decision") or decision_type != event.get("decision_type"):
            raise RegistryError("OWNER_DECISION_AUTHORIZATION_MISMATCH")
        if decision_type == "POLICY_ACCEPTANCE" and (
            event.get("gate_id") != SUPPLEMENT_BOOTSTRAP_GATE
            or event.get("operation") != SUPPLEMENT_ACCEPTANCE_OPERATION
        ):
            raise RegistryError("POLICY_ACCEPTANCE_BOOTSTRAP_SCOPE_INVALID")
    elif kind in {"MARK_ACCEPTED", "ADVANCE"}:
        if decision_type not in {
            "POLICY_ACCEPTANCE",
            "CHARTER_ADOPTION_RECOGNITION",
            "SOURCE_QUALIFICATION",
        } or decision != "APPROVE":
            raise RegistryError("ACCEPTANCE_AUTHORIZATION_REQUIRED")
        if decision_type == "POLICY_ACCEPTANCE" and (
            event.get("gate_id") != SUPPLEMENT_BOOTSTRAP_GATE
            or event.get("operation") != SUPPLEMENT_ACCEPTANCE_OPERATION
        ):
            raise RegistryError("POLICY_ACCEPTANCE_BOOTSTRAP_SCOPE_INVALID")
    elif decision_type != "ADMIN_GOVERNANCE_IMPLEMENTATION_AUTHORIZATION" or decision != "APPROVE":
        raise RegistryError("IMPLEMENTATION_AUTHORIZATION_REQUIRED")


def _validate_transition(events: list[dict[str, Any]], event: dict[str, Any]) -> None:
    kind = event["event_type"]
    gate = event["gate_id"]
    same_gate = [item for item in events if item["gate_id"] == gate]
    last = same_gate[-1]["event_type"] if same_gate else None
    if not events and (kind != "GATE_OPENED" or gate != "ADMIN_REGISTRY_SUPPLEMENT_V100"):
        raise RegistryError("REGISTRY_MUST_BEGIN_WITH_SUPPLEMENT_GATE")
    if kind == "GATE_OPENED" and events:
        previous = events[-1]
        if previous.get("event_type") != "ADVANCE" or previous.get("next_admin_gate") != gate:
            raise RegistryError("ADMIN_GATE_NOT_AUTHORIZED_BY_PREVIOUS_ADVANCE")
    expected = {
        None: "GATE_OPENED",
        "GATE_OPENED": "GATE_CLOSED",
        "GATE_CLOSED": "GATE_DOCUMENTED",
        "GATE_DOCUMENTED": "OWNER_DECISION",
        "OWNER_DECISION": "MARK_ACCEPTED",
        "MARK_ACCEPTED": "ADVANCE",
    }.get(last)
    if kind != expected:
        raise RegistryError("ADMIN_GATE_TRANSITION_INVALID")
    if kind == "OWNER_DECISION" and event.get("decision") not in {"APPROVE", "REJECT"}:
        raise RegistryError("OWNER_DECISION_INVALID")
    if kind == "MARK_ACCEPTED":
        decisions = [item for item in same_gate if item["event_type"] == "OWNER_DECISION"]
        if not decisions or decisions[-1].get("decision") != "APPROVE":
            raise RegistryError("OWNER_APPROVAL_REQUIRED_FOR_ACCEPTANCE")
        if event.get("decision") != "APPROVE":
            raise RegistryError("ACCEPTED_GATE_MUST_RECORD_APPROVAL")
    if kind == "ADVANCE" and event.get("decision") != "APPROVE":
        raise RegistryError("ADMIN_ADVANCE_REQUIRES_ACCEPTED_GATE")
    if kind == "ADVANCE" and event.get("next_admin_gate") == gate:
        raise RegistryError("ADMIN_ADVANCE_CANNOT_TARGET_CURRENT_GATE")


def append_event(
    registry_root: Path,
    event: dict[str, Any],
    authorization_path: Path,
    *,
    authority: dict[str, str] | None = None,
    repo: Path | None = None,
    fixture_mode: bool = False,
) -> dict[str, Any]:
    """Append one validated administrative event; never mutates workflow/current."""
    root_repo = (repo or repository_root()).resolve()
    auth_context = authority or load_adopted_authority(root_repo)
    root = _check_root(registry_root, root_repo, fixture_mode)
    auth_record, auth_ref = _validate_authorization(
        authorization_path, auth_context, repo=root_repo, fixture_mode=fixture_mode
    )
    _validate_event_authorization(event, auth_record)
    if auth_record.get("scope", {}).get("operation") != event.get("operation"):
        raise RegistryError("OWNER_AUTHORIZATION_OPERATION_MISMATCH")

    with _writer_lock(root):
        verified = verify_registry(root, auth_context, repo=root_repo, fixture_mode=fixture_mode)
        previous_events = verified["events"]
        event_id = event.get("event_id")
        if not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{32}", event_id):
            raise RegistryError("EXPLICIT_EVENT_ID_REQUIRED")
        if not _utc(event.get("occurred_at_utc")):
            raise RegistryError("EXPLICIT_EVENT_TIMESTAMP_REQUIRED")
        duplicate = [e for e in previous_events if e["event_id"] == event_id]
        if duplicate:
            candidate = dict(event)
            candidate.update({
                "record_type": EVENT_TYPE,
                "registry_version": REGISTRY_VERSION,
                "sequence": duplicate[0]["sequence"],
                "scope_class": "ADMINISTRATIVE_ONLY",
                "authority": duplicate[0]["authority"],
                "authorization": auth_ref,
                "previous_record_sha256": duplicate[0]["previous_record_sha256"],
                "record_sha256": None,
            })
            if _record_digest(candidate, "record_sha256") == duplicate[0]["record_sha256"]:
                return {"status": "ALREADY_APPENDED", "record": duplicate[0]}
            raise RegistryError("EVENT_ID_CONFLICT")
        pending = sorted(root.glob(".pending-*.json"))
        if pending:
            raise RegistryError("PENDING_APPEND_REQUIRES_EXACT_RECOVERY")
        seq = len(previous_events) + 1
        previous_hash = verified["head_sha256"]
        body = dict(event)
        body.update({
            "record_type": EVENT_TYPE,
            "registry_version": REGISTRY_VERSION,
            "sequence": seq,
            "event_id": event_id,
            "scope_class": "ADMINISTRATIVE_ONLY",
            "authority": {
                "owner_identity": auth_context["owner_identity"],
                "stable_owner_identifier": auth_context["stable_owner_identifier"],
                "charter_sha256": auth_context["charter_sha256"],
                "adoption_file_sha256": auth_context["adoption_file_sha256"],
                "adoption_record_sha256": auth_context["adoption_record_sha256"],
            },
            "authorization": auth_ref,
            "previous_record_sha256": previous_hash,
            "record_sha256": None,
        })
        _validate_event_shape(body, auth_context)
        _validate_transition(previous_events, body)
        body["record_sha256"] = _record_digest(body, "record_sha256")
        _verify_event_evidence(body, auth_context, repo_root=root_repo, fixture_mode=fixture_mode)
        final = root / f"{seq:08d}_{body['event_id']}.json"
        temp = root / f".pending-{body['event_id']}-{uuid.uuid4().hex}.json"
        raw = _canonical(body) + b"\n"
        try:
            with temp.open("xb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "nt":
                _move_file_write_through(temp, final)
            else:  # pragma: no cover - production qualification is Windows-specific
                os.rename(temp, final)
                with final.open("rb") as stream:
                    os.fsync(stream.fileno())
        except Exception:
            # Keep any pending file as non-authoritative evidence for recovery.
            raise
        return {"status": "APPENDED", "record": body, "path": str(final)}


def _move_file_write_through(source: Path, destination: Path) -> None:
    if destination.exists():
        raise RegistryError("IMMUTABLE_RECORD_ALREADY_EXISTS")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    move = kernel.MoveFileExW
    move.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    move.restype = ctypes.c_int
    if not move(str(source), str(destination), 0x00000008):  # MOVEFILE_WRITE_THROUGH; no replace flag
        raise ctypes.WinError(ctypes.get_last_error())


def recover_complete_pending(
    registry_root: Path,
    event_id: str,
    *,
    authority: dict[str, str] | None = None,
    repo: Path | None = None,
    fixture_mode: bool = False,
) -> dict[str, Any]:
    """Publish only a complete, canonical pending record with the next chain link."""
    root_repo = (repo or repository_root()).resolve()
    if not re.fullmatch(r"[0-9a-f]{32}", event_id):
        raise RegistryError("PENDING_EVENT_ID_INVALID")
    auth_context = authority or load_adopted_authority(root_repo)
    root = _check_root(registry_root, root_repo, fixture_mode)
    with _writer_lock(root):
        verified = verify_registry(root, auth_context, repo=root_repo, fixture_mode=fixture_mode)
        matches = list(root.glob(f".pending-{event_id}-*.json"))
        if len(matches) != 1:
            raise RegistryError("PENDING_EVENT_NOT_UNIQUE")
        path = matches[0]
        raw = path.read_bytes()
        try:
            record = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryError("PENDING_EVENT_INCOMPLETE") from exc
        if raw != _canonical(record) + b"\n":
            raise RegistryError("PENDING_EVENT_NOT_CANONICAL")
        if record.get("event_id") != event_id or record.get("sequence") != len(verified["events"]) + 1:
            raise RegistryError("PENDING_EVENT_CHAIN_POSITION_INVALID")
        if record.get("previous_record_sha256") != verified["head_sha256"]:
            raise RegistryError("PENDING_EVENT_CHAIN_MISMATCH")
        if record.get("record_sha256") != _record_digest(record, "record_sha256"):
            raise RegistryError("PENDING_EVENT_HASH_INVALID")
        _validate_event_shape(record, auth_context)
        _validate_transition(verified["events"], record)
        _verify_event_evidence(record, auth_context, repo_root=root_repo, fixture_mode=fixture_mode)
        final = root / f"{record['sequence']:08d}_{event_id}.json"
        if os.name == "nt":
            _move_file_write_through(path, final)
        else:  # pragma: no cover
            os.rename(path, final)
        return {"status": "RECOVERED", "record": record, "path": str(final)}
