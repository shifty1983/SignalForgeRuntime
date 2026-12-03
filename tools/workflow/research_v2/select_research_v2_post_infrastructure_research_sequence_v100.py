from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/432_select_research_v2_post_infrastructure_research_sequence_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
WAVE3 = ROOT / "artifacts/current_run/431_execute_research_v2_wave3_provenance_completeness_full_propagation_v100/result_v100.json"
WAVE2 = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/result_v100.json"
ROADMAP = ROOT / "artifacts/current_run/409_close_r011_r019b_discovery_stream_and_design_research_v2_roadmap_v100/result_v100.json"
FORECAST = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/forecast.jsonl"
TEMPORAL_FOLD_SHA = "8bae4c7f90ae040213674890d35aa217535fba64ae5ac8475663810ecdf4e875"


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> None:
    wave3 = json.loads(WAVE3.read_text(encoding="utf-8"))
    wave2 = json.loads(WAVE2.read_text(encoding="utf-8"))
    roadmap = json.loads(ROADMAP.read_text(encoding="utf-8"))
    horizons = set()
    symbols = set()
    with FORECAST.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            horizons.add(int(row["horizon_days"]))
            symbols.add(str(row["symbol"]))
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    sequence = ["V2-B_FORECAST_SKILL", "V2-C_CONDITIONAL_MONETIZATION", "V2-D_PROSPECTIVE_DECISION_QUALITY", "V2-E_POST_ENTRY_STATE"]
    selection = {
        "artifact_type": "research_v2_post_infrastructure_research_sequence_selection",
        "schema_version": "1.0.0",
        "decision": "RESEARCH_V2_POST_INFRASTRUCTURE_SEQUENCE_SELECTED",
        "blocker_count": 0,
        "selected_first_study": "V2_B_FORECAST_SKILL",
        "selected_sequence": sequence,
        "infrastructure_closure": {"wave_0": "COMPLETE_ACCEPTED", "wave_1": "COMPLETE_ACCEPTED", "wave_2": "COMPLETE_ACCEPTED", "wave_3": "COMPLETE_ACCEPTED", "phase_b": "SEALED", "holdout": "UNEXPOSED"},
        "accepted_predecessors": {"roadmap": {"path": str(ROADMAP.resolve()), "sha256": hashlib.sha256(ROADMAP.read_bytes()).hexdigest(), "decision": roadmap["decision"]}, "wave_2": wave2["decision"], "wave_3": wave3["decision"]},
        "dependency_graph": {
            "V2-C_depends_on_V2-B": {"value": True, "reason": "Conditional monetization must consume frozen Forecast correctness/magnitude states to separate Forecast failure from option-response failure."},
            "V2-D_depends_on_V2-B": {"value": True, "reason": "Prospective decision quality must preserve Forecast states and horizon support when evaluating candidate choices."},
            "V2-D_depends_on_V2-C": {"value": False, "reason": "Decision quality can be evaluated from pre-freeze inputs and accepted outcomes without using monetization findings; it is sequenced later because current timing readiness is partial."},
            "V2-E_depends_on_V2-C": {"value": False, "reason": "Post-entry maintenance requires position-state and post-entry observation authority, not conditional monetization conclusions."},
            "V2-E_depends_on_V2-D": {"value": False, "reason": "Post-entry state authority is a separate evidence prerequisite from prospective candidate-quality findings."},
        },
        "readiness": {
            "V2-B": {"status": "PROVENANCE_READY", "can_start": True, "timing_ready": True, "identity_ready": True, "predictor_eligibility_ready": True, "phase_b_needed": False, "holdout_needed": False, "outcome_authority_needed": "accepted outcome targets only; no holdout economics", "future_aware_fields_needed": 0, "remaining": []},
            "V2-C": {"status": "PROVENANCE_READY_BUT_LOGICALLY_PREMATURE_BEFORE_V2_B", "technically_ready": True, "can_start": False, "reason": "Without a frozen Forecast skill state, monetization results confound forecast failure with option monetization failure.", "remaining": []},
            "V2-D": {"status": "PROVENANCE_PARTIALLY_READY", "can_start": False, "blockers": [{"class": "TIMING_GAP", "evidence": "State date-only timing authority"}, {"class": "TIMING_GAP", "evidence": "Surface quote_date-only timing authority"}], "repair_vs_future": "IMPLEMENTATION_REPAIRABLE_NOW for newly instrumented prospective timing; historical exact timing requires future observations and must not be fabricated."},
            "V2-E": {"status": "PROVENANCE_BLOCKED", "can_start": False, "blockers": [{"class": "PERSISTENCE_GAP", "evidence": "exact executable post-entry observation sequence"}, {"class": "TIMING_GAP", "evidence": "separate post-entry decision cutoff and availability"}, {"class": "LINEAGE_GAP", "evidence": "position-state lineage"}, {"class": "IDENTITY_GAP", "evidence": "maintenance/defense decision identity"}], "repair_vs_future": "requires prospective post-entry observations after instrumentation; no historical reconstruction."},
        },
        "v2_b_contract": {
            "research_question": "What does the accepted Forecast predict well, at which horizons, in which regimes, and with what temporal stability?",
            "population": {"authority": "accepted Forecast evidence", "native_grain": "symbol + decision_date + horizon_days", "current_control": "AMLP|2026-08-27|horizon_5", "current_control_rows": len(symbols) * len(horizons), "current_control_symbols": len(symbols), "accepted_horizons": sorted(horizons), "pool_horizons_by_default": False},
            "predictors": ["provenance-complete pre-decision State fields", "accepted Forecast output fields", "Forecast confidence/magnitude fields where provenance-complete", "eligible regime/group descriptors available at or before DecisionFreeze"],
            "targets": ["directional correctness", "horizon-specific realized underlying movement", "magnitude error", "favorable-move occurrence", "regime-conditional realized movement"],
            "prohibited_fields": ["Construction outputs", "candidate geometry", "post-freeze Surface", "valuation", "Pareto", "execution", "risk", "realized option outcome as predictor", "MFE", "MAE", "future path", "P&L", "RoR"],
            "temporal_validation": {"authority": "accepted chronological fold artifact", "fold_sha256": TEMPORAL_FOLD_SHA, "random_split": False, "training_validation_order": "chronological only", "purge_embargo": "preserve accepted fold artifact rules", "minimum_support": "report support; suppress interpretation for horizon/group cells below 30 observations per fold", "contradictory_fold": "retain and classify as unstable; do not average away", "unavailable_fold": "report unavailable; do not impute"},
            "baselines": ["unconditional direction/base rate", "zero-change forecast", "simple historical/base-rate forecast where accepted authority supports it", "regime-conditioned base rate where pre-decision regime is available"],
            "metrics": {"directional": ["accuracy", "balanced_accuracy_when_warranted", "Brier_when_probabilities_available", "calibration_when_probabilities_available"], "magnitude": ["MAE", "RMSE", "signed_error", "rank_correlation_when_justified"], "horizon_regime": ["support", "effect_size", "fold_consistency"]},
            "grouping_dimensions": ["horizon", "State regime", "volatility regime when pre-decision eligible", "underlying group", "Forecast confidence/magnitude bands", "decision year/quarter/fold"],
            "interpretation_states": ["STABLE_SKILL", "HORIZON_SPECIFIC_SKILL", "REGIME_SPECIFIC_SKILL", "PARTIAL_UNSTABLE_SKILL", "NO_STABLE_SKILL", "INSUFFICIENT_VALID_EVIDENCE"],
            "stop_rules": {"no_stable_skill": "Do not interpret V2-C as monetization of a proven predictive signal; V2-C may remain descriptive with explicit caveat.", "stable_or_horizon_skill": "Freeze supported horizons/states before V2-C.", "insufficient_evidence": "Do not optimize or select a Forecast variant; return the exact support gap."},
            "model_fitting_in_this_gate": False,
        },
        "v2_c_downstream_contract": {"must_consume_from_v2_b": ["frozen result interpretation", "supported horizons", "supported Forecast states", "temporal support", "prespecified correctness/magnitude definitions"], "may_not_redetermine_forecast_success": True},
        "parallel_execution": False,
        "phase_a_only": True,
        "research_authority_boundary": {"provenance_complete_fields": 160, "historically_irrecoverable_fields": 26, "irrecoverable_predictors_allowed": False},
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "provenance_mutations": 0, "timing_contract_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "network_external_data": 0, "phase_b": 0, "holdout": False, "model_fitting": False, "feature_selection": False, "threshold_optimization": False},
        "next_gate": "DESIGN_RESEARCH_V2_B_FORECAST_SKILL_CANARY_V100",
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    selection_path = OUT / "research_v2_post_infrastructure_research_sequence_selection_v100.json"
    write_json(selection_path, selection)
    result = {"decision": selection["decision"], "blocker_count": 0, "is_ready": True, "selected_first_study": selection["selected_first_study"], "selected_sequence": sequence, "current_control_rows": len(symbols) * len(horizons), "horizons": sorted(horizons), "v2_b_readiness": "PROVENANCE_READY", "v2_c_readiness": "PROVENANCE_READY_BUT_LOGICALLY_PREMATURE_BEFORE_V2_B", "v2_d_readiness": "PROVENANCE_PARTIALLY_READY", "v2_e_readiness": "PROVENANCE_BLOCKED", "phase_b": 0, "holdout": False, "model_fitting": False, "selection_path": str(selection_path.resolve()), "selection_sha256": hashlib.sha256(selection_path.read_bytes()).hexdigest(), "next_gate": selection["next_gate"], "updated_utc": now}
    result_path = OUT / "result_v100.json"
    write_json(result_path, result)
    compact = json.dumps({"decision": result["decision"], "blocker_count": 0, "selected_first_study": result["selected_first_study"], "selected_sequence": sequence, "phase_b": 0, "holdout": False, "model_fitting": False, "selection_path": str(selection_path.resolve()), "selection_sha256": result["selection_sha256"], "next_gate": result["next_gate"]}, indent=2) + "\n"
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(compact, encoding="utf-8")
    (TERM / "errors.txt").write_text("", encoding="utf-8")
    (TERM / "run_console.txt").write_text(compact, encoding="utf-8")
    print(compact, end="")


if __name__ == "__main__":
    main()
