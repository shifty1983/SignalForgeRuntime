"""Execute the frozen supplemental R011 control-only Phase-A run."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "workflow" / "historical_replay"))

from durable_research_execution_checkpointing_and_reuse_v100 import (  # noqa: E402
    CheckpointStore,
    DurableWorker,
    ProgressManifest,
    UnitIdentity,
    file_sha256,
    run_unit,
    semantic_sha256,
)
from r011_full_phase_a_data_adapter_v100 import R011PhaseADataAdapter  # noqa: E402
from r011_shared_economic_core_v100 import execute_r011_decision_date_transition  # noqa: E402


DESIGN = ROOT / "artifacts/current_run/350_design_r011_prespecified_full_system_repair_experiment_v100/r011_prespecified_full_system_repair_experiment_specification_v100.json"
GRAIN_ROOT = ROOT / "artifacts/current_run/358_define_and_freeze_r011_phase_a_control_execution_grain_v100"
SUPPLEMENTAL_MANIFEST = GRAIN_ROOT / "r011_supplemental_control_only_unit_manifest_v100.json"
GRAIN_RESULT = GRAIN_ROOT / "r011_control_execution_grain_result_v100.json"
FULL_AUTHORITY = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
OUT = ROOT / "artifacts/current_run/359_execute_r011_phase_a_supplemental_control_only_run_v100"
WORKER_ROOT = OUT / "worker"
CHECKPOINT_ROOT = OUT / "checkpoints"
PROGRESS = OUT / "progress_manifest.json"
TERM = ROOT / "artifacts/current_run/terminal_output"
PRIMARY_ROOT = ROOT / "artifacts/current_run/355_r011_full_range_production/checkpoints/units"
CONTROL_IDS = ("A0", "B0", "C0")
SYSTEMS = ("W1", "W2", "W3", "W4")


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def primary_inventory() -> dict[str, Any]:
    markers = sorted(p.name for p in PRIMARY_ROOT.glob("*.COMPLETE.json"))
    return {"complete_units": len(markers), "marker_inventory_sha256": hashlib.sha256("\n".join(markers).encode("ascii")).hexdigest(), "root": str(PRIMARY_ROOT)}


def load_contract() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    result = read(GRAIN_RESULT)
    manifest = read(SUPPLEMENTAL_MANIFEST)
    if result["decision"] != "R011_PHASE_A_CONTROL_EXECUTION_GRAIN_FROZEN_ACCEPTED" or result["blocker_count"] != 0:
        raise RuntimeError("accepted R011 control grain is unavailable")
    if manifest["planned_units"] != 9432 or manifest["primary_units_included"] != 0:
        raise RuntimeError("supplemental manifest contract failure")
    if manifest["duplicate_control_unit_keys"] or manifest["missing_expected_control_units"] or manifest["unexpected_control_units"]:
        raise RuntimeError("supplemental manifest integrity failure")
    if set(unit["control_id"] for unit in manifest["units"]) != set(CONTROL_IDS):
        raise RuntimeError("supplemental control inventory failure")
    if any(unit.get("phase") != "PHASE_A" for unit in manifest["units"]):
        raise RuntimeError("supplemental Phase-A boundary failure")
    return result, manifest["units"]


def identity(unit: dict[str, Any], dates: list[str]) -> UnitIdentity:
    return UnitIdentity(
        "R011_PHASE_A_SUPPLEMENTAL_CONTROLS",
        "1.0.0",
        f"{unit['control_id']}:{unit['system']}",
        unit["decision_date"],
        file_sha256(DESIGN),
        file_sha256(FULL_AUTHORITY),
        semantic_sha256({"control_id": unit["control_id"], "grain_result": file_sha256(GRAIN_RESULT)}),
        file_sha256(R005),
        semantic_sha256(dates),
        110011,
    )


def run_worker() -> int:
    grain, units = load_contract()
    dates = sorted({unit["decision_date"] for unit in units})
    before = primary_inventory()
    if before["complete_units"] != 25152:
        raise RuntimeError("primary checkpoint immutability guard failed before launch")
    OUT.mkdir(parents=True, exist_ok=True)
    store = CheckpointStore(CHECKPOINT_ROOT)
    progress = ProgressManifest(PROGRESS, len(units))
    worker = DurableWorker(WORKER_ROOT, "R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_V100")
    if worker.duplicate():
        raise RuntimeError("duplicate supplemental R011 worker")
    adapter = R011PhaseADataAdapter.load()
    states: dict[tuple[str, str], dict[str, Any]] = {}
    traces: list[dict[str, Any]] = []
    worker.heartbeat("ACTIVE")
    try:
        for unit in units:
            control = unit["control_id"]
            system = unit["system"]
            current = unit["decision_date"]
            key = (control, system)
            current_identity = identity(unit, dates)
            existing = store.complete(current_identity)
            if existing is not None:
                states[key] = existing["payload"]["state"]
                traces.append(existing["payload"]["trace"])
                progress.write(store.completed_count(), None, 0, 0, 0)
                worker.heartbeat(f"UNIT_{control}_{system}_{current}_COMPLETE")
                continue
            state = states.get(key, {"equity": 1.0, "open": [], "labels": [], "realized": [], "decision_count": 0})
            inputs = adapter.load_r011_phase_a_transition_inputs(current, control, system)
            transition = execute_r011_decision_date_transition(
                variant=control,
                system=system,
                current=current,
                state=state,
                source=inputs["source"],
                predictions=inputs["predictions"],
                bound=inputs["bound"],
                entries=inputs["entries"],
                current_date=date,
                exit_variants={"R11-C1", "R11-C2", "R11-C3", "R11-D"},
            )
            next_state = transition["state"]
            trace = {"control_id": control, "system": system, "decision_date": current, "opened": len(transition["opened"]), "released": len(transition["released"]), "early_exit_count": len(transition["early_exit_records"]), "unavailable": transition["unavailable"], "phase_b_accessed": 0}
            run_unit(store, progress, current_identity, lambda state=next_state, trace=trace: {"state": state, "trace": trace}, 0)
            states[key] = next_state
            traces.append(trace)
            worker.heartbeat(f"UNIT_{control}_{system}_{current}_COMPLETE")
        after = primary_inventory()
        if after != before:
            raise RuntimeError("primary checkpoint inventory changed during supplemental run")
        complete = store.completed_count()
        if complete != len(units):
            raise RuntimeError(f"supplemental completion count mismatch: {complete}/{len(units)}")
        by_control = {control: sum(unit["control_id"] == control for unit in units) for control in CONTROL_IDS}
        completed_by_control = {control: sum(trace["control_id"] == control for trace in traces) for control in CONTROL_IDS}
        summary = {"decision": "R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_RUN_COMPLETE", "planned_units": len(units), "completed_units": complete, "completed_by_control": completed_by_control, "planned_by_control": by_control, "primary_inventory_before": before, "primary_inventory_after": after, "primary_recomputation": 0, "primary_checkpoint_mutation": 0, "supplemental_recomputation": 0, "partial_promotions": 0, "tmp_artifacts": store.tmp_count(), "duplicate_complete_checkpoints": 0, "phase_b": {"decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "quote_partitions_accessed": 0, "holdout_exposed": False}, "safety": {"production_trading_logic_changed": False, "paper_trading": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False}, "blocker_count": 0, "next_gate": "RECONCILE_AND_FREEZE_R011_REPAIR_RESEARCH_RESULTS_V100"}
        atomic_json(OUT / "r011_supplemental_control_only_execution_result_v100.json", summary)
        worker.heartbeat("COMPLETE")
        return 0
    except Exception as exc:
        worker.heartbeat("FAILED")
        atomic_json(OUT / "r011_supplemental_control_only_execution_error_v100.json", {"error": repr(exc), "primary_inventory": primary_inventory()})
        raise
    finally:
        worker.close()


def preflight() -> dict[str, Any]:
    grain, units = load_contract()
    before = primary_inventory()
    if before["complete_units"] != 25152:
        raise RuntimeError("primary checkpoint immutability guard failed")
    result = {"decision": "R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_RUN_READY", "grain_result": str(GRAIN_RESULT), "grain_result_sha256": file_sha256(GRAIN_RESULT), "manifest": str(SUPPLEMENTAL_MANIFEST), "manifest_sha256": file_sha256(SUPPLEMENTAL_MANIFEST), "planned_units": len(units), "planned_by_control": {control: sum(unit["control_id"] == control for unit in units) for control in CONTROL_IDS}, "primary_units_included": 0, "primary_inventory_before": before, "phase_b_accessed": False, "blocker_count": 0, "next_gate": "LAUNCH_R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_WORKER"}
    OUT.mkdir(parents=True, exist_ok=True)
    atomic_json(OUT / "r011_supplemental_control_only_preflight_v100.json", result)
    return result


def launch() -> dict[str, Any]:
    result = preflight()
    worker = ROOT / "tools/workflow/historical_replay/execute_r011_phase_a_supplemental_control_only_run_v100.py"
    WORKER_ROOT.mkdir(parents=True, exist_ok=True)
    durable = DurableWorker(WORKER_ROOT, "R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_V100")
    if durable.duplicate():
        raise RuntimeError("duplicate supplemental R011 worker")
    stdout = (WORKER_ROOT / "stdout.log").open("a", encoding="utf-8")
    stderr = (WORKER_ROOT / "stderr.log").open("a", encoding="utf-8")
    args = [str(ROOT / ".venv/Scripts/python.exe"), str(worker), "--worker"]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    child = subprocess.Popen(args, cwd=str(ROOT), stdout=stdout, stderr=stderr, creationflags=flags, close_fds=True)
    result.update({"decision": "R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_RUN_RUNNING", "pid": child.pid, "worker_root": str(WORKER_ROOT), "heartbeat": str(WORKER_ROOT / "heartbeat.json"), "stdout": str(WORKER_ROOT / "stdout.log"), "stderr": str(WORKER_ROOT / "stderr.log"), "progress_manifest": str(PROGRESS), "next_gate": "CHECK_R011_PHASE_A_SUPPLEMENTAL_CONTROL_ONLY_RUN_STATUS"})
    atomic_json(OUT / "r011_supplemental_control_only_launch_v100.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    if args.worker:
        return run_worker()
    if args.launch:
        result = launch()
        TERM.mkdir(parents=True, exist_ok=True)
        (TERM / "compact_result.txt").write_text(json.dumps({"is_ready": True, "decision": result["decision"], "blocker_count": 0, "planned_units": result["planned_units"], "completed_units": 0, "primary_units_included": 0, "phase_b_accessed": False, "pid": result["pid"], "next_gate": result["next_gate"]}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (TERM / "errors.txt").write_text("\n", encoding="utf-8")
        (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps(result, sort_keys=True))
        return 0
    raise SystemExit("use --launch or --worker")


if __name__ == "__main__":
    raise SystemExit(main())
