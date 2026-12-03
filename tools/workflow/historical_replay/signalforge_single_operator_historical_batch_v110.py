from __future__ import annotations

"""Append-only same-campaign transition for corrected v102 tail sources.

The earlier v109 record is retained as an unactivated candidate. This adapter
binds the final v102 source bytes to the original v108 predecessor identity and
the same 785-date prefix; it does not execute or rebaseline campaign progress.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as predecessor_single
from tools.workflow.historical_replay import signalforge_single_operator_history_v102 as successor_single
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v109 as prior_candidate
from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v102 as successor_orchestrator


SCHEMA = "signalforge_historical_batch_runtime_transition_v110"
FILENAME = "batch_runtime_transition_v110.json"
PARENT_FILENAME = "batch_runtime_transition_v109.json"
ACTIVATION_DATE = "2026-08-24"
TAIL_DATES = ("2026-08-24", "2026-08-25", "2026-08-26")
FORBIDDEN_DATE = "2026-08-27"
PREFIX_COUNT = 785
PLAN_REL = prior_candidate.PLAN_REL
PARENT_PHYSICAL_SHA256 = "729dc8b6217e76493473573bfab13ffd378fcffdab398f0d98f9ba1f40c90eea"
PARENT_CANONICAL_SHA256 = "c48ba67ae20d8678877b0a2771e14e25c811cd09fbc3de591e3b10e3cf0addf3"
CHANGED_KEYS = prior_candidate.EXPECTED_CHANGED_KEYS
ADAPTER_PATH = Path(__file__).resolve()


def _sha(path: Path) -> str:
    return batch._sha256(Path(path))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parent(root: Path, plan: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    path = root / PARENT_FILENAME
    value = prior_candidate._read_canonical(path, "V110_PARENT_V109")
    if (_sha(path) != PARENT_PHYSICAL_SHA256 or value.get("canonical_sha256") != PARENT_CANONICAL_SHA256 or
            value.get("schema") != "signalforge_historical_batch_runtime_transition_v109" or
            Path(value.get("batch_root", "")).resolve() != root.resolve() or
            value.get("campaign_id") != plan.get("campaign_id") or
            Path(value.get("campaign_plan_path", "")).resolve() != Path(manifest["campaign_plan"]["path"]).resolve() or
            value.get("campaign_plan_physical_sha256") != _sha(Path(manifest["campaign_plan"]["path"])) or
            value.get("campaign_plan_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
            value.get("source_calendar_sha256") != plan.get("source_calendar_sha256") or
            value.get("activation_date") != ACTIVATION_DATE or
            value.get("completed_prefix_count") != PREFIX_COUNT or
            value.get("completed_prefix_last_date") != "2026-08-21" or
            value.get("tail_dates") != list(TAIL_DATES) or
            value.get("right_censored_role_preserved") is not True or
            value.get("outcome_dependent_stage_limit") != 13 or
            value.get("forbidden_date") != FORBIDDEN_DATE):
        raise batch.BatchError("V110_PARENT_V109_BINDING_INVALID")
    evidence = value.get("completed_prefix_evidence")
    if (not isinstance(evidence, list) or len(evidence) != PREFIX_COUNT or
            value.get("completed_prefix_evidence_canonical_sha256") != batch._canonical_sha(evidence)):
        raise batch.BatchError("V110_PARENT_PREFIX_INVALID")
    v108_path = root / "batch_runtime_transition_v108.json"
    v108 = prior_candidate._read_canonical(v108_path, "V110_PARENT_V108")
    if (value.get("parent_transition_path") != str(v108_path.resolve()) or
            value.get("parent_transition_physical_sha256") != _sha(v108_path) or
            value.get("parent_transition_canonical_sha256") != v108.get("canonical_sha256") or
            v108.get("canonical_sha256") != "4debb74f0df4b2a82ea29cc1d78c85c8e4eeb5d80b6d1de82c66092d89a20047" or
            _sha(v108_path) != "111afb16df0d7b7222f3319e98c3213ee5dbcbbbd7463a5ce144663b8eb57524"):
        raise batch.BatchError("V110_PARENT_V108_CHAIN_INVALID")
    return value


def _inventory() -> dict[str, dict[str, str]]:
    model_binding = json.loads(successor_single.TAIL_DRAWDOWN_MODEL_BINDING_PATH.read_text(encoding="utf-8"))
    model_path = Path(model_binding["bound_model_map"]["path"]).resolve()
    try:
        model_path.relative_to(successor_single.ROOT.resolve())
    except ValueError as exc:
        raise batch.BatchError("V110_MODEL_MAP_OUTSIDE_REPOSITORY") from exc
    if model_path.is_symlink() or not model_path.is_file():
        raise batch.BatchError("V110_MODEL_MAP_MISSING_OR_LINKED")
    return {
        "successor_single_date_controller": {"path": str(Path(successor_single.__file__).resolve()), "sha256": _sha(Path(successor_single.__file__))},
        "successor_orchestrator": {"path": str(successor_single.ORCHESTRATOR_PATH.resolve()), "sha256": _sha(successor_single.ORCHESTRATOR_PATH)},
        "successor_batch_adapter": {"path": str(ADAPTER_PATH), "sha256": _sha(ADAPTER_PATH)},
        "tail_drawdown_history": {"path": str(successor_single.TAIL_DRAWDOWN_HISTORY_PATH.resolve()), "sha256": _sha(successor_single.TAIL_DRAWDOWN_HISTORY_PATH)},
        "tail_drawdown_model_binding": {"path": str(successor_single.TAIL_DRAWDOWN_MODEL_BINDING_PATH.resolve()), "sha256": _sha(successor_single.TAIL_DRAWDOWN_MODEL_BINDING_PATH)},
        "tail_drawdown_model_map": {"path": str(model_path), "sha256": _sha(model_path)},
        "tail_drawdown_policy": {"path": str(successor_single.TAIL_DRAWDOWN_POLICY_SOURCE_PATH.resolve()), "sha256": _sha(successor_single.TAIL_DRAWDOWN_POLICY_SOURCE_PATH)},
    }


def _tail_bindings(root: Path, manifest: dict[str, Any], parent: dict[str, Any], *, initial: bool = False) -> list[dict[str, Any]]:
    dates = manifest.get("dates", [])
    if len(dates) != 788 or [row.get("date") for row in dates[-3:]] != list(TAIL_DATES):
        raise batch.BatchError("V110_CAMPAIGN_SCOPE_INVALID")
    by_date = {row.get("date"): row for row in dates}
    if len(by_date) != 788 or FORBIDDEN_DATE in by_date:
        raise batch.BatchError("V110_FORBIDDEN_OR_DUPLICATE_DATE")
    if initial and [by_date[d].get("status") for d in TAIL_DATES] != ["FAILED", "PENDING", "PENDING"]:
        raise batch.BatchError("V110_INITIAL_TAIL_STATE_CHANGED")
    allowed = {"FAILED", "PENDING", "RUNNING", "INTERRUPTED", "COMPLETE_VERIFIED"}
    if any(by_date[d].get("status") not in allowed for d in TAIL_DATES):
        raise batch.BatchError("V110_TAIL_STATUS_INVALID")
    completed = [d for d in TAIL_DATES if by_date[d].get("status") == "COMPLETE_VERIFIED"]
    expected_last = completed[-1] if completed else "2026-08-21"
    if (any(row.get("status") != "COMPLETE_VERIFIED" for row in dates[:-3]) or
            sum(row.get("status") == "COMPLETE_VERIFIED" for row in dates) != PREFIX_COUNT + len(completed) or
            manifest.get("last_completed_date") != expected_last):
        raise batch.BatchError("V110_COMPLETED_PREFIX_OR_LAST_DATE_INVALID")
    parent_bindings = {row.get("date"): row for row in parent.get("tail_date_bindings", [])}
    if set(parent_bindings) != set(TAIL_DATES):
        raise batch.BatchError("V110_PARENT_TAIL_BINDINGS_INVALID")
    bindings = []
    for date_value in TAIL_DATES:
        row = by_date[date_value]
        path, payload, physical = successor_single._date_manifest(date_value)
        payload_identity = batch._canonical_sha(payload)
        prior_binding = parent_bindings[date_value]
        if (str(path.resolve()) != row.get("source_manifest") or physical != row.get("source_manifest_sha256") or
                payload_identity != row.get("source_payload_identity") or
                prior_binding.get("manifest_path") != str(path.resolve()) or
                prior_binding.get("manifest_sha256") != physical or
                prior_binding.get("manifest_payload_identity") != payload_identity):
            raise batch.BatchError("V110_TAIL_MANIFEST_BINDING_CHANGED:" + date_value)
        predecessor = prior_binding.get("predecessor_source_identity")
        current = successor_single._source_identity(path, physical)
        old_sources = predecessor.get("sources", {}) if isinstance(predecessor, dict) else {}
        new_sources = current.get("sources", {})
        changed = sorted(key for key in set(old_sources) | set(new_sources)
                         if old_sources.get(key) != new_sources.get(key))
        if changed != CHANGED_KEYS:
            raise batch.BatchError("V110_SOURCE_DELTA_INVALID:" + date_value + ":" + ",".join(changed))
        if any(key.startswith("stage_") and old_sources.get(key) != new_sources.get(key)
               for key in set(old_sources) | set(new_sources)):
            raise batch.BatchError("V110_STAGE_ENGINE_CHANGED:" + date_value)
        prior_candidate_successor = prior_binding.get("successor_source_identity", {})
        if (prior_candidate_successor.get("sources", {}).get("controller") == current["sources"].get("controller") or
                prior_candidate_successor.get("sources", {}).get("orchestrator") == current["sources"].get("orchestrator")):
            raise batch.BatchError("V110_SUPERSEDED_CANDIDATE_RELATION_INVALID:" + date_value)
        successor_orchestrator.validate_right_censored_candidate_scope(date_value, path, 13)
        bindings.append({
            "date": date_value, "manifest_path": str(path.resolve()),
            "manifest_sha256": physical, "manifest_payload_identity": payload_identity,
            "predecessor_source_identity": predecessor, "successor_source_identity": current,
            "changed_source_keys": changed,
        })
    failed = successor_single._read_ledger(root / "run_2026-08-24")
    first = bindings[0]
    if (failed.get("decision_date") != "2026-08-24" or
            failed.get("status") not in {"FAILED", "RUNNING", "INTERRUPTED", "COMPLETE_VERIFIED"} or
            failed.get("source_identity") not in (first["predecessor_source_identity"], first["successor_source_identity"])):
        raise batch.BatchError("V110_FAILED_DATE_IDENTITY_INVALID")
    return bindings


def _verify_prefix(root: Path, manifest: dict[str, Any], parent: dict[str, Any]) -> list[dict[str, Any]]:
    evidence = parent.get("completed_prefix_evidence", [])
    if len(evidence) != PREFIX_COUNT or evidence[-1].get("date") != "2026-08-21":
        raise batch.BatchError("V110_PREFIX_SCOPE_INVALID")
    batch._verify_reusable_transition_prefix(root, manifest, ACTIVATION_DATE, evidence)
    return evidence


def _construct(root: Path) -> dict[str, Any]:
    root = predecessor_single.ensure_owned_root(Path(root))
    with batch._controller_lock():
        manifest = batch._read_manifest(root)
        batch._validate_calendar_binding(manifest)
        if manifest.get("active_process") and predecessor_single.process_is_same(manifest["active_process"]):
            raise batch.BatchError("V110_REQUIRES_STOPPED_CAMPAIGN")
        plan, rows = prior_candidate._load_plan(root, manifest)
        if [r.get("date") for r in rows] != [r.get("date") for r in manifest.get("dates", [])]:
            raise batch.BatchError("V110_PLAN_PROGRESS_BINDING_INVALID")
        parent = _parent(root, plan, manifest)
        prefix = _verify_prefix(root, manifest, parent)
        tail = _tail_bindings(root, manifest, parent, initial=True)
        target = root / FILENAME
        if target.exists() or target.is_symlink():
            raise batch.BatchError("V110_TRANSITION_TARGET_COLLISION")
        inventory = _inventory()
        storage = parent.get("storage_retention_policy", {})
        if (storage.get("compression_policy") != batch.ZSTD_COMPRESSION_POLICY or
                storage.get("remove_raw_after_archive") is not True or
                storage.get("minimum_free_bytes") != 75 * 1024**3):
            raise batch.BatchError("V110_STORAGE_POLICY_CHANGED")
        value: dict[str, Any] = {
            "schema": SCHEMA, "campaign_id": plan.get("campaign_id"),
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(Path(manifest["campaign_plan"]["path"]).resolve()),
            "campaign_plan_physical_sha256": _sha(Path(manifest["campaign_plan"]["path"])),
            "campaign_plan_canonical_sha256": plan.get("campaign_manifest_canonical_sha256"),
            "source_calendar_sha256": plan.get("source_calendar_sha256"),
            "parent_transition_path": str((root / PARENT_FILENAME).resolve()),
            "parent_transition_physical_sha256": PARENT_PHYSICAL_SHA256,
            "parent_transition_canonical_sha256": PARENT_CANONICAL_SHA256,
            "supersedes_unactivated_transition": "v109",
            "activation_date": ACTIVATION_DATE, "activation_date_index": PREFIX_COUNT,
            "completed_prefix_count": len(prefix), "completed_prefix_last_date": "2026-08-21",
            "completed_prefix_evidence": prefix,
            "completed_prefix_evidence_canonical_sha256": batch._canonical_sha(prefix),
            "tail_dates": list(TAIL_DATES), "tail_date_bindings": tail,
            "right_censored_role_preserved": True, "outcome_dependent_stage_limit": 13,
            "forbidden_date": FORBIDDEN_DATE,
            "superseded_candidate_source_inventory": parent.get("successor_runtime_source_inventory"),
            "successor_runtime_source_inventory": inventory,
            "storage_retention_policy": storage, "created_utc": _now(),
        }
        value["canonical_sha256"] = batch._canonical_sha(value)
        batch._atomic_json(target, value)
        return _verify(root, manifest, plan, verify_prefix=False)


def _verify(root: Path, manifest: dict[str, Any], plan: dict[str, Any], *, verify_prefix: bool = True) -> dict[str, Any]:
    root = Path(root).resolve()
    value = prior_candidate._read_canonical(root / FILENAME, "V110_TRANSITION")
    parent = _parent(root, plan, manifest)
    checks = (
        value.get("schema") == SCHEMA,
        value.get("campaign_id") == plan.get("campaign_id"),
        Path(value.get("batch_root", "")).resolve() == root,
        Path(value.get("campaign_plan_path", "")).resolve() == Path(manifest["campaign_plan"]["path"]).resolve(),
        value.get("campaign_plan_physical_sha256") == _sha(Path(manifest["campaign_plan"]["path"])),
        value.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        value.get("source_calendar_sha256") == plan.get("source_calendar_sha256"),
        value.get("parent_transition_physical_sha256") == _sha(root / PARENT_FILENAME),
        value.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256"),
        value.get("supersedes_unactivated_transition") == "v109",
        value.get("activation_date") == ACTIVATION_DATE,
        value.get("activation_date_index") == PREFIX_COUNT,
        value.get("completed_prefix_count") == PREFIX_COUNT,
        value.get("completed_prefix_last_date") == "2026-08-21",
        value.get("completed_prefix_evidence") == parent.get("completed_prefix_evidence"),
        value.get("completed_prefix_evidence_canonical_sha256") == batch._canonical_sha(parent.get("completed_prefix_evidence", [])),
        value.get("tail_dates") == list(TAIL_DATES),
        value.get("right_censored_role_preserved") is True,
        value.get("outcome_dependent_stage_limit") == 13,
        value.get("forbidden_date") == FORBIDDEN_DATE,
        value.get("storage_retention_policy") == parent.get("storage_retention_policy"),
        value.get("successor_runtime_source_inventory") == _inventory(),
    )
    if not all(checks):
        raise batch.BatchError("V110_BINDING_INVALID")
    if value.get("tail_date_bindings") != _tail_bindings(root, manifest, parent):
        raise batch.BatchError("V110_TAIL_BINDING_CHANGED")
    if verify_prefix:
        _verify_prefix(root, manifest, parent)
    return value


def _resume(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("resume-batch",))
    parser.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    root = Path(args.output_root).resolve()
    manifest = batch._read_manifest(root)
    plan, _ = prior_candidate._load_plan(root, manifest)
    _verify(root, manifest, plan)
    original_loader = batch._load_campaign_plan
    old_single = predecessor_single
    batch.single = successor_single

    def loader(path: Path, *loader_args: Any, **kwargs: Any):
        selected = batch.single
        batch.single = old_single
        try:
            return original_loader(path, *loader_args, **kwargs)
        finally:
            batch.single = selected

    batch._load_campaign_plan = loader
    return batch.main(argv)


def main(argv: list[str] | None = None) -> int:
    argsv = list(sys.argv[1:] if argv is None else argv)
    if not argsv:
        print("usage: bind-runtime-transition-v110 --output-root PATH | resume-batch --output-root PATH", file=sys.stderr)
        return 2
    if argsv[0] == "bind-runtime-transition-v110":
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        parser.add_argument("--output-root", required=True)
        args = parser.parse_args(argsv)
        result = _construct(Path(args.output_root))
        print(json.dumps({"decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_V110_BOUND",
                          "schema": result["schema"], "activation_date": result["activation_date"],
                          "completed_prefix_count": result["completed_prefix_count"],
                          "tail_dates": result["tail_dates"], "canonical_sha256": result["canonical_sha256"],
                          "transition_path": str(Path(args.output_root).resolve() / FILENAME),
                          "processing_started": False}, sort_keys=True))
        return 0
    if argsv[0] == "resume-batch":
        return _resume(argsv)
    if argsv[0] in {"batch-status", "batch-cleanup-report"}:
        return batch.main(argsv)
    print("unsupported command for v110 successor adapter", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
