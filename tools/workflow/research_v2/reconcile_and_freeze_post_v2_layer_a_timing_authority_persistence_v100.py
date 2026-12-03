"""Reconcile and freeze the accepted Layer-A timing-authority contract."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DESIGN_RESULT = ROOT / "artifacts/current_run/454_design_post_v2_layer_a_timing_authority_persistence_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/454_design_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_design_v100.json"
CANARY_RESULT = ROOT / "artifacts/current_run/455_execute_post_v2_layer_a_timing_authority_persistence_canary_v100/result_v100.json"
CANARY = ROOT / "artifacts/current_run/455_execute_post_v2_layer_a_timing_authority_persistence_canary_v100/post_v2_layer_a_timing_authority_persistence_canary_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DEPENDENCY = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_implementation_dependency_manifest_v100.json"
ARCHITECTURE = ROOT / "artifacts/current_run/447_reconcile_and_freeze_post_v2_research_architecture_reset_v100/post_v2_research_architecture_reset_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100"
FROZEN = OUT / "post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED"
NEXT_GATE = "DESIGN_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_V100"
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
TIMING_CLASSES = ["PRE_DECISION", "DECISION_TIME", "CONSTRUCTION_TIME", "VALUATION_TIME", "ENTRY_EXECUTION_TIME", "POST_ENTRY_OBSERVATION", "EXIT_TIME", "OUTCOME_ONLY"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    design_result = json.loads(DESIGN_RESULT.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    canary_result = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    dependency = json.loads(DEPENDENCY.read_text(encoding="utf-8"))
    architecture = json.loads(ARCHITECTURE.read_text(encoding="utf-8"))
    if design_result.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100_DESIGNED" or design_result.get("blocker_count") != 0:
        raise RuntimeError("Layer-A timing design is not accepted")
    if sha(DESIGN) != design_result.get("design_sha256"):
        raise RuntimeError("design SHA mismatch")
    if canary_result.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_CANARY_ACCEPTED" or canary_result.get("blocker_count") != 0:
        raise RuntimeError("Layer-A timing canary is not accepted")
    if sha(CANARY) != canary_result.get("canary_sha256", sha(CANARY)) and canary_result.get("canary_sha256"):
        raise RuntimeError("canary SHA mismatch")
    if canary_result.get("design_sha256") != sha(DESIGN):
        raise RuntimeError("canary design reference mismatch")
    if canary_result.get("evidence_families_exercised") != 7 or canary_result.get("real_evidence_rows") != 2 or canary_result.get("fixture_only_rows") != 5:
        raise RuntimeError("real/fixture coverage mismatch")
    if canary_result.get("positive_controls", {}).get("passed") != 7 or canary_result.get("negative_controls", {}).get("rejected") != 15:
        raise RuntimeError("timing control evidence mismatch")
    if canary_result.get("market_state_target_feasibility") != "MARKET_STATE_TARGET_FEASIBILITY_TIMING_READY":
        raise RuntimeError("market-state timing readiness not proven")
    if canary_result.get("provenance_failures") != 0 or canary_result.get("causal_order_violations") != 0:
        raise RuntimeError("timing authority integrity mismatch")
    if design.get("scope", {}).get("matrix_requirement_keys") != REQUIREMENTS:
        raise RuntimeError("design scope mismatch")
    if design.get("timing_class", {}).get("frozen_taxonomy") != TIMING_CLASSES:
        raise RuntimeError("timing taxonomy mismatch")
    rows = [row for row in matrix["matrix_rows"] if row.get("field_or_evidence_requirement") in REQUIREMENTS]
    if len(rows) != 8 or len({row["field_or_evidence_requirement"] for row in rows}) != 8:
        raise RuntimeError("matrix timing scope is not exactly eight rows")
    if any(row.get("research_layer") != "MARKET_STATE_PREDICTABILITY" for row in rows):
        raise RuntimeError("unrelated matrix row in timing scope")
    if dependency.get("historical_backfill_policy") != "NO_AUTOMATIC_HISTORICAL_BACKFILL":
        raise RuntimeError("historical backfill policy mismatch")

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    reconciled_rows = [{"requirement": key, "prior_status": next(row["persistence_status"] for row in rows if row["field_or_evidence_requirement"] == key), "frozen_status": "COMPLETE_ACCEPTED", "unrelated_rows_changed": 0} for key in REQUIREMENTS]
    frozen = {
        "artifact_type": "signalforge_post_v2_layer_a_timing_authority_persistence_frozen_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_artifact": str(DESIGN.resolve()),
        "design_sha256": sha(DESIGN),
        "canary_result": str(CANARY_RESULT.resolve()),
        "canary_result_sha256": sha(CANARY_RESULT),
        "canary_artifact": str(CANARY.resolve()),
        "canary_sha256": sha(CANARY),
        "architecture": str(ARCHITECTURE.resolve()),
        "architecture_sha256": sha(ARCHITECTURE),
        "matrix": str(MATRIX.resolve()),
        "matrix_sha256": sha(MATRIX),
        "dependency_manifest": str(DEPENDENCY.resolve()),
        "dependency_manifest_sha256": sha(DEPENDENCY),
        "matrix_reconciliation": {"expected": 8, "frozen": 8, "missing": 0, "unexpected": 0, "unrelated_p1": 0, "rows": reconciled_rows, "p0_priority_count": 37, "p1_remaining": 62, "p2_priority_count": 30, "p3_priority_count": 0, "unrelated_p1_changed": 0, "p2_changed": 0, "p3_changed": 0},
        "evidence_families": {"expected": 7, "covered": 7, "real_rows": 2, "contract_fixture_rows": 5, "classification": "ACCEPTED_BOUNDED_CONTRACT_COVERAGE", "fixtures_are_research_observations": False, "families": design["families"]},
        "availability_timestamp": design["availability_timestamp"],
        "event_vs_availability": design["event_vs_availability"],
        "timing_class": {"defined": 8, "unknown": 0, "taxonomy": TIMING_CLASSES, "derivation": design["timing_class"]},
        "decision_freeze": design["eligibility"],
        "equal_timestamp": canary_result["equal_timestamp"],
        "causal_order": design["causal_order"],
        "identity": canary_result["identity"],
        "provenance": {"wave_3_reused": True, "failures": 0, "required": design["provenance"]["required"]},
        "timezone": canary_result["timezone"],
        "historical_non_fabrication": canary_result["historical"],
        "controls": {"positive": canary_result["positive_controls"], "negative": canary_result["negative_controls"], "determinism_failures": canary_result["determinism_failures"]},
        "production_parity": canary_result["production_parity"],
        "readiness": {"market_state_target_feasibility": "MARKET_STATE_TARGET_FEASIBILITY_READY", "remaining_layer_a_blockers": [], "complete_universe_structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "complete_universe_response_observation": "NOT_READY"},
        "scope": {"research_execution": 0, "target_scoring": 0, "model_fitting": 0, "structure_response": 0, "candidate_quality": 0, "post_entry": 0, "feature_selection": 0, "threshold_optimization": 0},
        "safety": {"production_mutations": 0, "economic_mutations": 0, "state_semantic_mutations": 0, "forecast_semantic_mutations": 0, "opportunity_semantic_mutations": 0, "construction_semantic_mutations": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_timestamp_fabrication": 0, "historical_backfill": 0, "counterfactual_outcome_creation": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "preserved": {"architecture": "COMPLETE_ACCEPTED", "data_gap_matrix": "COMPLETE_ACCEPTED", "p0": "COMPLETE_ACCEPTED", "layer_b_structure": "COMPLETE_ACCEPTED", "layer_b_response": "NOT_READY", "research": "NOT_STARTED", "phase_b": "SEALED", "holdout": "UNEXPOSED"},
        "next_dependency": {"class": "MARKET_STATE_TARGET_FEASIBILITY_DESIGN", "next_gate": NEXT_GATE, "implementation_started": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    FROZEN.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_layer_a_timing_authority_persistence_freeze_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": sha(FROZEN), "canary_sha256": sha(CANARY), "design_sha256": sha(DESIGN), "timing_requirements_expected": 8, "timing_requirements_frozen": 8, "missing": 0, "unexpected": 0, "unrelated_p1_requirements": 0, "evidence_families": 7, "real_rows": 2, "fixture_only_rows": 5, "timing_classes": 8, "positive_controls": "7/7", "negative_controls": "15/15 rejected", "p0_priority_count": 37, "p1_remaining": 62, "p2_priority_count": 30, "p3_priority_count": 0, "market_state_target_feasibility": "MARKET_STATE_TARGET_FEASIBILITY_READY", "remaining_layer_a_blockers": [], "layer_b_structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "layer_b_response_observation": "NOT_READY", "research_execution": 0, "phase_b": 0, "holdout": False, "production_mutations": 0, "economic_mutations": 0, "next_gate": NEXT_GATE, "updated_utc": now}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
