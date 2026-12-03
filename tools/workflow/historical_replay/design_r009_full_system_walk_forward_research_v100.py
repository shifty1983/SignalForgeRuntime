"""Design-only R009 full-system chronological walk-forward research."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/343_design_r009_full_system_walk_forward_research_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
R008 = ROOT / "artifacts/current_run/342_execute_r008_position_sizing_research_v100_corrected/r008_sizing_result_manifest_v100.json"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/portfolio_variant_result_manifest_v100.json"
R006 = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100/result_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/result_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
REGISTRY_SOURCE = ROOT / "artifacts/current_run/340_design_r008_position_sizing_research_v100/research_experiment_registry_v109.json"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def main() -> int:
    r008 = json.loads(R008.read_text(encoding="utf-8"))
    folds = json.loads(FOLDS.read_text(encoding="utf-8"))
    if r008.get("decision") != "R008_POSITION_SIZING_RESEARCH_V100_COMPLETE_ACCEPTED":
        raise RuntimeError("accepted R008 result required")
    fold_start = min(x["test_start"] for x in folds["folds"])
    holdout_start, holdout_end = folds["final_untouched_evaluation"]["start"], folds["final_untouched_evaluation"]["end"]
    phase_a_end = "2026-02-22"
    bindings = {
        "r008_result_sha256": sha(R008), "corrected_r007_sha256": sha(R007),
        "r006_result_sha256": sha(R006), "r005_result_sha256": sha(R005),
        "temporal_fold_sha256": sha(FOLDS), "decision_freeze_sha256": sha(DECISION_FREEZE),
        "outcome_freeze_sha256": sha(OUTCOME_FREEZE),
    }
    primary = [
        {"system_id": "W1", "ranking": "P1_S1_TOP_10_PERCENT", "sizing": "Z2_CAPPED_EXPECTED_ROR", "budget": "10%", "position_cap": "2%"},
        {"system_id": "W2", "ranking": "P1_S1_TOP_10_PERCENT", "sizing": "Z2_CAPPED_EXPECTED_ROR", "budget": "20%", "position_cap": "2%"},
        {"system_id": "W3", "ranking": "P1_S1_TOP_10_PERCENT", "sizing": "Z3_EQUAL_WEIGHT_PROBABILITY_ROR", "budget": "10%", "position_cap": "2%"},
        {"system_id": "W4", "ranking": "P1_S1_TOP_10_PERCENT", "sizing": "Z3_EQUAL_WEIGHT_PROBABILITY_ROR", "budget": "20%", "position_cap": "2%"},
    ]
    controls = [
        {"control_id": "C0", "portfolio_rule": "B0_RANDOM_SAME_DATE"},
        {"control_id": "C1", "portfolio_rule": "B1_EQUAL_UNIVERSE"},
        {"control_id": "C2", "portfolio_rule": "B2_RANKING_NO_DIVERSIFICATION"},
        {"control_id": "C3", "portfolio_rule": "Z0_EQUAL_EXACT_RISK"},
    ]
    chain = ["immutable_decision_time_features", "hierarchical_expectancy", "S1_probability_ranking", "top_10_percent_same_date_selection", "frozen_portfolio_constraints", "Z2_or_Z3_sizing", "exact_risk_budget", "2_percent_single_position_cap", "executable_outcome_realization"]
    ledger = {
        "starting_capital": 1.0,
        "capital_basis": "normalized_reference_capital",
        "budget_basis": "initial_normalized_capital_frozen_for_comparability",
        "equity_update": "realized_executable_pnl_updates_cumulative_equity_after_exit",
        "available_risk": "budget_minus_committed_exact_risk_for_open_positions",
        "double_spend_prevention": True,
        "same_initial_capital_for_all_systems": True,
    }
    overlap = {
        "required": True,
        "position_key": ["system_id", "decision_date", "candidate_key"],
        "fields": ["entry_date", "accepted_horizon_days", "exit_date", "committed_exact_risk", "released_exact_risk", "realized_pnl", "status"],
        "exit_rule": "entry_date plus each candidate's accepted horizon; no generic close date",
        "simultaneous_exits": "release all positions whose accepted exit date is the current date before new allocation",
        "new_entry_rule": "accept only when remaining available exact-risk capital covers the proposed commitment",
    }
    expectancy = {
        "update_grain": "decision_date",
        "label_availability_guard": "outcome_label_available_date < current_decision_date",
        "forbidden_shortcut": "decision_date-only label eligibility",
        "state_identity": ["system_id", "current_decision_date", "training_label_cutoff", "accepted_feature_spec_sha256", "accepted_hierarchy_sha256"],
        "no_future_batch_fit": True,
    }
    phases = {
        "phase_a": {"name": "locked_pre_holdout_full_system_walk_forward", "start": fold_start, "end": phase_a_end, "holdout_consumed": False, "systems": [x["system_id"] for x in primary] + [x["control_id"] for x in controls]},
        "phase_b": {"name": "final_untouched_confirmatory_holdout", "start": holdout_start, "end": holdout_end, "execution_gate": "after_phase_a_acceptance_and_frozen_confirmatory_criteria", "detailed_economics_exposed_under_design": False},
    }
    metrics = ["eligible_decision_dates", "invested_dates", "trade_count", "average_concurrent_positions", "maximum_concurrent_positions", "average_committed_exact_risk", "maximum_committed_exact_risk", "unused_risk_capacity", "realized_pnl", "cumulative_equity", "return_on_allocated_risk", "positive_portfolio_date_rate", "maximum_drawdown", "drawdown_duration", "worst_realized_portfolio_loss", "downside_tail_metrics", "severe_loss_incidence", "turnover", "capital_utilization", "pnl_per_unit_committed_exact_risk", "drawdown_per_unit_committed_exact_risk", "downside_loss_per_unit_risk", "utilization_adjusted_return"]
    questions = [
        "Do W1-W4 outperform same-date random control on risk-adjusted economic behavior?", "Do W1-W4 outperform equal-universe control?", "Does ranking retain useful information after true overlapping-capital accounting?", "Does Z2 sizing retain its R008 RoR advantage under path-dependent capital usage?", "Does Z3 retain useful behavior without materially worsening downside?", "Does the 20% budget produce proportionate economic improvement or primarily more drawdown?", "Are results temporally broad rather than concentrated?", "Does any primary system maintain acceptable behavior when capital availability is constrained by existing open positions?", "Does added system complexity outperform C3 equal exact-risk strongly enough to justify the complexity?"
    ]
    holdout_contract = {"questions_frozen_before_phase_b": ["sign_of_relative_advantage", "retention_of_rank_ordering", "drawdown_not_catastrophically_outside_phase_a", "no_collapse_in_capital_efficiency"], "no_profit_target_tuning": True, "no_post_holdout_retuning": True, "allowed_classifications": ["YES_ON_PERSISTED_EVIDENCE", "MIXED", "NO_DETECTABLE_EVIDENCE"]}
    durable = {"checkpoint_grain": ["system_configuration", "walk_forward_phase", "decision_date"], "checkpoint_state": ["current_decision_date", "portfolio_equity", "open_positions", "committed_exact_risk", "available_risk", "expectancy_state_identity", "completed_outcomes_incorporated"], "atomic_sequence": ["tmp", "validate", "promote", "COMPLETE"], "resume_rule": "resume from the next uncompleted decision date using the persisted prior state", "expected_units": "8 systems x eligible Phase A decision dates, plus Phase B only after separate acceptance", "completed_unit_recomputation_required": 0}
    interruption = {"canary_required_before_full_execution": True, "canary_scope": "bounded chronological prefix with forced interruption and resume", "prove": ["no repeated decisions", "no skipped decisions", "no duplicated trades", "identical portfolio state", "identical expectancy state", "identical economic result after resume"], "canary_must_not_consume_final_holdout": True}
    spec = {"artifact_type": "signalforge_r009_full_system_walk_forward_research_design", "decision": "R009_FULL_SYSTEM_WALK_FORWARD_RESEARCH_V100_DESIGNED", "governing_program": "POST_OUTCOME_SIGNALFORGE_RESEARCH_PROGRAM_V100_DESIGNED", "purpose": "First locked full-system chronological walk-forward research", "system_chain": chain, "primary_systems": primary, "controls": controls, "phases": phases, "capital_ledger_contract": ledger, "overlapping_position_contract": overlap, "expectancy_update_contract": expectancy, "frozen_metrics": metrics, "acceptance_questions": questions, "phase_b_confirmation_contract": holdout_contract, "durable_execution_contract": durable, "interruption_canary_plan": interruption, "validated_horizons": [5, 10, 20, 40], "horizon_60": "UNSUPPORTED", "limitations": {"underlying_cap": "UNAVAILABLE", "strategy_family_cap": "UNAVAILABLE"}, "no_research_feedback": True, "walk_forward_executed": False, "final_holdout_exposed": False, "production_logic_changed": False, "paper_trading": False, "orders": False, "blocker_count": 0, "bindings": bindings, "next_gate": "RUN_R009_PHASE_A_PREHOLDOUT_WALK_FORWARD_CANARY_V100"}
    OUT.mkdir(parents=True, exist_ok=True)
    atomic(OUT / "r009_full_system_walk_forward_specification_v100.json", spec)
    atomic(OUT / "r009_primary_system_manifests_v100.json", {"systems": primary, "frozen_chain": chain, "bindings": bindings})
    atomic(OUT / "r009_control_manifests_v100.json", {"controls": controls, "comparable_date_rule": "identical normalized capital and eligible dates", "bindings": bindings})
    atomic(OUT / "chronological_capital_ledger_contract_v100.json", {"contract": ledger, "bindings": bindings})
    atomic(OUT / "overlapping_position_contract_v100.json", {"contract": overlap, "bindings": bindings})
    atomic(OUT / "expectancy_state_update_contract_v100.json", {"contract": expectancy, "bindings": bindings})
    atomic(OUT / "phase_separation_contract_v100.json", {"phases": phases, "holdout_contract": holdout_contract, "bindings": bindings})
    atomic(OUT / "r009_acceptance_question_inventory_v100.json", {"phase_a_questions": questions, "phase_b_contract": holdout_contract, "bindings": bindings})
    atomic(OUT / "durable_checkpoint_resume_contract_v100.json", {"contract": durable, "bindings": bindings})
    atomic(OUT / "interruption_canary_plan_v100.json", {"plan": interruption, "bindings": bindings})
    registry = json.loads(REGISTRY_SOURCE.read_text(encoding="utf-8")); registry["registry_version"] = "1.0.10"; registry["supersedes_registry_sha256"] = sha(REGISTRY_SOURCE); registry["decision"] = spec["decision"]; registry["next_gate"] = spec["next_gate"]; registry["registered_experiment_count"] = len(registry["experiments"]) + 1; registry["experiments"].append({"experiment_id": "R009", "experiment_version": "1.0.0", "title": "Full-system walk-forward research design", "experiment_family": "FULL_SYSTEM_WALK_FORWARD", "execution_status": "DESIGNED_NOT_EXECUTED", "research_type": "CONFIRMATORY", "execution": {"executed": False, "result_manifest": str(OUT / "r009_full_system_walk_forward_specification_v100.json")}, "parent_bindings": bindings, "target_outcome": {"outcome_policy_id": "HORIZON_TERMINAL_EXECUTABLE"}, "phase_a": phases["phase_a"], "phase_b": phases["phase_b"]})
    atomic(OUT / "research_experiment_registry_v110.json", registry); spec["bindings"]["registry_sha256"] = sha(OUT / "research_experiment_registry_v110.json"); atomic(OUT / "r009_full_system_walk_forward_specification_v100.json", spec)
    compact = {"is_ready": True, "decision": spec["decision"], "blocker_count": 0, "phase_a_start": fold_start, "phase_a_end": phase_a_end, "phase_b_start": holdout_start, "phase_b_end": holdout_end, "primary_systems": 4, "controls": 4, "walk_forward_executed": False, "final_holdout_exposed": False, "next_gate": spec["next_gate"], "result_artifact": str(OUT / "r009_full_system_walk_forward_specification_v100.json"), "result_sha256": sha(OUT / "r009_full_system_walk_forward_specification_v100.json")}
    TERMINAL.mkdir(parents=True, exist_ok=True); (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8"); (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8"); (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": spec["decision"], "r009_executed": False, "design_artifact": str(OUT / "r009_full_system_walk_forward_specification_v100.json")}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
