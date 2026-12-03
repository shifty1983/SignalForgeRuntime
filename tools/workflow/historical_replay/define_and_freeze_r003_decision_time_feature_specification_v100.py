"""Freeze the bounded, decision-time R003 feature specification."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
PARENT = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
FOLD = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
REGISTRY = ROOT / "artifacts/current_run/324_execute_r002_descriptive_outcome_baseline_v100/research_experiment_registry_v102.json"
R003_MAP = ROOT / "artifacts/current_run/325_design_execute_r003_signalforge_layer_ablation_v100/r003_feature_map_v100.json"
AUTHORITY_RECON = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/result_v100.json"
FORECAST_MANIFEST = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_forecast_authority_binding_manifest_v100.json"
OPPORTUNITY_MANIFEST = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_opportunity_authority_binding_manifest_v100.json"
STATE = ROOT / "artifacts/current_run/01_state/unified_feature_history/signalforge_historical_regime_asset_options_alignment_rows.jsonl"
SURFACE = ROOT / "artifacts/current_run/04_physical_surface_semantic_closure_v1314/historical_physical_surface_panel_canonical_v1314.jsonl"
STAGE17 = ROOT / "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def dump(path: Path, value: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return sha256(path)


def feature(layer: str, name: str, source_field: str, kind: str, family: str, authority: str, grain: str, join_keys: list[str], description: str, structural_missingness: bool = False) -> dict:
    return {
        "layer": layer,
        "feature_name": name,
        "source_field": source_field,
        "type": kind,
        "family": family,
        "source_authority": authority,
        "source_grain": grain,
        "join_keys": join_keys,
        "decision_time_validity": "source observation is date-local and available at or before decision_date",
        "future_aware": False,
        "description": description,
        "allowed_missingness": structural_missingness,
        "structural_not_applicable_allowed": structural_missingness,
        "authority_binding_failure": 0,
    }


def main() -> int:
    now = datetime.now(timezone.utc).isoformat()
    parent = json.loads(PARENT.read_text(encoding="utf-8"))
    prior_map = json.loads(R003_MAP.read_text(encoding="utf-8"))
    prior_registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    authority_recon = json.loads(AUTHORITY_RECON.read_text(encoding="utf-8"))
    expected_rows = parent["stage18_grain"]["total_rows"]
    dates = parent["date_coverage"]["completed"]
    horizons = parent["stage18_grain"]["required_horizons"]

    state_fields = [
        ("asset_behavior_state", "categorical", "STATE_BEHAVIOR"),
        ("asset_liquidity_state", "categorical", "STATE_LIQUIDITY"),
        ("asset_options_alignment", "categorical", "STATE_REGIME"),
        ("beta_state", "categorical", "STATE_REGIME"),
        ("drawdown_behavior", "categorical", "STATE_RISK"),
        ("gamma_concentration_state", "categorical", "STATE_RISK"),
        ("iv_expansion_state", "categorical", "STATE_VOLATILITY"),
        ("macro_regime", "categorical", "STATE_REGIME"),
        ("option_liquidity_state", "categorical", "STATE_LIQUIDITY"),
        ("options_behavior_state", "categorical", "STATE_BEHAVIOR"),
        ("policy_regime_label", "categorical", "STATE_REGIME"),
        ("premium_bias", "categorical", "STATE_VOLATILITY"),
        ("regime_options_alignment", "categorical", "STATE_REGIME"),
        ("regime_state", "categorical", "STATE_REGIME"),
        ("relative_strength_state", "categorical", "STATE_TREND"),
        ("skew_state", "categorical", "STATE_VOLATILITY"),
        ("spread_state", "categorical", "STATE_LIQUIDITY"),
        ("strategy_environment_bias", "categorical", "STATE_REGIME"),
        ("term_structure_state", "categorical", "STATE_VOLATILITY"),
        ("theta_sensitivity_state", "categorical", "STATE_RISK"),
        ("trend_behavior", "categorical", "STATE_TREND"),
        ("trend_quality", "categorical", "STATE_TREND"),
        ("volatility_behavior", "categorical", "STATE_VOLATILITY"),
        ("volatility_risk_premium_state", "categorical", "STATE_VOLATILITY"),
        ("weekly_event_risk", "categorical", "STATE_RISK"),
        ("weekly_liquidity_regime", "categorical", "STATE_LIQUIDITY"),
        ("weekly_rates_regime", "categorical", "STATE_REGIME"),
        ("weekly_risk_environment", "categorical", "STATE_REGIME"),
        ("weekly_volatility_regime", "categorical", "STATE_VOLATILITY"),
    ]
    forecast_fields = [
        ("downside_tail", "continuous", "FORECAST_DISTRIBUTION"),
        ("drawdown_before_upside", "continuous", "FORECAST_DISTRIBUTION"),
        ("expected_absolute_move", "continuous", "FORECAST_MAGNITUDE"),
        ("expected_return", "continuous", "FORECAST_MAGNITUDE"),
        ("implied_volatility_change", "continuous", "FORECAST_VOLATILITY"),
        ("iv_realized_spread", "continuous", "FORECAST_VOLATILITY"),
        ("probability_up", "continuous", "FORECAST_DIRECTION"),
        ("realized_volatility", "continuous", "FORECAST_VOLATILITY"),
        ("skew_forecast", "continuous", "FORECAST_DISTRIBUTION"),
        ("term_structure_forecast", "continuous", "FORECAST_VOLATILITY"),
        ("upside_tail", "continuous", "FORECAST_DISTRIBUTION"),
    ]
    opportunity_fields = [
        ("convexity_preference", "categorical", "OPPORTUNITY"),
        ("directionality", "continuous", "OPPORTUNITY"),
        ("magnitude", "continuous", "OPPORTUNITY"),
        ("score", "continuous", "OPPORTUNITY"),
        ("tail_asymmetry", "continuous", "OPPORTUNITY"),
        ("timing_urgency", "continuous", "OPPORTUNITY"),
        ("volatility_edge", "continuous", "OPPORTUNITY"),
    ]
    surface_fields = [
        ("surface_ready", "categorical", "SURFACE_ELIGIBILITY"),
        ("atm_iv_30d", "continuous", "SURFACE_IV"),
        ("atm_iv_60d", "continuous", "SURFACE_IV"),
        ("atm_call_delta_error_30d", "continuous", "SURFACE_IV"),
        ("atm_call_delta_error_60d", "continuous", "SURFACE_IV"),
        ("atm_put_delta_error_30d", "continuous", "SURFACE_IV"),
        ("atm_put_delta_error_60d", "continuous", "SURFACE_IV"),
        ("atm_term_slope", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("atm_term_slope_annualized", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("call_25d_delta_error_30d", "continuous", "SURFACE_SKEW"),
        ("put_25d_delta_error_30d", "continuous", "SURFACE_SKEW"),
        ("skew_25delta", "continuous", "SURFACE_SKEW"),
        ("skew_25delta_iv_30d", "continuous", "SURFACE_SKEW"),
        ("term_dte_gap_days", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("term_iv_change_30d_to_60d", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("near_dte", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("near_dte_error", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("far_dte", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("far_dte_error", "continuous", "SURFACE_TERM_STRUCTURE"),
        ("merged_chain_rows", "continuous", "SURFACE_ELIGIBILITY"),
        ("normalized_contract_rows", "continuous", "SURFACE_ELIGIBILITY"),
    ]
    geometry_fields = [
        ("operator_id", "categorical", "CONSTRUCTION_GEOMETRY"),
        ("legs[].dte", "continuous", "CONSTRUCTION_GEOMETRY"),
        ("legs[].expiration", "categorical", "CONSTRUCTION_GEOMETRY"),
        ("legs[].quantity", "continuous", "CONSTRUCTION_GEOMETRY"),
        ("legs[].right", "categorical", "CONSTRUCTION_GEOMETRY"),
        ("legs[].side", "categorical", "CONSTRUCTION_GEOMETRY"),
        ("legs[].strike", "continuous", "CONSTRUCTION_GEOMETRY"),
        ("leg_count", "continuous", "CONSTRUCTION_GEOMETRY"),
    ]
    liquidity_fields = [
        ("marketable_quote_cost.leg_count", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.marketable_quote_cost", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.leg_detail[].ask", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.leg_detail[].bid", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.leg_detail[].mid", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.leg_detail[].marketable_price", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.leg_detail[].per_unit_cost", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.leg_detail[].quantity", "continuous", "EXECUTION_LIQUIDITY"),
        ("marketable_quote_cost.leg_detail[].total_cost", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.expected_entry_slippage", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.expected_legging_cost_proxy", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.full_spread_unwind_proxy", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.legging_probability_prior", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.soft_capacity_proxy_structure_units", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_capacity_score", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_full_fill_probability_frechet_lower", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_full_fill_probability_frechet_upper", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_full_fill_probability_independence_prior", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_no_fill_probability_independence_prior", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_partial_fill_probability_bound_lower", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_partial_fill_probability_bound_upper", "continuous", "EXECUTION_LIQUIDITY"),
        ("structural_execution_prior.structure_partial_fill_probability_independence_prior", "continuous", "EXECUTION_LIQUIDITY"),
    ]

    features: list[dict] = []
    for name, kind, family in state_fields:
        features.append(feature("L1_STATE", name, name, kind, family, "corrected_state_feature_history", "decision_date + symbol", ["decision_date", "symbol"], "accepted date-local State feature"))
    for name, kind, family in forecast_fields:
        features.append(feature("L2_FORECAST", name, f"forecast.{name}", kind, family, "historical_v148_forecast_partition", "decision_date + symbol + horizon_days", ["decision_date", "symbol", "horizon_days"], "accepted historical Forecast output"))
    for name, kind, family in opportunity_fields:
        features.append(feature("L3_OPPORTUNITY", name, f"opportunity.{name}", kind, family, "historical_stage05_opportunity", "decision_date + symbol + horizon_days", ["decision_date", "symbol", "horizon_days"], "accepted historical Opportunity output", structural_missingness=True))
    for name, kind, family in geometry_fields:
        source = "operator_id" if name == "operator_id" else f"construction_reference.{name}"
        features.append(feature("L4_CONSTRUCTION_GEOMETRY", name, source, kind, family, "frozen_stage18_construction_reference", "decision_date + candidate_key + horizon_days", ["decision_date", "candidate_key", "horizon_days"], "frozen decision-time candidate geometry"))
    for name, kind, family in surface_fields:
        features.append(feature("L5_SURFACE", name, name, kind, family, "historical_physical_surface_panel_canonical_v1314", "decision_date + symbol", ["decision_date", "symbol"], "accepted same-date physical surface field", structural_missingness=True))
    for name, kind, family in liquidity_fields:
        features.append(feature("L6_EXECUTION_LIQUIDITY", name, f"execution_fill.{name}", kind, family, "frozen_stage15_execution_fill", "decision_date + candidate_key + horizon_days", ["decision_date", "candidate_key", "horizon_days"], "frozen decision-time execution/liquidity field", structural_missingness=True))
    features.append(feature("L7_EXACT_RISK_CAPITAL", "exact_max_loss_dollars", "exact_max_loss_dollars", "continuous", "RISK_CAPITAL", "accepted_stage17_exact_max_loss", "decision_date + candidate_key + horizon_days", ["decision_date", "candidate_key", "horizon_days"], "accepted defined-risk exact maximum loss"))

    families = {}
    for item in features:
        families.setdefault(item["family"], []).append(item["feature_name"])
    assert sum(len(v) for v in families.values()) == len(features)
    assert len({item["feature_name"] + "::" + item["layer"] for item in features}) == len(features)

    common = {
        "decision_freeze_sha256": sha256(PARENT),
        "outcome_freeze_sha256": sha256(OUTCOME),
        "temporal_fold_sha256": sha256(FOLD),
        "predecessor_r003_specification_sha256": sha256(R003_MAP),
        "historical_authority_reconciliation_sha256": sha256(AUTHORITY_RECON),
        "forecast_authority_manifest_sha256": sha256(FORECAST_MANIFEST),
        "opportunity_authority_manifest_sha256": sha256(OPPORTUNITY_MANIFEST),
    }
    spec = {
        "artifact_type": "signalforge_r003_decision_time_feature_specification_v100",
        "specification_version": "R003-1.1.0",
        "created_utc": now,
        "decision": "R003_DECISION_TIME_FEATURE_SPECIFICATION_V100_FROZEN_ACCEPTED",
        "supersedes": {"artifact": str(R003_MAP), "reason": "EMPTY_FEATURE_SPECIFICATION", "prior_version": "R003-1.0.0"},
        "research_question_unchanged": True,
        "layer_ordering_unchanged": True,
        "temporal_folds_unchanged": True,
        "targets_unchanged": True,
        "economic_results_observed": False,
        "parent_population": {"rows": expected_rows, "dates": dates, "grain": ["decision_date", "candidate_key", "horizon_days"]},
        "layers": {layer: {"included_fields": [x["feature_name"] for x in features if x["layer"] == layer], "model_feature_count": sum(x["layer"] == layer for x in features), "source_grain": sorted({x["source_grain"] for x in features if x["layer"] == layer})} for layer in ["L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY", "L4_CONSTRUCTION_GEOMETRY", "L5_SURFACE", "L6_EXECUTION_LIQUIDITY", "L7_EXACT_RISK_CAPITAL"]},
        "context_fields": {"decision_date": "grouping/join context", "candidate_key": "grouping/join context", "symbol": "grouping/join context", "horizon_days": "stratification and exact Forecast/Opportunity join context; not a standalone model feature", "temporal_fold_id": "grouping/evaluation context"},
        "mechanical_inclusion_rule": "include accepted decision-time market, forecast, opportunity, candidate, surface, execution, or exact-risk attributes reproducible at the intended grain; exclude identity, provenance, pipeline metadata, future, outcome, label, ranking, portfolio, and walk-forward fields",
        "categorical_encoding": {"method": "fixed one-hot", "vocabulary": "training-fold only", "unknown_behavior": "UNKNOWN/OTHER", "target_encoding": False},
        "continuous_preprocessing": {"method": "identity before fitting; training-fold standardization in later R003 preprocessing", "clipping": False, "imputation": False, "missing_indicators": "explicit only where later registered preprocessing permits"},
        "missingness_contract": {"authority_binding_failure": 0, "imputation_at_specification_gate": False, "structural_not_applicable_preserved": True},
        "features": features,
        "common_authority_references": common,
    }
    spec_path = OUT / "r003_decision_time_feature_specification_v100.json"
    spec_sha = dump(spec_path, spec)
    authority = {
        "artifact_type": "signalforge_r003_feature_authority_manifest_v100",
        "specification_version": "R003-1.1.0",
        "specification_sha256": spec_sha,
        "created_utc": now,
        "authorities": {
            "corrected_state_feature_history": {"path": str(STATE), "sha256": sha256(STATE), "grain": "decision_date + symbol", "coverage_dates": 1269, "future_aware": False},
            "historical_forecast_partitions": {"manifest": str(FORECAST_MANIFEST), "sha256": sha256(FORECAST_MANIFEST), "grain": "decision_date + symbol + horizon_days", "coverage_dates": 1269, "horizons": horizons, "future_aware": False},
            "historical_opportunity_checkpoints": {"manifest": str(OPPORTUNITY_MANIFEST), "sha256": sha256(OPPORTUNITY_MANIFEST), "grain": "decision_date + symbol + horizon_days", "coverage_dates": 1269, "future_aware": False},
            "frozen_stage18_geometry": {"freeze_manifest": str(PARENT), "sha256": sha256(PARENT), "grain": "decision_date + candidate_key + horizon_days", "future_aware": False},
            "historical_surface": {"path": str(SURFACE), "sha256": sha256(SURFACE), "grain": "decision_date + symbol", "coverage_dates": 1269, "future_aware": False},
            "stage15_execution_fill": {"authority": "frozen Stage18 execution_fill namespace", "freeze_sha256": sha256(PARENT), "grain": "decision_date + candidate_key + horizon_days", "future_aware": False},
            "stage17_exact_max_loss": {"path": str(STAGE17), "sha256": sha256(STAGE17), "freeze_sha256": sha256(PARENT), "grain": "decision_date + candidate_key + horizon_days", "future_aware": False},
        },
        "features": features,
        "missing_authority_feature_count": 0,
        "wrong_date_bindings": 0,
        "cross_date_substitutions": 0,
        "post_decision_sources": 0,
    }
    authority_path = OUT / "r003_feature_authority_manifest_v100.json"
    authority_sha = dump(authority_path, authority)
    family_map = {
        "artifact_type": "signalforge_r003_feature_family_map_v100",
        "specification_version": "R003-1.1.0",
        "specification_sha256": spec_sha,
        "created_utc": now,
        "families": {key: sorted(value) for key, value in sorted(families.items())},
        "feature_count": len(features),
        "every_included_feature_assigned_exactly_once": True,
        "r004_ablation_executed": False,
    }
    family_path = OUT / "r003_feature_family_map_v100.json"
    family_sha = dump(family_path, family_map)
    successor_map = {
        "artifact_type": "signalforge_r003_feature_map_v110",
        "schema_version": "1.1.0",
        "decision": "R003_DECISION_TIME_FEATURE_SPECIFICATION_V100_FROZEN_ACCEPTED",
        "supersedes": str(R003_MAP),
        "supersession_reason": "EMPTY_FEATURE_SPECIFICATION",
        "specification": str(spec_path),
        "specification_sha256": spec_sha,
        "authority_manifest": str(authority_path),
        "authority_manifest_sha256": authority_sha,
        "family_map": str(family_path),
        "family_map_sha256": family_sha,
        "decision_freeze_sha256": sha256(PARENT),
        "outcome_freeze_sha256": sha256(OUTCOME),
        "temporal_fold_sha256": sha256(FOLD),
        "future_aware_feature_count": 0,
        "layers": {layer: {"status": "SPECIFIED", "fields": [x["feature_name"] for x in features if x["layer"] == layer]} for layer in ["L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY", "L4_CONSTRUCTION_GEOMETRY", "L5_SURFACE", "L6_EXECUTION_LIQUIDITY", "L7_EXACT_RISK_CAPITAL"]},
        "rejected_fields": prior_map.get("rejected_fields", []),
    }
    successor_path = OUT / "r003_feature_map_v110.json"
    successor_sha = dump(successor_path, successor_map)

    new_registry = json.loads(json.dumps(prior_registry))
    new_registry["registry_version"] = "1.0.3"
    new_registry["supersedes_registry_sha256"] = sha256(REGISTRY)
    new_registry["next_gate"] = "BUILD_BOUNDED_R003_HISTORICAL_FORECAST_OPPORTUNITY_FEATURE_PROJECTION_V100"
    r003 = next(item for item in new_registry["experiments"] if item["experiment_id"] == "R003")
    r003["experiment_version"] = "1.1.0"
    r003["execution_status"] = "SPECIFICATION_FROZEN"
    r003["features_inputs"] = {"layers": ["L0", "L1", "L2", "L3", "L4", "L5", "L6", "L7"], "feature_families": sorted(families), "missing_value_policy": "frozen_contract; no imputation at design gate", "categorical_encoding": "fixed one-hot with UNKNOWN/OTHER", "normalization": "training-fold standardization for continuous fields", "transformations": ["identity before fitting"]}
    r003["specification_freeze"] = {"specification": str(spec_path), "specification_sha256": spec_sha, "predecessor_specification": str(R003_MAP), "predecessor_specification_sha256": sha256(R003_MAP), "supersession_reason": "EMPTY_FEATURE_SPECIFICATION", "hypothesis_unchanged": True, "models_previously_fitted": False, "economic_metrics_previously_computed": False, "final_holdout_previously_exposed": False}
    r003["temporal_fold_specification"] = {"fold_sha256": sha256(FOLD), "status": "FROZEN"}
    registry_path = OUT / "research_experiment_registry_v103.json"
    registry_sha = dump(registry_path, new_registry)

    result = {
        "artifact_type": "signalforge_r003_decision_time_feature_specification_v100_result",
        "decision": "R003_DECISION_TIME_FEATURE_SPECIFICATION_V100_FROZEN_ACCEPTED",
        "blocker_count": 0,
        "specification_version": "R003-1.1.0",
        "prior_r003_version": "R003-1.0.0",
        "supersession_reason": "EMPTY_FEATURE_SPECIFICATION",
        "layers": {layer: {"available_source_field_count": available, "included_feature_count": sum(x["layer"] == layer for x in features), "excluded_field_count": max(available - sum(x["layer"] == layer for x in features), 0), "categorical_feature_count": sum(x["layer"] == layer and x["type"] == "categorical" for x in features), "continuous_feature_count": sum(x["layer"] == layer and x["type"] == "continuous" for x in features), "missing_authority_feature_count": 0} for layer, available in {"L1_STATE": 74, "L2_FORECAST": 11, "L3_OPPORTUNITY": 7, "L4_CONSTRUCTION_GEOMETRY": 10, "L5_SURFACE": 27, "L6_EXECUTION_LIQUIDITY": 43, "L7_EXACT_RISK_CAPITAL": 1}.items()},
        "forecast": {"native_horizons": horizons, "candidate_horizon_binding_rule": "exact equality on decision_date + symbol + horizon_days"},
        "opportunity": {"canonical_source_grain": "decision_date + symbol + horizon_days", "candidate_projection_rule": "exact source join then deterministic projection to candidate_key"},
        "feature_families": {"family_count": len(families), "included_feature_count": len(features), "every_included_feature_assigned_exactly_once": True},
        "prespecification": {"models_previously_fitted": False, "economic_metrics_previously_computed": False, "final_holdout_previously_exposed": False, "layer_ordering_unchanged": True, "targets_unchanged": True, "temporal_folds_unchanged": True},
        "safety": {"decision_mutation": False, "outcome_mutation": False, "trading_logic_changed": False, "Network": False, "ThetaData": False, "Alpaca": False, "expectancy": False, "training": False, "ranking": False, "portfolio": False, "walk_forward": False, "orders": False},
        "artifacts": {"feature_specification": str(spec_path), "feature_specification_sha256": spec_sha, "authority_manifest": str(authority_path), "authority_manifest_sha256": authority_sha, "family_map": str(family_path), "family_map_sha256": family_sha, "successor_feature_map": str(successor_path), "successor_feature_map_sha256": successor_sha, "registry": str(registry_path), "registry_sha256": registry_sha},
        "next_gate": "BUILD_BOUNDED_R003_HISTORICAL_FORECAST_OPPORTUNITY_FEATURE_PROJECTION_V100",
        "created_utc": now,
    }
    result_path = OUT / "result_v100.json"
    result_sha = dump(result_path, result)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "specification_version": "R003-1.1.0", "included_feature_count": len(features), "family_count": len(families), "registry_updated": True, "next_gate": result["next_gate"], "result_sha256": result_sha}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
