from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/372_design_r014_forecast_to_option_monetization_attribution_v100"
R013 = ROOT / "artifacts/current_run/371_reconcile_and_freeze_r013_structure_conditional_absolute_edge_results_v100"
R012 = ROOT / "artifacts/current_run/367_freeze_r012_valid_predeclared_diagnostics_v100/r012_valid_predeclared_diagnostic_findings_v100.json"
STAGE18 = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    r013_result = R013 / "r013_structure_conditional_absolute_edge_results_frozen_v100.json"
    r013_manifest = R013 / "r013_structure_conditional_absolute_edge_results_immutable_freeze_manifest_v100.json"
    authority = {
        "decision_date_underlying_spot": {"status": "EXACTLY_RECOVERABLE", "source": "frozen Stage18 parent identity; value binding must be verified at canary"},
        "horizon_days": {"status": "EXACTLY_RECOVERABLE", "source": "R013 frozen execution grain", "supported": [5, 10, 20, 40]},
        "forecast_direction": {"status": "UNSUPPORTED", "source": "no accepted Phase-A forecast-direction field persisted in R012/R013 evidence"},
        "forecast_magnitude": {"status": "UNSUPPORTED", "source": "no accepted Phase-A forecast-magnitude field persisted"},
        "forecast_distribution_probability": {"status": "UNSUPPORTED", "source": "R012 probability_positive is expectancy output, not frozen forecast-direction probability"},
        "opportunity_direction": {"status": "UNSUPPORTED", "source": "no accepted Opportunity direction field persisted in the frozen R012/R013 evidence"},
        "opportunity_score": {"status": "UNSUPPORTED", "source": "R012 rank_fraction is candidate ranking, not Opportunity score authority"},
        "candidate_key": {"status": "EXACTLY_RECOVERABLE", "source": "R013 frozen candidate identity"},
        "operator_id": {"status": "EXACTLY_RECOVERABLE", "source": "R013 structural authority"},
        "option_right_legs_strikes_expirations": {"status": "EXACTLY_RECOVERABLE", "source": "frozen Stage18 construction reference"},
        "exact_max_loss": {"status": "EXACTLY_RECOVERABLE", "source": "frozen Stage18 exact_max_loss_dollars"},
        "executable_entry_value": {"status": "EXACTLY_RECOVERABLE", "source": "frozen Stage18 execution-fill entry detail; binding required at canary"},
        "realized_underlying_price_at_horizon": {"status": "UNSUPPORTED", "source": "not persisted in the accepted R013 row authority"},
        "realized_underlying_path": {"status": "UNSUPPORTED", "source": "not persisted in the accepted R013 row authority"},
        "realized_executable_option_pnl": {"status": "EXACTLY_RECOVERABLE", "source": "accepted realized outcome authority"},
        "MAE_MFE": {"status": "EXACTLY_RECOVERABLE", "source": "accepted realized outcome authority"},
        "surface_iv_state": {"status": "UNSUPPORTED", "source": "no accepted surface fields in R013 frozen evidence"},
        "bid_ask_liquidity": {"status": "UNSUPPORTED", "source": "no accepted bid/ask/liquidity fields in R013 frozen evidence"},
    }
    unsupported = [name for name, item in authority.items() if item["status"] == "UNSUPPORTED"]
    specification = {
        "decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_V100_DESIGNED",
        "experiment_id": "R014",
        "purpose": "Separate frozen upstream underlying signal quality from option monetization quality without changing production logic.",
        "central_question": "When frozen State/Forecast/Opportunity information is correct about the underlying, do corresponding option candidates lose money?",
        "chain": ["decision_time_state", "forecast", "opportunity", "construction_candidate", "executable_option_entry", "realized_underlying_path", "realized_option_outcome"],
        "population": {"source": "R013 frozen candidate universe", "candidate_rows": 152620, "phase_a_dates": 786, "systems": ["W1", "W2", "W3", "W4"], "horizons": [5, 10, 20, 40], "horizon_60": "UNSUPPORTED", "prefilter": "none"},
        "minimum_support": {"source": "R013 frozen minimum support", "rows": 30, "decision_dates": 5, "independent_folds": 2, "sparse_cohorts": "report but do not promote"},
        "frozen_groups": {"forecast_correct": "underlying forecast direction correct", "forecast_incorrect": "underlying forecast direction incorrect", "neutral_indeterminate": "only where frozen semantics permit"},
        "four_quadrants": {"Q1": "forecast_correct_and_option_profitable", "Q2": "forecast_correct_and_option_unprofitable", "Q3": "forecast_incorrect_and_option_profitable", "Q4": "forecast_incorrect_and_option_unprofitable"},
        "horizon_targets": [5, 10, 20, 40],
        "monetization_metrics": ["option_realized_PnL", "realized_favorable_underlying_movement", "option_PnL_divided_by_favorable_underlying_movement_where_meaningful", "exact_risk_normalized_option_return", "option_positive_rate_conditional_on_favorable_underlying_movement", "option_loss_rate_despite_correct_directional_forecast"],
        "magnitude_groups": ["realized_move_below_forecast", "approximately_forecast_consistent_move", "realized_move_above_forecast"],
        "temporal": ["six_fold", "year", "quarter"],
        "operator_id": "use_exact_recoverable_operator_id; do not require strategy_family",
        "no_theoretical_greek_decomposition": True,
        "no_new_model": True,
        "phase_b": {"decision_rows": 0, "outcomes": 0, "future_paths": 0, "quote_partitions": 0, "holdout_exposed": False},
        "interpretation_categories": {
            "A": "UPSTREAM_SIGNAL_INSUFFICIENT",
            "B": "SIGNAL_PRESENT_BUT_OPTION_MONETIZATION_FAILS",
            "C": "MIXED_SIGNAL_AND_MONETIZATION_FAILURE",
            "D": "SIGNAL_AND_MONETIZATION_BOTH_SHOW_POSITIVE_EVIDENCE",
            "E": "INSUFFICIENT_VALID_EVIDENCE",
        },
    }
    contracts = {
        "underlying_target_contract": {"targets": ["raw_underlying_return", "absolute_move", "signed_move_relative_to_forecast_direction", "direction_correct", "magnitude_error_where_available"], "horizons": [5, 10, 20, 40], "no_horizon_60": True},
        "four_quadrant_contract": specification["four_quadrants"],
        "execution_liquidity_contract": {"fields": ["bid_ask_spread", "relative_spread", "liquidity_fields", "entry_execution_disposition", "leg_count", "debit_credit", "exact_risk"], "unsupported_fields_must_remain_unsupported": True},
        "surface_contract": {"fields": ["ATM_IV", "skew", "term_slope", "accepted_surface_fields"], "theoretical_decomposition": "UNSUPPORTED_UNLESS_EXACT_AUTHORITY_EXISTS"},
        "temporal_stability_contract": {"folds": "accepted Phase-A temporal folds", "required": ["fold", "year", "quarter"]},
        "interpretation_contract": specification["interpretation_categories"],
    }
    manifest = {
        "decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_EXECUTION_MANIFEST_DESIGN",
        "phase": "PHASE_A_ONLY",
        "unit_grain": "one system x one decision date",
        "systems": ["W1", "W2", "W3", "W4"],
        "dates": 786,
        "planned_units": 3144,
        "candidate_rows_upper_bound": 152620,
        "horizons": [5, 10, 20, 40],
        "checkpoint_contract": "atomic base state followed by COMPLETE marker with semantic hash",
        "durable_worker": True,
        "resume_contract": True,
        "no_economics_executed": True,
        "phase_b_accessed": False,
        "holdout_exposed": False,
    }
    authority_file = OUT / "r014_authority_inventory_v100.json"
    spec_file = OUT / "r014_forecast_to_option_monetization_attribution_specification_v100.json"
    contract_file = OUT / "r014_frozen_diagnostic_contracts_v100.json"
    manifest_file = OUT / "r014_execution_manifest_design_v100.json"
    for path, data in ((authority_file, {"decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_AUTHORITY_INVENTORY", "fields": authority, "unsupported_fields": unsupported}), (spec_file, specification), (contract_file, contracts), (manifest_file, manifest)):
        atomic(path, data)
    result = {
        "decision": "R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_V100_DESIGNED",
        "next_gate": "EXECUTE_R014_FORECAST_TO_OPTION_MONETIZATION_ATTRIBUTION_CANARY_V100",
        "blocker_count": 0,
        "prior_findings": {"r011": "RELATIVE_IMPROVEMENT_BUT_NEGATIVE_ABSOLUTE_ECONOMICS", "r012": "NO_POSITIVE_ABSOLUTE_BUCKETS / INSUFFICIENT_VALID_EVIDENCE", "r013": "NO_SUPPORTED_POSITIVE_STRUCTURAL_COHORTS / INSUFFICIENT_VALID_EVIDENCE"},
        "r013_supported_descriptor_cohorts": 39,
        "r013_supported_structure_horizon_combinations": 136,
        "r013_sparse_all_three_positive_combinations": ["put:1 x horizon 40", "long_put x horizon 40"],
        "r013_sparse_candidate_count_each": 4,
        "authority_inventory": {"artifact": str(authority_file), "sha256": sha(authority_file)},
        "specification": {"artifact": str(spec_file), "sha256": sha(spec_file)},
        "diagnostic_contracts": {"artifact": str(contract_file), "sha256": sha(contract_file)},
        "execution_manifest_design": {"artifact": str(manifest_file), "sha256": sha(manifest_file)},
        "estimated_units": 3144,
        "checkpoint_grain": "system x decision_date",
        "safety": {"economics_executed": False, "new_model_fit": False, "phase_b_accessed": False, "holdout_exposed": False, "production_logic_changed": False, "forecast_changed": False, "opportunity_changed": False, "construction_changed": False, "ranking_changed": False, "admission_changed": False, "exit_changed": False, "orders": False},
    }
    result_file = OUT / "r014_forecast_to_option_monetization_attribution_design_result_v100.json"
    atomic(result_file, result)
    result["result_artifact"] = str(result_file)
    atomic(result_file, result)
    print(json.dumps({"decision": result["decision"], "blocker_count": 0, "planned_units": 3144, "result": str(result_file), "result_sha256": sha(result_file), "unsupported_fields": len(unsupported), "next_gate": result["next_gate"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
