"""One-date June 27 successor entrypoint candidate.

This adapter admits no dates itself and never writes governance authority. It
validates a separately issued one-date permit and owner authorization, then
delegates lease admission, worker launch, reconstruction, publication, receipt,
accounting, checkpoint, and lease completion to the original v103 CLI.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any
import zstandard

# Support the governed direct-script CLI from the repository root. Keep this
# isolated successor separate from the accepted v104/v109 source bytes.
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tools.workflow.governance import signalforge_admin_registry_successor_v102 as registry
from tools.workflow.historical_replay import sustain103_exceptional_successor_interfaces_v101 as interfaces
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
from tools.workflow.historical_replay import sustain103_june27_exceptional_attempt_candidate_v100 as exception
from tools.workflow.historical_replay import sustain103_exceptional_successor_fixture_v100 as prefix_authority
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as successor_release
from tools.workflow.historical_replay import sustain103_june27_release_context_handoff_v111 as release_context_handoff

DATE = "2023-06-27"
ORIGINAL_ATTEMPT_ID = "b6d0a70da88a4888903ee5d6734b9158"
ORIGINAL_LEASE_ID = "2b50fecb297b4d40bceb468eda1d5284"
PARENT_PLAN_SHA256 = "b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c"
PREFIX_PROOF_SHA256 = "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a"
SOURCE_BINDINGS_SHA256 = "ff268c60785520caf0ad1089590ff6c593a50ccfb4bf7eb7e8a44edab85ff457"
EFFECTIVE_SOURCE_MAP_SHA256 = "a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4"
CHARTER = registry.CHARTER
FORMAT = "SUSTAIN103_JUNE27_ONE_DATE_SUCCESSOR_V111"
SHA = re.compile(r"^[0-9a-f]{64}$")
ATTEMPT_ID = re.compile(r"^[0-9a-f]{32}$")
REQUIRED_EXECUTION_SOURCES = (
    "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v111.py",
    "tools/workflow/historical_replay/sustain103_june27_release_context_handoff_v111.py",
    "tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v111.py",
    "tools/workflow/governance/signalforge_admin_registry_successor_v107.py",
    "tools/workflow/governance/signalforge_admin_registry_successor_v106.py",
    "tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v109.py",
    "tools/workflow/governance/signalforge_admin_registry_successor_v105.py",
    "tools/workflow/historical_replay/sustain103_qualified_source_transition_resolver_v100.py",
    "tools/workflow/historical_replay/sustain103_exceptional_successor_interfaces_v101.py",
    "tools/workflow/governance/signalforge_admin_registry_successor_v102.py",
    "tools/workflow/governance/signalforge_admin_decision_registry_v100.py",
    "tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py",
    "tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py",
    "tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py",
    "tools/workflow/historical_replay/production_configuration_qualification_v100.py",
    "tools/workflow/historical_replay/storage_governed_recovery_lifecycle_v100.py",
    "tools/workflow/historical_replay/storage_governed_publication_boundaries_v100.py",
    "tools/workflow/historical_replay/validate_production_recovery_execution_mode_v100.py",
    "tools/workflow/historical_replay/validate_two_group_storage_governed_recovery_canary_v100.py",
    "tools/workflow/historical_replay/sealed_failed_worker_reuse_v100.py",
    "tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py",
    "src/signalforge/runtime/storage_governed_extent_writer_v100.py",
    "src/signalforge/runtime/storage_governance_v100.py",
    "tools/workflow/historical_replay/sustain103_june27_exceptional_attempt_candidate_v100.py",
    "tools/workflow/historical_replay/sustain103_exceptional_successor_fixture_v100.py",
    "tools/workflow/historical_replay/failed_lease_source_compatibility_v100.py",
)


class OneDateBlocked(RuntimeError):
    pass


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_runtime_interpreter(repo: Path) -> None:
    """Require the repository venv used by controller and fresh_worker()."""
    repo = Path(repo).resolve()
    expected = (repo / ".venv/Scripts/python.exe").resolve()
    actual = Path(sys.executable).resolve()
    module_path = Path(zstandard.__file__).resolve()
    if (os.name != "nt" or actual != expected or
            not module_path.is_relative_to((repo / ".venv").resolve())):
        raise OneDateBlocked("REPOSITORY_VENV_INTERPRETER_REQUIRED")


def _read(path: Path, reason: str) -> dict[str, Any]:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise OneDateBlocked(reason)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OneDateBlocked(reason) from exc
    if not isinstance(value, dict):
        raise OneDateBlocked(reason)
    return value


def verify_exception_authority(registry_root: Path, *, repo: Path) -> dict[str, Any]:
    try:
        verified = successor_release.verify_registry(
            registry_root, repo=repo, source_root=repo)
    except Exception as exc:
        raise OneDateBlocked("ADMIN_REGISTRY_SUCCESSOR_INVALID") from exc
    if verified["active_gate"] != registry.GATE_ADMISSION or verified["pending_write_count"] != 0:
        raise OneDateBlocked("ADMIN_CANARY_ADMISSION_GATE_NOT_ACCEPTED")
    events = verified["events"]
    required = {
        registry.GATE_POLICY: "MARK_ACCEPTED",
        registry.GATE_SOURCE: "MARK_ACCEPTED",
        registry.GATE_EXCEPTION: "MARK_ACCEPTED",
    }
    for gate, terminal in required.items():
        if not any(event.get("gate_id") == gate and event.get("event_type") == terminal for event in events):
            raise OneDateBlocked("REQUIRED_ADMIN_GATE_NOT_ACCEPTED:" + gate)
    decisions = [event for event in events if event.get("gate_id") == registry.GATE_EXCEPTION and
                 event.get("event_type") == "OWNER_DECISION" and
                 event.get("decision_type") == "EXCEPTIONAL_ATTEMPT_AUTHORIZATION"]
    if len(decisions) != 1 or decisions[0].get("decision") != "APPROVE":
        raise OneDateBlocked("EXACT_EXCEPTION_DECISION_MISSING_OR_CONFLICTING")
    return {"registry_head_sha256": verified["head_sha256"],
            "registry_sequence": verified["event_count"],
            "exception_decision_event": decisions[0],
            "exception_decision_event_sha256": decisions[0]["record_sha256"]}


def verify_effective_source_authority(registry_root: Path, *, repo: Path) -> dict[str, Any]:
    try:
        mapping = successor_release.effective_source_map(
            registry_root=registry_root, repo=repo, source_root=repo)
    except Exception as exc:
        raise OneDateBlocked("QUALIFIED_SOURCE_TRANSITIONS_INVALID") from exc
    if (mapping.get("effective_map_sha256") != EFFECTIVE_SOURCE_MAP_SHA256 or
        mapping.get("production_authority_granted") is not False):
        raise OneDateBlocked("QUALIFIED_SOURCE_MAP_BINDING_MISMATCH")
    return mapping


def create_production_prefix_reference(*, repo: Path, storage_state_path: Path,
                                       destination: Path) -> dict[str, Any]:
    """Create a reference-only ancestry record under the successor batch output.

    It validates the existing physical proof and its receipts/manifests, but
    never copies accepted outputs or changes their original ownership.
    """
    repo = Path(repo).resolve()
    proof_path = (repo / prefix_authority.PROOF_RELATIVE).resolve()
    if sha(proof_path) != PREFIX_PROOF_SHA256:
        raise OneDateBlocked("ACCEPTED_PREFIX_PROOF_PHYSICAL_HASH_CHANGED")
    try:
        proof = _read(proof_path, "ACCEPTED_PREFIX_PROOF_INVALID")
        parent_path = Path(proof["parent_manifest_path"]).resolve()
        parent_envelope = _read(parent_path, "ACCEPTED_PREFIX_PARENT_INVALID")
        parent = parent_envelope.get("manifest", parent_envelope)
        source_pins = parent.get("plan", {}).get("source_pins")
        if (not isinstance(source_pins, dict) or len(source_pins) != 73 or
                digest(source_pins) != SOURCE_BINDINGS_SHA256):
            raise OneDateBlocked("ACCEPTED_PREFIX_SOURCE_BINDING_SET_INVALID")
        verified = interfaces.verify_prefix_evidence(repo_root=repo, proof_path=proof_path,
            source_pins=source_pins, storage_state_path=Path(storage_state_path))
    except OneDateBlocked:
        raise
    except Exception as exc:
        raise OneDateBlocked("ACCEPTED_PREFIX_PHYSICAL_EVIDENCE_INVALID") from exc
    entries = proof.get("entries", [])
    if len(entries) != 443 or entries[-1].get("date") != "2023-06-26":
        raise OneDateBlocked("ACCEPTED_PREFIX_DATE_BOUNDARY_INVALID")
    dates = [{key: row[key] for key in (
        "date", "batch_id", "batch_manifest_path", "batch_manifest_sha256", "batch_plan_sha256",
        "lease_id", "lease_record_sha256", "lease_archive_path", "lease_archive_file_sha256",
        "checkpoint_path", "checkpoint_file_sha256", "checkpoint_generation",
        "date_checkpoint_generation", "accounting_receipt_sha256", "bundle_path", "receipt_path",
        "receipt_sha256", "source_identity")}
        for row in entries]
    body = {
        "format": interfaces.REFERENCE_FORMAT,
        "classification": "INHERITED_COMPLETE_ACCEPTED_REFERENCE_ONLY",
        "proof_path": str(proof_path), "proof_sha256": verified["proof_sha256"],
        "prefix_sha256": verified["prefix_sha256"],
        "parent_plan_sha256": PARENT_PLAN_SHA256,
        "source_binding_count": 73, "source_bindings_sha256": SOURCE_BINDINGS_SHA256,
        "accepted_date_count": 443, "accepted_dates": [row["date"] for row in dates],
        "dates": dates, "accounting_owner": "ORIGINAL_ACCEPTED_LEASES",
        "successor_lease_owns_prefix": False,
        "successor_accounting_includes_prefix": False,
        "successor_checkpoint_contains_prefix": False,
        "outputs_copied": False, "sealed_payloads_rehashed": False,
        "reconstruction_executed": False,
        "referenced_control_records_verified": verified["referenced_control_records_verified"],
    }
    body["record_sha256"] = digest(body)
    envelope = {"prefix_reference": body, "sha256": digest(body)}
    target = Path(destination).resolve()
    if not target.is_relative_to(repo / "artifacts") or target.is_symlink():
        raise OneDateBlocked("PREFIX_REFERENCE_DESTINATION_INVALID")
    raw = canonical(envelope) + b"\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    pending = target.with_name("." + target.name + "." + envelope["sha256"] + ".pending")
    if target.exists():
        if target.read_bytes() != raw:
            raise OneDateBlocked("PREFIX_REFERENCE_CONFLICT")
        return {**envelope, "reused": True}
    if pending.exists():
        if pending.read_bytes() != raw:
            raise OneDateBlocked("PREFIX_REFERENCE_PENDING_CONFLICT")
    else:
        with pending.open("xb") as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    try:
        from tools.workflow.governance.signalforge_admin_decision_registry_v100 import _move_file_write_through
        _move_file_write_through(pending, target)
    except OSError as exc:
        if not target.is_file() or target.read_bytes() != raw:
            raise OneDateBlocked("PREFIX_REFERENCE_DURABLE_PUBLISH_FAILED") from exc
    if target.read_bytes() != raw:
        raise OneDateBlocked("PREFIX_REFERENCE_READBACK_MISMATCH")
    return {**envelope, "reused": False}


def bind_one_date_preflight(*, preflight_manifest_path: Path, registry_root: Path,
                            storage_state_path: Path, repo: Path,
                            controller_path: Path) -> dict[str, Any]:
    """Turn an ordinary, non-executed v103 one-date preflight into a scoped
    successor candidate manifest. This writes no lease and runs no worker.
    A separately recorded live authorization must bind the returned plan and
    permit digests before execute_one_date will launch the original controller.
    """
    repo = Path(repo).resolve()
    source_path = Path(preflight_manifest_path).resolve()
    try:
        if not source_path.is_relative_to(repo / "artifacts") or source_path.is_symlink():
            raise OneDateBlocked("PREFLIGHT_MANIFEST_PATH_INVALID")
    except ValueError as exc:
        raise OneDateBlocked("PREFLIGHT_MANIFEST_PATH_INVALID") from exc
    envelope = _read(source_path, "PREFLIGHT_MANIFEST_INVALID")
    manifest = envelope.get("manifest")
    if (not isinstance(manifest, dict) or envelope.get("sha256") != digest(manifest) or
        manifest.get("phase") != "PREFLIGHT_READY" or manifest.get("blockers") or
        manifest.get("plan_sha256") != digest(manifest.get("plan", {}))):
        raise OneDateBlocked("V103_PREFLIGHT_NOT_READY_OR_HASH_INVALID")
    plan = manifest["plan"]
    permit = plan.get("permit", {})
    if (plan.get("dates") != [DATE] or plan.get("limit") != 1 or
        permit.get("dates") != [DATE] or permit.get("scope") != "BOUNDED_BATCH" or
        permit.get("max_attempts") != 1 or permit.get("retry_dates") != [] or
        plan.get("permit_sha256") != digest(permit)):
        raise OneDateBlocked("V103_PREFLIGHT_NOT_EXACTLY_JUNE27")
    governed = verify_exception_authority(registry_root, repo=repo)
    event = governed["exception_decision_event"]
    event_path = (repo / event["owner_decision_file"]["path"]).resolve()
    owner = _read(event_path, "EXCEPTION_OWNER_DECISION_RECORD_INVALID")
    exception_scope = owner.get("scope", {})
    exception_attempt_id = exception_scope.get("exception_attempt_id")
    if (exception_scope.get("historical_date") != DATE or
        exception_scope.get("failed_attempt_id") != ORIGINAL_ATTEMPT_ID or
        exception_scope.get("failed_phase") != "UNKNOWN_PHASE" or
        exception_scope.get("ordinary_attempt_count") != 1 or
        exception_scope.get("max_attempts") != 1 or exception_scope.get("retry_dates") != []):
        raise OneDateBlocked("EXCEPTION_OWNER_DECISION_SCOPE_MISMATCH")
    proof_path = (repo / prefix_authority.PROOF_RELATIVE).resolve()
    proof = _read(proof_path, "ACCEPTED_PREFIX_PROOF_INVALID")
    parent_path = Path(proof.get("parent_manifest_path", "")).resolve()
    parent_envelope = _read(parent_path, "ACCEPTED_PREFIX_PARENT_INVALID")
    parent = parent_envelope.get("manifest", parent_envelope)
    historical_pins = parent.get("plan", {}).get("source_pins")
    if not isinstance(historical_pins, dict) or len(historical_pins) != 73 or digest(historical_pins) != SOURCE_BINDINGS_SHA256:
        raise OneDateBlocked("ACCEPTED_PREFIX_SOURCE_BINDING_SET_INVALID")
    prefix_target = source_path.parent / "accepted_prefix_reference_v110.json"
    mapping = verify_effective_source_authority(registry_root, repo=repo)
    prefix = create_production_prefix_reference(repo=repo, storage_state_path=storage_state_path,
                                                 destination=prefix_target)
    authorization_path = source_path.with_name("june27_live_continuation_authorization.json")
    permit.update({
        "controller_sha256": sha(Path(controller_path)),
        "controller_path": str(Path(controller_path).resolve()),
        "lineage_kind": "JUNE27_EXCEPTIONAL_SUCCESSOR_CANARY",
        "parent_plan_sha256": PARENT_PLAN_SHA256,
        "source_binding_count": 73, "source_bindings_sha256": SOURCE_BINDINGS_SHA256,
        "historical_source_bindings": historical_pins,
        "effective_source_map_sha256": EFFECTIVE_SOURCE_MAP_SHA256,
        "prefix_proof_sha256": PREFIX_PROOF_SHA256,
        "prefix_reference_sha256": prefix["sha256"],
        "original_failed_attempt_id": ORIGINAL_ATTEMPT_ID,
        "original_failed_lease_id": ORIGINAL_LEASE_ID,
        "original_attempt_history": {"attempt_id": ORIGINAL_ATTEMPT_ID, "attempts": 1,
            "state": "FAILED_BLOCKED", "max_attempts": 1, "retry_dates": []},
        "exception_attempt_id": exception_attempt_id,
        "exceptional_owner_decision_sha256": owner["record_sha256"],
        "exceptional_decision_event_sha256": event["record_sha256"],
        "governance_context": {"authorization_path": str(authorization_path.resolve()),
            "registry_root": str(Path(registry_root).resolve()),
            "prefix_reference_path": str(prefix_target.resolve())},
    })
    source_pins = plan.setdefault("source_pins", {})
    if not isinstance(source_pins, dict):
        raise OneDateBlocked("PREFLIGHT_SOURCE_PINS_INVALID")
    # Apply only source transitions that are independently present in the
    # accepted Gate536/Gate547 effective map. Preserve the historic 73-pin map
    # separately under historical_source_bindings above.
    for entry in mapping.get("effective_entries", []):
        relative = entry["path"]
        old_pin = entry["historical_sha256"]
        new_pin = entry["effective_sha256"]
        if relative in source_pins:
            if source_pins[relative] not in {old_pin, new_pin}:
                raise OneDateBlocked("UNAUTHORIZED_SOURCE_TRANSITION:" + relative)
            source_pins[relative] = new_pin
    for relative in REQUIRED_EXECUTION_SOURCES:
        source = (repo / relative).resolve()
        if repo not in source.parents or source.is_symlink() or not source.is_file():
            raise OneDateBlocked("REQUIRED_EXECUTION_SOURCE_MISSING:" + relative)
        source_pins[relative] = sha(source)
    plan["permit_sha256"] = digest(permit)
    manifest["plan_sha256"] = digest(plan)
    # Keep the original v103 preflight artifact immutable; write a distinct
    # candidate manifest through the existing durable control-file writer.
    destination = source_path.with_name("batch_manifest_june27_successor_v110.json")
    batch.__file__ = str(Path(controller_path).resolve())
    batch.save_manifest(destination, manifest)
    result = {"decision": "JUNE27_ONE_DATE_CANDIDATE_PREPARED_NOT_AUTHORIZED",
        "manifest_path": str(destination), "plan_sha256": manifest["plan_sha256"],
        "permit_sha256": digest(permit), "prefix_reference_path": str(prefix_target),
        "prefix_reference_sha256": prefix["sha256"],
        "date_scope": [DATE], "lease_created": False, "worker_launched": False,
        "historical_reconstruction_executed": False}
    return result


def validate_one_date_manifest(*, manifest_path: Path, plan_sha256: str,
                               authorization_path: Path, registry_root: Path,
                               prefix_reference_path: Path, repo: Path,
                               allowed_phases: tuple[str, ...] = ("PREFLIGHT_READY",)) -> dict[str, Any]:
    repo = Path(repo).resolve()
    path = Path(manifest_path).resolve()
    try:
        if not path.is_relative_to(repo / "artifacts") or path.is_symlink():
            raise OneDateBlocked("BATCH_MANIFEST_PATH_INVALID")
    except ValueError as exc:
        raise OneDateBlocked("BATCH_MANIFEST_PATH_INVALID") from exc
    envelope = _read(path, "BATCH_MANIFEST_INVALID")
    manifest = envelope.get("manifest")
    if not isinstance(manifest, dict) or envelope.get("sha256") != digest(manifest):
        raise OneDateBlocked("BATCH_MANIFEST_DIGEST_INVALID")
    plan = manifest.get("plan", {})
    permit = plan.get("permit", {})
    if (manifest.get("phase") not in allowed_phases or manifest.get("blockers") or
        manifest.get("plan_sha256") != plan_sha256 or digest(plan) != plan_sha256 or
        plan.get("dates") != [DATE] or plan.get("limit") != 1 or
        plan.get("permit_sha256") != digest(permit) or
        permit.get("dates") != [DATE] or permit.get("scope") != "BOUNDED_BATCH" or
        permit.get("max_attempts") != 1 or permit.get("retry_dates") != []):
        raise OneDateBlocked("HARD_JUNE27_ONLY_PLAN_OR_PERMIT_REQUIRED")
    verify_runtime_interpreter(repo)
    mapping = verify_effective_source_authority(registry_root, repo=repo)
    if (permit.get("expires_epoch", 0) <= int(time.time()) or
        permit.get("lineage_kind") != "JUNE27_EXCEPTIONAL_SUCCESSOR_CANARY" or
        permit.get("parent_plan_sha256") != PARENT_PLAN_SHA256 or
        permit.get("source_binding_count") != 73 or
        permit.get("source_bindings_sha256") != SOURCE_BINDINGS_SHA256 or
        permit.get("effective_source_map_sha256") != EFFECTIVE_SOURCE_MAP_SHA256 or
        permit.get("prefix_proof_sha256") != PREFIX_PROOF_SHA256 or
        permit.get("original_failed_attempt_id") != ORIGINAL_ATTEMPT_ID or
        permit.get("original_failed_lease_id") != ORIGINAL_LEASE_ID or
        not ATTEMPT_ID.fullmatch(str(permit.get("exception_attempt_id", ""))) or
        permit.get("exception_attempt_id") == ORIGINAL_ATTEMPT_ID or
        permit.get("original_attempt_history") != {
            "attempt_id": ORIGINAL_ATTEMPT_ID, "attempts": 1, "state": "FAILED_BLOCKED",
            "max_attempts": 1, "retry_dates": [],
        } or
        permit.get("exceptional_decision_event_sha256") is None):
        raise OneDateBlocked("CANARY_PERMIT_BINDINGS_INVALID")
    context = permit.get("governance_context")
    if (not isinstance(context, dict) or
        context.get("authorization_path") != str(Path(authorization_path).resolve()) or
        context.get("registry_root") != str(Path(registry_root).resolve()) or
        context.get("prefix_reference_path") != str(Path(prefix_reference_path).resolve())):
        raise OneDateBlocked("GOVERNANCE_CONTEXT_BINDING_INVALID")
    historical_source_bindings = permit.get("historical_source_bindings")
    if (not isinstance(historical_source_bindings, dict) or len(historical_source_bindings) != 73 or
        digest(historical_source_bindings) != SOURCE_BINDINGS_SHA256):
        raise OneDateBlocked("HISTORICAL_SOURCE_BINDING_SET_INVALID")
    if (plan.get("source_pins", {}).get("tools/workflow/historical_replay/sustain103_june27_one_date_successor_v111.py") !=
        sha(Path(__file__))):
        raise OneDateBlocked("ONE_DATE_ADAPTER_SOURCE_PIN_MISMATCH")
    for relative, expected in plan.get("source_pins", {}).items():
        source = (repo / relative).resolve()
        if repo not in source.parents or source.is_symlink() or not source.is_file() or sha(source) != expected:
            raise OneDateBlocked("SOURCE_BINDING_MISMATCH:" + relative)
    if any(relative not in plan.get("source_pins", {}) for relative in REQUIRED_EXECUTION_SOURCES):
        raise OneDateBlocked("REQUIRED_EXECUTION_SOURCE_BINDING_MISSING")
    auth = _read(authorization_path, "LIVE_AUTHORIZATION_INVALID")
    if auth.get("record_sha256") != digest({**auth, "record_sha256": None}):
        raise OneDateBlocked("LIVE_AUTHORIZATION_DIGEST_INVALID")
    auth_owner = auth.get("owner", {})
    auth_scope = auth.get("scope", {})
    controller_path = Path(str(permit.get("controller_path", ""))).resolve()
    if (repo not in controller_path.parents or controller_path.is_symlink() or
            not controller_path.is_file() or sha(controller_path) != permit.get("controller_sha256")):
        raise OneDateBlocked("ONE_DATE_CONTROLLER_PATH_BINDING_INVALID")
    if auth_scope.get("fixture_only") is True:
        temp_isolated = Path(os.environ.get("TEMP", os.environ.get("TMP", "C:/Temp"))).resolve() / ".isolated"
        fixture_roots = (repo / ".isolated", repo / "artifacts/current_run/.isolated",
                         repo / "artifacts/srjpf", temp_isolated)
        fixture_paths = (path, Path(authorization_path).resolve(), Path(registry_root).resolve(),
                         Path(prefix_reference_path).resolve(), controller_path)
        if any(not any(candidate == root or candidate.is_relative_to(root) for root in fixture_roots)
               for candidate in fixture_paths):
            raise OneDateBlocked("FIXTURE_AUTHORIZATION_OUTSIDE_ISOLATED_CONTEXT")
    if (auth.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
        auth_owner.get("full_identity") != "Tony Greener" or
        auth_owner.get("stable_owner_identifier") != "Tony Greener" or
        CHARTER not in auth_owner.get("role", "") or
        auth.get("decision_type") != "LIVE_PRODUCTION_CONTINUATION" or
        auth.get("decision") != "APPROVE" or
        auth_scope.get("operation") != "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY" or
        auth_scope.get("scope_class") != "LIVE_PRODUCTION_ONLY" or
        auth_scope.get("production_authority_granted") is not True or
        auth_scope.get("dates") != [DATE] or
        auth_scope.get("plan_sha256") != plan_sha256 or
        auth_scope.get("permit_sha256") != digest(permit) or
        auth_scope.get("exceptional_decision_event_sha256") != permit.get("exceptional_decision_event_sha256") or
        auth_scope.get("prefix_reference_sha256") != permit.get("prefix_reference_sha256") or
        auth_scope.get("effective_source_map_sha256") != EFFECTIVE_SOURCE_MAP_SHA256):
        raise OneDateBlocked("LIVE_AUTHORIZATION_SCOPE_MISMATCH")
    try:
        prefix = interfaces.verify_prefix_reference(Path(prefix_reference_path),
                                                     source_pins=historical_source_bindings)
    except Exception as exc:
        raise OneDateBlocked("ACCEPTED_PREFIX_REFERENCE_INVALID") from exc
    pref = prefix["prefix_reference"]
    if (prefix["sha256"] != permit.get("prefix_reference_sha256") or
        pref.get("accepted_date_count") != 443 or
        pref.get("accepted_dates", [])[-1:] != ["2023-06-26"] or
        pref.get("proof_sha256") != PREFIX_PROOF_SHA256 or
        pref.get("successor_lease_owns_prefix") is not False or
        pref.get("successor_accounting_includes_prefix") is not False or
        pref.get("successor_checkpoint_contains_prefix") is not False):
        raise OneDateBlocked("ACCEPTED_PREFIX_REFERENCE_BINDING_INVALID")
    governed = verify_exception_authority(registry_root, repo=repo)
    event = governed["exception_decision_event"]
    if (event.get("owner_decision_record_sha256") != permit.get("exceptional_owner_decision_sha256") or
        event.get("record_sha256") != permit.get("exceptional_decision_event_sha256")):
        raise OneDateBlocked("EXCEPTION_DECISION_PERMIT_MISMATCH")
    owner_record_path = (repo / event["owner_decision_file"]["path"]).resolve()
    owner_record = _read(owner_record_path, "EXCEPTION_OWNER_DECISION_RECORD_INVALID")
    if owner_record.get("scope", {}).get("exception_attempt_id") != permit.get("exception_attempt_id"):
        raise OneDateBlocked("EXCEPTION_ATTEMPT_IDENTITY_MISMATCH")
    return {"plan_sha256": plan_sha256, "permit_sha256": digest(permit),
            "date_scope": [DATE], "accepted_prefix_count": 443,
            "exception_event_sha256": event["record_sha256"],
            "production_acceptance_method": "original BatchController.execute -> ProductionRecoveryLifecycle.accept_production_date",
            "fixture_results_authorized_as_historical": False}


def execute_one_date(*, manifest_path: Path, plan_sha256: str, authorization_path: Path,
                     registry_root: Path, prefix_reference_path: Path, repo: Path,
                     live_authorized: bool, controller_script: Path | None = None,
                     env: dict[str, str] | None = None, timeout: int = 3600) -> dict[str, Any]:
    if not live_authorized:
        raise OneDateBlocked("EXPLICIT_LIVE_CONTINUATION_FLAG_REQUIRED")
    validation = validate_one_date_manifest(manifest_path=manifest_path, plan_sha256=plan_sha256,
        authorization_path=authorization_path, registry_root=registry_root,
        prefix_reference_path=prefix_reference_path, repo=repo)
    repo = Path(repo).resolve()
    controller = Path(controller_script or sys.argv[0]).resolve()
    manifest = _read(manifest_path, "BATCH_MANIFEST_INVALID")["manifest"]
    if (controller != Path(manifest["plan"]["permit"].get("controller_path", "")).resolve() or
            sha(controller) != manifest["plan"]["permit"]["controller_sha256"]):
        raise OneDateBlocked("ORIGINAL_V103_CONTROLLER_SOURCE_MISMATCH")
    command = [sys.executable, "-B", str(controller), "--controller", "--batch",
               str(Path(manifest_path).resolve()), "--plan-sha256", plan_sha256,
               "--authorization", str(Path(authorization_path).resolve()),
               "--registry", str(Path(registry_root).resolve()),
               "--prefix-reference", str(Path(prefix_reference_path).resolve()),
               "--repo", str(Path(repo).resolve())]
    completed = subprocess.run(command, cwd=repo, env=env, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    after = _read(manifest_path, "POST_RUN_MANIFEST_INVALID")["manifest"]
    if after.get("plan", {}).get("dates") != [DATE] or set(after.get("completed", {})) - {DATE}:
        raise OneDateBlocked("DATE_SCOPE_ESCAPE_AFTER_CONTROLLER")
    if completed.returncode == 0 and (after.get("phase") != "COMPLETE" or set(after.get("completed", {})) != {DATE}):
        raise OneDateBlocked("JUNE27_ACCEPTANCE_NOT_DURABLE")
    return {**validation, "returncode": completed.returncode,
            "phase": after.get("phase"), "completed_dates": sorted(after.get("completed", {})),
            "controller_output": completed.stdout[-4000:],
            "historical_acceptance_claimed": False}


def _install_exception_attempt_reservation() -> None:
    """Install a one-date, separately identified reservation on the v103 g.

    The inherited VolumeGovernance.reserve_date has no authorized-ID parameter.
    This narrow adapter preserves its transaction, expiry, scope, capacity, and
    max-attempt guards while writing the owner-authorized exception ID directly
    into the new lease's first attempt record. It never changes the legacy lease.
    """
    prior_factory = batch.ProductionVolumeGovernance
    prior_state_factory = batch.state_governance

    def bind(governance):
        if getattr(governance, "_june27_exception_reservation", False):
            return governance
        prior_reserve = governance.reserve_date

        def reserve(lease_id, date, *, retry=False):
            lease = governance.snapshot()["leases"].get(lease_id)
            permit = lease.get("permit", {}) if isinstance(lease, dict) else {}
            if permit.get("lineage_kind") != "JUNE27_EXCEPTIONAL_SUCCESSOR_CANARY":
                return prior_reserve(lease_id, date, retry=retry)
            if date != DATE or retry:
                raise OneDateBlocked("EXCEPTION_RESERVATION_DATE_OR_RETRY_INVALID")
            attempt_id = permit.get("exception_attempt_id")
            if not ATTEMPT_ID.fullmatch(str(attempt_id or "")) or attempt_id == ORIGINAL_ATTEMPT_ID:
                raise OneDateBlocked("EXCEPTION_ATTEMPT_ID_INVALID")
            with governance.transaction() as state:
                current = state["leases"][lease_id]
                active_permit = current["permit"]
                if (active_permit != permit or current["status"] not in ("ADMITTED", "BETWEEN_DATES") or
                    active_permit.get("dates") != [DATE] or active_permit.get("max_attempts") != 1 or
                    active_permit.get("retry_dates") != [] or active_permit.get("expires_epoch", 0) <= time.time() or
                    active_permit.get("original_attempt_history") != {
                        "attempt_id": ORIGINAL_ATTEMPT_ID, "attempts": 1, "state": "FAILED_BLOCKED",
                        "max_attempts": 1, "retry_dates": []}):
                    raise OneDateBlocked("EXCEPTION_RESERVATION_BINDING_INVALID")
                if any(row.get("attempt_id") == attempt_id
                       for other in state["leases"].values()
                       for row in other.get("dates", {}).values()):
                    raise OneDateBlocked("EXCEPTION_ATTEMPT_ID_ALREADY_USED")
                previous = current["dates"].get(date)
                count = (previous or {}).get("attempts", 0)
                if (current["active_date"] is not None or previous and previous.get("state") == "COMPLETE_ACCEPTED" or
                    count >= active_permit["max_attempts"] or count or
                    date not in active_permit["dates"]):
                    raise OneDateBlocked("EXCEPTION_ATTEMPT_LIMIT_OR_STATE_INVALID")
                governance._capacity(state)
                current["active_date"] = date
                current["status"] = "RUNNING"
                current["workers"] = []
                current["dates"][date] = {
                    "state": "RUNNING", "attempts": 1,
                    "start_allocated": current["allocated_bytes"],
                    "attempt_id": attempt_id,
                    "exceptional_lineage": {
                        "sequence": 1, "parent_attempt_id": ORIGINAL_ATTEMPT_ID,
                        "kind": "OWNER_AUTHORIZED_EXCEPTIONAL_ATTEMPT",
                    },
                }
                current["publication"] = None
            return attempt_id

        governance.reserve_date = reserve
        governance._june27_exception_reservation = True
        return governance

    def factory(*args, **kwargs):
        return bind(prior_factory(*args, **kwargs))

    def state_factory():
        return bind(prior_state_factory())

    batch.ProductionVolumeGovernance = factory
    batch.state_governance = state_factory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hard-bounded June 27 successor execution wrapper")
    parser.add_argument("operation", choices=("prepare", "execute", "controller", "worker"), nargs="?")
    parser.add_argument("--controller", dest="controller_flag", action="store_true")
    parser.add_argument("--worker", dest="worker_flag", action="store_true")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--batch", type=Path)
    parser.add_argument("--plan-sha256")
    parser.add_argument("--authorization", type=Path)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--prefix-reference", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--lease")
    parser.add_argument("--date")
    parser.add_argument("--live-authorized", action="store_true")
    args = parser.parse_args(argv)
    operation = args.operation
    if operation is None:
        if args.controller_flag and not args.worker_flag:
            operation = "controller"
        elif args.worker_flag and not args.controller_flag:
            operation = "worker"
    try:
        verify_runtime_interpreter(args.repo)
        # The public command validates before opening the original controller.
        if operation == "prepare":
            if not all((args.batch, args.registry, args.state)):
                raise OneDateBlocked("REQUIRED_PREPARATION_ARGUMENT_MISSING")
            result = bind_one_date_preflight(preflight_manifest_path=args.batch,
                registry_root=args.registry, storage_state_path=args.state,
                repo=args.repo, controller_path=Path(sys.argv[0]))
            print(json.dumps(result, sort_keys=True))
            return 0

        if operation == "execute":
            if not all((args.batch, args.plan_sha256, args.authorization, args.registry, args.prefix_reference)):
                raise OneDateBlocked("REQUIRED_EXECUTION_ARGUMENT_MISSING")
            result = execute_one_date(manifest_path=args.batch, plan_sha256=args.plan_sha256,
                authorization_path=args.authorization, registry_root=args.registry,
                prefix_reference_path=args.prefix_reference, repo=args.repo,
                live_authorized=args.live_authorized)
            print(json.dumps(result, sort_keys=True))
            return result["returncode"]

        if operation == "controller":
            if not all((args.batch, args.plan_sha256, args.authorization, args.registry, args.prefix_reference)):
                raise OneDateBlocked("REQUIRED_CONTROLLER_ARGUMENT_MISSING")
            release_context_handoff.bind_child_context(manifest_path=args.batch, plan_sha256=args.plan_sha256,
                authorization_path=args.authorization, registry_root=args.registry,
                prefix_reference_path=args.prefix_reference, repo=args.repo,
                allowed_phases=("PREFLIGHT_READY",), validator=validate_one_date_manifest,
                release_resolver=successor_release, batch_module=batch)
            manifest = _read(args.batch, "BATCH_MANIFEST_INVALID")["manifest"]
            controller = Path(sys.argv[0]).resolve()
            if (controller != Path(manifest["plan"]["permit"].get("controller_path", "")).resolve() or
                    sha(controller) != manifest["plan"]["permit"].get("controller_sha256")):
                raise OneDateBlocked("ONE_DATE_CONTROLLER_SOURCE_MISMATCH")
            _install_exception_attempt_reservation()
            batch.__file__ = str(controller)
            sys.argv = [str(controller), "--execute", "--batch", str(args.batch),
                        "--plan-sha256", args.plan_sha256]
            return batch.main()

        if operation != "worker":
            raise OneDateBlocked("EXECUTION_OPERATION_REQUIRED")
        # fresh_worker() invokes this same wrapper as the child executable.
        # Revalidate the exact immutable context before attach_worker() can run.
        if not all((args.batch, args.state, args.lease, args.date)):
            raise OneDateBlocked("REQUIRED_WORKER_ARGUMENT_MISSING")
        manifest = _read(args.batch, "BATCH_MANIFEST_INVALID")["manifest"]
        permit = manifest.get("plan", {}).get("permit", {})
        context = permit.get("governance_context", {})
        if args.date != DATE or args.date not in permit.get("dates", []):
            raise OneDateBlocked("WORKER_DATE_SCOPE_MISMATCH")
        release_context_handoff.bind_child_context(manifest_path=args.batch,
            plan_sha256=manifest.get("plan_sha256"),
            authorization_path=Path(context.get("authorization_path", "")),
            registry_root=Path(context.get("registry_root", "")),
            prefix_reference_path=Path(context.get("prefix_reference_path", "")),
            repo=args.repo, allowed_phases=("RUNNING",), validator=validate_one_date_manifest,
            release_resolver=successor_release, batch_module=batch)
        worker_path = Path(sys.argv[0]).resolve()
        if (worker_path != Path(permit.get("controller_path", "")).resolve() or
                sha(worker_path) != permit.get("controller_sha256")):
            raise OneDateBlocked("ONE_DATE_WORKER_SOURCE_MISMATCH")
        _install_exception_attempt_reservation()
        batch.__file__ = str(worker_path)
        worker_parser = argparse.ArgumentParser()
        worker_parser.add_argument("--worker", action="store_true")
        worker_parser.add_argument("--batch", type=Path, required=True)
        worker_parser.add_argument("--state", type=Path, required=True)
        worker_parser.add_argument("--lease", required=True)
        worker_parser.add_argument("--date", required=True)
        worker_args = worker_parser.parse_args(["--worker", "--batch", str(args.batch),
            "--state", str(args.state), "--lease", args.lease, "--date", args.date])
        return batch.worker(worker_args)
    except OneDateBlocked as exc:
        print(json.dumps({"decision": "BLOCKED", "blocker": str(exc)}, sort_keys=True))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
