"""Design only the frozen V2-C conditional monetization diagnostic canary."""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/437_design_research_v2_c_conditional_monetization_diagnostic_canary_v100"
RESULT = OUT / "result_v100.json"
DESIGN = OUT / "research_v2_c_conditional_monetization_diagnostic_canary_design_v100.json"
SELECTION = OUT / "canary_selection_manifest_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
V2B_RESULT = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/research_v2_b_forecast_skill_results_frozen_v100.json"
V2B_HANDOFF = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/v2_c_diagnostic_monetization_handoff_frozen_v100.json"
V2B_CANARY = ROOT / "artifacts/current_run/434_execute_research_v2_b_forecast_skill_canary_v100/result_v100.json"
R017_VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
R017_AGG = ROOT / "artifacts/current_run/391_execute_r017_no_positive_mfe_response_attribution_full_phase_a_v100/r017_no_positive_mfe_response_attribution_full_phase_a_aggregate_v100.json"
R017_RESULT = ROOT / "artifacts/current_run/391_execute_r017_no_positive_mfe_response_attribution_full_phase_a_v100/r017_no_positive_mfe_response_attribution_full_phase_a_result_v100.json"
OUTCOME = ROOT / "artifacts/current_run/11_canonical_historical_structure_outcome_materialization_v1445mftfiddaeccbambdd/canonical_historical_structure_outcomes_v1445mftfiddaeccbambdd.jsonl"
OUTCOME_RESULT = ROOT / "artifacts/current_run/11_hist_outcomes_v1445mftfiddaeccbambpi/result_v1445mftfiddaeccbambpi.json"
OUTCOME_SUMMARY = ROOT / "artifacts/current_run/11_hist_outcomes_v1445mftfiddaeccbambpi/summary_v1445mftfiddaeccbambpi.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    started = time.perf_counter()
    v2b, handoff, canary = load(V2B_RESULT), load(V2B_HANDOFF), load(V2B_CANARY)
    r017_agg, r017_result = load(R017_AGG), load(R017_RESULT)
    outcome_result, outcome_summary = load(OUTCOME_RESULT), load(OUTCOME_SUMMARY)
    fold_doc = load(FOLDS)
    rows = [json.loads(line) for line in R017_VIEW.open(encoding="utf-8") if line.strip()]
    primary = [r for r in rows if r.get("is_r017_primary")]
    blockers: list[str] = []
    if v2b.get("decision") != "RESEARCH_V2_B_FORECAST_SKILL_RESULTS_FROZEN_ACCEPTED":
        blockers.append("frozen V2-B result decision mismatch")
    if v2b.get("final_interpretation") != "NO_STABLE_SKILL":
        blockers.append("V2-B interpretation mismatch")
    if handoff.get("mode") != "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC":
        blockers.append("V2-C handoff mode mismatch")
    if handoff.get("option_economic_values_present"):
        blockers.append("option economics present in V2-B handoff")
    if len(primary) != 41992:
        blockers.append("R017 primary population count mismatch")
    fold_ids = [f["fold_id"] for f in fold_doc["folds"]]
    horizons = sorted({r["horizon_days"] for r in primary})
    operators = sorted({r["operator_id"] for r in primary})
    systems = sorted({r["system"] for r in primary})
    candidate_keys = [r["candidate_key"] for r in primary]
    native_identities = [(r["decision_date"], r["candidate_key"], r["horizon_days"], r["system"], r["operator_id"]) for r in primary]
    if len(native_identities) != len(set(native_identities)):
        blockers.append("duplicate native candidate identities in accepted R017 view")

    # Selection uses only frozen identity, fold, and horizon; no outcome field is read.
    selected = []
    for fold in fold_ids:
        for horizon in horizons:
            cell = sorted((r for r in primary if r["fold"]["fold_id"] == fold and r["horizon_days"] == horizon), key=lambda r: r["candidate_key"])
            for row in cell[:5]:
                selected.append({"candidate_key": row["candidate_key"], "decision_date": row["decision_date"], "horizon_days": row["horizon_days"], "system": row["system"], "operator_id": row["operator_id"], "fold": fold})
    selection = {"artifact_type": "signalforge_research_v2_c_conditional_monetization_canary_selection_v100", "selection_rule": "outcome-blind lexicographic first five accepted R017 primary candidate identities within each frozen fold x physically supported horizon cell", "outcome_fields_used_for_selection": False, "rows": selected, "row_count": len(selected), "key_sha256": hashlib.sha256(json.dumps(selected, sort_keys=True, separators=(",", ":")).encode()).hexdigest(), "folds": fold_ids, "horizons": horizons}
    OUT.mkdir(parents=True, exist_ok=True)
    SELECTION.write_text(json.dumps(selection, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    field_names = sorted(primary[0].keys()) if primary else []
    response_fields = ["mfe_dollars", "mae_dollars", "mfe_over_exact_max_loss", "mae_over_exact_max_loss", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss_dollars", "favorable_move_band", "favorable_underlying_move", "excursion_state", "terminal_giveback"]
    descriptor_fields = [x for x in ["candidate_key", "decision_date", "underlying", "system", "operator_id", "horizon_days", "exact_max_loss_dollars", "forecast_direction", "favorable_move_band", "favorable_underlying_move", "construction_alignment", "year", "quarter"] if x in field_names]
    design = {
        "artifact_type": "signalforge_research_v2_c_conditional_monetization_diagnostic_canary_design_v100",
        "decision": "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_V100_DESIGNED",
        "research_question": "Conditional on frozen Forecast/realized-underlying response state, which accepted structure and market-state characteristics are associated with no response, favorable response with terminal loss, and favorable response with positive terminal economics?",
        "mode": "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC",
        "v2_b_boundary": {"interpretation": "NO_STABLE_SKILL", "forecast_edge_claim_authorized": False, "option_monetization_of_proven_edge_claim_authorized": False},
        "authorities": {
            "v2_b_result": {"path": str(V2B_RESULT.resolve()), "sha256": sha256(V2B_RESULT)},
            "v2_b_handoff": {"path": str(V2B_HANDOFF.resolve()), "sha256": sha256(V2B_HANDOFF)},
            "v2_b_canary": {"path": str(V2B_CANARY.resolve()), "sha256": sha256(V2B_CANARY)},
            "candidate_response_view": {"path": str(R017_VIEW.resolve()), "sha256": sha256(R017_VIEW), "producer": "R017 accepted candidate-level research view", "schema": field_names, "grain": ["decision_date", "candidate_key", "horizon_days", "system", "operator_id"], "rows": len(primary), "unique_native_identities": len(set(native_identities)), "unique_candidate_keys": len(set(candidate_keys)), "decision_dates": len({r["decision_date"] for r in primary}), "horizons": horizons, "systems": systems, "operators": operators, "authority_class": "SELECTED_ONLY_DESCRIPTIVE_RESPONSE_AUTHORITY", "full_rule_compliant_universe_available": False, "selected_only_bias": "selected-only population may confound monetization with prior selection policy; no all-universe claim authorized", "semantic_hash": r017_result.get("source_view_sha256")},
            "option_outcome_evidence": {"path": str(R017_AGG.resolve()), "sha256": sha256(R017_AGG), "producer": "R017 accepted response attribution", "grain": ["decision_date", "candidate_key", "horizon_days", "system", "operator_id"], "mfe": "accepted persisted field in candidate view", "mae": "accepted persisted field in candidate view", "terminal_pnl": "accepted persisted option_gross_pnl_dollars", "terminal_ror": "accepted persisted option_return_on_exact_max_loss", "exact_risk": "accepted persisted exact_max_loss_dollars", "coverage": {"primary_rows": r017_agg["population_reconciliation"]["primary"], "complete_response_rows": r017_agg["population_reconciliation"]["primary"], "incomplete_outcome_rows": outcome_result["incomplete_outcome_row_count"]}, "missing_or_incomplete": outcome_result["incomplete_outcome_row_count"]},
            "canonical_outcome_reference": {"path": str(OUTCOME.resolve()), "sha256": sha256(OUTCOME), "rows": outcome_summary["row_count"], "complete": outcome_summary["complete_count"], "incomplete": outcome_summary["incomplete_count"], "use": "reference only; no reconstruction or authority reopening"},
        },
        "full_universe": {"required": True, "available": False, "primary_population": "selected-only accepted R017 response view", "limitation": "No complete all-rule-compliant structure universe with accepted MFE/MAE/terminal outcome authority exists; selected-only analysis is descriptively biased and cannot support universe-wide structure conclusions."},
        "identity_and_joins": {"candidate_identity": ["decision_date", "candidate_key", "horizon_days", "system", "operator_id"], "forecast_state_identity": ["decision_date", "symbol", "horizon_days"], "candidate_symbol_binding": "underlying", "many_to_one_forecast_to_candidate_expansion": True, "fuzzy_joins": False, "duplicate_identities": 0, "ambiguous_identities": 0},
        "conditioning_states": {"forecast_direction": "frozen V2-B directional definition", "forecast_correctness": "descriptive only; frozen V2-B definition", "magnitude_error": "frozen V2-B magnitude definition", "realized_favorable_move": "frozen V2-B target field", "favorable_move_bands": ["0-0.5%", "0.5-1%", "1-2%", "2-4%", ">4%"], "horizons": [5, 10, 20, 40, 60], "physically_supported_horizons": horizons, "temporal_folds": fold_ids},
        "response_states": {"STATE_A_NO_RESPONSE": "mfe_dollars <= 0", "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS": "mfe_dollars > 0 and option_gross_pnl_dollars <= 0", "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE": "mfe_dollars > 0 and option_gross_pnl_dollars > 0", "UNCLASSIFIED_INCOMPLETE": "required accepted response or terminal field missing/incomplete", "thresholds_frozen_before_execution": True},
        "outcome_dimensions": {"response_capture": "mfe_dollars > 0", "response_magnitude": "mfe_over_exact_max_loss", "adverse_excursion": "mae_over_exact_max_loss", "terminal_monetization": "option_gross_pnl_dollars > 0 and option_return_on_exact_max_loss", "positive_mfe_negative_terminal_is_separate_from_no_response": True, "underlying_response_efficiency": "not authorized unless exact coherent denominator is present in joined units"},
        "descriptor_inventory": {"structure": descriptor_fields, "dte_geometry": [], "surface_iv": [], "liquidity_execution": [], "exact_risk": ["exact_max_loss_dollars", "mfe_over_exact_max_loss", "mae_over_exact_max_loss", "option_return_on_exact_max_loss"], "surface_classification": {"accepted_surface_fields": "none in V2-C response authority", "prospective_predictor_eligible": [], "timing_authority_insufficient": ["historical quote_date-only Surface fields"]}, "liquidity_classification": {"accepted_fields": [], "outcome_only": ["execution outcome fields"], "prospective_predictor_eligible": []}, "decision_output_fields": ["candidate_key", "system", "operator_id", "construction_alignment", "structure geometry when separately bound"]},
        "comparisons": {"primary": ["STATE_A vs STATE_B", "STATE_B vs STATE_C", "STATE_A vs STATE_C"], "controls": ["conditioned on frozen Forecast correctness", "conditioned directly on realized favorable underlying movement"], "stratification": ["horizon", "favorable_move_band", "temporal_fold"], "causal_claim": False, "ranking": False},
        "support": {"minimum_response_state_comparison": 30, "minimum_structure_family": 30, "minimum_operator": 30, "minimum_dte_group": 30, "minimum_moneyness_group": 30, "minimum_surface_group": 30, "minimum_liquidity_group": 30, "minimum_horizon": 30, "minimum_fold": 30, "sparse_state": "INSUFFICIENT_SUPPORT", "no_post_hoc_merging": True},
        "interpretation_states": {"STABLE_STRUCTURE_CONDITIONAL_SEPARATION": "prespecified structure comparison direction consistent across supported folds/horizons with minimum support and no concentration-only explanation", "STABLE_MARKET_STATE_CONDITIONAL_SEPARATION": "same for accepted market descriptors", "MIXED_STRUCTURE_AND_MARKET_SEPARATION": "both classes show supported but nonuniform separation", "PARTIAL_UNSTABLE_MONETIZATION_SEPARATION": "pooled separation with contradictory temporal evidence", "NO_STABLE_MONETIZATION_SEPARATION": "no supported stable separation", "INSUFFICIENT_VALID_EVIDENCE": "identity, authority, coverage, timing, or support insufficient"},
        "mechanism_labels": ["NO_RESPONSE_CAPTURE", "FAVORABLE_RESPONSE_WITH_GIVEBACK", "ADVERSE_EXCURSION_DOMINATED", "VOLATILITY_STATE_MISMATCH", "GEOMETRY_SENSITIVITY", "LIQUIDITY_EXECUTION_DRAG"],
        "canary": {"selection_manifest": str(SELECTION.resolve()), "selection_sha256": sha256(SELECTION), "selection_rule": selection["selection_rule"], "rows": len(selected), "folds": fold_ids, "horizons": horizons, "outcome_blind": True, "all_response_states_not_forced": True, "projected_positive_controls": ["Forecast-state to candidate", "candidate to structure identity", "candidate to exact risk", "candidate to option outcome", "candidate to fold", "candidate to horizon", "candidate to favorable-move band"], "negative_controls": ["wrong candidate identity", "wrong decision date", "wrong horizon", "ambiguous Forecast binding", "future underlying predictor", "MFE predictor", "terminal P&L predictor", "holdout admission", "Phase-B admission", "provenance-incomplete structure field", "post-entry field mislabeled entry descriptor", "Surface timing upgrade"]},
        "full_phase_a_plan": {"population": "all 41,992 accepted R017 primary response-view rows only; selected-only limitation retained", "candidate_rows": 41992, "outcome_rows": 41992, "join_rows": 41992, "groups": "streaming by response state x horizon x fold x prespecified descriptor", "runtime": "streaming JSONL aggregation", "memory": "bounded keyed aggregation", "temporary_disk": "bounded checkpoints and result JSON only"},
        "handoffs": {"v2_d": {"pre_decision_eligible_findings": [], "decision_output_diagnostic_only": descriptor_fields, "outcome_diagnostic_only": response_fields}, "one_layer_repair": "preserve exact mechanism, fold, horizon, structure family, market context, authority class, and prospective-actionability flag; do not implement repair"},
        "safety": {"economic_replay": False, "model_fitting": False, "feature_selection": False, "threshold_optimization": False, "rule_optimization": False, "strategy_ranking": False, "construction_changes": 0, "forecast_changes": 0, "opportunity_changes": 0, "surface_changes": 0, "valuation_changes": 0, "execution_changes": 0, "risk_changes": 0, "v2_b_mutations": 0, "historical_reconstruction": 0, "external_network_data": 0, "phase_b": 0, "holdout": False, "v2_d_started": False, "v2_e_started": False},
        "blocker_count": len(blockers),
        "blockers": blockers,
        "is_ready": not blockers,
        "next_gate": "EXECUTE_RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_V100" if not blockers else "RETURN_EXACT_RESEARCH_V2_C_DESIGN_BLOCKERS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_research_v2_c_conditional_monetization_diagnostic_canary_design_result_v100", "decision": design["decision"] if not blockers else "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_DESIGN_BLOCKED", "is_ready": not blockers, "blocker_count": len(blockers), "design_artifact": str(DESIGN.resolve()), "design_sha256": sha256(DESIGN), "selection_manifest": str(SELECTION.resolve()), "selection_sha256": sha256(SELECTION), "structure_authority": design["authorities"]["candidate_response_view"], "outcome_authority": design["authorities"]["option_outcome_evidence"], "selected_only_limitation": design["full_universe"], "canary": design["canary"], "full_phase_a_plan": design["full_phase_a_plan"], "v2_b_interpretation_preserved": "NO_STABLE_SKILL", "v2_c_mode": design["mode"], "safety": design["safety"], "blockers": blockers, "next_gate": design["next_gate"], "updated_utc": design["updated_utc"]}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "structure_authority", "outcome_authority", "selected_only_limitation", "canary", "v2_b_interpretation_preserved", "v2_c_mode", "safety", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
