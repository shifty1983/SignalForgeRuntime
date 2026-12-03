"""Append-only, owner-gated successor-release qualification after v110.

This registry verifier preserves the accepted events 1-66 and accepts only a
new exact release decision at the current head. Every release still requires a
separate immutable owner SOURCE_QUALIFICATION decision.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile
from typing import Any

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_admin_registry_successor_v103 as v103
from tools.workflow.governance import signalforge_admin_registry_successor_v104 as v104
from tools.workflow.governance import signalforge_admin_registry_successor_v106 as v106

OWNER = v104.OWNER
CHARTER = v104.CHARTER
BASE_SEQUENCE = 54
BASE_HEAD = "03b850df308cc3c6b57d21932092bb384c6b5a11eb269aa3ad924739cb385ca9"
PARENT_GATE = v104.PARENT_GATE
GATE = "ADMIN_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_SOURCE_QUALIFICATION_V101"
NEXT_GATE = PARENT_GATE
DATE = v104.DATE
BATCH_ID = v104.BATCH_ID
EXCEPTION_ATTEMPT_ID = v104.EXCEPTION_ATTEMPT_ID
ORIGINAL_ATTEMPT_ID = v104.ORIGINAL_ATTEMPT_ID
SOURCE_MAP_SHA256 = v104.SOURCE_MAP_SHA256
PREFIX_PROOF_SHA256 = v104.PREFIX_PROOF_SHA256
V108_ZIP_SHA256 = "49cfaff911f74cfdccf52417030252e9a536518d40e1175a32074e5e67931b54"
V109_ZIP_SHA256 = "cb628191b01a42840473f23d1e353d8fa8a38e4f0240dc5bfc9fdcb02f4f5b8f"
V109_MANIFEST_SHA256 = "33512539d8af2e1618d710e4c51dafcfe351caaf91856a4a49ef76bfbb2bcb36"
VERSION = "signalforge-admin-registry-v107-successor-release"
RECORD_TYPE = "SIGNALFORGE_ADMIN_GOVERNANCE_EVENT_V107"
V105_RECORD_TYPE = "SIGNALFORGE_ADMIN_GOVERNANCE_EVENT_V105"
V105_VERSION = "signalforge-admin-registry-v105-successor-release"
DECISION_TYPE = "SOURCE_QUALIFICATION"
EVENTS = ("GATE_OPENED", "GATE_CLOSED", "GATE_DOCUMENTED", "OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE")
SHA = re.compile(r"^[0-9a-f]{64}$")
RELEASE_ID = re.compile(r"^sustain103-june27-successor-runtime-v(10[9]|1[1-9][0-9]|[2-9][0-9]{2,})$")
DECISION_ID = re.compile(r"^SG-OWNER-SOURCEQUAL-SUSTAIN103-JUNE27-RELEASE-[0-9]{8}T[0-9]{6}Z-[A-F0-9]{12}$")
EVIDENCE_KEYS = {
    "release_zip", "release_manifest", "package_manifest", "source_inventory",
    "validation_report", "accepted_prefix_proof", "predecessor_release_zip", "release_guide",
}
V106_SEQUENCE = 66
V106_HEAD = "fc8dd032a2502ca4dcb286e89eb82c4d1d096b03b765cc2c73f19f9647ba3963"


class RegistryV107Blocked(RuntimeError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read(path: Path, code: str) -> dict[str, Any]:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise RegistryV107Blocked(code)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryV107Blocked(code) from exc
    if not isinstance(value, dict):
        raise RegistryV107Blocked(code)
    return value


def _owner_decision(path: Path, repo: Path) -> tuple[dict[str, Any], dict[str, str]]:
    try:
        return v104._decision_record(path, repo)
    except Exception as exc:
        raise RegistryV107Blocked("OWNER_DECISION_INVALID:" + str(exc)) from exc


def _roots(repo: Path, root: Path) -> None:
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    isolated = ((repo / "artifacts/current_run/.isolated").resolve(), (repo / "artifacts/srjpf").resolve())
    if root != canonical_root and not any(base == root or base in root.parents for base in isolated):
        raise RegistryV107Blocked("REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED")


def _verified_v108_prefix(repo: Path, root: Path, source_root: Path) -> dict[str, Any]:
    rows = v102._event_files(root)
    if len(rows) < BASE_SEQUENCE:
        raise RegistryV107Blocked("ACCEPTED_V108_PREFIX_REQUIRED")
    base42 = v103._base42(repo, root)
    legacy, head = v104._verify_legacy_43_48(repo, root, rows[42:48], base42["head_sha256"])
    v108_events, head, v108_decision = v104._verify_events(
        repo, rows[48:54], 49, head,
        lambda path: v104._validate_owner_scope(path, repo, source_root),
    )
    pending_prefix = []
    for pending_path in root.glob(".pending-*.json"):
        try:
            pending_event = json.loads(pending_path.read_bytes())
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pending_prefix.append(pending_path)
            continue
        if type(pending_event.get("sequence")) is not int or pending_event["sequence"] <= BASE_SEQUENCE:
            pending_prefix.append(pending_path)
    if head != BASE_HEAD or pending_prefix:
        raise RegistryV107Blocked("ACCEPTED_V108_HEAD_OR_PENDING_WRITE_INVALID")
    events = base42["events"] + legacy + v108_events
    if len(events) != BASE_SEQUENCE or events[-1].get("record_sha256") != BASE_HEAD:
        raise RegistryV107Blocked("ACCEPTED_V108_PREFIX_INVALID")
    if (v108_decision is None or v108_decision.get("decision_type") != "SOURCE_QUALIFICATION" or
            v108_decision.get("scope", {}).get("release_package_sha256") != V108_ZIP_SHA256):
        raise RegistryV107Blocked("ACCEPTED_V108_RELEASE_BINDING_INVALID")
    return {"event_count": BASE_SEQUENCE, "head_sha256": head, "active_gate": PARENT_GATE,
            "pending_write_count": 0, "events": events, "successor_release_decision": v108_decision}


def _validate_release_files(repo: Path, source_root: Path, scope: dict[str, Any], expected_number: int) -> dict[str, Any]:
    refs = scope.get("evidence_sha256")
    if not isinstance(refs, dict) or set(refs) != EVIDENCE_KEYS:
        raise RegistryV107Blocked("RELEASE_EVIDENCE_SET_INVALID")
    paths = {}
    for key, ref in refs.items():
        if not isinstance(ref, dict) or not isinstance(ref.get("path"), str) or not SHA.fullmatch(str(ref.get("sha256", ""))):
            raise RegistryV107Blocked("RELEASE_EVIDENCE_REF_INVALID:" + key)
        path = (repo / ref["path"]).resolve()
        if repo not in path.parents or path.is_symlink() or not path.is_file() or sha(path) != ref["sha256"]:
            raise RegistryV107Blocked("RELEASE_EVIDENCE_HASH_MISMATCH:" + key)
        paths[key] = path
    if refs["accepted_prefix_proof"]["sha256"] != PREFIX_PROOF_SHA256:
        raise RegistryV107Blocked("ACCEPTED_PREFIX_PROOF_BINDING_INVALID")
    predecessor_zip = {109: V108_ZIP_SHA256, 110: V109_ZIP_SHA256}.get(expected_number)
    if predecessor_zip is None or refs["predecessor_release_zip"]["sha256"] != predecessor_zip:
        raise RegistryV107Blocked("IMMEDIATE_PREDECESSOR_RELEASE_BINDING_INVALID")
    release = _read(paths["release_manifest"], "RELEASE_MANIFEST_INVALID")
    release_id = release.get("release_id")
    match = RELEASE_ID.fullmatch(str(release_id))
    release_number = int(match.group(1)) if match else None
    if (release_number != expected_number or release.get("release_number") != expected_number or
        release.get("format") != f"SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V{expected_number}" or
        scope.get("release_id") != release_id or scope.get("release_number") != expected_number or
        release.get("historical_source_map_sha256") != SOURCE_MAP_SHA256 or
        release.get("scope") != {"batch_id": BATCH_ID, "dates": [DATE], "max_dates": 1,
            "exception_attempt_id": EXCEPTION_ATTEMPT_ID, "original_failed_attempt_id": ORIGINAL_ATTEMPT_ID,
            "stop_before": "2023-06-28"} or
        release.get("accepted_prefix") != {"proof_sha256": PREFIX_PROOF_SHA256, "accepted_date_count": 443,
            "source_identity_count": 73, "through": "2023-06-26", "successor_owns_outputs": False}):
        raise RegistryV107Blocked("RELEASE_MANIFEST_SCOPE_INVALID")
    predecessor = release.get("predecessor_release", {})
    if expected_number == 109:
        predecessor_ok = predecessor.get("release_zip_sha256") == V108_ZIP_SHA256
    else:
        predecessor_ok = (predecessor.get("release_id") == "sustain103-june27-successor-runtime-v109" and
            predecessor.get("release_zip_sha256") == V109_ZIP_SHA256 and
            predecessor.get("release_manifest_sha256") == V109_MANIFEST_SHA256)
    if not predecessor_ok:
        raise RegistryV107Blocked("IMMEDIATE_PREDECESSOR_RELEASE_SCOPE_INVALID")
    runtime = release.get("runtime_sources")
    if not isinstance(runtime, dict) or not runtime:
        raise RegistryV107Blocked("RELEASE_RUNTIME_INVENTORY_EMPTY")
    for relative, expected in runtime.items():
        if (not isinstance(relative, str) or relative.startswith(("/", "\\")) or ".." in Path(relative).parts or
                not SHA.fullmatch(str(expected))):
            raise RegistryV107Blocked("RELEASE_RUNTIME_INVENTORY_INVALID")
        path = (source_root / relative).resolve()
        if source_root not in path.parents or path.is_symlink() or not path.is_file() or sha(path) != expected:
            raise RegistryV107Blocked("RELEASE_SOURCE_HASH_MISMATCH:" + relative)
    inventory = _read(paths["source_inventory"], "SOURCE_INVENTORY_INVALID")
    if (inventory.get("format") != f"SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V{expected_number}" or
            inventory.get("source_count") != len(runtime) or
            {row.get("path"): row.get("sha256") for row in inventory.get("sources", []) if isinstance(row, dict)} != runtime):
        raise RegistryV107Blocked("SOURCE_INVENTORY_MANIFEST_MISMATCH")
    package = _read(paths["package_manifest"], "PACKAGE_MANIFEST_INVALID")
    if (package.get("format") != f"SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V{expected_number}" or
            package.get("release_manifest_sha256") != sha(paths["release_manifest"])):
        raise RegistryV107Blocked("PACKAGE_MANIFEST_BINDING_INVALID")
    with zipfile.ZipFile(paths["release_zip"]) as zf:
        names = zf.namelist()
        listed = package.get("payload_sha256")
        if (len(names) != len(set(names)) or "package_manifest.json" not in names or not isinstance(listed, dict) or
                set(names) != set(listed) | {"package_manifest.json"}):
            raise RegistryV107Blocked("RELEASE_ZIP_INVENTORY_INVALID")
        for name, expected in listed.items():
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or hashlib.sha256(zf.read(name)).hexdigest() != expected:
                raise RegistryV107Blocked("RELEASE_ZIP_PAYLOAD_HASH_MISMATCH:" + name)
        if json.loads(zf.read("package_manifest.json")) != package:
            raise RegistryV107Blocked("RELEASE_PACKAGE_MANIFEST_MISMATCH")
        required = {
            f"release/release_manifest_v{expected_number}.json": sha(paths["release_manifest"]),
            f"release/source_inventory_v{expected_number}.json": sha(paths["source_inventory"]),
            "release/accepted_prefix_physical_proof_v100.json": PREFIX_PROOF_SHA256,
        }
        for name, expected in required.items():
            if name not in names or hashlib.sha256(zf.read(name)).hexdigest() != expected:
                raise RegistryV107Blocked("RELEASE_ZIP_EVIDENCE_BINDING_MISMATCH:" + name)
        for relative, expected in runtime.items():
            member = "snapshot/" + relative.replace("\\", "/")
            if member not in names or hashlib.sha256(zf.read(member)).hexdigest() != expected:
                raise RegistryV107Blocked("RELEASE_ZIP_SOURCE_BINDING_MISMATCH:" + relative)
    report = _read(paths["validation_report"], "VALIDATION_REPORT_INVALID")
    if (report.get("release_manifest_sha256") != sha(paths["release_manifest"]) or
        report.get("release_package_sha256") != refs["release_zip"]["sha256"] or
        report.get("result") != "PASS_ISOLATED_SUCCESSOR_RELEASE" or
        type(report.get("passed")) is not int or report.get("passed") != report.get("expected_tests") or
        report.get("failed") != 0):
        raise RegistryV107Blocked("VALIDATION_REPORT_NOT_PASSING")
    guide = paths["release_guide"].read_text(encoding="utf-8")
    if "max-dates 1" not in guide or "stop before June 28" not in guide or "does not authorize" not in guide:
        raise RegistryV107Blocked("RELEASE_GUIDE_SCOPE_INVALID")
    return {"manifest": release, "package_manifest": package, "release_zip_sha256": refs["release_zip"]["sha256"],
            "release_manifest_sha256": sha(paths["release_manifest"]), "runtime_sources": runtime}


def _validate_next_release_files(repo: Path, source_root: Path, scope: dict[str, Any],
                                 expected_number: int, predecessor_decision: dict[str, Any]) -> dict[str, Any]:
    refs = scope.get("evidence_sha256")
    if not isinstance(refs, dict) or set(refs) != EVIDENCE_KEYS:
        raise RegistryV107Blocked("RELEASE_EVIDENCE_SET_INVALID")
    paths = {}
    for key, ref in refs.items():
        if (not isinstance(ref, dict) or not isinstance(ref.get("path"), str) or
                not SHA.fullmatch(str(ref.get("sha256", "")))):
            raise RegistryV107Blocked("RELEASE_EVIDENCE_REF_INVALID:" + key)
        path = (repo / ref["path"]).resolve()
        if repo not in path.parents or path.is_symlink() or not path.is_file() or sha(path) != ref["sha256"]:
            raise RegistryV107Blocked("RELEASE_EVIDENCE_HASH_MISMATCH:" + key)
        paths[key] = path
    if refs["accepted_prefix_proof"]["sha256"] != PREFIX_PROOF_SHA256:
        raise RegistryV107Blocked("ACCEPTED_PREFIX_PROOF_BINDING_INVALID")
    prior_scope = predecessor_decision.get("scope", {})
    prior_evidence = prior_scope.get("evidence_sha256", {})
    prior_zip = prior_evidence.get("release_zip", {}).get("sha256")
    prior_manifest = prior_evidence.get("release_manifest", {}).get("sha256")
    predecessor = {"release_id": prior_scope.get("release_id"), "release_number": prior_scope.get("release_number"),
                   "release_zip_sha256": prior_zip, "release_manifest_sha256": prior_manifest}
    if (expected_number <= 110 or predecessor["release_number"] != expected_number - 1 or
            not SHA.fullmatch(str(prior_zip or "")) or not SHA.fullmatch(str(prior_manifest or "")) or
            refs["predecessor_release_zip"]["sha256"] != prior_zip):
        raise RegistryV107Blocked("IMMEDIATE_PREDECESSOR_RELEASE_BINDING_INVALID")
    release = _read(paths["release_manifest"], "RELEASE_MANIFEST_INVALID")
    release_id = f"sustain103-june27-successor-runtime-v{expected_number}"
    exact_scope = {"batch_id": BATCH_ID, "dates": [DATE], "max_dates": 1,
        "exception_attempt_id": EXCEPTION_ATTEMPT_ID, "original_failed_attempt_id": ORIGINAL_ATTEMPT_ID,
        "stop_before": "2023-06-28"}
    if (release.get("format") != f"SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V{expected_number}" or
            release.get("release_id") != release_id or release.get("release_number") != expected_number or
            scope.get("release_id") != release_id or scope.get("release_number") != expected_number or
            release.get("historical_source_map_sha256") != SOURCE_MAP_SHA256 or
            release.get("scope") != exact_scope or release.get("predecessor_release") != predecessor or
            release.get("accepted_prefix") != {"proof_sha256": PREFIX_PROOF_SHA256,
                "accepted_date_count": 443, "source_identity_count": 73,
                "through": "2023-06-26", "successor_owns_outputs": False} or
            release.get("authority") != {"production": False, "permit_issuance": False,
                "lease_activation": False, "worker_launch": False, "reconstruction": False,
                "publication": False, "continuation": False}):
        raise RegistryV107Blocked("RELEASE_MANIFEST_SCOPE_OR_AUTHORITY_INVALID")
    runtime = release.get("runtime_sources")
    if not isinstance(runtime, dict) or not runtime:
        raise RegistryV107Blocked("RELEASE_RUNTIME_INVENTORY_EMPTY")
    for relative, expected in runtime.items():
        if (not isinstance(relative, str) or relative.startswith(("/", "\\")) or
                ".." in Path(relative).parts or not SHA.fullmatch(str(expected))):
            raise RegistryV107Blocked("RELEASE_RUNTIME_INVENTORY_INVALID")
        path = (source_root / relative).resolve()
        if source_root not in path.parents or path.is_symlink() or not path.is_file() or sha(path) != expected:
            raise RegistryV107Blocked("RELEASE_SOURCE_HASH_MISMATCH:" + relative)
    inventory = _read(paths["source_inventory"], "SOURCE_INVENTORY_INVALID")
    if (inventory.get("format") != f"SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V{expected_number}" or
            inventory.get("source_count") != len(runtime) or
            {r.get("path"): r.get("sha256") for r in inventory.get("sources", []) if isinstance(r, dict)} != runtime):
        raise RegistryV107Blocked("SOURCE_INVENTORY_MANIFEST_MISMATCH")
    package = _read(paths["package_manifest"], "PACKAGE_MANIFEST_INVALID")
    if (package.get("format") != f"SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V{expected_number}" or
            package.get("release_manifest_sha256") != sha(paths["release_manifest"])):
        raise RegistryV107Blocked("PACKAGE_MANIFEST_BINDING_INVALID")
    with zipfile.ZipFile(paths["release_zip"]) as zf:
        names = zf.namelist(); listed = package.get("payload_sha256")
        if (len(names) != len(set(names)) or "package_manifest.json" not in names or
                not isinstance(listed, dict) or set(names) != set(listed) | {"package_manifest.json"}):
            raise RegistryV107Blocked("RELEASE_ZIP_INVENTORY_INVALID")
        for name, expected in listed.items():
            if (name.startswith(("/", "\\")) or ".." in Path(name).parts or
                    hashlib.sha256(zf.read(name)).hexdigest() != expected):
                raise RegistryV107Blocked("RELEASE_ZIP_PAYLOAD_HASH_MISMATCH:" + name)
        if json.loads(zf.read("package_manifest.json")) != package:
            raise RegistryV107Blocked("RELEASE_PACKAGE_MANIFEST_MISMATCH")
        required = {f"release/release_manifest_v{expected_number}.json": sha(paths["release_manifest"]),
            f"release/source_inventory_v{expected_number}.json": sha(paths["source_inventory"]),
            "release/accepted_prefix_physical_proof_v100.json": PREFIX_PROOF_SHA256}
        predecessor_name = f"predecessor/sustain103_june27_successor_runtime_release_v{expected_number - 1}.zip"
        required[predecessor_name] = refs["predecessor_release_zip"]["sha256"]
        if any(name not in names or hashlib.sha256(zf.read(name)).hexdigest() != digest_value
                for name, digest_value in required.items()):
            raise RegistryV107Blocked("RELEASE_ZIP_EVIDENCE_BINDING_MISMATCH")
        for relative, expected in runtime.items():
            member = "snapshot/" + relative.replace("\\", "/")
            if member not in names or hashlib.sha256(zf.read(member)).hexdigest() != expected:
                raise RegistryV107Blocked("RELEASE_ZIP_SOURCE_BINDING_MISMATCH:" + relative)
    report = _read(paths["validation_report"], "VALIDATION_REPORT_INVALID")
    if (report.get("release_manifest_sha256") != sha(paths["release_manifest"]) or
            report.get("release_package_sha256") != refs["release_zip"]["sha256"] or
            report.get("result") != "PASS_ISOLATED_SUCCESSOR_RELEASE" or
            type(report.get("passed")) is not int or report.get("passed") != report.get("expected_tests") or
            report.get("failed") != 0):
        raise RegistryV107Blocked("VALIDATION_REPORT_NOT_PASSING")
    guide = paths["release_guide"].read_text(encoding="utf-8")
    if "max-dates 1" not in guide or "stop before June 28" not in guide or "does not authorize" not in guide:
        raise RegistryV107Blocked("RELEASE_GUIDE_SCOPE_INVALID")
    return {"manifest": release, "package_manifest": package,
            "release_zip_sha256": refs["release_zip"]["sha256"],
            "release_manifest_sha256": sha(paths["release_manifest"]), "runtime_sources": runtime}


def _decision_and_ref(path: Path, repo: Path, source_root: Path, sequence: int, head: str,
                      expected_number: int, predecessor_decision: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    if expected_number <= 110:
        return v106._decision_and_ref(path, repo, source_root, sequence, head, expected_number)
    if not isinstance(predecessor_decision, dict):
        raise RegistryV107Blocked("IMMEDIATE_PREDECESSOR_RELEASE_MISSING")
    decision, ref = _owner_decision(path, repo)
    scope = decision.get("scope", {})
    if type(scope.get("fixture_only")) is not bool:
        raise RegistryV107Blocked("OWNER_DECISION_FIXTURE_SCOPE_INVALID")
    expected = {"operation": "QUALIFY_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE",
        "scope_class": "ADMINISTRATIVE_ONLY", "gate_id": GATE, "parent_gate_id": PARENT_GATE,
        "next_admin_gate": NEXT_GATE, "registry_sequence": sequence, "registry_head_sha256": head,
        "release_number": expected_number,
        "release_id": f"sustain103-june27-successor-runtime-v{expected_number}",
        "batch_id": BATCH_ID, "dates": [DATE], "max_dates": 1,
        "exception_attempt_id": EXCEPTION_ATTEMPT_ID, "original_failed_attempt_id": ORIGINAL_ATTEMPT_ID,
        "effective_historical_source_map_sha256": SOURCE_MAP_SHA256,
        "accepted_prefix_proof_sha256": PREFIX_PROOF_SHA256,
        "production_authority_granted": False, "live_production_authorized": False,
        "permit_issuance_authorized": False, "lease_activation_authorized": False,
        "reconstruction_authorized": False}
    if any(scope.get(key) != value for key, value in expected.items()):
        raise RegistryV107Blocked("OWNER_DECISION_SCOPE_INVALID")
    _validate_next_release_files(repo, source_root, scope, expected_number, predecessor_decision)
    refs = scope["evidence_sha256"]
    bound = {"release_package_sha256": refs["release_zip"]["sha256"],
        "release_manifest_sha256": refs["release_manifest"]["sha256"],
        "package_manifest_sha256": refs["package_manifest"]["sha256"],
        "source_inventory_sha256": refs["source_inventory"]["sha256"],
        "validation_report_sha256": refs["validation_report"]["sha256"],
        "accepted_prefix_proof_sha256": PREFIX_PROOF_SHA256}
    if any(scope.get(key) != value for key, value in bound.items()):
        raise RegistryV107Blocked("OWNER_DECISION_RELEASE_DIGEST_BINDING_INVALID")
    return decision, ref


def _make_events(decision: dict[str, Any], ref: dict[str, str], sequence: int,
                 previous: str) -> list[dict[str, Any]]:
    events = []
    for offset, kind in enumerate(EVENTS):
        seq = sequence + offset
        event_id = hashlib.sha256(f"{decision['decision_id']}:{seq}:{kind}".encode()).hexdigest()[:32]
        event = {"record_type": RECORD_TYPE, "registry_version": VERSION, "sequence": seq,
            "event_id": event_id, "event_type": kind, "gate_id": GATE, "parent_gate_id": PARENT_GATE,
            "next_admin_gate": NEXT_GATE if kind == "ADVANCE" else None, "decision_type": DECISION_TYPE,
            "decision": "APPROVE", "scope_class": "ADMINISTRATIVE_ONLY", "owner_identity": OWNER,
            "stable_owner_identifier": OWNER, "charter_sha256": CHARTER,
            "owner_decision_id": decision["decision_id"], "owner_decision_file": ref,
            "owner_decision_record_sha256": decision["record_sha256"],
            "evidence_sha256": decision["scope"]["evidence_sha256"],
            "release_id": decision["scope"]["release_id"],
            "release_number": decision["scope"]["release_number"],
            "live_production_authorized": False, "permit_issuance_authorized": False,
            "lease_activation_authorized": False, "reconstruction_authorized": False,
            "previous_record_sha256": previous, "record_sha256": None}
        event["record_sha256"] = digest(event)
        events.append(event); previous = event["record_sha256"]
    return events


def _verify_v107_group(repo: Path, source_root: Path, rows: list[tuple[int, str, Path]],
                       start: int, previous: str, expected_number: int,
                       predecessor_decision: dict[str, Any]) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    if len(rows) != len(EVENTS):
        raise RegistryV107Blocked("SUCCESSOR_RELEASE_GROUP_INCOMPLETE")
    decision = None; ref0 = None; accepted = []
    for offset, (sequence, event_id, path) in enumerate(rows):
        kind = EVENTS[offset]
        if sequence != start + offset or path.name != f"{sequence:08d}_{event_id}.json":
            raise RegistryV107Blocked("REGISTRY_SEQUENCE_OR_DUPLICATE_INVALID")
        raw = path.read_bytes()
        try:
            event = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryV107Blocked("REGISTRY_EVENT_CORRUPT") from exc
        if (raw != canonical(event) + b"\n" or event.get("record_type") != RECORD_TYPE or
            event.get("registry_version") != VERSION or event.get("sequence") != sequence or
            event.get("event_id") != event_id or event.get("event_type") != kind or
            event.get("previous_record_sha256") != previous or
            event.get("record_sha256") != digest({**event, "record_sha256": None}) or
            event.get("gate_id") != GATE or event.get("parent_gate_id") != PARENT_GATE or
            event.get("decision_type") != DECISION_TYPE or event.get("decision") != "APPROVE" or
            event.get("scope_class") != "ADMINISTRATIVE_ONLY" or event.get("owner_identity") != OWNER or
            event.get("stable_owner_identifier") != OWNER or event.get("charter_sha256") != CHARTER or
            event.get("live_production_authorized") is not False or
            event.get("permit_issuance_authorized") is not False or
            event.get("lease_activation_authorized") is not False or
            event.get("reconstruction_authorized") is not False):
            raise RegistryV107Blocked("REGISTRY_EVENT_BINDING_INVALID")
        if event.get("next_admin_gate") != (NEXT_GATE if kind == "ADVANCE" else None):
            raise RegistryV107Blocked("REGISTRY_GATE_TARGET_INVALID")
        ref = event.get("owner_decision_file")
        if offset == 0:
            if not isinstance(ref, dict):
                raise RegistryV107Blocked("OWNER_DECISION_REFERENCE_MISSING")
            decision_path = (repo / str(ref.get("path", ""))).resolve()
            decision, current_ref = _decision_and_ref(decision_path, repo, source_root,
                start - 1, previous, expected_number, predecessor_decision)
            if current_ref != ref or event.get("owner_decision_id") != decision.get("decision_id"):
                raise RegistryV107Blocked("OWNER_DECISION_REFERENCE_MISMATCH")
            ref0 = ref
        else:
            if decision is None or not isinstance(ref, dict):
                raise RegistryV107Blocked("OWNER_DECISION_REFERENCE_MISSING")
            decision_path = (repo / str(ref.get("path", ""))).resolve()
            current, current_ref = _owner_decision(decision_path, repo)
            if current != decision or current_ref != ref:
                raise RegistryV107Blocked("OWNER_DECISION_CHANGED_WITHIN_GATE")
        if decision is None or ref != ref0 or event.get("owner_decision_id") != decision.get("decision_id"):
            raise RegistryV107Blocked("OWNER_DECISION_CHANGED_WITHIN_GATE")
        if (event.get("release_id") != decision["scope"]["release_id"] or
            event.get("release_number") != expected_number or
            event.get("evidence_sha256") != decision["scope"]["evidence_sha256"]):
            raise RegistryV107Blocked("REGISTRY_RELEASE_EVIDENCE_BINDING_INVALID")
        if kind == "OWNER_DECISION" and event.get("owner_decision_record_sha256") != decision.get("record_sha256"):
            raise RegistryV107Blocked("OWNER_DECISION_EVENT_DIGEST_MISMATCH")
        accepted.append(event); previous = event["record_sha256"]
    return accepted, previous, decision


def _scan_release_groups(repo: Path, root: Path, source_root: Path):
    rows = v102._event_files(root)
    prefix = v106._verified_v108_prefix(repo, root, source_root)
    if len(rows) < V106_SEQUENCE:
        raise RegistryV107Blocked("ACCEPTED_V106_PREFIX_REQUIRED")
    events = list(prefix["events"]); releases = [prefix["successor_release_decision"]]
    previous = BASE_HEAD
    # The already accepted v105/v106 writer schemas are verified byte-for-byte
    # by their original implementation; this successor only owns new suffixes.
    for number, offset in ((109, 54), (110, 60)):
        group = rows[offset:offset + len(EVENTS)]
        verified, previous, decision = v106._verify_group(repo, source_root, group,
            offset + 1, previous, number)
        events.extend(verified); releases.append(decision)
    if len(events) != V106_SEQUENCE or previous != V106_HEAD:
        raise RegistryV107Blocked("ACCEPTED_V106_PREFIX_INVALID")
    suffix = rows[V106_SEQUENCE:]
    complete_count, _partial_count = divmod(len(suffix), len(EVENTS))
    partial = suffix[complete_count * len(EVENTS):]
    for index in range(complete_count):
        number = 111 + index
        start_offset = V106_SEQUENCE + index * len(EVENTS)
        group = rows[start_offset:start_offset + len(EVENTS)]
        verified, previous, decision = _verify_v107_group(repo, source_root, group,
            start_offset + 1, previous, number, releases[-1])
        events.extend(verified); releases.append(decision)
    partial = rows[V106_SEQUENCE + complete_count * len(EVENTS):]
    pending = sorted(root.glob(".pending-*.json"))
    if len(pending) > 1:
        raise RegistryV107Blocked("MULTIPLE_PENDING_RELEASE_EVENTS")
    return rows, events, releases, previous, 111 + complete_count, partial, pending


def verify_registry(registry_root: Path, *, repo: Path | None = None,
                    source_root: Path | None = None) -> dict[str, Any]:
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(registry_root).resolve(); source_root = Path(source_root or repo).resolve()
    _roots(repo, root)
    rows, events, releases, head, next_number, partial, pending = _scan_release_groups(repo, root, source_root)
    if partial or pending:
        raise RegistryV107Blocked("SUCCESSOR_RELEASE_LIFECYCLE_INCOMPLETE_OR_PENDING")
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    if root == canonical_root and any(d.get("scope", {}).get("fixture_only") is not False for d in releases[1:]):
        raise RegistryV107Blocked("FIXTURE_DECISION_IN_CANONICAL_REGISTRY")
    return {"event_count": len(events), "head_sha256": head, "active_gate": PARENT_GATE,
        "pending_write_count": 0, "release_accepted": len(releases) > 1, "events": events,
        "successor_release_decisions": releases,
        "latest_successor_release_decision": releases[-1] if len(releases) > 1 else None,
        "next_release_number": next_number}


def qualify_successor_release(registry_root: Path, decision_path: Path, *, repo: Path | None = None,
                              source_root: Path | None = None, live_authorized: bool = False,
                              inject=lambda _stage: None) -> dict[str, Any]:
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(registry_root).resolve(); source_root = Path(source_root or repo).resolve()
    _roots(repo, root)
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    if root == canonical_root and not live_authorized:
        raise RegistryV107Blocked("EXPLICIT_LIVE_REGISTRY_AUTHORIZATION_REQUIRED")
    import threading
    lock_path = root / ".writer-v107.lock"
    with v102._local_guard:
        lock = v102._local_locks.setdefault(str(root).casefold(), threading.RLock())
    with lock:
        stream = v102._lock(lock_path)
        try:
            rows, events, releases, head, expected_number, partial, pending = _scan_release_groups(repo, root, source_root)
            sequence = len(events)
            decision, _ = _owner_decision(Path(decision_path).resolve(), repo)
            fixture_only = root != canonical_root
            if decision.get("scope", {}).get("fixture_only") is not fixture_only:
                raise RegistryV107Blocked("OWNER_DECISION_FIXTURE_SCOPE_INVALID")
            for accepted in releases[1:]:
                if accepted.get("scope", {}).get("release_id") == decision.get("scope", {}).get("release_id"):
                    accepted_path = (repo / accepted["scope"].get("decision_path", "")).resolve()
                    if not accepted_path.is_file():
                        accepted_ref = next((e.get("owner_decision_file") for e in events
                            if e.get("event_type") == "OWNER_DECISION" and e.get("release_id") == accepted["scope"].get("release_id")), None)
                        accepted_path = (repo / str((accepted_ref or {}).get("path", ""))).resolve()
                    old, _ = _owner_decision(accepted_path, repo)
                    if old != decision:
                        raise RegistryV107Blocked("CONFLICTING_RELEASE_QUALIFICATION_EXISTS")
                    return {"status": "ALREADY_APPENDED", "event_count": sequence,
                        "head_sha256": head, "pending_write_count": 0}
            predecessor_decision = releases[-1]
            decision, ref = _decision_and_ref(Path(decision_path).resolve(), repo, source_root,
                sequence, head, expected_number, predecessor_decision)
            if decision["scope"].get("registry_sequence") != sequence or decision["scope"].get("registry_head_sha256") != head:
                raise RegistryV107Blocked("STALE_REGISTRY_HEAD")
            expected = _make_events(decision, ref, sequence + 1, head)
            if len(partial) >= len(EVENTS):
                raise RegistryV107Blocked("SUCCESSOR_RELEASE_SUFFIX_CONFLICT")
            for offset, row in enumerate(partial):
                seq, event_id, path = row
                if (seq != expected[offset]["sequence"] or event_id != expected[offset]["event_id"] or
                        path.read_bytes() != canonical(expected[offset]) + b"\n"):
                    raise RegistryV107Blocked("SUCCESSOR_RELEASE_SUFFIX_CONFLICT")
            next_index = len(partial)
            if pending:
                expected_event = expected[next_index] if next_index < len(expected) else None
                if (expected_event is None or pending[0].name != f".pending-{expected_event['event_id']}.json" or
                        pending[0].read_bytes() != canonical(expected_event) + b"\n"):
                    raise RegistryV107Blocked("PENDING_RELEASE_EVENT_NOT_AUTHORIZED")
            for event in expected[next_index:]:
                v102._publish(root, event, inject=inject)
            checked = verify_registry(root, repo=repo, source_root=source_root)
            return {"status": "APPENDED", "event_count": checked["event_count"],
                "head_sha256": checked["head_sha256"], "active_gate": checked["active_gate"],
                "pending_write_count": checked["pending_write_count"]}
        finally:
            v102._unlock(stream)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Append an exact owner-approved successor release qualification")
    parser.add_argument("operation", choices=("verify", "qualify-successor-release"))
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--decision", type=Path)
    parser.add_argument("--live-authorized", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.operation == "verify":
            result = verify_registry(args.registry, repo=args.repo, source_root=args.source_root)
        else:
            if args.decision is None:
                raise RegistryV107Blocked("OWNER_DECISION_REQUIRED")
            result = qualify_successor_release(args.registry, args.decision, repo=args.repo,
                source_root=args.source_root, live_authorized=args.live_authorized)
        print(json.dumps(result, sort_keys=True)); return 0
    except Exception as exc:
        print(json.dumps({"decision": "BLOCKED", "blocker": f"{type(exc).__name__}:{exc}"}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
