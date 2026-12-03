"""Design the post-V2 research architecture reset without executing research."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PREDECESSOR = ROOT / "artifacts/current_run/444_return_exact_research_v2_post_v2c_direction_gaps_only_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/445_design_post_v2_research_architecture_reset_v100"
DESIGN = OUT / "post_v2_research_architecture_reset_design_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100_DESIGNED"
NEXT_GATE = "EXECUTE_POST_V2_RESEARCH_ARCHITECTURE_RESET_CANARY_V100"
PREDECESSOR_SHA = "368f72eb1ef7b838eed2fc065225c1c8300df0884917cce757ce9ab31d610ade"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ref(path: Path, expected_sha: str | None = None) -> dict:
    actual = sha256(path)
    if expected_sha is not None and actual != expected_sha:
        raise RuntimeError(f"authority SHA mismatch: {path}")
    return {"path": str(path.resolve()), "sha256": actual}


def target_matrix() -> list[dict]:
    rows = [
        ("UNDERLYING_DIRECTION", "forward_return", "PARTIAL", "accepted V2-B target history; no predictor claim"),
        ("UNDERLYING_RETURN_MAGNITUDE", "forward_absolute_move", "PARTIAL", "accepted V2-B target history"),
        ("REALIZED_VOLATILITY", "forward_realized_volatility", "PARTIAL", "accepted V2-B target history"),
        ("VOLATILITY_EXPANSION_CONTRACTION", "forward_implied_volatility_change", "PARTIAL", "accepted target field; historical Surface timing remains limited"),
        ("RANGE_EXCURSION_MAGNITUDE", "forward_absolute_move", "PARTIAL", "accepted target history; excursion path granularity is not a new authority"),
        ("DRAWDOWN_UPSIDE_ASYMMETRY", "forward_drawdown_before_upside", "PARTIAL", "accepted V2-B target history"),
        ("REALIZED_VARIANCE", "forward_realized_volatility", "PARTIAL", "accepted volatility target proxy; variance is not separately authoritative"),
        ("VOLATILITY_REGIME_TRANSITION", "forward_implied_volatility_change", "PARTIAL", "accepted target field; no historical exact intraday timing claim"),
        ("TREND_PERSISTENCE", None, "NOT_SUPPORTED", "no distinct accepted target authority"),
        ("REVERSAL_STATE", None, "NOT_SUPPORTED", "no distinct accepted target authority"),
        ("GAP_BEHAVIOR", None, "NOT_SUPPORTED", "no distinct accepted target authority"),
        ("CROSS_SECTIONAL_RELATIVE_MOVEMENT", None, "NOT_SUPPORTED", "no accepted independent target authority in the frozen V2 scope"),
    ]
    result = []
    for family, field, status, note in rows:
        result.append({
            "target_family": family,
            "physical_source": "accepted V2-B underlying target history" if field else None,
            "grain": ["decision_date", "symbol", "horizon_days"] if field else None,
            "date_coverage": "accepted V2-B target authority coverage; exact target coverage is reported at execution" if field else "NOT_AVAILABLE",
            "symbol_coverage": 193 if field else 0,
            "horizon_coverage": [5, 10, 20, 40, 60] if field else [],
            "provenance_status": "COMPLETE_ACCEPTED" if field else "MISSING_AUTHORITY",
            "outcome_timing_semantics": "forward label after decision date; not predictor-eligible" if field else "NOT_AVAILABLE",
            "leakage_risk": "target is outcome-only and excluded from predictor eligibility" if field else "UNRESOLVED",
            "historical_computability": "SUPPORTED_AS_OUTCOME_LABEL" if field else "NOT_SUPPORTED",
            "prospective_computability": "SUPPORTED_AS_FUTURE_LABEL_IF_PRODUCER_PERSISTS_IT" if field else "NOT_SUPPORTED",
            "current_availability": "ACCEPTED_TARGET_AUTHORITY" if field else "NONE",
            "missing_authority": "none for the accepted label field; predictor timing remains separate" if field else note,
            "classification": status,
            "authority_field": field,
            "note": note,
        })
    return result


def layer_specs() -> list[dict]:
    return [
        {
            "layer_id": "A",
            "name": "MARKET_STATE_PREDICTABILITY",
            "question": "What market state, if any, can be predicted reliably before the decision cutoff?",
            "inputs": ["timing-valid pre-decision market-state predictors"],
            "outputs": ["frozen market-state target definitions and support/timing evidence"],
            "stop_rule": "Stop each target family when authority, timing, support, or temporal stability is insufficient; no target-performance ranking is used to design the next target.",
            "selector_authority": False,
        },
        {
            "layer_id": "B",
            "name": "COMPLETE_STRUCTURE_RESPONSE_OBSERVATION",
            "question": "How does the complete rule-compliant structure universe respond when observed independently of selection?",
            "inputs": ["Construction output before selection/Pareto", "exact quote/valuation/risk provenance"],
            "outputs": ["selected and unselected candidate records with exact disposition and counterfactual observation"],
            "stop_rule": "Stop if the complete pre-selection universe, exact identity, disposition lineage, or frozen observation contract cannot be persisted fail-closed.",
            "selector_authority": False,
        },
        {
            "layer_id": "C",
            "name": "CONDITIONAL_STRUCTURE_RESPONSE",
            "question": "Given a defined market state, which structure characteristics correspond to better or worse response?",
            "inputs": ["Layer A state evidence", "Layer B complete candidate population"],
            "outputs": ["separate response-capture, adverse-response, and terminal-response evidence"],
            "stop_rule": "Stop if conditional evidence is unstable, sparse, selection-dependent, timing-invalid, or cannot separate response from actual execution economics.",
            "selector_authority": False,
        },
        {
            "layer_id": "D",
            "name": "PROSPECTIVE_CANDIDATE_DECISION_QUALITY",
            "question": "Given information known before DecisionFreeze, can candidate choice be improved?",
            "inputs": ["stable timing-valid findings from Layers A-C"],
            "outputs": ["a prespecified candidate-choice hypothesis or an explicit no-selector result"],
            "stop_rule": "If no stable pre-decision findings emerge, persist PROSPECTIVE_SELECTION_RESEARCH_NOT_JUSTIFIED and do not build a selector.",
            "selector_authority": False,
        },
        {
            "layer_id": "E",
            "name": "POST_ENTRY_STATE_MANAGEMENT",
            "question": "What available-at-time post-entry state supports maintenance, defense, or exit decisions?",
            "inputs": ["actual position identity", "actual entry event", "post-entry cutoff", "observation sequence"],
            "outputs": ["post-entry observations and management decisions with separate identity"],
            "stop_rule": "Stop if actual entry identity, post-entry cutoff, available-at-time evidence, or maintenance/defense event identity is incomplete.",
            "selector_authority": False,
        },
    ]


def entity_specs() -> list[dict]:
    entities = [
        ("DecisionEvent", "decision_event_id", "one per prospective decision event"),
        ("MarketStateObservation", "market_state_observation_id", "many per DecisionEvent; one per state family/observation timestamp"),
        ("ForecastTargetObservation", "forecast_target_observation_id", "many per DecisionEvent; one per symbol/target family/horizon"),
        ("ConstructionRequest", "construction_request_id", "one per DecisionEvent and construction request"),
        ("CandidateStructure", "candidate_key plus structure_hash", "many per ConstructionRequest; exact structure identity required"),
        ("CandidateDisposition", "candidate_key plus disposition_event_id", "one or more per CandidateStructure as disposition advances"),
        ("SurfaceObservation", "surface_observation_id", "many per symbol/candidate observation event where physically available"),
        ("LiquidityObservation", "liquidity_observation_id", "many per quote/marketability observation event"),
        ("RiskObservation", "risk_observation_id", "one or more per CandidateStructure and risk calculation version"),
        ("CounterfactualStructureObservation", "candidate_key plus horizon_days plus observation_kind", "many per unselected CandidateStructure; no actual-fill claim"),
        ("ExecutionAttempt", "execution_attempt_id", "zero or many per selected CandidateStructure"),
        ("ExecutedTrade", "executed_trade_id", "zero or many per ExecutionAttempt; actual execution only"),
        ("PostEntryObservation", "post_entry_observation_id", "many per ExecutedTrade and observation cutoff"),
        ("ManagementDecision", "management_decision_id", "zero or many per actual position state"),
        ("OutcomeObservation", "outcome_observation_id", "one or more per observed candidate/path; immutable outcome class"),
    ]
    return [{"entity": n, "identity": i, "cardinality": c, "decision_event_join": "decision_event_id"} for n, i, c in entities]


def main() -> int:
    predecessor = json.loads(PREDECESSOR.read_text(encoding="utf-8"))
    if predecessor.get("decision") != "RESEARCH_V2_POST_V2C_DIRECTION_SELECTED" or predecessor.get("selected_direction") != "RESEARCH_ARCHITECTURE_RESET":
        raise RuntimeError("accepted architecture-reset predecessor mismatch")
    ref(PREDECESSOR, PREDECESSOR_SHA)

    provenance_fields = ["producer", "producer_version", "schema_version", "physical_source_reference", "physical_sha"]
    role_classes = ["PRE_DECISION_PREDICTOR_ELIGIBLE", "DECISION_OUTPUT", "ENTRY_TIME_INPUT", "POST_ENTRY_INPUT", "COUNTERFACTUAL_RESPONSE_ONLY", "ACTUAL_EXECUTION_ONLY", "OUTCOME_ONLY", "METADATA_ONLY"]
    design = {
        "artifact_type": "signalforge_post_v2_research_architecture_reset_design_v100",
        "decision": DECISION,
        "scope": "RESEARCH_ONLY",
        "objective": {
            "A": "WHAT_MARKET_STATE_IF_ANY_CAN_SIGNALFORGE_PREDICT_RELIABLY",
            "B": "HOW_THE_COMPLETE_RULE_COMPLIANT_OPTION_STRUCTURE_UNIVERSE_RESPONDS",
            "C": "HOW_A_PROSPECTIVE_DECISION_SYSTEM_CHOOSES_AMONG_CANDIDATES",
            "separation_required": True,
        },
        "authoritative_predecessor": ref(PREDECESSOR, PREDECESSOR_SHA),
        "closed_infrastructure": {
            "wave_0": "COMPLETE_ACCEPTED", "wave_1": "COMPLETE_ACCEPTED", "wave_2": "COMPLETE_ACCEPTED", "wave_3": "COMPLETE_ACCEPTED",
            "preserve": ["canonical identities", "decision_event_id", "decision freeze", "timing authority", "predictor eligibility", "provenance envelope", "provenance validator", "economic owners", "multiplier authority", "exact-risk authority", "accepted pipeline stage semantics"],
            "redesign_count": 0,
        },
        "closed_research": {"v2_b": "NO_STABLE_SKILL", "v2_c": "PARTIAL_UNSTABLE_MONETIZATION_SEPARATION", "research_state": "PARTIAL_STRUCTURE_RESPONSE_PHENOMENON_ONLY", "v2_d": "NOT_STARTED", "v2_e": "NOT_STARTED"},
        "lessons_preserved": ["directional Forecast is not assumed to be the correct target", "selected structures do not reveal general structure response", "selected-only history cannot answer the unselected counterfactual", "identity/timing/provenance/freeze/leakage controls remain foundational", "evidence must be persisted before selection removes alternatives"],
        "layers": layer_specs(),
        "target_feasibility_matrix": target_matrix(),
        "target_prioritization": {"performance_scoring": False, "criteria": ["economic relevance to option response", "physical data authority", "clean target definition", "temporal availability", "prospective evaluability", "independence from downstream option outcomes"]},
        "target_firewall": {"primary_market_state_target_may_not_be": ["option P&L", "option MFE", "option MAE", "selected strategy result", "execution result"]},
        "layer_b_contract": {
            "population": "COMPLETE_RULE_COMPLIANT_CONSTRUCTION_UNIVERSE_BEFORE_SELECTION_OR_PARETO",
            "selection_observability": "selected true/false for every candidate; rejected/dominated records retain exact reason, stage, and disposition",
            "minimum_candidate_fields": ["decision_event_id", "construction_request_id", "candidate_key", "system_id", "operator_id", "structure_hash", "symbol", "horizon", "exact_legs", "right", "strikes", "expirations", "quantities", "dte", "debit_credit_orientation", "candidate_eligibility_state", "rejection_disposition_state", "selection_state"],
            "selection_must_not_destroy_observability": True,
        },
        "counterfactual_response_contract": {
            "name": "PROSPECTIVE_COUNTERFACTUAL_STRUCTURE_RESPONSE_V100",
            "applies_to": "unselected structures observed under the frozen market-observation contract",
            "allowed_quantities": ["modeled_mark_response", "favorable_excursion", "adverse_excursion", "terminal_mark_response", "response_relative_to_exact_risk", "observation_completeness"],
            "actual_trade_claim": False,
            "frozen_dimensions": ["quote source", "observation times", "valuation semantics", "multiplier semantics", "missing-quote behavior", "horizon", "path requirements", "no-fill interpretation"],
            "outcome_classification": ["ACTUAL_EXECUTED_ECONOMICS", "COUNTERFACTUAL_STRUCTURE_RESPONSE"],
            "historical_replay_or_backfill": False,
        },
        "surface_persistence": {"study_started": False, "persist_prospectively": ["ATM IV", "skew", "term slope", "surface state", "scenario IV", "relative IV", "IV percentile/state", "exact observation timestamp", "availability timestamp", "provenance"], "historical_intraday_backfill": False},
        "liquidity_persistence": {"study_started": False, "persist_prospectively": ["bid", "ask", "midpoint", "spread", "spread percentage", "displayed size", "quote timestamp", "quote age", "marketability", "execution feasibility", "authoritative available depth"], "predictive_claim": False},
        "greeks_sensitivity": {"study_started": False, "persist_only_with_explicit_reproducible_authority": ["delta", "gamma", "theta", "vega", "rho where meaningful", "structure-level net Greeks", "leg-level Greeks", "scenario sensitivities"], "historical_fabrication": False},
        "structure_geometry": {"raw_physical_fields": ["exact legs", "rights", "strikes", "expirations", "quantities", "DTE", "debit_credit"], "derived_descriptors": ["moneyness", "leg spacing", "width", "expiration spacing", "leg count", "quantity ratios", "directional exposure", "convexity descriptors where supported"], "derived_provenance_required": True},
        "exact_risk": {"authority": "accepted exact-risk authority", "redesign": False, "required_fields": ["exact_max_loss", "risk_authority_reference", "multiplier_provenance", "normalization_basis"]},
        "joins": {"market_state_to_structures": "one market-state observation to many rule-compliant structures", "join_keys": ["decision_event_id", "symbol where applicable", "horizon_days where applicable"], "fuzzy_join": False, "many_to_many_ambiguity_allowed": False},
        "layer_c_questions": ["RESPONSE_CAPTURE", "ADVERSE_RESPONSE", "TERMINAL_RESPONSE_OR_ECONOMICS"],
        "decision_cuts": [
            {"cut": "PRE_CONSTRUCTION_DECISION_FREEZE", "identity": "decision_event_id", "event_timestamp": "Wave 3 decision freeze event timestamp", "availability_semantics": "only evidence available by freeze is eligible", "provenance": "Wave 3 envelope"},
            {"cut": "ENTRY_DECISION_CUTOFF", "identity": "entry_decision_id", "event_timestamp": "producer-authoritative entry decision event timestamp", "availability_semantics": "entry-time inputs only", "provenance": "Wave 3 envelope"},
            {"cut": "POST_ENTRY_MANAGEMENT_CUTOFF", "identity": "management_decision_id", "event_timestamp": "management decision event timestamp", "availability_semantics": "post-entry observations available by cutoff", "provenance": "Wave 3 envelope"},
        ],
        "entities": entity_specs(),
        "field_role_classification": {"allowed_roles": role_classes, "immutable": True, "unknown_timing_or_role": "ineligible_or_unclassified; never silently admitted"},
        "provenance": {"system": "reuse Wave 3 provenance envelope", "second_provenance_system": False, "required_fields": provenance_fields, "validator": "Wave 3 provenance validator"},
        "production_boundary": {"production_logic_changes": 0, "forecast_changed": False, "opportunity_changed": False, "construction_changed": False, "selection_changed": False, "execution_changed": False, "risk_changed": False, "portfolio_changed": False},
        "execution_boundary": {"implementation": False, "canary": "bounded prospective architecture contract canary only", "historical_replay": 0, "historical_reconstruction": 0, "backfill": 0, "model_fitting": 0, "holdout": False, "phase_b": 0, "external_data": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {
        "artifact_type": "signalforge_post_v2_research_architecture_reset_result_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_artifact": str(DESIGN.resolve()),
        "design_sha256": sha256(DESIGN),
        "authoritative_predecessor": ref(PREDECESSOR, PREDECESSOR_SHA),
        "layers": [x["name"] for x in design["layers"]],
        "target_families": len(design["target_feasibility_matrix"]),
        "canonical_entities": len(design["entities"]),
        "counterfactual_contract": "PROSPECTIVE_COUNTERFACTUAL_STRUCTURE_RESPONSE_V100",
        "production_logic_changes": 0,
        "economic_mutations": 0,
        "source_value_mutations": 0,
        "historical_replay": 0,
        "historical_reconstruction": 0,
        "timestamp_fabrication": 0,
        "phase_b": 0,
        "holdout": False,
        "external_data": False,
        "v2_b_interpretation_preserved": "NO_STABLE_SKILL",
        "v2_c_interpretation_preserved": "PARTIAL_UNSTABLE_MONETIZATION_SEPARATION",
        "selected_only_limitation_preserved": True,
        "next_gate": NEXT_GATE,
        "updated_utc": design["updated_utc"],
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "design_artifact", "design_sha256", "layers", "target_families", "canonical_entities", "production_logic_changes", "historical_replay", "historical_reconstruction", "phase_b", "holdout", "external_data", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
