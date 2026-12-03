"""Freeze the bounded, outcome-blind Research V2-B design contract."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/433_design_research_v2_b_forecast_skill_canary_v100"
DESIGN = OUT / "research_v2_b_forecast_skill_canary_design_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

SEQUENCE = ROOT / "artifacts/current_run/432_select_research_v2_post_infrastructure_research_sequence_v100/research_v2_post_infrastructure_research_sequence_selection_v100.json"
FORECAST_BINDING = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_forecast_authority_binding_manifest_v100.json"
FORECAST_BINDING_RESULT = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/result_v100.json"
PROJECTION = ROOT / "artifacts/current_run/330_build_bounded_r003_historical_forecast_opportunity_feature_projection_v100/result_v100.json"
TARGET_SUMMARY = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/forecast_history_summary.json"
TARGET = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
FOLD_SHA = "8bae4c7f90ae040213674890d35aa217535fba64ae5ac8475663810ecdf4e875"

EXPECTED_HORIZONS = [5, 10, 20, 40, 60]
FORECAST_FIELDS = [
    "downside_tail", "drawdown_before_upside", "expected_absolute_move",
    "expected_return", "implied_volatility_change", "iv_realized_spread",
    "probability_up", "realized_volatility", "skew_forecast",
    "term_structure_forecast", "upside_tail",
]
TARGET_FIELDS = [
    "forward_return", "forward_absolute_move", "forward_drawdown_before_upside",
    "forward_realized_volatility", "forward_implied_volatility_change",
    "forward_iv_realized_spread", "forward_skew", "forward_term_structure",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def ref(path: Path) -> dict:
    return {"path": str(path.resolve()), "sha256": sha256(path)}


def main() -> int:
    sequence = load(SEQUENCE)
    binding = load(FORECAST_BINDING)
    binding_result = load(FORECAST_BINDING_RESULT)
    projection = load(PROJECTION)
    target_summary = load(TARGET_SUMMARY)
    folds = load(FOLDS)

    blockers: list[str] = []
    if sequence.get("decision") != "RESEARCH_V2_POST_INFRASTRUCTURE_SEQUENCE_SELECTED":
        blockers.append("post-infrastructure sequence predecessor is not accepted")
    if binding_result.get("decision") != "R003_FORECAST_OPPORTUNITY_HISTORICAL_AUTHORITY_FOUND_RECONSTRUCTION_REQUIRED":
        blockers.append("accepted historical Forecast binding predecessor mismatch")
    if binding.get("covered_dates") != 1269 or binding.get("missing_dates"):
        blockers.append("Forecast authority does not cover the accepted 1,269-date range")
    if binding.get("duplicate_decision_symbol_horizon_keys") != 0:
        blockers.append("Forecast authority has duplicate decision/symbol/horizon identities")
    if binding.get("horizons") != EXPECTED_HORIZONS:
        blockers.append("Forecast horizon authority mismatch")
    if projection.get("integrity", {}).get("authority_binding_failures") != 0:
        blockers.append("historical Forecast projection authority failures")
    if sha256(FOLDS) != FOLD_SHA:
        blockers.append("temporal fold SHA mismatch")
    if target_summary.get("decision") != "FORECAST_HISTORY_READY":
        blockers.append("underlying target history is not accepted")
    if not TARGET.is_file():
        blockers.append("underlying target artifact is missing")

    fold_rows = []
    canary_dates = []
    for fold in folds["folds"]:
        fold_rows.append({
            "fold_id": fold["fold_id"],
            "train": [fold["train_start"], fold["train_end"]],
            "validation": [fold["validation_start"], fold["validation_end"]],
            "test": [fold["test_start"], fold["test_end"]],
            "purge": [fold["purge_start"], fold["purge_end"]],
            "embargo": [fold["embargo_start"], fold["embargo_end"]],
            "minimum_training_decision_dates": folds["minimum_training_decision_dates"],
        })
        canary_dates.extend([fold["validation_start"], fold["test_end"]])

    canary_symbols = ["AAXJ", "FXI", "QQQ", "SPY", "XSD"]
    canary_rows = len(sorted(set(canary_dates))) * len(canary_symbols) * len(EXPECTED_HORIZONS)
    result = {
        "artifact_type": "signalforge_research_v2_b_forecast_skill_canary_design_result_v100",
        "decision": "RESEARCH_V2_B_FORECAST_SKILL_CANARY_V100_DESIGNED" if not blockers else "RESEARCH_V2_B_FORECAST_SKILL_CANARY_DESIGN_BLOCKED",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "design_artifact": str(DESIGN.resolve()),
        "design_sha256": None,
        "model_fitting": False,
        "feature_selection": False,
        "threshold_optimization": False,
        "research_scoring_execution": False,
        "economic_replay": False,
        "future_path_reads": 0,
        "phase_b": 0,
        "holdout": False,
        "option_economic_reads": 0,
        "safety": {
            "economic_mutations": 0, "production_mutations": 0,
            "forecast_mutations": 0, "source_value_mutations": 0,
            "identity_mutations": 0, "grain_mutations": 0,
            "timing_contract_mutations": 0, "provenance_mutations": 0,
            "historical_reconstruction": 0, "external_network_data": 0,
            "phase_b": 0, "holdout": False,
        },
        "next_gate": "EXECUTE_RESEARCH_V2_B_FORECAST_SKILL_CANARY_V100" if not blockers else "RETURN_EXACT_RESEARCH_V2_B_FORECAST_SKILL_DESIGN_BLOCKERS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }

    design = {
        "artifact_type": "signalforge_research_v2_b_forecast_skill_canary_design_v100",
        "decision": result["decision"],
        "research_question": "Does the accepted SignalForge Forecast contain stable predictive information about future underlying movement?",
        "scope": {"forecast_quality_only": True, "forecast_skill_is_not_economic_value": True, "construction_or_option_monetization": False},
        "authoritative_predecessors": {
            "sequence": ref(SEQUENCE),
            "forecast_binding": ref(FORECAST_BINDING),
            "forecast_binding_result": ref(FORECAST_BINDING_RESULT),
            "projection_result": ref(PROJECTION),
            "temporal_folds": {"path": str(FOLDS.resolve()), "sha256": FOLD_SHA},
        },
        "forecast_authority": {
            "path": str((ROOT / "artifacts/current_run/330_build_bounded_r003_historical_forecast_opportunity_feature_projection_v100/forecast_projection").resolve()),
            "producer": "signalforge.engines.forecasting.calibrated_multi_target",
            "producer_version": "v148 native horizon ramp historical materialization",
            "binding_authority": "historical_v148_native_horizon_ramp_forecast_partition",
            "schema": {"identity": ["decision_date", "symbol", "horizon_days"], "value_fields": FORECAST_FIELDS, "provenance_fields": ["provenance", "regime"]},
            "physical_sha_authority": "per-date SHA-256 entries in historical_forecast_authority_binding_manifest_v100",
            "semantic_hash_authority": "accepted forecast binding manifest plus projection parity result",
            "native_grain": ["decision_date", "symbol", "horizon_days"],
            "decision_date_coverage": {"count": 1269, "first": "2021-08-03", "last": "2026-08-21"},
            "symbol_coverage": 193,
            "horizon_coverage": EXPECTED_HORIZONS,
            "forecast_value_fields": FORECAST_FIELDS,
            "confidence_probability_fields": ["probability_up"],
            "provenance_status": "COMPLETE_ACCEPTED",
            "source_rows": binding_result["forecast"]["covered_dates"] * 193 * 5,
            "projected_rows": projection["forecast_projected_rows"],
        },
        "target_authority": {
            "path": str(TARGET.resolve()),
            "summary_path": str(TARGET_SUMMARY.resolve()),
            "producer": "signalforge.engines.forecasting.history_from_daily_state",
            "schema": {"identity": ["feature_as_of", "symbol", "horizon_days", "target_end"], "target_fields": TARGET_FIELDS},
            "grain": ["decision_date", "symbol", "horizon_days"],
            "physical_sha256": sha256(TARGET),
            "semantic_hash": target_summary["output_sha256"],
            "price_field": "underlying daily close authority consumed by history materializer",
            "return_field": "forward_return",
            "target_date_semantics": "target_end is the first available symbol observation on or after the calendar horizon; target timestamp is end of target calendar day UTC",
            "horizon_binding": "exact decision_date + symbol + horizon_days; no candidate or option identity",
            "coverage_authority": target_summary["materialize_stats"]["coverage"],
            "provenance_status": "COMPLETE_ACCEPTED",
        },
        "population": {
            "choice": "A_EVERY_ACCEPTED_FORECAST_ROW",
            "authority": "accepted full-range historical Forecast binding manifest; Forecast was not restricted to later option eligibility",
            "decision_date_range": ["2021-08-03", "2026-08-21"],
            "symbols": 193,
            "horizons": EXPECTED_HORIZONS,
            "total_forecast_rows": binding_result["forecast"]["covered_dates"] * 193 * 5,
            "valid_target_rows": "computed by exact keyed join during canary/full Phase-A execution; no pre-execution filtering",
            "missing_target_rows": "reported, not imputed",
            "duplicate_identities": 0,
            "ambiguous_identities": 0,
            "provenance_incomplete_rows": 0,
            "option_eligibility_filter": False,
        },
        "target_families": {
            "directional_correctness": {"primary": True, "rule": "positive forecast predicts positive realized forward_return; negative predicts negative; neutral is forecast == 0; realized zero is a tie; ties are excluded from directional numerator but retained in support; missing target is ineligible"},
            "magnitude_error": {"primary": ["MAE", "signed_error"], "diagnostic": ["RMSE", "median_absolute_error", "rank_correlation_when_supported"], "prediction": "expected_return", "realized": "forward_return"},
            "favorable_move_occurrence": {"bands": ["0-0.5%", "0.5-1%", "1-2%", "2-4%", ">4%"], "rule": "absolute realized forward_return in forecast direction reaches the prespecified band; no band selection or threshold optimization"},
            "horizon_response": "all five horizons evaluated separately; horizons are never pooled by default",
        },
        "grouping": {
            "allowed": ["horizon_days", "provenance-complete State regime only", "timing-valid volatility regime only", "Forecast magnitude bands", "probability_up bands", "decision year", "decision quarter", "temporal fold", "symbol with equal-symbol diagnostics"],
            "surface": "excluded from V2-B primary analysis because Wave 2 Surface timing authority is insufficient",
            "excluded": ["Construction output", "candidate_key", "structure geometry", "valuation", "Pareto", "execution", "risk", "option response", "option P&L", "RoR", "MFE", "MAE", "terminal result", "future underlying path values"],
            "state_timing": "date-only or TIMING_AUTHORITY_INSUFFICIENT State fields are excluded from predictive/grouping interpretation",
        },
        "baselines": ["unconditional realized direction base rate", "zero-change prediction", "expanding historical direction/base-rate baseline using prior data only", "timing-valid regime-conditioned base rate"],
        "metrics": {
            "directional_primary": ["accuracy", "directional_lift_vs_baseline", "confusion_counts", "support"],
            "directional_diagnostic": ["balanced_accuracy_when_class_imbalance_warrants", "Brier_and_calibration_only_if_probability_authority_is_valid"],
            "magnitude_primary": ["MAE", "signed_error"],
            "magnitude_diagnostic": ["RMSE", "median_absolute_error", "rank_correlation_when_supported"],
            "stability": ["fold-level direction", "year where supported", "quarter where support is adequate", "horizon-level support and effect"],
            "symbol_dominance": ["per-symbol support", "per-symbol directional skill", "equal-symbol-weighted summary", "largest-symbol contribution"],
        },
        "folds": {"authority": ref(FOLDS), "folds": fold_rows, "random_split": False, "purge_embargo": "use frozen actual-label-overlap purge and 60-calendar-day embargo", "final_holdout": "protected and not accessed"},
        "minimum_support": {"per_horizon_group_fold_observations": 30, "training_decision_dates": folds["minimum_training_decision_dates"], "below_threshold": "INSUFFICIENT_SUPPORT; no interpretation or imputation"},
        "interpretation_states": {
            "STABLE_SKILL": "prespecified baseline improvement, support threshold met, consistent validation-fold direction, no single-period dependence, no leakage, and horizon behavior coherent",
            "HORIZON_SPECIFIC_SKILL": "stable criteria met for one or more horizons but not all horizons; freeze only supported horizons",
            "REGIME_SPECIFIC_SKILL": "stable criteria met only within a timing-valid prespecified regime with sufficient support and temporal consistency",
            "PARTIAL_UNSTABLE_SKILL": "pooled or aggregate improvement with contradictory folds or concentrated temporal evidence; portability not established",
            "NO_STABLE_SKILL": "no meaningful baseline improvement, inconsistent folds, unstable horizons without reproducible support, or concentration-only effect",
            "INSUFFICIENT_VALID_EVIDENCE": "target coverage, fold support, identity, provenance, timing eligibility, or horizon coverage is inadequate",
        },
        "canary": {
            "selection_rule": "outcome-blind: for each frozen fold select validation_start and test_end decision-date partitions; within each selected date choose lexicographically fixed symbols AAXJ, FXI, QQQ, SPY, XSD; retain all five horizons",
            "selected_dates": sorted(set(canary_dates)),
            "selected_symbols": canary_symbols,
            "row_count": canary_rows,
            "fold_count": 6,
            "horizons": EXPECTED_HORIZONS,
            "required_coverage": ["positive and negative forecast direction", "multiple forecast magnitude bands", "all horizons", "at least two folds", "exact target joins", "baseline/metric/support/interpretation machinery"],
            "no_final_conclusion": True,
        },
        "controls": {
            "positive": ["Forecast identity", "underlying target identity", "exact horizon", "exact symbol", "temporal fold", "timing-valid pre-decision grouping"],
            "negative": ["candidate-created predictor", "valuation predictor", "execution predictor", "outcome/MFE/MAE predictor", "future underlying value predictor", "provenance-incomplete field", "timing-ineligible field", "wrong-horizon target", "wrong-date target", "duplicate or ambiguous Forecast identity"],
            "expected": "all ten negative controls fail closed; no values are consumed",
        },
        "v2_c_handoff": {"artifact": "frozen V2-B result and handoff artifact", "must_contain": ["interpretation state", "supported/unsupported horizons", "directional definition", "magnitude definition", "favorable bands", "temporal support", "regime support", "Forecast authority SHA", "target authority SHA", "population identity", "fold definitions", "metrics", "baselines"], "join": ["decision_date", "symbol", "horizon_days"], "join_fuzzy": False, "join_outcome_based": False},
        "execution_plan": {"canary": "bounded study-mechanics validation", "full_phase_a": "all accepted Forecast rows with exact keyed underlying target join", "freeze": "accepted V2-B result and handoff; no holdout"},
        "resource_plan": {"execution_mode": "streaming/date-partitioned keyed evaluation", "redundant_join_materialization": False, "canary_rows": canary_rows, "full_phase_a_rows": binding_result["forecast"]["covered_dates"] * 193 * 5, "temporary_disk": "bounded metrics/checkpoint outputs only; no copied authority corpora"},
        "blocked_later_studies": {"V2-D": ["State date-only timing authority", "Surface quote_date-only timing authority"], "V2-E": ["post-entry observation", "post-entry cutoff", "position-state lineage", "maintenance decision identity"]},
        "safety": result["safety"],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result["design_sha256"] = sha256(DESIGN)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "design_artifact", "design_sha256", "model_fitting", "feature_selection", "threshold_optimization", "option_economic_reads", "phase_b", "holdout", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
