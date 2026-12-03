from __future__ import annotations

"""Narrow v108 same-campaign transition for the final right-censored dates.

The accepted v100 batch implementation remains the execution owner. This
versioned entrypoint verifies the appended v108 source/prefix binding, then
selects the v101 single-date controller for the existing campaign tail only.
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
from tools.workflow.historical_replay import signalforge_single_operator_history_v101 as successor_single
from tools.workflow.historical_replay import canonical_full_range_historical_decision_data_orchestrator_v101 as successor_orchestrator


SCHEMA = "signalforge_historical_batch_runtime_transition_v108"
FILENAME = "batch_runtime_transition_v108.json"
ACTIVATION_DATE = "2026-08-24"
TAIL_DATES = ("2026-08-24", "2026-08-25", "2026-08-26")
FORBIDDEN_DATE = "2026-08-27"
EXPECTED_PREFIX_COUNT = 785
PLAN_REL = "artifacts/current_run/operator_historical_runs/full_historical_campaign_zstd_v110_floor_only/campaign_v110_v111_pathfix.json"
PARENT_FILENAME = batch.RUNTIME_TRANSITION_V107_FILENAME
ADAPTER_PATH = Path(__file__).resolve()


def _sha(path: Path) -> str:
    return batch._sha256(Path(path))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _read(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise batch.BatchError("V108_EVIDENCE_MISSING_OR_LINKED:" + str(path))
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _source_map(identity: dict[str, Any]) -> dict[str, Any]:
    value = identity.get("sources")
    if not isinstance(value, dict):
        raise batch.BatchError("V108_SOURCE_IDENTITY_INVALID")
    return value


def _identity_pair(date_value: str, manifest_path: Path, manifest_sha: str,
                   payload: dict[str, Any]) -> dict[str, Any]:
    old = predecessor_single._source_identity(manifest_path, manifest_sha)
    new = successor_single._source_identity(manifest_path, manifest_sha)
    old_sources, new_sources = _source_map(old), _source_map(new)
    if set(old_sources) != set(new_sources):
        raise batch.BatchError("V108_SOURCE_KEY_SET_CHANGED:" + date_value)
    changed = sorted(k for k in old_sources if old_sources[k] != new_sources[k])
    if changed != ["controller", "orchestrator"]:
        raise batch.BatchError("V108_UNEXPECTED_SOURCE_DELTA:" + date_value + ":" + ",".join(changed))
    for key in old_sources:
        if key.startswith("stage_") and old_sources[key] != new_sources[key]:
            raise batch.BatchError("V108_STAGE_ENGINE_CHANGED:" + date_value + ":" + key)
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


def _check_tail_dates(root: Path, manifest: dict[str, Any], plan: dict[str, Any],
                      *, initial: bool = False) -> list[dict[str, Any]]:
    rows = manifest.get("dates")
    if not isinstance(rows, list) or len(rows) != 788:
        raise batch.BatchError("V108_CAMPAIGN_DATE_COUNT_INVALID")
    by_date = {row.get("date"): row for row in rows}
    if len(by_date) != 788 or [r.get("date") for r in rows[-3:]] != list(TAIL_DATES):
        raise batch.BatchError("V108_CAMPAIGN_TAIL_SCOPE_INVALID")
    if FORBIDDEN_DATE in by_date or plan.get("campaign_end_date") != "2026-08-26":
        raise batch.BatchError("V108_FORBIDDEN_DATE_IN_CAMPAIGN")
    expected_status = {TAIL_DATES[0]: "FAILED", TAIL_DATES[1]: "PENDING", TAIL_DATES[2]: "PENDING"}
    allowed_statuses = {"FAILED", "PENDING", "RUNNING", "INTERRUPTED", "COMPLETE_VERIFIED"}
    if initial:
        if any(by_date[d].get("status") != status for d, status in expected_status.items()):
            raise batch.BatchError("V108_TAIL_DATE_STATE_CHANGED")
    elif any(by_date[d].get("status") not in allowed_statuses for d in TAIL_DATES):
        raise batch.BatchError("V108_TAIL_DATE_STATUS_INVALID")
    if any(by_date[d].get("status") == "COMPLETE_VERIFIED" and
           any(by_date[earlier].get("status") != "COMPLETE_VERIFIED" for earlier in TAIL_DATES[:index])
           for index, d in enumerate(TAIL_DATES)):
        raise batch.BatchError("V108_TAIL_COMPLETION_ORDER_INVALID")
    completed_prefix = rows[:-3]
    tail_completed = [d for d in TAIL_DATES if by_date[d].get("status") == "COMPLETE_VERIFIED"]
    expected_last = tail_completed[-1] if tail_completed else "2026-08-21"
    if (len(completed_prefix) != EXPECTED_PREFIX_COUNT or
            any(r.get("status") != "COMPLETE_VERIFIED" for r in completed_prefix) or
            sum(r.get("status") == "COMPLETE_VERIFIED" for r in rows) != EXPECTED_PREFIX_COUNT + len(tail_completed) or
            manifest.get("last_completed_date") != expected_last or
            (manifest.get("active_process") is not None and
             predecessor_single.process_is_same(manifest.get("active_process"))) or
            (manifest.get("active_date") not in (None, *TAIL_DATES))):
        raise batch.BatchError("V108_COMPLETED_PREFIX_OR_OWNER_STATE_INVALID")
    bindings = []
    for d in TAIL_DATES:
        row = by_date[d]
        path, payload, digest = successor_single._date_manifest(d)
        if (str(path.resolve()) != row.get("source_manifest") or
                digest != row.get("source_manifest_sha256") or
                batch._canonical_sha(payload) != row.get("source_payload_identity")):
            raise batch.BatchError("V108_TAIL_MANIFEST_BINDING_CHANGED:" + d)
        bindings.append(_identity_pair(d, path, digest, payload))
    return bindings


def _load_plan_legacy(root: Path, manifest: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    binding = manifest.get("campaign_plan") or {}
    plan_path = Path(binding.get("path", "")).resolve()
    if (binding.get("schema") != batch.CAMPAIGN_SCHEMA_ZSTD_V110 or
            plan_path != (Path.cwd() / PLAN_REL).resolve()):
        raise batch.BatchError("V108_CAMPAIGN_PLAN_IDENTITY_INVALID")
    return batch._load_campaign_plan(plan_path, transition_root=root, transition_manifest=manifest)


def _construct_transition(root: Path) -> dict[str, Any]:
    root = predecessor_single.ensure_owned_root(Path(root))
    with batch._controller_lock():
        manifest = batch._read_manifest(root)
        batch._validate_calendar_binding(manifest)
        if manifest.get("active_process") and predecessor_single.process_is_same(manifest["active_process"]):
            raise batch.BatchError("V108_REQUIRES_STOPPED_CAMPAIGN")
        plan, plan_rows = _load_plan_legacy(root, manifest)
        if [r.get("date") for r in plan_rows] != [r.get("date") for r in manifest.get("dates", [])]:
            raise batch.BatchError("V108_CAMPAIGN_PLAN_DATE_BINDING_INVALID")
        tail = _check_tail_dates(root, manifest, plan, initial=True)
        transition_path = root / FILENAME
        if transition_path.exists():
            return _verify_transition(root, manifest, plan)

        parent_path = root / PARENT_FILENAME
        parent = batch._validate_runtime_transition_v107(root, plan, manifest)
        prefix = batch._transition_prefix_evidence(root, manifest, ACTIVATION_DATE)
        if len(prefix) != EXPECTED_PREFIX_COUNT or prefix[-1].get("date") != "2026-08-21":
            raise batch.BatchError("V108_COMPLETED_PREFIX_EVIDENCE_INVALID")
        batch._verify_reusable_transition_prefix(root, manifest, ACTIVATION_DATE, prefix)

        inventory = {
            "successor_single_date_controller": {
                "path": str(Path(successor_single.__file__).resolve()),
                "sha256": _sha(Path(successor_single.__file__).resolve()),
            },
            "successor_orchestrator": {
                "path": str(successor_single.ORCHESTRATOR_PATH.resolve()),
                "sha256": _sha(successor_single.ORCHESTRATOR_PATH),
            },
            "successor_batch_adapter": {
                "path": str(ADAPTER_PATH),
                "sha256": _sha(ADAPTER_PATH),
            },
        }
        storage_policy = {
            "compression_policy": manifest.get("compression_policy"),
            "remove_raw_after_archive": manifest.get("remove_raw_after_archive"),
            "maximum_archive_bytes_per_date": manifest.get("maximum_archive_bytes_per_date"),
            "minimum_free_bytes": manifest.get("volume_budget", {}).get("minimum_free_bytes"),
            "capacity_floor_bytes": predecessor_single.CAPACITY_FLOOR_BYTES,
            "capacity_reserve_bytes": predecessor_single.CAPACITY_RESERVE_BYTES,
        }
        if (storage_policy["compression_policy"] != batch.ZSTD_COMPRESSION_POLICY or
                storage_policy["remove_raw_after_archive"] is not True or
                storage_policy["minimum_free_bytes"] != 75 * 1024**3):
            raise batch.BatchError("V108_STORAGE_RETENTION_POLICY_CHANGED")
        value: dict[str, Any] = {
            "schema": SCHEMA,
            "campaign_id": plan.get("campaign_id"),
            "batch_root": str(root.resolve()),
            "campaign_plan_path": str(Path(manifest["campaign_plan"]["path"]).resolve()),
            "campaign_plan_physical_sha256": _sha(Path(manifest["campaign_plan"]["path"])),
            "campaign_plan_canonical_sha256": plan.get("campaign_manifest_canonical_sha256"),
            "source_calendar_sha256": plan.get("source_calendar_sha256"),
            "parent_transition_path": str(parent_path.resolve()),
            "parent_transition_physical_sha256": _sha(parent_path),
            "parent_transition_canonical_sha256": parent.get("canonical_sha256"),
            "activation_date": ACTIVATION_DATE,
            "activation_date_index": 785,
            "completed_prefix_count": len(prefix),
            "completed_prefix_last_date": prefix[-1]["date"],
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
            "successor_runtime_source_inventory": inventory,
            "storage_retention_policy": storage_policy,
            "v107_successor_storage_inventory_canonical_sha256": batch._canonical_sha(
                parent.get("successor_storage_runtime_source_inventory", {})),
            "created_utc": _now(),
        }
        value["canonical_sha256"] = batch._canonical_sha(value)
        # Publish once; existing transition evidence is never replaced.
        if transition_path.exists():
            raise batch.BatchError("V108_TRANSITION_TARGET_COLLISION")
        batch._atomic_json(transition_path, value)
        return _verify_transition(root, manifest, plan)


def _verify_transition(root: Path, manifest: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    root = Path(root).resolve()
    path = root / FILENAME
    value = _read(path)
    supplied = value.pop("canonical_sha256", None)
    if supplied != batch._canonical_sha(value):
        raise batch.BatchError("V108_CANONICAL_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    parent_path = root / PARENT_FILENAME
    parent = batch._validate_runtime_transition_v107(root, plan, manifest)
    checks = (
        (value.get("schema") == SCHEMA, "schema"),
        (value.get("campaign_id") == plan.get("campaign_id"), "campaign"),
        (Path(value.get("batch_root", "")).resolve() == root, "root"),
        (Path(value.get("campaign_plan_path", "")).resolve() == Path(manifest["campaign_plan"]["path"]).resolve(), "plan_path"),
        (value.get("campaign_plan_physical_sha256") == _sha(Path(manifest["campaign_plan"]["path"])), "plan_physical"),
        (value.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"), "plan_canonical"),
        (value.get("source_calendar_sha256") == plan.get("source_calendar_sha256"), "source_calendar"),
        (Path(value.get("parent_transition_path", "")).resolve() == parent_path.resolve(), "parent_path"),
        (value.get("parent_transition_physical_sha256") == _sha(parent_path), "parent_physical"),
        (value.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256"), "parent_canonical"),
        (value.get("activation_date") == ACTIVATION_DATE, "activation"),
        (value.get("activation_date_index") == 785, "activation_index"),
        (value.get("completed_prefix_count") == EXPECTED_PREFIX_COUNT, "prefix_count"),
        (value.get("completed_prefix_last_date") == "2026-08-21", "prefix_last_date"),
        (value.get("tail_dates") == list(TAIL_DATES), "tail_dates"),
        (value.get("right_censored_role_preserved") is True, "right_censored_role"),
        (value.get("outcome_dependent_stage_limit") == 13, "outcome_limit"),
        (value.get("forbidden_date") == FORBIDDEN_DATE, "forbidden_date"),
        (value.get("completed_prefix_evidence_canonical_sha256") == batch._canonical_sha(value.get("completed_prefix_evidence", [])), "prefix_digest"),
    )
    failed = next((name for ok, name in checks if not ok), None)
    if failed:
        raise batch.BatchError("V108_BINDING_INVALID:" + failed)
    current_tail = _check_tail_dates(root, manifest, plan)
    if value.get("tail_date_bindings") != current_tail:
        raise batch.BatchError("V108_TAIL_SOURCE_BINDING_CHANGED")
    if value.get("successor_runtime_source_inventory") != {
        "successor_single_date_controller": {"path": str(Path(successor_single.__file__).resolve()), "sha256": _sha(Path(successor_single.__file__).resolve())},
        "successor_orchestrator": {"path": str(successor_single.ORCHESTRATOR_PATH.resolve()), "sha256": _sha(successor_single.ORCHESTRATOR_PATH)},
        "successor_batch_adapter": {"path": str(ADAPTER_PATH), "sha256": _sha(ADAPTER_PATH)},
    }:
        raise batch.BatchError("V108_RUNTIME_SOURCE_INVENTORY_CHANGED")
    prefix = batch._transition_prefix_evidence(root, manifest, ACTIVATION_DATE)
    if prefix != value.get("completed_prefix_evidence"):
        raise batch.BatchError("V108_COMPLETED_PREFIX_CHANGED")
    batch._verify_reusable_transition_prefix(root, manifest, ACTIVATION_DATE, prefix)
    storage_policy = value.get("storage_retention_policy", {})
    if (storage_policy.get("compression_policy") != manifest.get("compression_policy") or
            storage_policy.get("remove_raw_after_archive") != manifest.get("remove_raw_after_archive") or
            storage_policy.get("maximum_archive_bytes_per_date") != manifest.get("maximum_archive_bytes_per_date") or
            storage_policy.get("minimum_free_bytes") != manifest.get("volume_budget", {}).get("minimum_free_bytes") or
            storage_policy.get("capacity_floor_bytes") != predecessor_single.CAPACITY_FLOOR_BYTES or
            storage_policy.get("capacity_reserve_bytes") != predecessor_single.CAPACITY_RESERVE_BYTES):
        raise batch.BatchError("V108_STORAGE_RETENTION_BINDING_CHANGED")
    if value.get("v107_successor_storage_inventory_canonical_sha256") != batch._canonical_sha(parent.get("successor_storage_runtime_source_inventory", {})):
        raise batch.BatchError("V108_PARENT_RUNTIME_INVENTORY_CHANGED")
    by_date = {row.get("date"): row for row in manifest.get("dates", [])}
    from tools.workflow.historical_replay import historical_storage_retention_v100 as retention
    for date_value in TAIL_DATES:
        row = by_date[date_value]
        if row.get("status") != "COMPLETE_VERIFIED":
            continue
        binding = next(x for x in value["tail_date_bindings"] if x["date"] == date_value)
        run_root = root / f"run_{date_value}"
        ledger = successor_single._read_ledger(run_root)
        snapshot = batch._date_snapshot(run_root, date_value, row["source_manifest_sha256"])
        retained = None
        if (row.get("storage_retention", {}).get("status") == "COMPLETE_VERIFIED" and
                row.get("storage_retention", {}).get("raw_removal_performed") is True):
            retained = retention.verify_zstd_retention(run_root, date_value, row["source_manifest_sha256"])
        if (ledger.get("source_identity") != binding.get("successor_source_identity") or
                ledger.get("session_role") != "RIGHT_CENSORED" or
                ledger.get("outcome_availability") != "RIGHT_CENSORED_NOT_AVAILABLE_FOR_OUTCOME_DEPENDENT_ANALYSIS" or
                snapshot.get("status") != "COMPLETE_VERIFIED" or
                len(snapshot.get("stage_statuses", {})) != 12 or
                (retained is not None and
                 (retained.get("status") != "COMPLETE_VERIFIED" or retained.get("raw_removal_performed") is not True))):
            raise batch.BatchError("V108_COMPLETED_TAIL_DATE_EVIDENCE_INVALID:" + date_value)
    return value


def _resume_through_successor(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("resume-batch",))
    parser.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    root = Path(args.output_root).resolve()
    manifest = batch._read_manifest(root)
    plan, _rows = _load_plan_legacy(root, manifest)
    _verify_transition(root, manifest, plan)

    original_loader = batch._load_campaign_plan
    old_single = predecessor_single
    batch.single = successor_single

    def source_transition_aware_loader(path: Path, *args: Any, **kwargs: Any):
        current_single = batch.single
        batch.single = old_single
        try:
            loaded = original_loader(path, *args, **kwargs)
        finally:
            batch.single = current_single
        # The old loader proves the immutable plan and complete v107 chain.
        # The v108 validator above separately proves the authorized orchestrator
        # and controller successor for only the three final dates.
        return loaded

    batch._load_campaign_plan = source_transition_aware_loader
    return batch.main(argv)


def main(argv: list[str] | None = None) -> int:
    argsv = list(sys.argv[1:] if argv is None else argv)
    if not argsv:
        print("usage: bind-runtime-transition-v108 --output-root PATH | resume-batch --output-root PATH", file=sys.stderr)
        return 2
    if argsv[0] == "bind-runtime-transition-v108":
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        parser.add_argument("--output-root", required=True)
        args = parser.parse_args(argsv)
        result = _construct_transition(Path(args.output_root))
        print(json.dumps({"decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_V108_BOUND", "schema": result["schema"], "activation_date": result["activation_date"], "completed_prefix_count": result["completed_prefix_count"], "tail_dates": result["tail_dates"], "canonical_sha256": result["canonical_sha256"], "transition_path": str(Path(args.output_root).resolve() / FILENAME), "processing_started": False}, sort_keys=True))
        return 0
    if argsv[0] == "resume-batch":
        return _resume_through_successor(argsv)
    if argsv[0] in {"batch-status", "batch-cleanup-report"}:
        return batch.main(argsv)
    print("unsupported command for v108 successor adapter", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
