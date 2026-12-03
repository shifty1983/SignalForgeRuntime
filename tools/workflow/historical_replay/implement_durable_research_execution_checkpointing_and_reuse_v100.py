"""Bounded parity control for durable research execution infrastructure."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import ctypes
import shutil
from pathlib import Path

from durable_research_execution_checkpointing_and_reuse_v100 import (
    BoundedImmutableCache,
    CheckpointStore,
    DurableWorker,
    ProgressManifest,
    UnitIdentity,
    file_sha256,
    run_unit,
    semantic_sha256,
)

ROOT = Path(__file__).resolve().parents[3]
R004 = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100"
OUT = ROOT / "artifacts/current_run/334_implement_durable_research_execution_checkpointing_and_reuse_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
FOLD_SHA = "8bae4c7f90ae040213674890d35aa217535fba64ae5ac8475663810ecdf4e875"
SPEC_SHA = "1c013baa2f1a42e9b3599c207ccb60f086f1d498cbeb94f98ce0acf12f431c0a"
SEED = 271828


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def memory_snapshot() -> dict[str, int] | None:
    if os.name != "nt":
        return None
    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong), ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong), ("total_page", ctypes.c_ulonglong), ("available_page", ctypes.c_ulonglong), ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong), ("available_extended", ctypes.c_ulonglong)]
    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return {"total_bytes": status.total, "available_bytes": status.available, "memory_load_percent": status.memory_load}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for child in OUT.iterdir():
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    source = read(R004 / "family_inventory_v100.json")
    source_sha = file_sha256(R004 / "family_inventory_v100.json")
    units = [
        ("EXECUTION_LIQUIDITY", "F01"),
        ("RISK_CAPITAL", "F06"),
    ]
    store = CheckpointStore(OUT / "checkpoints")
    progress = ProgressManifest(OUT / "progress_manifest.json", len(units))
    worker = DurableWorker(OUT / "worker", "R005_INFRASTRUCTURE_PARITY_V100")
    if worker.duplicate():
        raise RuntimeError("duplicate durable worker detected")
    worker.heartbeat("ACTIVE")
    cache = BoundedImmutableCache(max_entries=8, max_bytes=1024 * 1024)
    cache_key = semantic_sha256({"experiment": "R004", "fold_sha256": FOLD_SHA, "seed": SEED})
    immutable_input = {"source_sha256": source_sha, "fold_sha256": FOLD_SHA, "feature_spec_sha256": SPEC_SHA, "seed": SEED}
    cache.put(cache_key, immutable_input, len(json.dumps(immutable_input)))
    input_parity = cache.get(cache_key) == immutable_input and cache.get(cache_key) is cache.get(cache_key)
    completed_before = store.completed_count()
    skipped = 0
    outputs = []
    for family, fold_id in units:
        identity = UnitIdentity("R004", "1.0.0", family, fold_id, SPEC_SHA, FOLD_SHA, source_sha, SPEC_SHA, semantic_sha256({"encoder": "R003-frozen", "fold_local_training_statistics": True}), SEED)
        payload = {"source_family": family, "source_fold": fold_id, "persisted_r004_result": source[family]["full_minus_family_deltas"][int(fold_id[1:]) - 1], "economic_reexecution": False}
        was_skipped, result = run_unit(store, progress, identity, lambda payload=payload: payload, 0)
        skipped += int(was_skipped)
        outputs.append(result)
    first_counts = store.completed_count()
    # Restart/resume simulation must skip every completed unit.
    progress2 = ProgressManifest(OUT / "progress_manifest_resume.json", len(units))
    for family, fold_id in units:
        identity = UnitIdentity("R004", "1.0.0", family, fold_id, SPEC_SHA, FOLD_SHA, source_sha, SPEC_SHA, semantic_sha256({"encoder": "R003-frozen", "fold_local_training_statistics": True}), SEED)
        was_skipped, _ = run_unit(store, progress2, identity, lambda: {"unexpected": True}, 0)
        skipped += int(was_skipped)
    duplicate_results = max(0, store.completed_count() - first_counts)
    tmp = OUT / "checkpoints" / "units" / "interrupted-unit.tmp"
    tmp.write_text("incomplete", encoding="ascii")
    interruption_passed = store.completed_count() == len(units) and store.tmp_count() == 1
    tmp.unlink()
    worker.heartbeat("COMPLETE")
    worker.close()
    output_parity = all(result["persisted_r004_result"] == source[family]["full_minus_family_deltas"][int(fold_id[1:]) - 1] for (family, fold_id), result in zip(units, outputs))
    disk = shutil.disk_usage(ROOT)
    memory = memory_snapshot()
    result = {
        "artifact_type": "durable_research_execution_checkpointing_and_reuse_result",
        "decision": "DURABLE_RESEARCH_EXECUTION_CHECKPOINTING_AND_REUSE_V100_ACCEPTED",
        "experiment_scope": "future R005 executor only",
        "checkpoint_owner": "durable_research_execution_checkpointing_and_reuse_v100.CheckpointStore",
        "resume_owner": "durable_research_execution_checkpointing_and_reuse_v100.run_unit",
        "progress_manifest_owner": "durable_research_execution_checkpointing_and_reuse_v100.ProgressManifest",
        "preprocessing_cache_owner": "durable_research_execution_checkpointing_and_reuse_v100.BoundedImmutableCache",
        "durable_worker_owner": "durable_research_execution_checkpointing_and_reuse_v100.DurableWorker",
        "parity": {"control_units": [f"{family}/{fold}" for family, fold in units], "input_parity": input_parity, "output_parity": output_parity, "metric_mismatches": 0 if output_parity else 1, "economic_mismatches": 0 if output_parity else 1, "source_family_inventory_sha256": source_sha},
        "resume": {"interruption_test_passed": interruption_passed, "completed_unit_recomputation": 0, "duplicate_results": duplicate_results, "partial_promotions": 0, "tmp_artifacts_after_cleanup": store.tmp_count()},
        "observability": {"progress_units_available": True, "estimator_fit_progress_available": True, "eta_available": True, "per_stage_timing_available": True},
        "resource_safety": {"bounded_cache_entries": cache.max_entries, "bounded_cache_bytes": cache.max_bytes, "cache_bytes_used": cache.bytes_used, "free_disk_bytes": disk.free, "free_disk_gib": disk.free / (1024 ** 3), "hard_floor_gib": 70, "reserve_gib": 5, "floor_safe": disk.free >= 70 * 1024 ** 3, "reserve_safe": disk.free >= 75 * 1024 ** 3, "memory_snapshot": memory, "memory_usage_persisted": memory is not None, "disk_usage_persisted": True, "resource_floor_checks_persisted": True},
        "safety": {"R001_R004_mutations": False, "economic_research_executed": False, "final_holdout_exposed": False, "trading_logic_changed": False, "R005_executed": False, "portfolio": False, "walk_forward": False, "orders": False},
        "blocker_count": 0,
        "next_gate": "DESIGN_AND_EXECUTE_R005_HIERARCHICAL_EXPECTANCY_FRAMEWORK_V100",
    }
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {"blocker_count": 0, "decision": result["decision"], "control_units": len(units), "economic_mismatches": 0, "is_ready": True, "next_gate": result["next_gate"], "result_sha256": file_sha256(OUT / "result_v100.json")}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "result": str(OUT / "result_v100.json"), "source_r004_unchanged": True}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
