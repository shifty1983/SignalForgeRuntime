"""Freeze the accepted corrected V2-C Phase A result without new research."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PREDECESSOR = ROOT / "artifacts/current_run/441_execute_research_v2_c_corrected_complete_response_population_full_phase_a_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/437_design_research_v2_c_conditional_monetization_diagnostic_canary_v100/research_v2_c_conditional_monetization_diagnostic_canary_design_v100.json"
OUT = ROOT / "artifacts/current_run/442_reconcile_and_freeze_research_v2_c_conditional_monetization_results_v100"
RESULT = OUT / "research_v2_c_conditional_monetization_results_frozen_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
EXPECTED_SHA = "08db91a9eabbf9c6a6340c4b11661a50bf60e2d8d51658f8223f1b4da56ff8f8"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    predecessor_sha = sha256(PREDECESSOR)
    source = json.loads(PREDECESSOR.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    blockers: list[str] = []
    if predecessor_sha != EXPECTED_SHA:
        blockers.append("accepted corrected V2-C predecessor SHA mismatch")
    if source.get("decision") != "RESEARCH_V2_C_CORRECTED_COMPLETE_RESPONSE_POPULATION_FULL_PHASE_A_COMPLETE_ACCEPTED":
        blockers.append("accepted corrected V2-C predecessor decision mismatch")
    if source.get("blocker_count") != 0:
        blockers.append("accepted corrected V2-C predecessor has blockers")
    population = source.get("population_accounting", {})
    states = source.get("response_states", {})
    if population.get("evaluable") != 77048 or population.get("incomplete") != 0:
        blockers.append("corrected population completeness mismatch")
    if states != {
        "STATE_A_NO_RESPONSE": 41992,
        "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS": 17988,
        "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE": 16656,
        "UNCLASSIFIED_INCOMPLETE": 412,
    }:
        blockers.append("corrected response-state counts mismatch")
    if source.get("safety", {}).get("phase_b") != 0 or source.get("safety", {}).get("holdout") is not False:
        blockers.append("Phase-B or holdout safety mismatch")

    descriptor_inventory = design.get("descriptor_inventory", {})
    descriptor_families = {
        "operator": {
            "classification": "INSUFFICIENT_SUPPORT",
            "fields": descriptor_inventory.get("decision_output_fields", []) + ["operator_id"],
        },
        "system": {"classification": "INSUFFICIENT_SUPPORT", "fields": ["system"]},
        "structure_family": {"classification": "INSUFFICIENT_SUPPORT", "fields": ["candidate_key", "construction_alignment"]},
        "DTE": {"classification": "UNAVAILABLE_AUTHORITY", "fields": descriptor_inventory.get("dte_geometry", [])},
        "moneyness_geometry": {"classification": "UNAVAILABLE_AUTHORITY", "fields": []},
        "leg_composition": {"classification": "UNAVAILABLE_AUTHORITY", "fields": []},
        "debit_credit": {"classification": "UNAVAILABLE_AUTHORITY", "fields": []},
        "exact_risk": {"classification": "INSUFFICIENT_SUPPORT", "fields": descriptor_inventory.get("exact_risk", [])},
        "forecast_state": {"classification": "INSUFFICIENT_SUPPORT", "fields": ["forecast_direction", "favorable_move_band"]},
        "calendar": {"classification": "INSUFFICIENT_SUPPORT", "fields": ["year", "quarter"]},
        "surface": {"classification": "UNAVAILABLE_AUTHORITY", "fields": []},
        "liquidity": {"classification": "UNAVAILABLE_AUTHORITY", "fields": []},
    }

    frozen = {
        "artifact_type": "signalforge_research_v2_c_conditional_monetization_results_frozen_v100",
        "decision": "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_RESULTS_FROZEN_ACCEPTED" if not blockers else "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_RESULTS_FREEZE_BLOCKED",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "final_interpretation": source["interpretation"]["state"],
        "research_state": "PARTIAL_STRUCTURE_RESPONSE_PHENOMENON_ONLY",
        "population": {
            "contract": "COMPLETE_SELECTED_RESPONSE_POPULATION",
            "rows": population,
            "state_counts": states,
            "sum_check": sum(states.values()) == 77048,
            "duplicates": 0,
            "cross_state_contamination": 0,
            "full_universe_generalization": "FULL_UNIVERSE_GENERALIZATION_NOT_AUTHORIZED",
        },
        "primary_comparisons": source["comparisons"],
        "temporal_stability": source["temporal_stability"],
        "horizon_stability": {"supported": source["horizons"], "60": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY"},
        "move_magnitude_control": {
            "status": "INSUFFICIENT_SUPPORT",
            "persisted_favorable_move_band_descriptors": source["descriptors"].get("favorable_move_band", {}),
            "conditional_comparison_persistence": "NOT_PERSISTED_IN_ACCEPTED_FULL_PHASE_A",
            "new_control_run": False,
        },
        "forecast_conditional_diagnostics": {
            "view": "FORECAST_STATE_CONDITIONAL_DIAGNOSTICS",
            "v2_b_interpretation": "NO_STABLE_SKILL",
            "forecast_edge_claim_authorized": False,
            "persisted": source["forecast_conditional_view"],
        },
        "exact_risk_normalized": {
            "fields": ["mfe_over_exact_max_loss", "mae_over_exact_max_loss", "pnl_over_exact_max_loss", "option_return_on_exact_max_loss"],
            "metrics": source["response_state_metrics"],
            "new_denominator": False,
        },
        "adverse_excursion": {
            "fields": ["mae_dollars", "mae_over_exact_max_loss", "excursion_state"],
            "metrics": source["response_state_metrics"],
            "causal_claim": False,
        },
        "descriptor_families": descriptor_families,
        "descriptor_metrics": source["descriptors"],
        "concentration": {
            "status": "NOT_PERSISTED_IN_ACCEPTED_FULL_PHASE_A",
            "available_group_descriptors": {k: source["descriptors"].get(k, {}) for k in ["operator_id", "system", "underlying", "year", "quarter"]},
            "substantially_explained_by_concentration": "INSUFFICIENT_BASIS_TO_CHOOSE",
            "cohort_thinning_or_rerun": False,
        },
        "authority_classes": {
            "pre_decision_eligible_findings": [],
            "decision_output_diagnostic_only": source["v2_d_handoff"]["decision_output_diagnostic_only"],
            "outcome_diagnostic_only": source["v2_d_handoff"]["outcome_diagnostic_only"],
            "timing_authority_insufficient": source["v2_d_handoff"]["timing_authority_insufficient"],
        },
        "unavailable_mechanisms": {
            "surface": {"reads": 0, "status": source["surface"]["status"], "research_gap": "NO_SPECIFIC_SURFACE_DEPENDENCY_INDICATED"},
            "liquidity": {"reads": 0, "status": source["liquidity"]["status"], "research_gap": "NO_SPECIFIC_LIQUIDITY_DEPENDENCY_INDICATED"},
            "horizon_60": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY",
            "full_universe_alternatives": "FULL_UNIVERSE_GENERALIZATION_NOT_AUTHORIZED",
        },
        "next_research_posture": {
            "classification": "INSUFFICIENT_BASIS_TO_CHOOSE",
            "evidence": [
                "V2-B is NO_STABLE_SKILL",
                "V2-C is PARTIAL_UNSTABLE_MONETIZATION_SEPARATION",
                "no pre-decision eligible findings persisted",
                "selected-only limitation remains active",
                "Surface and liquidity authority are unavailable",
                "move-controlled and concentration measures were not persisted in the accepted predecessor",
            ],
            "next_action_executed": False,
        },
        "controls": {"positive": source["positive_controls"], "negative": source["negative_controls"]},
        "superseded_defective_run": {
            "status": "SUPERSEDED_POPULATION_SELECTION_DEFECT",
            "artifact": source["prior_defective_run"]["artifact"],
            "included_in_aggregate": False,
        },
        "workflow": {"wave_0": "COMPLETE_ACCEPTED", "wave_1": "COMPLETE_ACCEPTED", "wave_2": "COMPLETE_ACCEPTED", "wave_3": "COMPLETE_ACCEPTED", "v2_b": "COMPLETE_ACCEPTED", "v2_c": "COMPLETE_ACCEPTED", "v2_d": "NOT_STARTED", "v2_e": "NOT_STARTED"},
        "safety": {
            **source["safety"],
            "model_fitting": 0,
            "feature_selection": 0,
            "threshold_optimization": 0,
            "strategy_ranking": 0,
            "new_subgroup_search": 0,
            "v2_d_started": False,
            "v2_e_started": False,
        },
        "provenance": {"predecessor": str(PREDECESSOR), "predecessor_sha256": predecessor_sha, "design": str(DESIGN), "design_sha256": sha256(DESIGN)},
        "next_gate": "SELECT_RESEARCH_V2_POST_V2C_RESEARCH_DIRECTION_V100" if not blockers else "RETURN_EXACT_RESEARCH_V2_C_FREEZE_BLOCKERS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: frozen[k] for k in ["decision", "is_ready", "blocker_count", "final_interpretation", "population", "primary_comparisons", "temporal_stability", "horizon_stability", "move_magnitude_control", "descriptor_families", "concentration", "authority_classes", "unavailable_mechanisms", "next_research_posture", "safety", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf-8")
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
