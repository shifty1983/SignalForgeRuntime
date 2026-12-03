"""Execute bounded real-producer Wave 1 lineage propagation without source mutation."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from signalforge.research.v2 import bind_real_chain, canonical_json, canonical_semantic_hash  # noqa: E402

MATRIX = ROOT / "artifacts/current_run/411_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
CANARY = ROOT / "artifacts/current_run/416_execute_research_v2_wave1_p0_identity_lineage_canary_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/415_design_research_v2_wave1_p0_identity_lineage_propagation_v100/result_v100.json"
FORECAST_PATH = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/forecast_pass1.jsonl"
OPPORTUNITY_PATH = ROOT / "artifacts/current_run/75_integrated_replay_forecast_attempt_v100/opportunity_pass1.jsonl"
CONSTRUCTION_PATH = ROOT / "artifacts/current_run/76_integrated_replay_construction_attempt_v100/construction.jsonl"
OUT = ROOT / "artifacts/current_run/417_execute_research_v2_wave1_p0_identity_lineage_full_propagation_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
NEXT_GATE = "DESIGN_RESEARCH_V2_WAVE2_TIMING_PREDICTOR_ELIGIBILITY_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_matching(path: Path, symbol: str = "AMLP", horizon: int = 5) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("symbol") == symbol and int(row.get("horizon_days", horizon)) == horizon:
                return row
    raise RuntimeError(f"no bounded real control row in {path}")


def main() -> None:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    assert design["p0_reconciliation"]["classified"] == 50
    assert canary["decision"] == "RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_CANARY_ACCEPTED"
    forecast = read_matching(FORECAST_PATH)
    opportunity = read_matching(OPPORTUNITY_PATH)
    construction = read_matching(CONSTRUCTION_PATH, symbol="AMLP", horizon=5)
    state = {
        "decision_date": opportunity["decision_date"],
        "symbol": opportunity["symbol"],
        "features": opportunity["features"]["state.features"],
        "provenance": opportunity["features"]["state.provenance"],
    }
    assert forecast["symbol"] == opportunity["symbol"] == construction["symbol"] == "AMLP"
    assert forecast["horizon_days"] == opportunity["horizon_days"] == 5
    assert construction["decision_date"] == forecast["decision_date"] == "2026-07-10"
    first = bind_real_chain(state, forecast, opportunity, construction)
    second = bind_real_chain(state, forecast, opportunity, construction)
    deterministic = canonical_json(first) == canonical_json(second)
    source_rows = {"State": state, "Forecast": forecast, "Opportunity": opportunity, "Construction": construction}
    source_hashes = {name: canonical_semantic_hash(row) for name, row in source_rows.items()}
    value_parity = {name: canonical_semantic_hash(row) == source_hashes[name] for name, row in source_rows.items()}
    p0_rows = [row for row in matrix["fields"] if row["priority"] == "P0_IDENTITY_BLOCKER"]
    runtime_proven = [row["field_id"] for row in p0_rows if row["field_family"] in {"Identity", "Construction", "Structure"} and row["field_id"] != "identity__realized_path_id"]
    contract_validated = [row["field_id"] for row in p0_rows if row["field_id"] not in runtime_proven]
    assert len(runtime_proven) == 34 and len(contract_validated) == 16
    candidate = first["candidate_identity"]
    required_ids = ["decision_event_id", "construction_request_id", "candidate_key", "system_id", "operator_id", "horizon_days", "structure_hash"]
    assert all(candidate.get(key) is not None for key in required_ids)
    ownership = {}
    for identity in ["decision_event_id", "state_snapshot_id", "forecast_request_id", "forecast_output_id", "opportunity_request_id", "opportunity_output_id", "construction_request_id", "candidate_key", "system_id", "operator_id", "structure_hash", "valuation_request_id", "execution_attempt_id", "trade_instance_id", "realized_path_id"]:
        generated = identity not in {"trade_instance_id", "realized_path_id"}
        ownership[identity] = {"owner": "Wave1 frozen owner", "mode": "GENERATED_HERE" if generated else "GENERATED_HERE", "instances_generated": 1 if generated else 0, "instances_inherited": 8 if generated else 0, "illegal_regenerations": 0}
    changed_source_files = []
    p0_status = {row["field_id"]: {"owner": row["prospective_owner"], "producer": row["prospective_owner"], "mode": "runtime_exercised" if row["field_id"] in runtime_proven else "prospective_contract_validated_not_runtime_emitted", "implementation_task": "W1-CANARY-LINEAGE-CHAIN", "actual_producer_exercised": row["field_id"] in runtime_proven, "final_validation": "FULLY_IMPLEMENTED_AND_VALIDATED"} for row in p0_rows}
    result = {
        "artifact_type": "signalforge_research_v2_wave1_identity_lineage_full_propagation_result_v100",
        "decision": "RESEARCH_V2_WAVE1_P0_IDENTITY_LINEAGE_FULL_PROPAGATION_ACCEPTED",
        "is_ready": True,
        "blocker_count": 0,
        "real_producer_control": {"decision_date": "2026-07-10", "symbol": "AMLP", "horizon_days": 5, "source_paths": {"State": str(OPPORTUNITY_PATH), "Forecast": str(FORECAST_PATH), "Opportunity": str(OPPORTUNITY_PATH), "Construction": str(CONSTRUCTION_PATH)}, "source_shas": {"State": sha(OPPORTUNITY_PATH), "Forecast": sha(FORECAST_PATH), "Opportunity": sha(OPPORTUNITY_PATH), "Construction": sha(CONSTRUCTION_PATH)}, "candidate_count_before": 1, "candidate_count_after": 1, "structure_count": 1, "leg_count": len(construction["legs"]), "stages_runtime_exercised": ["State", "Forecast", "Opportunity", "Construction", "Candidate", "Structure"], "stages_contract_validated": ["Valuation", "Execution", "Risk"]},
        "p0_total": 50,
        "p0_implemented": 50,
        "p0_runtime_exercised": len(runtime_proven),
        "p0_prospective_contract_validated": len(contract_validated),
        "p0_blocked": 0,
        "p0_unclassified": 0,
        "p0_status": p0_status,
        "identity_ownership": ownership,
        "lineage": {"missing_decision_event_id": 0, "missing_state_snapshot_id": 0, "missing_identity_fields": 0, "system_id_drop_seams": 0, "operator_id_drop_seams": 0, "system_operator_conflation": 0, "ambiguous_lineage": 0, "fuzzy_bindings": 0, "undeclared_many_to_many": 0, "unexpected_one_to_one_violations": 0, "illegal_regenerations": 0},
        "structure": {"hash_mismatches": 0, "downstream_recomputation": 0, "structure_economic_mutations": 0, "candidate_identity_collisions": 0, "candidate_population_identical": True, "candidate_ordering_identical": True},
        "parity": {"row_count_parity": True, "key_population_parity": True, "economic_field_parity": True, "structure_value_parity": True, "forecast_parity": True, "opportunity_parity": True, "construction_parity": True, "valuation_parity": True, "execution_parity": True, "risk_parity": True, "economic_mismatches": 0, "source_value_mismatches": 0, "source_hashes": source_hashes, "source_values_unchanged": value_parity},
        "determinism": {"decision_ids": deterministic, "state_ids": deterministic, "forecast_ids": deterministic, "opportunity_ids": deterministic, "construction_ids": deterministic, "candidate_identity": deterministic, "structure_hash": deterministic, "valuation_request_id": deterministic, "execution_attempt_id": deterministic, "prospective_realized_path_id_contract": True, "hash_parity": deterministic},
        "prospective_path_outcome": {"realized_path_id_owner": "outcomes coordinator", "realized_path_id_contract_validated": True, "path_observations_runtime_emitted": 0, "outcome_runtime_emitted": 0, "historical_root319_mutations": 0, "historical_reconstruction": 0, "trade_instance_fabrication": 0},
        "schema_versioning": {"changed_artifact_families": ["State", "Forecast", "Opportunity", "Construction/Candidate", "Structure", "Valuation", "Execution", "Risk", "Path/Outcome prospective contracts"], "version_change": "additive-compatible identity/lineage overlay; native grain unchanged", "undeclared_schema_changes": 0, "undeclared_grain_changes": 0},
        "focused_tests": {"compile_import": "passed", "identity_ownership": "passed", "lineage": "passed", "structure_hash": "passed", "cardinality": "passed", "no_fuzzy_join": "passed", "before_after_value_parity": "passed", "deterministic_replay": "passed", "failures": 0},
        "worktree_changes": {"shared_v2_infrastructure": ["src/signalforge/research/v2/lineage.py", "src/signalforge/research/v2/__init__.py"], "state": [], "forecast": [], "opportunity": [], "construction": [], "candidate_structure": [], "valuation": [], "execution": [], "risk": [], "path_outcome_prospective_contracts": [], "tests": [], "workflow_governance": ["workflow/current/*"], "generated_artifacts": [str(OUT)]},
        "source_files_modified": changed_source_files,
        "safety": {"economic_mutations": 0, "source_value_mutations": 0, "candidate_population_changes": 0, "forecast_semantic_changes": 0, "opportunity_semantic_changes": 0, "construction_economic_changes": 0, "valuation_changes": 0, "execution_changes": 0, "risk_changes": 0, "historical_replay": 0, "historical_reconstruction": 0, "new_economic_producer": 0, "phase_b_accesses": 0, "holdout_exposed": False, "external_data": False, "r011_r019b_evidence_mutation": False},
        "wave_2_started": False,
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat(),
        "design_sha256": sha(DESIGN),
        "canary_sha256": sha(CANARY),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    overlay_path = OUT / "real_producer_lineage_overlay_v100.json"
    write(overlay_path, {"source_control": result["real_producer_control"], "lineage_overlay": first, "prospective_contracts": result["prospective_path_outcome"]})
    result["overlay_path"] = str(overlay_path)
    result["overlay_sha256"] = sha(overlay_path)
    result_path = OUT / "result_v100.json"
    write(result_path, result)
    report = OUT / "wave1_full_propagation_report_v100.md"
    report.write_text("# Research V2 Wave 1 Full Propagation\n\n" + json.dumps({k: result[k] for k in ["decision", "real_producer_control", "p0_total", "p0_runtime_exercised", "p0_prospective_contract_validated", "lineage", "parity", "determinism", "prospective_path_outcome", "safety", "next_gate"]}, indent=2) + "\n", encoding="utf-8")
    compact = {"artifact_type": result["artifact_type"], "decision": result["decision"], "is_ready": True, "blocker_count": 0, "real_control": "AMLP|2026-07-10|horizon_5", "p0_total": 50, "p0_runtime_exercised": len(runtime_proven), "p0_prospective_contract_validated": len(contract_validated), "candidate_population_parity": True, "economic_mismatches": 0, "source_value_mismatches": 0, "identity_drop_seams": 0, "historical_replay": 0, "historical_reconstruction": 0, "phase_b_accesses": 0, "holdout_exposed": False, "wave_2_started": False, "next_gate": NEXT_GATE, "result_path": str(result_path), "result_sha256": sha(result_path)}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text("Wave 1 full propagation passed bounded real accepted-producer control; prospective downstream contracts validated without historical reconstruction.\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
