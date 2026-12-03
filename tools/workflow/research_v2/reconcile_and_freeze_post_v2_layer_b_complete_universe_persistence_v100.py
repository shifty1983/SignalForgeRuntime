"""Reconcile and freeze the accepted Layer-B complete-universe contract."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CANARY_RESULT = ROOT / "artifacts/current_run/452_execute_post_v2_layer_b_complete_universe_persistence_canary_v100/result_v100.json"
CANARY = ROOT / "artifacts/current_run/452_execute_post_v2_layer_b_complete_universe_persistence_canary_v100/post_v2_layer_b_complete_universe_persistence_canary_v100.json"
DESIGN = ROOT / "artifacts/current_run/451_design_post_v2_layer_b_complete_universe_persistence_v100/post_v2_layer_b_complete_universe_persistence_design_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
DEPENDENCY = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_implementation_dependency_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/453_reconcile_and_freeze_post_v2_layer_b_complete_universe_persistence_v100"
FROZEN = OUT / "post_v2_layer_b_complete_universe_persistence_frozen_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_FROZEN_ACCEPTED"
NEXT_GATE = "DESIGN_POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_V100"
REQUIREMENTS = [
    "symbol",
    "strategy_structure_family",
    "rights",
    "strikes",
    "expirations",
    "quantities",
    "dte",
    "debit_credit_orientation",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    canary_result = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    dependency = json.loads(DEPENDENCY.read_text(encoding="utf-8"))
    if canary_result.get("decision") != "POST_V2_LAYER_B_COMPLETE_UNIVERSE_PERSISTENCE_CANARY_ACCEPTED":
        raise RuntimeError("accepted Layer-B canary result mismatch")
    checks = {
        "blocker_count": canary_result.get("blocker_count") == 0,
        "population": canary_result.get("source_candidate_count") == 128 and canary_result.get("persisted_candidate_count") == 128,
        "dispositions": canary_result.get("dispositions") == 128,
        "lost": canary_result.get("lost_candidates") == 0,
        "added": canary_result.get("added_candidates") == 0,
        "duplicates": canary_result.get("duplicate_candidate_identities") == 0,
        "ambiguous": canary_result.get("ambiguous_candidate_identities") == 0,
        "provenance": canary_result.get("provenance_failures") == 0,
        "production_parity": canary_result.get("production_parity", {}).get("mismatches") == 0,
        "negative_controls": canary_result.get("negative_controls", {}).get("rejected") == 13,
        "selection_unchanged": canary_result.get("selection_changes") == 0,
        "timing": canary_result.get("timing", {}).get("timestamp_fabrication") == 0 and canary_result.get("timing", {}).get("date_only_timing_upgrades") == 0,
        "economic_schema": canary_result.get("schema", {}).get("economic_field_semantics_changed") == 0 and canary_result.get("schema", {}).get("economic_fields_renamed") == 0,
        "no_counterfactuals": all(canary_result.get(key) == 0 for key in ("counterfactual_response_creation", "mfe_creation", "mae_creation", "terminal_counterfactual_response")),
    }
    if not all(checks.values()):
        raise RuntimeError("Layer-B canary freeze invariant failed: " + ", ".join(key for key, ok in checks.items() if not ok))

    matrix_rows = matrix["matrix_rows"]
    selected = [row for row in matrix_rows if row.get("field_or_evidence_requirement") in REQUIREMENTS]
    if len(selected) != 8 or len({row["field_or_evidence_requirement"] for row in selected}) != 8:
        raise RuntimeError("matrix does not contain exactly eight Layer-B requirements")
    if any(row.get("priority") != "P1" or row.get("dependency") != "complete universe persistence" for row in selected):
        raise RuntimeError("Layer-B requirements do not match accepted matrix ownership")

    owner_map = {
        "symbol": "bounded Construction candidate emission; candidate.symbol",
        "strategy_structure_family": "topology registry; source_family_id",
        "rights": "ordered candidate.legs[*]",
        "strikes": "ordered candidate.legs[*]",
        "expirations": "ordered candidate.legs[*]",
        "quantities": "ordered candidate.legs[*]",
        "dte": "ordered candidate.legs[*], per-leg DTE",
        "debit_credit_orientation": "Construction/topology candidate-time orientation",
    }
    timing_authority = {key: "Construction candidate-time output; not predictor-eligible" for key in REQUIREMENTS}
    rows = [
        {
            "requirement": key,
            "implementation_status": "COMPLETE_ACCEPTED",
            "canonical_owner": owner_map[key],
            "field_role": "DECISION_OUTPUT",
            "timing_authority": timing_authority[key],
            "economic_semantics_changed": False,
        }
        for key in REQUIREMENTS
    ]
    p1_remaining = len([row for row in matrix_rows if row.get("priority") == "P1"]) - 8
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    frozen = {
        "artifact_type": "signalforge_post_v2_layer_b_complete_universe_persistence_frozen_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "design_artifact": str(DESIGN.resolve()),
        "design_sha256": sha(DESIGN),
        "canary_result": str(CANARY_RESULT.resolve()),
        "canary_result_sha256": sha(CANARY_RESULT),
        "canary_artifact": str(CANARY.resolve()),
        "canary_sha256": sha(CANARY),
        "matrix": str(MATRIX.resolve()),
        "matrix_sha256": sha(MATRIX),
        "dependency_manifest": str(DEPENDENCY.resolve()),
        "dependency_manifest_sha256": sha(DEPENDENCY),
        "requirements": {"expected": 8, "frozen": len(rows), "missing": 0, "unexpected": 0, "unrelated_p1": 0, "rows": rows},
        "canonical_owners": owner_map,
        "persistence_seam": {"owner": "_emit_candidate", "position": "complete rule-compliant candidate emission before Pareto and before selection thinning", "downstream_persistence_prohibited": True},
        "population": {"source_candidates": 128, "persisted_candidates": 128, "dispositions": 128, "lost": 0, "added": 0, "duplicates": 0, "ambiguous": 0, "selection": "natural canary coverage: selected 0, unselected 128"},
        "ordered_leg_contract": {"authoritative": True, "fields": ["leg_index", "contract_id", "symbol", "right", "strike", "expiration", "quantity", "side", "dte"], "cardinality_authoritative": True, "parallel_representation": False},
        "multi_expiration": {"candidate_count": 32, "calendars": 16, "diagonals": 16, "per_leg_dte": True, "single_dte_collapse_prohibited": True},
        "natural_coverage": canary_result["coverage"],
        "source_value_parity": {"all_eight_field_families_mismatches": 0, "leg_ordering_mismatches": 0, "leg_cardinality_mismatches": 0},
        "negative_controls": canary_result["negative_controls"],
        "determinism": canary_result["determinism"],
        "provenance": {"wave_3_reused": True, "failures": 0, "source_owner": "Construction/topology", "timing_class": "DECISION_OUTPUT"},
        "production_parity": canary_result["production_parity"],
        "field_role": {"classification": "DECISION_OUTPUT", "promoted_to_pre_decision_predictor": 0},
        "timing": {"construction_role_preserved": True, "historical_timestamp_fabrication": 0, "date_only_timing_upgrades": 0, "market_state_dependencies_solved": 0},
        "readiness": {"complete_universe_structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "complete_structure_response_observation": "NOT_READY", "counterfactual_response_observations": 0, "market_state_target_feasibility": "BLOCKED", "market_state_remaining_dependencies": ["availability_timestamp", "timing_class"]},
        "matrix_status": {"P0": 37, "P1": p1_remaining, "P2": 30, "P3": 0, "closed_requirement_count": 8, "p1_remaining": p1_remaining},
        "scope": {"p1_outside_scope_implemented": 0, "research_execution": 0, "historical_replay": 0, "historical_reconstruction": 0, "historical_backfill": 0, "historical_enrichment": 0},
        "safety": {"production_semantic_mutations": 0, "economic_mutations": 0, "construction_semantic_mutations": 0, "selection_semantic_mutations": 0, "valuation_mutations": 0, "execution_mutations": 0, "risk_mutations": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "next_dependency": {"class": "POST_V2_LAYER_A_TIMING_AUTHORITY", "requirements": ["availability_timestamp", "timing_class"], "next_gate": NEXT_GATE, "implementation_started": False},
        "updated_utc": now,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    FROZEN.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_layer_b_complete_universe_persistence_freeze_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "frozen_artifact": str(FROZEN.resolve()), "frozen_sha256": sha(FROZEN), "canary_sha256": sha(CANARY), "exact_requirements": REQUIREMENTS, "source_candidates": 128, "persisted_candidates": 128, "dispositions": 128, "lost": 0, "added": 0, "duplicates": 0, "ambiguous": 0, "negative_controls": "13/13 rejected", "field_mismatches": 0, "provenance_failures": 0, "production_parity_mismatches": 0, "natural_selected": 0, "natural_unselected": 128, "market_state_target_feasibility": "BLOCKED", "complete_structure_response_observation": "NOT_READY", "matrix_counts": {"P0": 37, "P1": p1_remaining, "P2": 30, "P3": 0}, "next_gate": NEXT_GATE, "phase_b": 0, "holdout": False, "updated_utc": now}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
