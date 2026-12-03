"""Design, but do not execute, the bounded R007 portfolio research gate."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/337_design_r007_portfolio_construction_research_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
R006 = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100"
R004 = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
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
    OUT.mkdir(parents=True, exist_ok=True)
    r006 = read(R006 / "result_v100.json")
    bindings = {
        "decision_freeze_sha256": digest(DECISION_FREEZE),
        "outcome_freeze_sha256": digest(OUTCOME_FREEZE),
        "temporal_fold_sha256": digest(FOLDS),
        "r003_feature_spec_sha256": digest(SPEC),
        "r004_result_sha256": digest(R004 / "result_v100.json"),
        "r005_result_sha256": digest(R005 / "result_v100.json"),
        "r006_result_sha256": digest(R006 / "result_v100.json"),
    }
    depths = ["TOP_1_PERCENT", "TOP_5_PERCENT", "TOP_10_PERCENT", "TOP_20_PERCENT"]
    tracks = {
        "P1_S1": "probability_positive",
        "P2_S2": "expected_executable_gross_pnl",
        "P3_S3": "expected_return_on_exact_max_loss",
        "P4_S4": "equal_weight_within_date_percentile_blend",
        "P5_PARETO": "non_dominated_within_date_S1_S2_S3",
    }
    primary = [{"variant_id": f"{track}_{depth}", "score_track": track, "selection_depth": depth, "constraint_variant": "C0_BASE_CONSTRAINTS", "fold_evaluated": True} for track in tracks for depth in depths]
    controls = [
        {"variant_id": "B0_RANDOM_SAME_DATE", "control": "random same-date candidate selection", "selection_depth": "TOP_10_PERCENT", "allocation": "equal capital-at-risk"},
        {"variant_id": "B1_EQUAL_UNIVERSE", "control": "equal-weight/equal-risk same-date eligible universe", "selection_depth": "FULL_ELIGIBLE_UNIVERSE", "allocation": "equal capital-at-risk"},
        {"variant_id": "B2_RANKING_NO_DIVERSIFICATION", "control": "ranking selection without diversification constraints", "selection_depth": "TOP_10_PERCENT", "allocation": "equal capital-at-risk"},
    ]
    constraints = {
        "capital_base": "normalized research capital = 1.0",
        "total_exact_max_loss_variants": [0.10, 0.20],
        "single_position_exact_risk_cap_variants": [0.02, 0.05],
        "allocation_rule": "equal capital-at-risk per selected position",
        "risk_basis": "decision-time exact_max_loss_dollars",
        "underlying_cap": "UNAVAILABLE_UNDERLYING_AUTHORITY_NOT_FABRICATED",
        "strategy_family_cap": "UNAVAILABLE_STRATEGY_FAMILY_AUTHORITY_NOT_FABRICATED",
        "validated_horizon_limits": [5, 10, 20, 40],
        "horizon_60": "EXCLUDED_UNVALIDATED_ZERO_RANKING_ROWS",
        "expiration_cap": "same expiration exact-risk cap when exact expiration identity is present",
        "correlation_proxy": ["same underlying/root when available", "same expiration", "same horizon", "same structure identity/geometry"],
        "constraint_order": ["same-date eligible", "rank/Pareto eligibility", "selection depth", "concentration constraints", "exact-risk budget", "equal-risk allocation"],
    }
    score_contract = {"tracks": tracks, "s4_weights": {"S1": 1 / 3, "S2": 1 / 3, "S3": 1 / 3}, "weights_optimized": False, "pareto": {"objectives": ["maximize S1", "maximize S2", "maximize S3"], "scope": "within decision_date", "tie_break": "candidate_key then horizon_days", "optimized_weights": False}}
    outcome = {"policy": "HORIZON_TERMINAL_EXECUTABLE", "eligible_classification": "COMPLETE_OUTCOME", "incomplete_outcomes": "preserve disposition; never convert to zero or negative", "final_holdout": ["2026-02-23", "2026-08-21"]}
    questions = [
        "Does ranking-based selection beat same-date random selection?",
        "Does S3 retain its realized-RoR advantage after diversification constraints?",
        "Does S2 improve dollar payoff without excessive risk concentration?",
        "Does S1 improve hit rate without sacrificing too much payoff?",
        "Does S4 improve robustness or merely average conflicting objectives?",
        "Does Pareto selection handle probability/payoff disagreement better?",
        "Do concentration controls improve downside behavior without eliminating ranking lift?",
    ]
    durable = {"unit_grain": ["score_track", "selection_depth", "constraint_variant", "fold_id"], "primary_units": len(primary) * 6, "control_units": len(controls) * 6, "total_estimated_units": (len(primary) + len(controls)) * 6, "checkpoint": "COMPLETE unit markers", "resume": "skip accepted units", "completed_unit_recomputation_required": 0, "execution": "NOT_EXECUTED"}
    spec = {"artifact_type": "signalforge_r007_portfolio_construction_research_design", "decision": "R007_PORTFOLIO_CONSTRUCTION_RESEARCH_V100_DESIGNED", "purpose": "Design first diversified capital-constrained portfolio research program", "r006_preserved": True, "population": {"r006_eligible_rows": 38155, "r006_decision_dates": 374, "r006_pairwise_disagreement_dates": 222}, "primary_tracks": tracks, "selection_depths": depths, "primary_variant_count": len(primary), "control_variant_count": len(controls), "constraints": constraints, "score_contract": score_contract, "outcome_contract": outcome, "durable_execution_plan": durable, "acceptance_questions": questions, "bindings": bindings, "portfolio_executed": False, "sizing_optimized": False, "walk_forward_executed": False, "final_holdout_exposed": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False, "blocker_count": 0, "next_gate": "EXECUTE_R007_PORTFOLIO_CONSTRUCTION_RESEARCH_V100"}
    atomic(OUT / "r007_design_specification_v100.json", spec)
    atomic(OUT / "portfolio_variant_matrix_v100.json", {"primary_variants": primary, "control_variants": controls, "bindings": bindings})
    atomic(OUT / "concentration_constraint_contract_v100.json", {"constraints": constraints, "bindings": bindings})
    atomic(OUT / "exact_risk_allocation_contract_v100.json", {"allocation": constraints["allocation_rule"], "risk_basis": constraints["risk_basis"], "total_budget_variants": constraints["total_exact_max_loss_variants"], "single_position_caps": constraints["single_position_exact_risk_cap_variants"], "bindings": bindings})
    atomic(OUT / "score_track_definitions_v100.json", {"score_contract": score_contract, "bindings": bindings})
    atomic(OUT / "pareto_multi_objective_contract_v100.json", {"pareto": score_contract["pareto"], "bindings": bindings})
    atomic(OUT / "outcome_disposition_contract_v100.json", {"outcome": outcome, "bindings": bindings})
    atomic(OUT / "durable_execution_plan_v100.json", {"durable": durable, "bindings": bindings})
    atomic(OUT / "acceptance_question_inventory_v100.json", {"questions": questions, "bindings": bindings})
    registry = read(R006 / "research_experiment_registry_v107.json")
    registry["registry_version"] = "1.0.8"
    registry["supersedes_registry_sha256"] = digest(R006 / "research_experiment_registry_v107.json")
    registry["decision"] = spec["decision"]
    registry["next_gate"] = spec["next_gate"]
    registry["registered_experiment_count"] = len(registry["experiments"]) + 1
    registry["experiments"].append({"experiment_id": "R007", "experiment_version": "1.0.0", "title": "Portfolio construction research design", "experiment_family": "PORTFOLIO_CONSTRUCTION", "execution_status": "DESIGNED_NOT_EXECUTED", "research_type": "PRESPECIFIED", "research_question": spec["purpose"], "execution": {"executed": False, "result_manifest": str(OUT / "r007_design_specification_v100.json")}, "parent_bindings": bindings, "target_outcome": {"outcome_policy_id": outcome["policy"]}, "temporal_fold_specification": {"fold_sha256": bindings["temporal_fold_sha256"], "status": "FROZEN"}})
    atomic(OUT / "research_experiment_registry_v108.json", registry)
    spec["bindings"]["registry_sha256"] = digest(OUT / "research_experiment_registry_v108.json")
    atomic(OUT / "r007_design_specification_v100.json", spec)
    result = {"is_ready": True, "decision": spec["decision"], "blocker_count": 0, "primary_variant_count": len(primary), "control_variant_count": len(controls), "estimated_durable_units": durable["total_estimated_units"], "portfolio_executed": False, "final_holdout_exposed": False, "next_gate": spec["next_gate"], "result_artifact": str(OUT / "r007_design_specification_v100.json"), "result_sha256": digest(OUT / "r007_design_specification_v100.json"), "registry_sha256": spec["bindings"]["registry_sha256"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": spec["decision"], "r007_executed": False, "design_artifact": str(OUT / "r007_design_specification_v100.json")}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
