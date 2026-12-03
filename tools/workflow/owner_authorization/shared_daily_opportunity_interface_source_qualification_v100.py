"""Owner-operated SOURCE_QUALIFICATION for the frozen package 576 release."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import uuid
from typing import Any, Callable

from tools.workflow.owner_authorization import owner_authorize_v100 as base


ROOT = Path(__file__).resolve().parents[3]
PACKAGE = Path("artifacts/current_run/582_prepare_shared_daily_opportunity_owner_session_v100")
RELEASE_ID = "SHARED_DAILY_OPPORTUNITY_EVALUATION_V100"
RELEASE_VERSION = "1.0.0"
MANIFEST_REL = PACKAGE / "package_manifest_v100.json"
MANIFEST_PHYSICAL_SHA256 = "de788adafb8cea3259e9d97a4193433dfbbe9e1182508672e108cae10eb6492b"
MANIFEST_SEMANTIC_SHA256 = "f68e5c89090155e313fdce0b801aea88f99259a27ddd3e7a2f8e7b3e21463b3f"
REVIEW_REL = PACKAGE / "technical_review_v100.md"
REVIEW_SHA256 = "97a0c6419f852cfbad4efb9717afc8673601957c8c67813302b5c8fb8e038c52"
CHARTER_SHA256 = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
DECISION_REL = PACKAGE / "owner_decisions_v100/source_qualification_v100.json"
TEST_SOURCE_REL = PACKAGE / "owner_session_test_source_qualification_v100.py"
TEST_RESULT_REL = PACKAGE / "owner_session_test_result_v100.json"
# Filled after the focused session tests are run and their physical result is frozen.
TEST_SOURCE_SHA256 = "64f1715c3f5023c168d48fa6db3a9ce24a6875191a1dcb92d5a3090361145502"
TEST_RESULT_SHA256 = "8a300f8a3867dddff47931ffd9916428d875a2a2924236c00711c0e50ea494e4"
EXPECTED_FIXTURE_IDENTITY = "ISOLATED TEST OWNER"


class QualificationBlocked(RuntimeError):
    """Raised when source, authority, owner input, or publication is invalid."""


def _sha_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha_file(path: Path) -> str:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise QualificationBlocked("EVIDENCE_MISSING_OR_SYMLINK:" + str(path))
    return _sha_bytes(path.read_bytes())


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise QualificationBlocked("DUPLICATE_JSON_KEY:" + key)
        result[key] = value
    return result


def _read_json(path: Path) -> dict[str, Any]:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise QualificationBlocked("EVIDENCE_MISSING_OR_SYMLINK:" + str(path))
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_pairs)
    except QualificationBlocked:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise QualificationBlocked("EVIDENCE_JSON_INVALID:" + str(path)) from exc
    if not isinstance(value, dict):
        raise QualificationBlocked("EVIDENCE_JSON_OBJECT_REQUIRED:" + str(path))
    return value


def _inside_repo(repo: Path, relative: str) -> Path:
    rel = PurePosixPath(str(relative).replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise QualificationBlocked("EVIDENCE_PATH_INVALID:" + str(relative))
    target = repo.joinpath(*rel.parts)
    if target.is_symlink() or not target.is_file():
        raise QualificationBlocked("EVIDENCE_MISSING_OR_SYMLINK:" + str(relative))
    resolved_repo, resolved_target = repo.resolve(), target.resolve()
    if resolved_repo not in resolved_target.parents:
        raise QualificationBlocked("EVIDENCE_PATH_ESCAPES_REPOSITORY:" + str(relative))
    # Reject symlinked intermediate directories as well as a symlink final file.
    cursor = repo
    for part in rel.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise QualificationBlocked("EVIDENCE_SYMLINK_COMPONENT:" + str(relative))
    return target


def _load_manifest_at(path: Path, *, expected_physical_sha256: str) -> tuple[dict[str, Any], str]:
    path = Path(path)
    physical = _sha_file(path)
    if physical != expected_physical_sha256:
        raise QualificationBlocked("PACKAGE_MANIFEST_PHYSICAL_HASH_MISMATCH")
    envelope = _read_json(path)
    manifest = envelope.get("manifest")
    if not isinstance(manifest, dict) or base.digest(manifest) != envelope.get("manifest_sha256"):
        raise QualificationBlocked("PACKAGE_MANIFEST_SEMANTIC_HASH_MISMATCH")
    return manifest, physical


def _load_pinned_manifest(repo: Path) -> tuple[dict[str, Any], str]:
    path = _inside_repo(repo, MANIFEST_REL.as_posix())
    manifest, physical = _load_manifest_at(path, expected_physical_sha256=MANIFEST_PHYSICAL_SHA256)
    envelope = _read_json(path)
    if envelope.get("manifest_sha256") != MANIFEST_SEMANTIC_SHA256:
        raise QualificationBlocked("PACKAGE_MANIFEST_SEMANTIC_IDENTITY_MISMATCH")
    if manifest.get("release_id") != RELEASE_ID or manifest.get("release_status") != "SOURCE_QUALIFICATION_READY":
        raise QualificationBlocked("PACKAGE_RELEASE_IDENTITY_OR_STATUS_INVALID")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise QualificationBlocked("PACKAGE_SOURCE_FILE_MAP_MISSING")
    if len(files) != len(set(files)):
        raise QualificationBlocked("DUPLICATE_PACKAGE_SOURCE_PATH")
    implementation = manifest.get("implementation_identity", {})
    scope = manifest.get("scope", {})
    if (implementation.get("version") != RELEASE_VERSION or
            files.get(implementation.get("module"), {}).get("sha256") != implementation.get("sha256") or
            scope.get("production_runtime_wired") is not False or
            scope.get("orders_emitted") is not False or
            scope.get("parent_universe_structures") != 119832184):
        raise QualificationBlocked("PACKAGE_RELEASE_SOURCE_IDENTITY_OR_SCOPE_INVALID")
    return manifest, physical


def _verify_file_entries(repo: Path, entries: dict[str, Any]) -> dict[str, str]:
    if not isinstance(entries, dict) or not entries:
        raise QualificationBlocked("PACKAGE_SOURCE_FILE_MAP_MISSING")
    verified: dict[str, str] = {}
    for relative, entry in sorted(entries.items()):
        if relative in verified:
            raise QualificationBlocked("DUPLICATE_PACKAGE_SOURCE_PATH:" + relative)
        if not isinstance(entry, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("sha256", ""))):
            raise QualificationBlocked("PACKAGE_SOURCE_HASH_ENTRY_INVALID:" + relative)
        path = _inside_repo(repo, relative)
        digest = _sha_file(path)
        if digest != entry["sha256"] or path.stat().st_size != entry.get("bytes"):
            raise QualificationBlocked("PACKAGE_SOURCE_PHYSICAL_HASH_OR_SIZE_MISMATCH:" + relative)
        verified[relative] = digest
    return verified


def _review(repo: Path, manifest_sha256: str) -> str:
    path = _inside_repo(repo, REVIEW_REL.as_posix())
    physical = _sha_file(path)
    if physical != REVIEW_SHA256:
        raise QualificationBlocked("TECHNICAL_REVIEW_PHYSICAL_HASH_MISMATCH")
    text = path.read_text(encoding="utf-8")
    if (manifest_sha256 not in text or
            "TECHNICAL_REVIEW_PASS_FOR_OWNER_SOURCE_QUALIFICATION_ONLY" not in text):
        raise QualificationBlocked("TECHNICAL_REVIEW_BINDING_OR_DISPOSITION_INVALID")
    return physical


def evidence(repo: Path = ROOT, *, require_session_validation: bool = True) -> dict[str, Any]:
    repo = Path(repo).resolve()
    adoption = base.verify_adoption(repo)
    charter_path = _inside_repo(repo, base.CHARTER_PATH)
    if _sha_file(charter_path) != CHARTER_SHA256 or "SOURCE_QUALIFICATION" not in charter_path.read_text(encoding="utf-8"):
        raise QualificationBlocked("ADOPTED_CHARTER_AUTHORITY_OR_HASH_INVALID")
    if adoption.get("decision_type") != "CHARTER_ADOPTION" or adoption.get("decision") != "APPROVE":
        raise QualificationBlocked("ADOPTED_SINGLE_OWNER_AUTHORITY_REQUIRED")
    manifest, manifest_sha = _load_pinned_manifest(repo)
    files = _verify_file_entries(repo, manifest["files"])
    review_sha = _review(repo, manifest_sha)
    result_row = manifest.get("validation", {})
    result_path = str(result_row.get("result_path", ""))
    if files.get(result_path) != result_row.get("result_sha256"):
        raise QualificationBlocked("PACKAGE_VALIDATION_RESULT_BINDING_MISMATCH")
    result = _read_json(_inside_repo(repo, result_path))
    if (result.get("decision") != "SHARED_DAILY_OPPORTUNITY_EVALUATION_INTERFACE_READY" or
            result.get("is_ready") is not True or result.get("test_results", {}).get("passed") != 6 or
            result.get("test_results", {}).get("failed") != 0 or
            result.get("source_qualification") != "NOT_REQUESTED_OR_PERFORMED; additive interface not wired to production runtime"):
        raise QualificationBlocked("PACKAGE_576_VALIDATION_RESULT_NOT_READY")
    supplemental_rel = "artifacts/current_run/581_historical_forecast_opportunity_common_cohort_v100/result_v100.json"
    supplemental = _read_json(_inside_repo(repo, supplemental_rel))
    if (files.get(supplemental_rel) != result_row.get("supplemental_result_sha256", files.get(supplemental_rel)) or
            supplemental.get("decision") != "HISTORICAL_FORECAST_OPPORTUNITY_COMMON_COHORT_READY" or
            supplemental.get("is_ready") is not True or
            supplemental.get("protected_state", {}).get("canonical_workflow_pointers_changed") is not False):
        raise QualificationBlocked("PACKAGE_581_SUPPLEMENTAL_EVIDENCE_NOT_READY")
    state_record_rel = "artifacts/current_run/579_prepare_historical_walk_forward_option_state_owner_session_v100/owner_decisions_v100/source_qualification_v100.json"
    state_record = _read_json(_inside_repo(repo, state_record_rel))
    if (files.get(state_record_rel) != _sha_file(_inside_repo(repo, state_record_rel)) or
            state_record.get("decision_type") != "SOURCE_QUALIFICATION" or state_record.get("decision") != "APPROVE" or
            state_record.get("scope", {}).get("release_identity", {}).get("release_id") != "HISTORICAL_WALK_FORWARD_OPTION_PORTFOLIO_STATE_ADAPTER_V100"):
        raise QualificationBlocked("PACKAGE_578_SOURCE_QUALIFICATION_NOT_VERIFIED")
    session_test: dict[str, Any] | None = None
    test_source_sha: str | None = None
    test_result_sha: str | None = None
    if require_session_validation and not (TEST_SOURCE_SHA256.startswith("PENDING") or TEST_RESULT_SHA256.startswith("PENDING")):
        test_source_path = _inside_repo(repo, TEST_SOURCE_REL.as_posix())
        test_source_sha = _sha_file(test_source_path)
        if test_source_sha != TEST_SOURCE_SHA256:
            raise QualificationBlocked("OWNER_SESSION_TEST_SOURCE_HASH_MISMATCH")
        test_result_path = _inside_repo(repo, TEST_RESULT_REL.as_posix())
        test_result_sha = _sha_file(test_result_path)
        if test_result_sha != TEST_RESULT_SHA256:
            raise QualificationBlocked("OWNER_SESSION_TEST_RESULT_HASH_MISMATCH")
        session_test = _read_json(test_result_path)
        if (session_test.get("status") != "PASS" or session_test.get("failed") != 0 or
                session_test.get("passed", 0) < 7 or session_test.get("exit_code") != 0 or
                session_test.get("test_source_sha256") != TEST_SOURCE_SHA256):
            raise QualificationBlocked("OWNER_SESSION_FIXTURE_VALIDATION_NOT_PASS")
    elif require_session_validation:
        raise QualificationBlocked("OWNER_SESSION_TEST_EVIDENCE_NOT_READY")
    owner_module_path = _inside_repo(repo, Path(__file__).resolve().relative_to(ROOT).as_posix())
    owner_module_sha = _sha_file(owner_module_path)
    return {
        "repo": repo, "adoption": adoption, "manifest": manifest,
        "manifest_physical_sha256": manifest_sha, "manifest_semantic_sha256": MANIFEST_SEMANTIC_SHA256,
        "files": files, "technical_review_sha256": review_sha,
        "package_result_path": result_path, "package_result_sha256": result_row["result_sha256"],
        "owner_module_path": owner_module_path.relative_to(repo).as_posix(),
        "owner_module_sha256": owner_module_sha,
        "session_test_source_sha256": test_source_sha,
        "session_test_result_sha256": test_result_sha,
        "session_test_result": session_test,
    }


def _record_digest(record: dict[str, Any]) -> str:
    return base.digest({**record, "record_sha256": None})


def build_record(*, choice: str, identity: str, rationale: str, ev: dict[str, Any],
                 fixture: bool = False, decided_at_utc: str | None = None,
                 decision_id: str | None = None) -> dict[str, Any]:
    if choice not in {"APPROVE", "REJECT"} or not identity.strip() or not rationale.strip():
        raise QualificationBlocked("INCOMPLETE_OWNER_DECISION")
    now = decided_at_utc or dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    file_rows = [{"path": path, "sha256": sha} for path, sha in sorted(ev["files"].items())]
    extra = {
        MANIFEST_REL.as_posix(): ev["manifest_physical_sha256"],
        REVIEW_REL.as_posix(): ev["technical_review_sha256"],
        ev["owner_module_path"]: ev["owner_module_sha256"],
    }
    if ev.get("session_test_source_sha256"):
        extra[TEST_SOURCE_REL.as_posix()] = ev["session_test_source_sha256"]
        extra[TEST_RESULT_REL.as_posix()] = ev["session_test_result_sha256"]
    for path, digest in extra.items():
        if path in ev["files"] and ev["files"][path] != digest:
            raise QualificationBlocked("DECISION_EVIDENCE_PATH_HASH_CONFLICT:" + path)
        if path not in ev["files"]:
            file_rows.append({"path": path, "sha256": digest})
    charter_rel = base.CHARTER_PATH.replace("\\", "/")
    adoption_rel = base.ADOPTION_PATH.replace("\\", "/")
    extra_authority = {
        charter_rel: _sha_file(ev["repo"] / charter_rel),
        adoption_rel: _sha_file(ev["repo"] / adoption_rel),
    }
    seen = {row["path"] for row in file_rows}
    for path, digest in extra_authority.items():
        if path not in seen:
            file_rows.append({"path": path, "sha256": digest})
            seen.add(path)
    evidence_rows = sorted(file_rows, key=lambda row: row["path"])
    evidence_paths = [row["path"] for row in evidence_rows]
    if len(evidence_paths) != len(set(evidence_paths)):
        raise QualificationBlocked("DUPLICATE_DECISION_EVIDENCE_PATH")
    owner_authority = (
        "ISOLATED_FIXTURE_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else
        f"SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 {CHARTER_SHA256}"
    )
    validation = {
        "commands": [
            ev["manifest"]["validation"].get("command", "PACKAGE_576_VALIDATION_REUSED_BY_PHYSICAL_HASH"),
            session_test_command() if ev.get("session_test_result") else "OWNER_SESSION_FIXTURE_TESTS_PENDING",
        ],
        "interpreter": ev["session_test_result"].get("interpreter") if ev.get("session_test_result") else
                       {"path": str(Path(sys.executable).resolve()), "version": sys.version.split()[0]},
        "automated_result_sha256": ev.get("session_test_result_sha256") or ev["package_result_sha256"],
        "package_578_validation_result_sha256": ev["package_result_sha256"],
        "separate_technical_review_sha256": ev["technical_review_sha256"],
    }
    decision = {
        "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
        "record_version": "v100",
        "decision_id": decision_id or f"{RELEASE_ID}_SOURCE_QUALIFICATION_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex}",
        "decision_type": "SOURCE_QUALIFICATION",
        "decision": choice,
        "owner": {"full_identity": identity, "authority": owner_authority},
        "decided_at_utc": now,
        "scope": {
            "operation": f"QUALIFY_{RELEASE_ID}",
            "release_identity": {"release_id": RELEASE_ID, "version": RELEASE_VERSION,
                                 "manifest_physical_sha256": ev["manifest_physical_sha256"],
                                 "manifest_semantic_sha256": ev["manifest_semantic_sha256"],
                                 "bounded_scope": ev["manifest"]["scope"]},
            "artifact_paths": sorted(ev["files"]),
            "source_sha256": ev["files"],
            "evidence": evidence_rows,
            "limits_and_exclusions": ev["manifest"]["limits_and_exclusions"],
        },
        "validation": validation,
        "rationale": rationale.strip(),
        "supersedes_decision_id": None,
        "record_sha256": None,
        "fixture_only": fixture,
    }
    decision["record_sha256"] = _record_digest(decision)
    return decision


def validate_record(record: dict[str, Any], ev: dict[str, Any], *, fixture: bool = False) -> None:
    if record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or record.get("decision_type") != "SOURCE_QUALIFICATION":
        raise QualificationBlocked("DECISION_TYPE_INVALID")
    if record.get("decision") not in {"APPROVE", "REJECT"} or not str(record.get("rationale", "")).strip():
        raise QualificationBlocked("DECISION_CHOICE_OR_RATIONALE_INVALID")
    if record.get("record_sha256") != _record_digest(record):
        raise QualificationBlocked("DECISION_CANONICAL_DIGEST_INVALID")
    owner = record.get("owner", {})
    expected_identity = EXPECTED_FIXTURE_IDENTITY if fixture else ev["adoption"]["owner"]["full_identity"]
    expected_authority = (
        "ISOLATED_FIXTURE_ONLY_NO_GOVERNANCE_AUTHORITY" if fixture else
        f"SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 {CHARTER_SHA256}"
    )
    if owner.get("full_identity") != expected_identity or owner.get("authority") != expected_authority:
        raise QualificationBlocked("OWNER_IDENTITY_OR_AUTHORITY_MISMATCH")
    expected = build_record(choice=record["decision"], identity=expected_identity, rationale=record["rationale"],
                            ev=ev, fixture=fixture, decided_at_utc=record.get("decided_at_utc"),
                            decision_id=record.get("decision_id"))
    if record.get("scope") != expected["scope"] or record.get("validation") != expected["validation"]:
        raise QualificationBlocked("DECISION_EVIDENCE_BINDING_MISMATCH")
    if record.get("fixture_only") is not fixture or record.get("supersedes_decision_id") is not None:
        raise QualificationBlocked("DECISION_SCOPE_OR_FIXTURE_FLAG_INVALID")
    if not re.fullmatch(re.escape(RELEASE_ID + "_SOURCE_QUALIFICATION_") + r"[0-9]{8}T[0-9]{6}Z_[0-9a-f]{32}",
                        str(record.get("decision_id", ""))):
        raise QualificationBlocked("DECISION_ID_INVALID")
    try:
        stamp = dt.datetime.fromisoformat(str(record.get("decided_at_utc", "")).replace("Z", "+00:00"))
    except ValueError as exc:
        raise QualificationBlocked("DECISION_TIMESTAMP_INVALID") from exc
    if stamp.tzinfo != dt.timezone.utc or stamp.microsecond != 0:
        raise QualificationBlocked("DECISION_TIMESTAMP_INVALID")


def session_test_command() -> str:
    return ("$env:PYTHONPATH='src'; .\\.venv\\Scripts\\python.exe -B -m pytest -q -p no:cacheprovider "
            "tests\\unit\\test_shared_daily_opportunity_interface_owner_session_v100.py")


def _decision_root(repo: Path, fixture_root: Path | None) -> tuple[Path, bool]:
    production_root = repo / DECISION_REL.parent
    if fixture_root is None:
        return production_root, False
    root = Path(fixture_root).resolve()
    allowed = (repo / PACKAGE / "fixtures").resolve()
    if root == allowed or allowed not in root.parents or root.is_symlink():
        raise QualificationBlocked("FIXTURE_ROOT_OUTSIDE_PACKAGE_ISOLATED_DIRECTORY")
    marker = _read_json(root / "owner_source_qualification_fixture_v100.json")
    if marker.get("artifact_type") != "SIGNALFORGE_OWNER_SOURCE_QUALIFICATION_FIXTURE" or marker.get("fixture_id") != root.name or marker.get("fixture_only") is not True:
        raise QualificationBlocked("OWNER_SESSION_FIXTURE_MARKER_INVALID")
    return root, True


def _publish_no_replace(path: Path, payload: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".pending")
    base.write_exclusive_durable(pending, payload)
    base.atomic_move_no_replace_write_through(pending, path)
    physical = _sha_file(path)
    if physical != _sha_bytes(payload):
        raise QualificationBlocked("PUBLISHED_DECISION_PHYSICAL_HASH_MISMATCH")
    return physical


def _serialized(record: dict[str, Any]) -> bytes:
    return json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True).encode("ascii") + b"\n"


def _existing(path: Path, pending: Path, ev: dict[str, Any], fixture: bool) -> dict[str, Any] | None:
    if path.exists():
        if pending.exists():
            raise QualificationBlocked("DECISION_AND_PENDING_RECORD_BOTH_EXIST")
        record = _read_json(path)
        validate_record(record, ev, fixture=fixture)
        if path.read_bytes() != _serialized(record):
            raise QualificationBlocked("EXISTING_DECISION_PHYSICAL_ENCODING_INVALID")
        return {"status": "EXISTING_IMMUTABLE_DECISION_PRESERVED", "decision": record["decision"],
                "decision_id": record["decision_id"], "path": str(path), "physical_sha256": _sha_file(path),
                "record_sha256": record["record_sha256"], "fixture_only": fixture}
    if pending.exists():
        record = _read_json(pending)
        validate_record(record, ev, fixture=fixture)
        pending_bytes = pending.read_bytes()
        if pending_bytes != _serialized(record):
            raise QualificationBlocked("INTERRUPTED_PENDING_RECORD_ENCODING_INVALID")
        expected_sha = _sha_bytes(pending_bytes)
        base.atomic_move_no_replace_write_through(pending, path)
        if _sha_file(path) != expected_sha:
            raise QualificationBlocked("RECOVERED_DECISION_PHYSICAL_HASH_INVALID")
        return {"status": "INTERRUPTED_OWNER_DECISION_RECOVERED", "decision": record["decision"],
                "decision_id": record["decision_id"], "path": str(path), "physical_sha256": _sha_file(path),
                "record_sha256": record["record_sha256"], "fixture_only": fixture}
    return None


def record(*, fixture_root: Path | None = None, input_fn: Callable[[str], str] = input,
           repo: Path = ROOT, _evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    repo = Path(repo).resolve()
    root, fixture = _decision_root(repo, fixture_root)
    ev = _evidence or evidence(repo, require_session_validation=not fixture)
    if not fixture and (not sys.stdin.isatty() or not sys.stdout.isatty()):
        raise QualificationBlocked("OWNER_INTERACTIVE_CONSOLE_REQUIRED")
    destination = root / "source_qualification_v100.json"
    pending = destination.with_name(destination.name + ".pending")
    reused = _existing(destination, pending, ev, fixture)
    if reused is not None:
        return reused
    adopted_owner = ev["adoption"]["owner"]["full_identity"]
    print(f"Release: {RELEASE_ID} v{RELEASE_VERSION}; decision type SOURCE_QUALIFICATION.")
    print(f"Manifest physical SHA-256: {ev['manifest_physical_sha256']}; bound files: {len(ev['files'])}.")
    print(f"Technical review SHA-256: {ev['technical_review_sha256']}.")
    print(f"Validation result SHA-256: {ev['package_result_sha256']}; Stage 06 parent universe preserved: 119832184.")
    print("Research-only. No full-universe processing, training, ranking, selection, orders, paper or live trading authority.")
    identity = input_fn("Enter adopted System Owner identity exactly: ").strip()
    choice_text = input_fn("Type exactly APPROVE SOURCE_QUALIFICATION or REJECT SOURCE_QUALIFICATION: ").strip()
    rationale = input_fn("Enter the rationale for this source decision: ").strip()
    expected_identity = EXPECTED_FIXTURE_IDENTITY if fixture else adopted_owner
    if identity != expected_identity:
        raise QualificationBlocked("OWNER_IDENTITY_MISMATCH")
    if choice_text not in {"APPROVE SOURCE_QUALIFICATION", "REJECT SOURCE_QUALIFICATION"}:
        raise QualificationBlocked("OWNER_EXPLICIT_SOURCE_CHOICE_REQUIRED")
    if not rationale:
        raise QualificationBlocked("OWNER_RATIONALE_REQUIRED")
    decision = build_record(choice=choice_text.split()[0], identity=identity, rationale=rationale,
                            ev=ev, fixture=fixture)
    validate_record(decision, ev, fixture=fixture)
    physical = _publish_no_replace(destination, _serialized(decision))
    verified = verify(fixture_root=fixture_root, repo=repo, _evidence=ev)
    if verified["physical_sha256"] != physical:
        raise QualificationBlocked("PUBLISHED_DECISION_VERIFICATION_MISMATCH")
    return {"status": "OWNER_SOURCE_QUALIFICATION_RECORDED_FIXTURE_ONLY" if fixture else "OWNER_SOURCE_QUALIFICATION_RECORDED",
            "decision": decision["decision"], "decision_id": decision["decision_id"],
            "path": str(destination), "physical_sha256": physical,
            "record_sha256": decision["record_sha256"], "fixture_only": fixture}


def verify(*, fixture_root: Path | None = None, repo: Path = ROOT,
           _evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    repo = Path(repo).resolve()
    root, fixture = _decision_root(repo, fixture_root)
    ev = _evidence or evidence(repo, require_session_validation=not fixture)
    path = root / "source_qualification_v100.json"
    if not path.is_file() or path.is_symlink():
        raise QualificationBlocked("SOURCE_QUALIFICATION_DECISION_NOT_RECORDED")
    record = _read_json(path)
    validate_record(record, ev, fixture=fixture)
    if path.read_bytes() != _serialized(record):
        raise QualificationBlocked("DECISION_PHYSICAL_ENCODING_INVALID")
    return {"decision": record["decision"], "decision_id": record["decision_id"],
            "record_sha256": record["record_sha256"], "physical_sha256": _sha_file(path),
            "release_id": RELEASE_ID, "manifest_physical_sha256": ev["manifest_physical_sha256"],
            "technical_review_sha256": ev["technical_review_sha256"], "fixture_only": fixture}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Owner-operated package 576 shared interface source qualification")
    parser.add_argument("action", choices=("record", "verify"))
    parser.add_argument("--fixture-root", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        result = record(fixture_root=args.fixture_root) if args.action == "record" else verify(fixture_root=args.fixture_root)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (QualificationBlocked, OSError, ValueError) as exc:
        print("SHARED_DAILY_OPPORTUNITY_INTERFACE_SOURCE_QUALIFICATION_BLOCKED:" + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

