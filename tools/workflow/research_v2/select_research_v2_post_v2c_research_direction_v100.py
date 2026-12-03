"""Select a post-V2-C direction from frozen evidence only."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "artifacts/current_run/442_reconcile_and_freeze_research_v2_c_conditional_monetization_results_v100/research_v2_c_conditional_monetization_results_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/443_select_research_v2_post_v2c_research_direction_v100"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    blockers: list[str] = []
    if frozen.get("decision") != "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_RESULTS_FROZEN_ACCEPTED":
        blockers.append("frozen V2-C decision mismatch")
    if frozen.get("final_interpretation") != "PARTIAL_UNSTABLE_MONETIZATION_SEPARATION":
        blockers.append("frozen V2-C interpretation mismatch")
    if frozen.get("authority_classes", {}).get("pre_decision_eligible_findings") != []:
        blockers.append("pre-decision finding count is not zero")
    if frozen.get("safety", {}).get("phase_b") != 0 or frozen.get("safety", {}).get("holdout") is not False:
        blockers.append("Phase-B or holdout safety mismatch")

    result = {
        "artifact_type": "signalforge_research_v2_post_v2c_research_direction_result_v100",
        "decision": "RESEARCH_V2_POST_V2C_DIRECTION_UNRESOLVED" if not blockers else "RESEARCH_V2_POST_V2C_DIRECTION_SELECTION_BLOCKED",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "frozen_evidence": {
            "v2_b_interpretation": "NO_STABLE_SKILL",
            "v2_c_interpretation": frozen["final_interpretation"],
            "research_state": frozen["research_state"],
            "artifact": str(FROZEN),
            "sha256": sha256(FROZEN),
            "population": frozen["population"],
            "primary_comparisons": frozen["primary_comparisons"],
            "temporal_stability": frozen["temporal_stability"],
            "descriptor_metrics": frozen["descriptor_metrics"],
            "exact_risk_normalized": frozen["exact_risk_normalized"],
        },
        "v2_d_eligibility": {
            "candidate_finding_count": 0,
            "classification": "V2_D_NOT_JUSTIFIED_FROM_V2C",
            "execution": 0,
        },
        "surface": {
            "classification": "SURFACE_INTERESTING_BUT_NOT_SPECIFICALLY_IMPLICATED",
            "authority_inventory": "NOT_REQUIRED_WITHOUT_SPECIFIC_MECHANISM_SELECTION",
            "execution": 0,
        },
        "liquidity": {
            "classification": "LIQUIDITY_INTERESTING_BUT_NOT_SPECIFICALLY_IMPLICATED",
            "authority_inventory": "NOT_REQUIRED_WITHOUT_SPECIFIC_MECHANISM_SELECTION",
            "execution": 0,
        },
        "full_universe": {
            "classification": "FULL_UNIVERSE_COMPARISON_MATERIALLY_NEEDED",
            "reason": "selected-only history cannot resolve the alternative-structure counterfactual",
            "existing_accepted_authority": False,
            "execution": 0,
        },
        "move_and_concentration": {
            "underlying_favorable_move_control": "BLOCKS_INTERPRETATION",
            "symbol_concentration": "BLOCKS_INTERPRETATION",
            "calendar_concentration": "BLOCKS_INTERPRETATION",
            "operator_concentration": "BLOCKS_INTERPRETATION",
            "horizon_concentration": "BLOCKS_INTERPRETATION",
            "basis": "required measures were not persisted in the accepted predecessor",
            "new_cohorts": 0,
        },
        "direction_candidates": {
            "targeted_missing_mechanism": "NOT_DISTINGUISHABLE_WITH_FROZEN_EVIDENCE",
            "v2_d_readiness": "NOT_JUSTIFIED_PRE_DECISION_COUNT_ZERO",
            "full_universe_reconciliation": "IDENTIFIABILITY_GAP_PRESENT_BUT_NOT_SELECTED",
            "architecture_reset": "NOT_DISTINGUISHABLE_WITHOUT_ADDITIONAL_AUTHORITY_RECONCILIATION",
        },
        "selected_direction": "UNRESOLVED",
        "selection_basis": [
            "V2-B has NO_STABLE_SKILL",
            "V2-C has PARTIAL_UNSTABLE_MONETIZATION_SEPARATION",
            "no pre-decision eligible finding survives",
            "Surface and liquidity are unavailable without a specific frozen mechanism correspondence",
            "selected-only confounding is material but does not alone identify the next bounded gate",
            "move-control and concentration evidence is incomplete in the accepted freeze",
        ],
        "alternatives_not_selected": {
            "targeted_missing_mechanism": "no specific physically testable correspondence persisted",
            "v2_d_readiness": "pre-decision eligible finding count is zero",
            "full_universe_reconciliation": "authority and bounded reconciliation contract were not established in this gate",
            "architecture_reset": "the frozen evidence does not yet distinguish reset from authority-gap reconciliation",
        },
        "no_research_execution": True,
        "safety": {
            "new_option_economic_calculations": 0,
            "new_forecast_evaluation": 0,
            "new_outcome_classification": 0,
            "new_subgroup_discovery": 0,
            "model_fitting": 0,
            "feature_selection": 0,
            "threshold_optimization": 0,
            "economic_mutations": 0,
            "production_mutations": 0,
            "forecast_mutations": 0,
            "v2_b_mutations": 0,
            "v2_c_mutations": 0,
            "response_state_mutations": 0,
            "outcome_mutations": 0,
            "identity_mutations": 0,
            "grain_mutations": 0,
            "historical_reconstruction": 0,
            "network_external_data": 0,
            "phase_b": 0,
            "holdout": False,
        },
        "next_gate": "RETURN_EXACT_RESEARCH_V2_POST_V2C_DIRECTION_GAPS_ONLY" if not blockers else "RETURN_EXACT_RESEARCH_V2_POST_V2C_DIRECTION_GAPS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "frozen_evidence", "v2_d_eligibility", "surface", "liquidity", "full_universe", "move_and_concentration", "direction_candidates", "selected_direction", "selection_basis", "alternatives_not_selected", "no_research_execution", "safety", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
