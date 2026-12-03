"""Design, but do not execute, post-V2 Layer-A predictive-skill Phase A."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FROZEN_RESULT = ROOT / "artifacts/current_run/462_reconcile_and_freeze_post_v2_market_state_target_feasibility_results_v100/result_v100.json"
FROZEN = ROOT / "artifacts/current_run/462_reconcile_and_freeze_post_v2_market_state_target_feasibility_results_v100/post_v2_market_state_target_feasibility_results_frozen_v100.json"
FEASIBILITY = ROOT / "artifacts/current_run/461_repair_post_v2_market_state_target_feasibility_classification_and_resume_full_phase_a_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/post_v2_market_state_target_feasibility_design_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
P0 = ROOT / "artifacts/current_run/450_reconcile_and_freeze_p0_post_v2_research_observability_v100/p0_post_v2_research_observability_frozen_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
WAVE3 = ROOT / "artifacts/current_run/431_execute_research_v2_wave3_provenance_completeness_full_propagation_v100/result_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
TIMING = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/463_design_post_v2_market_state_predictive_skill_phase_a_v100"
DESIGN_ARTIFACT = OUT / "post_v2_market_state_predictive_skill_phase_a_design_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_PHASE_A_V100_DESIGNED"
OLD_GATE = "DESIGN_POST_V2_MARKET_STATE_PREDICTIVE_SKILL_PHASE_A_V100"
NEXT_GATE = "EXECUTE_POST_V2_MARKET_STATE_PREDICTIVE_SKILL_CANARY_V100"
OLD_SUBSTAGE = "design_post_v2_market_state_predictive_skill_phase_a"
NEXT_SUBSTAGE = "execute_post_v2_market_state_predictive_skill_canary"
KEY = "research_v2_market_state_predictive_skill_phase_a_v100"
READY = ["UNDERLYING_DIRECTION", "UNDERLYING_RETURN_MAGNITUDE", "UNDERLYING_REALIZED_VOLATILITY", "UNDERLYING_ADVERSE_EXCURSION", "UNDERLYING_REALIZED_VARIANCE"]
HORIZONS = [5, 10, 20, 40, 60]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, field: str, old: str, new: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old)}"'
    updated, count = re.subn(pattern, rf'\1"{new}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"missing workflow field {field}={old}")
    return updated


def append_object(text: str, entry: dict) -> str:
    if f'"{KEY}"' in text:
        raise RuntimeError(f"workflow entry already exists: {KEY}")
    pos = text.rfind("}")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(KEY) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def require_decision(obj: dict, decision: str) -> None:
    if obj.get("decision") != decision or obj.get("blocker_count", 0) != 0:
        raise RuntimeError(f"unaccepted predecessor: {decision}")


def main() -> int:
    frozen_result = json.loads(FROZEN_RESULT.read_text(encoding="utf-8"))
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    feasibility = json.loads(FEASIBILITY.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    p0 = json.loads(P0.read_text(encoding="utf-8"))
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))
    wave3 = json.loads(WAVE3.read_text(encoding="utf-8"))
    folds = json.loads(FOLDS.read_text(encoding="utf-8"))
    timing = json.loads(TIMING.read_text(encoding="utf-8"))
    require_decision(frozen_result, "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_RESULTS_FROZEN_ACCEPTED")
    if sha(FROZEN) != frozen_result.get("frozen_sha256"):
        raise RuntimeError("frozen feasibility SHA mismatch")
    require_decision(feasibility, "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_COMPLETE_ACCEPTED")
    require_decision(p0, "POST_V2_P0_RESEARCH_OBSERVABILITY_FROZEN_ACCEPTED")
    require_decision(architecture, "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED")
    require_decision(wave3, "RESEARCH_V2_WAVE3_PROVENANCE_COMPLETENESS_FULL_PROPAGATION_ACCEPTED")
    if folds.get("decision") != "SIGNALFORGE_TEMPORAL_RESEARCH_FOLDS_PURGE_EMBARGO_V100_FROZEN_ACCEPTED" or len(folds.get("folds", [])) != 6:
        raise RuntimeError("temporal authority is not accepted")
    if timing.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED":
        raise RuntimeError("timing authority is not accepted")
    frozen_ready = [item["target_id"] for item in frozen.get("phase_a_ready_targets", [])]
    if frozen_ready != READY or frozen.get("horizons", {}).get("supported") != HORIZONS:
        raise RuntimeError("frozen target set or horizons changed")

    eligible_rows = [row for row in matrix["matrix_rows"] if row.get("field_role") == "PRE_DECISION_PREDICTOR_ELIGIBLE" and row.get("research_layer") == "MARKET_STATE_PREDICTABILITY"]
    if len(eligible_rows) != 6:
        raise RuntimeError("eligible predictor block inventory is not exactly six accepted blocks")
    predictor_inventory = []
    for row in eligible_rows:
        predictor_inventory.append({"canonical_field": row["field_or_evidence_requirement"], "entity": row["canonical_entity"], "producer": row["producer"], "semantic_definition": row["semantic_purpose"], "native_grain": row["native_grain"], "timing_class": row["timing_role"], "availability_authority": row["availability_requirement"], "provenance": {"status": row["provenance_status"], "physical_authority_path": row["physical_authority_path"], "physical_authority_sha256": row.get("physical_authority_sha256")}, "target_independent": True, "persistence_status": row["persistence_status"], "notes": row["notes"]})
    exclusions = ["DECISION_OUTPUT", "ENTRY_TIME_INPUT", "POST_ENTRY_INPUT", "COUNTERFACTUAL_RESPONSE_ONLY", "ACTUAL_EXECUTION_ONLY", "OUTCOME_ONLY"]
    target_by_id = {item["target_id"]: item for item in frozen["phase_a_ready_targets"]}
    target_mapping = []
    for target_id in READY:
        target = target_by_id[target_id]
        if target_id == "UNDERLYING_DIRECTION":
            kind, models, metrics, baselines = "classification", ["BASELINE_UNCONDITIONAL_PREVALENCE", "LOGISTIC_REGRESSION_FIXED"], frozen["metric_contracts"]["classification"], frozen["baseline_contracts"]["classification"]
        else:
            kind, models, metrics, baselines = "continuous", ["BASELINE_HISTORICAL_MEAN_OR_ZERO_CHANGE", "RIDGE_FIXED"], frozen["metric_contracts"]["continuous"], frozen["baseline_contracts"]["continuous"]
        target_mapping.append({"target_id": target_id, "target_type": kind, "formula": target["semantic_definition"], "target_grain": target["target_grain"], "source_authority": target["underlying_source"], "horizons": HORIZONS, "missing_data_semantics": target["missing_data_behavior"], "provenance": target["provenance"], "timing_role": target["outcome_timing_role"], "authorized_model_families": models, "metric_contract": metrics, "baseline_contract": baselines})

    model_policy = {"purpose": "diagnostic signal detection, not model ranking", "classification": {"model_id": "LOGISTIC_REGRESSION_FIXED", "family": "sklearn.linear_model.LogisticRegression", "parameters": {"C": 1.0, "solver": "lbfgs", "max_iter": 300, "random_state": 0}, "selection": "FIXED_PREDECLARED_PARAMETERS"}, "continuous": {"model_id": "RIDGE_FIXED", "family": "sklearn.linear_model.Ridge", "parameters": {"alpha": 1.0, "random_state": 0}, "selection": "FIXED_PREDECLARED_PARAMETERS"}, "model_search": False, "automl": False, "leaderboard": False, "nonlinear_model": "NOT_INCLUDED_IN_INITIAL_DIAGNOSTIC"}
    preprocessing = {"predictors": "fit StandardScaler parameters on training rows only; apply unchanged to validation rows", "target": "no target transformation", "missing_predictor": "MISSING_PREDICTOR_DATA; no mean/forward/zero fill and no silent row deletion", "missing_target": "MISSING_TARGET_DATA; excluded from that cell with disposition persisted", "out_of_range_validation": "diagnostic only; never used to alter preprocessing or feature policy"}
    support = {"training_decision_dates_minimum": 252, "per_horizon_group_fold_observations_minimum": 30, "below_threshold_state": "INSUFFICIENT_SUPPORT", "minimum_valid_folds_for_interpretation": 4, "support_is_prespecified": True}
    stability = {"fold_level_required": True, "aggregate_skill_is_not_sufficient": True, "stable_skill_state": "STABLE_SKILL", "stable_rule": "all supported folds improve the prespecified baseline in the primary metric direction, at least four valid folds, no single-fold dependence, no leakage, and coherent horizon evidence", "partial_rule": "aggregate or some-fold improvement with contradictory folds or concentration; portability not established", "no_stable_rule": "no meaningful baseline improvement or inconsistent evidence after support is met", "insufficient_valid_rule": "timing/provenance/join/coverage prevents valid interpretation", "insufficient_support_rule": "cell support is below threshold"}
    multiplicity = {"cells": 25, "model_comparisons": "diagnostic linear-accessible-signal comparison only", "no_cherry_picking": True, "no_winner_selection": True, "claim_unit": "each target/horizon cell", "required_reporting": "all 25 cells and all authorized model/fold records, including unsupported cells", "formal_inference": "descriptive evidence states only; no unregistered multiplicity adjustment or post-hoc selection"}
    canary = {"purpose": "mechanics only; cannot authorize a research conclusion", "population": {"targets": READY, "horizons": [5, 10, 20], "folds": ["F01", "F03", "F06"], "multiple_symbols": True, "all_target_types": True, "bounded": True, "outcome_selected": False}, "positive_controls": ["exact predictor-target join", "classification target", "continuous target", "exact horizon", "chronological fold", "training-only preprocessing", "baseline and prediction serialization", "metric schema"], "negative_controls": ["future target predictor", "post-cutoff predictor", "outcome-only predictor", "wrong target horizon", "wrong fold", "validation preprocessing fit", "validation hyperparameter choice", "Phase-B read", "holdout read", "option-outcome field", "candidate field", "duplicate join", "same-unit leakage", "target-window overlap", "out-of-fold feature selection", "target ranking"], "acceptance": {"join_mismatches": 0, "timing_violations": 0, "provenance_failures": 0, "negative_controls_rejected": 16, "phase_b": 0, "holdout": False, "model_conclusion": False}}
    design_artifact = {"artifact_type": "signalforge_post_v2_market_state_predictive_skill_phase_a_design_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "authoritative_predecessors": {"frozen_feasibility": {"path": str(FROZEN.resolve()), "sha256": sha(FROZEN)}, "feasibility_result": {"path": str(FEASIBILITY.resolve()), "sha256": sha(FEASIBILITY)}, "target_design": {"path": str(DESIGN.resolve()), "sha256": sha(DESIGN)}, "data_gap_matrix": {"path": str(MATRIX.resolve()), "sha256": sha(MATRIX)}, "p0_observability": {"path": str(P0.resolve()), "sha256": sha(P0)}, "architecture": {"path": str(ARCHITECTURE.resolve()), "sha256": sha(ARCHITECTURE)}, "wave3_provenance": {"path": str(WAVE3.resolve()), "sha256": sha(WAVE3)}, "timing_authority": {"path": str(TIMING.resolve()), "sha256": sha(TIMING)}, "temporal_authority": {"path": str(FOLDS.resolve()), "sha256": sha(FOLDS)}}, "research_question": "DOES_PRE_DECISION_EVIDENCE_CONTAIN_STABLE_OUT_OF_SAMPLE_SKILL_FOR_ANY_OF_THE_FIVE_FROZEN_MARKET_STATE_TARGETS", "target_set": {"targets": READY, "horizons": HORIZONS, "grid_cells": 25, "ranked": False}, "predictor_universe": {"inventory": predictor_inventory, "core_predecision_set": ["context_category:State", "context_category:Forecast-derived context"], "optional_predeclared_blocks": ["context_category:market history", "context_category:volatility context", "context_category:cross-sectional context", "context_category:calendar context"], "excluded_roles": exclusions, "production_scale_limitation": "all six blocks are authority-inventoried; current matrix status is CANARY_ONLY_NOT_PRODUCTION_SCALE, so full execution must fail closed until exact field-level production persistence is proven"}, "predictor_policy": {"feature_selection": "none for initial diagnostic", "subset_search": False, "feature_hunting": False, "eligibility": "PRE_DECISION_PREDICTOR_ELIGIBLE only with exact identity, availability_timestamp, timing_class, causal ordering, field role, provenance, and decision_event_id lineage"}, "target_model_mapping": target_mapping, "model_policy": model_policy, "preprocessing": preprocessing, "temporal_validation": {"fold_count": 6, "fold_authority": {"path": str(FOLDS.resolve()), "sha256": sha(FOLDS)}, "folds": folds["folds"], "training_before_validation": True, "random_cv": False, "purge_embargo_reused_exactly": True, "target_window_overlap": "reuse frozen purge and 60-calendar-day embargo", "same_symbol_temporal_leakage": "exact decision_event_id and target identity separation"}, "support_rules": support, "metrics": {"contracts": frozen["metric_contracts"], "primary": {"classification": ["log_loss", "Brier score"], "continuous": ["MAE", "rank correlation"]}, "secondary": {"classification": ["ROC AUC", "PR AUC", "calibration"], "continuous": ["robust absolute error", "calibration", "quantile monotonicity"]}, "calculated": False}, "baselines": frozen["baseline_contracts"], "stability": stability, "multiplicity": multiplicity, "target_diagnostics": ["sample count", "missing count", "class prevalence where categorical", "central tendency", "dispersion"], "distribution_drift": {"available": False, "limitation": "field-level production predictor distributions are not persisted at production scale; report missingness/support only until authority exists"}, "join_contract": {"keys": ["symbol", "decision_event_id/date", "horizon_days", "target_id"], "fuzzy": False, "candidate_key_dependency": False, "duplicate_joins": 0, "ambiguous_joins": 0}, "canary": canary, "full_phase_a_sequence": ["load frozen predictors and targets", "validate timing/provenance", "materialize all target/horizon cells", "apply frozen folds", "fit training-only preprocessing", "fit frozen model set", "produce validation predictions", "compute frozen metrics", "compare with frozen baselines", "classify fold support", "aggregate without hiding contradictions", "assign prespecified evidence state"], "result_contract": {"required_keys": ["target_id", "horizon", "model_id", "fold_id", "training_count", "validation_count", "support_status", "baseline_metrics", "model_metrics", "delta_vs_baseline", "timing_provenance_validity", "evidence_state"], "all_cells_accounted": True}, "production_authority": "evidence generation only; production Forecast changes NOT AUTOMATICALLY AUTHORIZED", "layer_b": {"structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "response_observation": "NOT_READY"}, "safety": {"model_fitting": 0, "training_runs": 0, "performance_metric_computation": 0, "feature_selection": 0, "target_selection": 0, "target_ranking": 0, "hyperparameter_optimization": 0, "threshold_optimization": 0, "subgroup_research": 0, "option_outcome_reads": 0, "layer_b_response_reads": 0, "phase_b": 0, "holdout": False, "production_mutations": 0, "economic_mutations": 0, "external_data": False}, "next_gate": NEXT_GATE, "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN_ARTIFACT.write_text(json.dumps(design_artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_market_state_predictive_skill_phase_a_design_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_artifact": str(DESIGN_ARTIFACT.resolve()), "design_sha256": sha(DESIGN_ARTIFACT), "frozen_feasibility_sha256": sha(FROZEN), "predictor_block_count": len(predictor_inventory), "target_count": 5, "horizon_count": 5, "grid_cells": 25, "fold_count": 6, "model_fitting": 0, "performance_metric_computation": 0, "feature_selection": 0, "target_ranking": 0, "option_outcome_reads": 0, "layer_b_response_reads": 0, "phase_b": 0, "holdout": False, "production_mutations": 0, "economic_mutations": 0, "next_gate": NEXT_GATE, "updated_utc": design_artifact["updated_utc"]}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    TERMINAL.joinpath("compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERMINAL.joinpath("run_console.txt").write_text(json.dumps(design_artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "design_artifact": str(DESIGN_ARTIFACT.resolve()), "design_sha256": sha(DESIGN_ARTIFACT), "predictor_blocks": len(predictor_inventory), "targets": 5, "horizons": HORIZONS, "grid_cells": 25, "folds": 6, "model_fitting": 0, "performance_scoring": 0, "option_outcome_reads": 0, "layer_b_response_reads": 0, "phase_b": 0, "holdout": False, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": result["updated_utc"]}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            text, count = re.subn(r'("generated_utc"\s*:\s*)"[^"]+"', rf'\1"{result["updated_utc"]}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    section = ("## Post-V2 Market-State Predictive Skill Phase-A Designed\n\n" f"- Decision: `{DECISION}`\n" f"- Design artifact: `{DESIGN_ARTIFACT.resolve()}`; SHA-256: `{sha(DESIGN_ARTIFACT)}`.\n" "- Frozen research grid: `5` targets x `5` horizons = `25` cells across `6` exact temporal folds.\n" "- Predictor inventory is limited to six accepted pre-decision authority blocks; current production-scale field persistence remains an explicit fail-closed execution precondition.\n" "- Model fitting, metric computation, feature selection, target ranking, option/Layer-B reads, Phase B, and holdout access remain zero/false.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Market-State Predictive Skill Phase-A Designed" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = result["updated_utc"]
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
