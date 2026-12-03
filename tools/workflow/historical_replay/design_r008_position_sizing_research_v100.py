"""Design, but do not execute, the bounded R008 position-sizing research gate."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/340_design_r008_position_sizing_research_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected"
AGG = R007 / "r007_corrected_portfolio_aggregate_report_v100.json"
R006 = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100/result_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/result_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"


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
    OUT.mkdir(parents=True, exist_ok=True)
    corrected = json.loads((R007 / "portfolio_variant_result_manifest_v100.json").read_text(encoding="utf-8"))
    aggregate = json.loads(AGG.read_text(encoding="utf-8"))
    if corrected["decision"] != "R007_PORTFOLIO_CONSTRUCTION_RESEARCH_V100_COMPLETE_ACCEPTED": raise RuntimeError("corrected R007 authority not accepted")
    bindings = {"corrected_r007_sha256": sha(R007 / "portfolio_variant_result_manifest_v100.json"), "r007_aggregate_sha256": sha(AGG), "r006_result_sha256": sha(R006), "r005_result_sha256": sha(R005), "temporal_fold_sha256": sha(FOLDS)}
    tracks = ["P1_S1", "P2_S2", "P3_S3", "P4_S4", "P5_PARETO"]
    controls = ["B0_RANDOM_SAME_DATE", "B1_EQUAL_UNIVERSE", "B2_RANKING_NO_DIVERSIFICATION"]
    sizing_rules = {
        "Z0_EQUAL_EXACT_RISK": {"type": "baseline", "inputs": ["exact_max_loss_dollars"], "transform": "equal allocated exact-risk across frozen selected candidates"},
        "Z1_CAPPED_PROBABILITY_CONFIDENCE": {"type": "probability", "inputs": ["probability_positive"], "transform": "bounded monotone excess-probability scaling; no optimized transform"},
        "Z2_CAPPED_EXPECTED_ROR": {"type": "return_on_risk", "inputs": ["expected_return_on_exact_max_loss"], "transform": "deterministic clipped nonnegative scaling; negative values reduce weight but do not delete candidates"},
        "Z3_EQUAL_WEIGHT_PROBABILITY_ROR": {"type": "fixed_blend", "inputs": ["probability_positive", "expected_return_on_exact_max_loss"], "transform": "equal-weight normalized components; weights fixed at 0.5/0.5"},
        "Z4_CONSERVATIVE_DOWNSIDE_AWARE": {"type": "downside_control", "inputs": ["severe_loss_probability", "expected_loss_given_loss", "expected_MAE"], "transform": "bounded downward-only risk scaling; point-in-time R005 diagnostics only"},
    }
    # Keep the matrix interpretable: one representative already-studied depth, all score identities, and frozen controls.
    primary = [{"variant_id": f"{track}_TOP_10_PERCENT_{rule}", "portfolio_variant": f"{track}_TOP_10_PERCENT", "sizing_rule": rule, "total_budgets": ["10%", "20%"], "position_caps": ["2%", "5%"]} for track in tracks for rule in sizing_rules]
    control_variants = [{"variant_id": f"{control}_Z0_EQUAL_EXACT_RISK", "portfolio_variant": control, "sizing_rule": "Z0_EQUAL_EXACT_RISK", "total_budgets": ["10%", "20%"], "position_caps": ["2%", "5%"]} for control in controls]
    questions = [
        "Does any bounded sizing rule improve RoR over equal-risk?",
        "Does it improve P&L without disproportionately increasing drawdown?",
        "Does it improve downside-tail behavior?",
        "Does sizing improve capital utilization?",
        "Are gains stable across folds?",
        "Does sizing improve multiple portfolio tracks or only one narrow configuration?",
        "Does added sizing complexity materially outperform the simple Z0 equal-risk baseline?",
    ]
    normalization = {"risk_basis": "decision-time exact_max_loss_dollars", "total_budgets": [0.10, 0.20], "single_position_caps": [0.02, 0.05], "normalize": "scale candidate allocations so total allocated exact-risk remains within the frozen budget", "unused_capacity": "persist explicitly", "selection_identity": "immutable R007 selected candidate set", "future_outcome_inputs": False, "candidate_deletion": False}
    durable = {"unit_grain": ["portfolio_variant", "sizing_rule", "fold_id"], "primary_specifications": len(primary), "control_specifications": len(control_variants), "estimated_units": (len(primary) + len(control_variants)) * 6, "checkpoint": "COMPLETE per unit", "resume": "skip accepted units", "completed_unit_recomputation_required": 0, "execution_status": "NOT_EXECUTED"}
    spec = {"artifact_type": "signalforge_r008_position_sizing_research_design", "decision": "R008_POSITION_SIZING_RESEARCH_V100_DESIGNED", "purpose": "Test modest deterministic sizing after frozen R007 selection", "baseline": "Z0_EQUAL_EXACT_RISK", "primary_variants": primary, "control_variants": control_variants, "sizing_rules": sizing_rules, "normalization_contract": normalization, "validated_horizons": [5, 10, 20, 40], "horizon_60": "EXCLUDED_UNSUPPORTED", "acceptance_questions": questions, "durable_execution_plan": durable, "bindings": bindings, "final_holdout": ["2026-02-23", "2026-08-21"], "sizing_executed": False, "portfolio_rerun": False, "walk_forward_executed": False, "final_holdout_exposed": False, "production_logic_changed": False, "blocker_count": 0, "next_gate": "EXECUTE_R008_POSITION_SIZING_RESEARCH_V100"}
    atomic(OUT / "r008_sizing_specification_v100.json", spec)
    atomic(OUT / "sizing_rule_definitions_v100.json", {"baseline": spec["baseline"], "rules": sizing_rules, "bindings": bindings})
    atomic(OUT / "eligible_r007_portfolio_inventory_v100.json", {"tracks": tracks, "controls": controls, "representative_depth": "TOP_10_PERCENT", "aggregate_readiness": aggregate["r008_readiness_inventory"], "bindings": bindings})
    atomic(OUT / "sizing_variant_matrix_v100.json", {"primary": primary, "controls": control_variants, "bindings": bindings})
    atomic(OUT / "sizing_normalization_capping_contract_v100.json", {"contract": normalization, "bindings": bindings})
    atomic(OUT / "sizing_acceptance_question_inventory_v100.json", {"questions": questions, "bindings": bindings})
    atomic(OUT / "durable_execution_plan_v100.json", {"plan": durable, "bindings": bindings})
    registry_source = ROOT / "artifacts/current_run/337_design_r007_portfolio_construction_research_v100/research_experiment_registry_v108.json"
    registry = json.loads(registry_source.read_text(encoding="utf-8"))
    registry["registry_version"] = "1.0.9"; registry["supersedes_registry_sha256"] = sha(registry_source); registry["decision"] = spec["decision"]; registry["next_gate"] = spec["next_gate"]; registry["registered_experiment_count"] = len(registry["experiments"]) + 1
    registry["experiments"].append({"experiment_id": "R008", "experiment_version": "1.0.0", "title": "Position sizing research design", "experiment_family": "POSITION_SIZING", "execution_status": "DESIGNED_NOT_EXECUTED", "research_type": "PRESPECIFIED", "research_question": spec["purpose"], "execution": {"executed": False, "result_manifest": str(OUT / "r008_sizing_specification_v100.json")}, "parent_bindings": bindings, "target_outcome": {"outcome_policy_id": "HORIZON_TERMINAL_EXECUTABLE"}, "temporal_fold_specification": {"fold_sha256": bindings["temporal_fold_sha256"], "status": "FROZEN"}})
    atomic(OUT / "research_experiment_registry_v109.json", registry)
    spec["bindings"]["registry_sha256"] = sha(OUT / "research_experiment_registry_v109.json")
    atomic(OUT / "r008_sizing_specification_v100.json", spec)
    compact = {"is_ready": True, "decision": spec["decision"], "blocker_count": 0, "primary_sizing_specifications": len(primary), "control_specifications": len(control_variants), "estimated_durable_units": durable["estimated_units"], "sizing_executed": False, "portfolio_rerun": False, "final_holdout_exposed": False, "next_gate": spec["next_gate"], "result_artifact": str(OUT / "r008_sizing_specification_v100.json"), "result_sha256": sha(OUT / "r008_sizing_specification_v100.json")}
    TERMINAL.mkdir(parents=True, exist_ok=True); (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8"); (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8"); (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": spec["decision"], "r008_executed": False, "design_artifact": str(OUT / "r008_sizing_specification_v100.json")}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__": raise SystemExit(main())
