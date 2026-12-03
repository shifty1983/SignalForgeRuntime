from __future__ import annotations

"""Same-campaign v109 runtime transition for the final three dates.

This adapter preserves the v108 transition and its 785-date evidence. It adds
only the corrected v102 single-date controller/orchestrator and the exact
drawdown-history inputs needed for the right-censored candidate-replay tail.
It never executes a date when binding or validating a transition.
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as predecessor_single
from tools.workflow.historical_replay import signalforge_single_operator_history_v102 as successor_single
from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v102 as successor_orchestrator


SCHEMA = "signalforge_historical_batch_runtime_transition_v109"
FILENAME = "batch_runtime_transition_v109.json"
PARENT_FILENAME = "batch_runtime_transition_v108.json"
ACTIVATION_DATE = "2026-08-24"
TAIL_DATES = ("2026-08-24", "2026-08-25", "2026-08-26")
FORBIDDEN_DATE = "2026-08-27"
EXPECTED_PREFIX_COUNT = 785
PLAN_REL = "artifacts/current_run/operator_historical_runs/full_historical_campaign_zstd_v110_floor_only/campaign_v110_v111_pathfix.json"
PARENT_PHYSICAL_SHA256 = "111afb16df0d7b7222f3319e98c3213ee5dbcbbbd7463a5ce144663b8eb57524"
PARENT_CANONICAL_SHA256 = "4debb74f0df4b2a82ea29cc1d78c85c8e4eeb5d80b6d1de82c66092d89a20047"
EXPECTED_CHANGED_KEYS = [
    "controller", "orchestrator", "tail_drawdown_history",
    "tail_drawdown_model_binding", "tail_drawdown_model_map",
    "tail_drawdown_policy",
]
ADAPTER_PATH = Path(__file__).resolve()


def _sha(path: Path) -> str:
    return batch._sha256(Path(path))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read(path: Path, label: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise batch.BatchError(label + "_MISSING_OR_LINKED")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise batch.BatchError(label + "_INVALID") from exc
    if not isinstance(value, dict):
        raise batch.BatchError(label + "_INVALID")
    return value


def _read_canonical(path: Path, label: str) -> dict[str, Any]:
    value = _read(path, label)
    supplied = value.pop("canonical_sha256", None)
    if supplied != batch._canonical_sha(value):
        raise batch.BatchError(label + "_CANONICAL_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _load_plan(root: Path, manifest: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    binding = manifest.get("campaign_plan") or {}
    plan_path = Path(binding.get("path", "")).resolve()
    if (binding.get("schema") != batch.CAMPAIGN_SCHEMA_ZSTD_V110 or
            plan_path != (Path.cwd() / PLAN_REL).resolve()):
        raise batch.BatchError("V109_CAMPAIGN_PLAN_IDENTITY_INVALID")
    # Plan validation permits the already versioned runtime transition chain;
    # v109 independently validates its exact parent and prefix below.
    return batch._load_campaign_plan(
        plan_path, transition_root=root, transition_manifest=manifest,
        allow_transition_successor_preparation=True,
    )


def _parent_v108(root: Path, plan: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    path = root / PARENT_FILENAME
    parent = _read_canonical(path, "V109_PARENT_V108")
    if (_sha(path) != PARENT_PHYSICAL_SHA256 or
            parent.get("canonical_sha256") != PARENT_CANONICAL_SHA256 or
            parent.get("schema") != "signalforge_historical_batch_runtime_transition_v108" or
            Path(parent.get("batch_root", "")).resolve() != root.resolve() or
            parent.get("campaign_id") != plan.get("campaign_id") or
            Path(parent.get("campaign_plan_path", "")).resolve() != Path(manifest["campaign_plan"]["path"]).resolve() or
            parent.get("campaign_plan_physical_sha256") != _sha(Path(manifest["campaign_plan"]["path"])) or
            parent.get("campaign_plan_canonical_sha256") != plan.get("campaign_manifest_canonical_sha256") or
            parent.get("source_calendar_sha256") != plan.get("source_calendar_sha256") or
            parent.get("activation_date") != ACTIVATION_DATE or
            parent.get("completed_prefix_count") != EXPECTED_PREFIX_COUNT or
            parent.get("completed_prefix_last_date") != "2026-08-21" or
            parent.get("tail_dates") != list(TAIL_DATES) or
            parent.get("right_censored_role_preserved") is not True or
            parent.get("outcome_dependent_stage_limit") != 13 or
            parent.get("forbidden_date") != FORBIDDEN_DATE):
        raise batch.BatchError("V109_PARENT_V108_BINDING_INVALID")
    evidence = parent.get("completed_prefix_evidence")
    if (not isinstance(evidence, list) or len(evidence) != EXPECTED_PREFIX_COUNT or
            parent.get("completed_prefix_evidence_canonical_sha256") != batch._canonical_sha(evidence)):
        raise batch.BatchError("V109_PARENT_PREFIX_EVIDENCE_INVALID")
    parent_path = root / batch.RUNTIME_TRANSITION_V107_FILENAME
    parent_v107 = batch._read_transition_v107(root)
    if (parent.get("parent_transition_path") != str(parent_path.resolve()) or
            parent.get("parent_transition_physical_sha256") != _sha(parent_path) or
            parent.get("parent_transition_canonical_sha256") != parent_v107.get("canonical_sha256")):
        raise batch.BatchError("V109_PARENT_V107_CHAIN_INVALID")
    return parent


def _identity_pair(date_value: str, manifest_path: Path, manifest_sha: str,
                   payload: dict[str, Any], parent_binding: dict[str, Any]) -> dict[str, Any]:
    old = parent_binding.get("successor_source_identity")
    new = successor_single._source_identity(manifest_path, manifest_sha)
    old_sources = old.get("sources") if isinstance(old, dict) else None
    new_sources = new.get("sources") if isinstance(new, dict) else None
    if not isinstance(old_sources, dict) or not isinstance(new_sources, dict):
        raise batch.BatchError("V109_SOURCE_IDENTITY_INVALID:" + date_value)
    changed = sorted(key for key in set(old_sources) | set(new_sources)
                     if old_sources.get(key) != new_sources.get(key))
    if changed != EXPECTED_CHANGED_KEYS:
        raise batch.BatchError("V109_UNEXPECTED_SOURCE_DELTA:" + date_value + ":" + ",".join(changed))
    for key in set(old_sources) | set(new_sources):
        if key.startswith("stage_") and old_sources.get(key) != new_sources.get(key):
            raise batch.BatchError("V109_STAGE_ENGINE_CHANGED:" + date_value + ":" + key)
    successor_orchestrator.validate_right_censored_candidate_scope(date_value, manifest_path, 13)
    return {
        "date": date_value,
        "manifest_path": str(manifest_path.resolve()),
        "manifest_sha256": manifest_sha,
        "manifest_payload_identity": batch._canonical_sha(payload),
        "predecessor_source_identity": old,
        "successor_source_identity": new,
        "changed_source_keys": changed,
    }


def _tail_bindings(root: Path, manifest: dict[str, Any], parent: dict[str, Any],
                   *, initial: bool = False) -> list[dict[str, Any]]:
    rows = manifest.get("dates")
    if not isinstance(rows, list) or len(rows) != 788:
        raise batch.BatchError("V109_CAMPAIGN_DATE_COUNT_INVALID")
    by_date = {row.get("date"): row for row in rows}
    if (len(by_date) != 788 or [row.get("date") for row in rows[-3:]] != list(TAIL_DATES) or
            FORBIDDEN_DATE in by_date):
        raise batch.BatchError("V109_CAMPAIGN_TAIL_SCOPE_INVALID")
    if initial and [by_date[d].get("status") for d in TAIL_DATES] != ["FAILED", "PENDING", "PENDING"]:
        raise batch.BatchError("V109_INITIAL_TAIL_STATE_CHANGED")
    allowed = {"FAILED", "PENDING", "RUNNING", "INTERRUPTED", "COMPLETE_VERIFIED"}
    if any(by_date[d].get("status") not in allowed for d in TAIL_DATES):
        raise batch.BatchError("V109_TAIL_STATUS_INVALID")
    if any(by_date[d].get("status") == "COMPLETE_VERIFIED" and
           any(by_date[earlier].get("status") != "COMPLETE_VERIFIED" for earlier in TAIL_DATES[:index])
           for index, d in enumerate(TAIL_DATES)):
        raise batch.BatchError("V109_TAIL_COMPLETION_ORDER_INVALID")
    completed_tail = [date_value for date_value in TAIL_DATES
                      if by_date[date_value].get("status") == "COMPLETE_VERIFIED"]
    expected_last = completed_tail[-1] if completed_tail else "2026-08-21"
    if (any(row.get("status") != "COMPLETE_VERIFIED" for row in rows[:-3]) or
            sum(row.get("status") == "COMPLETE_VERIFIED" for row in rows) !=
            EXPECTED_PREFIX_COUNT + sum(by_date[d].get("status") == "COMPLETE_VERIFIED" for d in TAIL_DATES) or
            manifest.get("last_completed_date") != expected_last):
        raise batch.BatchError("V109_COMPLETED_PREFIX_OR_LAST_DATE_INVALID")

    parent_by_date = {row.get("date"): row for row in parent.get("tail_date_bindings", [])}
    if set(parent_by_date) != set(TAIL_DATES):
        raise batch.BatchError("V109_PARENT_TAIL_BINDING_INVALID")
    result: list[dict[str, Any]] = []
    for date_value in TAIL_DATES:
        row = by_date[date_value]
        source_path, payload, physical = successor_single._date_manifest(date_value)
        if (str(source_path.resolve()) != row.get("source_manifest") or
                physical != row.get("source_manifest_sha256") or
                batch._canonical_sha(payload) != row.get("source_payload_identity")):
            raise batch.BatchError("V109_TAIL_MANIFEST_BINDING_CHANGED:" + date_value)
        parent_binding = parent_by_date[date_value]
        if (parent_binding.get("manifest_path") != str(source_path.resolve()) or
                parent_binding.get("manifest_sha256") != physical or
                parent_binding.get("manifest_payload_identity") != batch._canonical_sha(payload)):
            raise batch.BatchError("V109_PARENT_TAIL_MANIFEST_CHANGED:" + date_value)
        binding = _identity_pair(date_value, source_path, physical, payload, parent_binding)
        result.append(binding)

    failed_ledger = successor_single._read_ledger(root / "run_2026-08-24")
    first = result[0]
    owner_source_identity = failed_ledger.get("source_identity")
    status = failed_ledger.get("status")
    allowed_identities = {
        "FAILED": (first["predecessor_source_identity"], first["successor_source_identity"]),
        "RUNNING": (first["successor_source_identity"],),
        "INTERRUPTED": (first["successor_source_identity"],),
        "COMPLETE_VERIFIED": (first["successor_source_identity"],),
    }
    if (failed_ledger.get("decision_date") != "2026-08-24" or
            status not in allowed_identities or owner_source_identity not in allowed_identities[status]):
        raise batch.BatchError("V109_FAILED_DATE_PREDECESSOR_BINDING_INVALID")
    return result


def _validate_parent_prefix(root: Path, manifest: dict[str, Any], parent: dict[str, Any]) -> list[dict[str, Any]]:
    evidence = parent["completed_prefix_evidence"]
    if len(evidence) != EXPECTED_PREFIX_COUNT or evidence[-1].get("date") != "2026-08-21":
        raise batch.BatchError("V109_COMPLETED_PREFIX_SCOPE_INVALID")
    batch._verify_reusable_transition_prefix(root, manifest, ACTIVATION_DATE, evidence)
    return evidence


def _successor_inventory() -> dict[str, dict[str, str]]:
    model_binding = json.loads(successor_single.TAIL_DRAWDOWN_MODEL_BINDING_PATH.read_text(encoding="utf-8"))
    model_path = Path(model_binding["bound_model_map"]["path"]).resolve()
    try:
        model_path.relative_to(successor_single.ROOT.resolve())
    except ValueError as exc:
        raise batch.BatchError("V109_MODEL_MAP_OUTSIDE_REPOSITORY") from exc
    if model_path.is_symlink() or not model_path.is_file():
        raise batch.BatchError("V109_MODEL_MAP_MISSING_OR_LINKED")
    return {
        "successor_single_date_controller": {
            "path": str(Path(successor_single.__file__).resolve()),
            "sha256": _sha(Path(successor_single.__file__).resolve()),
        },
        "successor_orchestrator": {
            "path": str(successor_single.ORCHESTRATOR_PATH.resolve()),
            "sha256": _sha(successor_single.ORCHESTRATOR_PATH),
        },
        "successor_batch_adapter": {"path": str(ADAPTER_PATH), "sha256": _sha(ADAPTER_PATH)},
        "tail_drawdown_history": {"path": str(successor_single.TAIL_DRAWDOWN_HISTORY_PATH.resolve()),
                                  "sha256": _sha(successor_single.TAIL_DRAWDOWN_HISTORY_PATH)},
        "tail_drawdown_model_binding": {"path": str(successor_single.TAIL_DRAWDOWN_MODEL_BINDING_PATH.resolve()),
                                         "sha256": _sha(successor_single.TAIL_DRAWDOWN_MODEL_BINDING_PATH)},
        "tail_drawdown_policy": {"path": str(successor_single.TAIL_DRAWDOWN_POLICY_SOURCE_PATH.resolve()),
                                 "sha256": _sha(successor_single.TAIL_DRAWDOWN_POLICY_SOURCE_PATH)},
        "tail_drawdown_model_map": {"path": str(model_path), "sha256": _sha(model_path)},
    }


def _construct_transition(root: Path) -> dict[str, Any]:
    root = predecessor_single.ensure_owned_root(Path(root))
    with batch._controller_lock():
        manifest = batch._read_manifest(root)
        batch._validate_calendar_binding(manifest)
        if manifest.get("active_process") and predecessor_single.process_is_same(manifest["active_process"]):
            raise batch.BatchError("V109_REQUIRES_STOPPED_CAMPAIGN")
        plan, plan_rows = _load_plan(root, manifest)
        if ([row.get("date") for row in plan_rows] != [row.get("date") for row in manifest.get("dates", [])] or
                manifest.get("batch_id") != plan.get("campaign_id")):
            raise batch.BatchError("V109_PLAN_PROGRESS_BINDING_INVALID")
        parent = _parent_v108(root, plan, manifest)
        prefix = _validate_parent_prefix(root, manifest, parent)
        tail = _tail_bindings(root, manifest, parent, initial=True)
        target = root / FILENAME
        if target.exists() or target.is_symlink():
            raise batch.BatchError("V109_TRANSITION_TARGET_COLLISION")

        parent_identity = parent["successor_runtime_source_inventory"]
        inventory = _successor_inventory()
        expected_parent_inventory = parent_identity
        if (not isinstance(expected_parent_inventory, dict) or
                expected_parent_inventory.get("successor_single_date_controller", {}).get("sha256") !=
                tail[0]["predecessor_source_identity"]["sources"].get("controller") or
                expected_parent_inventory.get("successor_orchestrator", {}).get("sha256") !=
                tail[0]["predecessor_source_identity"]["sources"].get("orchestrator")):
            raise batch.BatchError("V109_PARENT_RUNTIME_INVENTORY_MISMATCH")
        storage_policy = parent.get("storage_retention_policy", {})
        if (storage_policy.get("compression_policy") != manifest.get("compression_policy") or
                storage_policy.get("remove_raw_after_archive") is not True or
                storage_policy.get("minimum_free_bytes") != 75 * 1024**3):
            raise batch.BatchError("V109_STORAGE_RETENTION_POLICY_CHANGED")

        value: dict[str, Any] = {
            "schema": SCHEMA,
            "campaign_id": plan.get("campaign_id"),
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(Path(manifest["campaign_plan"]["path"]).resolve()),
            "campaign_plan_physical_sha256": _sha(Path(manifest["campaign_plan"]["path"])),
            "campaign_plan_canonical_sha256": plan.get("campaign_manifest_canonical_sha256"),
            "source_calendar_sha256": plan.get("source_calendar_sha256"),
            "parent_transition_path": str((root / PARENT_FILENAME).resolve()),
            "parent_transition_physical_sha256": PARENT_PHYSICAL_SHA256,
            "parent_transition_canonical_sha256": PARENT_CANONICAL_SHA256,
            "activation_date": ACTIVATION_DATE,
            "activation_date_index": 785,
            "completed_prefix_count": len(prefix),
            "completed_prefix_last_date": "2026-08-21",
            "completed_prefix_evidence": prefix,
            "completed_prefix_evidence_canonical_sha256": batch._canonical_sha(prefix),
            "tail_dates": list(TAIL_DATES),
            "tail_date_bindings": tail,
            "right_censored_role_preserved": True,
            "outcome_dependent_stage_limit": 13,
            "forbidden_date": FORBIDDEN_DATE,
            "predecessor_orchestrator_sha256": tail[0]["predecessor_source_identity"]["sources"]["orchestrator"],
            "successor_orchestrator_sha256": tail[0]["successor_source_identity"]["sources"]["orchestrator"],
            "predecessor_single_date_controller_sha256": tail[0]["predecessor_source_identity"]["sources"]["controller"],
            "successor_single_date_controller_sha256": tail[0]["successor_source_identity"]["sources"]["controller"],
            "predecessor_runtime_source_inventory": parent_identity,
            "successor_runtime_source_inventory": inventory,
            "storage_retention_policy": storage_policy,
            "created_utc": _now(),
        }
        value["canonical_sha256"] = batch._canonical_sha(value)
        batch._atomic_json(target, value)
        return _verify_transition(root, manifest, plan, verify_prefix=False)


def _verify_transition(root: Path, manifest: dict[str, Any], plan: dict[str, Any],
                       *, verify_prefix: bool = True) -> dict[str, Any]:
    root = Path(root).resolve()
    path = root / FILENAME
    value = _read_canonical(path, "V109_TRANSITION")
    parent = _parent_v108(root, plan, manifest)
    checks = (
        (value.get("schema") == SCHEMA, "schema"),
        (value.get("campaign_id") == plan.get("campaign_id"), "campaign"),
        (Path(value.get("batch_root", "")).resolve() == root, "root"),
        (Path(value.get("campaign_plan_path", "")).resolve() == Path(manifest["campaign_plan"]["path"]).resolve(), "plan_path"),
        (value.get("campaign_plan_physical_sha256") == _sha(Path(manifest["campaign_plan"]["path"])), "plan_physical"),
        (value.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"), "plan_canonical"),
        (value.get("source_calendar_sha256") == plan.get("source_calendar_sha256"), "calendar"),
        (Path(value.get("parent_transition_path", "")).resolve() == (root / PARENT_FILENAME).resolve(), "parent_path"),
        (value.get("parent_transition_physical_sha256") == _sha(root / PARENT_FILENAME), "parent_physical"),
        (value.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256"), "parent_canonical"),
        (value.get("activation_date") == ACTIVATION_DATE, "activation"),
        (value.get("activation_date_index") == EXPECTED_PREFIX_COUNT, "activation_index"),
        (value.get("completed_prefix_count") == EXPECTED_PREFIX_COUNT, "prefix_count"),
        (value.get("completed_prefix_last_date") == "2026-08-21", "prefix_last_date"),
        (value.get("tail_dates") == list(TAIL_DATES), "tail_dates"),
        (value.get("right_censored_role_preserved") is True, "role"),
        (value.get("outcome_dependent_stage_limit") == 13, "outcome_limit"),
        (value.get("forbidden_date") == FORBIDDEN_DATE, "forbidden_date"),
        (value.get("completed_prefix_evidence_canonical_sha256") ==
         batch._canonical_sha(value.get("completed_prefix_evidence", [])), "prefix_digest"),
        (value.get("completed_prefix_evidence") == parent.get("completed_prefix_evidence"), "prefix_parent_parity"),
    )
    failed = next((name for ok, name in checks if not ok), None)
    if failed:
        raise batch.BatchError("V109_BINDING_INVALID:" + failed)
    if (value.get("predecessor_runtime_source_inventory") != parent.get("successor_runtime_source_inventory") or
            value.get("successor_runtime_source_inventory") != _successor_inventory()):
        raise batch.BatchError("V109_RUNTIME_INVENTORY_CHANGED")
    if verify_prefix:
        _validate_parent_prefix(root, manifest, parent)
    if value.get("tail_date_bindings") != _tail_bindings(root, manifest, parent):
        raise batch.BatchError("V109_TAIL_BINDING_CHANGED")
    storage = value.get("storage_retention_policy", {})
    if (storage != parent.get("storage_retention_policy") or
            storage.get("compression_policy") != batch.ZSTD_COMPRESSION_POLICY or
            storage.get("remove_raw_after_archive") is not True or
            storage.get("minimum_free_bytes") != 75 * 1024**3):
        raise batch.BatchError("V109_STORAGE_POLICY_CHANGED")
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
    by_date = {row.get("date"): row for row in manifest.get("dates", [])}
    for date_value in TAIL_DATES:
        row = by_date[date_value]
        if row.get("status") != "COMPLETE_VERIFIED":
            continue
        run_root = root / f"run_{date_value}"
        ledger = successor_single._read_ledger(run_root)
        snapshot = batch._date_snapshot(run_root, date_value, row["source_manifest_sha256"])
        archive = retention.verify_zstd_retention(run_root, date_value, row["source_manifest_sha256"])
        if (ledger.get("source_identity") != next(x["successor_source_identity"] for x in value["tail_date_bindings"] if x["date"] == date_value) or
                ledger.get("session_role") != "RIGHT_CENSORED" or
                ledger.get("outcome_availability") != "RIGHT_CENSORED_NOT_AVAILABLE_FOR_OUTCOME_DEPENDENT_ANALYSIS" or
                snapshot.get("status") != "COMPLETE_VERIFIED" or len(snapshot.get("stage_statuses", {})) != 12 or
                archive.get("status") != "COMPLETE_VERIFIED"):
            raise batch.BatchError("V109_COMPLETED_TAIL_EVIDENCE_INVALID:" + date_value)
    return value


def _resume(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("resume-batch",))
    parser.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    root = Path(args.output_root).resolve()
    manifest = batch._read_manifest(root)
    plan, _rows = _load_plan(root, manifest)
    _verify_transition(root, manifest, plan)

    original_loader = batch._load_campaign_plan
    old_single = predecessor_single
    batch.single = successor_single

    def source_transition_aware_loader(path: Path, *loader_args: Any, **kwargs: Any):
        current_single = batch.single
        batch.single = old_single
        try:
            loaded = original_loader(path, *loader_args, **kwargs)
        finally:
            batch.single = current_single
        return loaded

    batch._load_campaign_plan = source_transition_aware_loader
    return batch.main(argv)


def main(argv: list[str] | None = None) -> int:
    argsv = list(sys.argv[1:] if argv is None else argv)
    if not argsv:
        print("usage: bind-runtime-transition-v109 --output-root PATH | resume-batch --output-root PATH", file=sys.stderr)
        return 2
    if argsv[0] == "bind-runtime-transition-v109":
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        parser.add_argument("--output-root", required=True)
        args = parser.parse_args(argsv)
        result = _construct_transition(Path(args.output_root))
        print(json.dumps({"decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_V109_BOUND",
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
    print("unsupported command for v109 successor adapter", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
