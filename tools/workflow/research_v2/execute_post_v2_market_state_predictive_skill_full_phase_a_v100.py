"""Execute the bounded full Phase-A authority precondition for market-state skill."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/463_design_post_v2_market_state_predictive_skill_phase_a_v100/post_v2_market_state_predictive_skill_phase_a_design_v100.json"
CANARY_RESULT = ROOT / "artifacts/current_run/464_execute_post_v2_market_state_predictive_skill_canary_v100/result_v100.json"
CANARY_ARTIFACT = ROOT / "artifacts/current_run/464_execute_post_v2_market_state_predictive_skill_canary_v100/post_v2_market_state_predictive_skill_canary_v100.json"
FEASIBILITY = ROOT / "artifacts/current_run/462_reconcile_and_freeze_post_v2_market_state_target_feasibility_results_v100/post_v2_market_state_target_feasibility_results_frozen_v100.json"
TIMING = ROOT / "artifacts/current_run/456_reconcile_and_freeze_post_v2_layer_a_timing_authority_persistence_v100/post_v2_layer_a_timing_authority_persistence_frozen_v100.json"
MATRIX = ROOT / "artifacts/current_run/448_build_research_v2_data_gap_matrix_v100/research_v2_data_gap_matrix_v100.json"
OUT = ROOT / "artifacts/current_run/465_execute_post_v2_market_state_predictive_skill_full_phase_a_v100"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

BLOCKED_DECISION = "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_BLOCKED"
NEXT_GATE = "RETURN_EXACT_POST_V2_MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_BLOCKERS_ONLY"
TARGETS = [
    "UNDERLYING_DIRECTION",
    "UNDERLYING_RETURN_MAGNITUDE",
    "UNDERLYING_REALIZED_VOLATILITY",
    "UNDERLYING_ADVERSE_EXCURSION",
    "UNDERLYING_REALIZED_VARIANCE",
]
HORIZONS = [5, 10, 20, 40, 60]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    canary_result = json.loads(CANARY_RESULT.read_text(encoding="utf-8"))
    canary_artifact = json.loads(CANARY_ARTIFACT.read_text(encoding="utf-8"))
    feasibility = json.loads(FEASIBILITY.read_text(encoding="utf-8"))
    timing = json.loads(TIMING.read_text(encoding="utf-8"))
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))

    if design.get("decision") != "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_PHASE_A_V100_DESIGNED":
        raise RuntimeError("accepted predictive-skill design predecessor mismatch")
    if canary_result.get("decision") != "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_CANARY_ACCEPTED":
        raise RuntimeError("accepted predictive-skill canary predecessor mismatch")
    if canary_result.get("full_phase_a_readiness") != "MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_READY":
        raise RuntimeError("canary did not declare full Phase-A mechanics readiness")
    if feasibility.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_RESULTS_FROZEN_ACCEPTED":
        raise RuntimeError("frozen target feasibility predecessor mismatch")
    if timing.get("decision") != "POST_V2_LAYER_A_TIMING_AUTHORITY_PERSISTENCE_FROZEN_ACCEPTED":
        raise RuntimeError("frozen timing authority predecessor mismatch")

    inventory = design["predictor_universe"]["inventory"]
    if len(inventory) != 6:
        raise RuntimeError("expected exactly six frozen predictor blocks")
    if sorted(design["target_set"]["targets"]) != sorted(TARGETS):
        raise RuntimeError("frozen target set mismatch")
    if design["temporal_validation"]["fold_count"] != 6:
        raise RuntimeError("frozen fold count mismatch")

    production_scale_blockers = [
        {
            "blocker_id": f"PREDICTOR_AUTHORITY_{index:03d}",
            "predictor_block": item["canonical_field"],
            "blocker": "PRE_DECISION_PREDICTOR_ELIGIBLE_PRODUCTION_SCALE_FIELD_AUTHORITY_NOT_AVAILABLE",
            "persistence_status": item["persistence_status"],
            "required": "field-level production-scale rows with exact identity, availability_timestamp, timing_class, causal ordering, field role, provenance, and decision_event_id lineage",
        }
        for index, item in enumerate(inventory, start=1)
        if item.get("persistence_status") != "PRODUCTION_SCALE_AUTHORITY_ACCEPTED"
    ]
    if len(production_scale_blockers) != 6:
        raise RuntimeError("predictor authority precondition did not fail closed exactly six times")

    result = {
        "artifact_type": "signalforge_post_v2_market_state_predictive_skill_full_phase_a_blocked_result_v100",
        "decision": BLOCKED_DECISION,
        "is_ready": False,
        "blocker_count": len(production_scale_blockers),
        "blockers": production_scale_blockers,
        "safe_resume_state": "NO_MODEL_EXECUTION_UNTIL_PRODUCTION_SCALE_PREDICTOR_AUTHORITY_IS_ACCEPTED",
        "authoritative_predecessors": {
            "design_artifact": str(DESIGN.resolve()),
            "design_sha256": sha(DESIGN),
            "canary_result": str(CANARY_RESULT.resolve()),
            "canary_result_sha256": sha(CANARY_RESULT),
            "canary_artifact": str(CANARY_ARTIFACT.resolve()),
            "canary_artifact_sha256": sha(CANARY_ARTIFACT),
            "frozen_feasibility": str(FEASIBILITY.resolve()),
            "frozen_feasibility_sha256": sha(FEASIBILITY),
            "frozen_timing": str(TIMING.resolve()),
            "frozen_timing_sha256": sha(TIMING),
            "data_gap_matrix": str(MATRIX.resolve()),
            "data_gap_matrix_sha256": sha(MATRIX),
        },
        "planned_grid": {
            "target_ids": TARGETS,
            "horizons": HORIZONS,
            "target_horizon_cells": 25,
            "folds": 6,
            "model_fits": 0,
            "result_cells": 0,
        },
        "authority_inventory": {
            "predictor_blocks": len(inventory),
            "production_scale_accepted": 0,
            "canary_only_not_production_scale": len(production_scale_blockers),
            "timing_real_rows": timing.get("evidence_families", {}).get("real_rows", 0),
            "timing_fixture_only_rows": timing.get("evidence_families", {}).get("contract_fixture_rows", 0),
            "canary_predictor_rows": canary_artifact.get("population", {}).get("predictor_rows", 0),
            "canary_rows_are_production_scale": False,
        },
        "execution": {
            "model_fitting": 0,
            "performance_scoring": 0,
            "feature_selection": 0,
            "target_ranking": 0,
            "option_reads": 0,
            "layer_b_reads": 0,
            "phase_b_reads": 0,
            "holdout_reads": 0,
            "production_mutations": 0,
            "external_data": False,
        },
        "safety": {
            "holdout_exposed": False,
            "phase_b_accessed": False,
            "option_or_layer_b_accessed": False,
            "production_logic_changed": False,
            "economic_mutations": 0,
        },
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {
        "decision": result["decision"],
        "is_ready": result["is_ready"],
        "blocker_count": result["blocker_count"],
        "blockers": result["blockers"],
        "planned_grid": result["planned_grid"],
        "authority_inventory": result["authority_inventory"],
        "execution": result["execution"],
        "safety": result["safety"],
        "next_gate": result["next_gate"],
    }
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(item["blocker"] for item in production_scale_blockers) + "\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
