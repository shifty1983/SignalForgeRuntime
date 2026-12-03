"""Design the bounded post-V2 Layer-A timing-authority persistence extension."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DEPENDENCY = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_implementation_dependency_manifest_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
WAVE0 = ROOT / "artifacts/current_run/413_execute_research_v2_wave0_contract_infrastructure_canary_v100/result_v100.json"
PREDECESSOR = ROOT / "artifacts/current_run/453_reconcile_and_freeze_post_v2_layer_b_complete_universe_persistence_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/454_design_post_v2_layer_a_timing_authority_persistence_v100"
DESIGN = OUT / "post_v2_layer_a_timing_authority_persistence_design_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100_DESIGNED"
NEXT_GATE = "EXECUTE_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_CANARY_V100"
REQUIREMENTS = [
    "context_category:State",
    "context_category:Forecast-derived context",
    "context_category:market history",
    "context_category:volatility context",
    "context_category:cross-sectional context",
    "context_category:calendar context",
    "PRE_CONSTRUCTION_DECISION_FREEZE",
    "provenance:timing_class",
]
TIMING_CLASSES = [
    "PRE_DECISION",
    "DECISION_TIME",
    "CONSTRUCTION_TIME",
    "VALUATION_TIME",
    "ENTRY_EXECUTION_TIME",
    "POST_ENTRY_OBSERVATION",
    "EXIT_TIME",
    "OUTCOME_ONLY",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    dependency = json.loads(DEPENDENCY.read_text(encoding="utf-8"))
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))
    wave0 = json.loads(WAVE0.read_text(encoding="utf-8"))
    predecessor = json.loads(PREDECESSOR.read_text(encoding="utf-8"))
    if predecessor.get("decision") != "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_FROZEN_ACCEPTED" or predecessor.get("blocker_count") != 0:
        raise RuntimeError("Layer-B freeze predecessor is not accepted")
    if predecessor.get("matrix_counts") != {"P0": 37, "P1": 68, "P2": 30, "P3": 0}:
        raise RuntimeError("Layer-B predecessor matrix counts mismatch")
    matrix_rows = matrix["matrix_rows"]
    selected = [row for row in matrix_rows if row.get("field_or_evidence_requirement") in REQUIREMENTS]
    if len(selected) != 8 or len({row["field_or_evidence_requirement"] for row in selected}) != 8:
        raise RuntimeError("Layer-A timing scope is not exactly eight matrix rows")
    if any(row.get("research_layer") != "MARKET_STATE_PREDICTABILITY" or row.get("priority") not in {"P0", "P1"} for row in selected):
        raise RuntimeError("Layer-A timing scope includes an unrelated matrix row")
    if wave0.get("timing_classes") != TIMING_CLASSES:
        raise RuntimeError("frozen timing taxonomy mismatch")
    if dependency.get("historical_backfill_policy") != "NO_AUTOMATIC_HISTORICAL_BACKFILL":
        raise RuntimeError("historical backfill policy mismatch")

    families = [
        {
            "family": "State",
            "matrix_key": "context_category:State",
            "canonical_owner": "src/signalforge/engines/forecasting/state_stage_v100.py:run_state_stage",
            "event_timestamp_authority": "authoritative source observation/snapshot event; never decision_date alone",
            "availability_timestamp_authority": "State producer output availability event persisted at row emission",
            "current_timing_fields": ["historical date-only timing is insufficient"],
            "historical_status": "HISTORICALLY_DATE_ONLY",
            "prospective_status": "PROSPECTIVE_INSTRUMENTATION_REQUIRED",
            "classification": "AVAILABILITY_EVENT_INSTRUMENTATION_REQUIRED",
            "normal_path_hook": "State producer completion before Forecast consumes the state envelope",
        },
        {
            "family": "Forecast",
            "matrix_key": "context_category:Forecast-derived context",
            "canonical_owner": "src/signalforge/engines/forecasting/forecast_stage_v100.py:run_forecast_stage",
            "event_timestamp_authority": "existing authoritative Forecast as_of UTC timestamp, propagated exactly",
            "availability_timestamp_authority": "Forecast output emission/accepted handoff to Opportunity; distinct from as_of unless contract proves equivalence",
            "current_timing_fields": ["authoritative as_of exists", "availability persistence requires explicit propagation"],
            "historical_status": "HISTORICALLY_EVENT_KNOWN_TIMESTAMP_NOT_PERSISTED",
            "prospective_status": "PROSPECTIVE_PERSISTENCE_ONLY_REQUIRED",
            "classification": "COMBINED_PROPAGATION_AND_INSTRUMENTATION",
            "normal_path_hook": "Forecast output envelope before Opportunity consumption",
        },
        {
            "family": "Opportunity",
            "matrix_key": "context_category:Forecast-derived context",
            "canonical_owner": "src/signalforge/engines/opportunity/forecast_native.py:ForecastNativeOpportunityEngine.run",
            "event_timestamp_authority": "Opportunity request and output computation events emitted by the Opportunity producer",
            "availability_timestamp_authority": "Opportunity output acceptance/completion before Construction consumption",
            "current_timing_fields": ["request/output timing is not persistently authoritative"],
            "historical_status": "HISTORICALLY_AVAILABILITY_UNKNOWN",
            "prospective_status": "PROSPECTIVE_INSTRUMENTATION_REQUIRED",
            "classification": "PRODUCER_EVENT_KNOWN_NOT_PERSISTED",
            "normal_path_hook": "Opportunity output acceptance and handoff to Construction",
        },
        {
            "family": "market history",
            "matrix_key": "context_category:market history",
            "canonical_owner": "accepted upstream market-state producer; producer-specific emission hook bound at implementation",
            "event_timestamp_authority": "source market observation event timestamp when authoritative",
            "availability_timestamp_authority": "upstream producer availability event, never downstream read time",
            "current_timing_fields": ["historical authority is provenance-incomplete"],
            "historical_status": "HISTORICALLY_AVAILABILITY_UNKNOWN",
            "prospective_status": "PROSPECTIVE_INSTRUMENTATION_REQUIRED",
            "classification": "AVAILABILITY_EVENT_INSTRUMENTATION_REQUIRED",
            "normal_path_hook": "producer emission before the pre-construction freeze envelope",
        },
        {
            "family": "volatility context",
            "matrix_key": "context_category:volatility context",
            "canonical_owner": "accepted upstream volatility-context producer; producer-specific emission hook bound at implementation",
            "event_timestamp_authority": "authoritative volatility observation event timestamp",
            "availability_timestamp_authority": "volatility producer availability event before decision freeze",
            "current_timing_fields": ["historical authority is provenance-incomplete"],
            "historical_status": "HISTORICALLY_AVAILABILITY_UNKNOWN",
            "prospective_status": "PROSPECTIVE_INSTRUMENTATION_REQUIRED",
            "classification": "AVAILABILITY_EVENT_INSTRUMENTATION_REQUIRED",
            "normal_path_hook": "producer emission before the pre-construction freeze envelope",
        },
        {
            "family": "cross-sectional context",
            "matrix_key": "context_category:cross-sectional context",
            "canonical_owner": "accepted upstream cross-sectional-context producer; producer-specific emission hook bound at implementation",
            "event_timestamp_authority": "authoritative cross-sectional computation event timestamp",
            "availability_timestamp_authority": "cross-sectional producer output availability event",
            "current_timing_fields": ["historical authority is provenance-incomplete"],
            "historical_status": "HISTORICALLY_AVAILABILITY_UNKNOWN",
            "prospective_status": "PROSPECTIVE_INSTRUMENTATION_REQUIRED",
            "classification": "PRODUCER_EVENT_KNOWN_NOT_PERSISTED",
            "normal_path_hook": "producer output acceptance before the pre-construction freeze envelope",
        },
        {
            "family": "calendar context",
            "matrix_key": "context_category:calendar context",
            "canonical_owner": "accepted upstream calendar-context producer; producer-specific emission hook bound at implementation",
            "event_timestamp_authority": "calendar evaluation event for the decision event",
            "availability_timestamp_authority": "calendar producer output availability event",
            "current_timing_fields": ["historical authority is provenance-incomplete"],
            "historical_status": "HISTORICALLY_AVAILABILITY_UNKNOWN",
            "prospective_status": "PROSPECTIVE_INSTRUMENTATION_REQUIRED",
            "classification": "TIMING_CLASS_DERIVATION_ONLY",
            "normal_path_hook": "calendar context emission before the pre-construction freeze envelope",
        },
    ]
    schema = ["event_timestamp", "availability_timestamp", "timing_class", "decision_event_id", "predecessor_identity", "decision_cutoff_ref", "predictor_eligibility_state"]
    design = {
        "artifact_type": "signalforge_post_v2_layer_a_timing_authority_persistence_design_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "predecessors": {"architecture": str(ARCHITECTURE.resolve()), "architecture_sha256": sha(ARCHITECTURE), "matrix": str(MATRIX.resolve()), "matrix_sha256": sha(MATRIX), "dependency_manifest": str(DEPENDENCY.resolve()), "dependency_manifest_sha256": sha(DEPENDENCY), "layer_b_freeze": str(PREDECESSOR.resolve()), "layer_b_freeze_sha256": sha(PREDECESSOR)},
        "scope": {"matrix_requirement_keys": REQUIREMENTS, "expected_count": 8, "unrelated_p1_requirements_included": 0, "out_of_scope": ["market-state target selection", "model fitting", "target scoring", "structure-response observation", "counterfactual outcomes", "Surface research", "liquidity research", "Greeks research", "post-entry timing", "historical replay", "historical backfill"]},
        "availability_timestamp": {"definition": "earliest authoritative time the specific evidence/value was available for use by the decision system under accepted producer semantics", "not_equivalent_by_default": ["observation timestamp", "quote timestamp", "feature timestamp", "file creation time", "filesystem mtime", "serialization time", "downstream consumption time", "Forecast as_of", "decision cutoff"], "immutable_after_persistence": True, "supersession": "explicit corrected-authority supersession only"},
        "event_vs_availability": {"distinct_fields": True, "equivalence_requires_explicit_proof": True, "downstream_read_time_is_not_authority": True},
        "timing_class": {"frozen_taxonomy": TIMING_CLASSES, "unknown_or_unproven": "TIMING_AUTHORITY_INSUFFICIENT", "derivation_inputs": ["authoritative event timestamp", "authoritative availability timestamp", "applicable decision cutoff", "causal ordering", "field role"], "manual_usefulness_assignment": False},
        "eligibility": {"cut": "PRE_CONSTRUCTION_DECISION_FREEZE", "rule": "availability_timestamp <= applicable decision cutoff AND timing_class permits pre-decision use AND causal ordering is valid AND field role permits predictor eligibility", "equal_timestamp_requires_explicit_causal_order": True, "role_and_timing_dual_validation": True, "unknown_timing_never_eligible": True},
        "causal_order": ["source observation", "producer computation", "availability event", "decision freeze", "Construction"],
        "families": families,
        "forecast_as_of_policy": {"preserve_existing_as_of": True, "recompute_or_replace": False, "universal_availability_substitution": False, "availability_requires_output_handoff_authority": True},
        "schema": {"additive_only": True, "fields": schema, "duplicate_decision_cutoff": False, "economic_semantics_changed": False, "native_grain_changed": False, "identity_changed": False},
        "provenance": {"reuse_wave_3": True, "required": ["timing producer", "producer version", "schema version", "evidence identity", "decision_event_id", "predecessor identity", "event timestamp source", "availability timestamp source", "semantic hash", "authority class", "timing class"]},
        "canary_design": {"control": "accepted local Wave-0 current/no-network producer control", "source_artifact": str(WAVE0.resolve()), "source_sha256": sha(WAVE0), "families": ["State", "Forecast", "Opportunity", "market history", "volatility context", "cross-sectional context", "calendar context"], "required_row_fields": ["evidence identity", "producer identity", "decision_event_id", "predecessor identity", "event_timestamp", "availability_timestamp", "timing_class", "field_role", "predictor_eligibility_state", "provenance"], "positive_controls": ["producer event before freeze", "authoritative availability before freeze", "exact decision lineage", "correct timing class", "deterministic serialization", "post-decision rejection", "date-only evidence preserved as insufficient"], "negative_controls": ["missing availability_timestamp", "naive timestamp", "malformed timestamp", "availability after cutoff labeled pre-decision", "post-decision evidence labeled pre-decision", "date-only upgraded to exact timing", "Forecast as_of substituted without authority", "filesystem mtime used", "downstream read time used", "equal timestamp without causal order", "wrong decision_event_id", "ambiguous predecessor", "timing class inconsistent with order", "outcome field labeled pre-decision", "provenance-incomplete timing evidence"]},
        "future_ready_condition": {"market_state_target_feasibility": "READY only after implementation and canary", "required": ["complete availability_timestamp coverage for required Layer-A evidence", "complete timing_class coverage", "missing=0", "ambiguous=0", "fabricated=0", "causal_order_violations=0", "provenance_failures=0"], "current_status": "BLOCKED"},
        "historical_policy": {"status": "HISTORICALLY_TIMING_INSUFFICIENT where exact authority is absent", "replay": 0, "reconstruction": 0, "backfill": 0, "filesystem_timestamp_substitution": 0, "date_only_upgrade": 0},
        "preserved_state": {"wave_2": "COMPLETE_ACCEPTED", "architecture": "COMPLETE_ACCEPTED", "p0": "COMPLETE_ACCEPTED", "layer_b_structure": "COMPLETE_ACCEPTED", "layer_b_response": "NOT_READY", "research": "NOT_STARTED", "phase_b": "SEALED", "holdout": "UNEXPOSED"},
        "safety": {"production_mutations": 0, "economic_mutations": 0, "state_semantic_mutations": 0, "forecast_semantic_mutations": 0, "opportunity_semantic_mutations": 0, "construction_semantic_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_timestamp_fabrication": 0, "counterfactual_outcome_creation": 0, "model_fitting": 0, "target_scoring": 0, "feature_selection": 0, "threshold_optimization": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    DESIGN.write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_layer_a_timing_authority_persistence_design_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_artifact": str(DESIGN.resolve()), "design_sha256": sha(DESIGN), "matrix_requirement_keys": REQUIREMENTS, "matrix_requirement_count": 8, "unrelated_p1_requirements_included": 0, "timing_classes": TIMING_CLASSES, "family_count": len(families), "schema_additions": schema, "economic_semantics_changed": False, "native_grain_changed": False, "identity_changed": False, "historical_replay": 0, "historical_reconstruction": 0, "historical_backfill": 0, "timestamp_fabrication": 0, "market_state_target_feasibility": "BLOCKED", "layer_b_response_observation": "NOT_READY", "research_execution": 0, "phase_b": 0, "holdout": False, "external_data": False, "next_gate": NEXT_GATE, "updated_utc": design["updated_utc"]}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(design, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
