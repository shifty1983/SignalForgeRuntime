"""Reconcile and freeze post-V2 market-state target feasibility."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN_RESULT = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/post_v2_market_state_target_feasibility_design_v100.json"
CANARY_RESULT = ROOT / "artifacts/current_run/458_execute_post_v2_market_state_target_feasibility_canary_v100/result_v100.json"
PATH_RESULT = ROOT / "artifacts/current_run/460_return_exact_post_v2_market_state_target_feasibility_full_phase_a_blockers_only_v100/result_v100.json"
FULL_RESULT = ROOT / "artifacts/current_run/461_repair_post_v2_market_state_target_feasibility_classification_and_resume_full_phase_a_v100/result_v100.json"
EVIDENCE = ROOT / "artifacts/current_run/461_repair_post_v2_market_state_target_feasibility_classification_and_resume_full_phase_a_v100/full_phase_a_five_target_evidence_v100.json"
MATRIX_RESULT = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/result_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
TIMING_RESULT = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/result_v100.json"
TIMING = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
FOLD_HANDOFF = ROOT / "artifacts/current_run/435_execute_research_v2_b_forecast_skill_full_phase_a_v100/v2_c_handoff_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/462_reconcile_and_freeze_post_v2_market_state_target_feasibility_results_v100"
FROZEN = OUT / "post_v2_market_state_target_feasibility_results_frozen_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_RESULTS_FROZEN_ACCEPTED"
OLD_GATE = "RECONCILE_AND_FREEZE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_RESULTS_V100"
NEXT_GATE = "DESIGN_POST_V2_MARKET_STATE_PREDICTIVE_SKILL_PHASE_A_V100"
OLD_SUBSTAGE = "reconcile_and_freeze_market_state_target_feasibility_results"
NEXT_SUBSTAGE = "design_post_v2_market_state_predictive_skill_phase_a"
KEY = "research_v2_market_state_target_feasibility_results_frozen_v100"
READY = {
    "UNDERLYING_DIRECTION",
    "UNDERLYING_RETURN_MAGNITUDE",
    "UNDERLYING_REALIZED_VOLATILITY",
    "UNDERLYING_ADVERSE_EXCURSION",
    "UNDERLYING_REALIZED_VARIANCE",
}
UNAVAILABLE = {"UNDERLYING_REALIZED_RANGE", "UNDERLYING_PATH_ASYMMETRY"}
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


def require_hash(path: Path, expected: str) -> None:
    actual = sha(path)
    if actual.lower() != expected.lower():
        raise RuntimeError(f"SHA mismatch for {path}: {actual} != {expected}")


def main() -> int:
    design_result = json.loads(DESIGN_RESULT.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    canary = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    path_result = json.loads(PATH_RESULT.read_text(encoding="utf-8"))
    full = json.loads(FULL_RESULT.read_text(encoding="utf-8"))
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    matrix_result = json.loads(MATRIX_RESULT.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    timing_result = json.loads(TIMING_RESULT.read_text(encoding="utf-8"))
    timing = json.loads(TIMING.read_text(encoding="utf-8"))
    folds = json.loads(FOLDS.read_text(encoding="utf-8"))
    fold_handoff = json.loads(FOLD_HANDOFF.read_text(encoding="utf-8"))
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))

    if design_result.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_V100_DESIGNED" or design_result.get("blocker_count") != 0:
        raise RuntimeError("design predecessor is not accepted")
    if sha(DESIGN) != design_result.get("design_sha256"):
        raise RuntimeError("design artifact SHA mismatch")
    if canary.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CANARY_ACCEPTED" or canary.get("blocker_count") != 0:
        raise RuntimeError("canary predecessor is not accepted")
    if path_result.get("decision") != "POST_V2_MARKET_STATE_TARGET_PATH_AUTHORITY_HISTORICALLY_UNAVAILABLE_ACCEPTED":
        raise RuntimeError("path-authority reconciliation is not accepted")
    if full.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_COMPLETE_ACCEPTED" or full.get("blocker_count") != 0:
        raise RuntimeError("full Phase-A predecessor is not accepted")
    if sha(EVIDENCE) != full.get("evidence_sha256"):
        raise RuntimeError("evidence artifact SHA mismatch")
    if matrix_result.get("blocker_count") != 0 or matrix_result.get("decision") != "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT":
        raise RuntimeError("data-gap matrix predecessor is not accepted")
    if sha(MATRIX) != matrix_result.get("matrix_sha256"):
        raise RuntimeError("data-gap matrix SHA mismatch")
    if timing_result.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED" or timing_result.get("blocker_count") != 0:
        raise RuntimeError("timing authority predecessor is not accepted")
    if sha(TIMING) != timing_result.get("frozen_sha256"):
        raise RuntimeError("timing authority SHA mismatch")
    if folds.get("decision") != "SIGNALFORGE_TEMPORAL_RESEARCH_FOLDS_PURGE_EMBARGO_V100_FROZEN_ACCEPTED":
        raise RuntimeError("temporal fold authority is not accepted")
    if len(folds.get("folds", [])) != 6 or len(fold_handoff.get("temporal_folds", [])) != 6:
        raise RuntimeError("exact six-fold authority is missing")
    if architecture.get("decision") != "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED":
        raise RuntimeError("architecture predecessor is not accepted")

    inventory = design["target_inventory"]
    if len(inventory) != 12 or len(READY) + len(UNAVAILABLE) != 7:
        raise RuntimeError("target inventory count mismatch")
    by_id = {item["target_id"]: item for item in inventory}
    prospective = [item["target_id"] for item in inventory if item.get("feasibility_class") == "PROSPECTIVE_ONLY"]
    if len(prospective) != 5 or set(prospective) & READY or set(prospective) & UNAVAILABLE:
        raise RuntimeError("prospective-only target accounting mismatch")
    if set(full.get("phase_a_ready_target_ids", [])) != READY or set(full.get("evaluated_target_ids", [])) != READY:
        raise RuntimeError("Phase-A-ready target set mismatch")
    if full.get("classification_repair", {}).get("prospective_only") != 5 or full.get("classification_repair", {}).get("not_feasible_with_current_authority") != 2:
        raise RuntimeError("classification counts mismatch")
    if any(full.get("classification_repair", {}).get(name) for name in ("formula_changed", "identity_changed", "producer_semantics_changed", "historical_proxy_substituted")):
        raise RuntimeError("semantic mutation reported")
    if path_result.get("source_substitution") or path_result.get("formula_substitution") or path_result.get("historical_fabrication"):
        raise RuntimeError("path authority substitution/fabrication reported")
    if evidence.get("identity_controls", {}).get("duplicates") != 0 or any(evidence.get("identity_controls", {}).get(k) for k in ("ambiguous", "wrong_symbol", "wrong_date", "wrong_horizon", "fuzzy", "many_to_many")):
        raise RuntimeError("identity control failure")
    if any(evidence.get("timing_leakage", {}).get(k) for k in ("target_as_predictor", "future_interval", "cross_date", "cross_symbol")):
        raise RuntimeError("timing leakage control failure")
    if full.get("positive_controls", {}).get("passed") != 5 or full.get("negative_controls", {}).get("rejected") != 14 or full.get("determinism_mismatches") != 0:
        raise RuntimeError("control evidence mismatch")

    coverage = full["target_coverage"]
    if any(coverage[target]["final_feasibility_class"] != "FEASIBLE_FOR_PHASE_A_RESEARCH" for target in READY):
        raise RuntimeError("coverage feasibility class mismatch")
    if coverage["UNDERLYING_REALIZED_VOLATILITY"]["missing"] != 8 or coverage["UNDERLYING_REALIZED_VARIANCE"]["missing"] != 8:
        raise RuntimeError("volatility/variance missing count mismatch")
    if full.get("performance_values") != 0 or full.get("model_fits") != 0 or full.get("option_outcome_reads") != 0 or full.get("phase_b") != 0 or full.get("holdout") is not False:
        raise RuntimeError("scope safety mismatch")
    if timing.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED":
        raise RuntimeError("timing artifact decision mismatch")

    next_dependency = {
        "class": "MARKET_STATE_PREDICTIVE_SKILL_DESIGN",
        "question": "DOES_PRE_DECISION_EVIDENCE_CONTAIN_STABLE_OUT_OF_SAMPLE_SKILL_FOR_ANY_OF_THE_FIVE_FROZEN_MARKET_STATE_TARGETS",
        "next_gate": NEXT_GATE,
        "implementation_started": False,
    }
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    frozen = {
        "artifact_type": "signalforge_post_v2_market_state_target_feasibility_results_frozen_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design": {"path": str(DESIGN.resolve()), "sha256": sha(DESIGN)},
        "canary": {"path": str(CANARY_RESULT.resolve()), "sha256": sha(CANARY_RESULT)},
        "path_authority_reconciliation": {"path": str(PATH_RESULT.resolve()), "sha256": sha(PATH_RESULT)},
        "full_phase_a": {"path": str(FULL_RESULT.resolve()), "sha256": sha(FULL_RESULT)},
        "evidence": {"path": str(EVIDENCE.resolve()), "sha256": sha(EVIDENCE)},
        "data_gap_matrix": {"path": str(MATRIX.resolve()), "sha256": sha(MATRIX)},
        "timing_authority": {"path": str(TIMING.resolve()), "sha256": sha(TIMING)},
        "architecture": {"path": str(ARCHITECTURE.resolve()), "sha256": sha(ARCHITECTURE)},
        "target_accounting": {"authorized": 12, "phase_a_ready": 5, "prospective_only": 5, "not_feasible_with_current_authority": 2, "unclassified": 0, "double_counted": 0},
        "phase_a_ready_targets": [{**by_id[target], "feasibility_class": "FEASIBLE_FOR_PHASE_A_RESEARCH", "coverage": coverage[target]} for target in full["phase_a_ready_target_ids"]],
        "prospective_only_targets": [{**by_id[target], "historical_values_created": 0, "feasibility_class": "PROSPECTIVE_ONLY"} for target in prospective],
        "unavailable_targets": [
            {"target_id": "UNDERLYING_REALIZED_RANGE", "feasibility_class": "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY", "authority_limitation": "HIGH_LOW_PATH_AUTHORITY_NOT_AVAILABLE", "reason": "REQUIRED_HISTORICAL_PATH_AUTHORITY_DOES_NOT_EXIST", "formula_changed": False, "proxy_substitution": False, "historical_fabrication": False},
            {"target_id": "UNDERLYING_PATH_ASYMMETRY", "feasibility_class": "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY", "authority_limitation": "EXCURSION_PATH_AUTHORITY_NOT_AVAILABLE", "reason": "REQUIRED_HISTORICAL_PATH_AUTHORITY_DOES_NOT_EXIST", "formula_changed": False, "proxy_substitution": False, "historical_fabrication": False},
        ],
        "population": full["population"],
        "horizons": {"supported": HORIZONS, "preferred_horizon": None},
        "target_identity_contract": design["target_identity_contract"],
        "timing_contract": timing,
        "temporal_study_contract": {"authority_path": str(FOLDS.resolve()), "authority_sha256": sha(FOLDS), "folds": folds["folds"], "fold_count": 6, "chronological_ordering": True, "training_before_validation": True, "same_unit_leakage": 0, "target_fold_overlap": 0, "unsupported_early_fold": "INSUFFICIENT_EARLY_FOLD_SUPPORT", "execution": False},
        "support_rules": {"training_decision_dates": 252, "per_horizon_group_fold_observations": 30, "below_threshold": "INSUFFICIENT_SUPPORT; no interpretation or imputation"},
        "metric_contracts": design["metric_contracts"],
        "baseline_contracts": design["baseline_contracts"],
        "coverage_gaps": {"volatility_variance_rows": 8, "accounted": 8, "silent_drops": 0, "imputed": 0, "fabricated": 0},
        "controls": {"positive": full["positive_controls"], "negative": full["negative_controls"], "determinism_mismatches": 0, "identity": evidence["identity_controls"], "timing_leakage": evidence["timing_leakage"]},
        "feasibility_interpretation": full["feasibility_interpretation"],
        "performance": {"accuracy": "NOT COMPUTED", "AUC": "NOT COMPUTED", "Brier": "NOT COMPUTED", "log_loss": "NOT COMPUTED", "R2": "NOT COMPUTED", "correlation_IC": "NOT COMPUTED", "Sharpe": "NOT COMPUTED", "PnL": "NOT COMPUTED"},
        "no_ranking": True,
        "no_option_outcome_boundary": {"option_outcome_reads": 0, "layer_b_response_reads": 0},
        "layer_b": {"structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "response_observation": "NOT_READY"},
        "workflow_governance": {"architecture": "COMPLETE_ACCEPTED", "data_gap_matrix": "COMPLETE_ACCEPTED", "p0": "COMPLETE_ACCEPTED", "layer_b_structure": "COMPLETE_ACCEPTED", "layer_a_timing_authority": "COMPLETE_ACCEPTED", "layer_a_market_state_target_feasibility": "COMPLETE_ACCEPTED", "layer_a_predictive_skill_research": "NOT_STARTED", "layer_b_response_observation": "NOT_READY", "phase_b": "SEALED", "holdout": "UNEXPOSED"},
        "safety": {"production_mutations": 0, "economic_mutations": 0, "historical_fabrication": 0, "source_substitution": 0, "formula_substitution": 0, "model_fitting": 0, "performance_scoring": 0, "feature_selection": 0, "threshold_optimization": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "next_dependency": next_dependency,
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    FROZEN.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_market_state_target_feasibility_results_freeze_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": sha(FROZEN), "design_sha256": sha(DESIGN), "canary_sha256": sha(CANARY_RESULT), "full_phase_a_sha256": sha(FULL_RESULT), "evidence_sha256": sha(EVIDENCE), "target_accounting": frozen["target_accounting"], "phase_a_ready_target_ids": full["phase_a_ready_target_ids"], "prospective_only_target_ids": prospective, "unavailable_target_ids": sorted(UNAVAILABLE), "coverage_gap_rows": 8, "positive_controls": "5/5", "negative_controls": "14/14 rejected", "determinism_mismatches": 0, "performance_scoring": 0, "model_fitting": 0, "option_outcome_reads": 0, "phase_b": 0, "holdout": False, "matrix_counts": {"P0": 37, "P1_remaining": 57, "P2": 30, "P3": 0}, "next_gate": NEXT_GATE, "updated_utc": now}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    TERMINAL.joinpath("compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERMINAL.joinpath("run_console.txt").write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": sha(FROZEN), "target_accounting": frozen["target_accounting"], "phase_a_ready_target_ids": full["phase_a_ready_target_ids"], "prospective_only_target_ids": prospective, "unavailable_target_ids": sorted(UNAVAILABLE), "coverage_gap_rows": 8, "p0": 37, "p1_remaining": 57, "p2": 30, "p3": 0, "layer_a_predictive_skill": "NOT_STARTED", "layer_b_structure": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "layer_b_response": "NOT_READY", "phase_b": "SEALED", "holdout": "UNEXPOSED", "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            text, count = re.subn(r'("generated_utc"\s*:\s*)"[^"]+"', rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    section = ("## Post-V2 Market-State Target Feasibility Results Frozen Accepted\n\n" f"- Decision: `{DECISION}`\n" f"- Result artifact: `{RESULT.resolve()}`; SHA-256: `{sha(RESULT)}`.\n" f"- Frozen artifact: `{FROZEN.resolve()}`; SHA-256: `{sha(FROZEN)}`.\n" "- Target accounting: `12` authorized, `5` Phase-A-ready, `5` prospective-only with historical values `0`, and `2` not feasible with current authority; unclassified and double-counted `0`.\n" "- The five Phase-A-ready IDs are preserved as an eligible research set, not ranked. Exact six-fold temporal authority, timing authority, metrics, baselines, support rules, coverage, and non-fabrication controls are frozen.\n" "- Performance/model fitting/option-outcome reads/Phase B/holdout remain `0/0/0/0/false`; Layer-B structure is ready and response observation is not ready.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Market-State Target Feasibility Results Frozen Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
