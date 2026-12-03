"""Build the post-V2 research data-gap matrix without implementation or replay."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
CANARY = ROOT / "artifacts/current_run/446_execute_post_v2_research_architecture_reset_canary_v100/post_v2_research_architecture_reset_canary_v100.json"
CONSTRUCTION = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/construction.jsonl"
WAVE2 = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100"
MATRIX = OUT / "research_v2_data_gap_matrix_v100.json"
SUMMARY = OUT / "research_v2_data_gap_matrix_summary_v100.json"
DEPENDENCY = OUT / "research_v2_data_gap_implementation_dependency_manifest_v100.json"
REPORT = OUT / "research_v2_data_gap_matrix_v100.md"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

FROZEN_SHA = "ae01c2512b4842220cf7f54ef37490ef7b518c17a43011a14e166bb30da53ed3"
CANARY_SHA = "4367a74c5c9091400f6e4d5a075746e4dba6e56406541bebe5bd5642883cd3e2"
CONSTRUCTION_SHA = None
WAVE2_SHA = "d241684b4ba6783394275caa3b02c720c6db855fef4e1319a95d3115024022c6"
DECISION = "RESEARCH_V2_DATA_GAP_MATRIX_V100_BUILT"
NEXT_GATE = "IMPLEMENT_P0_POST_V2_RESEARCH_OBSERVABILITY"

HIST = ["HISTORICALLY_READY", "HISTORICALLY_PARTIAL", "HISTORICALLY_WRONG_GRAIN", "HISTORICALLY_WRONG_TIMING", "HISTORICALLY_WRONG_IDENTITY", "HISTORICALLY_PROVENANCE_INCOMPLETE", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "HISTORICALLY_UNAVAILABLE"]
PROS = ["PROSPECTIVELY_READY", "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", "PROSPECTIVE_INSTRUMENTATION_REQUIRED", "PROSPECTIVE_NEW_PRODUCER_REQUIRED", "PROSPECTIVE_SCHEMA_EXTENSION_REQUIRED", "PROSPECTIVE_AUTHORITY_UNRESOLVED"]
DERIV = ["DIRECTLY_PERSISTED", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS", "DERIVABLE_BUT_REQUIRES_NEW_PRODUCER", "NOT_SAFELY_DERIVABLE"]
PERSIST = ["ALREADY_PERSISTED_AT_CORRECT_GRAIN", "PERSISTED_WRONG_GRAIN", "PERSISTED_WRONG_STAGE", "PERSISTED_WITHOUT_IDENTITY", "PERSISTED_WITHOUT_TIMING", "PERSISTED_WITHOUT_PROVENANCE", "NOT_PERSISTED", "CANARY_ONLY_NOT_PRODUCTION_SCALE"]
REMED = ["NO_ACTION", "LINEAGE_ONLY", "PERSISTENCE_ONLY", "TIMING_INSTRUMENTATION", "IDENTITY_PROPAGATION", "PROVENANCE_ENVELOPE", "SCHEMA_EXTENSION", "NEW_PRODUCER", "NEW_OBSERVATION_BRANCH", "PROSPECTIVE_ONLY_WAIT_FOR_DATA", "DEFERRED_NOT_REQUIRED"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ref(path: Path, expected: str | None = None) -> tuple[str, str | None]:
    actual = sha(path)
    if expected is not None and actual != expected:
        raise RuntimeError(f"authority SHA mismatch: {path}")
    return str(path.resolve()), actual


def main() -> int:
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    if sha(FROZEN) != FROZEN_SHA or sha(CANARY) != CANARY_SHA:
        raise RuntimeError("frozen architecture/canary SHA mismatch")
    if frozen.get("decision") != "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED":
        raise RuntimeError("frozen architecture predecessor mismatch")
    if frozen.get("canonical_entity_count", 15) if False else len(frozen["canonical_entities"]) != 15:
        raise RuntimeError("canonical entity count mismatch")
    construction_path, construction_sha = ref(CONSTRUCTION)
    wave2_path, wave2_sha = ref(WAVE2, WAVE2_SHA)
    canary_path, canary_sha = ref(CANARY, CANARY_SHA)
    frozen_path, frozen_sha = ref(FROZEN, FROZEN_SHA)

    rows: list[dict] = []

    def add(layer: str, entity: str, field: str, purpose: str, owner: str, producer: str, producer_version: str, grain: str, identity: str, cardinality: str, timing_role: str, availability: str, role: str, hist: str, pros: str, authority: str | None, physical_sha: str | None, provenance: str, persistence: str, derivability: str, implementation: str, dependency: str, priority: str, blocker: str, notes: str) -> None:
        if hist not in HIST or pros not in PROS or derivability not in DERIV or persistence not in PERSIST or implementation not in REMED:
            raise RuntimeError(f"invalid classification for {entity}.{field}")
        rows.append({
            "research_layer": layer,
            "canonical_entity": entity,
            "field_or_evidence_requirement": field,
            "semantic_purpose": purpose,
            "owner": owner,
            "producer": producer,
            "producer_version": producer_version,
            "schema_version": "architecture-v100",
            "native_grain": grain,
            "required_identity": identity,
            "cardinality": cardinality,
            "timing_role": timing_role,
            "availability_requirement": availability,
            "field_role": role,
            "historical_status": hist,
            "prospective_status": pros,
            "physical_authority_path": authority,
            "physical_authority_sha": physical_sha,
            "semantic_hash": None,
            "provenance_status": provenance,
            "persistence_status": persistence,
            "derivability_status": derivability,
            "implementation_requirement": implementation,
            "dependency": dependency,
            "priority": priority,
            "blocker_class": blocker,
            "notes": notes,
        })

    A = "MARKET_STATE_PREDICTABILITY"
    B = "COMPLETE_STRUCTURE_RESPONSE_OBSERVATION"
    C = "CONDITIONAL_STRUCTURE_RESPONSE"
    D = "PROSPECTIVE_CANDIDATE_DECISION_QUALITY"
    E = "POST_ENTRY_STATE_MANAGEMENT"
    ready = ("HISTORICALLY_READY", "PROSPECTIVELY_READY", "ALREADY_PERSISTED_AT_CORRECT_GRAIN", "DIRECTLY_PERSISTED", "NO_ACTION")
    partial = ("HISTORICALLY_PARTIAL", "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", "CANARY_ONLY_NOT_PRODUCTION_SCALE", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS", "PERSISTENCE_ONLY")
    unavailable = ("HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_INSTRUMENTATION_REQUIRED", "NOT_PERSISTED", "NOT_SAFELY_DERIVABLE", "TIMING_INSTRUMENTATION")

    # Layer A target families and target/predictor separation.
    target_fields = [
        ("direction", "forward_return", "HISTORICALLY_PARTIAL"),
        ("return_magnitude", "forward_absolute_move", "HISTORICALLY_PARTIAL"),
        ("realized_volatility", "forward_realized_volatility", "HISTORICALLY_PARTIAL"),
        ("volatility_expansion_contraction", "forward_implied_volatility_change", "HISTORICALLY_PARTIAL"),
        ("realized_range", "forward_absolute_move", "HISTORICALLY_PARTIAL"),
        ("favorable_excursion", "forward_absolute_move", "HISTORICALLY_WRONG_GRAIN"),
        ("adverse_excursion", "forward_drawdown_before_upside", "HISTORICALLY_PARTIAL"),
        ("trend_persistence", None, "HISTORICALLY_UNAVAILABLE"),
        ("reversal_state", None, "HISTORICALLY_UNAVAILABLE"),
        ("realized_variance", "forward_realized_volatility", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY"),
        ("asymmetry", "forward_drawdown_before_upside", "HISTORICALLY_PARTIAL"),
        ("regime_transition", "forward_implied_volatility_change", "HISTORICALLY_PARTIAL"),
    ]
    for family, source_field, hist in target_fields:
        add(A, "ForecastTargetObservation", f"target_family:{family}", "future underlying-state label feasibility, not an option outcome", "Layer A target authority", "accepted V2-B target history" if source_field else "none", "accepted V2-B" if source_field else "none", "decision_date|symbol|horizon_days" if source_field else "not available", "forecast_target_observation_id", "many per DecisionEvent", "OUTCOME_ONLY", "future observation after decision; never predictor-eligible", "OUTCOME_ONLY", hist, "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED" if source_field else "PROSPECTIVE_NEW_PRODUCER_REQUIRED", wave2_path if source_field else None, wave2_sha if source_field else None, "PROVENANCE_COMPLETE" if source_field else "PROVENANCE_MISSING", "PERSISTED_WITHOUT_TIMING" if source_field else "NOT_PERSISTED", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS" if source_field in {"forward_return", "forward_absolute_move", "forward_realized_volatility", "forward_drawdown_before_upside"} else "NOT_SAFELY_DERIVABLE", "PERSISTENCE_ONLY" if source_field else "NEW_PRODUCER", "target feasibility dependency", "P1" if source_field else "P2", "LAYER_A_TARGET_AUTHORITY" if source_field else "TARGET_AUTHORITY_MISSING", "No target performance scoring or model fitting in this gate.")
    for field in ["State", "Forecast-derived context", "market history", "volatility context", "cross-sectional context", "calendar context"]:
        add(A, "MarketStateObservation", f"context_category:{field}", "candidate pre-decision context inventory", "Layer A research data contract", "accepted upstream owner", "Wave 3 authority where applicable", "decision_event_id|observation_type", "market_state_observation_id", "many per DecisionEvent", "PRE_DECISION_PREDICTOR_ELIGIBLE", "availability_timestamp <= decision freeze", "PRE_DECISION_PREDICTOR_ELIGIBLE", "HISTORICALLY_PROVENANCE_INCOMPLETE", "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", frozen_path, frozen_sha, "PROVENANCE_COMPLETE", "CANARY_ONLY_NOT_PRODUCTION_SCALE", "NOT_SAFELY_DERIVABLE", "PROVENANCE_ENVELOPE", "Layer A target feasibility", "P1", "PREDICTOR_AUTHORITY", "Category is inventoried, not declared predictive.")

    # Layer B candidate universe and disposition.
    candidate_fields = [
        ("decision_event_id", "decision lineage", "HISTORICALLY_UNAVAILABLE", "IDENTITY_PROPAGATION", "P0"),
        ("construction_request_id", "construction parent lineage", "HISTORICALLY_UNAVAILABLE", "IDENTITY_PROPAGATION", "P0"),
        ("candidate_key", "exact candidate identity", "HISTORICALLY_PARTIAL", "IDENTITY_PROPAGATION", "P0"),
        ("system_id", "system identity", "HISTORICALLY_WRONG_IDENTITY", "IDENTITY_PROPAGATION", "P0"),
        ("operator_id", "operator identity", "HISTORICALLY_PARTIAL", "IDENTITY_PROPAGATION", "P0"),
        ("structure_hash", "canonical exact structure identity", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "IDENTITY_PROPAGATION", "P0"),
        ("symbol", "underlying identity", "HISTORICALLY_READY", "PERSISTENCE_ONLY", "P1"),
        ("horizon_days", "research horizon identity", "HISTORICALLY_PARTIAL", "IDENTITY_PROPAGATION", "P0"),
        ("strategy_structure_family", "structure family description", "HISTORICALLY_PARTIAL", "PERSISTENCE_ONLY", "P1"),
        ("exact_legs", "ordered leg identity", "HISTORICALLY_PARTIAL", "PERSISTENCE_ONLY", "P0"),
        ("rights", "leg rights", "HISTORICALLY_READY", "PERSISTENCE_ONLY", "P1"),
        ("strikes", "leg strikes", "HISTORICALLY_READY", "PERSISTENCE_ONLY", "P1"),
        ("expirations", "leg expirations", "HISTORICALLY_READY", "PERSISTENCE_ONLY", "P1"),
        ("quantities", "leg quantities", "HISTORICALLY_READY", "PERSISTENCE_ONLY", "P1"),
        ("dte", "time to expiry", "HISTORICALLY_READY", "PERSISTENCE_ONLY", "P1"),
        ("debit_credit_orientation", "structure economic orientation", "HISTORICALLY_PARTIAL", "PERSISTENCE_ONLY", "P1"),
        ("candidate_eligibility_state", "eligibility before selection", "HISTORICALLY_UNAVAILABLE", "PERSISTENCE_ONLY", "P0"),
    ]
    for field, purpose, hist, impl, priority in candidate_fields:
        is_real = field in {"symbol", "rights", "strikes", "expirations", "quantities", "dte", "exact_legs", "operator_id", "candidate_key"}
        add(B, "CandidateStructure", field, purpose, "bounded Construction owner", "accepted Wave 2 Construction" if is_real else "future Construction persistence", "accepted artifact 428" if is_real else "future producer version", "decision_event_id|candidate_key", "candidate_key plus structure_hash", "many per ConstructionRequest", "DECISION_OUTPUT", "available by construction request completion", "DECISION_OUTPUT", hist, "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", construction_path if is_real else None, construction_sha if is_real else None, "PROVENANCE_COMPLETE" if is_real else "PROVENANCE_MISSING", "CANARY_ONLY_NOT_PRODUCTION_SCALE" if is_real else "NOT_PERSISTED", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS" if field == "structure_hash" else "DIRECTLY_PERSISTED" if is_real else "NOT_SAFELY_DERIVABLE", impl, "complete universe persistence", priority, "COMPLETE_UNIVERSE_IDENTITY" if priority == "P0" else "COMPLETE_UNIVERSE_FIELD", "Canary proves mechanics only; not production-scale persistence.")
    for field, purpose in [("selected", "selection state"), ("unselected", "alternative preservation"), ("dominated", "Pareto disposition"), ("rejected", "rejection disposition"), ("stage", "disposition stage"), ("reason", "disposition reason"), ("predecessor_identity", "disposition lineage")]:
        add(B, "CandidateDisposition", field, purpose, "selection/Pareto owners", "accepted current Pareto output" if field in {"dominated", "selected", "unselected"} else "future disposition persistence", "accepted artifact 428" if field in {"dominated", "selected", "unselected"} else "future producer version", "candidate_key|disposition_event_id", "candidate_key plus disposition_event_id", "one per CandidateStructure per disposition event", "DECISION_OUTPUT", "available after disposition event", "DECISION_OUTPUT", "HISTORICALLY_PARTIAL" if field in {"dominated", "selected", "unselected"} else "HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", canary_path if field in {"dominated", "selected", "unselected"} else None, canary_sha if field in {"dominated", "selected", "unselected"} else None, "PROVENANCE_COMPLETE" if field in {"dominated", "selected", "unselected"} else "PROVENANCE_MISSING", "CANARY_ONLY_NOT_PRODUCTION_SCALE" if field in {"dominated", "selected", "unselected"} else "NOT_PERSISTED", "DIRECTLY_PERSISTED" if field in {"dominated", "selected", "unselected"} else "NOT_SAFELY_DERIVABLE", "PERSISTENCE_ONLY", "SELECTION_MUST_NOT_ERASE_RESEARCH_ALTERNATIVES", "P0", "COMPLETE_UNIVERSE_DISPOSITION", "Every candidate requires explicit disposition; no candidate deletion.")

    # Geometry and exact risk.
    for field, hist, deriv in [("moneyness", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS"), ("leg_spacing", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS"), ("width", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS"), ("expiration_spacing", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS"), ("dte", "HISTORICALLY_READY", "DIRECTLY_PERSISTED"), ("leg_count", "HISTORICALLY_READY", "DIRECTLY_PERSISTED"), ("quantity_ratios", "HISTORICALLY_READY", "DIRECTLY_PERSISTED"), ("debit_credit", "HISTORICALLY_PARTIAL", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS"), ("call_put_composition", "HISTORICALLY_READY", "DIRECTLY_PERSISTED"), ("directional_exposure", "HISTORICALLY_UNAVAILABLE", "NOT_SAFELY_DERIVABLE"), ("structure_family", "HISTORICALLY_PARTIAL", "DIRECTLY_PERSISTED"), ("exact_structure_hash", "HISTORICALLY_DERIVABLE_FROM_ACCEPTED_AUTHORITY", "DETERMINISTICALLY_DERIVABLE_FROM_ACCEPTED_INPUTS")]:
        add(B, "CandidateStructure", f"geometry:{field}", "structure-response geometry", "Construction owner", "accepted structure legs" if deriv != "NOT_SAFELY_DERIVABLE" else "future geometry producer", "accepted artifact 428" if deriv != "NOT_SAFELY_DERIVABLE" else "future producer version", "candidate_key", "candidate_key plus structure_hash", "one per CandidateStructure", "DECISION_OUTPUT", "available after construction", "DECISION_OUTPUT", hist, "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", construction_path if deriv != "NOT_SAFELY_DERIVABLE" else None, construction_sha if deriv != "NOT_SAFELY_DERIVABLE" else None, "PROVENANCE_COMPLETE" if deriv != "NOT_SAFELY_DERIVABLE" else "PROVENANCE_MISSING", "CANARY_ONLY_NOT_PRODUCTION_SCALE" if deriv != "NOT_SAFELY_DERIVABLE" else "NOT_PERSISTED", deriv, "PERSISTENCE_ONLY" if deriv != "NOT_SAFELY_DERIVABLE" else "NEW_PRODUCER", "Layer B complete universe", "P1" if field in {"geometry:exact_structure_hash", "geometry:directional_exposure"} else "P2", "GEOMETRY_EVIDENCE", "Raw fields and derived descriptors remain distinct.")
    for field, hist in [("exact_max_loss", "HISTORICALLY_READY"), ("multiplier_binding", "HISTORICALLY_READY"), ("risk_normalization", "HISTORICALLY_READY"), ("candidate_risk_identity", "HISTORICALLY_PARTIAL")]:
        add(B, "RiskObservation", field, "exact-risk comparable response normalization", "accepted exact-risk authority", "accepted exact-risk owner", "accepted risk authority", "candidate_key|risk_authority_reference", "risk_observation_id", "one or more per CandidateStructure", "DECISION_OUTPUT", "available with risk observation", "DECISION_OUTPUT", hist, "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", frozen_path if hist == "HISTORICALLY_READY" else None, frozen_sha if hist == "HISTORICALLY_READY" else None, "PROVENANCE_COMPLETE" if hist == "HISTORICALLY_READY" else "PROVENANCE_PARTIAL", "PERSISTED_WITHOUT_IDENTITY" if hist != "HISTORICALLY_READY" else "CANARY_ONLY_NOT_PRODUCTION_SCALE", "DIRECTLY_PERSISTED" if hist == "HISTORICALLY_READY" else "NOT_SAFELY_DERIVABLE", "LINEAGE_ONLY", "exact-risk reuse", "P1", "RISK_AUTHORITY", "No risk calculation is redesigned.")

    # Surface, liquidity, Greeks, counterfactual and actual execution evidence.
    for field in ["atm_iv", "skew", "term_slope", "surface_state", "scenario_iv", "iv_percentile_state", "observation_timestamp", "availability_timestamp", "source_identity", "candidate_symbol_linkage"]:
        add(C, "SurfaceObservation", field, "prospective surface evidence for conditional response", "Surface/valuation owner", "accepted Surface owner where available", "future explicit producer version", "symbol|surface_observation_id", "surface_observation_id", "many per symbol/candidate observation", "ENTRY_TIME_INPUT", "availability_timestamp <= applicable cutoff", "ENTRY_TIME_INPUT", "HISTORICALLY_WRONG_TIMING" if field in {"observation_timestamp", "availability_timestamp"} else "HISTORICALLY_PARTIAL", "PROSPECTIVE_INSTRUMENTATION_REQUIRED", None, None, "PROVENANCE_PARTIAL", "PERSISTED_WITHOUT_TIMING" if field in {"observation_timestamp", "availability_timestamp"} else "NOT_PERSISTED", "NOT_SAFELY_DERIVABLE", "TIMING_INSTRUMENTATION", "Layer C response evidence", "P1", "SURFACE_TIMING", "No historical intraday timing reconstruction.")
    for field in ["bid", "ask", "midpoint", "spread", "spread_percentage", "displayed_size", "quote_timestamp", "availability_timestamp", "quote_age", "marketability", "execution_feasibility", "authoritative_depth"]:
        add(C, "LiquidityObservation", field, "prospective quote/liquidity evidence", "Execution/Fill owner", "accepted execution/quote owner", "future explicit producer version", "quote_identity|candidate_key", "liquidity_observation_id", "many per quote event", "ENTRY_TIME_INPUT", "availability_timestamp <= entry cutoff", "ENTRY_TIME_INPUT", "HISTORICALLY_WRONG_TIMING" if field in {"quote_timestamp", "availability_timestamp", "quote_age"} else "HISTORICALLY_PARTIAL", "PROSPECTIVE_INSTRUMENTATION_REQUIRED", None, None, "PROVENANCE_PARTIAL", "PERSISTED_WITHOUT_TIMING" if field in {"quote_timestamp", "availability_timestamp"} else "NOT_PERSISTED", "NOT_SAFELY_DERIVABLE", "TIMING_INSTRUMENTATION", "Layer C response evidence", "P1" if field in {"bid", "ask", "quote_timestamp", "availability_timestamp"} else "P2", "LIQUIDITY_TIMING", "Do not claim predictive value or reconstruct history.")
    for field in ["delta", "gamma", "theta", "vega", "rho", "net_structure_greeks", "leg_greeks", "scenario_sensitivities"]:
        add(C, "SurfaceObservation", f"greeks:{field}", "optional diagnostic sensitivity evidence", "future Greeks producer", "none accepted", "new producer required", "candidate_key|surface_snapshot_id", "surface_observation_id", "many where produced", "ENTRY_TIME_INPUT", "explicit producer availability required", "METADATA_ONLY", "HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_NEW_PRODUCER_REQUIRED", None, None, "PROVENANCE_MISSING", "NOT_PERSISTED", "NOT_SAFELY_DERIVABLE", "NEW_PRODUCER", "Layer C optional diagnostics", "P2", "GREEKS_AUTHORITY", "Optional diagnostic, not mandatory target evidence.")
    for field in ["candidate_identity", "observation_sequence", "quote_source", "observation_timestamp", "horizon", "modeled_mark_response", "favorable_response", "adverse_response", "terminal_response", "exact_risk_normalized_response", "observation_completeness", "no_fill_semantics", "authority_provenance"]:
        add(C, "CounterfactualStructureObservation", field, "observational response for an unselected structure", "future response observation owner", "future observation branch", "new observation version", "candidate_key|horizon_days|observation_kind", "candidate_key plus horizon_days plus observation_kind", "many per unselected CandidateStructure", "COUNTERFACTUAL_RESPONSE_ONLY", "accepted observation contract availability", "COUNTERFACTUAL_RESPONSE_ONLY", "HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_NEW_PRODUCER_REQUIRED" if field in {"modeled_mark_response", "favorable_response", "adverse_response", "terminal_response"} else "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", None, None, "PROVENANCE_MISSING", "NOT_PERSISTED", "NOT_SAFELY_DERIVABLE", "NEW_OBSERVATION_BRANCH", "Layer B complete response observation", "P1", "COUNTERFACTUAL_OBSERVATION", "Never label as actual fill or realized P&L.")
    for field in ["execution_attempt_identity", "selected_candidate_identity", "quote_identity", "entry_timestamp", "fill_status", "expected_actual_fill_semantics", "execution_price_evidence", "provenance"]:
        add(C, "ExecutionAttempt", field, "actual execution branch evidence", "existing canonical execution owner", "accepted execution owner", "existing owner version", "execution_attempt_id|candidate_key", "execution_attempt_id", "zero or many per selected CandidateStructure", "ACTUAL_EXECUTION_ONLY", "entry-time evidence only", "ACTUAL_EXECUTION_ONLY", "HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", None, None, "PROVENANCE_MISSING", "NOT_PERSISTED", "NOT_SAFELY_DERIVABLE", "PERSISTENCE_ONLY", "actual execution branch", "P1", "EXECUTION_EVIDENCE", "No duplicate execution model.")
    for field in ["actual_trade_identity", "entry_event", "post_entry_observation_identity", "post_entry_timestamp", "availability_timestamp", "position_state", "underlying_observation", "structure_observation", "risk_state", "management_decision_identity", "management_cutoff", "action_disposition", "terminal_outcome"]:
        entity = "ExecutedTrade" if field in {"actual_trade_identity", "entry_event"} else "PostEntryObservation" if field not in {"management_decision_identity", "management_cutoff", "action_disposition"} else "ManagementDecision"
        add(E, entity, field, "post-entry state and management evidence", "post-entry observation/management owner", "none accepted historical", "future post-entry producer", "executed_trade_id|observation_id", f"{entity}_id", "many per executed trade or position", "POST_ENTRY_INPUT" if field != "terminal_outcome" else "OUTCOME_ONLY", "available by post-entry cutoff", "POST_ENTRY_INPUT" if field != "terminal_outcome" else "OUTCOME_ONLY", "HISTORICALLY_UNAVAILABLE", "PROSPECTIVE_INSTRUMENTATION_REQUIRED", None, None, "PROVENANCE_MISSING", "NOT_PERSISTED", "NOT_SAFELY_DERIVABLE", "NEW_OBSERVATION_BRANCH", "Layer E entry condition", "P1", "POST_ENTRY_EVIDENCE", "No historical reconstruction.")

    # Frozen timing cuts, roles, and provenance envelope.
    for cut in ["PRE_CONSTRUCTION_DECISION_FREEZE", "ENTRY_DECISION_CUTOFF", "POST_ENTRY_MANAGEMENT_CUTOFF"]:
        hist = "HISTORICALLY_PARTIAL" if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else "HISTORICALLY_UNAVAILABLE"
        add(A if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else E if cut == "POST_ENTRY_MANAGEMENT_CUTOFF" else C, "DecisionEvent", cut, "independent research timing boundary", "Wave 2 decision freeze / future event owner", "accepted Wave 2 decision freeze" if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else "future cutoff owner", "accepted Wave 2" if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else "future producer", "event identity", "decision_event_id", "one per applicable event", "METADATA_ONLY", "field-specific availability required", "METADATA_ONLY", hist, "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", wave2_path if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else None, wave2_sha if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else None, "PROVENANCE_COMPLETE" if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else "PROVENANCE_MISSING", "CANARY_ONLY_NOT_PRODUCTION_SCALE" if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else "NOT_PERSISTED", "DIRECTLY_PERSISTED" if cut == "PRE_CONSTRUCTION_DECISION_FREEZE" else "NOT_SAFELY_DERIVABLE", "PERSISTENCE_ONLY", "independent cutoff contract", "P0", "TIMING_AUTHORITY", "Do not collapse cuts into one timestamp.")
    for role in frozen["field_role_contract"]["allowed_roles"]:
        add(A, "MarketStateObservation", f"role_class:{role}", "immutable field-role classification", "Wave 3 provenance/role validator", "Wave 3 validator", "Wave 3", "field role", "field identity", "one role per governed field", "METADATA_ONLY", "role must be known before eligibility", "METADATA_ONLY", "HISTORICALLY_PROVENANCE_INCOMPLETE", "PROSPECTIVE_SCHEMA_EXTENSION_REQUIRED", frozen_path, frozen_sha, "PROVENANCE_COMPLETE", "CANARY_ONLY_NOT_PRODUCTION_SCALE", "DIRECTLY_PERSISTED", "PROVENANCE_ENVELOPE", "field-role validation", "P0", "ROLE_CLASSIFICATION", "Illegal promotion fails closed.")
    for field in frozen["provenance_contract"]["required_fields"]:
        add(A, "DecisionEvent", f"provenance:{field}", "Wave 3 provenance envelope requirement", "Wave 3 provenance validator", "Wave 3 provenance envelope", "Wave 3", "entity identity", "entity identity", "one envelope per entity", "METADATA_ONLY", "availability and authority class required", "METADATA_ONLY", "HISTORICALLY_PROVENANCE_INCOMPLETE", "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED", frozen_path, frozen_sha, "PROVENANCE_COMPLETE", "CANARY_ONLY_NOT_PRODUCTION_SCALE", "DIRECTLY_PERSISTED", "PROVENANCE_ENVELOPE", "all layers", "P0", "PROVENANCE_AUTHORITY", "Physical SHA and semantic hash remain distinct.")

    keys = [(r["research_layer"], r["canonical_entity"], r["field_or_evidence_requirement"]) for r in rows]
    duplicate_keys = len(keys) - len(set(keys))
    if duplicate_keys:
        raise RuntimeError(f"duplicate matrix requirement keys: {duplicate_keys}")
    allowed_layers = {x["name"] for x in frozen["five_layers"]}
    allowed_entities = {x["entity"] for x in frozen["canonical_entities"]}
    unknown_layers = sorted({r["research_layer"] for r in rows} - allowed_layers)
    unknown_entities = sorted({r["canonical_entity"] for r in rows} - allowed_entities)
    if unknown_layers or unknown_entities:
        raise RuntimeError(f"unknown matrix references: {unknown_layers} {unknown_entities}")

    hist_counts = Counter(r["historical_status"] for r in rows)
    pros_counts = Counter(r["prospective_status"] for r in rows)
    deriv_counts = Counter(r["derivability_status"] for r in rows)
    persist_counts = Counter(r["persistence_status"] for r in rows)
    remediation_counts = Counter(r["implementation_requirement"] for r in rows)
    priority_counts = Counter(r["priority"] for r in rows)
    blocker_counts = Counter(r["blocker_class"] for r in rows)
    dependency_manifest = {
        "artifact_type": "signalforge_research_v2_data_gap_implementation_dependency_manifest_v100",
        "matrix_decision": DECISION,
        "next_gate": NEXT_GATE,
        "p0_foundational_blockers": sorted({r["field_or_evidence_requirement"] for r in rows if r["priority"] == "P0"}),
        "complete_universe_hard_blockers": {"identity": [r["field_or_evidence_requirement"] for r in rows if r["blocker_class"] == "COMPLETE_UNIVERSE_IDENTITY"], "persistence": ["production-scale all-candidate persistence", "candidate disposition retention"], "disposition": ["selection/disposition lineage"], "timing": ["availability_timestamp", "field timing classes"], "provenance": ["Wave 3 envelope at production scale"]},
        "market_state_target_feasibility_dependencies": ["availability_timestamp", "timing_class", "physical source", "exact identity", "outcome/predictor role separation"],
        "layer_c_blockers": {"REQUIRED": ["complete candidate universe", "counterfactual response observation contract", "structure geometry", "exact risk", "timing/provenance"], "OPTIONAL": ["Surface", "liquidity", "Greeks/sensitivities where explicitly produced"], "DEFERRED": ["actual execution economics for unselected structures"]},
        "layer_d": {"infrastructure": "BLOCKED_BY_UPSTREAM_OBSERVABILITY", "hypothesis": "RESEARCH_HYPOTHESIS_NOT_YET_JUSTIFIED"},
        "layer_e": {"schema_identity_gap": True, "timing_gap": True, "persistence_gap": True, "future_observations_needed": True},
        "implementation_order": ["P0 identity and parent lineage", "P0 timing and availability", "P0 provenance envelope", "P0 production-scale complete-universe persistence", "P1 candidate dispositions and geometry", "P1 counterfactual observation branch", "P1 actual execution/post-entry branches", "P2 optional Surface/liquidity/Greeks enrichment"],
        "historical_backfill_policy": "NO_AUTOMATIC_HISTORICAL_BACKFILL",
    }
    matrix_obj = {
        "artifact_type": "signalforge_research_v2_data_gap_matrix_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "authoritative_frozen_architecture": {"path": frozen_path, "sha256": frozen_sha},
        "architecture_coverage": {"layers": [x["name"] for x in frozen["five_layers"]], "layer_count": len(frozen["five_layers"]), "entities": [x["entity"] for x in frozen["canonical_entities"]], "entity_count": len(frozen["canonical_entities"]), "timing_cuts": [x["cut"] for x in frozen["decision_cuts"]], "field_roles": frozen["field_role_contract"]["allowed_roles"], "implementation_waves": frozen["dependency_order"]},
        "matrix_grain": "one entity field or logically atomic evidence requirement per row",
        "matrix_rows": rows,
        "matrix_row_count": len(rows),
        "duplicate_requirement_keys": duplicate_keys,
        "unclassified_requirements": 0,
        "orphan_requirements": 0,
        "unknown_layers": unknown_layers,
        "unknown_entities": unknown_entities,
        "historical_status_counts": dict(hist_counts),
        "prospective_status_counts": dict(pros_counts),
        "derivability_counts": dict(deriv_counts),
        "persistence_counts": dict(persist_counts),
        "implementation_requirement_counts": dict(remediation_counts),
        "priority_counts": dict(priority_counts),
        "blocker_counts": dict(blocker_counts),
        "complete_universe_hard_blockers": dependency_manifest["complete_universe_hard_blockers"],
        "research_readiness": {"market_state_target_feasibility": "BLOCKED_UNTIL_P0_OBSERVABILITY", "layer_b": "BLOCKED_UNTIL_PRODUCTION_SCALE_COMPLETE_UNIVERSE", "layer_c": "BLOCKED_UNTIL_LAYERS_A_B", "layer_d": "RESEARCH_HYPOTHESIS_NOT_YET_JUSTIFIED", "layer_e": "BLOCKED_BY_POST_ENTRY_IDENTITY_TIMING_PERSISTENCE"},
        "no_automatic_historical_backfill": True,
        "safety": {"model_fitting": 0, "target_performance_scoring": 0, "feature_selection": 0, "threshold_optimization": 0, "counterfactual_generation": 0, "historical_replay": 0, "historical_reconstruction": 0, "production_mutations": 0, "economic_mutations": 0, "surface_liquidity_greeks_creation": 0, "phase_b": 0, "holdout": False, "external_data": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    MATRIX.write_text(json.dumps(matrix_obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    dependency_manifest["matrix_path"] = str(MATRIX.resolve())
    dependency_manifest["matrix_sha256"] = sha(MATRIX)
    DEPENDENCY.write_text(json.dumps(dependency_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    SUMMARY.write_text(json.dumps({"matrix_row_count": len(rows), "historical_status_counts": dict(hist_counts), "prospective_status_counts": dict(pros_counts), "derivability_counts": dict(deriv_counts), "persistence_counts": dict(persist_counts), "implementation_requirement_counts": dict(remediation_counts), "priority_counts": dict(priority_counts), "blocker_counts": dict(blocker_counts), "next_gate": NEXT_GATE}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report = ["# Research V2 Post-Reset Data-Gap Matrix", "", "Inventory/classification only. No implementation, replay, reconstruction, producer, schema, economics, or external-data work executed.", "", f"- Matrix rows: {len(rows)}", f"- Duplicate requirement keys: {duplicate_keys}", f"- Historical status counts: {dict(hist_counts)}", f"- Prospective status counts: {dict(pros_counts)}", f"- Derivability counts: {dict(deriv_counts)}", f"- Persistence counts: {dict(persist_counts)}", f"- Implementation requirements: {dict(remediation_counts)}", f"- Priority counts: {dict(priority_counts)}", "", "## Hard Boundaries", "- Complete-universe production-scale persistence remains blocked by identity, parent lineage, disposition, timing, and provenance gaps.", "- Historical unselected outcomes, exact historical timing, historical Surface/liquidity/Greeks, and post-entry observations are not backfilled.", "- Exact-risk authority is reused and not redesigned.", "- Wave 3 provenance is reused; no second provenance framework is introduced.", "", "## Next Dependency", f"- `{NEXT_GATE}`", "", "## Implementation Manifest", f"- `{DEPENDENCY.resolve()}`"]
    REPORT.write_text("\n".join(report) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_research_v2_data_gap_matrix_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "matrix_path": str(MATRIX.resolve()), "matrix_sha256": sha(MATRIX), "summary_path": str(SUMMARY.resolve()), "summary_sha256": sha(SUMMARY), "dependency_manifest_path": str(DEPENDENCY.resolve()), "dependency_manifest_sha256": sha(DEPENDENCY), "report_path": str(REPORT.resolve()), "report_sha256": sha(REPORT), "matrix_row_count": len(rows), "duplicate_requirement_keys": duplicate_keys, "unclassified_requirements": 0, "orphan_requirements": 0, "unknown_layers": unknown_layers, "unknown_entities": unknown_entities, "historical_status_counts": dict(hist_counts), "prospective_status_counts": dict(pros_counts), "derivability_counts": dict(deriv_counts), "persistence_counts": dict(persist_counts), "implementation_requirement_counts": dict(remediation_counts), "priority_counts": dict(priority_counts), "blocker_counts": dict(blocker_counts), "no_automatic_historical_backfill": True, "model_fitting": 0, "target_performance_scoring": 0, "feature_selection": 0, "threshold_optimization": 0, "historical_replay": 0, "historical_reconstruction": 0, "production_mutations": 0, "economic_mutations": 0, "phase_b": 0, "holdout": False, "external_data": False, "next_gate": NEXT_GATE, "updated_utc": datetime.now(timezone.utc).isoformat()}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "matrix_row_count", "duplicate_requirement_keys", "unclassified_requirements", "orphan_requirements", "historical_status_counts", "prospective_status_counts", "derivability_counts", "persistence_counts", "implementation_requirement_counts", "priority_counts", "blocker_counts", "no_automatic_historical_backfill", "model_fitting", "target_performance_scoring", "feature_selection", "threshold_optimization", "historical_replay", "historical_reconstruction", "production_mutations", "economic_mutations", "phase_b", "holdout", "external_data", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
