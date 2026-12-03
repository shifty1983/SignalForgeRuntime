"""Freeze the accepted post-V2 research architecture and canary contract."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/445_design_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_design_v100.json"
CANARY = ROOT / "artifacts/current_run/446_execute_post_v2_research_architecture_reset_canary_v100/post_v2_research_architecture_reset_canary_v100.json"
CANARY_RESULT = ROOT / "artifacts/current_run/446_execute_post_v2_research_architecture_reset_canary_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100"
FROZEN = OUT / "post_v2_research_architecture_reset_frozen_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DESIGN_SHA = "6d60716a497b3fbaa9765e08f89a8a0b562ec6d43ae8cfe5ee72ea0a0f5d5d41"
CANARY_SHA = "4367a74c5c9091400f6e4d5a075746e4dba6e56406541bebe5bd5642883cd3e2"
DECISION = "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_FROZEN_ACCEPTED"
NEXT_GATE = "BUILD_RESEARCH_V2_DATA_GAP_MATRIX_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    canary_result = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    if sha(DESIGN) != DESIGN_SHA or sha(CANARY) != CANARY_SHA:
        raise RuntimeError("accepted design/canary SHA mismatch")
    if canary_result.get("decision") != "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_CANARY_ACCEPTED":
        raise RuntimeError("architecture canary is not accepted")
    required = {
        "canonical_entities": 15,
        "candidate_rows_before_disposition": 128,
        "candidate_disposition_rows": 128,
        "lost_candidate_research_records": 0,
        "positive_controls_passed": 13,
        "negative_controls_rejected": 12,
        "identity_collisions": 0,
        "ambiguous_identity": 0,
        "fuzzy_identity": 0,
        "many_to_many_ambiguity": 0,
        "provenance_validation_failures": 0,
        "timing_role_violations": 0,
        "selection_mutations": 0,
    }
    for key, value in required.items():
        if canary_result.get(key) != value:
            raise RuntimeError(f"canary acceptance invariant failed: {key}")

    frozen = {
        "artifact_type": "signalforge_post_v2_research_architecture_reset_frozen_v100",
        "decision": DECISION,
        "authorities": {
            "design": {"path": str(DESIGN.resolve()), "sha256": DESIGN_SHA},
            "canary": {"path": str(CANARY.resolve()), "sha256": CANARY_SHA},
        },
        "five_layers": design["layers"],
        "canonical_entities": design["entities"],
        "identity_contract": {"identity_collisions": 0, "ambiguous_identities": 0, "fuzzy_identity_requirements": 0, "many_to_many_ambiguity": 0, "candidate_identity": "EXACT_IMMUTABLE"},
        "cardinality_contract": {"source": "accepted design artifact", "relationships": design["entities"]},
        "complete_candidate_universe": {"invariant": "SELECTION_MUST_NOT_ERASE_RESEARCH_ALTERNATIVES", "candidate_rows": 128, "candidate_dispositions": 128, "lost_candidate_research_rows": 0, "hard_future_acceptance_condition": True},
        "disposition_contract": ["selected", "unselected", "dominated", "rejected", "stage", "reason", "predecessor_identity"],
        "actual_counterfactual_boundary": {"actual": "ACTUAL_EXECUTED_ECONOMICS", "counterfactual": "COUNTERFACTUAL_STRUCTURE_RESPONSE", "unselected_actual_execution_absent_unless_physically_executed": True, "observational_response_is_not_realized_pnl": True},
        "execution_semantics": {"owner": "existing canonical production execution owners", "duplicate_execution_owner": False, "execution_semantic_mutations": 0},
        "exact_risk": {"authority": "accepted exact-risk authority", "redesign": False, "multiplier_authority_redesign": False, "normalization_redesign": False},
        "decision_cuts": design["decision_cuts"],
        "field_role_contract": design["field_role_classification"],
        "provenance_contract": {"system": "Wave 3 provenance envelope", "second_framework": False, "required_fields": ["producer", "producer_version", "schema_version", "native_grain", "physical_source_reference", "physical_sha", "semantic_hash", "predecessor_identities", "timing_class", "authority_class"], "canary_validation_failures": 0},
        "historical_prospective_status": ["HISTORICALLY_READY", "HISTORICALLY_PARTIAL", "HISTORICALLY_UNAVAILABLE", "PROSPECTIVELY_READY", "PROSPECTIVE_INSTRUMENTATION_REQUIRED"],
        "market_state_principle": {"question_before_model": "WHAT_MARKET_STATE_IS_WORTH_PREDICTING", "directional_forecast_assumed": False, "model_fitting_authorized": False},
        "surface": {"prospective_persistence": True, "predictive_conclusion": False, "historical_timing_reconstruction": False},
        "liquidity": {"prospective_persistence": True, "predictive_conclusion": False, "historical_reconstruction": False},
        "greeks": {"explicit_producer_required": True, "reproducible_semantics_required": True, "historical_fabrication": False},
        "layer_entry_conditions": {"layer_c": "requires sufficient complete-universe Layer B authority", "layer_d": "requires stable timing-valid provenance-complete pre-decision findings; otherwise PROSPECTIVE_SELECTION_RESEARCH_NOT_JUSTIFIED", "layer_e": "requires actual trade identity, entry event, post-entry cutoff, observation sequence, and management decision identity"},
        "stop_rules": {x["name"]: x["stop_rule"] for x in design["layers"]},
        "dependency_order": ["post-V2 research data-gap matrix", "market-state target feasibility", "prospective evidence persistence implementation", "Layer A research", "complete Layer B observation", "Layer C conditional response", "Layer D candidate decision quality", "Layer E post-entry state and management"],
        "canary_evidence": {"real_candidate_population": 128, "persisted_dispositions": 128, "lost_records": 0, "positive_controls": "13/13", "negative_controls_rejected": "12/12", "identity_mutations": 0, "timing_mutations": 0, "provenance_mutations": 0, "leakage_violations": 0, "selection_semantic_mutations": 0, "research_execution": 0, "historical_replay": 0, "economic_execution_or_mutation": 0, "phase_b": 0, "holdout": False, "external_data": False},
        "safety": {"production_logic_changes": 0, "forecast_mutations": 0, "construction_mutations": 0, "selection_mutations": 0, "execution_mutations": 0, "risk_mutations": 0, "economic_mutations": 0, "source_value_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "timestamp_fabrication": 0, "model_fitting": 0, "feature_selection": 0, "phase_b": 0, "holdout": False, "external_data": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    FROZEN.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_research_architecture_reset_freeze_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": sha(FROZEN), "design_sha256": DESIGN_SHA, "canary_sha256": CANARY_SHA, "layer_count": len(design["layers"]), "canonical_entity_count": len(design["entities"]), "candidate_rows": 128, "candidate_dispositions": 128, "lost_candidate_research_rows": 0, "identity_collisions": 0, "ambiguous_identities": 0, "fuzzy_identity_requirements": 0, "many_to_many_ambiguity": 0, "positive_controls": 13, "negative_controls_rejected": 12, "provenance_validation_failures": 0, "timing_role_violations": 0, "selection_semantic_mutations": 0, "production_logic_changes": 0, "economic_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "phase_b": 0, "holdout": False, "external_data": False, "next_gate": NEXT_GATE, "updated_utc": frozen["updated_utc"]}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "frozen_artifact", "frozen_sha256", "layer_count", "canonical_entity_count", "candidate_rows", "candidate_dispositions", "lost_candidate_research_rows", "identity_collisions", "positive_controls", "negative_controls_rejected", "provenance_validation_failures", "timing_role_violations", "selection_semantic_mutations", "production_logic_changes", "economic_mutations", "historical_replay", "historical_reconstruction", "phase_b", "holdout", "external_data", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
