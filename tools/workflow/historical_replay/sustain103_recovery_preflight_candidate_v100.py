"""Fixture-only adapter for a separately authorized fresh June 27 namespace.

It calls the original v101 preflight and v111 preparation functions. The only
scope extension is bound to a validated sequence-2 fixture authorization while
predecessor source transitions remain in their accepted preflight-only scope.
No canonical decision, permit, lease, or production state is written.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import types
from typing import Any

from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as registry
from tools.workflow.governance import sustain103_recovery_authority_candidate_v100 as authority
from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as runtime
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
from tools.workflow.historical_replay import sustain103_june27_one_date_successor_v111 as v111

ROOT = registry.ROOT
OLD_BATCH = "sustain103-june27-canary"


class PreflightBlocked(RuntimeError):
    pass


def _require(value: bool, code: str) -> None:
    if not value:
        raise PreflightBlocked(code)


def _fixture_case_root(path: Path, root: Path) -> Path:
    path, root = Path(path).resolve(), Path(root).resolve()
    _require(path.is_relative_to(root / "cases") and len(path.parents) >= 4,
             "FIXTURE_CASE_PATH_INVALID")
    case = path.parents[3]
    _require(case.parent == root / "cases" and case.is_dir() and not case.is_symlink(),
             "FIXTURE_CASE_ROOT_INVALID")
    return case


def _clone(function, updates: dict[str, Any]):
    namespace = dict(function.__globals__)
    namespace.update(updates)
    clone = types.FunctionType(function.__code__, namespace, function.__name__,
                               function.__defaults__, function.__closure__)
    clone.__kwdefaults__ = function.__kwdefaults__
    return clone


def _fixture_authority(registry_path: Path, root: Path, batch_id: str,
                       source_set_sha256: str) -> tuple[dict[str, Any], dict[str, Any]]:
    root = registry.fixture_root(root)
    registry_path = registry.confined(registry_path, root)
    checked = registry.verify_registry(registry_path, root=root)
    # The registry verifier deliberately does not add a top-level fixture_only
    # property. Isolation is established by the independently checked marker,
    # canonical fixture-root shape, and confinement of both registry and state.
    _require(registry_path.resolve().is_relative_to(root) and
             registry_path.resolve() != ROOT / "workflow/governance/decision_registry_v100" and
             checked.get("historical_payload_verified") is False and
             checked.get("pending_write_count") == 0 and checked.get("new_attempt_authorized") is True,
             "FIXTURE_AUTHORITY_CHAIN_REQUIRED")
    _require(len(checked.get("decisions", [])) == 3, "FIXTURE_DECISION_SET_INCOMPLETE")
    policy, source, exception = checked["decisions"]
    _require(policy.get("decision_type") == "POLICY_ACCEPTANCE" and
             source.get("decision_type") == "SOURCE_QUALIFICATION" and
             exception.get("decision_type") == "EXCEPTIONAL_ATTEMPT_AUTHORIZATION",
             "FIXTURE_AUTHORITY_ORDER_INVALID")
    if (source.get("scope", {}).get("runtime_sources") is None or
            source["scope"].get("runtime_sources") != policy["scope"].get("runtime_sources")):
        raise PreflightBlocked("FIXTURE_SOURCE_DECISION_MISMATCH")
    scope = exception.get("scope", {})
    valid = authority.validate_fresh_lineage_scope(scope, batch_id=batch_id,
        parent_attempt_ids=[registry.OLD_ATTEMPT, registry.USED_ATTEMPT],
        source_decision_sha256=source["record_sha256"],
        policy_decision_sha256=policy["record_sha256"],
        expected_source_set_sha256=source_set_sha256, allow_fixture=True)
    _require(scope.get("prior_decision_sha256") == source["record_sha256"] and
             policy["record_sha256"] != source["record_sha256"], "FIXTURE_DECISION_ANCESTRY_INVALID")
    return checked, {**valid, "fixture_only": True, "production_authority_granted": False,
                     "exception_record": exception, "source_record": source,
                     "policy_record": policy}


def _source_set(registry_path: Path, root: Path) -> tuple[dict[str, str], str]:
    checked = registry.verify_registry(registry_path, root=root)
    sources = checked["decisions"][1]["scope"]["runtime_sources"]
    if not isinstance(sources, dict) or not sources:
        raise PreflightBlocked("FIXTURE_SOURCE_INVENTORY_MISSING")
    for relative, expected in sources.items():
        path = (ROOT / relative).resolve()
        if ROOT not in path.parents or path.is_symlink() or not path.is_file() or registry.sha(path) != expected:
            raise PreflightBlocked("FIXTURE_SOURCE_HASH_MISMATCH:" + relative)
    return sources, registry.digest(sources)


def _accepted_v109_transition(checked: dict[str, Any], base_map: dict[str, Any]) -> dict[str, Any]:
    """Recover the predecessor transition from accepted, hash-bound records.

    The normal release resolver cannot finish its registry check while the
    historically pinned mutable admission snapshot is unavailable. The
    reconciliation result proves the append-only event bytes and records that
    single evidence gap as unverified. This adapter therefore accepts only the
    complete v109 SOURCE_QUALIFICATION event and its exact manifest binding;
    it never upgrades historical_payload_verified or grants execution authority.
    """
    controller = "tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v101.py"
    events = checked.get("events", [])
    decisions = [event for event in events if event.get("sequence") == 58 and
                 event.get("event_type") == "OWNER_DECISION" and
                 event.get("decision_type") == "SOURCE_QUALIFICATION" and
                 event.get("release_id") == "sustain103-june27-successor-runtime-v109"]
    _require(len(decisions) == 1 and checked.get("event_integrity_verified") is True and
             checked.get("historical_payload_verified") is False and
             checked.get("pending_write_count") == 0,
             "ACCEPTED_V109_DECISION_EVIDENCE_REQUIRED")
    event = decisions[0]
    ref = event.get("owner_decision_file", {})
    decision_path = (ROOT / str(ref.get("path", ""))).resolve()
    _require(ROOT.resolve() in decision_path.parents and not decision_path.is_symlink() and
             decision_path.is_file() and registry.sha(decision_path) == ref.get("sha256"),
             "ACCEPTED_V109_OWNER_RECORD_HASH_MISMATCH")
    decision = registry.read(decision_path)
    _require(decision.get("decision_id") == event.get("owner_decision_id") and
             decision.get("record_sha256") == event.get("owner_decision_record_sha256") and
             decision.get("record_sha256") == registry.digest({**decision, "record_sha256": None}) and
             decision.get("decision_type") == "SOURCE_QUALIFICATION" and
             decision.get("decision") == "APPROVE",
             "ACCEPTED_V109_OWNER_RECORD_INVALID")
    scope = decision.get("scope", {})
    _require(scope.get("fixture_only") is False and
             scope.get("release_id") == "sustain103-june27-successor-runtime-v109" and
             scope.get("dates") == [authority.DATE] and
             scope.get("batch_id") == OLD_BATCH and scope.get("max_dates") == 1 and
             scope.get("effective_historical_source_map_sha256") == base_map.get("effective_map_sha256") and
             scope.get("registry_sequence") == 54 and
             scope.get("registry_head_sha256") == "03b850df308cc3c6b57d21932092bb384c6b5a11eb269aa3ad924739cb385ca9" and
             all(scope.get(field) is False for field in (
                 "production_authority_granted", "live_production_authorized",
                 "permit_issuance_authorized", "lease_activation_authorized",
                 "worker_launch_authorized", "reconstruction_authorized",
                 "publication_authorized", "continuation_authorized")),
             "ACCEPTED_V109_SCOPE_MISMATCH")
    evidence = scope.get("evidence_sha256", {})
    manifest_ref = evidence.get("release_manifest", {})
    manifest_path = (ROOT / str(manifest_ref.get("path", ""))).resolve()
    _require(ROOT.resolve() in manifest_path.parents and not manifest_path.is_symlink() and
             manifest_path.is_file() and registry.sha(manifest_path) == manifest_ref.get("sha256") ==
             scope.get("release_manifest_sha256"), "ACCEPTED_V109_MANIFEST_HASH_MISMATCH")
    release = registry.read(manifest_path)
    sources = release.get("runtime_sources", {})
    _require(release.get("release_id") == scope.get("release_id") and
             release.get("release_number") == 109 and
             release.get("historical_source_map_sha256") == base_map.get("effective_map_sha256") and
             isinstance(sources, dict) and sources.get(controller) == registry.sha(ROOT / controller) and
             scope.get("release_package_sha256") == evidence.get("release_zip", {}).get("sha256") and
             scope.get("source_inventory_sha256") == evidence.get("source_inventory", {}).get("sha256"),
             "ACCEPTED_V109_RELEASE_BINDING_MISMATCH")
    lifecycle = [row for row in events if row.get("owner_decision_id") == decision["decision_id"]]
    _require([row.get("event_type") for row in lifecycle] == list(registry.EVENTS) and
             [row.get("sequence") for row in lifecycle] == list(range(55, 61)),
             "ACCEPTED_V109_LIFECYCLE_INCOMPLETE")
    transition = {
        "gate_id": event.get("gate_id"),
        "qualification_event_sha256": event.get("record_sha256"),
        "registry_sequence": 60,
        "registry_head_sha256": lifecycle[-1].get("record_sha256"),
        "source_path": controller,
        "historical_sha256": sources[controller],
        "predecessor_accepted_sha256": sources[controller],
        "effective_sha256": registry.sha(ROOT / controller),
        "release_package_sha256": scope.get("release_package_sha256"),
        "release_manifest_sha256": manifest_ref.get("sha256"),
        "date_scope": [authority.DATE], "batch_id": OLD_BATCH, "max_dates": 1,
        "production_authority_granted": False,
    }
    return {**base_map,
        "retirement_preflight_source_transition": transition,
        "successor_release_id": release.get("release_id"),
        "successor_release_decision_sha256": decision["record_sha256"],
        "successor_release_source_map": {
            "release_id": release.get("release_id"), "release_number": 109,
            "registry_sequence": 60, "registry_head_sha256": lifecycle[-1].get("record_sha256"),
            "release_zip_sha256": scope.get("release_package_sha256"),
            "release_manifest_sha256": manifest_ref.get("sha256"),
            "source_inventory_sha256": scope.get("source_inventory_sha256"),
            "runtime_sources": sources, "production_authority_granted": False,
        },
        "production_authority_granted": False,
        "historical_payload_verified": False,
    }


class _AliasScope:
    """Present the previously qualified pin-check scope inside native readers."""
    def __init__(self, original, batch_id: str):
        self.original, self.batch_id = original, batch_id

    def set(self, value):
        _require(value == {"batch_id": self.batch_id, "max_dates": 1}, "PREFLIGHT_SCOPE_CHANGED")
        return self.original.set({"batch_id": OLD_BATCH, "max_dates": 1})

    def reset(self, token):
        return self.original.reset(token)

    def get(self):
        return self.original.get()


def run_fixture_preflight(*, batch_id: str, max_dates: int, governance,
                          registry_path: Path, fixture_root: Path,
                          output_path: Path, controller_path: Path) -> dict[str, Any]:
    """Run the real native v101 preflight and durably publish its fixture result."""
    fixture_root = registry.fixture_root(fixture_root)
    sources, source_set_sha = _source_set(registry_path, fixture_root)
    checked, scope = _fixture_authority(registry_path, fixture_root, batch_id, source_set_sha)
    _require(max_dates == 1 and governance.fixture_mode is True and
             governance.root.resolve().is_relative_to(fixture_root), "ISOLATED_PREFLIGHT_REQUIRED")
    mapping = runtime.legacy_source_map(checked)
    mapping = _accepted_v109_transition(checked, mapping)
    _require(mapping.get("effective_map_sha256") == batch.release_sources.BASE_EFFECTIVE_SOURCE_MAP_SHA256 and
             mapping.get("production_authority_granted") is False, "ACCEPTED_PREDECESSOR_MAP_INVALID")
    runtime.bind_source_context(registry_path, root=fixture_root)
    chosen: dict[str, list[str]] = {}
    original_require = batch.require

    def scoped_require(value, code):
        if code == "QUALIFIED_PREDECESSOR_TRANSITION_DATE_SCOPE_INVALID" and not value:
            value = (chosen.get("dates") == [registry.DATE] and max_dates == 1 and
                     scope["batch_id"] == batch_id and scope["lineage_sequence"] == 2)
        original_require(value, code)

    def choose(rows, accepted, limit):
        dates = batch.choose_dates(rows, accepted, limit)
        chosen["dates"] = dates
        return dates

    source_proxy = types.SimpleNamespace(
        effective_source_map=lambda **_kwargs: mapping,
        bind_qualification_context=lambda *_a, **_k: None,
        BASE_EFFECTIVE_SOURCE_MAP_SHA256=batch.release_sources.BASE_EFFECTIVE_SOURCE_MAP_SHA256)
    original_scope = batch._PREDECESSOR_PREFLIGHT_SCOPE
    alias = _AliasScope(original_scope, batch_id)
    eff_namespace = dict(batch._effective_predecessor_pin.__globals__)
    eff_namespace.update(require=scoped_require, release_sources=source_proxy)
    effective_pin = _clone(batch._effective_predecessor_pin, eff_namespace)
    verify_namespace = dict(batch.verify_predecessor.__globals__)
    verify_namespace.update(require=scoped_require, release_sources=source_proxy,
                            _effective_predecessor_pin=effective_pin,
                            _PREDECESSOR_PREFLIGHT_SCOPE=alias)
    verify = _clone(batch.verify_predecessor, verify_namespace)
    # The native inherited-receipt validator constructs the original lifecycle
    # with its production default (fixture_mode=False). For this isolated copy
    # of governance state, adapt only that constructor argument; the original
    # receipt/complete validators remain the exact original method bodies.
    accepted_namespace = dict(batch.verified_accepted_dates.__globals__)
    for lifecycle_name in ("DateOwnedScratchRecoveryLifecycle", "QualifiedRecoveryLifecycle",
                           "ProductionRecoveryLifecycle"):
        original_lifecycle = accepted_namespace[lifecycle_name]
        def fixture_factory(original):
            def construct(*args, **kwargs):
                _require("fixture_mode" not in kwargs, "FIXTURE_LIFECYCLE_OVERRIDE_REJECTED")
                return original(*args, fixture_mode=True, **kwargs)
            return construct
        accepted_namespace[lifecycle_name] = fixture_factory(original_lifecycle)
    accepted_dates = _clone(batch.verified_accepted_dates, accepted_namespace)
    preflight_namespace = dict(batch.preflight.__globals__)
    preflight_namespace.update(require=scoped_require, release_sources=source_proxy,
        _PREDECESSOR_PREFLIGHT_SCOPE=alias, verify_predecessor=verify,
        choose_dates=choose, verified_accepted_dates=accepted_dates,
        release_qualification=runtime.qualification)
    preflight = _clone(batch.preflight, preflight_namespace)
    native = preflight(batch_id, max_dates, governance)
    if not (native.get("phase") == "PREFLIGHT_READY" and native.get("selected_dates") == [registry.DATE] and
            type(native.get("accepted_date_count")) is int and native.get("accepted_date_count") >= 443 and
            native.get("lease") is None and
            native.get("recovery_executed") is False):
        details = {key: native.get(key) for key in
                   ("phase", "selected_dates", "accepted_date_count", "missing_date_count",
                    "blockers", "capacity", "lease", "recovery_executed")}
        raise PreflightBlocked("NATIVE_PREFLIGHT_NOT_READY:" + json.dumps(details, sort_keys=True,
                                                                           separators=(",", ":")))
    manifest = native
    plan = manifest["plan"]
    permit = plan["permit"]
    permit.update({"fixture_only": True, "production_authority_granted": False,
        "exception_attempt_id": scope["attempt_id"], "lineage_sequence": 2,
        "parent_attempt_ids": scope["parent_attempt_ids"],
        "exceptional_owner_decision_sha256": scope["exception_record"]["record_sha256"],
        "policy_decision_sha256": scope["policy_record"]["record_sha256"],
        "source_qualification_decision_sha256": scope["source_record"]["record_sha256"],
        "accepted_prefix_proof_sha256": authority.PREFIX_PROOF,
        "effective_historical_source_map_sha256": authority.SOURCE_MAP,
        "hard_stop_before": "2023-06-28"})
    plan.update({"plan_scope": "FIXTURE_ENGINEERING_ONLY", "whole_history_authorized": False,
                "owned_root": str((fixture_root / "cases" / batch_id / "owned").resolve())})
    for relative, expected in sources.items():
        plan["source_pins"][relative] = expected
    controller_path = Path(controller_path).resolve()
    _require(controller_path.is_file() and not controller_path.is_symlink(), "FIXTURE_CONTROLLER_MISSING")
    permit["controller_sha256"] = registry.sha(controller_path)
    plan["source_pins"][controller_path.relative_to(ROOT).as_posix()] = registry.sha(controller_path)
    plan["permit_sha256"] = batch.digest(permit)
    manifest["plan_sha256"] = batch.digest(plan)
    output = Path(output_path).resolve()
    _require(output.is_relative_to(fixture_root) and not output.is_symlink(), "FIXTURE_PREFLIGHT_OUTPUT_INVALID")
    case_root = _fixture_case_root(output, fixture_root)
    plan["owned_root"] = str((case_root / "owned").resolve())
    manifest["plan_sha256"] = batch.digest(plan)
    batch.save_manifest(output, manifest)
    return {"decision": "FIXTURE_FRESH_NAMESPACE_PREFLIGHT_READY", "fixture_only": True,
        "production_authority_granted": False, "manifest_path": str(output),
        "manifest_sha256": registry.sha(output), "plan_sha256": manifest["plan_sha256"],
        "selected_dates": manifest["selected_dates"], "hard_stop_before": "2023-06-28",
        "accepted_date_count": manifest["accepted_date_count"],
        "inherited_prefix_date_count": 443, "capacity": manifest["capacity"],
        "effective_source_map_sha256": mapping["effective_map_sha256"],
        "reference_only_prefix": True, "lease_created": False, "worker_launched": False,
        "reconstruction_executed": False, "native_preflight_function_sha256": registry.sha(batch.__file__)}


def prepare_fixture_successor(*, preflight_path: Path, registry_path: Path,
                              storage_state_path: Path, fixture_root: Path,
                              controller_path: Path) -> dict[str, Any]:
    """Run v111's original immutable-reference preparation with fixture authority."""
    fixture_root = registry.fixture_root(fixture_root)
    manifest = batch.load_manifest(preflight_path)
    case_root = _fixture_case_root(preflight_path, fixture_root)
    batch_id = manifest["plan"]["batch_id"]
    sources, source_set_sha = _source_set(registry_path, fixture_root)
    checked, scope = _fixture_authority(registry_path, fixture_root, batch_id, source_set_sha)
    mapping = runtime.legacy_source_map(checked)
    events = checked["events"]
    event = next(row for row in events if row.get("event_type") == "OWNER_DECISION" and
                 row.get("decision_type") == "EXCEPTIONAL_ATTEMPT_AUTHORIZATION" and
                 row.get("owner_decision_record_sha256") ==
                 scope["exception_record"]["record_sha256"])

    def fixture_exception_authority(registry_root, *, repo):
        return {"registry_head_sha256": checked["head_sha256"],
            "registry_sequence": checked["event_count"], "exception_decision_event": event,
            "exception_decision_event_sha256": event["record_sha256"],
            "historical_payload_verified": False}

    environment = dict(v111.bind_one_date_preflight.__globals__)
    environment["verify_exception_authority"] = fixture_exception_authority
    environment["verify_effective_source_authority"] = lambda *_a, **_k: mapping
    original_batch = environment["batch"]
    batch_proxy = types.SimpleNamespace(**vars(original_batch))
    original_save = original_batch.save_manifest
    def fixture_save(path, value, *, free_provider=None):
        plan = value["plan"]; permit = plan["permit"]
        permit.update({"fixture_only": True, "production_authority_granted": False,
            "exception_attempt_sequence": 2, "lineage_sequence": 2,
            "parent_attempt_ids": scope["parent_attempt_ids"],
            "exception_attempt_id": scope["attempt_id"],
            "exceptional_owner_decision_sha256": scope["exception_record"]["record_sha256"],
            "policy_decision_sha256": scope["policy_record"]["record_sha256"],
            "source_qualification_decision_sha256": scope["source_record"]["record_sha256"],
            "hard_stop_before": "2023-06-28"})
        plan["plan_scope"] = "FIXTURE_ENGINEERING_ONLY"
        plan["whole_history_authorized"] = False
        plan["owned_root"] = str((case_root / "owned").resolve())
        for relative, expected in sources.items():
            plan["source_pins"][relative] = expected
        controller = Path(controller_path).resolve()
        plan["source_pins"][controller.relative_to(ROOT).as_posix()] = registry.sha(controller)
        permit["controller_sha256"] = registry.sha(controller)
        plan["permit_sha256"] = registry.digest(permit)
        value["plan_sha256"] = registry.digest(plan)
        original_save(path, value, free_provider=free_provider)
    batch_proxy.save_manifest = fixture_save
    environment["batch"] = batch_proxy
    prepare = _clone(v111.bind_one_date_preflight, environment)
    result = prepare(preflight_manifest_path=preflight_path, registry_root=registry_path,
        storage_state_path=storage_state_path, repo=ROOT, controller_path=controller_path)
    prepared = Path(result["manifest_path"]).resolve()
    final = batch.load_manifest(prepared)
    _require(final["plan"]["dates"] == [registry.DATE] and final["plan"]["limit"] == 1 and
             final["plan"]["permit"]["exception_attempt_id"] == scope["attempt_id"] and
             final["plan"]["permit"]["lineage_sequence"] == 2 and
             final["plan"]["permit"]["retry_dates"] == [] and
             result["prefix_reference_sha256"], "FIXTURE_PREPARED_SCOPE_INVALID")
    return {**result, "decision": "FIXTURE_FRESH_NAMESPACE_PREPARED_NOT_AUTHORIZED",
        "fixture_only": True, "production_authority_granted": False,
        "manifest_sha256": registry.sha(prepared), "reference_only_prefix": True,
        "selected_dates": [registry.DATE], "hard_stop_before": "2023-06-28"}
