"""Freeze the bounded R011 Phase A repair experiment design only."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/350_design_r011_prespecified_full_system_repair_experiment_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
R010 = ROOT / "artifacts/current_run/349_execute_r010_phase_a_supported_negative_economics_attribution_v100/r010_phase_a_supported_negative_economics_attribution_result_v100.json"
R010_REPAIR = ROOT / "artifacts/current_run/348_build_minimum_r010_phase_a_attribution_authority_repair_v100/r010_phase_a_minimum_attribution_authority_repair_result_v100.json"
R009 = ROOT / "artifacts/current_run/346_reconcile_freeze_r009_phase_a_preholdout_results_v100/r009_phase_a_frozen_authority_manifest_v100.json"
R009_DESIGN = ROOT / "artifacts/current_run/343_design_r009_full_system_walk_forward_research_v100/r009_full_system_walk_forward_specification_v100.json"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def main() -> None:
    primary = [
        {"id": "R11-B0", "track": "BASELINE", "components": ["original_frozen_R009_W1_W4"], "selection": "unchanged_R009_top_10_percent", "sizing": "unchanged_R009_Z2_Z3", "exit": "C0_TERMINAL_HOLD"},
        {"id": "R11-A1", "track": "A_EXPECTANCY_RECALIBRATION", "components": ["broad_candidate_history_recalibration"], "calibration": "low_dimensional_affine_or_logit_monotone", "selection": "unchanged_R009_selection", "exit": "C0_TERMINAL_HOLD"},
        {"id": "R11-A2", "track": "A_EXPECTANCY_RECALIBRATION", "components": ["selected_population_history_recalibration"], "calibration": "low_dimensional_affine_or_logit_monotone", "selection": "unchanged_R009_selection", "exit": "C0_TERMINAL_HOLD"},
        {"id": "R11-B1", "track": "B_HORIZON_AWARE", "components": ["horizon_specific_calibration"], "horizons": [5, 10, 20, 40], "selection": "unchanged_R009_selection", "exit": "C0_TERMINAL_HOLD"},
        {"id": "R11-C1", "track": "C_TERMINAL_POLICY", "components": ["favorable_excursion_giveback"], "exit_rule": "first_executable_observation_after_positive_MFE_with_50_percent_MFE_giveback", "selection": "unchanged_R009_selection"},
        {"id": "R11-C2", "track": "C_TERMINAL_POLICY", "components": ["adverse_excursion_protection"], "exit_rule": "first_executable_observation_at_or_below_negative_50_percent_exact_max_loss", "selection": "unchanged_R009_selection"},
        {"id": "R11-C3", "track": "C_TERMINAL_POLICY", "components": ["favorable_excursion_giveback", "adverse_excursion_protection"], "exit_rule": "C1_and_C2_with_first_trigger_wins", "selection": "unchanged_R009_selection"},
        {"id": "R11-D", "track": "D_COMBINED", "components": ["R11-A2", "R11-B1", "R11-C3"], "selection": "unchanged_R009_selection", "sizing": "unchanged_R009_Z2_Z3"},
    ]
    result = {
        "artifact_type": "signalforge_r011_prespecified_full_system_repair_experiment_design",
        "decision": "R011_PRESPECIFIED_FULL_SYSTEM_REPAIR_EXPERIMENT_V100_DESIGNED",
        "purpose": "Convert supported relative information into bounded Phase A absolute-economics repair evidence without using Phase B.",
        "baseline": {"id": "R11-B0", "systems": ["W1", "W2", "W3", "W4"], "preserved": ["R005_source_expectancy", "R006_ranking", "R007_portfolio_rules", "R008_sizing", "R009_capital_accounting", "overlapping_position_semantics"]},
        "primary_specifications": primary,
        "controls": [
            {"id": "A0", "definition": "original_R005_expectancy"},
            {"id": "B0", "definition": "pooled_horizon_calibration"},
            {"id": "C0", "definition": "current_terminal_hold"},
        ],
        "search_space": {"primary_specification_count": len(primary), "control_count": 3, "target": "8 primary tracks; no broad sweep", "new_features": False, "new_ranking_models": False, "portfolio_grid_reopened": False, "sizing_grid_reopened": False},
        "recalibration_contract": {"inputs": ["probability_positive", "expected_executable_gross_pnl", "expected_return_on_exact_max_loss"], "forms": ["intercept_plus_slope_times_original_logit", "intercept_plus_slope_times_original_expectancy"], "training_rule": "only label_available_date < decision_date", "fit_scope": "chronological_train_history_with_frozen_purge_embargo", "refit_on_test": False, "nonlinear_threshold_search": False},
        "horizon_contract": {"pooled_control": "B0", "horizon_aware": "B1", "horizons": [5, 10, 20, 40], "horizon_60": "UNSUPPORTED", "drop_horizons": False, "separate_top_n_thresholds": False, "separate_ranking_models": False},
        "terminal_policy_contract": {"variants": ["C0_TERMINAL_HOLD", "C1_FAVORABLE_GIVEBACK", "C2_ADVERSE_PROTECTION", "C3_COMBINED"], "max_variants": 4, "observable_data_only": True, "executable_path_required": True, "mfe_price_as_exit": False, "midpoint_substitution": False, "future_best_price": False, "threshold_basis": "deterministic_economically_interpretable_units", "capital_release_reused_path_dependently": True},
        "combined_contract": {"id": "R11-D", "components_frozen_before_execution": ["R11-A2", "R11-B1", "R11-C3"], "dynamic_component_selection": False},
        "portfolio_contract": {"ranking": "P1_S1_TOP_10_PERCENT", "single_position_cap": "2%", "budgets": ["10%", "20%"], "sizing": ["Z2_CAPPED_EXPECTED_ROR", "Z3_EQUAL_WEIGHT_PROBABILITY_ROR"], "W1_W4_unchanged": True},
        "durable_execution": {"checkpoint_grain": ["repair_specification", "system", "phase", "decision_date"], "checkpoint_state": ["decision_date", "calibration_state", "portfolio_equity", "open_positions", "committed_exact_risk", "available_risk", "realized_outcomes_incorporated", "exit_policy_state"], "expected_full_units": len(primary) * 4 * 786, "completed_unit_recomputation_required": 0, "resume_rule": "next uncompleted decision date using persisted repair state"},
        "interruption_canary": {"required": True, "scope": "bounded chronological prefix with forced interruption and resume", "proves": ["deterministic calibration state", "deterministic exit decisions", "deterministic capital release", "no repeated decisions", "no skipped decisions", "no duplicate trades", "exact resume parity"]},
        "metric_contract": {"absolute": ["realized_gross_pnl", "return_on_exact_max_loss", "median_portfolio_date_return", "ending_equity", "positive_date_rate", "maximum_drawdown", "downside_tail", "loss_shares_worst_1_5_10_percent"], "relative_to_R009": ["delta_pnl", "delta_ror", "delta_drawdown", "delta_downside_tail", "delta_capital_utilization", "delta_positive_date_rate"], "temporal": ["fold_era", "year", "quarter", "broad_vs_concentrated"], "causal": ["trade_level_effect", "path_dependent_freed_capital_effect"]},
        "acceptance_questions": {k: v for k, v in zip("ABCDEFGHI", ["recalibration_reduces_selected_trade_bias", "recalibration_improves_absolute_economics", "horizon_aware_improves_5_20_without_exclusion", "terminal_rule_retains_favorable_excursion", "terminal_repair_improves_broad_expectancy_not_only_tail", "improvement_broad_across_time", "freed_capital_effect", "combined_repair_beats_isolated_repairs", "positive_pre_holdout_absolute_economics"])},
        "allowed_classifications": ["YES_ON_PERSISTED_EVIDENCE", "MIXED", "NO_DETECTABLE_EVIDENCE"],
        "phase_b_readiness_contract": {"phase_b_range": ["2026-02-23", "2026-08-21"], "decision_rows_accessed": 0, "outcomes_accessed": 0, "future_paths_accessed": 0, "final_holdout_exposed": False, "eligibility_requires": ["specification_frozen_before_final_test", "no_post_test_modification", "no_chronology_leakage", "no_unsupported_execution_assumptions"], "automatic_authorization": False},
        "estimated_durable_units": len(primary) * 4 * 786,
        "bindings": {"r010_result_sha256": sha(R010), "r010_repaired_authority_sha256": sha(R010_REPAIR), "r009_freeze_sha256": sha(R009), "r009_design_sha256": sha(R009_DESIGN), "r005_result_sha256": "94f7c42417b979918aa3c29cd0ec9485e4fc7e00e4e25a895b5f61a0d2cb185e", "corrected_r007_result_sha256": "766c6235eb56254903f3660fa92a29e9d0a9ef64f60366730dc0d6d03582d6a4"},
        "safety": {"repair_executed": False, "phase_b_accessed": False, "production_logic_changed": False, "paper_trading": False, "orders": False, "final_holdout_exposed": False},
        "blocker_count": 0,
        "next_gate": "RUN_R011_REPAIR_EXECUTION_CANARY_V100",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    atomic(OUT / "r011_prespecified_full_system_repair_experiment_specification_v100.json", result)
    atomic(OUT / "r011_baseline_manifest_v100.json", result["baseline"])
    atomic(OUT / "r011_recalibration_contract_v100.json", result["recalibration_contract"])
    atomic(OUT / "r011_horizon_aware_contract_v100.json", result["horizon_contract"])
    atomic(OUT / "r011_terminal_policy_contract_v100.json", result["terminal_policy_contract"])
    atomic(OUT / "r011_combined_repair_contract_v100.json", result["combined_contract"])
    atomic(OUT / "r011_variant_matrix_v100.json", {"primary": primary, "controls": result["controls"]})
    atomic(OUT / "r011_temporal_evaluation_contract_v100.json", result["metric_contract"]["temporal"])
    atomic(OUT / "r011_absolute_relative_metric_contract_v100.json", result["metric_contract"])
    atomic(OUT / "r011_acceptance_question_inventory_v100.json", result["acceptance_questions"])
    atomic(OUT / "r011_durable_checkpoint_plan_v100.json", result["durable_execution"])
    atomic(OUT / "r011_interruption_canary_plan_v100.json", result["interruption_canary"])
    atomic(OUT / "r011_phase_b_readiness_contract_v100.json", result["phase_b_readiness_contract"])
    TERM.mkdir(parents=True, exist_ok=True)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "primary_specification_count": len(primary), "control_count": 3, "estimated_durable_units": result["estimated_durable_units"], "repair_executed": False, "phase_b_accessed": False, "next_gate": result["next_gate"]}
    (TERM / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text("\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "design": str(OUT / "r011_prespecified_full_system_repair_experiment_specification_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
