"""Detached durable R011 worker with bounded canary validation mode."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OWNER = ROOT / "artifacts/current_run/354_implement_r011_prespecified_full_system_repair_experiment_v100_execution_owner"
PRODUCTION_ROOT = ROOT / "artifacts/current_run/355_r011_full_range_production"
PRODUCTION_MANIFEST = OWNER / "r011_full_phase_a_execution_unit_manifest_v100.json"
FULL_AUTHORITY_RESULT = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_outcome_authority_binding_result_v100.json"
sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))
from durable_research_execution_checkpointing_and_reuse_v100 import CheckpointStore, DurableWorker, ProgressManifest, UnitIdentity, file_sha256, run_unit, semantic_sha256  # noqa: E402
from r011_shared_economic_core_v100 import execute_r011_decision_date_transition, validate_phase_a_date, validate_state  # noqa: E402
from r011_full_phase_a_data_adapter_v100 import DESIGN, R005, R011PhaseADataAdapter  # noqa: E402


def write_progress(path: Path, value: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def run_canary(root: Path, force_after: int | None = None) -> int:
    root = root.resolve()
    import run_r011_repair_execution_canary_v100 as canary

    source = canary.read(canary.R007)
    raw = canary.read(canary.R005)
    predictions = {}
    from collections import defaultdict
    predictions = defaultdict(dict)
    for row in raw:
        predictions[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row.get("target")] = float(row["estimate"])
    dates = canary.dates_for(source)
    full_authority = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100/r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"
    bound = canary.load_bound(full_authority)
    entries = canary.load_entry_values(dates)
    (root / "economic" / "checkpoints" / "units").mkdir(parents=True, exist_ok=True)
    worker = DurableWorker(root / "worker", "R011_DURABLE_ECONOMIC_WORKER_V100")
    if worker.duplicate():
        raise RuntimeError("duplicate R011 durable worker")
    worker.heartbeat("ACTIVE")
    progress = root / "progress_manifest.json"
    started = time.time()
    write_progress(progress, {"planned_units": len(canary.VARIANTS) * len(canary.SYSTEMS) * len(dates), "completed_units": 0, "remaining_units": len(canary.VARIANTS) * len(canary.SYSTEMS) * len(dates), "worker_pid": os.getpid(), "heartbeat": time.time(), "latest_error": None})
    try:
        traces, completed, unavailable, forced, _ = canary.simulate(root / "economic", source, predictions, dates, bound, entries, force_after=force_after, transition_fn=execute_r011_decision_date_transition)
        for trace in traces:
            validate_phase_a_date(trace["decision_date"])
        worker.heartbeat("COMPLETE" if not forced else "FORCED_INTERRUPTION")
        elapsed = max(0.001, time.time() - started)
        write_progress(progress, {"planned_units": len(canary.VARIANTS) * len(canary.SYSTEMS) * len(dates), "completed_units": completed, "remaining_units": max(0, len(canary.VARIANTS) * len(canary.SYSTEMS) * len(dates) - completed), "current_unit": None, "worker_pid": os.getpid(), "heartbeat": time.time(), "elapsed_runtime_seconds": elapsed, "units_per_hour": completed * 3600 / elapsed, "latest_error": None, "unavailable": unavailable})
        return 0
    except Exception as exc:
        worker.heartbeat("FAILED")
        write_progress(progress, {"worker_pid": os.getpid(), "heartbeat": time.time(), "latest_error": repr(exc), "completed_units": 0})
        raise
    finally:
        worker.close()


def production_configuration() -> dict:
    manifest = json.loads(PRODUCTION_MANIFEST.read_text(encoding="utf-8"))
    authority = json.loads(FULL_AUTHORITY_RESULT.read_text(encoding="utf-8"))
    units = manifest["units"]
    dates = sorted({unit["decision_date"] for unit in units})
    free_bytes = shutil.disk_usage(ROOT).free
    floor_bytes = 70 * 1024**3
    reserve_bytes = 5 * 1024**3
    if len(units) != 25152 or len(set(tuple(sorted(x.items())) for x in units)) != 25152:
        raise RuntimeError("production unit manifest parity failure")
    if dates[0] != "2023-01-03" or dates[-1] != "2026-02-20" or any(x >= "2026-02-23" for x in dates):
        raise RuntimeError("production Phase-A boundary failure")
    if authority["decision"] != "R011_FULL_PHASE_A_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_BOUND_ACCEPTED" or not authority["r011_requirement_coverage"]["authority_complete"]:
        raise RuntimeError("full intrapath authority is not accepted")
    if free_bytes < floor_bytes + reserve_bytes:
        raise RuntimeError("production resource floor/reserve is unsafe")
    adapter = R011PhaseADataAdapter.load()
    coverage = adapter.coverage()
    if coverage["expectancy_gaps"] or coverage["risk_gaps"] or coverage["outcome_gaps"] or coverage["intrapath_gaps"] or coverage["ambiguous_bindings"]:
        raise RuntimeError("full Phase-A data adapter coverage is incomplete")
    checkpoint_root = PRODUCTION_ROOT / "checkpoints"
    artifact_root = PRODUCTION_ROOT / "results"
    checkpoint_root.mkdir(parents=True, exist_ok=True)
    artifact_root.mkdir(parents=True, exist_ok=True)
    return {"production_root": str(PRODUCTION_ROOT), "checkpoint_root": str(checkpoint_root), "artifact_root": str(artifact_root), "progress_manifest": str(PRODUCTION_ROOT / "progress_manifest.json"), "dates": len(dates), "first_date": dates[0], "last_date": dates[-1], "repairs": 8, "controls": 3, "planned_units": len(units), "completed_units": 0, "first_incomplete": units[0], "remaining_units": len(units), "free_disk_bytes": free_bytes, "hard_floor_safe": free_bytes >= floor_bytes, "reserve_safe": free_bytes >= floor_bytes + reserve_bytes, "full_authority_valid": True, "full_data_adapter_ready": True, "adapter_coverage": coverage, "phase_b_accessed": 0, "economic_units_executed": 0}


def run_production() -> int:
    configuration = production_configuration()
    manifest = json.loads(PRODUCTION_MANIFEST.read_text(encoding="utf-8"))
    adapter = R011PhaseADataAdapter.load()
    bound = adapter.bound
    store = CheckpointStore(Path(configuration["checkpoint_root"]))
    progress = ProgressManifest(Path(configuration["progress_manifest"]), len(manifest["units"]))
    worker = DurableWorker(PRODUCTION_ROOT / "worker", "R011_FULL_PHASE_A_PRODUCTION_V100")
    if worker.duplicate():
        raise RuntimeError("duplicate R011 production worker")
    worker.heartbeat("ACTIVE")
    states: dict[tuple[str, str], dict] = {}
    try:
        for index, unit in enumerate(manifest["units"]):
            spec = unit["repair_specification"]
            system = unit["system"]
            current = unit["decision_date"]
            validate_phase_a_date(current)
            identity = UnitIdentity("R011_FULL_PHASE_A_PRODUCTION", "1.0.0", f"{spec}:{system}", current, file_sha256(DESIGN), file_sha256(FULL_AUTHORITY_RESULT), semantic_sha256({"specification": spec, "system": system}), file_sha256(R005), semantic_sha256(adapter.dates), 110011)
            existing = store.complete(identity)
            if existing is not None:
                states[(spec, system)] = existing["payload"]["state"]
                continue
            state = states.get((spec, system), {"equity": 1.0, "open": [], "labels": [], "realized": [], "decision_count": 0})
            inputs = adapter.load_r011_phase_a_transition_inputs(current, spec, system)
            transition = execute_r011_decision_date_transition(variant=spec, system=system, current=current, state=state, source=inputs["source"], predictions=inputs["predictions"], bound=bound, entries=inputs["entries"], current_date=date, exit_variants={"R11-C1", "R11-C2", "R11-C3", "R11-D"})
            next_state = transition["state"]
            trace = {"repair_specification": spec, "system": system, "decision_date": current, "opened": len(transition["opened"]), "released": len(transition["released"]), "early_exit_count": len(transition["early_exit_records"]), "unavailable": transition["unavailable"], "phase_b_accessed": 0}
            run_unit(store, progress, identity, lambda state=next_state, trace=trace: {"state": state, "trace": trace}, 0)
            states[(spec, system)] = next_state
            worker.heartbeat(f"UNIT_{spec}_{system}_{current}_COMPLETE")
        worker.heartbeat("COMPLETE")
        return 0
    except Exception:
        worker.heartbeat("FAILED")
        raise
    finally:
        worker.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--validation-root", type=Path)
    parser.add_argument("--force-after", type=int)
    parser.add_argument("--production", action="store_true")
    parser.add_argument("--execute-approved-production", action="store_true")
    parser.add_argument("--initialize-only", action="store_true")
    args = parser.parse_args()
    if args.production and args.initialize_only:
        print(json.dumps(production_configuration(), sort_keys=True))
        return 0
    if args.production:
        if not args.execute_approved_production:
            raise RuntimeError("full R011 production execution requires the approved launch gate")
        return run_production()
    if args.validation_root is None:
        raise RuntimeError("validation root is required outside production initialization")
    return run_canary(args.validation_root, args.force_after)


if __name__ == "__main__":
    raise SystemExit(main())
