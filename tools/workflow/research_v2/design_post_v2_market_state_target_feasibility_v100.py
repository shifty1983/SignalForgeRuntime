"""Design the bounded post-V2 market-state target feasibility study."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
P0_FROZEN = ROOT / "artifacts/current_run/450_reconcile_and_freeze_p0_post_v2_research_observability_v100/p0_post_v2_research_observability_frozen_v100.json"
TIMING_FROZEN = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100"
DESIGN = OUT / "post_v2_market_state_target_feasibility_design_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_V100_DESIGNED"
NEXT_GATE = "EXECUTE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CANARY_V100"

EXPECTED_ARCHITECTURE_SHA = "ae01c2512b4842220cf7f54ef37490ef7b518c17a43011a14e166bb30da53ed3"
EXPECTED_TIMING_SHA = "cbf61ee3aaa18dd25bfa45fd67c3dcc2ae8246059a77806fac97f7fc2b2def85"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ref(path: Path, expected: str | None = None) -> dict:
    actual = sha256(path)
    if expected is not None and actual != expected:
        raise RuntimeError(f"authority SHA mismatch: {path}")
    return {"path": str(path.resolve()), "sha256": actual}


HORIZONS = [5, 10, 20, 40, 60]
TARGET_GRAIN = ["decision_event_id", "symbol", "horizon_days", "target_id"]
TARGET_START = "underlying_observation_at_decision_freeze"
TARGET_END = "underlying_observation_at_horizon_endpoint"


def target_specs() -> list[dict]:
    common = {
        "target_grain": TARGET_GRAIN,
        "target_start_event": TARGET_START,
        "target_end_event": TARGET_END,
        "horizons": HORIZONS,
        "missing_data_behavior": "emit MISSING_TARGET_DATA; never interpolate, substitute another date, or silently drop",
        "corporate_action_handling": "use accepted underlying authority and its canonical adjustment semantics; no new adjustment or reconstruction",
        "producer": "accepted V2-B target materializer; prospective owner must persist the same atomic target contract",
        "producer_version": "V2-B target contract v100; prospective persistence extension required",
        "provenance": "decision_event_id, source authority reference, producer/version, formula/version, target start/end timestamps, semantic hash",
        "outcome_timing_role": "OUTCOME_ONLY",
        "predictor_eligibility": "false; target observations occur after DecisionFreeze",
        "identity": "target_id + decision_event_id + symbol + horizon_days",
    }

    def make(target_id: str, family: str, definition: str, source: str, sign: str, historical: str, prospective: str, cls: str, blocker: str | None, relevance: str, derivable: str = "FORMULA_AND_ACCEPTED_SOURCE_REQUIRED") -> dict:
        row = dict(common)
        row.update({
            "target_id": target_id,
            "target_family": family,
            "semantic_definition": definition,
            "underlying_source": source,
            "sign_convention": sign,
            "historical_availability": historical,
            "prospective_availability": prospective,
            "feasibility_class": cls,
            "exact_blocker": blocker,
            "deterministic_derivability": derivable,
            "option_economic_relevance": relevance,
        })
        return row

    return [
        make("UNDERLYING_DIRECTION", "direction", "sign((P_end / P_start) - 1); values are -1, 0, +1", "accepted underlying forward_return", "-1 down, 0 exactly unchanged, +1 up", "HISTORICALLY_PARTIAL", "PROSPECTIVE_PERSISTENCE_REQUIRED", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR", "historical target rows lack complete timing/coverage authority", "directional exposure and directional payoff reach"),
        make("UNDERLYING_RETURN_MAGNITUDE", "return_magnitude", "abs((P_end / P_start) - 1); continuous fractional movement, not optimized buckets", "accepted underlying forward_return or accepted underlying close path", "non-negative", "HISTORICALLY_PARTIAL", "PROSPECTIVE_PERSISTENCE_REQUIRED", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR", "historical target rows lack complete timing/coverage authority", "payoff reach and distance traveled"),
        make("UNDERLYING_REALIZED_VOLATILITY", "realized_volatility", "annualized standard deviation of prespecified log returns within the forward target interval; source frequency and estimator must be frozen before execution", "accepted underlying realized-volatility authority", "non-negative", "HISTORICALLY_PARTIAL", "PROSPECTIVE_PERSISTENCE_REQUIRED", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR", "historical frequency/estimator authority is not complete in the accepted matrix", "convexity and repricing sensitivity"),
        make("UNDERLYING_REALIZED_RANGE", "realized_range", "(max(high) - min(low)) / P_start over the forward target interval using accepted underlying path observations", "accepted underlying high/low path authority", "non-negative", "HISTORICALLY_PARTIAL", "PROSPECTIVE_PERSISTENCE_REQUIRED", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR", "historical path coverage and timing need bounded persistence", "path amplitude and barrier/convexity interaction"),
        make("UNDERLYING_FAVORABLE_EXCURSION", "favorable_excursion", "max over the forward path of sign-oriented favorable movement from P_start, with orientation defined by the target direction contract; no option MFE semantics", "accepted underlying path authority", "non-negative after orientation", "HISTORICALLY_WRONG_GRAIN", "PROSPECTIVE_PERSISTENCE_REQUIRED", "PROSPECTIVE_ONLY", "accepted historical field is wrong grain for an independent market target", "path opportunity before terminal settlement"),
        make("UNDERLYING_ADVERSE_EXCURSION", "adverse_excursion", "min over the forward path of sign-oriented adverse movement from P_start, with orientation defined by the target direction contract; no option MAE semantics", "accepted underlying forward_drawdown_before_upside authority", "non-positive after orientation", "HISTORICALLY_PARTIAL", "PROSPECTIVE_PERSISTENCE_REQUIRED", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR", "historical target rows lack complete timing/coverage authority", "path loss, drawdown, and convexity stress"),
        make("UNDERLYING_REALIZED_VARIANCE", "realized_variance", "square of the prespecified realized-volatility estimator over the same forward interval; not a separate observed proxy", "accepted underlying realized-volatility authority", "non-negative", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "PROSPECTIVE_PERSISTENCE_REQUIRED", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR", "variance-specific persistence and estimator metadata are required", "variance exposure and option convexity"),
        make("UNDERLYING_PATH_ASYMMETRY", "asymmetry", "forward upside excursion minus absolute forward downside excursion, both measured from the same P_start and interval", "accepted underlying forward_drawdown_before_upside plus accepted underlying path authority", "signed; positive means upside dominates", "HISTORICALLY_PARTIAL", "PROSPECTIVE_PERSISTENCE_REQUIRED", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR", "historical path components lack complete timing/coverage authority", "skewed path response and asymmetric option payoff interaction"),
        make("FORWARD_VOLATILITY_CHANGE", "volatility_expansion_contraction", "future volatility-state change under a separately frozen underlying volatility definition; no future option IV substitution", "no currently accepted safe underlying target source; existing IV-change field is not sufficient", "signed; positive expansion, negative contraction", "HISTORICALLY_PARTIAL", "PROSPECTIVE_NEW_TARGET_PRODUCER_REQUIRED", "PROSPECTIVE_ONLY", "the accepted source is forward implied-volatility change and does not establish an authorized underlying target", "volatility repricing and convexity"),
        make("UNDERLYING_TREND_PERSISTENCE", "trend_persistence", "prespecified continuation state over the forward interval; exact lookback, threshold, and state transition contract must be frozen before production", "none in accepted target authority", "categorical state defined by future path contract", "HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_NEW_TARGET_PRODUCER_REQUIRED", "PROSPECTIVE_ONLY", "no accepted historical producer or prespecified lookback contract", "continuation and path persistence"),
        make("UNDERLYING_REVERSAL_STATE", "reversal_state", "prespecified reversal state requiring an explicit future-path turning-point contract; no subjective chart pattern", "none in accepted target authority", "categorical state defined by future path contract", "HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_NEW_TARGET_PRODUCER_REQUIRED", "PROSPECTIVE_ONLY", "no accepted historical producer or prespecified turning-point contract", "path reversal and timing-sensitive payoff response"),
        make("UNDERLYING_REGIME_TRANSITION", "regime_transition", "future transition between two prespecified underlying market-state definitions, with state definitions and transition interval frozen before execution", "accepted forward implied-volatility-change field is insufficient for a complete underlying regime authority", "categorical transition/no-transition", "HISTORICALLY_PARTIAL", "PROSPECTIVE_NEW_TARGET_PRODUCER_REQUIRED", "PROSPECTIVE_ONLY", "regime state authority and non-circular producer are not complete", "state-dependent repricing and path behavior"),
    ]


def main() -> int:
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    timing = json.loads(TIMING_FROZEN.read_text(encoding="utf-8"))
    if sha256(ARCHITECTURE) != EXPECTED_ARCHITECTURE_SHA or sha256(TIMING_FROZEN) != EXPECTED_TIMING_SHA:
        raise RuntimeError("accepted architecture or timing authority SHA mismatch")
    if architecture.get("decision") != "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED":
        raise RuntimeError("architecture predecessor is not frozen accepted")
    if timing.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED":
        raise RuntimeError("timing predecessor is not frozen accepted")
    if matrix.get("decision") != "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT":
        raise RuntimeError("data-gap matrix predecessor mismatch")

    targets = target_specs()
    feasible = [x["target_id"] for x in targets if x["feasibility_class"] in {"FEASIBLE_FOR_PHASE_A_RESEARCH", "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR"}]
    design = {
        "artifact_type": "signalforge_post_v2_market_state_target_feasibility_design_v100",
        "decision": DECISION,
        "scope": "LAYER_A_FEASIBILITY_ONLY",
        "objective": "identify market-state targets that are physically, temporally, and semantically suitable for later predictive research; do not evaluate skill",
        "authoritative_predecessors": {
            "architecture": ref(ARCHITECTURE, EXPECTED_ARCHITECTURE_SHA),
            "data_gap_matrix": ref(MATRIX),
            "p0_observability": ref(P0_FROZEN),
            "layer_a_timing": ref(TIMING_FROZEN, EXPECTED_TIMING_SHA),
        },
        "frozen_v2_lesson": "NO_STABLE_SKILL means the prior target/system did not establish stable skill; it does not prove direction impossible",
        "target_inventory": targets,
        "target_set_policy": "complete authorized matrix set only; no speculative gap or cross-sectional target added; no target ranking",
        "horizon_contract": {"supported_horizons": HORIZONS, "binding": "target identity includes horizon_days", "horizon_60": "retained because accepted V2-B target authority includes it; no optimization claim"},
        "target_identity_contract": {"canonical_grain": TARGET_GRAIN, "one_to_many": "one DecisionEvent may have many target families and horizons", "candidate_key_in_target_identity": False, "duplicate_target_identity": 0, "wrong_date": 0, "wrong_horizon": 0, "ambiguous": 0},
        "timing_contract": {
            "predictor": "valid availability_timestamp <= applicable DecisionFreeze cutoff, valid timing_class, causal order, field role, and decision_event_id lineage",
            "target": "OUTCOME_ONLY observation after DecisionFreeze; target timestamps never enter predictor eligibility",
            "unknown_timing": "fail closed as ineligible or unclassified",
            "date_only_fallback": False,
            "forecast_as_of_substitution": False,
            "filesystem_mtime_substitution": False,
            "frozen_timing_authority_reused": True,
        },
        "feasibility_dimensions": ["semantic_clarity", "physical_authority", "historical_coverage", "prospective_computability", "target_timing_validity", "predictor_timing_compatibility", "provenance_completeness", "deterministic_reproducibility", "conceptual_option_economic_relevance", "independence_from_downstream_option_outcomes"],
        "phase_a_entry_contract": {"target_authority_complete": True, "predictor_timing_valid": True, "target_timing_valid": True, "identity_exact": True, "provenance_complete": True, "historical_population_materializable": True, "leakage_absent": True, "metrics_prespecified": True, "folds_prespecified": True, "phase_b_sealed": True},
        "temporal_evaluation_design": {"fold_count": 6, "ordering": "chronological train-before-validation; no future fold information in training", "same_unit_leakage": "group by decision_event_id and target identity; no shared decision event across train/validation", "unsupported_early_fold": "omit only when the target horizon cannot be physically complete; record omission and do not substitute", "execution": False},
        "metric_contracts": {"classification": ["log_loss", "Brier score", "ROC AUC", "PR AUC", "calibration"], "continuous": ["MAE", "robust absolute error", "rank correlation", "calibration", "quantile monotonicity"], "path_or_state": ["prespecified state confusion and transition metrics where applicable"], "calculated": False},
        "baseline_contracts": {"classification": ["unconditional prevalence"], "continuous": ["historical mean", "zero-change baseline"], "state_transition": ["naive persistence"], "calculated": False},
        "canary_design": {
            "purpose": "target materialization mechanics only",
            "population": "small accepted local sample with multiple symbols, multiple horizons, point targets, path targets, and no option candidate outcomes",
            "positive_controls": ["direction formula/source parity", "magnitude formula/source parity", "path/excursion formula/source parity", "volatility formula/source parity", "one-to-many target identity parity"],
            "negative_controls": ["future target as predictor", "wrong horizon", "wrong start/end", "wrong symbol", "missing source", "duplicate identity", "formula mismatch", "date leakage", "pre-endpoint observation", "post-cutoff predictor", "option outcome as target", "incomplete provenance", "ambiguous decision binding"],
            "deterministic_replay": True,
            "predictive_scoring": False,
            "phase_b": 0,
            "holdout": False,
        },
        "layer_b": {"structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "response_observation": "NOT_READY", "read": False},
        "p1_scope": {"in_scope_requirement_keys": ["target_family:direction", "target_family:return_magnitude", "target_family:realized_volatility", "target_family:volatility_expansion_contraction", "target_family:realized_range", "target_family:favorable_excursion", "target_family:adverse_excursion", "target_family:realized_variance", "target_family:asymmetry", "target_family:regime_transition"], "unrelated_requirements_touched": 0},
        "research_execution": False,
        "safety": {"production_mutations": 0, "economic_mutations": 0, "forecast_mutations": 0, "state_mutations": 0, "opportunity_mutations": 0, "construction_mutations": 0, "option_outcome_reads": 0, "counterfactual_response_reads": 0, "model_fitting": 0, "target_performance_scoring": 0, "feature_selection": 0, "threshold_optimization": 0, "historical_option_replay": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "feasible_set": feasible,
        "exit_state": "MULTIPLE_MARKET_STATE_TARGETS_FEASIBLE" if len(feasible) > 1 else "LIMITED_MARKET_STATE_TARGET_SET_FEASIBLE",
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {
        "artifact_type": "signalforge_post_v2_market_state_target_feasibility_result_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_artifact": str(DESIGN.resolve()),
        "design_sha256": sha256(DESIGN),
        "authoritative_architecture_sha256": sha256(ARCHITECTURE),
        "authoritative_matrix_sha256": sha256(MATRIX),
        "authoritative_p0_sha256": sha256(P0_FROZEN),
        "authoritative_timing_sha256": sha256(TIMING_FROZEN),
        "authorized_target_count": len(targets),
        "feasible_with_bounded_persistence_repair": len([x for x in targets if x["feasibility_class"] == "FEASIBLE_WITH_BOUNDED_PERSISTENCE_REPAIR"]),
        "prospective_only": len([x for x in targets if x["feasibility_class"] == "PROSPECTIVE_ONLY"]),
        "not_feasible_current_authority": len([x for x in targets if x["feasibility_class"] == "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY"]),
        "horizons": HORIZONS,
        "target_performance_scoring": 0,
        "model_fitting": 0,
        "layer_b_response_reads": 0,
        "phase_b": 0,
        "holdout": False,
        "production_mutations": 0,
        "economic_mutations": 0,
        "historical_replay": 0,
        "historical_reconstruction": 0,
        "external_data": False,
        "exit_state": design["exit_state"],
        "next_gate": NEXT_GATE,
        "updated_utc": design["updated_utc"],
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "design_artifact", "design_sha256", "authorized_target_count", "feasible_with_bounded_persistence_repair", "prospective_only", "horizons", "target_performance_scoring", "model_fitting", "layer_b_response_reads", "phase_b", "holdout", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
