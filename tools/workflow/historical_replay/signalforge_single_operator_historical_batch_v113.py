from __future__ import annotations

"""Append-only adapter transition fixing frozen-plan controller selection."""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v100 as batch
from tools.workflow.historical_replay import signalforge_single_operator_historical_batch_v112 as predecessor
from tools.workflow.historical_replay import signalforge_single_operator_history_v100 as frozen_plan_single
from tools.workflow.historical_replay import signalforge_single_operator_history_v103 as successor_single


SCHEMA = "signalforge_historical_batch_runtime_transition_v113"
FILENAME = "batch_runtime_transition_v113.json"
PARENT_FILENAME = predecessor.FILENAME
PARENT_SCHEMA = predecessor.SCHEMA
PARENT_PHYSICAL_SHA256 = "6411c683f3137eb03eb40266e877595ea0cdc0b1d281ef588d106a21dda7fb44"
PARENT_CANONICAL_SHA256 = "f04904da22329a6a84956487852099c4e7a423af162dc712d58ce1cb5f452336"
PLAN_REL = predecessor.PLAN_REL
ADAPTER_PATH = Path(__file__).resolve()
CONTROLLER_PATH = Path(successor_single.__file__).resolve()


def _sha(path: Path) -> str:
    return batch._sha256(Path(path))


def _canonical(value: Any) -> str:
    return batch._canonical_sha(value)


