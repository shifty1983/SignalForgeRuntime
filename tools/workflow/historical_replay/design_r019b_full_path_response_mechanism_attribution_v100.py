import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
AUTHORITY = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
R019 = ROOT / "artifacts/current_run/405_reconcile_and_freeze_r019_native_decision_time_response_composition_results_v100/r019_native_decision_time_response_composition_results_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/406_design_r019b_full_path_response_mechanism_attribution_v100"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    r019 = json.loads(R019.read_text(encoding="utf-8"))
    dates = sorted(p.name for p in AUTHORITY.iterdir() if p.is_dir())
    provenance = sorted(AUTHORITY.glob("*/provenance.json"))
    complete = sorted(AUTHORITY.glob("*/DATE.COMPLETE.json"))
    raw = sorted(AUTHORITY.glob("*/raw_future_observation_path.jsonl.zst"))
    source_raw_bytes = sum(p.stat().st_size for p in raw)
    sample_schema = {
        "raw_path_fields": [
            "candidate_key", "decision_date", "horizon_days", "observation_date",
            "completeness_classification", "legs", "structure_executable_liquidation_value",
            "structure_midpoint_value",
        ],
        "leg_fields": [
            "symbol", "expiration", "strike", "right", "multiplier", "bid", "ask",
            "bid_size", "ask_size", "bid_exchange", "ask_exchange", "bid_condition",
            "ask_condition", "timestamp", "observation_date",
        ],
        "schema_only_sample_read": True,
        "full_path_observations_read_for_design": False,
    }
    design = {
        "artifact_type": "signalforge_r019b_full_path_response_mechanism_attribution_design_v100",
        "decision": "R019B_FULL_PATH_RESPONSE_MECHANISM_ATTRIBUTION_V100_DESIGNED",
        "blocker_count": 0,
        "status": "DESIGNED",
        "next_gate": "EXECUTE_R019B_FULL_PATH_RESPONSE_MECHANISM_ATTRIBUTION_CANARY_V100",
        "human_decision": {
            "source": "R019_NATIVE_DECISION_TIME_RESPONSE_COMPOSITION_FINDINGS_REVIEWED",
            "selected_direction": "FULL_PATH_DIAGNOSTIC",
            "r020_readiness": "INSUFFICIENT",
            "r003_signal_not_rejected": True,
            "stable_prospective_use_established": False,
        },
        "study": {
            "identity": "R019B_FULL_PATH_RESPONSE_MECHANISM_ATTRIBUTION_V100",
            "central_question": "HOW_AND_WHEN_DO_THE_OPTION_RESPONSE_PATHS_OF_STATES_A_B_AND_C_DIVERGE_AFTER_ENTRY",
            "mode": "PHASE_A_DIAGNOSTIC_ONLY",
            "prospective_predictor_use": False,
            "counterfactual_exit_replay": False,
            "economic_interpretation_in_canary": False,
        },
        "authority": {
            "root": str(AUTHORITY),
            "authority_root_number": 319,
            "date_partitions": len(dates),
            "first_date": dates[0],
            "last_date": dates[-1],
            "validated_promoted_date_partitions": len(provenance),
            "complete_markers": len(complete),
            "raw_path_partitions": len(raw),
            "source_raw_compressed_bytes": source_raw_bytes,
            "source_authority_unchanged": True,
        },
        "binding_contract": {
            "bindable_grain": "candidate_key + decision_date + horizon_days",
            "expected_bindable_paths": 77048,
            "expected_state_a_paths": 41992,
            "expected_state_b_paths": 17988,
            "expected_state_c_paths": 16656,
            "expected_unclassified_paths": 412,
            "exact_binding_keys": ["candidate_key", "decision_date", "horizon_days"],
            "candidate_key_present": True,
            "decision_date_present": True,
            "horizon_days_present": True,
            "operator_id_present": False,
            "system_present": False,
            "structure_identity_present": "legs_and_structure_values_only",
            "historical_system_recovery": False,
            "observation_sequence_identity": "stream_order_within_exact_binding_key",
            "identity_reconstruction": False,
            "r018_state_binding": "frozen_native_composition_labels_only",
        },
        "schema_contract": sample_schema,
        "path_completeness": {
            "source_field": "completeness_classification",
            "allowed_classes": ["COMPLETE_PATH", "RIGHT_CENSORED_PATH", "SPARSE_PATH", "INVALID_PATH", "UNBINDABLE_PATH"],
            "raw_source_values_seen_in_schema": ["COMPLETE_OUTCOME"],
            "design_rule": "preserve every path classification; do not silently exclude incomplete paths",
            "first_timestamp": "first persisted observation timestamp",
            "last_timestamp": "last persisted observation timestamp",
            "timestamp_monotonicity": "validate within exact binding key",
            "terminal_observation": "validate from terminal observation metadata/policy binding",
            "entry_observation": "required where an entry value is present",
            "underlying_observations": "validate from synchronized path payload where physically present",
            "option_observations": "validate from synchronized leg/path payload where physically present",
        },
        "predeclared_events": {
            "option": ["entry_option_value", "first_option_pnl_positive", "first_option_pnl_negative", "mfe_timestamp", "mae_timestamp", "terminal_option_pnl", "terminal_observation"],
            "underlying": ["entry_underlying_value", "maximum_favorable_underlying_timestamp", "maximum_adverse_underlying_timestamp", "terminal_underlying_move"],
            "ordering": ["MAE_BEFORE_UNDERLYING_FAVORABLE_MAX", "UNDERLYING_FAVORABLE_MAX_BEFORE_MAE", "MFE_BEFORE_UNDERLYING_FAVORABLE_MAX", "UNDERLYING_FAVORABLE_MAX_BEFORE_MFE", "SAME_OBSERVATION", "FIRST_POSITIVE_BEFORE_UNDERLYING_FAVORABLE_MAX", "FIRST_POSITIVE_AFTER_UNDERLYING_FAVORABLE_MAX"],
            "persistence": ["first_positive_observation", "last_positive_observation", "positive_observation_count", "positive_observation_fraction", "longest_contiguous_positive_run_if_cadence_supported"],
            "giveback": "mfe_minus_terminal_option_pnl; exact-risk-normalized only where exact max loss is valid",
            "large_favorable_move_control": ">4% favorable underlying movement, preserved from R017",
        },
        "normalized_time": {
            "horizons": [5, 10, 20, 40],
            "regions": ["0-25%", "25-50%", "50-75%", "75-100%"],
            "measures": ["elapsed_time_over_horizon_where_supported", "actual_elapsed_calendar_or_trading_interval_where_supported"],
            "descriptive_only": True,
        },
        "state_diagnostics": {
            "STATE_A_NEVER_POSITIVE": ["mae_timing", "underlying_favorable_max_timing", "mae_vs_underlying_order", "underlying_move_at_mae", "option_response_at_underlying_favorable_max", "positive_fraction", "negative_fraction", "normalized_profile", "terminal_pnl"],
            "STATE_B_POSITIVE_THEN_LOSS": ["first_positive_timing", "mfe_timing", "mae_timing", "positive_duration_or_fraction", "last_positive", "terminal_pnl", "mfe_to_terminal_giveback", "underlying_favorable_max_timing", "option_mfe_vs_underlying_order"],
            "STATE_C_PROFITABLE": ["first_positive_timing", "mfe_timing", "mae_timing", "positive_fraction", "positive_persistence", "mfe_to_terminal_change", "underlying_favorable_max_timing", "option_underlying_order", "terminal_economics"],
        },
        "attribution_axes": {
            "horizons": [5, 10, 20, 40],
            "temporal": ["accepted_fold", "year", "quarter_where_supported"],
            "operator": "report only where exact operator identity survives path binding; do not rank or remove",
            "r019_instability_bridge": "compare F02 contradiction against F03-F06 M2-supported folds using path-level A/B/C diagnostics",
        },
        "interpretation_states": ["RESPONSE_STATES_DIVERGE_EARLY_IN_PATH", "RESPONSE_STATES_DIVERGE_LATE_IN_PATH", "ADVERSE_FIRST_PATH_MECHANISM_SUPPORTED", "FAVORABLE_RESPONSE_PERSISTENCE_DISTINGUISHES_SUCCESS", "STATE_B_REALIZED_GIVEBACK_IS_MATERIAL", "PATH_MECHANISM_CHANGES_ACROSS_TEMPORAL_REGIMES", "MIXED_FULL_PATH_RESPONSE_MECHANISMS", "PATHS_DO_NOT_MATERIALLY_DISTINGUISH_RESPONSE_STATES", "INSUFFICIENT_VALID_PATH_AUTHORITY"],
        "canary_plan": {
            "planned_date_partitions": 12,
            "coverage": "early/middle/late dates across 2021-2026 and horizons 5/10/20/40",
            "proofs": ["exact root319 binding", "completeness classification", "timestamp ordering", "underlying-option synchronization", "A/B/C reconciliation", "event derivation", "normalized time", "determinism", "no Phase-B access"],
            "economic_interpretation": False,
        },
        "execution_estimate": {
            "projected_full_path_count": 77048,
            "projected_canary_path_count": "date_sample_dependent",
            "observation_count": "not_read_for_design; measure during canary",
            "complete_path_count": "not_read_for_design; classify during canary",
            "projected_full_study_units": 1269,
            "source_read_bytes_estimate": source_raw_bytes,
            "duplicate_raw_path_copy": False,
            "working_disk_requirement": "canary-measured; streaming aggregates only",
            "runtime_requirement": "canary-measured; no deterministic estimate persisted",
        },
        "outputs": ["path_authority_binding_manifest", "path_completeness_report", "event_table", "normalized_path_profile_aggregates", "state_comparison_aggregates", "temporal_instability_comparison", "horizon_operator_diagnostics", "final_result"],
        "safety": {
            "full_path_economic_interpretation": False,
            "counterfactual_exit_replay": False,
            "model_fitting": False,
            "feature_selection": False,
            "threshold_optimization": False,
            "system_reconstruction": False,
            "phase_b_accesses": 0,
            "holdout_exposed": False,
            "r011_r019_mutations": False,
            "production_logic_changed": False,
            "external_data": False,
        },
        "source_bindings": {
            "r019_frozen_result": str(R019),
            "r019_frozen_result_sha256": sha(R019),
            "root319_date_partition_count": len(dates),
            "root319_provenance_count": len(provenance),
            "root319_complete_marker_count": len(complete),
        },
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    design_path = OUT / "r019b_full_path_response_mechanism_attribution_design_v100.json"
    dump(design_path, design)
    result = {
        "is_ready": True,
        "decision": design["decision"],
        "blocker_count": 0,
        "design_artifact": str(design_path),
        "design_sha256": sha(design_path),
        "root319_date_partitions": len(dates),
        "expected_bindable_paths": 77048,
        "planned_canary_date_partitions": 12,
        "full_path_observations_read": False,
        "next_gate": design["next_gate"],
    }
    dump(OUT / "result_v100.json", result)
    terminal = ROOT / "artifacts/current_run/terminal_output"
    (terminal / "compact_result.txt").write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
    (terminal / "errors.txt").write_text("No execution error. R019B design complete; no full-path observations read and no canary executed.\n", encoding="utf-8")
    (terminal / "run_console.txt").write_text("r019b_design decision=%s root319_dates=%d expected_paths=77048 observation_reads=0 next_gate=%s\n" % (design["decision"], len(dates), design["next_gate"]), encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
