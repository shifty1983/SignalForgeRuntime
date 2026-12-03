"""Release-level June 27 source resolver; preserves the accepted historical map."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from contextvars import ContextVar
import types

from tools.workflow.governance import signalforge_admin_registry_successor_v104 as registry_v104
from tools.workflow.governance import signalforge_admin_registry_successor_v103 as registry_v103
from tools.workflow.governance import signalforge_admin_registry_successor_v102 as registry_v102
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v101 as base_resolver

CONTROLLER = "tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py"
HISTORICAL_CONTROLLER_SHA256 = "291179ad2f9145cab900991e7dd891bdbbddb7877f5d6aea647126c018d0ca86"
PREVIOUS_ACCEPTED_CONTROLLER_SHA256 = "5dbd2487bf7a38b3f3ed1a05e93fa6999cdea233690e82d92ceb1c9ecfce0067"
OLD_CONTROLLER_SHA256 = HISTORICAL_CONTROLLER_SHA256
BASE_EFFECTIVE_SOURCE_MAP_SHA256 = registry_v104.SOURCE_MAP_SHA256
OWNER = registry_v104.OWNER
CHARTER = registry_v104.CHARTER
GATE_ADMISSION = registry_v103.GATE_ADMISSION
GATE_POLICY = registry_v103.GATE_POLICY
GATE_SOURCE = registry_v103.GATE_SOURCE
GATE_EXCEPTION = registry_v103.GATE_EXCEPTION
_QUALIFICATION_CONTEXT: ContextVar[tuple[dict[str, Any], Path, Path] | None] = ContextVar(
    "sustain103_successor_release_qualification_context", default=None)
_QUALIFICATION_CACHE: dict[tuple[str, str], Any] = {}


def verify_registry(registry_root: Path, *, repo: Path, source_root: Path | None = None) -> dict[str, Any]:
    """Expose only the fully verified v104 registry to the v105 entrypoint."""
    return registry_v104.verify_registry(registry_root, repo=repo, source_root=source_root or repo)


def verify_exception_authority(registry_root: Path, *, repo: Path,
                               source_root: Path | None = None) -> dict[str, Any]:
    """Verify the pre-existing exact June 27 decision in the release chain."""
    verified = verify_registry(registry_root, repo=repo, source_root=source_root)
    if (verified.get("release_accepted") is not True or verified.get("event_count") != 54 or
            verified.get("active_gate") != GATE_ADMISSION or verified.get("pending_write_count") != 0):
        raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_OR_ADMISSION_GATE_INVALID")
    events = verified["events"]
    required = {GATE_POLICY, GATE_SOURCE, GATE_EXCEPTION}
    for gate in required:
        if sum(event.get("gate_id") == gate and event.get("event_type") == "MARK_ACCEPTED"
               for event in events) != 1:
            raise SuccessorReleaseBlocked("REQUIRED_EXCEPTION_GATE_NOT_ACCEPTED:" + gate)
    decisions = [event for event in events if event.get("gate_id") == GATE_EXCEPTION and
                 event.get("event_type") == "OWNER_DECISION" and
                 event.get("decision_type") == "EXCEPTIONAL_ATTEMPT_AUTHORIZATION"]
    if len(decisions) != 1 or decisions[0].get("decision") != "APPROVE":
        raise SuccessorReleaseBlocked("EXACT_EXCEPTION_DECISION_MISSING_OR_CONFLICTING")
    event = decisions[0]
    owner_ref = event.get("owner_decision_file", {})
    owner_path = (Path(repo).resolve() / str(owner_ref.get("path", ""))).resolve()
    try:
        owner, current_ref = registry_v103._scope_decision(owner_path, Path(repo).resolve())
    except Exception as exc:
        raise SuccessorReleaseBlocked("EXCEPTION_OWNER_DECISION_INVALID") from exc
    scope = owner.get("scope", {})
    if (current_ref != owner_ref or owner.get("decision_id") != event.get("owner_decision_id") or
            owner.get("record_sha256") != event.get("owner_decision_record_sha256") or
            owner.get("decision_type") != "EXCEPTIONAL_ATTEMPT_AUTHORIZATION" or
            scope.get("exception_attempt_id") != registry_v104.EXCEPTION_ATTEMPT_ID or
            scope.get("failed_attempt_id") != registry_v104.ORIGINAL_ATTEMPT_ID or
            scope.get("dates") != [registry_v104.DATE] or scope.get("accepted_prefix_count") != 443 or
            scope.get("effective_source_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256):
        raise SuccessorReleaseBlocked("EXCEPTION_OWNER_DECISION_SCOPE_MISMATCH")
    return {"registry_head_sha256": verified["head_sha256"],
            "registry_sequence": verified["event_count"],
            "exception_decision_event": decisions[0],
            "exception_decision_event_sha256": decisions[0]["record_sha256"]}


class SuccessorReleaseBlocked(RuntimeError):
    pass


def effective_source_map(*, registry_root: Path, repo: Path,
                         source_root: Path | None = None) -> dict[str, Any]:
    repo = Path(repo).resolve(); registry_root = Path(registry_root).resolve()
    source_root = Path(source_root or repo).resolve()
    try:
        verified = registry_v104.verify_registry(registry_root, repo=repo, source_root=source_root)
        if (verified.get("release_accepted") is not True or verified.get("event_count") != 54 or
            verified.get("active_gate") != registry_v104.PARENT_GATE or verified.get("pending_write_count") != 0):
            raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_NOT_ACCEPTED")
        events = verified["events"]
        prefix42 = {"event_count": 42, "head_sha256": registry_v104.v103.BASE_HEAD,
                    "active_gate": registry_v104.PARENT_GATE, "pending_write_count": 0,
                    "events": events[:42]}
        if len(prefix42["events"]) != 42 or prefix42["events"][-1].get("record_sha256") != registry_v104.v103.BASE_HEAD:
            raise SuccessorReleaseBlocked("ACCEPTED_SOURCE_PREFIX_INVALID")
        v102_copy = SimpleNamespace(**vars(registry_v102))
        def verify_prefix42(root: Path, *, repo=None):
            if Path(root).resolve() != registry_root:
                raise SuccessorReleaseBlocked("ACCEPTED_SOURCE_REGISTRY_ROOT_MISMATCH")
            return prefix42
        v102_copy.verify_registry = verify_prefix42
        env = SimpleNamespace(**vars(base_resolver))
        env.v102 = v102_copy
        source_module = SimpleNamespace(**vars(base_resolver.v100_source))
        source_registry = SimpleNamespace(**vars(base_resolver.v100_source.registry))
        prefix18_events = events[:18]
        prefix18 = {"event_count": 18,
                    "head_sha256": base_resolver.v100_source.GATE536_REGISTRY_HEAD,
                    "pending_write_count": 0, "events": prefix18_events}
        def verify_prefix18(root: Path, authority=None, *, repo=None, fixture_mode=False):
            if Path(root).resolve() != registry_root:
                raise SuccessorReleaseBlocked("HISTORICAL_SOURCE_REGISTRY_ROOT_MISMATCH")
            return prefix18
        source_registry.verify_registry = verify_prefix18
        source_module.registry = source_registry
        env.v100_source = source_module
        base_fn = types.FunctionType(base_resolver.effective_source_map.__code__, env.__dict__,
                                     base_resolver.effective_source_map.__name__,
                                     base_resolver.effective_source_map.__defaults__,
                                     base_resolver.effective_source_map.__closure__)
        mapping = base_fn(registry_root=registry_root, repo=repo)
        if mapping.get("effective_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256:
            raise SuccessorReleaseBlocked("HISTORICAL_SOURCE_MAP_CHANGED")
        decision = verified.get("successor_release_decision", {})
        scope = decision.get("scope", {})
        release_ref = scope.get("evidence_sha256", {}).get("release_zip", {})
        manifest_ref = scope.get("evidence_sha256", {}).get("release_manifest", {})
        release_manifest = registry_v104._read(repo / manifest_ref.get("path", ""), "RELEASE_MANIFEST_INVALID")
        runtime = release_manifest.get("runtime_sources", {})
        expected = runtime.get(CONTROLLER)
        current_path = (repo / CONTROLLER).resolve()
        if (not isinstance(expected, str) or not current_path.is_file() or current_path.is_symlink() or
            registry_v104.sha(current_path) != expected or
            scope.get("effective_historical_source_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256 or
            release_ref.get("sha256") != scope.get("release_package_sha256") or
            manifest_ref.get("sha256") != scope.get("release_manifest_sha256")):
            raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_CONTROLLER_BINDING_INVALID")
        # The original controller transition remains 291 -> 5db under V103.
        # This complete release then binds the current controller bytes as part
        # of one package; it does not rewrite the historical map or that event.
        if (scope.get("predecessor_controller_sha256") != PREVIOUS_ACCEPTED_CONTROLLER_SHA256 or
            scope.get("predecessor_controller_sha256") != "5dbd2487bf7a38b3f3ed1a05e93fa6999cdea233690e82d92ceb1c9ecfce0067"):
            raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_CONTROLLER_LINEAGE_INVALID")
        result = {**mapping,
            "retirement_preflight_source_transition": {
                "gate_id": registry_v104.GATE,
                "qualification_event_sha256": next(row["record_sha256"] for row in events
                    if row.get("gate_id") == registry_v104.GATE and row.get("event_type") == "OWNER_DECISION"),
                "registry_sequence": verified["event_count"],
                "registry_head_sha256": verified["head_sha256"],
                "source_path": CONTROLLER,
                "historical_sha256": HISTORICAL_CONTROLLER_SHA256,
                "predecessor_accepted_sha256": PREVIOUS_ACCEPTED_CONTROLLER_SHA256,
                "effective_sha256": expected,
                "release_package_sha256": release_ref["sha256"],
                "release_manifest_sha256": manifest_ref["sha256"],
                "date_scope": [registry_v104.DATE], "batch_id": registry_v104.BATCH_ID,
                "max_dates": 1, "production_authority_granted": False,
            },
            "successor_release_id": release_manifest.get("release_id"),
            "successor_release_decision_sha256": decision.get("record_sha256"),
            "production_authority_granted": False}
        return result
    except SuccessorReleaseBlocked:
        raise
    except Exception as exc:
        raise SuccessorReleaseBlocked("SUCCESSOR_RELEASE_SOURCE_VERIFICATION_FAILED") from exc


def bind_qualification_context(mapping: dict[str, Any], *, registry_root: Path, repo: Path,
                               source_root: Path, batch_id: str, max_dates: int) -> None:
    """Bind date qualification to the already verified one-date release map.

    The caller is the release controller after its predecessor and registry
    checks. Recompute and compare the complete map so a caller cannot inject
    a synthetic source map or use this binding for another batch/date scope.
    """
    if batch_id != registry_v104.BATCH_ID or max_dates != 1:
        raise SuccessorReleaseBlocked("QUALIFICATION_SCOPE_NOT_SINGLE_DATE")
    verified = effective_source_map(registry_root=registry_root, repo=repo, source_root=source_root)
    if verified != mapping or verified.get("effective_map_sha256") != BASE_EFFECTIVE_SOURCE_MAP_SHA256:
        raise SuccessorReleaseBlocked("QUALIFICATION_SOURCE_MAP_BINDING_INVALID")
    _QUALIFICATION_CONTEXT.set((verified, Path(repo).resolve(), Path(source_root).resolve()))


def qualification(date: str) -> dict[str, str]:
    """Run the original production qualification body with accepted source authority.

    Only the exact Gate 536/Gate 547 source equality check is adapted by the
    previously qualified resolver. All date, certificate, frozen-payload,
    configuration, and integrity checks remain the original implementation.
    """
    bound = _QUALIFICATION_CONTEXT.get()
    if bound is None:
        raise SuccessorReleaseBlocked("RELEASE_QUALIFICATION_CONTEXT_REQUIRED")
    mapping, repo, source_root = bound
    from datetime import date as _date
    try:
        _date.fromisoformat(date)
    except (TypeError, ValueError) as exc:
        raise SuccessorReleaseBlocked("QUALIFICATION_DATE_INVALID") from exc
    key = (mapping["effective_map_sha256"], str(repo))
    resolver = _QUALIFICATION_CACHE.get(key)
    if resolver is None:
        resolver = base_resolver.v100_source._adapted_qualification(mapping)
        _QUALIFICATION_CACHE[key] = resolver
    try:
        if date == registry_v104.DATE:
            # The accepted June 27 forecast-binding adapter carries the exact
            # frozen producer evidence and excludes only incomplete legacy
            # certificates. Bind it to the historical Gate 536/Gate 547 map
            # embedded in this already verified complete release; do not call
            # its legacy registry reader against the newer administrative log.
            from tools.workflow.historical_replay import sustain103_forecast_binding_qualification_adapter_v100 as forecast_adapter
            historical_map = {name: value for name, value in mapping.items()
                              if name in {
                                  "format", "historical_package_manifest_sha256", "historical_source_pins",
                                  "effective_entries", "gate547_amendment_sha256",
                                  "gate536_owner_decision_file_sha256", "gate536_registry_event_sha256",
                                  "gate536_successor_zip_sha256", "gate536_test_transition",
                                  "production_authority_granted", "effective_map_sha256"}}
            transition_namespace = SimpleNamespace(**vars(base_resolver.v100_source))
            transition_namespace.effective_source_map = lambda: historical_map
            adapter_globals = dict(vars(forecast_adapter))
            for name, value in tuple(adapter_globals.items()):
                if isinstance(value, types.FunctionType) and value.__module__ == forecast_adapter.__name__:
                    adapter_globals[name] = types.FunctionType(value.__code__, adapter_globals, value.__name__,
                                                               value.__defaults__, value.__closure__)
            adapter_globals["transitions"] = transition_namespace
            adapter_globals["ROOT"] = repo
            adapter_globals["CALLS_PATH"] = repo / "artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100/frozen_reconstruction_call_inputs_v100.jsonl"
            adapter_globals["MANIFEST_PATH"] = repo / "artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100/bulk_recovery_manifest_v100.jsonl"
            forecast_qualification = types.FunctionType(
                forecast_adapter.qualify_successor_date.__code__, adapter_globals,
                forecast_adapter.qualify_successor_date.__name__,
                forecast_adapter.qualify_successor_date.__defaults__,
                forecast_adapter.qualify_successor_date.__closure__)
            qualification_permit = {
                "lineage_kind": "JUNE27_EXCEPTIONAL_SUCCESSOR",
                "exception_attempt_id": transition_namespace.ORIGINAL_FAILED_ATTEMPT,
                "source_transition_map_sha256": historical_map["effective_map_sha256"],
                "successor_candidate_zip_sha256": transition_namespace.SUCCESSOR_CANDIDATE_SHA256,
            }
            result = forecast_qualification(
                date=date, successor_lineage=transition_namespace.SUCCESSOR_LINEAGE,
                lease_id="QUALIFICATION_ONLY_NOT_A_LEASE", permit=qualification_permit,
                isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=historical_map)
            if (result.get("decision") != "READ_ONLY_PRODUCTION_QUALIFICATION_PASSED" or
                    result.get("production_authority_granted") is not False or
                    result.get("historical_reconstruction_executed") is not False or
                    result.get("production_state_mutated") is not False):
                raise SuccessorReleaseBlocked("FORECAST_BINDING_QUALIFICATION_RESULT_INVALID")
            return result["qualification_payload_hashes"]
        return resolver(date)
    except Exception as exc:
        if isinstance(exc, SuccessorReleaseBlocked):
            raise
        raise SuccessorReleaseBlocked("PRODUCTION_DATE_QUALIFICATION_BLOCKED:" + str(exc)) from exc


def rebind_receipt_validation(method):
    """Rebind only the accepted reader's qualification dependency.

    The original receipt validator and its immutable-reference/archive checks
    remain byte-identical. The returned function changes only the module
    global used for frozen-payload qualification, using this release's
    accepted Gate 536/Gate 547 source map.
    """
    namespace = dict(method.__globals__)
    namespace["qualification"] = qualification
    return types.FunctionType(method.__code__, namespace, method.__name__,
                              method.__defaults__, method.__closure__)
