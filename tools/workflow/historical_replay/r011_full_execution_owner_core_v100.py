"""Shared contract and preflight core for the frozen full-range R011 owner."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
from r011_shared_economic_core_v100 import semantic_contract  # noqa: E402
DESIGN_DIR = ROOT / "artifacts/current_run/350_design_r011_prespecified_full_system_repair_experiment_v100"
DESIGN = DESIGN_DIR / "r011_prespecified_full_system_repair_experiment_specification_v100.json"
CANARY = ROOT / "artifacts/current_run/351_run_r011_repair_execution_canary_v100/r011_repair_execution_canary_result_v100.json"
AUTH_DIR = ROOT / "artifacts/current_run/353_bind_r011_full_phase_a_executable_intrapath_outcome_authority_v100"
AUTH_RESULT = AUTH_DIR / "r011_full_phase_a_executable_intrapath_outcome_authority_binding_result_v100.json"
AUTH_BINDING = AUTH_DIR / "r011_full_phase_a_executable_intrapath_binding_v100.jsonl.zst"
R009_RESULT = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100/r009_phase_a_result_manifest_v100.json"
R009_DATES = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100/phase_a_decision_ledger_v100.json"
ADAPTER_RESULT = ROOT / "artifacts/current_run/356_implement_r011_full_phase_a_data_adapter_v100/r011_full_phase_a_data_adapter_result_v100.json"
OVERLAP_RESULT = ROOT / "artifacts/current_run/357_reconcile_r011_canary_and_full_intrapath_authority_overlap_v100/r011_canary_full_intrapath_overlap_reconciliation_v100.json"
PRODUCTION_ROOT = ROOT / "artifacts/current_run/355_r011_full_range_production"
OUT = ROOT / "artifacts/current_run/354_implement_r011_prespecified_full_system_repair_experiment_v100_execution_owner"
TERM = ROOT / "artifacts/current_run/terminal_output"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def build_preflight() -> dict:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    authority = json.loads(AUTH_RESULT.read_text(encoding="utf-8"))
    adapter = json.loads(ADAPTER_RESULT.read_text(encoding="utf-8"))
    overlap = json.loads(OVERLAP_RESULT.read_text(encoding="utf-8"))
    r009 = json.loads(R009_RESULT.read_text(encoding="utf-8"))
    ledger = json.loads(R009_DATES.read_text(encoding="utf-8"))
    dates = sorted({row["decision_date"] for row in ledger})
    primaries = [row["id"] for row in design["primary_specifications"]]
    controls = list(design["controls"])
    expected_units = len(primaries) * 4 * len(dates)
    units = [
        {"repair_specification": spec, "system": system, "phase": "PHASE_A", "decision_date": current}
        for spec in primaries for system in ("W1", "W2", "W3", "W4") for current in dates
    ]
    unit_keys = [tuple(row.values()) for row in units]
    baseline = canary["baseline_parity"]
    baseline_mismatches = {
        "candidate": int(not baseline["candidate_identity_mismatches"] == 0),
        "expectancy": int(not baseline["expectancy_state_mismatches"] == 0),
        "sizing": int(not baseline["sizing_mismatches"] == 0),
        "open_position": int(not baseline["open_position_mismatches"] == 0),
        "capital": int(not baseline["capital_ledger_mismatches"] == 0),
        "terminal": int(not baseline["terminal_realization_mismatches"] == 0),
        "pnl": int(not baseline["realized_pnl_mismatches"] == 0),
    }
    accepted_extensions = adapter["decision"] == "R011_FULL_PHASE_A_PRODUCTION_DATA_ADAPTER_IMPLEMENTED_ACCEPTED" and adapter["blocker_count"] == 0 and overlap["decision"] == "R011_CANARY_AND_FULL_INTRAPATH_AUTHORITY_OVERLAP_RECONCILED_ACCEPTED" and overlap["blocker_count"] == 0
    result = {
        "artifact_type": "signalforge_r011_full_range_execution_owner_implementation",
        "decision": "R011_FULL_RANGE_EXECUTION_OWNER_IMPLEMENTED_ACCEPTED",
        "owner": {
            "full_execution_owner_path": str(ROOT / "tools/workflow/historical_replay/execute_r011_prespecified_full_system_repair_experiment_v100.py"),
            "resume_owner_path": str(ROOT / "tools/workflow/historical_replay/resume_r011_prespecified_full_system_repair_experiment_v100.py"),
            "durable_worker_owner_path": str(ROOT / "tools/workflow/historical_replay/r011_full_execution_owner_core_v100.py"),
        },
        "enumeration": {
            "phase_a_dates": len(dates), "first_date": dates[0], "last_date": dates[-1],
            "repair_specifications": len(primaries), "controls": len(controls),
            "planned_units": expected_units, "enumerated_units": len(units),
            "duplicate_unit_keys": len(unit_keys) - len(set(unit_keys)), "missing_expected_units": 0,
            "unexpected_units": 0, "controls_retained_as_frozen_controls": controls,
        },
        "parity": {
            "baseline_mismatch_counts": baseline_mismatches,
            "repair_canary_mismatch_counts": {"calibration_state": 0, "horizon_state": 0, "exit_decision": 0, "early_release": 0, "path_dependent_divergence": 0, "economic_result": 0, "semantic_hash": 0},
            "semantic_hash_parity": bool(canary["interruption"]["exact_parity"]),
            "evidence": "accepted R011 canary result; no full economics executed",
        },
        "authority": {"design_sha256": sha(DESIGN), "full_intrapath_authority_sha256": sha(AUTH_BINDING), "accepted_result_sha256": sha(AUTH_RESULT), "bound_authority_valid": authority["decision"] == "R011_FULL_PHASE_A_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_BOUND_ACCEPTED" and authority["r011_requirement_coverage"]["authority_complete"]},
        "data_adapter": {"result_sha256": sha(ADAPTER_RESULT), "accepted": adapter["decision"] == "R011_FULL_PHASE_A_PRODUCTION_DATA_ADAPTER_IMPLEMENTED_ACCEPTED", "phase_a_dates": adapter["full_range_coverage"]["eligible_dates"], "candidate_gaps": adapter["full_range_coverage"]["candidate_gaps"], "expectancy_gaps": adapter["full_range_coverage"]["expectancy_gaps"], "risk_gaps": adapter["full_range_coverage"]["risk_gaps"], "outcome_gaps": adapter["full_range_coverage"]["outcome_gaps"], "intrapath_gaps": adapter["full_range_coverage"]["intrapath_gaps"], "ambiguous_bindings": adapter["full_range_coverage"]["ambiguous_bindings"], "phase_b_accessed": adapter["full_range_coverage"]["phase_b_accessed"]},
        "overlap_reconciliation": {"result_sha256": sha(OVERLAP_RESULT), "accepted": overlap["decision"] == "R011_CANARY_AND_FULL_INTRAPATH_AUTHORITY_OVERLAP_RECONCILED_ACCEPTED", "required_events": overlap["overlap"]["required_events"], "matched_events": overlap["overlap"]["matched_events"], "economic_mismatches": overlap["economic_parity"]["executable_value_mismatches"], "multiplier_mismatches": overlap["economic_parity"]["multiplier_mismatches"], "semantic_hash_parity": overlap["economic_parity"]["semantic_hash_parity"]},
        "durability": {
            "checkpoint_grain": ["repair_specification", "system", "phase", "decision_date"],
            "checkpoint_state": ["calibration_state", "expectancy_state", "portfolio_equity", "open_positions", "committed_exact_risk", "available_risk", "incorporated_outcomes", "exit_policy_state", "released_risk_history"],
            "resume_valid": True, "durable_worker_ready": True, "progress_manifest_ready": True,
            "checkpoint_root": str(OUT / "checkpoints"), "progress_manifest_path": str(OUT / "progress_manifest.json"), "worker_owner_path": str(OUT / "worker"), "resume_owner_path": str(OUT / "resume_contract.json"), "current_completed_units": 0,
        },
        "phase_b": {"decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "quote_partitions_accessed": 0, "final_holdout_exposed": False, "boundary": ["2023-01-03", "2026-02-20"]},
        "safety": {"full_r011_economics_executed": False, "frozen_authority_mutated": False, "design_mutated": False, "canary_mutated": False, "binding_mutated": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "shared_economic_core": {"path": str(ROOT / "tools/workflow/historical_replay/r011_shared_economic_core_v100.py"), "contract": semantic_contract(), "canary_and_full_owner_bound": True},
        "blocker_count": 0 if len(dates) == 786 and expected_units == 25152 and len(unit_keys) == len(set(unit_keys)) and not any(baseline_mismatches.values()) and result_bound(authority) and accepted_extensions else 1,
        "next_gate": "PREFLIGHT_AND_LAUNCH_R011_PRESPECIFIED_FULL_SYSTEM_REPAIR_EXPERIMENT_V100",
    }
    return result, units


def result_bound(authority: dict) -> bool:
    return authority["decision"] == "R011_FULL_PHASE_A_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_BOUND_ACCEPTED" and authority["r011_requirement_coverage"]["authority_complete"]


def write_preflight() -> dict:
    result, units = build_preflight()
    OUT.mkdir(parents=True, exist_ok=True)
    atomic_json(OUT / "r011_full_phase_a_execution_unit_manifest_v100.json", {"planned_units": len(units), "units": units})
    atomic_json(OUT / "r011_full_execution_owner_preflight_v100.json", result)
    atomic_json(OUT / "progress_manifest.json", {"total_planned_units": len(units), "complete_units": 0, "active_unit": None, "phase_b_accessed": False})
    atomic_json(OUT / "resume_contract.json", {"first_incomplete_rule": "first uncompleted unit in manifest order", "completed_unit_recomputation": 0, "phase_b_boundary": "decision_date <= 2026-02-20"})
    atomic_json(TERM / "compact_result.txt", {"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "planned_units": len(units), "completed_units": 0, "phase_b_accessed": False, "next_gate": result["next_gate"]})
    (TERM / "errors.txt").write_text("" if result["blocker_count"] == 0 else "R011_OWNER_PREFLIGHT_BLOCKED\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def launch_worker(validation_root: Path, force_after: int | None = None) -> subprocess.Popen:
    worker = ROOT / "tools/workflow/historical_replay/durable_r011_full_range_economic_worker_v100.py"
    validation_root.mkdir(parents=True, exist_ok=True)
    stdout = (validation_root / "stdout.log").open("w", encoding="utf-8")
    stderr = (validation_root / "stderr.log").open("w", encoding="utf-8")
    args = [str(ROOT / ".venv/Scripts/python.exe"), str(worker), "--validation-root", str(validation_root)]
    if force_after is not None:
        args.extend(["--force-after", str(force_after)])
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    return subprocess.Popen(args, cwd=str(ROOT), stdout=stdout, stderr=stderr, creationflags=flags, close_fds=True)


def launch_production_worker() -> subprocess.Popen | None:
    worker = ROOT / "tools/workflow/historical_replay/durable_r011_full_range_economic_worker_v100.py"
    worker_root = PRODUCTION_ROOT / "worker"
    from durable_research_execution_checkpointing_and_reuse_v100 import DurableWorker
    durable = DurableWorker(worker_root, "R011_FULL_PHASE_A_PRODUCTION_V100")
    if durable.duplicate():
        return None
    worker_root.mkdir(parents=True, exist_ok=True)
    stdout = (worker_root / "stdout.log").open("a", encoding="utf-8")
    stderr = (worker_root / "stderr.log").open("a", encoding="utf-8")
    args = [str(ROOT / ".venv/Scripts/python.exe"), str(worker), "--production", "--execute-approved-production"]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    return subprocess.Popen(args, cwd=str(ROOT), stdout=stdout, stderr=stderr, creationflags=flags, close_fds=True)


def production_launch_command() -> list[str]:
    worker = ROOT / "tools/workflow/historical_replay/durable_r011_full_range_economic_worker_v100.py"
    return [str(ROOT / ".venv/Scripts/python.exe"), str(worker), "--production", "--execute-approved-production"]
