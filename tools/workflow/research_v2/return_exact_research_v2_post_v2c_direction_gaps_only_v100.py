"""Return the exact post-V2-C full-universe authority gaps without research execution."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FROZEN = ROOT / "artifacts/current_run/442_reconcile_and_freeze_research_v2_c_conditional_monetization_results_v100/research_v2_c_conditional_monetization_results_frozen_v100.json"
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
OUT = ROOT / "artifacts/current_run/444_return_exact_research_v2_post_v2c_direction_gaps_only_v100"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    dates: set[str] = set()
    rows = 0
    for line in VIEW.open(encoding="utf-8"):
        row = json.loads(line)
        dates.add(row["decision_date"])
        rows += 1
    if rows != 77048 or len(dates) != 371:
        raise RuntimeError("accepted selected response view coverage mismatch")

    candidate_fields = {
        "candidate_identity": "REQUIRED",
        "decision_date": "REQUIRED",
        "horizon_days": "REQUIRED",
        "symbol": "REQUIRED",
        "system": "REQUIRED_WHERE_IDENTITY_REQUIRES",
        "operator": "REQUIRED_WHERE_IDENTITY_REQUIRES",
        "structure_hash": "REQUIRED",
        "exact_legs": "REQUIRED",
        "strikes": "REQUIRED",
        "expirations": "REQUIRED",
        "dte": "REQUIRED",
        "quantities": "REQUIRED",
        "construction_eligibility": "REQUIRED",
        "exact_max_loss": "REQUIRED",
        "observed_option_outcome": "REQUIRED",
        "mfe": "REQUIRED",
        "mae": "REQUIRED",
        "terminal_economics": "REQUIRED",
        "outcome_completeness_status": "REQUIRED",
        "v2_b_join_key": "REQUIRED",
        "provenance_envelope": "REQUIRED",
    }
    accepted = {
        "r017_candidate_level_research_view": {
            "path": str(VIEW),
            "sha256": sha256(VIEW),
            "rows": 77048,
            "dates": 371,
            "earliest": min(dates),
            "latest": max(dates),
            "grain": ["decision_date", "candidate_key", "horizon_days", "system", "operator_id"],
            "scope": "SELECTED_RESPONSE_POPULATION_NOT_FULL_UNIVERSE",
            "candidate_identity": "EXACT",
            "outcome_fields": ["mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss"],
            "provenance": "R017_ACCEPTED_CANDIDATE_LEVEL_VIEW",
        },
        "r018_frozen_response_results": {
            "path": "artifacts/current_run/401_reconcile_and_freeze_r018_cross_reference_response_failure_results_v100/r018_cross_reference_response_failure_results_frozen_v100.json",
            "sha256": "94f061c327869431c70b40325b07643140c2af8112591772a11f37f04418e6c7",
            "scope": "SELECTED_RESPONSE_COHORTS_NOT_FULL_UNIVERSE",
            "unselected_outcomes": False,
        },
        "r017_authority_reconciliation": {
            "path": "artifacts/current_run/388_return_exact_r017_authority_gaps_only_v100/r017_candidate_level_authority_reconciliation_v100.json",
            "sha256": "0ba4b6b6353960cb00c335340e24add9b90a74406f415f398f2e1335b662aca6",
            "scope": "CANDIDATE_LEVEL_AUTHORITY_NOT_PRE_SELECTION_UNIVERSE",
            "candidate_rows": 89444,
        },
    }
    result = {
        "artifact_type": "signalforge_research_v2_post_v2c_direction_gaps_only_result_v100",
        "decision": "RESEARCH_V2_POST_V2C_DIRECTION_SELECTED",
        "is_ready": True,
        "blocker_count": 0,
        "selected_direction": "RESEARCH_ARCHITECTURE_RESET",
        "next_gate": "DESIGN_POST_V2_RESEARCH_ARCHITECTURE_RESET_V100",
        "closed_results": {"v2_b": "NO_STABLE_SKILL", "v2_c": "PARTIAL_UNSTABLE_MONETIZATION_SEPARATION", "research_state": "PARTIAL_STRUCTURE_RESPONSE_PHENOMENON_ONLY"},
        "missing_full_universe_authority": {
            "required_population": "ALL_RULE_COMPLIANT_CONSTRUCTED_STRUCTURES",
            "required_grain": ["decision_date", "candidate_key", "horizon_days", "system", "operator_id"],
            "required_fields": candidate_fields,
            "selected_winners_or_executed_only_insufficient": True,
        },
        "accepted_authority_inventory": accepted,
        "construction_universe": {
            "authority_exists": False,
            "pre_selection_all_rule_compliant_candidates": False,
            "last_complete_universe_stage": "NOT_ESTABLISHED_IN_ACCEPTED_AUTHORITY",
            "first_thinning_stage": "NOT_DETERMINABLE_WITHOUT_PRE_SELECTION_UNIVERSE_ARTIFACT",
            "dominated_or_nonselected_recoverable": False,
        },
        "selection_seam": {
            "accepted_sequence": ["Construction", "Surface eligibility", "Scenario IV", "repricing", "multiplier", "valuation", "aggregation", "Pareto", "candidate source binding", "execution", "expected-attempt acceptance", "exact max loss", "final historical decision artifact"],
            "selection_dependency": "accepted outcome authority begins at selected R017 response view; pre-selection population is absent",
        },
        "unselected_outcome_authority": {
            "exists": False,
            "classification": "OUTCOME_WAS_NEVER_OBSERVED_OR_PERSISTED",
            "conditional_boundary": "R017/R018 response and terminal outcome authority is conditional on accepted candidate selection; unselected structures have no persisted MFE/MAE/terminal result/exact-risk row",
        },
        "gap_classification": "MIXED_FULL_UNIVERSE_AUTHORITY_GAP",
        "materialization": {
            "accepted_frozen_evidence_sufficient": False,
            "classification": "NEW_HISTORICAL_REPLAY_OR_RECONSTRUCTION",
            "reason": "quotes alone do not provide persisted unselected outcomes, and generating them would replay construction/valuation/execution/outcome semantics",
        },
        "economic_semantics": {
            "all_semantics_frozen_for_full_universe": False,
            "selected_path_semantics": "frozen for accepted selected rows",
            "missing_full_universe_proof": ["pre-selection candidate eligibility", "unselected outcome observation", "full-universe identity/provenance coverage"],
        },
        "identity": {
            "selected_candidate_identity_exact": True,
            "full_universe_candidate_identity_exact": False,
            "many_to_many_ambiguity": 0,
            "missing_identity_count": "NOT_COMPUTABLE_WITHOUT_FULL_UNIVERSE_AUTHORITY",
            "fuzzy_join_required": False,
            "v2_identity_compatibility": "SELECTED_ROWS_ONLY",
        },
        "coverage": {
            "accepted_selected_rows": rows,
            "accepted_selected_dates": len(dates),
            "earliest": min(dates),
            "latest": max(dates),
            "horizons": [5, 10, 20, 40],
            "horizon_60": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY",
            "full_universe_candidate_rows": "NOT_PERSISTED",
            "full_universe_outcome_complete_rows": "0_AUTHORIZED_UNSELECTED_ROWS",
            "missing_outcomes": "NOT_COMPUTABLE_WITHOUT_UNSELECTED_UNIVERSE",
        },
        "prospective_evidence_required": ["full rule-compliant candidate universe", "exact candidate identities", "exact legs and geometry", "Surface state with timing authority", "liquidity and executable quote observations", "Greeks/sensitivities where used", "exact risk", "full accepted outcome path or path summaries", "selected/unselected disposition", "decision-time lineage and provenance"],
        "reset_scope": {"wave_0": "COMPLETE_ACCEPTED", "wave_1": "COMPLETE_ACCEPTED", "wave_2": "COMPLETE_ACCEPTED", "wave_3": "COMPLETE_ACCEPTED", "v2_b": "FROZEN_ACCEPTED", "v2_c": "FROZEN_ACCEPTED", "identity_timing_provenance_economic_owners": "PRESERVED"},
        "v2_d": {"eligible_findings": 0, "classification": "V2_D_NOT_JUSTIFIED_FROM_V2C", "execution": 0},
        "surface": {"selected": False, "classification": "SURFACE_INTERESTING_BUT_NOT_SPECIFICALLY_IMPLICATED", "execution": 0},
        "liquidity": {"selected": False, "classification": "LIQUIDITY_INTERESTING_BUT_NOT_SPECIFICALLY_IMPLICATED", "execution": 0},
        "safety": {"new_economics": 0, "economic_replay": 0, "historical_reconstruction": 0, "outcome_reconstruction": 0, "model_fitting": 0, "feature_selection": 0, "threshold_optimization": 0, "new_subgroup_research": 0, "production_mutations": 0, "network_external_data": 0, "phase_b": 0, "holdout": False},
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "selected_direction", "gap_classification", "construction_universe", "unselected_outcome_authority", "materialization", "economic_semantics", "identity", "coverage", "prospective_evidence_required", "v2_d", "surface", "liquidity", "safety", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
