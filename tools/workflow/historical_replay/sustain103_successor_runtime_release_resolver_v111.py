"""Release-aware source qualification for the append-only v107 registry.

The original Gate 536/Gate 547 historical map remains unchanged. This module
adds the accepted successor release as a distinct source identity and routes
all inherited and target dates through the shared complete-certificate filter.
"""
from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import json
import types

from tools.workflow.governance import signalforge_admin_registry_successor_v107 as registry_v107
from tools.workflow.governance import signalforge_admin_registry_successor_v104 as registry_v104
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v108 as accepted_v108
from tools.workflow.historical_replay import sustain103_inherited_certificate_resolution_candidate_v100 as certificate_resolution

CONTROLLER = "tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v101.py"
BASE_EFFECTIVE_SOURCE_MAP_SHA256 = accepted_v108.BASE_EFFECTIVE_SOURCE_MAP_SHA256
OWNER = registry_v107.OWNER
CHARTER = registry_v107.CHARTER
DATE = registry_v107.DATE
BATCH_ID = registry_v107.BATCH_ID
PREFIX_PROOF_SHA256 = registry_v107.PREFIX_PROOF_SHA256
_CONTEXT: ContextVar[tuple[dict[str, Any], Path, Path, Path, dict[str, Any]] | None] = ContextVar(
    "sustain103_v109_qualification_context", default=None)
_BASE_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}


class SuccessorReleaseBlocked(RuntimeError):
    pass


