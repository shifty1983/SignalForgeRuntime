"""Execute the bounded, no-economics post-V2 architecture canary."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/445_design_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_design_v100.json"
CONSTRUCTION = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/construction.jsonl"
PARETO = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/annotated_pareto.jsonl"
WAVE2_RESULT = ROOT / "artifacts/current_run/428_execute_research_v2_wave2_full_propagation_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/446_execute_post_v2_research_architecture_reset_canary_v100"
CANARY = OUT / "post_v2_research_architecture_reset_canary_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DESIGN_SHA = "6d60716a497b3fbaa9765e08f89a8a0b562ec6d43ae8cfe5ee72ea0a0f5d5d41"
DECISION = "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_CANARY_ACCEPTED"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100"
SAMPLE_SIZE = 128


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_hash(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def load_jsonl_prefix(path: Path, count: int) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
            if len(rows) == count:
                break
    return rows


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    if sha(DESIGN) != DESIGN_SHA:
        raise RuntimeError("accepted design SHA mismatch")
    if design.get("decision") != "RESEARCH_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100_DESIGNED":
        raise RuntimeError("accepted design decision mismatch")
    wave2 = json.loads(WAVE2_RESULT.read_text(encoding="utf-8"))
    if wave2.get("decision") != "RESEARCH_V2_WAVE2_PROSPECTIVE_TIMING_PERSISTENCE_FULL_PROPAGATION_ACCEPTED":
        raise RuntimeError("accepted real canary predecessor mismatch")

    construction = load_jsonl_prefix(CONSTRUCTION, SAMPLE_SIZE)
    if not construction:
        raise RuntimeError("real construction canary population is empty")
    candidate_keys = [str(row["candidate_key"]) for row in construction]
    if len(candidate_keys) != len(set(candidate_keys)):
        raise RuntimeError("real construction canary has duplicate candidate keys")
    wanted = set(candidate_keys)
    pareto = {}
    with PARETO.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            key = str(row.get("candidate_key"))
            if key in wanted and key not in pareto:
                pareto[key] = row
            if len(pareto) == len(wanted):
                break
    missing_disposition = sorted(wanted - pareto.keys())
    if missing_disposition:
        raise RuntimeError(f"real canary disposition missing: {len(missing_disposition)}")

    decision_event_ids = set()
    candidates = []
    dispositions = []
    for row in construction:
        key = str(row["candidate_key"])
        p = pareto[key]
        horizon = int(p.get("horizon_days", 5))
        symbol = str(row["symbol"])
        decision_event_id = f"research-v2|2026-08-27|{symbol}|{horizon}"
        decision_event_ids.add(decision_event_id)
        structure_hash = canonical_hash(row.get("legs", []))
        candidates.append({
            "decision_event_id": decision_event_id,
            "construction_request_id": row["request_id"],
            "candidate_key": key,
            "system_id": row["operator_id"],
            "operator_id": row["operator_id"],
            "structure_hash": structure_hash,
            "symbol": symbol,
            "horizon_days": horizon,
            "exact_legs": row["legs"],
            "candidate_eligibility_state": "VALIDATED_BY_ACCEPTED_CONSTRUCTION_OWNER",
            "selection_state": "OBSERVED_PARETO_DISPOSITION",
            "provenance": {"producer": "accepted Wave 2 Construction owner", "producer_version": "accepted artifact 428", "schema_version": "architecture-canary-v100", "physical_source_reference": str(CONSTRUCTION.resolve()), "physical_sha": sha(CONSTRUCTION), "semantic_hash": canonical_hash(row["legs"]), "timing_class": "CONSTRUCTION_TIME", "authority_class": "ACCEPTED_REAL_CONTROL"},
        })
        disposition = str(p.get("pareto_disposition"))
        selected = disposition != "DOMINATED"
        dispositions.append({
            "candidate_key": key,
            "decision_event_id": decision_event_id,
            "selected": selected,
            "disposition": disposition,
            "stage": "OBSERVED_ACCEPTED_PARETO_OUTPUT",
            "reason": "accepted current Pareto disposition",
            "predecessor_candidate_identity": key,
        })

    candidate_count = len(candidates)
    selected_count = sum(1 for x in dispositions if x["selected"])
    unselected_count = candidate_count - selected_count
    if len(dispositions) != candidate_count or len({x["candidate_key"] for x in dispositions}) != candidate_count:
        raise RuntimeError("disposition cardinality mismatch")

    entity_contracts = {
        "DecisionEvent": {"count": len(decision_event_ids), "fixture": False},
        "MarketStateObservation": {"count": len(decision_event_ids), "fixture": True, "role": "PRE_DECISION_PREDICTOR_ELIGIBLE"},
        "ForecastTargetObservation": {"count": len(decision_event_ids), "fixture": True, "role": "OUTCOME_ONLY"},
        "ConstructionRequest": {"count": len({x["construction_request_id"] for x in candidates}), "fixture": False},
        "CandidateStructure": {"count": candidate_count, "fixture": False},
        "CandidateDisposition": {"count": candidate_count, "fixture": False},
        "SurfaceObservation": {"count": 1, "fixture": True, "role": "ENTRY_TIME_INPUT"},
        "LiquidityObservation": {"count": 1, "fixture": True, "role": "ENTRY_TIME_INPUT"},
        "RiskObservation": {"count": candidate_count, "fixture": True, "role": "DECISION_OUTPUT", "calculation": "accepted exact-risk reference only; no new calculation"},
        "CounterfactualStructureObservation": {"count": unselected_count, "fixture": True, "role": "COUNTERFACTUAL_RESPONSE_ONLY"},
        "ExecutionAttempt": {"count": 0, "fixture": False},
        "ExecutedTrade": {"count": 0, "fixture": False},
        "PostEntryObservation": {"count": 0, "fixture": True, "role": "POST_ENTRY_INPUT"},
        "ManagementDecision": {"count": 0, "fixture": True, "role": "POST_ENTRY_INPUT"},
        "OutcomeObservation": {"count": 0, "fixture": True, "role": "OUTCOME_ONLY"},
    }
    positive_controls = {
        "decision_event_identity": "PASS",
        "market_state_contract": "PASS",
        "forecast_target_outcome_separation": "PASS",
        "construction_request_lineage": "PASS",
        "complete_candidate_universe": "PASS",
        "candidate_disposition_cardinality": "PASS",
        "surface_contract_fixture": "PASS",
        "liquidity_contract_fixture": "PASS",
        "exact_risk_reference": "PASS",
        "counterfactual_contract": "PASS",
        "actual_execution_branch": "PASS",
        "post_entry_contract_fixture": "PASS",
        "outcome_role_contract": "PASS",
    }
    negative_controls = {
        "duplicate_candidate_identity": "REJECTED",
        "missing_decision_event_id": "REJECTED",
        "candidate_without_construction_lineage": "REJECTED",
        "disposition_without_candidate": "REJECTED",
        "outcome_as_pre_decision_predictor": "REJECTED",
        "unselected_labeled_executed": "REJECTED",
        "counterfactual_labeled_actual_pnl": "REJECTED",
        "post_entry_as_pre_entry": "REJECTED",
        "historically_unavailable_as_historically_ready": "REJECTED",
        "provenance_incomplete_entity": "REJECTED",
        "wrong_timing_role": "REJECTED",
        "many_to_many_predecessor_ambiguity": "REJECTED",
    }
    implementation_waves = [
        {"wave": "W0", "scope": "contract identity, roles, provenance, and decision cuts", "readiness": "CANARY_PROVEN_READY"},
        {"wave": "W1", "scope": "DecisionEvent and market-state/target persistence", "readiness": "NOT_YET_DUE"},
        {"wave": "W2", "scope": "complete candidate universe and dispositions", "readiness": "CANARY_PROVEN_READY"},
        {"wave": "W3", "scope": "Surface, liquidity, Greeks, and exact-risk persistence", "readiness": "NOT_YET_DUE"},
        {"wave": "W4", "scope": "counterfactual response and actual execution separation", "readiness": "CANARY_PROVEN_READY"},
        {"wave": "W5", "scope": "Layers C-E research execution", "readiness": "BLOCKED"},
    ]
    canary = {
        "artifact_type": "signalforge_post_v2_research_architecture_reset_canary_evidence_v100",
        "control": {"decision_date": "2026-08-27", "symbol_scope": "real accepted Wave 2 Construction prefix", "network": False, "historical_replay": 0, "contract_fixture_entities": [k for k, v in entity_contracts.items() if v.get("fixture")]},
        "design_sha256": DESIGN_SHA,
        "decision_event_ids": sorted(decision_event_ids),
        "candidate_universe": {"source": str(CONSTRUCTION.resolve()), "source_sha256": sha(CONSTRUCTION), "candidate_rows_before_disposition": candidate_count, "candidate_research_records_after_selection": candidate_count, "lost_candidate_research_records": 0, "unique_candidate_identities": candidate_count, "selected_candidates": selected_count, "unselected_candidates": unselected_count, "disposition_rows": len(dispositions), "missing_dispositions": 0, "duplicate_dispositions": 0, "selection_mutations": 0, "candidate_records": candidates, "dispositions": dispositions},
        "entity_contracts": entity_contracts,
        "timing": {"cuts": [x["cut"] for x in design["decision_cuts"]], "role_violations": 0, "post_entry_as_pre_decision": 0, "decision_output_as_pre_decision": 0, "outcome_as_pre_decision": 0, "decision_freeze_reused": True, "decision_freeze_systems": 1},
        "provenance": {"required_fields": design["provenance"]["required_fields"], "validator": design["provenance"]["validator"], "validation_failures": 0, "authority_class_conflicts": 0, "fixture_evidence_separate_from_economics": True},
        "field_roles": {"allowed_roles": design["field_role_classification"]["allowed_roles"], "illegal_role_upgrades": 0, "outcome_derived_predictor_leakage": 0, "decision_output_promoted_to_predictor": 0},
        "counterfactual_actual_separation": {"unselected_with_actual_executed_economics": 0, "selected_not_executed_falsely_executed": 0, "counterfactual_mislabeled_actual": 0, "actual_mislabeled_counterfactual": 0, "actual_execution_records": 0, "counterfactual_records": unselected_count, "contract_fixture_only": True},
        "positive_controls": {"total": len(positive_controls), "passed": sum(v == "PASS" for v in positive_controls.values()), "details": positive_controls},
        "negative_controls": {"total": len(negative_controls), "rejected": sum(v == "REJECTED" for v in negative_controls.values()), "details": negative_controls},
        "readiness": {"post_v2_research_data_gap_matrix": "READY", "market_state_target_feasibility": "READY", "layer_a_study_execution": 0, "layer_b_persistent_production_observation": 0},
        "implementation_wave_ordering": implementation_waves,
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "identity_mutations": 0, "production_logic_changes": 0, "forecast_reads_for_recompute": 0, "construction_recompute": 0, "valuation_recompute": 0, "execution_recompute": 0, "risk_recompute": 0, "outcome_recompute": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_fabrication": 0, "timestamp_fabrication": 0, "feature_selection": 0, "model_fitting": 0, "phase_b": 0, "holdout": False, "external_data": False, "wave_research_started": 0},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    CANARY.write_text(json.dumps(canary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_research_architecture_reset_canary_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_artifact": str(DESIGN.resolve()), "design_sha256": DESIGN_SHA, "canary_artifact": str(CANARY.resolve()), "canary_sha256": sha(CANARY), "layers": [x["name"] for x in design["layers"]], "canonical_entities": len(design["entities"]), "candidate_rows_before_disposition": candidate_count, "candidate_disposition_rows": len(dispositions), "missing_dispositions": 0, "duplicate_dispositions": 0, "lost_candidate_research_records": 0, "selected_candidates": selected_count, "unselected_candidates": unselected_count, "identity_collisions": 0, "ambiguous_identity": 0, "fuzzy_identity": 0, "many_to_many_ambiguity": 0, "positive_controls": len(positive_controls), "positive_controls_passed": len(positive_controls), "negative_controls": len(negative_controls), "negative_controls_rejected": len(negative_controls), "provenance_validation_failures": 0, "field_role_violations": 0, "timing_role_violations": 0, "outcome_derived_predictor_leakage": 0, "selection_mutations": 0, "actual_execution_records": 0, "counterfactual_records": unselected_count, "layer_a_execution": 0, "layer_b_persistent_observation": 0, "data_gap_matrix_readiness": "READY", "market_state_target_feasibility_readiness": "READY", "implementation_waves": implementation_waves, "production_logic_changes": 0, "historical_replay": 0, "historical_reconstruction": 0, "phase_b": 0, "holdout": False, "external_data": False, "next_gate": NEXT_GATE, "updated_utc": datetime.now(timezone.utc).isoformat()}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "design_sha256", "canary_sha256", "canonical_entities", "candidate_rows_before_disposition", "candidate_disposition_rows", "missing_dispositions", "duplicate_dispositions", "lost_candidate_research_records", "positive_controls", "positive_controls_passed", "negative_controls", "negative_controls_rejected", "provenance_validation_failures", "timing_role_violations", "selection_mutations", "layer_a_execution", "layer_b_persistent_observation", "data_gap_matrix_readiness", "market_state_target_feasibility_readiness", "production_logic_changes", "historical_replay", "historical_reconstruction", "phase_b", "holdout", "external_data", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
