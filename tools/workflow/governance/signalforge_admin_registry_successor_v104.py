"""One-shot complete-source qualification for the June 27 successor release.

This is an additive administrative successor. It leaves events 1-48 untouched,
verifies their immutable chain/evidence, and appends one six-event qualification
subgate. It grants no execution, lease, permit, or reconstruction authority.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import zipfile
from typing import Any

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as v102
from tools.workflow.governance import signalforge_admin_registry_successor_v103 as v103

OWNER = v103.OWNER
CHARTER = v103.CHARTER
BASE_SEQUENCE = 48
BASE_HEAD = "4422c31df44d836ccf0114333d5c0fe50c91e61ad9a66cb148543cd4f052a391"
PARENT_GATE = "ADMIN_SUSTAIN103_JUNE27_CANARY_ADMISSION_V100"
GATE = "ADMIN_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_SOURCE_QUALIFICATION_V100"
NEXT_GATE = PARENT_GATE
DATE = "2023-06-27"
BATCH_ID = "sustain103-june27-canary"
EXCEPTION_ATTEMPT_ID = "7762ceaa377644fd9b4ecda9a03e4f00"
ORIGINAL_ATTEMPT_ID = "b6d0a70da88a4888903ee5d6734b9158"
SOURCE_MAP_SHA256 = "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4"
PREFIX_PROOF_SHA256 = "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a"
RECORD_TYPE = "SIGNALFORGE_ADMIN_GOVERNANCE_EVENT_V104"
VERSION = "signalforge-admin-registry-v104-june27-successor-release"
DECISION_TYPE = "SOURCE_QUALIFICATION"
EVENTS = ("GATE_OPENED", "GATE_CLOSED", "GATE_DOCUMENTED", "OWNER_DECISION", "MARK_ACCEPTED", "ADVANCE")
SHA = re.compile(r"^[0-9a-f]{64}$")
DECISION_ID = re.compile(r"^SG-OWNER-SOURCEQUAL-SUSTAIN103-JUNE27-RELEASE-[0-9]{8}T[0-9]{6}Z-[A-F0-9]{12}$")
RELEASE_FORMAT = "SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V108"


class RegistryV104Blocked(RuntimeError):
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
        raise RegistryV104Blocked(code)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryV104Blocked(code) from exc
    if not isinstance(value, dict):
        raise RegistryV104Blocked(code)
    return value


def _archive_has_hash(archives: list[Path], relative: str, expected: str) -> bool:
    candidates = {relative.replace("\\", "/"), "snapshot/" + relative.replace("\\", "/")}
    for archive in archives:
        try:
            with zipfile.ZipFile(archive) as zf:
                for name in zf.namelist():
                    norm = name.replace("\\", "/")
                    if norm in candidates or norm.endswith("/snapshot/" + relative.replace("\\", "/")):
                        if hashlib.sha256(zf.read(name)).hexdigest() == expected:
                            return True
        except (OSError, zipfile.BadZipFile, KeyError):
            continue
    return False


def _verify_historical_evidence(repo: Path, decision: dict[str, Any]) -> None:
    scope = decision.get("scope", {})
    evidence = scope.get("evidence_sha256")
    if not isinstance(evidence, dict) or not evidence:
        raise RegistryV104Blocked("HISTORICAL_OWNER_EVIDENCE_MISSING")
    archives: list[Path] = []
    for relative, expected in evidence.items():
        if not isinstance(relative, str) or not SHA.fullmatch(str(expected)):
            raise RegistryV104Blocked("HISTORICAL_OWNER_EVIDENCE_SCHEMA_INVALID")
        path = (repo / relative).resolve()
        if repo not in path.parents or path.is_symlink() or not path.is_file():
            raise RegistryV104Blocked("HISTORICAL_OWNER_EVIDENCE_MISSING:" + relative)
        if relative.lower().endswith(".zip"):
            if sha(path) != expected:
                raise RegistryV104Blocked("HISTORICAL_OWNER_PACKAGE_HASH_MISMATCH:" + relative)
            archives.append(path)
    for relative, expected in evidence.items():
        path = (repo / relative).resolve()
        if sha(path) == expected:
            continue
        if not _archive_has_hash(archives, relative, expected):
            raise RegistryV104Blocked("HISTORICAL_OWNER_EVIDENCE_HASH_UNPROVEN:" + relative)


def _decision_record(path: Path, repo: Path) -> tuple[dict[str, Any], dict[str, str]]:
    path = Path(path).resolve()
    if repo not in path.parents:
        raise RegistryV104Blocked("OWNER_DECISION_OUTSIDE_REPOSITORY")
    record = _read(path, "OWNER_DECISION_INVALID")
    if (record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
        record.get("decision_type") != DECISION_TYPE or record.get("decision") != "APPROVE" or
        not DECISION_ID.fullmatch(str(record.get("decision_id", ""))) or
        record.get("record_sha256") != digest({**record, "record_sha256": None})):
        raise RegistryV104Blocked("OWNER_DECISION_IDENTITY_OR_DIGEST_INVALID")
    owner = record.get("owner", {})
    if (owner.get("full_identity") != OWNER or owner.get("stable_owner_identifier") != OWNER or
        CHARTER not in str(owner.get("role", ""))):
        raise RegistryV104Blocked("OWNER_IDENTITY_INVALID")
    return record, {"path": path.relative_to(repo).as_posix(), "sha256": sha(path)}


def _verify_release_files(repo: Path, source_root: Path, scope: dict[str, Any]) -> dict[str, Any]:
    refs = scope.get("evidence_sha256", {})
    required_names = {"release_zip", "release_manifest", "package_manifest", "source_inventory",
                      "comparison_inventory", "validation_report", "accepted_prefix_proof", "release_guide"}
    if set(refs) != required_names:
        raise RegistryV104Blocked("RELEASE_EVIDENCE_SET_INVALID")
    paths = {key: (repo / value["path"]).resolve() for key, value in refs.items()}
    for key, path in paths.items():
        if repo not in path.parents or path.is_symlink() or not path.is_file() or sha(path) != refs[key]["sha256"]:
            raise RegistryV104Blocked("RELEASE_EVIDENCE_HASH_MISMATCH:" + key)
    if refs["accepted_prefix_proof"]["sha256"] != PREFIX_PROOF_SHA256:
        raise RegistryV104Blocked("ACCEPTED_PREFIX_PROOF_BINDING_INVALID")
    manifest = _read(paths["release_manifest"], "RELEASE_MANIFEST_INVALID")
    if (manifest.get("format") != RELEASE_FORMAT or manifest.get("release_id") != "sustain103-june27-successor-runtime-v108" or
        manifest.get("historical_source_map_sha256") != SOURCE_MAP_SHA256 or
        manifest.get("scope") != {"batch_id": BATCH_ID, "dates": [DATE], "max_dates": 1,
                                   "exception_attempt_id": EXCEPTION_ATTEMPT_ID,
                                   "original_failed_attempt_id": ORIGINAL_ATTEMPT_ID,
                                   "stop_before": "2023-06-28"} or
        manifest.get("accepted_prefix", {}).get("proof_sha256") != PREFIX_PROOF_SHA256 or
        manifest.get("accepted_prefix", {}).get("accepted_date_count") != 443 or
        manifest.get("accepted_prefix", {}).get("successor_owns_outputs") is not False):
        raise RegistryV104Blocked("RELEASE_MANIFEST_SCOPE_INVALID")
    guide = paths["release_guide"].read_bytes()
    if b"No live recovery" not in guide or b"max-dates 1" not in guide or b"--live-authorized" not in guide:
        raise RegistryV104Blocked("RELEASE_GUIDE_SCOPE_INVALID")
    runtime_sources = manifest.get("runtime_sources")
    if not isinstance(runtime_sources, dict) or not runtime_sources:
        raise RegistryV104Blocked("RELEASE_SOURCE_INVENTORY_EMPTY")
    for relative, expected in runtime_sources.items():
        if (not isinstance(relative, str) or relative.startswith(("/", "\\")) or ".." in Path(relative).parts or
            not SHA.fullmatch(str(expected))):
            raise RegistryV104Blocked("RELEASE_SOURCE_INVENTORY_INVALID")
        source = (source_root / relative).resolve()
        if source_root.resolve() not in source.parents or source.is_symlink() or not source.is_file() or sha(source) != expected:
            raise RegistryV104Blocked("RELEASE_SOURCE_HASH_MISMATCH:" + relative)
    source_inventory = _read(paths["source_inventory"], "SOURCE_INVENTORY_INVALID")
    source_rows = source_inventory.get("sources")
    if (source_inventory.get("format") != "SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V108" or
        not isinstance(source_rows, list) or
        {row.get("path"): row.get("sha256") for row in source_rows if isinstance(row, dict)} != runtime_sources):
        raise RegistryV104Blocked("SOURCE_INVENTORY_MANIFEST_MISMATCH")
    package = _read(paths["package_manifest"], "PACKAGE_MANIFEST_INVALID")
    if (package.get("format") != "SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V108" or
        package.get("release_manifest_sha256") != sha(paths["release_manifest"])):
        raise RegistryV104Blocked("PACKAGE_MANIFEST_BINDING_INVALID")
    with zipfile.ZipFile(paths["release_zip"]) as zf:
        names = zf.namelist()
        if len(names) != len(set(names)) or "package_manifest.json" not in names:
            raise RegistryV104Blocked("RELEASE_ZIP_INVENTORY_INVALID")
        listed = package.get("payload_sha256")
        if not isinstance(listed, dict) or set(names) != set(listed) | {"package_manifest.json"}:
            raise RegistryV104Blocked("RELEASE_ZIP_PAYLOAD_SET_INVALID")
        for name, expected in listed.items():
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or hashlib.sha256(zf.read(name)).hexdigest() != expected:
                raise RegistryV104Blocked("RELEASE_ZIP_PAYLOAD_HASH_MISMATCH:" + name)
        embedded = json.loads(zf.read("package_manifest.json"))
        if embedded != package:
            raise RegistryV104Blocked("RELEASE_PACKAGE_MANIFEST_MISMATCH")
        if "release/release_manifest_v108.json" not in names or hashlib.sha256(zf.read("release/release_manifest_v108.json")).hexdigest() != sha(paths["release_manifest"]):
            raise RegistryV104Blocked("RELEASE_MANIFEST_ZIP_BINDING_MISMATCH")
        for relative, expected in runtime_sources.items():
            member = "snapshot/" + relative.replace("\\", "/")
            if member not in names or hashlib.sha256(zf.read(member)).hexdigest() != expected:
                raise RegistryV104Blocked("RELEASE_SOURCE_ZIP_BINDING_MISMATCH:" + relative)
    validation = _read(paths["validation_report"], "VALIDATION_REPORT_INVALID")
    if (validation.get("release_manifest_sha256") != sha(paths["release_manifest"]) or
        validation.get("release_package_sha256") != refs["release_zip"]["sha256"] or
        validation.get("result") != "PASS_ISOLATED_SUCCESSOR_RELEASE" or
        validation.get("passed") != validation.get("expected_tests") or validation.get("failed") != 0):
        raise RegistryV104Blocked("VALIDATION_REPORT_NOT_PASSING")
    comparison = _read(paths["comparison_inventory"], "COMPARISON_INVENTORY_INVALID")
    rows = comparison.get("comparisons")
    if (comparison.get("format") != "SUSTAIN103_JUNE27_PREDECESSOR_PIN_COMPARISON_V104" or
            comparison.get("count") != 109 or not isinstance(rows, list) or len(rows) != 109 or
            comparison.get("counts") != {"HISTORICAL_PIN_MATCH": 107, "QUALIFIED_SUCCESSOR_PIN": 2} or
            comparison.get("effective_source_map_sha256") != SOURCE_MAP_SHA256 or
            comparison.get("production_authority_granted") is not False):
        raise RegistryV104Blocked("PREDECESSOR_COMPARISON_INVENTORY_INVALID")
    seen: set[str] = set()
    counts = {"HISTORICAL_PIN_MATCH": 0, "QUALIFIED_SUCCESSOR_PIN": 0}
    exact_successors = {
        ("tests/test_production_recovery_execution_v100.py",
         "GATE536_QUALIFICATION_TEST_DEPENDENCY_ONLY",
         "181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595",
         "2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54"),
        ("src/signalforge/runtime/storage_governance_v100.py",
         "GATE547_EXACT_STORAGE_AMENDMENT",
         "5d38a1b2025695b96114a032e3c2f7683ce8aac7decbef4f3b6c9262c74eac5e",
         "4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e"),
    }
    actual_successors: set[tuple[str, str, str, str]] = set()
    with zipfile.ZipFile(paths["release_zip"]) as zf:
        members = set(zf.namelist())
        for row in rows:
            if not isinstance(row, dict):
                raise RegistryV104Blocked("PREDECESSOR_COMPARISON_ROW_INVALID")
            relative = str(row.get("path", "")).replace("\\", "/")
            classification = row.get("classification")
            historical = row.get("historical_sha256")
            physical = row.get("physical_sha256")
            authority = row.get("authority")
            if (not relative or relative.startswith("/") or ".." in Path(relative).parts or
                    relative in seen or not SHA.fullmatch(str(historical)) or
                    not SHA.fullmatch(str(physical))):
                raise RegistryV104Blocked("PREDECESSOR_COMPARISON_ROW_INVALID")
            seen.add(relative)
            member = "predecessor/" + relative
            if member not in members or hashlib.sha256(zf.read(member)).hexdigest() != physical:
                raise RegistryV104Blocked("PREDECESSOR_EVIDENCE_BYTES_MISMATCH:" + relative)
            if classification == "HISTORICAL_PIN_MATCH":
                if authority != "ORIGINAL_PIN" or historical != physical:
                    raise RegistryV104Blocked("HISTORICAL_PREDECESSOR_PIN_MISMATCH:" + relative)
                counts[classification] += 1
            elif classification == "QUALIFIED_SUCCESSOR_PIN":
                actual_successors.add((relative, str(authority), str(historical), str(physical)))
                counts[classification] += 1
            else:
                raise RegistryV104Blocked("UNAUTHORIZED_PREDECESSOR_CLASSIFICATION:" + relative)
    if (counts != {"HISTORICAL_PIN_MATCH": 107, "QUALIFIED_SUCCESSOR_PIN": 2} or
            actual_successors != exact_successors):
        raise RegistryV104Blocked("PREDECESSOR_AUTHORITY_CLASSIFICATION_INVALID")
    return {"manifest": manifest, "package_manifest": package, "source_root": str(source_root.resolve()),
            "release_zip_sha256": refs["release_zip"]["sha256"], "manifest_sha256": sha(paths["release_manifest"])}


def _validate_owner_scope(path: Path, repo: Path, source_root: Path) -> tuple[dict[str, Any], dict[str, str]]:
    decision, ref = _decision_record(path, repo)
    scope = decision.get("scope", {})
    expected = {"operation": "QUALIFY_SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE",
                "scope_class": "ADMINISTRATIVE_ONLY", "gate_id": GATE, "parent_gate_id": PARENT_GATE,
                "next_admin_gate": NEXT_GATE, "registry_sequence": BASE_SEQUENCE,
                "registry_head_sha256": BASE_HEAD, "batch_id": BATCH_ID, "dates": [DATE],
                "max_dates": 1, "exception_attempt_id": EXCEPTION_ATTEMPT_ID,
                "original_failed_attempt_id": ORIGINAL_ATTEMPT_ID,
                "effective_historical_source_map_sha256": SOURCE_MAP_SHA256,
                "production_authority_granted": False, "live_production_authorized": False,
                "permit_issuance_authorized": False, "lease_activation_authorized": False,
                "reconstruction_authorized": False}
    if any(scope.get(key) != value for key, value in expected.items()):
        raise RegistryV104Blocked("OWNER_DECISION_SCOPE_INVALID")
    release = _verify_release_files(repo, source_root, scope)
    refs = scope["evidence_sha256"]
    bound = {"release_package_sha256": refs["release_zip"]["sha256"],
             "release_manifest_sha256": refs["release_manifest"]["sha256"],
             "package_manifest_sha256": refs["package_manifest"]["sha256"],
             "source_inventory_sha256": refs["source_inventory"]["sha256"],
             "comparison_inventory_sha256": refs["comparison_inventory"]["sha256"],
             "validation_report_sha256": refs["validation_report"]["sha256"],
             "release_guide_sha256": refs["release_guide"]["sha256"]}
    if any(scope.get(key) != value for key, value in bound.items()):
        raise RegistryV104Blocked("OWNER_DECISION_RELEASE_DIGEST_BINDING_INVALID")
    if scope.get("predecessor_controller_sha256") != "5dbd2487bf7a38b3f3ed1a05e93fa6999cdea233690e82d92ceb1c9ecfce0067":
        raise RegistryV104Blocked("OWNER_DECISION_PREDECESSOR_CONTROLLER_INVALID")
    return decision, ref


def _verify_events(repo: Path, rows: list[tuple[int, str, Path]], start_sequence: int,
                   previous: str, decision_validator) -> tuple[list[dict[str, Any]], str, dict[str, Any] | None]:
    accepted: list[dict[str, Any]] = []
    owner_decision = None
    for offset, (sequence, event_id, path) in enumerate(rows):
        if offset >= len(EVENTS) or sequence != start_sequence + offset or path.name != f"{sequence:08d}_{event_id}.json":
            raise RegistryV104Blocked("REGISTRY_SEQUENCE_OR_DUPLICATE_INVALID")
        try:
            raw = path.read_bytes(); event = json.loads(raw)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryV104Blocked("REGISTRY_EVENT_CORRUPT") from exc
        kind = EVENTS[offset]
        if (raw != canonical(event) + b"\n" or event.get("record_type") != RECORD_TYPE or
            event.get("registry_version") != VERSION or event.get("sequence") != sequence or
            event.get("event_id") != event_id or event.get("event_type") != kind or
            event.get("previous_record_sha256") != previous or
            event.get("record_sha256") != digest({**event, "record_sha256": None}) or
            event.get("gate_id") != GATE or event.get("parent_gate_id") != PARENT_GATE or
            event.get("decision_type") != DECISION_TYPE or event.get("decision") != "APPROVE" or
            event.get("scope_class") != "ADMINISTRATIVE_ONLY" or event.get("owner_identity") != OWNER or
            event.get("stable_owner_identifier") != OWNER or event.get("charter_sha256") != CHARTER or
            event.get("live_production_authorized") is not False or event.get("permit_issuance_authorized") is not False or
            event.get("lease_activation_authorized") is not False or event.get("reconstruction_authorized") is not False):
            raise RegistryV104Blocked("REGISTRY_EVENT_BINDING_INVALID")
        target = NEXT_GATE if kind == "ADVANCE" else None
        if event.get("next_admin_gate") != target:
            raise RegistryV104Blocked("REGISTRY_GATE_TARGET_INVALID")
        ref = event.get("owner_decision_file", {})
        if kind == "GATE_OPENED":
            decision_path = None
            if not isinstance(ref, dict) or not ref.get("path"):
                raise RegistryV104Blocked("OWNER_DECISION_REFERENCE_MISSING")
            decision_path = (repo / ref["path"]).resolve()
            owner_decision, current_ref = decision_validator(decision_path)
            if current_ref != ref or event.get("owner_decision_id") != owner_decision.get("decision_id"):
                raise RegistryV104Blocked("OWNER_DECISION_REFERENCE_MISMATCH")
        elif owner_decision is None:
            raise RegistryV104Blocked("OWNER_DECISION_EVENT_ORDER_INVALID")
        else:
            if ref != accepted[0].get("owner_decision_file") or event.get("owner_decision_id") != owner_decision.get("decision_id"):
                raise RegistryV104Blocked("OWNER_DECISION_CHANGED_WITHIN_GATE")
        if kind == "OWNER_DECISION":
            if event.get("owner_decision_record_sha256") != owner_decision.get("record_sha256"):
                raise RegistryV104Blocked("OWNER_DECISION_EVENT_DIGEST_MISMATCH")
        accepted.append(event); previous = event["record_sha256"]
    return accepted, previous, owner_decision


def _verify_legacy_43_48(repo: Path, root: Path, rows: list[tuple[int, str, Path]], previous: str) -> tuple[list[dict[str, Any]], str]:
    # The accepted V103 verifier is tied to its then-current controller. Verify
    # event history here against immutable event/decision hashes and package
    # snapshots, without rewriting that historical decision or source identity.
    if len(rows) != 6:
        raise RegistryV104Blocked("ACCEPTED_48_EVENT_PREFIX_REQUIRED")
    chain: list[dict[str, Any]] = []
    decision = None
    ref0 = None
    for i, (sequence, event_id, path) in enumerate(rows):
        if sequence != 43 + i:
            raise RegistryV104Blocked("HISTORICAL_EVENT_SEQUENCE_INVALID")
        raw = path.read_bytes(); event = json.loads(raw)
        if (raw != v103.canonical(event) + b"\n" or event.get("sequence") != sequence or
            event.get("event_id") != event_id or event.get("record_type") != v103.RECORD_TYPE or
            event.get("registry_version") != v103.REGISTRY_VERSION or
            event.get("event_type") != v103.EVENTS[i] or event.get("previous_record_sha256") != previous or
            event.get("record_sha256") != v103.digest({**event, "record_sha256": None}) or
            event.get("gate_id") != v103.GATE or event.get("parent_gate_id") != PARENT_GATE or
            event.get("decision_type") != v103.DECISION_TYPE or event.get("decision") != "APPROVE" or
            event.get("owner_identity") != OWNER or event.get("stable_owner_identifier") != OWNER or
            event.get("charter_sha256") != CHARTER or event.get("scope_class") != "ADMINISTRATIVE_ONLY" or
            event.get("live_production_authorized") is not False or event.get("permit_issuance_authorized") is not False or
            event.get("lease_activation_authorized") is not False):
            raise RegistryV104Blocked("HISTORICAL_EVENT_CHAIN_INVALID")
        ref = event.get("owner_decision_file", {})
        decision_path = (repo / str(ref.get("path", ""))).resolve()
        if repo not in decision_path.parents or decision_path.is_symlink() or not decision_path.is_file() or sha(decision_path) != ref.get("sha256"):
            raise RegistryV104Blocked("HISTORICAL_OWNER_DECISION_REFERENCE_INVALID")
        current = _read(decision_path, "HISTORICAL_OWNER_DECISION_INVALID")
        if (current.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
            current.get("decision_type") != v103.DECISION_TYPE or current.get("decision") != "APPROVE" or
            current.get("decision_id") != event.get("owner_decision_id") or
            current.get("record_sha256") != v103.digest({**current, "record_sha256": None}) or
            current.get("record_sha256") != event.get("owner_decision_record_sha256") or
            current.get("scope", {}).get("evidence_sha256") != event.get("evidence_sha256")):
            raise RegistryV104Blocked("HISTORICAL_OWNER_DECISION_BINDING_INVALID")
        if decision is None:
            decision = current; ref0 = ref
            scope = current.get("scope", {})
            transition = scope.get("source_transition", {})
            if (scope.get("registry_sequence") != 42 or scope.get("registry_head_sha256") != v103.BASE_HEAD or
                scope.get("batch_id") != BATCH_ID or scope.get("dates") != [DATE] or scope.get("max_dates") != 1 or
                scope.get("effective_source_map_sha256") != SOURCE_MAP_SHA256 or
                transition.get("path") != v103.CONTROLLER or
                transition.get("previous_sha256") != v103.OLD_CONTROLLER_SHA256 or
                transition.get("successor_sha256") != "5dbd2487bf7a38b3f3ed1a05e93fa6999cdea233690e82d92ceb1c9ecfce0067"):
                raise RegistryV104Blocked("HISTORICAL_V103_SCOPE_INVALID")
            _verify_historical_evidence(repo, current)
        elif current != decision or ref != ref0:
            raise RegistryV104Blocked("HISTORICAL_OWNER_DECISION_CHANGED")
        if event.get("next_admin_gate") != (PARENT_GATE if i == 5 else None):
            raise RegistryV104Blocked("HISTORICAL_GATE_ADVANCE_INVALID")
        chain.append(event); previous = event["record_sha256"]
    if previous != BASE_HEAD:
        raise RegistryV104Blocked("ACCEPTED_48_EVENT_HEAD_MISMATCH")
    return chain, previous


def verify_registry(registry_root: Path, *, repo: Path | None = None,
                    source_root: Path | None = None) -> dict[str, Any]:
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(registry_root).resolve()
    source_root = (source_root or repo).resolve()
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    isolated_roots = ((repo / "artifacts/current_run/.isolated").resolve(), (repo / "artifacts/srjpf").resolve())
    if root != canonical_root and not any(base == root or base in root.parents for base in isolated_roots):
        raise RegistryV104Blocked("REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED")
    base = v103._base42(repo, root)
    rows = v102._event_files(root)
    if len(rows) < 48:
        raise RegistryV104Blocked("ACCEPTED_48_EVENT_PREFIX_REQUIRED")
    legacy, head = _verify_legacy_43_48(repo, root, rows[42:48], base["head_sha256"])
    if len(rows) == 48:
        pending = sorted(root.glob(".pending-*.json"))
        if pending:
            raise RegistryV104Blocked("PENDING_APPEND_REQUIRES_EXACT_RECOVERY")
        return {"event_count": 48, "head_sha256": head, "active_gate": PARENT_GATE,
                "pending_write_count": 0, "release_accepted": False,
                "events": base["events"] + legacy}
    if len(rows) != 48 + len(EVENTS):
        raise RegistryV104Blocked("SUCCESSOR_RELEASE_LIFECYCLE_INCOMPLETE_OR_DUPLICATE")
    pending = sorted(root.glob(".pending-*.json"))
    if pending:
        raise RegistryV104Blocked("PENDING_APPEND_REQUIRES_EXACT_RECOVERY")
    def validator(path):
        decision, ref = _validate_owner_scope(path, repo, source_root)
        return decision, ref
    new_events, head, decision = _verify_events(repo, rows[48:], 49, head, validator)
    if decision is None:
        raise RegistryV104Blocked("SUCCESSOR_RELEASE_OWNER_DECISION_MISSING")
    return {"event_count": 54, "head_sha256": head, "active_gate": PARENT_GATE,
            "pending_write_count": 0, "release_accepted": True,
            "events": base["events"] + legacy + new_events,
            "successor_release_decision": decision}


def _events_for(decision: dict[str, Any], decision_ref: dict[str, str]) -> list[dict[str, Any]]:
    result = []; previous = BASE_HEAD
    for offset, kind in enumerate(EVENTS):
        sequence = BASE_SEQUENCE + 1 + offset
        event_id = hashlib.sha256(f"{decision['decision_id']}:{sequence}:{kind}".encode()).hexdigest()[:32]
        event = {"record_type": RECORD_TYPE, "registry_version": VERSION, "sequence": sequence,
                 "event_id": event_id, "event_type": kind, "gate_id": GATE,
                 "parent_gate_id": PARENT_GATE, "next_admin_gate": NEXT_GATE if kind == "ADVANCE" else None,
                 "decision_type": DECISION_TYPE, "decision": "APPROVE", "scope_class": "ADMINISTRATIVE_ONLY",
                 "owner_identity": OWNER, "stable_owner_identifier": OWNER, "charter_sha256": CHARTER,
                 "owner_decision_id": decision["decision_id"], "owner_decision_file": decision_ref,
                 "owner_decision_record_sha256": decision["record_sha256"],
                 "evidence_sha256": decision["scope"]["evidence_sha256"],
                 "exception_attempt_id": EXCEPTION_ATTEMPT_ID,
                 "original_failed_attempt_id": ORIGINAL_ATTEMPT_ID,
                 "live_production_authorized": False, "permit_issuance_authorized": False,
                 "lease_activation_authorized": False, "reconstruction_authorized": False,
                 "previous_record_sha256": previous, "record_sha256": None}
        event["record_sha256"] = digest(event); result.append(event); previous = event["record_sha256"]
    return result


def qualify_successor_release(registry_root: Path, decision_path: Path, *, repo: Path | None = None,
                              source_root: Path | None = None, live_authorized: bool = False,
                              inject=lambda _stage: None) -> dict[str, Any]:
    repo = (repo or Path(__file__).resolve().parents[3]).resolve()
    root = Path(registry_root).resolve(); source_root = (source_root or repo).resolve()
    canonical_root = (repo / "workflow/governance/decision_registry_v100").resolve()
    isolated_roots = ((repo / "artifacts/current_run/.isolated").resolve(), (repo / "artifacts/srjpf").resolve())
    is_live = root == canonical_root
    if root != canonical_root and not any(base == root or base in root.parents for base in isolated_roots):
        raise RegistryV104Blocked("REGISTRY_ROOT_NOT_CANONICAL_OR_ISOLATED")
    if is_live and not live_authorized:
        raise RegistryV104Blocked("EXPLICIT_LIVE_REGISTRY_AUTHORIZATION_REQUIRED")
    if not root.is_dir():
        raise RegistryV104Blocked("EXISTING_REGISTRY_REQUIRED")
    decision, decision_ref = _validate_owner_scope(Path(decision_path), repo, source_root)
    import threading
    lock_path = root / ".writer-v104.lock"
    with v102._local_guard:
        lock = v102._local_locks.setdefault(str(root).casefold(), threading.RLock())
    with lock:
        stream = v102._lock(lock_path)
        try:
            locked, locked_ref = _validate_owner_scope(Path(decision_path), repo, source_root)
            if locked != decision or locked_ref != decision_ref:
                raise RegistryV104Blocked("OWNER_DECISION_CHANGED_DURING_LOCK_ACQUISITION")
            rows = v102._event_files(root)
            if len(rows) == 48 + len(EVENTS):
                current = verify_registry(root, repo=repo, source_root=source_root)
                if current.get("successor_release_decision") != decision:
                    raise RegistryV104Blocked("CONFLICTING_RELEASE_QUALIFICATION_EXISTS")
                return {"status": "ALREADY_APPENDED", "event_count": 54,
                        "head_sha256": current["head_sha256"], "pending_write_count": 0}
            if len(rows) < BASE_SEQUENCE or len(rows) > BASE_SEQUENCE + len(EVENTS):
                raise RegistryV104Blocked("STALE_REGISTRY_HEAD")
            base = v103._base42(repo, root)
            legacy, verified_head = _verify_legacy_43_48(repo, root, rows[42:48], base["head_sha256"])
            if verified_head != BASE_HEAD:
                raise RegistryV104Blocked("STALE_REGISTRY_HEAD")
            expected = _events_for(decision, decision_ref)
            committed = rows[BASE_SEQUENCE:]
            for i, row in enumerate(committed):
                seq, event_id, path = row
                if i >= len(expected) or seq != expected[i]["sequence"] or event_id != expected[i]["event_id"] or path.read_bytes() != canonical(expected[i]) + b"\n":
                    raise RegistryV104Blocked("SUCCESSOR_RELEASE_SUFFIX_CONFLICT")
            pending = sorted(root.glob(".pending-*.json"))
            if len(pending) > 1:
                raise RegistryV104Blocked("MULTIPLE_PENDING_RELEASE_EVENTS")
            if pending:
                idx = len(committed)
                if idx >= len(expected) or pending[0].name != f".pending-{expected[idx]['event_id']}.json" or pending[0].read_bytes() != canonical(expected[idx]) + b"\n":
                    raise RegistryV104Blocked("PENDING_RELEASE_EVENT_NOT_AUTHORIZED")
            for event in expected[len(committed):]:
                v102._publish(root, event, inject=inject)
            checked = verify_registry(root, repo=repo, source_root=source_root)
            return {"status": "APPENDED", "event_count": checked["event_count"],
                    "head_sha256": checked["head_sha256"], "active_gate": checked["active_gate"],
                    "pending_write_count": checked["pending_write_count"]}
        finally:
            v102._unlock(stream)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Append the bounded June 27 successor release source decision")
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
                raise RegistryV104Blocked("OWNER_DECISION_REQUIRED")
            result = qualify_successor_release(args.registry, args.decision, repo=args.repo,
                source_root=args.source_root, live_authorized=args.live_authorized)
        print(json.dumps(result, sort_keys=True)); return 0
    except RegistryV104Blocked as exc:
        print(json.dumps({"decision": "BLOCKED", "blocker": str(exc)}, sort_keys=True)); return 2


if __name__ == "__main__":
    raise SystemExit(main())
