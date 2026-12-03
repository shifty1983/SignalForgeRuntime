"""Freeze the R012 Phase-A candidate-selection research design only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/361_design_r012_candidate_selection_and_expectancy_mapping_research_v100"
R011_RESULT = ROOT / "artifacts/current_run/360_reconcile_and_freeze_r011_repair_research_results_v100/r011_phase_a_repair_research_results_v100.json"
R011_FREEZE = ROOT / "artifacts/current_run/360_reconcile_and_freeze_r011_repair_research_results_v100/r011_phase_a_repair_research_immutable_freeze_manifest_v100.json"
R004 = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100/result_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    central_question = ("Does the negative absolute portfolio result arise because the ranking signal lacks enough "
                        "economic separation, or because the current candidate-admission / selection process admits "
                        "too many candidates whose executable realized economics remain unfavorable despite correct relative ordering?")
    questions = {
        "A": "How monotonic is realized executable performance across the frozen ranking score?",
        "B": "At what score/expectancy regions, if any, does realized absolute economics become positive?",
        "C": "Does probability_positive separate profitable from unprofitable realized outcomes?",
        "D": "Does expected executable P&L separate realized outcomes?",
        "E": "Does expected RoR separate realized outcomes?",
        "F": "Are negative absolute results concentrated in specific strategy families?",
        "G": "Are negative absolute results concentrated in specific horizons?",
        "H": "Are negative absolute results concentrated in particular construction geometry, surface state, liquidity state, exact-risk state, or market regime?",
        "I": "Does top-10% selection remain too broad even though it beats lower-ranked candidates?",
        "J": "Does the portfolio layer admit candidates that ranking evidence itself indicates have weak absolute expected economics?",
        "K": "Are portfolio constraints materially changing which high-ranked candidates are actually admitted?",
        "L": "Is there evidence of an absolute admission boundary that is temporally stable rather than merely an in-sample optimum?",
    }
    tracks = ["FULL_UNIVERSE_MAPPING", "SELECTION_DEPTH_GRID", "ABSOLUTE_THRESHOLD_GRID", "SUBGROUP_ATTRIBUTION", "PORTFOLIO_ADMISSION_ATTRIBUTION", "TEMPORAL_STABILITY"]
    report = {
        "decision": "R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_RESEARCH_V100_DESIGNED",
        "blocker_count": 0,
        "central_question": central_question,
        "research_questions": questions,
        "population": {
            "source": "accepted rule-compliant R004/R011 Phase-A candidate population",
            "prefilter": "none; preserve profitable/unprofitable and positive/negative expected economics",
            "phase_a_dates": {"count": 786, "first": "2023-01-03", "last": "2026-02-20"},
            "systems": ["W1", "W2", "W3", "W4"],
            "horizons": [5, 10, 20, 40],
            "horizon_60": "UNSUPPORTED",
            "grain": ["decision_date", "candidate", "horizon", "frozen_score_payload", "realized_executable_outcome"],
        },
        "ranking_vs_admission": {"ranking": "relative ordering of candidates", "admission": "whether a candidate enters the portfolio", "hypothesis_not_conclusion": "ranking may be relatively correct while admission is insufficiently selective"},
        "diagnostics": {
            "score_buckets": {"deciles": 10, "ventiles": 20, "ventiles_condition": "report only when adequately populated"},
            "probability_positive_buckets": 10,
            "expected_executable_pnl_buckets": 10,
            "expected_ror_buckets": 10,
            "bucket_metrics": ["candidate_count", "trade_count", "positive_realized_outcome_rate", "mean_realized_pnl", "median_realized_pnl", "realized_ror", "severe_loss_incidence", "MAE", "MFE", "exact_risk_normalized_outcome"],
        },
        "selection_depths": [0.01, 0.025, 0.05, 0.10, 0.20],
        "absolute_threshold_grids": {
            "minimum_probability_positive": [0.50, 0.55, 0.60, 0.65, 0.70, 0.75],
            "minimum_expected_executable_pnl": [0.0, 0.00025, 0.0005, 0.001, 0.002],
            "minimum_expected_ror": [-0.10, -0.05, 0.0, 0.05, 0.10],
            "freeze_rule": "all grids fixed before execution; no post-result single-threshold selection",
        },
        "subgroups": {
            "supported": ["State", "Forecast", "Opportunity", "Construction geometry", "Surface", "Execution/liquidity", "Exact risk", "horizon", "strategy family where authority exists"],
            "construction_descriptors": ["leg_count", "debit_credit_geometry", "directional_neutral_geometry", "defined_risk_class"],
            "unsupported_if_authority_absent": True,
            "r004_use": "prior evidence only; no R004 refit",
        },
        "portfolio_attribution": ["ranked candidates", "selected by ranking depth", "admitted after portfolio constraints", "denied by capital/position constraints"],
        "temporal_design": {"folds": 6, "method": "grouped chronological expanding window", "purge": "actual label-overlap purge", "embargo_days": 60, "same_date_grouping": True, "future_labels": False, "future_feature_state": False, "phase_b_access": False, "future_confirmation": "R012 does not repurpose R011 Phase-B holdout; a later untouched confirmation period is required if confirmation is pursued"},
        "controls": [
            {"id": "R012_RANDOM_SAME_DATE", "semantics": "accepted random same-date candidate ordering"},
            {"id": "R012_EQUAL_UNIVERSE", "semantics": "accepted equal-universe selection control"},
            {"id": "R012_RANKING_NO_DIVERSIFICATION", "semantics": "accepted ranking without diversification control"},
            {"id": "R012_CURRENT_TOP_10_PERCENT", "semantics": "frozen current top-10% admission baseline"},
        ],
        "negative_expectancy_concentration": ["negative expected P&L", "negative expected RoR", "poor probability_positive", "poor realized economics", "contribution to total portfolio losses"],
        "interpretation": {
            "relative_information": "higher-ranked candidates outperform lower-ranked candidates",
            "absolute_edge": "prespecified admitted cohort has positive executable gross P&L, RoR, median return, positive rate, ending equity above 1.0, with drawdown and downside reported",
            "temporal_stability": "candidate boundary must persist across folds, years, supported regimes, families, and horizons; one-period optimum is not robust",
            "failure": "relative lift without positive absolute economics, unstable threshold, or subgroup-only effect",
            "success": "predeclared cohort shows positive absolute economics and stable mapping without post-result tuning",
        },
        "durable_execution": {"estimated_units": len(tracks := tracks) * 786 * 4, "tracks": tracks, "checkpoint_grain": ["diagnostic_track", "system", "phase", "decision_date"], "atomic_promotion": True, "resume_without_recomputation": True, "shared_economic_owner": "accepted R011 shared economic core", "immutable_manifest": True},
        "artifact_plan": ["R012 research specification", "frozen questions", "bucket specification", "selection-depth grid", "threshold grids", "subgroup inventory", "temporal fold design", "negative controls", "interpretation rules", "estimated unit manifest", "immutable design manifest"],
        "prior_bindings": {"r011_result_sha256": sha(R011_RESULT), "r011_freeze_sha256": sha(R011_FREEZE), "r004_result_sha256": sha(R004) if R004.exists() else "NOT_FOUND", "temporal_fold_artifact_sha256": sha(FOLDS) if FOLDS.exists() else "NOT_FOUND"},
        "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "economics_executed": False, "paper_trading": False, "orders": False, "production_strategy_created": False, "r011_mutated": False},
        "next_gate": "EXECUTE_R012_CANDIDATE_SELECTION_AND_EXPECTANCY_MAPPING_CANARY_V100",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    result = OUT / "r012_candidate_selection_and_expectancy_mapping_research_specification_v100.json"
    result.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    manifest = {"decision": report["decision"], "specification": str(result), "specification_sha256": sha(result), "source_bindings": report["prior_bindings"], "estimated_units": report["durable_execution"]["estimated_units"], "phase_b_accessed": False, "holdout_exposed": False, "economics_executed": False, "blocker_count": 0, "next_gate": report["next_gate"]}
    freeze = OUT / "r012_candidate_selection_and_expectancy_mapping_immutable_design_manifest_v100.json"
    freeze.write_text(json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    compact = {"is_ready": True, "decision": report["decision"], "blocker_count": 0, "estimated_units": report["durable_execution"]["estimated_units"], "specification": str(result), "specification_sha256": sha(result), "design_manifest": str(freeze), "design_manifest_sha256": sha(freeze), "phase_b_accessed": False, "holdout_exposed": False, "economics_executed": False, "next_gate": report["next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
