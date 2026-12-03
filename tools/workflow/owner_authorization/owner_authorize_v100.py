"""Interactive, owner-operated serialization for already governed decisions.

This utility never infers consent from chat, identity of the invoking process,
or an existing draft. Production mode requires a real console, direct owner
attestation, two distinct decision confirmations, current evidence checks,
and explicit confirmation before preserving/replacing malformed destinations.
Fixture mode is confined to a marked repository .isolated directory and can
never write to the canonical authorization paths.
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid
from typing import Any

from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as v111
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v112 as v112
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as resolver

ROOT = Path(__file__).resolve().parents[3]
CHARTER_SHA256 = "c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f"
CHARTER_PATH = "docs/recovery/signalforge_single_owner_governance_charter_v100.md"
ADOPTION_PATH = "artifacts/current_run/signalforge_single_owner_governance_charter_v100/charter_adoption_decision_v101.json"
PREPARATION = Path("artifacts/current_run/sustain103_v112_june27_preparation")
BATCH_DIR = PREPARATION / "batches/sustain103-june27-canary"
MANIFEST_REL = BATCH_DIR / "batch_manifest_june27_successor_v110.json"
PREFIX_REL = BATCH_DIR / "accepted_prefix_reference_v110.json"
PREFLIGHT_REL = BATCH_DIR / "preflight_manifest.json"
PERMIT_REL = PREPARATION / "permit_issuance_decision_v100.json"
LIVE_REL = BATCH_DIR / "june27_live_continuation_authorization.json"
TEMPLATE_EVIDENCE = PREPARATION / "invalid_owner_authorization_evidence"
INVALID_DESTINATIONS = {
    "permit": {
        "sha256": "da570470b01687731b7935458103290d1b9d2477a1643d566b92e27de269a6f5",
        "preserved": TEMPLATE_EVIDENCE / "invalid_permit_powershell_text.txt",
    },
    "live": {
        "sha256": "450596b8a71921df4724f0c007e2f6f97ab01de63d685dfbcc0c2069faaff793",
        "preserved": TEMPLATE_EVIDENCE / "invalid_live_powershell_text.txt",
    },
}
DATE = "2023-06-27"
HARD_STOP = "2023-06-28"
EXPECTED_OPERATION = "RUN_SUSTAIN103_JUNE27_EXCEPTIONAL_CANARY"
TECH_REVIEW_REL = Path("artifacts/current_run/sustain103_v112_source_qualification_v100/technical_review_v112.md")
GIB = 1024 ** 3


class OwnerAuthorizationBlocked(RuntimeError):
    pass


def canonical(value: Any) -> bytes:
    return v111.canonical(value)


def digest(value: Any) -> str:
    return v111.digest(value)


def sha_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_json(path: Path, code: str) -> dict[str, Any]:
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise OwnerAuthorizationBlocked(code)
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OwnerAuthorizationBlocked(code) from exc
    if not isinstance(value, dict):
        raise OwnerAuthorizationBlocked(code)
    return value


def write_exclusive_durable(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def atomic_move_no_replace_write_through(source: Path, destination: Path) -> None:
    """Publish a complete sibling file atomically without replacing a name."""
    source, destination = Path(source), Path(destination)
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        move = kernel.MoveFileExW
        move.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32)
        move.restype = ctypes.c_int
        # MOVEFILE_WRITE_THROUGH only; intentionally omit REPLACE_EXISTING.
        if not move(str(source), str(destination), 0x00000008):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.rename(source, destination)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def verify_adoption(repo: Path) -> dict[str, Any]:
    charter = repo / CHARTER_PATH
    adoption_path = repo / ADOPTION_PATH
    if sha_file(charter) != CHARTER_SHA256:
        raise OwnerAuthorizationBlocked("ADOPTED_CHARTER_HASH_MISMATCH")
    adoption = read_json(adoption_path, "CHARTER_ADOPTION_RECORD_INVALID")
    if adoption.get("record_sha256") != digest({**adoption, "record_sha256": None}):
        raise OwnerAuthorizationBlocked("CHARTER_ADOPTION_DIGEST_INVALID")
    adopted_owner = adoption.get("owner", {})
    if (adoption.get("status") != "ADOPTED_PROSPECTIVE" or
            adoption.get("decision") != "APPROVE" or
            adoption.get("charter", {}).get("sha256") != CHARTER_SHA256 or
            not adopted_owner.get("full_identity") or
            adopted_owner.get("full_identity") != adopted_owner.get("stable_owner_identifier")):
        raise OwnerAuthorizationBlocked("CHARTER_ADOPTION_AUTHORITY_MISMATCH")
    return adoption


def _is_fixture_path(path: Path, repo: Path) -> bool:
    path = Path(path).resolve()
    allowed = (repo / "artifacts/current_run/.isolated").resolve()
    try:
        return path == allowed or path.is_relative_to(allowed)
    except ValueError:
        return False


def _fixture_context(root: Path, repo: Path) -> dict[str, Any]:
    root = Path(root).resolve()
    if not _is_fixture_path(root, repo):
        raise OwnerAuthorizationBlocked("FIXTURE_ROOT_OUTSIDE_ISOLATED_ARTIFACTS")
    marker = read_json(root / "owner_authorization_fixture_v100.json", "FIXTURE_MARKER_REQUIRED")
    if (marker.get("record_type") != "SIGNALFORGE_OWNER_AUTHORIZATION_FIXTURE" or
            marker.get("fixture_only") is not True or
            marker.get("fixture_id") != root.name):
        raise OwnerAuthorizationBlocked("FIXTURE_MARKER_INVALID")
    spec = read_json(root / "action_context.json", "FIXTURE_ACTION_CONTEXT_INVALID")
    paths = {key: (root / value).resolve() for key, value in spec.get("paths", {}).items()}
    required = {"manifest", "prefix", "preflight", "registry", "permit_destination", "live_destination",
                "permit_preserved", "live_preserved", "controller"}
    if set(paths) != required or any(not _is_fixture_path(p, repo) for p in paths.values()):
        raise OwnerAuthorizationBlocked("FIXTURE_PATH_SCOPE_INVALID")
    if paths["permit_destination"] == (repo / PERMIT_REL).resolve() or paths["live_destination"] == (repo / LIVE_REL).resolve():
        raise OwnerAuthorizationBlocked("FIXTURE_CANONICAL_DESTINATION_FORBIDDEN")
    expected = spec.get("replaceable_sha256", {})
    if set(expected) != {"permit", "live"} or any(not re.fullmatch(r"[0-9a-f]{64}", str(x)) for x in expected.values()):
        raise OwnerAuthorizationBlocked("FIXTURE_DESTINATION_BINDING_INVALID")
    return {"repo": repo, "fixture_only": True, "root": root, "paths": paths,
            "replaceable_sha256": expected, "test_capacity": spec.get("test_capacity")}


def _production_context(repo: Path) -> dict[str, Any]:
    return {"repo": repo, "fixture_only": False, "root": repo / PREPARATION / "owner_authorization_publication_v100",
            "paths": {"manifest": repo / MANIFEST_REL, "prefix": repo / PREFIX_REL,
                      "preflight": repo / PREFLIGHT_REL,
                      "registry": Path(v112.resolver.__file__).resolve().parents[3] / "workflow/governance/decision_registry_v100",
                      "permit_destination": repo / PERMIT_REL, "live_destination": repo / LIVE_REL,
                      "permit_preserved": repo / INVALID_DESTINATIONS["permit"]["preserved"],
                      "live_preserved": repo / INVALID_DESTINATIONS["live"]["preserved"],
                      "controller": repo / "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v112.py"},
            "replaceable_sha256": {k: v["sha256"] for k, v in INVALID_DESTINATIONS.items()}}


def _validate_context(ctx: dict[str, Any]) -> dict[str, Any]:
    repo: Path = ctx["repo"]
    adoption = verify_adoption(repo)
    paths = ctx["paths"]
    envelope = read_json(paths["manifest"], "PREPARED_MANIFEST_INVALID")
    manifest = envelope.get("manifest")
    if not isinstance(manifest, dict) or envelope.get("sha256") != digest(manifest):
        raise OwnerAuthorizationBlocked("PREPARED_MANIFEST_DIGEST_INVALID")
    plan = manifest.get("plan")
    permit = plan.get("permit") if isinstance(plan, dict) else None
    if not isinstance(plan, dict) or not isinstance(permit, dict):
        raise OwnerAuthorizationBlocked("PREPARED_PLAN_INVALID")
    plan_hash = digest(plan)
    if (manifest.get("plan_sha256") != plan_hash or plan.get("dates") != [DATE] or plan.get("limit") != 1 or
            plan.get("permit_sha256") != digest(permit) or permit.get("dates") != [DATE] or
            permit.get("max_attempts") != 1 or permit.get("retry_dates") != [] or
            permit.get("lineage_kind") != "JUNE27_EXCEPTIONAL_SUCCESSOR_CANARY" or
            permit.get("expires_epoch", 0) <= int(dt.datetime.now(dt.timezone.utc).timestamp())):
        raise OwnerAuthorizationBlocked("PREPARED_SCOPE_OR_PERMIT_EXPIRY_INVALID")
    if manifest.get("phase") != "PREFLIGHT_READY" or manifest.get("selected_dates") != [DATE]:
        raise OwnerAuthorizationBlocked("PREFLIGHT_NOT_READY_FOR_SINGLE_DATE")
    preflight = read_json(paths["preflight"], "PREFLIGHT_EVIDENCE_INVALID")
    preflight_body = preflight.get("manifest", preflight)
    if (preflight.get("sha256") != digest(preflight_body) or
            preflight_body.get("phase") != "PREFLIGHT_READY" or
            preflight_body.get("selected_dates") != [DATE]):
        raise OwnerAuthorizationBlocked("PREFLIGHT_EVIDENCE_NOT_READY")
    governance = permit.get("governance_context", {})
    if (Path(governance.get("authorization_path", "")).resolve() != paths["live_destination"].resolve() or
            Path(governance.get("registry_root", "")).resolve() != paths["registry"].resolve() or
            Path(governance.get("prefix_reference_path", "")).resolve() != paths["prefix"].resolve()):
        raise OwnerAuthorizationBlocked("PREPARED_GOVERNANCE_LOCATOR_MISMATCH")

    try:
        verified_registry = resolver.verify_registry(paths["registry"], repo=repo, source_root=repo)
        effective_map = resolver.effective_source_map(registry_root=paths["registry"], repo=repo, source_root=repo)
        exception = v111.verify_exception_authority(paths["registry"], repo=repo)
    except Exception as exc:
        raise OwnerAuthorizationBlocked("ACCEPTED_AUTHORITY_VERIFICATION_FAILED:" + str(exc)) from exc
    if (verified_registry.get("pending_write_count") != 0 or
            verified_registry.get("active_gate") != resolver.registry_v107.PARENT_GATE or
            effective_map.get("effective_map_sha256") != permit.get("effective_source_map_sha256") or
            effective_map.get("effective_map_sha256") != v111.EFFECTIVE_SOURCE_MAP_SHA256):
        raise OwnerAuthorizationBlocked("ACCEPTED_REGISTRY_OR_SOURCE_MAP_MISMATCH")
    runtime_sources = effective_map.get("successor_release_source_map", {}).get("runtime_sources", {})
    if not isinstance(runtime_sources, dict) or len(runtime_sources) != 53:
        raise OwnerAuthorizationBlocked("ACCEPTED_V112_RUNTIME_SOURCE_INVENTORY_INVALID")
    for relative, expected_hash in runtime_sources.items():
        source = (repo / relative).resolve()
        if (repo not in source.parents or source.is_symlink() or not source.is_file() or
                sha_file(source) != expected_hash):
            raise OwnerAuthorizationBlocked("ACCEPTED_V112_RUNTIME_SOURCE_MISMATCH:" + str(relative))
    source_pins = plan.get("source_pins")
    if not isinstance(source_pins, dict) or not set(v111.REQUIRED_EXECUTION_SOURCES) <= set(source_pins):
        raise OwnerAuthorizationBlocked("PREPARED_PLAN_SOURCE_INVENTORY_INCOMPLETE")
    for relative, expected_hash in source_pins.items():
        source = (repo / relative).resolve()
        if (repo not in source.parents or source.is_symlink() or not source.is_file() or
                sha_file(source) != expected_hash):
            raise OwnerAuthorizationBlocked("PREPARED_PLAN_SOURCE_PIN_MISMATCH:" + str(relative))
    event = exception.get("exception_decision_event", {})
    if (event.get("record_sha256") != permit.get("exceptional_decision_event_sha256") or
            event.get("owner_decision_record_sha256") != permit.get("exceptional_owner_decision_sha256")):
        raise OwnerAuthorizationBlocked("EXCEPTIONAL_AUTHORITY_BINDING_MISMATCH")

    prefix = v111.interfaces.verify_prefix_reference(paths["prefix"],
                                                     source_pins=permit["historical_source_bindings"])
    if (prefix.get("sha256") != permit.get("prefix_reference_sha256") or
            prefix.get("prefix_reference", {}).get("accepted_date_count") != 443 or
            prefix.get("prefix_reference", {}).get("successor_lease_owns_prefix") is not False or
            prefix.get("prefix_reference", {}).get("successor_accounting_includes_prefix") is not False):
        raise OwnerAuthorizationBlocked("ACCEPTED_PREFIX_REFERENCE_MISMATCH")

    controller_hash = sha_file(paths["controller"])
    if controller_hash != permit.get("controller_sha256"):
        raise OwnerAuthorizationBlocked("ACCEPTED_CONTROLLER_HASH_MISMATCH")
    if not ctx["fixture_only"]:
        v111.verify_runtime_interpreter(repo)
        # This is the existing read-only admission capacity API. It snapshots
        # storage governance and calculates admission headroom; it never admits.
        batch = v112.batch
        governance_state = batch.state_governance()
        before_state_hash = sha_file(governance_state.state_path)
        capacity = batch.capacity_evidence(governance_state, admitting=True)
        after_state_hash = sha_file(governance_state.state_path)
        if before_state_hash != after_state_hash:
            raise OwnerAuthorizationBlocked("CAPACITY_CHECK_MUTATED_GOVERNANCE_STATE")
        if not capacity.get("capacity_passed"):
            raise OwnerAuthorizationBlocked("CURRENT_STORAGE_CAPACITY_INSUFFICIENT")
        state = governance_state.snapshot()
        original_lease_id = permit.get("original_failed_lease_id")
        original_lease = state.get("leases", {}).get(original_lease_id)
        original_date = (original_lease or {}).get("dates", {}).get(DATE, {})
        if (not isinstance(original_lease, dict) or original_lease.get("status") != "FAILED_BLOCKED" or
                original_date.get("state") != "FAILED_BLOCKED" or original_date.get("attempts") != 1 or
                permit.get("original_attempt_history") != {"attempt_id": permit.get("original_failed_attempt_id"),
                    "attempts": 1, "state": "FAILED_BLOCKED", "max_attempts": 1, "retry_dates": []}):
            raise OwnerAuthorizationBlocked("ORIGINAL_FAILED_ATTEMPT_HISTORY_MISMATCH")
        process_identity = batch.process_identity
        for identity in [original_lease.get("owner"), *original_lease.get("workers", [])]:
            if not isinstance(identity, dict) or not isinstance(identity.get("pid"), int):
                raise OwnerAuthorizationBlocked("ORIGINAL_FAILED_PROCESS_IDENTITY_MALFORMED")
            try:
                observed = process_identity(identity["pid"])
            except Exception as exc:
                raise OwnerAuthorizationBlocked("PROCESS_OWNERSHIP_CANNOT_BE_VERIFIED") from exc
            if observed is not None:
                raise OwnerAuthorizationBlocked("ORIGINAL_FAILED_OWNER_OR_WORKER_PROCESS_STILL_LIVE")
        conflicting = [lease_id for lease_id, l in state.get("leases", {}).items()
                       if lease_id != original_lease_id and
                       (DATE in l.get("dates", {}) or l.get("run_id") == permit.get("run_id"))]
        if conflicting:
            raise OwnerAuthorizationBlocked("CONFLICTING_SUCCESSOR_LEASE_EXISTS")
        storage_state_sha256 = sha_file(governance_state.state_path)
        if storage_state_sha256 != before_state_hash:
            raise OwnerAuthorizationBlocked("CAPACITY_CHECK_MUTATED_GOVERNANCE_STATE")
        capacity_summary = {"capacity_passed": True, "available_bytes": capacity["available_bytes"],
                            "required_free_bytes": capacity["required_free_bytes"],
                            "hard_floor_bytes": capacity["hard_floor_bytes"],
                            "reserve_bytes": capacity["reserve_bytes"], "conflicting_leases": 0}
    else:
        capacity_summary = ctx.get("test_capacity")
        storage_state_sha256 = None
        if not isinstance(capacity_summary, dict) or capacity_summary.get("fixture_only") is not True:
            raise OwnerAuthorizationBlocked("FIXTURE_CAPACITY_EVIDENCE_REQUIRED")

    tech_review = repo / TECH_REVIEW_REL
    if not tech_review.is_file() or tech_review.is_symlink():
        raise OwnerAuthorizationBlocked("V112_TECHNICAL_REVIEW_EVIDENCE_MISSING")
    return {"adoption": adoption, "registry": verified_registry, "source_map": effective_map,
            "exception": exception, "manifest_envelope": envelope, "manifest": manifest,
            "plan": plan, "permit": permit, "plan_sha256": plan_hash,
            "permit_sha256": digest(permit), "manifest_file_sha256": sha_file(paths["manifest"]),
            "prefix_file_sha256": sha_file(paths["prefix"]), "prefix_reference_sha256": prefix["sha256"],
            "preflight_file_sha256": sha_file(paths["preflight"]), "controller_sha256": controller_hash,
            "registry_head_sha256": verified_registry["head_sha256"],
            "registry_sequence": verified_registry["event_count"],
            "technical_review_sha256": sha_file(tech_review),
            "adoption_file_sha256": sha_file(repo / ADOPTION_PATH),
            "charter_sha256": CHARTER_SHA256,
            "exception_event_sha256": event["record_sha256"],
            "effective_source_map_sha256": effective_map["effective_map_sha256"],
            "release_id": effective_map.get("successor_release_id"),
            "release_zip_sha256": effective_map.get("successor_release_source_map", {}).get("release_zip_sha256"),
            "source_inventory_sha256": effective_map.get("successor_release_source_map", {}).get("source_inventory_sha256"),
            "release_manifest_sha256": effective_map.get("successor_release_source_map", {}).get("release_manifest_sha256"),
            "installed_source_count": len(runtime_sources),
            "action_operation": EXPECTED_OPERATION,
            "permit_operation": "ISSUE_PREPARED_SUCCESSOR_PERMIT_FOR_JUNE27_CANARY",
            "dates": list(plan["dates"]), "max_dates": plan["limit"],
            "hard_stop_before": HARD_STOP,
            "capacity": capacity_summary, "storage_state_sha256": storage_state_sha256,
            "fixture_only": ctx["fixture_only"]}


def _base_scope(ctx: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any]:
    paths = ctx["paths"]
    date = evidence["dates"][0]
    refs = [{"path": str(paths[key].resolve()), "sha256": evidence[hash_key]}
            for key, hash_key in (("manifest", "manifest_file_sha256"),
                                  ("prefix", "prefix_file_sha256"),
                                  ("preflight", "preflight_file_sha256"))]
    refs.extend([{"path": str(paths["registry"].resolve()), "sha256": evidence["registry_head_sha256"]},
                 {"path": CHARTER_PATH, "sha256": evidence["charter_sha256"]},
                 {"path": ADOPTION_PATH, "sha256": evidence["adoption_file_sha256"]}])
    return {"operation": evidence["action_operation"], "scope_class": "LIVE_PRODUCTION_ONLY",
            "artifact_paths": [item["path"] for item in refs],
            "source_sha256": {"runtime_release_package": evidence["release_zip_sha256"],
                              "effective_source_map": evidence["effective_source_map_sha256"],
                              "source_inventory": evidence["source_inventory_sha256"],
                              "release_manifest": evidence["release_manifest_sha256"],
                              "installed_source_count": evidence["installed_source_count"],
                              "v112_controller": evidence["controller_sha256"]},
            "evidence": refs,
            "limits_and_exclusions": ["June 27 only; one date; hard stop before June 28.",
                                      "No retries or later dates.",
                                      "443 accepted prefix dates remain reference-only.",
                                      "No phase-journal activation or Stage 14.",
                                      "All production guards and original acceptance validators remain required."],
            "dates": list(evidence["dates"]), "max_dates": evidence["max_dates"],
            "hard_stop_before": evidence["hard_stop_before"],
            "plan_sha256": evidence["plan_sha256"], "permit_sha256": evidence["permit_sha256"],
            "exceptional_decision_event_sha256": evidence["exception_event_sha256"],
            "exceptional_owner_decision_sha256": evidence["permit"].get("exceptional_owner_decision_sha256"),
            "prefix_reference_sha256": evidence["prefix_reference_sha256"],
            "effective_source_map_sha256": evidence["effective_source_map_sha256"],
            "runtime_release_id": evidence["release_id"],
            "runtime_release_zip_sha256": evidence["release_zip_sha256"],
            "exception_attempt_id": evidence["permit"].get("exception_attempt_id"),
            "original_failed_attempt_id": evidence["permit"].get("original_failed_attempt_id"),
            "original_failed_lease_id": evidence["permit"].get("original_failed_lease_id"),
            "original_attempt_history": evidence["permit"].get("original_attempt_history"),
            "source_binding_count": evidence["permit"].get("source_binding_count"),
            "source_bindings_sha256": evidence["permit"].get("source_bindings_sha256"),
            "registry_sequence": evidence["registry_sequence"],
            "registry_head_sha256": evidence["registry_head_sha256"],
            "prepared_manifest_path": str(paths["manifest"].resolve()),
            "prepared_manifest_sha256": evidence["manifest_file_sha256"],
            "prefix_reference_path": str(paths["prefix"].resolve()),
            "prefix_reference_file_sha256": evidence["prefix_file_sha256"],
            "accepted_prefix_count": 443,
            "capacity_check": evidence["capacity"],
            "storage_state_sha256": evidence["storage_state_sha256"],
            "permit_descriptor_expires_epoch": evidence["permit"].get("expires_epoch"),
            "permit_issuance_authorized": False, "production_authority_granted": False,
            "lease_activation_authorized": False, "fixture_only": ctx["fixture_only"],
            "phase_journal_activation_authorized": False,
            "june28_or_later_authorized": False, "stage14_authorized": False}


def build_decision(*, ctx: dict[str, Any], evidence: dict[str, Any],
                   decision_type: str, decision: str, owner: dict[str, str], rationale: str,
                   permit_record_physical_sha256: str | None = None,
                   decided_at_utc: str | None = None) -> dict[str, Any]:
    if decision_type not in ("PERMIT_ISSUANCE", "LIVE_PRODUCTION_CONTINUATION") or decision not in ("APPROVE", "REJECT"):
        raise OwnerAuthorizationBlocked("DECISION_TYPE_OR_VALUE_INVALID")
    scope = _base_scope(ctx, evidence)
    if decision_type == "PERMIT_ISSUANCE":
        scope.update({"operation": evidence["permit_operation"],
                      "permit_issuance_authorized": decision == "APPROVE",
                      "production_authority_granted": False,
                      "permit_descriptor_path": str(ctx["paths"]["manifest"].resolve()),
                      "permit_descriptor_sha256": evidence["permit_sha256"]})
    else:
        scope.update({"permit_issuance_authorized": False,
                      "production_authority_granted": decision == "APPROVE",
                      "permit_issuance_decision_path": str(ctx["paths"]["permit_destination"].resolve()),
                      "permit_issuance_decision_sha256": permit_record_physical_sha256})
        if not permit_record_physical_sha256 or not re.fullmatch(r"[0-9a-f]{64}", permit_record_physical_sha256):
            raise OwnerAuthorizationBlocked("PERMIT_DECISION_PHYSICAL_HASH_REQUIRED")
        if decision == "APPROVE" and not evidence.get("permit_decision_approved"):
            raise OwnerAuthorizationBlocked("LIVE_APPROVAL_REQUIRES_SEPARATE_APPROVED_PERMIT_DECISION")
    record = {"record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION", "record_version": "v100",
              "decision_id": "SG-OWNER-" + decision_type + "-" + uuid.uuid4().hex,
              "decision_type": decision_type, "decision": decision,
              "owner": {"full_identity": owner["full_identity"],
                        "stable_owner_identifier": owner["stable_owner_identifier"],
                        "authority": "SYSTEM_OWNER under adopted charter SHA-256 " + CHARTER_SHA256,
                        "role": "SYSTEM_OWNER; sole owner under adopted charter SHA-256 " + CHARTER_SHA256},
              "decided_at_utc": decided_at_utc or utc_now(), "scope": scope,
              "validation": {"commands": ["owner_authorize.ps1 -Action June27Canary",
                                            "accepted v112 read-only source/manifest/prefix/registry validation"],
                             "interpreter": str(Path(sys.executable).resolve()) + " " + sys.version.split()[0],
                             "automated_result_sha256": evidence["preflight_file_sha256"],
                             "separate_technical_review_sha256": evidence["technical_review_sha256"]},
              "rationale": rationale.strip(), "supersedes_decision_id": None,
              "record_sha256": None}
    record["record_sha256"] = digest(record)
    validate_owner_record(record, fixture=ctx["fixture_only"], expected_owner=owner)
    return record


def validate_owner_record(record: dict[str, Any], *, fixture: bool,
                          expected_owner: dict[str, str] | None = None) -> None:
    expected = digest({**record, "record_sha256": None})
    owner = record.get("owner", {})
    scope = record.get("scope", {})
    identity_ok = (bool(owner.get("full_identity")) and
                   owner.get("full_identity") == owner.get("stable_owner_identifier"))
    if expected_owner is not None:
        identity_ok = (owner.get("full_identity") == expected_owner.get("full_identity") and
                       owner.get("stable_owner_identifier") == expected_owner.get("stable_owner_identifier"))
    try:
        decided = dt.datetime.fromisoformat(str(record.get("decided_at_utc", "")).replace("Z", "+00:00"))
        timestamp_ok = decided.tzinfo is not None and str(record.get("decided_at_utc", "")).endswith("Z")
    except ValueError:
        timestamp_ok = False
    if (record.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
            record.get("record_version") != "v100" or not record.get("decision_id") or
            record.get("decision_type") not in ("PERMIT_ISSUANCE", "LIVE_PRODUCTION_CONTINUATION") or
            record.get("decision") not in ("APPROVE", "REJECT") or
            not identity_ok or
            CHARTER_SHA256 not in owner.get("authority", "") or CHARTER_SHA256 not in owner.get("role", "") or
            not timestamp_ok or
            not record.get("rationale", "").strip() or record.get("supersedes_decision_id") is not None or
            record.get("record_sha256") != expected or
            not isinstance(scope.get("dates"), list) or not scope.get("dates") or
            scope.get("max_dates") != len(scope.get("dates", [])) or
            not isinstance(scope.get("hard_stop_before"), str) or
            scope.get("fixture_only") is not fixture or
            scope.get("june28_or_later_authorized") is not False or
            scope.get("stage14_authorized") is not False or
            scope.get("phase_journal_activation_authorized") is not False):
        raise OwnerAuthorizationBlocked("OWNER_DECISION_SCHEMA_OR_BINDING_INVALID")
    if record["decision_type"] == "LIVE_PRODUCTION_CONTINUATION":
        if (scope.get("scope_class") != "LIVE_PRODUCTION_ONLY" or
                not isinstance(scope.get("operation"), str) or not scope.get("operation") or
                scope.get("production_authority_granted") is not (record["decision"] == "APPROVE")):
            raise OwnerAuthorizationBlocked("LIVE_DECISION_SCOPE_INVALID")
    elif (scope.get("permit_issuance_authorized") is not (record["decision"] == "APPROVE") or
          scope.get("production_authority_granted") is not False or
          scope.get("lease_activation_authorized") is not False):
        raise OwnerAuthorizationBlocked("PERMIT_DECISION_SCOPE_INVALID")


def _prompt(prompt: str, input_fn=input) -> str:
    value = input_fn(prompt).strip()
    if not value:
        raise OwnerAuthorizationBlocked("OWNER_INPUT_CANCELLED_OR_EMPTY")
    return value


def _collect_owner(adoption: dict[str, Any], *, input_fn=input) -> dict[str, str]:
    expected_identity = adoption["owner"]["full_identity"]
    expected_identifier = adoption["owner"]["stable_owner_identifier"]
    print("Owner identity is not inferred from Windows, Git, chat, or this command.")
    full = _prompt("Enter your full identity exactly as recorded by the adopted charter: ", input_fn)
    stable = _prompt("Enter your stable owner identifier: ", input_fn)
    if full != expected_identity or stable != expected_identifier:
        raise OwnerAuthorizationBlocked("OWNER_IDENTITY_ATTESTATION_MISMATCH")
    return {"full_identity": full, "stable_owner_identifier": stable}


def _decision_input(kind: str, *, input_fn=input) -> tuple[str, str, str]:
    print(f"Review the {kind} decision summary above. This is a separate human decision.")
    answer = _prompt(f"Type exactly APPROVE {kind} or REJECT {kind}: ", input_fn)
    if answer not in (f"APPROVE {kind}", f"REJECT {kind}"):
        raise OwnerAuthorizationBlocked("EXPLICIT_DECISION_PHRASE_REQUIRED:" + kind)
    rationale = _prompt("Enter a concise rationale for this exact decision: ", input_fn)
    return answer.split()[0], rationale, utc_now()


def _destination_status(path: Path, key: str, ctx: dict[str, Any]) -> tuple[str, str | None]:
    path = Path(path)
    if path.is_symlink():
        raise OwnerAuthorizationBlocked("AUTHORIZATION_DESTINATION_SYMLINK")
    if not path.exists():
        return "EMPTY", None
    raw = path.read_bytes()
    physical = sha_bytes(raw)
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        value = None
    if isinstance(value, dict) and value.get("record_type") == "SIGNALFORGE_OWNER_GOVERNANCE_DECISION":
        if value.get("record_sha256") != digest({**value, "record_sha256": None}):
            raise OwnerAuthorizationBlocked("EXISTING_OWNER_DECISION_CORRUPT_NO_OVERWRITE")
        return "VALID_DECISION_PRESENT", physical
    expected = ctx["replaceable_sha256"].get(key)
    preserved = ctx["paths"][key + "_preserved"]
    if expected != physical or not preserved.is_file() or sha_file(preserved) != physical:
        raise OwnerAuthorizationBlocked("MALFORMED_DESTINATION_NOT_EXACTLY_PRESERVED")
    return "MALFORMED_PRESERVED", physical


def _confirm_disposition(path: Path, key: str, physical: str, *, input_fn=input) -> None:
    phrase = f"PRESERVE AND REPLACE {path.name} {physical}"
    print(f"The destination is malformed, unaccepted text. Exact bytes are preserved at the configured evidence-copy path; SHA-256 {physical}.")
    if _prompt("To publish over this malformed preparation artifact, type exactly: " + phrase + "\n> ", input_fn) != phrase:
        raise OwnerAuthorizationBlocked("MALFORMED_DESTINATION_DISPOSITION_NOT_CONFIRMED")


def _atomic_publish(record: dict[str, Any], path: Path, key: str, ctx: dict[str, Any], *, input_fn=input) -> str:
    raw_path = Path(path)
    if raw_path.is_symlink():
        raise OwnerAuthorizationBlocked("AUTHORIZATION_DESTINATION_SYMLINK")
    path = raw_path.resolve()
    repo = ctx["repo"]
    if not path.is_relative_to(repo / "artifacts"):
        raise OwnerAuthorizationBlocked("AUTHORIZATION_DESTINATION_PATH_INVALID")
    state, old_hash = _destination_status(path, key, ctx)
    if state == "VALID_DECISION_PRESENT":
        raise OwnerAuthorizationBlocked("IMMUTABLE_OWNER_DECISION_ALREADY_PRESENT")
    if state == "MALFORMED_PRESERVED":
        _confirm_disposition(path, key, old_hash or "", input_fn=input_fn)
        # Append a non-authorizing file-disposition receipt before replacing.
        receipt_dir = ctx["root"] / "destination_dispositions"
        receipt_dir.mkdir(parents=True, exist_ok=True)
        archive_dir = ctx["root"] / "malformed_destination_archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        archive_path = archive_dir / f"{key}_{old_hash}.legacy.txt"
        if not archive_path.exists():
            write_exclusive_durable(archive_path, path.read_bytes())
        if sha_file(archive_path) != old_hash:
            raise OwnerAuthorizationBlocked("MALFORMED_DESTINATION_ARCHIVE_HASH_MISMATCH")
        receipt = {"record_type": "MALFORMED_PREPARATION_ARTIFACT_DISPOSITION",
                   "fixture_only": ctx["fixture_only"], "destination": str(path),
                   "prior_physical_sha256": old_hash,
                   "preserved_copy_path": str(ctx["paths"][key + "_preserved"].resolve()),
                   "preserved_copy_sha256": sha_file(ctx["paths"][key + "_preserved"]),
                   "archived_original_path": str(archive_path.resolve()),
                   "archived_original_sha256": sha_file(archive_path),
                   "owner_confirmation": "PRESERVE AND REPLACE " + path.name + " " + str(old_hash),
                   "recorded_at_utc": utc_now(), "creates_governance_authority": False,
                   "receipt_sha256": None}
        receipt["receipt_sha256"] = digest(receipt)
        receipt_path = receipt_dir / f"{key}_{old_hash}.json"
        receipt_payload = json.dumps(receipt, sort_keys=True, indent=2, ensure_ascii=True).encode("ascii") + b"\n"
        if receipt_path.exists():
            existing = read_json(receipt_path, "DISPOSITION_RECEIPT_CORRUPT")
            if (existing.get("receipt_sha256") != digest({**existing, "receipt_sha256": None}) or
                    existing.get("prior_physical_sha256") != old_hash or
                    existing.get("preserved_copy_sha256") != old_hash or
                    existing.get("archived_original_sha256") != old_hash or
                    existing.get("owner_confirmation") != receipt["owner_confirmation"]):
                raise OwnerAuthorizationBlocked("DISPOSITION_RECEIPT_CONFLICT")
        else:
            write_exclusive_durable(receipt_path, receipt_payload)
    payload = json.dumps(record, sort_keys=True, indent=2, ensure_ascii=True).encode("ascii") + b"\n"
    physical = sha_bytes(payload)
    # A stable sibling lock prevents two interactive writers from racing.
    lock = path.with_name(path.name + ".owner-auth.lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise OwnerAuthorizationBlocked("AUTHORIZATION_PUBLICATION_LOCK_EXISTS_REVIEW_REQUIRED") from exc
    tmp = path.with_name(path.name + ".pending-" + uuid.uuid4().hex + ".tmp")
    try:
        os.write(fd, (str(os.getpid()) + "\n").encode("ascii")); os.fsync(fd); os.close(fd); fd = -1
        # Recheck the exact prior bytes after acquiring the lock.
        state_after, hash_after = _destination_status(path, key, ctx)
        if (state, old_hash) != (state_after, hash_after):
            raise OwnerAuthorizationBlocked("AUTHORIZATION_DESTINATION_CHANGED_DURING_PUBLICATION")
        write_exclusive_durable(tmp, payload)
        if sha_file(tmp) != physical:
            raise OwnerAuthorizationBlocked("PENDING_OWNER_RECORD_HASH_MISMATCH")
        # Final pre-replace check: do not overwrite any changed or accepted record.
        state_final, hash_final = _destination_status(path, key, ctx)
        if (state, old_hash) != (state_final, hash_final):
            raise OwnerAuthorizationBlocked("AUTHORIZATION_DESTINATION_CHANGED_BEFORE_ATOMIC_REPLACE")
        if state == "MALFORMED_PRESERVED":
            retired_dir = ctx["root"] / "retired_malformed_destinations"
            retired_dir.mkdir(parents=True, exist_ok=True)
            retired = retired_dir / f"{key}_{old_hash[:16]}_{uuid.uuid4().hex[:8]}.txt"
            os.rename(path, retired)
            if sha_file(retired) != old_hash:
                raise OwnerAuthorizationBlocked("RETIRED_MALFORMED_DESTINATION_HASH_MISMATCH")
        try:
            atomic_move_no_replace_write_through(tmp, path)
        except FileExistsError as exc:
            raise OwnerAuthorizationBlocked("AUTHORIZATION_DESTINATION_CREATED_CONCURRENTLY") from exc
        except OSError as exc:
            raise OwnerAuthorizationBlocked("ATOMIC_CREATE_ONLY_PUBLICATION_UNSUPPORTED:" + str(exc)) from exc
        if sha_file(path) != physical:
            raise OwnerAuthorizationBlocked("PUBLISHED_OWNER_RECORD_PHYSICAL_HASH_MISMATCH")
        return physical
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            if tmp.exists():
                # Preserve interrupted payloads as evidence; never remove them.
                orphan = ctx["root"] / "interrupted_publications" / tmp.name
                orphan.parent.mkdir(parents=True, exist_ok=True)
                if not orphan.exists():
                    os.replace(tmp, orphan)
        finally:
            try:
                lock.unlink()
            except FileNotFoundError:
                pass


def _show_summary(evidence: dict[str, Any]) -> None:
    permit = evidence["permit"]
    expiry = dt.datetime.fromtimestamp(permit["expires_epoch"], dt.timezone.utc).isoformat().replace("+00:00", "Z")
    print("SignalForge owner authorization summary")
    print(f"Date: {DATE}; max dates: 1; hard stop before {HARD_STOP}")
    print(f"Runtime: {evidence['release_id']}; release ZIP SHA-256: {evidence['release_zip_sha256']}")
    print(f"Plan SHA-256: {evidence['plan_sha256']}; permit descriptor SHA-256: {evidence['permit_sha256']}")
    print(f"Prefix: {evidence['prefix_reference_sha256']} ({evidence['prefix_reference_count'] if 'prefix_reference_count' in evidence else 443} accepted dates, reference only)")
    print(f"Registry: sequence {evidence['registry_sequence']}, head {evidence['registry_head_sha256']}")
    print(f"Capacity: {evidence['capacity']}")
    print(f"Permit descriptor expiry: {expiry}")
    print("No permit issuance, lease admission, worker launch, reconstruction, publication, or checkpoint action is performed by this utility.")


def _save_both(ctx: dict[str, Any], evidence: dict[str, Any], *, input_fn=input) -> dict[str, Any]:
    owner = _collect_owner(evidence["adoption"], input_fn=input_fn)
    permit_choice, permit_rationale, permit_time = _decision_input("PERMIT_ISSUANCE", input_fn=input_fn)
    live_choice, live_rationale, live_time = _decision_input("LIVE_PRODUCTION_CONTINUATION", input_fn=input_fn)
    if permit_choice == "REJECT" and live_choice == "APPROVE":
        raise OwnerAuthorizationBlocked("LIVE_APPROVAL_CANNOT_FOLLOW_REJECTED_PERMIT_DECISION")
    permit_record = build_decision(ctx=ctx, evidence=evidence, decision_type="PERMIT_ISSUANCE",
                                   decision=permit_choice, owner=owner, rationale=permit_rationale,
                                   decided_at_utc=permit_time)
    permit_bytes = json.dumps(permit_record, sort_keys=True, indent=2, ensure_ascii=True).encode("ascii") + b"\n"
    permit_hash = sha_bytes(permit_bytes)
    evidence["permit_decision_approved"] = permit_choice == "APPROVE"
    live_record = build_decision(ctx=ctx, evidence=evidence, decision_type="LIVE_PRODUCTION_CONTINUATION",
                                 decision=live_choice, owner=owner, rationale=live_rationale,
                                 permit_record_physical_sha256=permit_hash, decided_at_utc=live_time)
    _require_same_bindings(evidence, _validate_context(ctx))
    permit_physical = _atomic_publish(permit_record, ctx["paths"]["permit_destination"], "permit", ctx,
                                     input_fn=input_fn)
    if permit_physical != permit_hash:
        raise OwnerAuthorizationBlocked("PERMIT_RECORD_HASH_CHANGED_DURING_PUBLICATION")
    _require_same_bindings(evidence, _validate_context(ctx))
    live_physical = _atomic_publish(live_record, ctx["paths"]["live_destination"], "live", ctx,
                                    input_fn=input_fn)
    # Byte/canonical checks for the exact published records.
    for path, record, physical in ((ctx["paths"]["permit_destination"], permit_record, permit_physical),
                                   (ctx["paths"]["live_destination"], live_record, live_physical)):
        actual = read_json(path, "PUBLISHED_OWNER_RECORD_INVALID")
        validate_owner_record(actual, fixture=ctx["fixture_only"], expected_owner=owner)
        if sha_file(path) != physical or actual != record:
            raise OwnerAuthorizationBlocked("PUBLISHED_OWNER_RECORD_VERIFICATION_FAILED")
    controller_validation = None
    if live_choice == "APPROVE":
        controller_validation = v111.validate_one_date_manifest(
            manifest_path=ctx["paths"]["manifest"], plan_sha256=evidence["plan_sha256"],
            authorization_path=ctx["paths"]["live_destination"], registry_root=ctx["paths"]["registry"],
            prefix_reference_path=ctx["paths"]["prefix"], repo=ctx["repo"], allowed_phases=("PREFLIGHT_READY",))
    return {"decision": "OWNER_AUTHORIZATION_RECORDS_RECORDED_FIXTURE_ONLY" if ctx["fixture_only"] else "OWNER_AUTHORIZATION_RECORDS_RECORDED",
            "permit_path": str(ctx["paths"]["permit_destination"]), "permit_physical_sha256": permit_physical,
            "permit_canonical_sha256": permit_record["record_sha256"],
            "live_path": str(ctx["paths"]["live_destination"]), "live_physical_sha256": live_physical,
            "live_canonical_sha256": live_record["record_sha256"],
            "controller_validation": controller_validation,
            "fixture_only": ctx["fixture_only"], "production_operation_executed": False}


def _require_same_bindings(before: dict[str, Any], after: dict[str, Any]) -> None:
    keys = ("plan_sha256", "permit_sha256", "manifest_file_sha256", "prefix_file_sha256",
            "prefix_reference_sha256", "preflight_file_sha256", "registry_sequence",
            "registry_head_sha256", "exception_event_sha256", "effective_source_map_sha256",
            "controller_sha256", "release_id", "release_zip_sha256", "storage_state_sha256")
    if any(before.get(key) != after.get(key) for key in keys):
        raise OwnerAuthorizationBlocked("AUTHORITY_BINDINGS_CHANGED_DURING_OWNER_WORKFLOW")


def _reuse_existing_pair(ctx: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any] | None:
    paths = ctx["paths"]
    states = [_destination_status(paths["permit_destination"], "permit", ctx)[0],
              _destination_status(paths["live_destination"], "live", ctx)[0]]
    valid_count = states.count("VALID_DECISION_PRESENT")
    if valid_count == 0:
        return None
    if valid_count == 1:
        permit_path = paths["permit_destination"]
        live_path = paths["live_destination"]
        if not permit_path.is_file() or live_path.is_file() and _destination_status(live_path, "live", ctx)[0] == "VALID_DECISION_PRESENT":
            raise OwnerAuthorizationBlocked("PARTIAL_OWNER_DECISION_PAIR_REQUIRES_MANUAL_REVIEW")
        permit = read_json(permit_path, "EXISTING_PERMIT_DECISION_INVALID")
        expected_owner = {"full_identity": evidence["adoption"]["owner"]["full_identity"],
                          "stable_owner_identifier": evidence["adoption"]["owner"]["stable_owner_identifier"]}
        validate_owner_record(permit, fixture=ctx["fixture_only"], expected_owner=expected_owner)
        ps = permit.get("scope", {})
        if (permit.get("decision_type") != "PERMIT_ISSUANCE" or
                ps.get("plan_sha256") != evidence["plan_sha256"] or
                ps.get("permit_sha256") != evidence["permit_sha256"] or
                ps.get("registry_head_sha256") != evidence["registry_head_sha256"]):
            raise OwnerAuthorizationBlocked("EXISTING_PERMIT_DECISION_BINDING_MISMATCH")
        owner = _collect_owner(evidence["adoption"])
        choice, rationale, decision_time = _decision_input("LIVE_PRODUCTION_CONTINUATION")
        if permit.get("decision") == "REJECT" and choice == "APPROVE":
            raise OwnerAuthorizationBlocked("LIVE_APPROVAL_CANNOT_FOLLOW_REJECTED_PERMIT_DECISION")
        if choice == "APPROVE" and ps.get("permit_issuance_authorized") is not True:
            raise OwnerAuthorizationBlocked("LIVE_APPROVAL_REQUIRES_APPROVED_PERMIT_RECORD")
        evidence["permit_decision_approved"] = (permit.get("decision") == "APPROVE" and
                                                ps.get("permit_issuance_authorized") is True)
        live = build_decision(ctx=ctx, evidence=evidence, decision_type="LIVE_PRODUCTION_CONTINUATION",
                              decision=choice, owner=owner, rationale=rationale,
                              permit_record_physical_sha256=sha_file(permit_path),
                              decided_at_utc=decision_time)
        _require_same_bindings(evidence, _validate_context(ctx))
        live_sha = _atomic_publish(live, live_path, "live", ctx)
        validation = None
        if choice == "APPROVE":
            validation = v111.validate_one_date_manifest(
                manifest_path=paths["manifest"], plan_sha256=evidence["plan_sha256"],
                authorization_path=live_path, registry_root=paths["registry"],
                prefix_reference_path=paths["prefix"], repo=ctx["repo"], allowed_phases=("PREFLIGHT_READY",))
        return {"decision": "LIVE_OWNER_DECISION_RECORDED_AFTER_PRIOR_PERMIT_DECISION",
                "permit_path": str(permit_path), "permit_physical_sha256": sha_file(permit_path),
                "live_path": str(live_path), "live_physical_sha256": live_sha,
                "live_canonical_sha256": live["record_sha256"], "controller_validation": validation,
                "fixture_only": ctx["fixture_only"], "production_operation_executed": False}
    if valid_count != 2:
        raise OwnerAuthorizationBlocked("PARTIAL_OWNER_DECISION_PAIR_REQUIRES_MANUAL_REVIEW")
    permit = read_json(paths["permit_destination"], "EXISTING_PERMIT_DECISION_INVALID")
    live = read_json(paths["live_destination"], "EXISTING_LIVE_DECISION_INVALID")
    expected_owner = {"full_identity": evidence["adoption"]["owner"]["full_identity"],
                      "stable_owner_identifier": evidence["adoption"]["owner"]["stable_owner_identifier"]}
    validate_owner_record(permit, fixture=ctx["fixture_only"], expected_owner=expected_owner)
    validate_owner_record(live, fixture=ctx["fixture_only"], expected_owner=expected_owner)
    ps = permit.get("scope", {})
    ls = live.get("scope", {})
    permit_physical = sha_file(paths["permit_destination"])
    if (permit.get("decision_type") != "PERMIT_ISSUANCE" or
            live.get("decision_type") != "LIVE_PRODUCTION_CONTINUATION" or
            ps.get("plan_sha256") != evidence["plan_sha256"] or
            ps.get("permit_sha256") != evidence["permit_sha256"] or
            ls.get("plan_sha256") != evidence["plan_sha256"] or
            ls.get("permit_sha256") != evidence["permit_sha256"] or
            ls.get("permit_issuance_decision_path") != str(paths["permit_destination"].resolve()) or
            ls.get("permit_issuance_decision_sha256") != permit_physical or
            ps.get("registry_head_sha256") != evidence["registry_head_sha256"] or
            ls.get("registry_head_sha256") != evidence["registry_head_sha256"] or
            ps.get("effective_source_map_sha256") != evidence["effective_source_map_sha256"] or
            ls.get("effective_source_map_sha256") != evidence["effective_source_map_sha256"] or
            (live.get("decision") == "APPROVE" and
             (permit.get("decision") != "APPROVE" or ps.get("permit_issuance_authorized") is not True))):
        raise OwnerAuthorizationBlocked("EXISTING_OWNER_DECISION_PAIR_BINDING_MISMATCH")
    validation = None
    if live.get("decision") == "APPROVE":
        validation = v111.validate_one_date_manifest(
            manifest_path=paths["manifest"], plan_sha256=evidence["plan_sha256"],
            authorization_path=paths["live_destination"], registry_root=paths["registry"],
            prefix_reference_path=paths["prefix"], repo=ctx["repo"], allowed_phases=("PREFLIGHT_READY",))
    return {"decision": "OWNER_AUTHORIZATION_RECORDS_VERIFIED_AND_REUSED",
            "permit_path": str(paths["permit_destination"]), "permit_physical_sha256": permit_physical,
            "permit_canonical_sha256": permit["record_sha256"],
            "live_path": str(paths["live_destination"]),
            "live_physical_sha256": sha_file(paths["live_destination"]),
            "live_canonical_sha256": live["record_sha256"],
            "controller_validation": validation,
            "fixture_only": ctx["fixture_only"], "production_operation_executed": False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Human-operated SignalForge owner decision serializer")
    parser.add_argument("--action", choices=("June27Canary",), required=True)
    parser.add_argument("--fixture-root", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.fixture_root:
            if not sys.stdin.isatty() and os.environ.get("SIGNALFORGE_FIXTURE_SCRIPTED_INPUT") != "1":
                raise OwnerAuthorizationBlocked("FIXTURE_INTERACTION_MODE_NOT_ENABLED")
            ctx = _fixture_context(args.fixture_root, ROOT)
        else:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise OwnerAuthorizationBlocked("OWNER_INTERACTIVE_CONSOLE_REQUIRED")
            ctx = _production_context(ROOT)
        evidence = _validate_context(ctx)
        _show_summary(evidence)
        existing = _reuse_existing_pair(ctx, evidence)
        if existing is not None:
            print(json.dumps(existing, sort_keys=True))
            return 0
        result = _save_both(ctx, evidence)
        print()
        print(json.dumps(result, sort_keys=True))
        return 0
    except OwnerAuthorizationBlocked as exc:
        print("OWNER_AUTHORIZATION_BLOCKED:" + str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print("OWNER_AUTHORIZATION_BLOCKED:UNEXPECTED:" + type(exc).__name__ + ":" + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
