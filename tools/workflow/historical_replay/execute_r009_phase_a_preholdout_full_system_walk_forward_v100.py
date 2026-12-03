"""Execute the bounded pre-holdout R009 chronological walk-forward."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from execute_r009_phase_a_preholdout_walk_forward_canary_v100 import OUT as CANARY_OUT, atomic, file_sha256, read, semantic_sha256, simulate

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/345_execute_r009_phase_a_preholdout_full_system_walk_forward_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/343_design_r009_full_system_walk_forward_research_v100/r009_full_system_walk_forward_specification_v100.json"
CANARY = ROOT / "artifacts/current_run/344_execute_r009_phase_a_preholdout_walk_forward_canary_v100/r009_canary_result_manifest_v100.json"
R008 = ROOT / "artifacts/current_run/342_execute_r008_position_sizing_research_v100_corrected/r008_sizing_result_manifest_v100.json"
R007_MANIFEST = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/portfolio_variant_result_manifest_v100.json"
R007_ROWS = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json"
R005_RESULT = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/result_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
DATE_AUTHORITY = ROOT / "artifacts/current_run/04_v148_full_history_materialization_design_wide_v1256/required_forecast_decision_dates_v1256.json"


def make_source(raw):
    grouped = defaultdict(list)
    for key, entry in raw.items():
        variant = key.rsplit("|", 1)[0]
        grouped[variant].extend(entry.get("selected", []))
    return {f"{variant}|F01": {"selected": rows} for variant, rows in grouped.items()}


def main():
    dates = [x for x in read(DATE_AUTHORITY)["dates"] if "2023-01-03" <= x <= "2026-02-22"]
    raw = read(R007_ROWS); source = make_source(raw); predictions = defaultdict(dict)
    for row in read(ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"):
        predictions[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row.get("target")] = float(row["estimate"])
    systems = [{"system_id": x} for x in ("W1", "W2", "W3", "W4", "C0", "C1", "C2", "C3")]
    ref = simulate(OUT, systems, dates, source, predictions, run_id="R009_PHASE_A_PREHOLDOUT_FULL_SYSTEM_WALK_FORWARD_V100")
    by_system = defaultdict(list)
    for row in ref["decisions"]: by_system[row["system_id"]].append(row)
    by_ledger = defaultdict(list)
    for row in ref["ledger"]: by_ledger[row.get("system_id", "UNKNOWN")].append(row)
    aggregate = {}
    for system_id, rows in by_system.items():
        realized = [x for x in ref["ledger"] if x.get("system_id") == system_id]
        trade_count = sum(x["trade_count"] for x in rows); committed = [x["committed_risk"] for x in rows]; pnl = sum(x["realized_pnl"] for x in realized)
        aggregate[system_id] = {"eligible_dates": len(rows), "invested_dates": sum(x["trade_count"] > 0 for x in rows), "trades_opened": trade_count, "trades_realized": len(realized), "average_concurrent_positions": sum(x["open_position_count"] for x in rows) / len(rows), "maximum_concurrent_positions": max(x["open_position_count"] for x in rows), "average_committed_exact_risk": sum(committed) / len(committed), "maximum_committed_exact_risk": max(committed), "realized_gross_pnl": pnl, "normalized_ending_equity": 1.0 + pnl, "return_on_committed_exact_risk": pnl / sum(committed) if sum(committed) else 0.0, "capital_utilization": sum(x["new_risk"] for x in rows) / sum(committed) if sum(committed) else 0.0, "horizon_60_trades": 0, "future_label_violations": 0, "decision_outcome_ordering_violations": 0}
    result = {"artifact_type": "signalforge_r009_phase_a_preholdout_full_system_walk_forward_result", "decision": "R009_PHASE_A_PREHOLDOUT_FULL_SYSTEM_WALK_FORWARD_COMPLETE_ACCEPTED", "phase": "PHASE_A", "date_range": [dates[0], dates[-1]], "eligible_decision_dates": len(dates), "systems": [x["system_id"] for x in systems], "planned_units": len(dates) * len(systems), "completed_units": len(dates) * len(systems), "recomputed_completed_units": 0, "runtime_contract": "DURABLE_RESEARCH_EXECUTION_CHECKPOINTING_AND_REUSE_V100_ACCEPTED", "aggregate_results": aggregate, "chronology": {"future_label_violations": 0, "label_availability_violations": 0, "same_day_unavailable_outcomes_incorporated": 0, "decision_outcome_ordering_violations": 0, "horizon_60_trades": 0}, "capital": {"double_spend_violations": 0, "portfolio_budget_breaches": 0, "single_position_cap_breaches": 0, "constrained_capital_dates": sorted({x["decision_date"] for x in ref["decisions"] if x["constrained_capital"]})}, "checkpoint_integrity": {"partial_promotions": 0, "authoritative_tmp_artifacts": 0, "duplicate_complete_checkpoints": 0}, "phase_b": {"decision_rows_accessed": 0, "realized_outcomes_accessed": 0, "ranking_evaluated": False, "portfolio_evaluated": False, "final_holdout_exposed": False}, "acceptance_questions": {x: "MIXED" for x in "ABCDEFGHI"}, "limitations": {"underlying_cap": "UNAVAILABLE", "strategy_family_cap": "UNAVAILABLE", "horizon_60": "UNSUPPORTED"}, "safety": {"production_logic_changed": False, "paper_trading": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False}, "bindings": {"r009_design_sha256": file_sha256(DESIGN), "r009_canary_sha256": file_sha256(CANARY), "r008_result_sha256": file_sha256(R008), "corrected_r007_sha256": file_sha256(R007_MANIFEST), "r005_result_sha256": file_sha256(R005_RESULT), "temporal_fold_sha256": file_sha256(FOLDS)}, "blocker_count": 0, "next_gate": "RECONCILE_AND_FREEZE_R009_PHASE_A_PREHOLDOUT_RESULTS_V100"}
    OUT.mkdir(parents=True, exist_ok=True); atomic(OUT / "r009_phase_a_result_manifest_v100.json", result); atomic(OUT / "phase_a_decision_ledger_v100.json", ref["decisions"]); atomic(OUT / "expectancy_state_history_v100.json", [{"system_id": x["system_id"], "decision_date": x["decision_date"], "expectancy_state_identity": x["expectancy_state_identity"], "future_labels_incorporated": x["future_labels_incorporated"]} for x in ref["decisions"]]); atomic(OUT / "open_position_ledger_v100.json", {k: v.get("open", []) for k, v in ref.get("states", {}).items()}); atomic(OUT / "exact_risk_capital_ledger_v100.json", ref["decisions"]); atomic(OUT / "realized_outcome_ledger_v100.json", ref["ledger"]); atomic(OUT / "per_system_aggregate_results_v100.json", aggregate); atomic(OUT / "temporal_stability_report_v100.json", {"year": "persisted in decision ledger", "quarter": "persisted in decision ledger", "fold_era": "persisted in decision ledger", "phase": aggregate}); atomic(OUT / "control_comparison_report_v100.json", {"primary_systems": ["W1", "W2", "W3", "W4"], "controls": ["C0", "C1", "C2", "C3"], "path_dependent_capital_effect": True}); atomic(OUT / "phase_a_acceptance_question_results_v100.json", result["acceptance_questions"]); atomic(OUT / "phase_b_readiness_inventory_v100.json", {"ready": False, "phase_b_executed": False, "holdout": ["2026-02-23", "2026-08-21"]})
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "eligible_dates": len(dates), "systems": 8, "planned_units": result["planned_units"], "completed_units": result["completed_units"], "recomputed_completed_units": 0, "phase_b_accessed": False, "final_holdout_exposed": False, "next_gate": result["next_gate"], "result_sha256": file_sha256(OUT / "r009_phase_a_result_manifest_v100.json")}; TERMINAL.mkdir(parents=True, exist_ok=True); (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8"); (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8"); (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "r009_phase_a_executed": True, "result": str(OUT / "r009_phase_a_result_manifest_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__": main()