def _read(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SuccessorReleaseBlocked("RELEASE_MANIFEST_INVALID") from exc
    if not isinstance(value, dict):
        raise SuccessorReleaseBlocked("RELEASE_MANIFEST_INVALID")
    return value


def _v108_prefix_map(verified: dict[str, Any], registry_root: Path, repo: Path,
                     source_root: Path) -> dict[str, Any]:
    key = (str(registry_root), str(repo), verified["head_sha256"])
    cached = _BASE_CACHE.get(key)
    if cached is not None:
        return cached
    v108_decision = verified["events"][53].get("owner_decision_file", {})
    v108_owner = _read(repo / v108_decision.get("path", ""))
    prefix = {"event_count": 54, "head_sha256": registry_v104.BASE_HEAD,
              "active_gate": registry_v104.PARENT_GATE, "pending_write_count": 0,
              "events": verified["events"][:54], "release_accepted": True,
              "successor_release_decision": v108_owner}
    v104_copy = SimpleNamespace(**vars(registry_v104))

    def verify_v108_prefix(root: Path, *, repo: Path, source_root: Path | None = None):
        if Path(root).resolve() != registry_root:
            raise SuccessorReleaseBlocked("ACCEPTED_SOURCE_REGISTRY_ROOT_MISMATCH")
        return prefix

    v104_copy.verify_registry = verify_v108_prefix
    namespace = dict(accepted_v108.effective_source_map.__globals__)
    namespace["registry_v104"] = v104_copy
    fn = types.FunctionType(accepted_v108.effective_source_map.__code__, namespace,
        accepted_v108.effective_source_map.__name__, accepted_v108.effective_source_map.__defaults__,
        accepted_v108.effective_source_map.__closure__)
    try:
        result = fn(registry_root=registry_root, repo=repo, source_root=source_root)
    except Exception as exc:
        if isinstance(exc, SuccessorReleaseBlocked):
            raise
        raise SuccessorReleaseBlocked("ACCEPTED_V108_SOURCE_MAP_RECONSTRUCTION_FAILED") from exc
    if result.get("effective_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256:
        raise SuccessorReleaseBlocked("HISTORICAL_SOURCE_MAP_CHANGED")
    _BASE_CACHE[key] = result
    return result


def verify_registry(registry_root: Path, *, repo: Path, source_root: Path | None = None) -> dict[str, Any]:
    try:
        return registry_v107.verify_registry(registry_root, repo=repo, source_root=source_root or repo)
    except Exception as exc:
        raise SuccessorReleaseBlocked("SUCCESSOR_REGISTRY_INVALID:" + str(exc)) from exc


def verify_exception_authority(registry_root: Path, *, repo: Path,
                               source_root: Path | None = None) -> dict[str, Any]:
    verified = verify_registry(registry_root, repo=repo, source_root=source_root)
    if (verified.get("event_count", 0) < 60 or verified.get("active_gate") != registry_v107.PARENT_GATE or
            verified.get("pending_write_count") != 0):
        raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_OR_ADMISSION_GATE_INVALID")
    events = verified["events"]
    required_gates = {registry_v104.v103.GATE_POLICY, registry_v104.v103.GATE_SOURCE,
                      registry_v104.v103.GATE_EXCEPTION}
    for gate in required_gates:
        if sum(e.get("gate_id") == gate and e.get("event_type") == "MARK_ACCEPTED" for e in events) != 1:
            raise SuccessorReleaseBlocked("REQUIRED_EXCEPTION_GATE_NOT_ACCEPTED:" + gate)
    decisions = [e for e in events if e.get("gate_id") == registry_v104.v103.GATE_EXCEPTION and
                 e.get("event_type") == "OWNER_DECISION" and
                 e.get("decision_type") == "EXCEPTIONAL_ATTEMPT_AUTHORIZATION"]
    if len(decisions) != 1 or decisions[0].get("decision") != "APPROVE":
        raise SuccessorReleaseBlocked("EXACT_EXCEPTION_DECISION_MISSING_OR_CONFLICTING")
    event = decisions[0]
    owner_ref = event.get("owner_decision_file", {})
    owner_path = (Path(repo).resolve() / str(owner_ref.get("path", ""))).resolve()
    owner = _read(owner_path)
    current_ref = {"path": owner_path.relative_to(Path(repo).resolve()).as_posix(),
                   "sha256": registry_v107.sha(owner_path) if owner_path.is_file() else None}
    scope = owner.get("scope", {})
    identity = owner.get("owner", {})
    expected_scope = {
        "operation": "authorize-june27-exception",
        "scope_class": "ADMINISTRATIVE_ONLY",
        "gate_id": registry_v104.v103.GATE_EXCEPTION,
        "registry_sequence": 36,
        "registry_head_sha256": "cbacecdc5c3163209477f58822e06ba5939f2fd50085a6d4b153bd88a54086ab",
        "historical_date": DATE,
        "failed_attempt_id": registry_v104.ORIGINAL_ATTEMPT_ID,
        "exception_attempt_id": registry_v104.EXCEPTION_ATTEMPT_ID,
        "dates": [DATE],
        "ordinary_attempt_count": 1,
        "max_attempts": 1,
        "retry_dates": [],
        "accepted_prefix_count": 443,
        "accepted_prefix_proof_sha256": PREFIX_PROOF_SHA256,
        "accepted_prefix_reference_only": True,
        "effective_source_map_sha256": BASE_EFFECTIVE_SOURCE_MAP_SHA256,
        "production_authority_granted": False,
        "permit_issued": False,
        "successor_lease_created": False,
        "phase_journal_activation": False,
    }
    if (current_ref != owner_ref or
            owner.get("record_type") != "SIGNALFORGE_OWNER_GOVERNANCE_DECISION" or
            owner.get("record_sha256") != registry_v107.digest({**owner, "record_sha256": None}) or
            owner.get("decision_type") != "EXCEPTIONAL_ATTEMPT_AUTHORIZATION" or
            owner.get("decision") != "APPROVE" or
            owner.get("decision_id") != event.get("owner_decision_id") or
            owner.get("record_sha256") != event.get("owner_decision_record_sha256") or
            identity.get("full_identity") != OWNER or
            identity.get("stable_owner_identifier") != OWNER or CHARTER not in str(identity.get("role", "")) or
            any(scope.get(key) != value for key, value in expected_scope.items())):
        raise SuccessorReleaseBlocked("EXCEPTION_OWNER_DECISION_SCOPE_MISMATCH")
    return {"registry_head_sha256": verified["head_sha256"], "registry_sequence": verified["event_count"],
            "exception_decision_event": event, "exception_decision_event_sha256": event["record_sha256"]}


def effective_source_map(*, registry_root: Path, repo: Path,
                         source_root: Path | None = None) -> dict[str, Any]:
    repo = Path(repo).resolve(); registry_root = Path(registry_root).resolve()
    source_root = Path(source_root or repo).resolve()
    verified = verify_registry(registry_root, repo=repo, source_root=source_root)
    if (verified.get("release_accepted") is not True or verified.get("event_count", 0) < 60 or
            verified.get("active_gate") != registry_v107.PARENT_GATE or verified.get("pending_write_count") != 0):
        raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_NOT_ACCEPTED")
    base_map = _v108_prefix_map(verified, registry_root, repo, source_root)
    decision = verified.get("latest_successor_release_decision")
    if not isinstance(decision, dict):
        raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_DECISION_MISSING")
    scope = decision.get("scope", {})
    refs = scope.get("evidence_sha256", {})
    manifest_ref = refs.get("release_manifest", {})
    release = _read(repo / str(manifest_ref.get("path", "")))
    runtime = release.get("runtime_sources", {})
    controller_hash = runtime.get(CONTROLLER)
    controller_path = (source_root / CONTROLLER).resolve()
    if (not isinstance(controller_hash, str) or not controller_path.is_file() or controller_path.is_symlink() or
            registry_v107.sha(controller_path) != controller_hash or
            release.get("historical_source_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256 or
            scope.get("effective_historical_source_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256):
        raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_SOURCE_BINDING_INVALID")
    release_map = {"release_id": release.get("release_id"), "release_number": release.get("release_number"),
                   "registry_sequence": verified["event_count"], "registry_head_sha256": verified["head_sha256"],
                   "release_zip_sha256": refs.get("release_zip", {}).get("sha256"),
                   "release_manifest_sha256": manifest_ref.get("sha256"),
                   "source_inventory_sha256": refs.get("source_inventory", {}).get("sha256"),
                   "runtime_sources": runtime, "production_authority_granted": False}
    result = {**base_map,
        "accepted_v108_effective_source_map": base_map,
        "retirement_preflight_source_transition": {
            "gate_id": registry_v107.GATE,
            "qualification_event_sha256": next(e["record_sha256"] for e in verified["events"]
                if e.get("gate_id") == registry_v107.GATE and e.get("event_type") == "OWNER_DECISION" and
                e.get("release_id") == release.get("release_id")),
            "registry_sequence": verified["event_count"], "registry_head_sha256": verified["head_sha256"],
            "source_path": CONTROLLER,
            "historical_sha256": accepted_v108.HISTORICAL_CONTROLLER_SHA256,
            "predecessor_accepted_sha256": accepted_v108.PREVIOUS_ACCEPTED_CONTROLLER_SHA256,
            "effective_sha256": controller_hash,
            "release_package_sha256": refs.get("release_zip", {}).get("sha256"),
            "release_manifest_sha256": manifest_ref.get("sha256"),
            "date_scope": [DATE], "batch_id": BATCH_ID, "max_dates": 1,
            "production_authority_granted": False,
        },
        "successor_release_id": release.get("release_id"),
        "successor_release_decision_sha256": decision.get("record_sha256"),
        "successor_release_source_map": release_map,
        "successor_release_source_map_sha256": registry_v107.digest(release_map),
        "production_authority_granted": False}
    return result


def bind_qualification_context(mapping: dict[str, Any], *, registry_root: Path, repo: Path,
                               source_root: Path, batch_id: str, max_dates: int) -> None:
    if batch_id != BATCH_ID or max_dates != 1:
        raise SuccessorReleaseBlocked("QUALIFICATION_SCOPE_NOT_SINGLE_DATE")
    verified = effective_source_map(registry_root=registry_root, repo=repo, source_root=source_root)
    if mapping != verified or mapping.get("effective_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256:
        raise SuccessorReleaseBlocked("QUALIFICATION_SOURCE_MAP_BINDING_INVALID")
    base_map = mapping.get("accepted_v108_effective_source_map")
    if not isinstance(base_map, dict) or base_map.get("effective_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256:
        raise SuccessorReleaseBlocked("ACCEPTED_V108_SOURCE_MAP_MISSING")
    # The accepted v108 resolver validates and pins the original historical map;
    # the additive v109 release identity is carried separately above.
    accepted_v108._QUALIFICATION_CONTEXT.set(
        (base_map, Path(repo).resolve(), Path(source_root).resolve()))
    _CONTEXT.set((mapping, Path(registry_root).resolve(), Path(repo).resolve(),
                  Path(source_root).resolve(), base_map))


def qualification(date: str) -> dict[str, str]:
    context = _CONTEXT.get()
    if context is None:
        raise SuccessorReleaseBlocked("RELEASE_QUALIFICATION_CONTEXT_REQUIRED")
    mapping, _registry_root, _repo, _source_root, _base_map = context
    if mapping.get("production_authority_granted") is not False:
        raise SuccessorReleaseBlocked("PRODUCTION_AUTHORITY_FORBIDDEN")
    return certificate_resolution.qualification(date)


def rebind_receipt_validation(method):
    namespace = dict(method.__globals__)
    namespace["qualification"] = qualification
    return types.FunctionType(method.__code__, namespace, method.__name__, method.__defaults__, method.__closure__)
