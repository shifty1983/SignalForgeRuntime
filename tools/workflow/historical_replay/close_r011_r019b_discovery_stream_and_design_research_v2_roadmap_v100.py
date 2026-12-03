import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
R018 = ROOT / "artifacts/current_run/401_reconcile_and_freeze_r018_cross_reference_response_failure_results_v100/r018_cross_reference_response_failure_results_frozen_v100.json"
R019 = ROOT / "artifacts/current_run/405_reconcile_and_freeze_r019_native_decision_time_response_composition_results_v100/r019_native_decision_time_response_composition_results_frozen_v100.json"
R019B = ROOT / "artifacts/current_run/408_reconcile_r019b_full_path_binding_coverage_before_full_run_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/409_close_r011_r019b_discovery_stream_and_design_research_v2_roadmap_v100"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    r018 = json.loads(R018.read_text(encoding="utf-8"))
    r019 = json.loads(R019.read_text(encoding="utf-8"))
    r019b = json.loads(R019B.read_text(encoding="utf-8"))
    closure = {
        "artifact_type": "signalforge_r011_r019b_discovery_stream_closed_research_v2_roadmap_v100",
        "decision": "R011_R019B_DISCOVERY_STREAM_CLOSED_RESEARCH_V2_ROADMAP_ACCEPTED",
        "blocker_count": 0,
        "next_gate": "DESIGN_RESEARCH_V2_IDENTITY_AND_EVIDENCE_CONTRACT_V100",
        "discovery_stream": {
            "status": "CLOSED_DISCOVERY_STREAM",
            "authority_boundary": "DISCOVERY_STREAM_EXHAUSTED_AT_ACCEPTED_AUTHORITY_BOUNDARY",
            "r018_interpretation": "RESPONSE_STATES_SHOW_CLEAR_PERSISTED_SEPARATION",
            "r019_interpretation": "INSUFFICIENT_VALID_EVIDENCE",
            "r019_authority_conclusion": "PARTIAL_UNSTABLE_SIGNAL",
            "preserved_r003_signal": "R003_DECISION_TIME_FEATURE_SIGNAL_NOT_REJECTED",
            "stable_prospective_use": "STABLE_PROSPECTIVE_USE_NOT_ESTABLISHED",
            "r019b_disposition": "FULL_PATH_AUTHORITY_PRESENT_BUT_NOT_BINDABLE_TO_FROZEN_RESPONSE_POPULATION",
        },
        "accepted_findings": {
            "forecast": {
                "overall_directional_skill": "WEAK_MIXED",
                "horizon_specific_signal": "PRESENT",
                "broad_forecast_strength_claim": False,
            },
            "monetization": {
                "correct_forecast_implied_successful_option_monetization": False,
                "state_a_never_positive": 41992,
                "state_b_positive_then_loss": 17988,
                "state_c_profitable": 16656,
            },
            "large_favorable_movement": {
                "r017_gt_4_percent_control_preserved": True,
                "large_favorable_underlying_move_reliably_created_positive_option_response": False,
            },
            "response_mechanism": {
                "persisted_separation": "RESPONSE_STATES_SHOW_CLEAR_PERSISTED_SEPARATION",
                "descriptive_associations": [
                    "stronger_favorable_option_excursion",
                    "smaller_adverse_excursion",
                    "positive_response_balance",
                ],
                "causal_claim": False,
            },
            "prospective_signal": {
                "m2_improved_aggregate_metrics_over_m1": True,
                "aggregate_signal_existed": True,
                "temporal_portability_established": False,
                "m3_static_authority_added_stable_incremental_improvement": False,
                "classification": "PARTIAL_UNSTABLE_SIGNAL",
            },
            "full_path": {
                "root319_rich_realized_path_authority": True,
                "exact_r018_population_binding_preserved": False,
                "full_path_attribution_executable": False,
            },
        },
        "closed_questions": [
            "positive_negative_expectancy_as_simple_eligibility_gate",
            "selection_depth_thinning_as_sufficient_repair",
            "broad_structural_cohort_filtering_as_sufficient_repair",
            "larger_favorable_underlying_movement_as_sufficient_explanation",
            "static_rich_feature_augmentation_as_demonstrated_stabilizer",
            "unsupported_exit_rule_inference_from_mfe_alone",
            "historical_opportunity_intent_recovery",
            "r019b_path_attribution_using_current_r018_root319_binding",
        ],
        "unresolved_questions": [
            "where_economic_information_enters_signalforge_chain",
            "where_information_is_lost",
            "which_decision_point_can_identify_loss_using_information_available_at_that_time",
            "forecast_quality_independent_of_option_outcomes",
            "conditional_option_expression_quality",
            "pre_trade_decision_quality",
            "post_entry_trade_state_and_management_quality",
        ],
        "research_v2": {
            "program_question": "WHERE_DOES_ECONOMIC_INFORMATION_ENTER_THE_SIGNALFORGE_CHAIN_WHERE_IS_IT_LOST_AND_AT_WHICH_DECISION_POINT_CAN_THAT_LOSS_BE_IDENTIFIED_USING_INFORMATION_AVAILABLE_AT_THAT_TIME",
            "V2-A": "IDENTITY_AND_EVIDENCE_CONTRACT",
            "V2-B": "FORECAST_SKILL",
            "V2-C": "CONDITIONAL_MONETIZATION_EXPRESSION",
            "V2-D": "PROSPECTIVE_DECISION_QUALITY",
            "V2-E": "POST_ENTRY_TRADE_STATE",
            "V2-F": "PRESPECIFIED_ONE_LAYER_REPAIR",
            "V2-G": "PHASE_A_ECONOMIC_CONFIRMATION",
            "V2-H": "PHASE_B_SEALED_ONE_SHOT_CONFIRMATION",
            "phase_b_prerequisites": ["mechanism_frozen", "predictors_frozen", "model_or_rule_frozen", "thresholds_frozen", "ranking_frozen", "portfolio_interaction_frozen", "stopping_criteria_frozen"],
        },
        "identity_evidence_contract": {
            "immutable_lineage": ["decision_date", "state", "forecast", "opportunity_intent", "construction_request", "candidate_key", "system", "operator_id", "exact_structure", "valuation", "execution_state", "realized_path", "terminal_outcome"],
            "required_path_fields": ["candidate_system_identity", "timestamp", "underlying_observation", "option_structure_observation", "executable_value", "quote_provenance", "path_sequence_identity"],
            "no_fuzzy_or_proxy_join": True,
        },
        "decision_time_field_requirements": {
            "structure": ["leg_count", "right", "side", "strike", "expiration", "dte", "quantities", "debit_credit", "geometry", "defined_risk_identity"],
            "surface": ["atm_iv", "skew", "term_slope", "scenario_iv_state"],
            "risk": ["exact_max_loss", "capital_at_risk", "multiplier"],
            "execution": ["modeled_entry_value", "bid", "ask", "mid", "spread", "liquidity_descriptors"],
            "forecast": ["direction", "magnitude_where_supported", "uncertainty_or_confidence_if_legitimately_produced", "horizon"],
            "opportunity": ["exact_intent_and_request_fields"],
            "greeks": {"delta": "DECIDE_IN_V2_A", "gamma": "DECIDE_IN_V2_A", "theta": "DECIDE_IN_V2_A", "vega": "DECIDE_IN_V2_A", "payoff_sensitivities": "DECIDE_IN_V2_A", "historical_fabrication": False},
        },
        "data_gap_matrix_required": ["opportunity_intent", "system", "exact_legs", "strikes", "expirations", "dte", "iv_surface", "explicit_greeks", "bid_ask_spread", "liquidity", "exact_risk", "synchronized_paths"],
        "research_sequence": [
            "DESIGN_RESEARCH_V2_IDENTITY_AND_EVIDENCE_CONTRACT_V100",
            "DESIGN_RESEARCH_V2_DATA_GAP_MATRIX_V100",
            "DESIGN_RESEARCH_V2_FORECAST_SKILL_V100",
            "DESIGN_RESEARCH_V2_CONDITIONAL_MONETIZATION_V100",
            "DESIGN_RESEARCH_V2_PROSPECTIVE_DECISION_QUALITY_V100",
            "DESIGN_RESEARCH_V2_POST_ENTRY_STATE_V100",
            "DESIGN_RESEARCH_V2_ONE_LAYER_REPAIR_V100",
            "DESIGN_RESEARCH_V2_PHASE_A_ECONOMIC_CONFIRMATION_V100",
            "DESIGN_RESEARCH_V2_PHASE_B_CONFIRMATION_V100",
        ],
        "authority_limits": {
            "r019b_full_run_authorized": False,
            "r019b_exact_intersection": "NOT_COMPUTABLE_UNDER_ACCEPTED_AUTHORITY",
            "root319_preserved_for_future_identity_contract": True,
            "predecessor_artifacts_mutated": False,
        },
        "safety": {
            "new_economics": False,
            "model_fitting": False,
            "historical_reconstruction": False,
            "phase_b_accesses": 0,
            "holdout_exposed": False,
            "production_mutation": False,
            "r011_r019b_evidence_mutation": False,
            "external_data": False,
        },
        "source_authorities": {
            "r018": str(R018),
            "r018_sha256": sha(R018),
            "r019": str(R019),
            "r019_sha256": sha(R019),
            "r019b_reconciliation": str(R019B),
            "r019b_reconciliation_sha256": sha(R019B),
        },
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result_path = OUT / "result_v100.json"
    write(result_path, closure)
    closure["result_sha256"] = sha(result_path)
    write(OUT / "r011_r019b_discovery_stream_closure_and_research_v2_roadmap_v100.json", closure)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    terminal.joinpath("compact_result.txt").write_text(json.dumps(closure, sort_keys=True) + "\n", encoding="utf-8")
    terminal.joinpath("errors.txt").write_text("No execution error. R011-R019B discovery stream closed at accepted authority boundary; no V2 research executed.\n", encoding="utf-8")
    terminal.joinpath("run_console.txt").write_text("discovery_closure decision=%s blocker_count=%d next_gate=%s\n" % (closure["decision"], closure["blocker_count"], closure["next_gate"]), encoding="utf-8")
    print(json.dumps(closure, sort_keys=True))


if __name__ == "__main__":
    main()