def _read_canonical(path: Path, code: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise batch.BatchError(code + "_MISSING_OR_LINKED")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise batch.BatchError(code + "_INVALID") from exc
    if not isinstance(value, dict):
        raise batch.BatchError(code + "_INVALID")
    supplied = value.pop("canonical_sha256", None)
    if supplied != _canonical(value):
        raise batch.BatchError(code + "_DIGEST_MISMATCH")
    value["canonical_sha256"] = supplied
    return value


def _load_plan(root: Path, manifest: dict[str, Any]):
    binding = manifest.get("campaign_plan") or {}
    plan_path = Path(binding.get("path", "")).resolve()
    if (binding.get("schema") != batch.CAMPAIGN_SCHEMA_ZSTD_V110 or
            plan_path != (Path.cwd() / PLAN_REL).resolve()):
        raise batch.BatchError("V113_CAMPAIGN_PLAN_IDENTITY_INVALID")
    # The frozen plan is owned by history_v100. Keep that identity selected only
    # while loading its immutable bindings; execution remains on v103.
    current = batch.single
    batch.single = frozen_plan_single
    try:
        return batch._load_campaign_plan(
            plan_path, transition_root=root, transition_manifest=manifest,
            allow_transition_successor_preparation=True,
        )
    finally:
        batch.single = current


def _parent(root: Path, manifest: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    path = root / PARENT_FILENAME
    parent = _read_canonical(path, "V113_PARENT_V112")
    if (_sha(path) != PARENT_PHYSICAL_SHA256 or
            parent.get("canonical_sha256") != PARENT_CANONICAL_SHA256 or
            parent.get("schema") != PARENT_SCHEMA):
        raise batch.BatchError("V113_PARENT_V112_BINDING_INVALID")
    predecessor._verify(root, manifest, plan)
    return parent


def _record(root: Path, plan: dict[str, Any], parent: dict[str, Any]) -> dict[str, Any]:
    inventory = parent.get("successor_runtime_source_inventory")
    controller = inventory.get("successor_single_date_controller") if isinstance(inventory, dict) else None
    if not isinstance(controller, dict):
        raise batch.BatchError("V113_PARENT_CONTROLLER_BINDING_MISSING")
    controller_path = Path(controller.get("path", "")).resolve()
    controller_hash = controller.get("sha256")
    if (controller_path != CONTROLLER_PATH or not controller_path.is_file() or
            controller_path.is_symlink() or _sha(controller_path) != controller_hash):
        raise batch.BatchError("V113_SUCCESSOR_CONTROLLER_IDENTITY_INVALID")
    if not ADAPTER_PATH.is_file() or ADAPTER_PATH.is_symlink():
        raise batch.BatchError("V113_SUCCESSOR_ADAPTER_MISSING_OR_LINKED")
    prefix = parent.get("completed_prefix_evidence")
    if (not isinstance(prefix, list) or len(prefix) != 785 or
            parent.get("completed_prefix_evidence_canonical_sha256") != _canonical(prefix)):
        raise batch.BatchError("V113_PARENT_PREFIX_INVALID")
    # The campaign plan path is a fixed v112 predecessor binding.
    plan_binding_path = (Path.cwd() / PLAN_REL).resolve()
    return {
        "schema": SCHEMA,
        "campaign_id": plan.get("campaign_id"),
        "batch_root": str(root.resolve()),
        "campaign_plan_path": str(plan_binding_path),
        "campaign_plan_physical_sha256": _sha(plan_binding_path),
        "campaign_plan_canonical_sha256": plan.get("campaign_manifest_canonical_sha256"),
        "parent_transition_path": str((root / PARENT_FILENAME).resolve()),
        "parent_transition_physical_sha256": PARENT_PHYSICAL_SHA256,
        "parent_transition_canonical_sha256": PARENT_CANONICAL_SHA256,
        "completed_prefix_count": len(prefix),
        "completed_prefix_last_date": prefix[-1]["date"],
        "completed_prefix_evidence_canonical_sha256": _canonical(prefix),
        "successor_batch_adapter_path": str(ADAPTER_PATH),
        "successor_batch_adapter_sha256": _sha(ADAPTER_PATH),
        "predecessor_single_date_controller_path": str(controller_path),
        "predecessor_single_date_controller_sha256": controller_hash,
        "successor_single_date_controller_path": str(controller_path),
        "successor_single_date_controller_sha256": controller_hash,
        "loader_context": "FROZEN_PLAN_HISTORY_V100_THEN_SUCCESSOR_EXECUTION_HISTORY_V103",
        "processing_started": False,
        "created_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }


def _verify_record(root: Path, plan: dict[str, Any], parent: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
    parent_inventory = parent.get("successor_runtime_source_inventory", {})
    controller = parent_inventory.get("successor_single_date_controller", {})
    expected_controller_path = Path(controller.get("path", "")).resolve()
    expected_controller_hash = controller.get("sha256")
    prefix = parent.get("completed_prefix_evidence", [])
    plan_path = Path(value.get("campaign_plan_path", "")).resolve()
    checks = (
        value.get("schema") == SCHEMA,
        value.get("campaign_id") == plan.get("campaign_id"),
        Path(value.get("batch_root", "")).resolve() == root.resolve(),
        plan_path.is_file() and not plan_path.is_symlink(),
        plan_path == (Path.cwd() / PLAN_REL).resolve(),
        value.get("campaign_plan_physical_sha256") == _sha(plan_path),
        value.get("campaign_plan_canonical_sha256") == plan.get("campaign_manifest_canonical_sha256"),
        Path(value.get("parent_transition_path", "")).resolve() == (root / PARENT_FILENAME).resolve(),
        value.get("parent_transition_physical_sha256") == _sha(root / PARENT_FILENAME) == PARENT_PHYSICAL_SHA256,
        value.get("parent_transition_canonical_sha256") == parent.get("canonical_sha256") == PARENT_CANONICAL_SHA256,
        value.get("completed_prefix_count") == 785 == len(prefix),
        value.get("completed_prefix_last_date") == prefix[-1].get("date") == "2026-08-21",
        value.get("completed_prefix_evidence_canonical_sha256") == _canonical(prefix) == parent.get("completed_prefix_evidence_canonical_sha256"),
        Path(value.get("predecessor_single_date_controller_path", "")).resolve() == expected_controller_path,
        value.get("predecessor_single_date_controller_sha256") == expected_controller_hash,
        Path(value.get("successor_single_date_controller_path", "")).resolve() == expected_controller_path == CONTROLLER_PATH,
        value.get("successor_single_date_controller_sha256") == expected_controller_hash == _sha(CONTROLLER_PATH),
        Path(value.get("successor_batch_adapter_path", "")).resolve() == ADAPTER_PATH,
        value.get("successor_batch_adapter_sha256") == _sha(ADAPTER_PATH),
        value.get("loader_context") == "FROZEN_PLAN_HISTORY_V100_THEN_SUCCESSOR_EXECUTION_HISTORY_V103",
        value.get("processing_started") is False,
    )
    if not all(checks):
        raise batch.BatchError("V113_BINDING_INVALID")
    return value


def _verify(root: Path, manifest: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    root = Path(root).resolve()
    parent = _parent(root, manifest, plan)
    value = _read_canonical(root / FILENAME, "V113_TRANSITION")
    return _verify_record(root, plan, parent, value)


def _construct(root: Path) -> dict[str, Any]:
    root = successor_single.ensure_owned_root(Path(root))
    with batch._controller_lock():
        manifest = batch._read_manifest(root)
        active = manifest.get("active_process")
        if active and successor_single.process_is_same(active):
            raise batch.BatchError("V113_REQUIRES_STOPPED_CAMPAIGN")
        plan, _ = _load_plan(root, manifest)
        parent = _parent(root, manifest, plan)
        target = root / FILENAME
        if target.exists() or target.is_symlink():
            raise batch.BatchError("V113_TRANSITION_TARGET_COLLISION")
        value = _record(root, plan, parent)
        value["canonical_sha256"] = _canonical(value)
        batch._atomic_json(target, value)
        return _verify(root, manifest, plan)


def _resume(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("resume-batch",))
    parser.add_argument("--output-root", required=True)
    args = parser.parse_args(argv)
    root = Path(args.output_root).resolve()
    manifest = batch._read_manifest(root)
    plan, _ = _load_plan(root, manifest)
    _verify(root, manifest, plan)

    original_loader = batch._load_campaign_plan
    original_single = batch.single
    batch.single = successor_single

    def loader(path: Path, *loader_args: Any, **kwargs: Any):
        current_single = batch.single
        batch.single = frozen_plan_single
        try:
            return original_loader(path, *loader_args, **kwargs)
        finally:
            batch.single = current_single

    batch._load_campaign_plan = loader
    try:
        return batch.main(argv)
    finally:
        batch._load_campaign_plan = original_loader
        batch.single = original_single


def main(argv: list[str] | None = None) -> int:
    argsv = list(sys.argv[1:] if argv is None else argv)
    if not argsv:
        print("usage: bind-runtime-transition-v113 --output-root PATH | resume-batch --output-root PATH", file=sys.stderr)
        return 2
    if argsv[0] == "bind-runtime-transition-v113":
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        parser.add_argument("--output-root", required=True)
        args = parser.parse_args(argsv)
        value = _construct(Path(args.output_root))
        print(json.dumps({"decision": "SAME_CAMPAIGN_RUNTIME_TRANSITION_V113_BOUND",
                          "schema": value["schema"], "completed_prefix_count": value["completed_prefix_count"],
                          "successor_batch_adapter_path": value["successor_batch_adapter_path"],
                          "successor_batch_adapter_sha256": value["successor_batch_adapter_sha256"],
                          "successor_single_date_controller_path": value["successor_single_date_controller_path"],
                          "successor_single_date_controller_sha256": value["successor_single_date_controller_sha256"],
                          "canonical_sha256": value["canonical_sha256"],
                          "transition_path": str(Path(args.output_root).resolve() / FILENAME),
                          "processing_started": False}, sort_keys=True))
        return 0
    if argsv[0] == "resume-batch":
        return _resume(argsv)
    if argsv[0] in {"batch-status", "batch-cleanup-report"}:
        return batch.main(argsv)
    print("unsupported command for v113 successor adapter", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
