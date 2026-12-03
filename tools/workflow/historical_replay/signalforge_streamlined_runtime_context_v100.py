"""Successor-registry context for the v112 controller and fresh worker.

The context file is a locator and binding envelope, never an authority by
itself. Every process independently revalidates the successor chain, owner or
test trust root, accepted v112 resolver, plan, prefix, and exceptional lineage.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import inspect
import types
from types import SimpleNamespace
from typing import Any

from tools.workflow.governance import signalforge_streamlined_recovery_candidate_v100 as base
from tools.workflow.governance import signalforge_streamlined_successor_registry_v100 as registry
from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as reconciliation
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v111 as accepted

DATE = "2023-06-27"
PARENTS = [base.OLD_ATTEMPT, base.CONSUMED_SUCCESSOR_ATTEMPT]
CONTEXT_TYPE = "SIGNALFORGE_STREAMLINED_RUNTIME_CONTEXT_V100"


class RuntimeContextBlocked(RuntimeError):
    pass


def _require(ok: bool, code: str) -> None:
    if not ok:
        raise RuntimeContextBlocked(code)


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_bytes())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeContextBlocked("RUNTIME_CONTEXT_JSON_INVALID") from exc
    _require(isinstance(value, dict), "RUNTIME_CONTEXT_OBJECT_REQUIRED")
    return value


def _file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_context(context_path: Path, *, manifest_path: Path, base_registry_root: Path,
                   prefix_reference_path: Path, authorization_path: Path,
                   repo: Path, authority: Any) -> dict[str, Any]:
    repo = Path(repo).resolve()
    context_path = Path(context_path)
    _require(not context_path.is_symlink(), "RUNTIME_CONTEXT_SYMLINK")
    context_path = context_path.resolve()
    manifest_path = Path(manifest_path).resolve()
    base_registry_root = Path(base_registry_root).resolve()
    prefix_reference_path = Path(prefix_reference_path).resolve()
    authorization_path = Path(authorization_path).resolve()
    record = _json(context_path)
    _require(context_path.read_bytes() == registry.canonical(record) + b"\n" and
             record.get("record_type") == CONTEXT_TYPE and
             record.get("record_sha256") == registry.digest({**record, "record_sha256": None}),
             "RUNTIME_CONTEXT_DIGEST_INVALID")
    is_test = isinstance(authority, registry.IsolatedTestTrustRoot)
    _require(record.get("fixture_only") is is_test and
             record.get("production_authority_granted") is False and
             record.get("historical_payload_verified") is False,
             "RUNTIME_CONTEXT_AUTHORITY_CLASS_INVALID")
    if is_test:
        trust_root = registry._test_root(authority.root)
        _require(Path(record.get("test_trust_root_path", "")).resolve() == trust_root and
                 context_path.is_relative_to(trust_root) and
                 Path(record.get("successor_registry_root", "")).resolve().is_relative_to(trust_root) and
                 Path(record.get("manifest_path", "")).resolve().is_relative_to(trust_root) and
                 Path(record.get("prefix_reference_path", "")).resolve().is_relative_to(trust_root) and
                 Path(record.get("authorization_path", "")).resolve().is_relative_to(trust_root) and
                 Path(record.get("base_registry_root", "")).resolve().is_relative_to(trust_root),
                 "TEST_RUNTIME_CONTEXT_ESCAPES_TRUST_ROOT")
    else:
        _require(isinstance(authority, registry.OwnerAuthority) and
                 authority.repo.resolve() == repo and
                 Path(record.get("successor_registry_root", "")).resolve() == registry.CANONICAL_ROOT.resolve() and
                 base_registry_root == (repo / "workflow/governance/decision_registry_v100").resolve(),
                 "CANONICAL_RUNTIME_CONTEXT_AUTHORITY_REQUIRED")
        for candidate in (context_path, manifest_path, prefix_reference_path,
                          authorization_path, base_registry_root):
            _require(candidate.is_relative_to(repo) and not candidate.is_symlink(),
                     "PRODUCTION_RUNTIME_CONTEXT_PATH_INVALID")
        state_root = Path(record.get("state_root", "")).resolve()
        _require(state_root.is_relative_to(repo / "artifacts/storage_governance") and
                 not state_root.is_symlink(), "PRODUCTION_STORAGE_ROOT_INVALID")
    bindings = {
        "manifest_path": str(manifest_path), "base_registry_root": str(base_registry_root),
        "prefix_reference_path": str(prefix_reference_path),
        "authorization_path": str(authorization_path),
    }
    _require(all(record.get(key) == value for key, value in bindings.items()),
             "RUNTIME_CONTEXT_LOCATOR_MISMATCH")
    # The batch manifest is a mutable operational lifecycle record: controller
    # admission changes phase/lease fields before the worker starts. Bind its
    # original prepared bytes as provenance, then validate the current full
    # immutable plan digest below. Prefix and authorization evidence stay
    # byte-bound because their contracts are immutable.
    _require(isinstance(record.get("prepared_manifest_sha256"), str) and
             len(record["prepared_manifest_sha256"]) == 64 and
             all(ch in "0123456789abcdef" for ch in record["prepared_manifest_sha256"]),
             "RUNTIME_CONTEXT_PREPARED_MANIFEST_ID_INVALID")
    for field, path in (("prefix_reference_file_sha256", prefix_reference_path),
                        ("authorization_sha256", authorization_path)):
        _require(path.is_file() and not path.is_symlink() and record.get(field) == _file_hash(path),
                 "RUNTIME_CONTEXT_EVIDENCE_HASH_MISMATCH:" + field)
    envelope = _json(manifest_path)
    manifest = envelope.get("manifest", {})
    plan = manifest.get("plan", {})
    permit = plan.get("permit", {})
    _require(envelope.get("sha256") == base.digest(manifest) and
             manifest.get("plan_sha256") == record.get("plan_sha256") == base.digest(plan) and
             plan.get("dates") == [DATE] and plan.get("limit") == 1 and
             permit.get("dates") == [DATE] and permit.get("max_attempts") == 1 and
             permit.get("retry_dates") == [] and
             permit.get("exception_attempt_id") == record.get("exception_attempt_id") and
             permit.get("lineage_sequence") == 3 and
             permit.get("streamlined_context_path") == str(context_path),
             "RUNTIME_CONTEXT_PLAN_OR_LINEAGE_MISMATCH")
    prefix_env = _json(prefix_reference_path)
    pref = prefix_env.get("prefix_reference", {})
    _require(prefix_env.get("sha256") == permit.get("prefix_reference_sha256") and
             prefix_env.get("sha256") == record.get("prefix_reference_sha256") and
             pref.get("accepted_date_count") == 443 and
             pref.get("accepted_dates", [])[-1:] == ["2023-06-26"] and
             pref.get("successor_lease_owns_prefix") is False and
             pref.get("successor_accounting_includes_prefix") is False and
             pref.get("successor_checkpoint_contains_prefix") is False,
             "RUNTIME_CONTEXT_PREFIX_REFERENCE_INVALID")
    successor_root = Path(record["successor_registry_root"]).resolve()
    state = registry.verify_successor_registry(successor_root, authority=authority, repo=repo)
    _require(state["head_sha256"] == record.get("successor_registry_head_sha256") and
             state["historical_payload_verified"] is False and
             state["historical_gap"]["status"] == "UNRECOVERED_UNVERIFIED" and
             state["accepted_policy"] and state["accepted_source"] and
             state["gap_disposition_recorded"] and state["fresh_lineage_authorized"] and
             state["campaign_authorized"], "STREAMLINED_REGISTRY_NOT_FULLY_ACCEPTED")
    events = state["successor_events"]
    lineage = events[4]
    campaign = events[5]
    scope = lineage["body"]["scope"]
    campaign_scope = campaign["body"]["scope"]
    _require(scope.get("attempt_id") == record["exception_attempt_id"] and
             scope.get("lineage_sequence") == 3 and scope.get("date") == DATE and
             scope.get("parent_attempt_ids") == PARENTS and
             campaign_scope.get("exceptional_attempt_id") == scope.get("attempt_id") and
             campaign_scope.get("dates") == [DATE] and campaign_scope.get("max_dates") == 1 and
             campaign_scope.get("plan_sha256") == record.get("plan_sha256"),
             "STREAMLINED_LINEAGE_OR_CAMPAIGN_BINDING_INVALID")
    source_scope = events[2]["body"]["scope"]
    _require(source_scope.get("release_sha256") == record.get("release_sha256") and
             source_scope.get("runtime_source_set_sha256") == record.get("runtime_source_set_sha256") and
             source_scope.get("runtime_source_set_sha256") == base.digest(source_scope.get("runtime_sources")) and
             record.get("source_map_sha256") == source_scope.get("source_map_sha256"),
             "STREAMLINED_SOURCE_RELEASE_BINDING_INVALID")
    return {"record": record, "manifest": manifest, "plan": plan, "permit": permit,
            "registry": state, "lineage_event": lineage, "campaign_event": campaign,
            "fixture_only": is_test}


@dataclass
class SuccessorContextResolver:
    context_path: Path
    manifest_path: Path
    base_registry_root: Path
    prefix_reference_path: Path
    authorization_path: Path
    repo: Path
    authority: Any
    base_resolver: Any = accepted

    def __getattr__(self, name: str) -> Any:
        # Preserve the accepted resolver's read-only constants/interfaces for
        # existing consumers while overriding only authority-bound methods.
        return getattr(self.base_resolver, name)

    def _gap_aware(self):
        """Clone the accepted v111 resolver with only the declared gap reader.

        The accepted 1-78 history and all source transitions are still checked
        by the reconciliation verifier. Its one explicit evidence gap remains
        false/unverified; no current bytes are substituted for the missing hash.
        """
        namespace = dict(vars(accepted))
        v107 = SimpleNamespace(**vars(accepted.registry_v107))
        def verified_with_declared_gap(root, *, repo, source_root=None):
            repo_path = Path(repo).resolve()
            result = reconciliation.legacy_registry(Path(root), repo=repo_path)
            unresolved = result.get("unresolved_evidence", [])
            observed_path = repo_path / reconciliation.GAP_PATH
            _require(result.get("event_count") == 78 and
                     result.get("historical_payload_verified") is False and
                     len(unresolved) == 1 and
                     all(unresolved[0].get(key) == value
                         for key, value in reconciliation.GAP.items()) and
                     unresolved[0].get("observed_operational_sha256") == _file_hash(observed_path),
                     "DECLARED_HISTORICAL_GAP_NOT_RECONCILED")
            return result
        v107.verify_registry = verified_with_declared_gap
        namespace["registry_v107"] = v107
        for name, function in vars(accepted).items():
            if inspect.isfunction(function) and function.__module__ == accepted.__name__:
                clone = types.FunctionType(function.__code__, namespace, function.__name__,
                    function.__defaults__, function.__closure__)
                clone.__kwdefaults__ = function.__kwdefaults__
                namespace[name] = clone
        return SimpleNamespace(**{name: value for name, value in namespace.items()
                                  if not name.startswith("__")})

    def verify(self) -> dict[str, Any]:
        return verify_context(self.context_path, manifest_path=self.manifest_path,
            base_registry_root=self.base_registry_root,
            prefix_reference_path=self.prefix_reference_path,
            authorization_path=self.authorization_path, repo=self.repo, authority=self.authority)

    def verify_registry(self, registry_root: Path, *, repo: Path, source_root: Path | None = None):
        ctx = self.verify()
        _require(Path(registry_root).resolve() == Path(ctx["record"]["base_registry_root"]).resolve(),
                 "BASE_REGISTRY_CONTEXT_MISMATCH")
        return self._gap_aware().verify_registry(registry_root, repo=repo, source_root=source_root)

    def effective_source_map(self, *, registry_root: Path, repo: Path,
                             source_root: Path | None = None) -> dict[str, Any]:
        self.verify()
        return self._gap_aware().effective_source_map(registry_root=registry_root, repo=repo,
                                                       source_root=source_root or repo)

    def bind_qualification_context(self, mapping: dict[str, Any], *, registry_root: Path,
                                   repo: Path, source_root: Path, batch_id: str,
                                   max_dates: int) -> None:
        self.verify()
        _require(batch_id == accepted.BATCH_ID and max_dates == 1,
                 "SUCCESSOR_CONTEXT_DATE_SCOPE_INVALID")
        self._gap_aware().bind_qualification_context(mapping, registry_root=registry_root,
            repo=repo, source_root=source_root, batch_id=batch_id, max_dates=max_dates)

    def qualification(self, date: str):
        self.verify()
        _require(date == DATE, "SUCCESSOR_CONTEXT_DATE_SCOPE_INVALID")
        return self._gap_aware().qualification(date)

    def rebind_receipt_validation(self, method):
        return self._gap_aware().rebind_receipt_validation(method)

    def verify_exception_authority(self, registry_root: Path, *, repo: Path,
                                   source_root: Path | None = None) -> dict[str, Any]:
        ctx = self.verify()
        self.verify_registry(registry_root, repo=repo, source_root=source_root)
        ref = ctx["lineage_event"]["body"]["authority_ref"]
        statement = registry.read_object(Path(ref["path"]))
        path = Path(ref["path"]).resolve()
        _require(statement.get("scope", {}).get("attempt_id") == ctx["permit"]["exception_attempt_id"] and
                 statement.get("scope", {}).get("exception_attempt_id") == ctx["permit"]["exception_attempt_id"],
                 "FRESH_LINEAGE_OWNER_BINDING_INVALID")
        event = {"decision": "APPROVE", "record_sha256": ctx["lineage_event"]["record_sha256"],
                 "owner_decision_record_sha256": ref["decision_sha256"],
                 "owner_decision_file": {"path": str(path.relative_to(Path(repo).resolve()).as_posix()),
                                          "sha256": ref["physical_sha256"]},
                 "record_sha256": ctx["lineage_event"]["record_sha256"],
                 "decision_type": "EXCEPTIONAL_ATTEMPT_AUTHORIZATION",
                 "record_sha256": ctx["lineage_event"]["record_sha256"]}
        return {"registry_head_sha256": ctx["registry"]["head_sha256"],
                "registry_sequence": ctx["registry"]["event_count"],
                "exception_decision_event": event,
                "exception_decision_event_sha256": ctx["lineage_event"]["record_sha256"]}

    def verify_effective_source_authority(self, registry_root: Path, *, repo: Path):
        self.verify_registry(registry_root, repo=repo, source_root=repo)
        return self.effective_source_map(registry_root=registry_root, repo=repo, source_root=repo)


def write_test_context(path: Path, *, successor_registry_root: Path, base_registry_root: Path,
                       manifest_path: Path, prefix_reference_path: Path,
                       authorization_path: Path, release_sha256: str,
                       runtime_source_set_sha256: str, state_root: Path,
                       authority: registry.IsolatedTestTrustRoot) -> dict[str, Any]:
    """Create a locator envelope only inside test authority; never an owner decision."""
    root = registry._test_root(authority.root)
    path = Path(path)
    _require(not path.is_symlink(), "TEST_CONTEXT_PATH_SYMLINK")
    path = path.resolve()
    manifest_path = Path(manifest_path).resolve()
    prefix_reference_path = Path(prefix_reference_path).resolve()
    authorization_path = Path(authorization_path).resolve()
    state_root = Path(state_root).resolve()
    base_registry_root = Path(base_registry_root).resolve()
    successor_registry_root = Path(successor_registry_root).resolve()
    for candidate in (path, manifest_path, prefix_reference_path, authorization_path,
                      base_registry_root, successor_registry_root, state_root):
        _require(candidate.is_relative_to(root), "TEST_CONTEXT_PATH_OUTSIDE_TRUST_ROOT")
    m = _json(manifest_path)["manifest"]
    p = m["plan"]["permit"]
    lineage_id = p["exception_attempt_id"]
    state = registry.verify_successor_registry(successor_registry_root, authority=authority)
    _require(state["campaign_authorized"], "TEST_CONTEXT_CAMPAIGN_NOT_ACCEPTED")
    record = {"record_type": CONTEXT_TYPE, "fixture_only": True,
        "production_authority_granted": False, "historical_payload_verified": False,
        "trust_root_id": root.name, "test_trust_root_path": str(root),
        "successor_registry_root": str(successor_registry_root),
        "successor_registry_head_sha256": state["head_sha256"],
        "base_registry_root": str(base_registry_root), "manifest_path": str(manifest_path),
        "prepared_manifest_sha256": _file_hash(manifest_path), "plan_sha256": m["plan_sha256"],
        "prefix_reference_path": str(prefix_reference_path),
        "prefix_reference_file_sha256": _file_hash(prefix_reference_path),
        "prefix_reference_sha256": json.loads(prefix_reference_path.read_bytes()).get("sha256"),
        "authorization_path": str(authorization_path), "authorization_sha256": _file_hash(authorization_path),
        "state_root": str(state_root),
        "exception_attempt_id": lineage_id, "date_scope": [DATE], "max_dates": 1,
        "lineage_sequence": 3, "release_sha256": release_sha256,
        "runtime_source_set_sha256": runtime_source_set_sha256,
        "source_map_sha256": state["successor_events"][2]["body"]["scope"].get("source_map_sha256"),
        "record_sha256": None}
    record["record_sha256"] = registry.digest(record)
    raw = registry.canonical(record) + b"\n"
    if path.exists():
        _require(path.read_bytes() == raw, "TEST_CONTEXT_IMMUTABLE_CONFLICT")
    else:
        with path.open("xb") as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    return record


def write_production_context(path: Path, *, successor_registry_root: Path,
                             base_registry_root: Path, manifest_path: Path,
                             prefix_reference_path: Path, authorization_path: Path,
                             state_root: Path, repo: Path = base.ROOT,
                             authority: registry.OwnerAuthority) -> dict[str, Any]:
    """Publish a locator envelope only after canonical owner decisions exist.

    This does not create, sign, or accept owner decisions. The worker still
    revalidates the canonical successor chain and each binding independently.
    """
    repo = Path(repo).resolve()
    _require(isinstance(authority, registry.OwnerAuthority) and
             authority.repo.resolve() == repo,
             "CANONICAL_RUNTIME_AUTHORITY_REQUIRED")
    path = Path(path).resolve()
    manifest_path = Path(manifest_path).resolve()
    prefix_reference_path = Path(prefix_reference_path).resolve()
    authorization_path = Path(authorization_path).resolve()
    state_root = Path(state_root).resolve()
    base_registry_root = Path(base_registry_root).resolve()
    successor_registry_root = Path(successor_registry_root).resolve()
    for candidate in (path, manifest_path, prefix_reference_path, authorization_path,
                      state_root, base_registry_root):
        _require(candidate.is_relative_to(repo) and not candidate.is_symlink(),
                 "PRODUCTION_RUNTIME_CONTEXT_PATH_INVALID")
    _require(path.is_relative_to(repo / "artifacts/current_run") and
             state_root.is_relative_to(repo / "artifacts/storage_governance") and
             base_registry_root == (repo / "workflow/governance/decision_registry_v100").resolve() and
             successor_registry_root == registry.CANONICAL_ROOT.resolve(),
             "PRODUCTION_RUNTIME_CONTEXT_SCOPE_INVALID")
    manifest = _json(manifest_path).get("manifest", {})
    plan = manifest.get("plan", {})
    permit = plan.get("permit", {})
    _require(manifest.get("plan_sha256") == base.digest(plan) and
             plan.get("plan_sha256") == manifest.get("plan_sha256") and
             plan.get("dates") == [DATE] and plan.get("limit") == 1 and
             permit.get("dates") == [DATE] and permit.get("max_attempts") == 1 and
             permit.get("retry_dates") == [] and permit.get("lineage_sequence") == 3 and
             permit.get("streamlined_context_path") == str(path) and
             Path(permit.get("governance_context", {}).get("registry_root", "")).resolve() ==
                 base_registry_root and
             Path(permit.get("governance_context", {}).get("prefix_reference_path", "")).resolve() ==
                 prefix_reference_path and
             Path(permit.get("governance_context", {}).get("authorization_path", "")).resolve() ==
                 authorization_path,
             "PRODUCTION_CONTEXT_PLAN_BINDING_INVALID")
    state = registry.verify_successor_registry(successor_registry_root,
                                                authority=authority, repo=repo)
    _require(state.get("accepted_policy") and state.get("accepted_source") and
             state.get("gap_disposition_recorded") and state.get("fresh_lineage_authorized") and
             state.get("campaign_authorized") and state.get("pending_write_count") == 0,
             "CANONICAL_SUCCESSOR_AUTHORITY_INCOMPLETE")
    source_scope = state["successor_events"][2]["body"]["scope"]
    record = {"record_type": CONTEXT_TYPE, "fixture_only": False,
        "production_authority_granted": False, "historical_payload_verified": False,
        "successor_registry_root": str(successor_registry_root),
        "successor_registry_head_sha256": state["head_sha256"],
        "base_registry_root": str(base_registry_root), "manifest_path": str(manifest_path),
        "prepared_manifest_sha256": _file_hash(manifest_path),
        "plan_sha256": manifest["plan_sha256"],
        "prefix_reference_path": str(prefix_reference_path),
        "prefix_reference_file_sha256": _file_hash(prefix_reference_path),
        "prefix_reference_sha256": _json(prefix_reference_path).get("sha256"),
        "authorization_path": str(authorization_path),
        "authorization_sha256": _file_hash(authorization_path),
        "state_root": str(state_root),
        "exception_attempt_id": permit.get("exception_attempt_id"),
        "date_scope": [DATE], "max_dates": 1, "lineage_sequence": 3,
        "release_sha256": source_scope.get("release_sha256"),
        "runtime_source_set_sha256": source_scope.get("runtime_source_set_sha256"),
        "source_map_sha256": source_scope.get("source_map_sha256"),
        "record_sha256": None}
    record["record_sha256"] = registry.digest(record)
    raw = registry.canonical(record) + b"\n"
    base.publish_no_replace(path, raw)
    return verify_context(path, manifest_path=manifest_path,
        base_registry_root=base_registry_root, prefix_reference_path=prefix_reference_path,
        authorization_path=authorization_path, repo=repo, authority=authority)
