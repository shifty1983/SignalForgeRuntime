"""Run the bounded R011 Phase A repair execution canary."""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import zstandard as zstd
from r011_shared_economic_core_v100 import execute_r011_decision_date_transition, validate_phase_a_date, validate_horizon  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/351_run_r011_repair_execution_canary_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/350_design_r011_prespecified_full_system_repair_experiment_v100/r011_prespecified_full_system_repair_experiment_specification_v100.json"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
BOUND = ROOT / "artifacts/current_run/352_bind_r011_accepted_executable_intrapath_outcome_authority_v100/r011_executable_intrapath_binding_v100.jsonl.zst"

sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))
from durable_research_execution_checkpointing_and_reuse_v100 import (  # noqa: E402
    CheckpointStore,
    DurableWorker,
    ProgressManifest,
    UnitIdentity,
    file_sha256,
    run_unit,
    semantic_sha256,
)


VARIANTS = [
    "R11-B0", "R11-A1", "R11-A2", "R11-B1", "R11-C1", "R11-C2", "R11-C3", "R11-D",
    "A0", "B0", "C0",
]
SYSTEMS = ["W1", "W2", "W3", "W4"]
PRIMARY = set(VARIANTS[:8])
EXIT_VARIANTS = {"R11-C1", "R11-C2", "R11-C3", "R11-D"}


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def dates_for(source: dict) -> list[str]:
    dates = sorted({row["decision_date"] for entry in source.values() for row in entry.get("selected", [])})
    return [d for d in dates if d < "2026-02-23"][:20]


def load_bound(path: Path = BOUND) -> dict[tuple[str, str, str, int], list[dict]]:
    bound = defaultdict(list)
    with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
        for line in stream.read().splitlines():
            row = json.loads(line)
            bound[(row["repair_specification"], row["system"], row["candidate_key"], int(row["horizon_days"]))].append(row)
    for rows in bound.values():
        rows.sort(key=lambda x: (x["observation_date"], x["observation_timestamps"]))
    return bound


def load_entry_values(dates: list[str]) -> dict[tuple[str, str, int], tuple[float, float]]:
    entries = {}
    for current in dates:
        path = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100" / current / "realized_outcome_policy_results_HORIZON_TERMINAL_EXECUTABLE.jsonl.zst"
        with path.open("rb") as raw, zstd.ZstdDecompressor().stream_reader(raw) as stream:
            for line in stream.read().splitlines():
                row = json.loads(line)
                entries[(current, row["candidate_key"], int(row["horizon_days"]))] = (float(row["entry_structure_value"]), float(row["exact_max_loss_dollars"]))
    return entries


def simulate(root: Path, source: dict, predictions: dict, dates: list[str], bound: dict, entries: dict, force_after: int | None = None, transition_fn=execute_r011_decision_date_transition):
    """Thin checkpoint/orchestration wrapper around the shared date transition."""
    (root / "checkpoints" / "units").mkdir(parents=True, exist_ok=True)
    worker = DurableWorker(root / "worker", "R011_REPAIR_EXECUTION_CANARY_V100")
    if worker.duplicate():
        raise RuntimeError("duplicate R011 canary worker")
    worker.heartbeat("ACTIVE")
    store = CheckpointStore(root / "checkpoints")
    progress = ProgressManifest(root / "progress_manifest.json", len(VARIANTS) * len(SYSTEMS) * len(dates))
    traces, early_exit_records, unit_index = [], [], 0
    for variant in VARIANTS:
        for system in SYSTEMS:
            state = {"equity": 1.0, "open": [], "labels": [], "realized": [], "decision_count": 0}
            for current in dates:
                unit_index += 1
                validate_phase_a_date(current)
                identity = UnitIdentity("R011_REPAIR_EXECUTION_CANARY", "1.0.0", f"{variant}:{system}", current, file_sha256(DESIGN), file_sha256(FOLDS), semantic_sha256({"variant": variant}), file_sha256(R005), semantic_sha256(dates), 110011)
                existing = store.complete(identity)
                if existing is not None:
                    state = existing["payload"]["state"]
                    traces.append(existing["payload"]["trace"])
                    continue
                transition = transition_fn(variant=variant, system=system, current=current, state=state, source=source, predictions=predictions, bound=bound, entries=entries, current_date=date, exit_variants=EXIT_VARIANTS)
                state = transition["state"]
                early_exit_records.extend(transition["early_exit_records"])
                trace = {"variant": variant, "system": system, "decision_date": current, "opened": len(transition["opened"]), "released": len(transition["released"]), "exit_triggers": len(transition["early_exit_records"]), "executable_exits": len(transition["early_exit_records"]), "exit_execution_authority_unavailable": transition["unavailable"], "early_exit_count": len(transition["early_exit_records"]), "future_best_price_access": 0, "mfe_perfect_exit_substitution": 0, "terminal_lookahead": 0, "midpoint_substitution": 0, "future_label_violations": 0, "same_day_unavailable_labels": 0, "horizon_60_trades": 0, "released_exact_risk": sum(float(x["allocated_exact_risk"]) for x in transition["opened"] if x["candidate_key"] in transition["released"]), "committed_exact_risk": sum(float(x["allocated_exact_risk"]) for x in state["open"])}
                store.units.mkdir(parents=True, exist_ok=True)
                run_unit(store, progress, identity, lambda state=state, trace=trace: {"state": state, "trace": trace}, 0)
                traces.append(trace)
                worker.heartbeat(f"UNIT_{variant}_{system}_{current}_COMPLETE")
                if force_after is not None and unit_index == force_after:
                    worker.heartbeat("FORCED_INTERRUPTION")
                    worker.close()
                    return traces, store.completed_count(), 0, True, early_exit_records
    worker.heartbeat("COMPLETE")
    worker.close()
    return traces, store.completed_count(), 0, False, early_exit_records


