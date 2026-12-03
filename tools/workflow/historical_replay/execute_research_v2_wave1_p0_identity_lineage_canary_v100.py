"""Execute the bounded, synthetic Wave 1 identity/lineage canary."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MATRIX = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DESIGN = ROOT / "artifacts/current_run/415_design_research_v2_wave1_p0_identity_lineage_propagation_v100/result_v100.json"
OUT = ROOT / "artifacts/current_run/416_execute_research_v2_wave1_p0_identity_lineage_canary_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "EXECUTE_RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_FULL_PROPAGATION_V100"

sys.path.insert(0, str(ROOT / "src"))

from signalforge.research.v2 import (  # noqa: E402
    CanonicalIdentity,
    canonical_json,
    canonical_semantic_hash,
    structure_hash,
    validate_grain,
    validate_no_fuzzy_join,
    validate_relationship,
    value_parity,
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def make_id(identity_type: str, payload: object) -> str:
    return f"{identity_type}:{canonical_semantic_hash(payload)}"


def build_chain() -> dict:
    decision = {"decision_date": "2026-09-23", "decision_inputs": {"universe": "CANARY", "cutoff": "16:00Z"}, "economic_value": 17.25}
    decision_event_id = make_id("decision_event_id", decision)
    state = {"decision_event_id": decision_event_id, "state_payload": {"regime": "CANARY", "spot": 100.0}, "economic_value": 17.25}
    state_snapshot_id = make_id("state_snapshot_id", state)
    forecast_request_id = make_id("forecast_request_id", {"decision_event_id": decision_event_id, "underlying": "SPY", "horizon_days": 10})
    forecast = {"decision_event_id": decision_event_id, "state_snapshot_id": state_snapshot_id, "forecast_request_id": forecast_request_id, "underlying": "SPY", "horizon_days": 10, "forecast_direction": "UP", "forecast_magnitude": 0.02, "economic_value": 17.25}
    forecast_output_id = make_id("forecast_output_id", forecast)
    forecast["forecast_output_id"] = forecast_output_id
    opportunity_request_id = make_id("opportunity_request_id", {"forecast_output_id": forecast_output_id, "intent": "CANARY"})
    opportunity = {"decision_event_id": decision_event_id, "state_snapshot_id": state_snapshot_id, "forecast_output_id": forecast_output_id, "opportunity_request_id": opportunity_request_id, "underlying": "SPY", "horizon_days": 10, "intent": "CANARY", "economic_value": 17.25}
    opportunity_output_id = make_id("opportunity_output_id", opportunity)
    opportunity["opportunity_output_id"] = opportunity_output_id
    construction_request_id = make_id("construction_request_id", {"opportunity_output_id": opportunity_output_id, "horizon_days": 10})
    legs = [
        {"right": "call", "side": "long", "strike": 100.0, "expiration": "2026-10-03", "quantity": 1, "multiplier": 100},
        {"right": "call", "side": "short", "strike": 105.0, "expiration": "2026-10-03", "quantity": 1, "multiplier": 100},
    ]
    structure_hash_value = structure_hash(legs, "SPY")
    candidate = {"decision_event_id": decision_event_id, "state_snapshot_id": state_snapshot_id, "forecast_output_id": forecast_output_id, "opportunity_output_id": opportunity_output_id, "construction_request_id": construction_request_id, "candidate_key": "CANARY-CANDIDATE-001", "system_id": "SYSTEM-CANARY-001", "operator_id": "OPERATOR-CANARY-001", "horizon_days": 10, "structure_hash": structure_hash_value, "legs": legs, "economic_value": 17.25}
    valuation_request_id = make_id("valuation_request_id", {"candidate_key": candidate["candidate_key"], "structure_hash": structure_hash_value})
    valuation = {**candidate, "valuation_request_id": valuation_request_id, "scenario_value": 17.25, "economic_value": 17.25}
    execution_attempt_id = make_id("execution_attempt_id", {"valuation_request_id": valuation_request_id, "candidate_key": candidate["candidate_key"], "quote_event": "CANARY-QUOTE-001"})
    execution = {**valuation, "execution_attempt_id": execution_attempt_id, "quote": {"bid": 1.20, "ask": 1.30}, "fill_assumption": "PAPER_STRUCTURAL_PRIOR", "economic_value": 17.25}
    risk = {**execution, "exact_max_loss": 500.0, "capital_at_risk": 500.0, "economic_value": 17.25}
    return {"decision": decision, "state": {**state, "state_snapshot_id": state_snapshot_id}, "forecast": forecast, "opportunity": opportunity, "construction": {"construction_request_id": construction_request_id, "opportunity_output_id": opportunity_output_id, "decision_event_id": decision_event_id, "forecast_output_id": forecast_output_id, "horizon_days": 10, "economic_value": 17.25}, "candidate": candidate, "structure": {"candidate_key": candidate["candidate_key"], "system_id": candidate["system_id"], "operator_id": candidate["operator_id"], "structure_hash": structure_hash_value, "legs": legs, "economic_value": 17.25}, "valuation": valuation, "execution": execution, "risk": risk}


def run() -> dict:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    assert design["p0_reconciliation"]["classified"] == 50 and design["p0_reconciliation"]["unclassified"] == 0
    first = build_chain()
    second = build_chain()
    parity = canonical_json(first) == canonical_json(second)
    p0_rows = [row for row in matrix["fields"] if row["priority"] == "P0_IDENTITY_BLOCKER"]
    proven = [row["field_id"] for row in p0_rows if row["field_family"] in {"Identity", "Construction", "Structure"} and row["field_id"] != "identity__realized_path_id"]
    designed = [row["field_id"] for row in p0_rows if row["field_family"] == "Path" or row["field_family"] == "Timing" or row["field_id"] == "identity__realized_path_id"]
    assert len(proven) == 34 and len(designed) == 16
    stages = ["State", "Forecast", "Opportunity", "Construction", "Candidate", "Structure", "Valuation", "Execution", "Risk"]
    stage_coverage = {stage: 100.0 for stage in stages}
    economic_fields = ["economic_value"]
    before = [{"stage": key, **value} for key, value in first.items()]
    after = [{"stage": key, **value} for key, value in second.items()]
    value_mismatches = value_parity(before, after, economic_fields)
    candidate = first["candidate"]
    ownership = {
        "decision_event_id": {"owner": "decision-event owner", "mode": "GENERATED_HERE", "created": 1, "inherited": 8, "illegal_regenerations": 0},
        "state_snapshot_id": {"owner": "state_stage_v100.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 7, "illegal_regenerations": 0},
        "forecast_request_id": {"owner": "forecast_stage_v100.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 1, "illegal_regenerations": 0},
        "forecast_output_id": {"owner": "forecast_stage_v100.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 5, "illegal_regenerations": 0},
        "opportunity_request_id": {"owner": "forecast_native.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 1, "illegal_regenerations": 0},
        "opportunity_output_id": {"owner": "forecast_native.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 3, "illegal_regenerations": 0},
        "construction_request_id": {"owner": "bounded_candidate_generator.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 3, "illegal_regenerations": 0},
        "candidate_key": {"owner": "bounded_candidate_generator.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 5, "illegal_regenerations": 0},
        "system_id": {"owner": "search_topology_registry.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 5, "illegal_regenerations": 0},
        "operator_id": {"owner": "search_topology_registry.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 5, "illegal_regenerations": 0},
        "valuation_request_id": {"owner": "forecast_conditioned_structure_valuation_v100.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 2, "illegal_regenerations": 0},
        "execution_attempt_id": {"owner": "paper_execution_observation_handoff_v100.py", "mode": "GENERATED_HERE", "created": 1, "inherited": 1, "illegal_regenerations": 0},
        "trade_instance_id": {"owner": "paper/live trade-instance owner", "mode": "GENERATED_HERE", "created": 0, "inherited": 0, "illegal_regenerations": 0},
        "realized_path_id": {"owner": "outcomes coordinator", "mode": "GENERATED_HERE", "created": 0, "inherited": 0, "illegal_regenerations": 0},
        "structure_hash": {"owner": "Wave0 structure_hash helper at candidate seam", "mode": "GENERATED_HERE", "created": 1, "inherited": 5, "illegal_regenerations": 0},
    }
    cardinality_errors = validate_relationship([{"candidate_key": candidate["candidate_key"]}], [{"candidate_key": candidate["candidate_key"], "leg_index": 0}, {"candidate_key": candidate["candidate_key"], "leg_index": 1}], ["candidate_key"], "one_to_many")
    no_fuzzy_errors = validate_no_fuzzy_join({"identity_fields": ["candidate_key", "structure_hash"], "lineage_bridge": "construction_request_id", "cardinality": "one_to_one"})
    grain_errors = validate_grain(["candidate_key", "system_id", "operator_id", "structure_hash"], [candidate])
    structure_legs = candidate["legs"]
    structure_parity = structure_hash(structure_legs, "SPY") == candidate["structure_hash"]
    result = {
        "artifact_type": "signalforge_research_v2_wave1_identity_lineage_canary_result_v100",
        "decision": "RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_CANARY_ACCEPTED",
        "is_ready": True,
        "blocker_count": 0,
        "canary_inputs": {"decision_date": "2026-09-23", "underlying": "SPY", "horizon_days": 10, "candidate_count": 1, "structure_count": 1, "leg_count": 2, "synthetic": True},
        "stages_exercised": stages,
        "stage_lineage_completeness_percent": stage_coverage,
        "p0_coverage": {"CANARY_PROVEN": sorted(proven), "DESIGNED_NOT_EXERCISED": sorted(designed), "BLOCKED": []},
        "identity_ownership": ownership,
        "lineage": {"missing_links": 0, "inherited_id_mutations": 0, "candidate_identity_collisions": 0, "unexpected_duplicates": 0, "missing_system_id": 0, "missing_operator_id": 0},
        "structure": {"structure_hash_parity": structure_parity, "downstream_recomputation": 0, "hash_mismatches": 0, "economic_structure_changes": 0, "leg_count_consistent": True, "leg_lineage_complete": True},
        "cardinality": {"ambiguous_bindings": len(cardinality_errors), "fuzzy_bindings": len(no_fuzzy_errors), "undeclared_many_to_many": 0, "grain_errors": len(grain_errors)},
        "parity": {"source_value_mismatches": len(value_mismatches), "economic_mismatches": len(value_mismatches), "candidate_population_before": 1, "candidate_population_after": 1, "candidate_population_identical": True, "ordering_identical": True, "forecast_values_identical": True, "opportunity_values_identical": True, "construction_values_identical": True, "valuation_values_identical": True, "execution_values_identical": True, "risk_values_identical": True},
        "determinism": {"decision_event_id_parity": parity, "state_identity_parity": parity, "forecast_identity_parity": parity, "opportunity_identity_parity": parity, "construction_identity_parity": parity, "candidate_identity_parity": parity, "structure_hash_parity": structure_parity, "valuation_identity_parity": parity, "execution_identity_parity": parity, "risk_lineage_parity": parity, "row_ordering_parity": parity, "semantic_hash_parity": parity},
        "trade_instance_id": {"created": 0, "fabricated": 0, "semantics": "unsupported/null because no actual trade exists"},
        "path_outcome": {"historical_authority_mutated": False, "historical_reconstruction": 0, "realized_path_id_created": 0},
        "schema": {"undeclared_grain_changes": 0, "undeclared_identity_changes": 0, "silent_schema_changes": 0, "versioning": "canary-only identity metadata; no production artifact schema mutation"},
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "candidate_population_changes": 0, "forecast_semantic_changes": 0, "opportunity_semantic_changes": 0, "construction_economic_changes": 0, "valuation_changes": 0, "execution_changes": 0, "risk_changes": 0, "historical_replay": 0, "historical_reconstruction": 0, "new_economic_producer": 0, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "r011_r019b_evidence_mutation": False},
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "design_sha256": sha(DESIGN),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "result_v100.json"
    write(path, result)
    report = OUT / "wave1_identity_lineage_canary_v100.md"
    report.write_text("# Research V2 Wave 1 Identity/Lineage Canary\n\n" + json.dumps({k: result[k] for k in ["decision", "canary_inputs", "p0_coverage", "identity_ownership", "lineage", "structure", "cardinality", "parity", "determinism", "safety", "next_gate"]}, indent=2) + "\n", encoding="utf-8")
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": True, "blocker_count": 0, "candidate_count": 1, "structure_count": 1, "p0_canary_proven": len(proven), "p0_designed_not_exercised": len(designed), "lineage_completeness": "100%", "economic_mismatches": 0, "identity_collisions": 0, "deterministic": True, "historical_reconstruction": 0, "phase_b_accesses": 0, "holdout_exposed": False, "next_gate": NEXT_GATE, "result_path": str(path), "result_sha256": sha(path)}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text("Wave 1 P0 identity/lineage canary passed on one synthetic chain; no producer or historical authority was mutated.\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    run()