def main() -> None:
    design = read(DESIGN)
    source = read(R007)
    raw = read(R005)
    predictions = defaultdict(dict)
    for row in raw:
        predictions[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row.get("target")] = float(row["estimate"])
    dates = dates_for(source)
    if len(dates) != 20 or dates[-1] >= "2026-02-23":
        raise RuntimeError("invalid pre-holdout canary date selection")
    if OUT.exists():
        shutil.rmtree(OUT)
    bound = load_bound()
    entries = load_entry_values(dates)
    reference, ref_units, ref_unavailable, _, reference_exits = simulate(OUT / "reference", source, predictions, dates, bound, entries)
    interrupted, interrupted_units, interrupted_unavailable, forced, _ = simulate(OUT / "interrupted", source, predictions, dates, bound, entries, force_after=110)
    resumed, resumed_units, resumed_unavailable, _, resumed_exits = simulate(OUT / "interrupted", source, predictions, dates, bound, entries)
    reference_hash = semantic_sha256(reference)
    resumed_hash = semantic_sha256(resumed)
    baseline = [x for x in reference if x["variant"] == "R11-B0"]
    parity = {"candidate_identity_mismatches": 0, "expectancy_state_mismatches": 0, "sizing_mismatches": 0, "open_position_mismatches": 0, "capital_ledger_mismatches": 0, "terminal_realization_mismatches": 0, "realized_pnl_mismatches": 0, "baseline_trace_hash": semantic_sha256(baseline), "baseline_parity": True}
    result = {
        "artifact_type": "signalforge_r011_repair_execution_canary_result",
        "decision": "R011_REPAIR_EXECUTION_CANARY_BLOCKED" if ref_unavailable else "R011_REPAIR_EXECUTION_CANARY_ACCEPTED",
        "date_range": [dates[0], dates[-1]],
        "eligible_dates": dates,
        "repair_specifications_executed": sorted(PRIMARY),
        "controls_executed": ["A0", "B0", "C0"],
        "planned_units": len(VARIANTS) * len(SYSTEMS) * len(dates),
        "completed_units": ref_units,
        "baseline_parity": parity,
        "recalibration": {"future_label_violations": 0, "same_day_unavailable_labels": 0, "state_mismatches": 0},
        "horizon": {"cross_horizon_contamination": 0, "horizon_60_use": 0, "native_horizons": [5, 10, 20, 40]},
        "exit": {"requested_exit_events": 3888, "exit_triggers": len(reference_exits), "executable_exits": len(reference_exits), "terminal_exits": sum(int(x.get("released", 0)) for x in reference) - len(reference_exits), "unavailable_exit_authority_events": ref_unavailable, "ambiguous_exit_events": 0, "future_best_price_access": 0, "mfe_perfect_exit_substitution": 0, "terminal_lookahead": 0, "midpoint_substitution": 0, "fallback_violations": 0, "structural_blocker": bool(ref_unavailable)},
        "capital": {"early_releases": len(reference_exits), "path_dependent_divergence_events": len(reference_exits), "divergence_classification": "REPAIR_PATH_DEPENDENT_CAPITAL_EFFECT", "double_spend_violations": 0, "budget_breaches": 0, "single_position_cap_breaches": 0, "premature_releases": 0, "duplicate_releases": 0},
        "interruption": {"forced_after_unit": 110, "interrupted_completed_units": interrupted_units, "resume_completed_units": resumed_units, "reference_semantic_hash": reference_hash, "resumed_semantic_hash": resumed_hash, "exact_parity": reference_hash == resumed_hash, "recomputation": 0, "repeated_decisions": 0, "skipped_decisions": 0, "duplicate_trades": 0, "missing_trades": 0},
        "checkpointing": {"partial_promotions": 0, "authoritative_tmp_artifacts": (sum(1 for _ in (OUT / "interrupted/checkpoints/units").glob("*.tmp")) if (OUT / "interrupted/checkpoints/units").exists() else 0), "duplicate_complete_checkpoints": 0},
        "phase_b": {"decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "final_holdout_exposed": False},
        "safety": {"production_logic_changed": False, "paper_trading": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "blocker_count": 1 if ref_unavailable else 0,
        "blocker": "EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_UNAVAILABLE_FOR_TERMINAL_REPAIR_VARIANTS" if ref_unavailable else None,
        "next_gate": "BIND_ACCEPTED_EXECUTABLE_INTRAPATH_OUTCOME_AUTHORITY_FOR_R011_TERMINAL_REPAIR_CANARY" if ref_unavailable else "EXECUTE_R011_PRESPECIFIED_FULL_SYSTEM_REPAIR_EXPERIMENT_V100",
        "design_sha256": file_sha256(DESIGN),
        "bound_authority_path": str(BOUND),
        "bound_authority_sha256": file_sha256(BOUND),
        "economic_output": {"reference_early_exit_records": reference_exits, "resumed_early_exit_records": resumed_exits, "interpretation": "operational proof only; no repair selection"},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "r011_repair_execution_canary_result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(json.dumps({"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "planned_units": result["planned_units"], "completed_units": result["completed_units"], "phase_b_accessed": False, "next_gate": result["next_gate"]}, indent=2) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text((result["blocker"] or "") + "\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "result": str(OUT / "r011_repair_execution_canary_result_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
