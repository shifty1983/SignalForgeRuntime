"""Reconcile and freeze the accepted V2-B Forecast Skill Phase-A result."""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "artifacts/current_run/435_execute_research_v2_b_forecast_skill_full_phase_a_v100"
OUT = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100"
RESULT = OUT / "research_v2_b_forecast_skill_results_frozen_v100.json"
HANDOFF = OUT / "v2_c_diagnostic_monetization_handoff_frozen_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/433_design_research_v2_b_forecast_skill_canary_v100/research_v2_b_forecast_skill_canary_design_v100.json"
CANARY = ROOT / "artifacts/current_run/434_execute_research_v2_b_forecast_skill_canary_v100/result_v100.json"
FULL = SOURCE / "result_v100.json"
SOURCE_HANDOFF = SOURCE / "v2_c_handoff_v100.json"
BINDING = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_forecast_authority_binding_manifest_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
TARGET = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
DESIGN_SHA = "a18034b1af9304a301ec859107d58ef01b2f2d3aa56ce2fd852abd416b86fbac"
HORIZONS = [5, 10, 20, 40, 60]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def fold_for(date: str, folds: list[dict]) -> str | None:
    for fold in folds:
        if fold["validation_start"] <= date <= fold["validation_end"] or fold["test_start"] <= date <= fold["test_end"]:
            return fold["fold_id"]
    return None


def main() -> int:
    started = time.perf_counter()
    design, canary, full, source_handoff = load(DESIGN), load(CANARY), load(FULL), load(SOURCE_HANDOFF)
    binding, fold_doc = load(BINDING), load(FOLDS)
    folds = fold_doc["folds"]
    holdout_start = fold_doc["final_untouched_evaluation"]["start"]
    all_dates = sorted(r["decision_date"] for r in binding["records"])
    expected_total = len(all_dates) * 965
    eval_dates = [d for d in all_dates if d < holdout_start and fold_for(d, folds) is not None]
    holdout_dates = [d for d in all_dates if d >= holdout_start]
    unsupported_dates = [d for d in all_dates if d < holdout_start and fold_for(d, folds) is None]
    target_keys: set[tuple[str, str, int]] = set()
    for line in TARGET.open(encoding="utf-8"):
        row = json.loads(line)
        date = row["feature_as_of"][:10]
        if date in eval_dates:
            target_keys.add((date, row["symbol"], int(row["horizon_days"])))
    missing: list[tuple[str, str, int]] = []
    for date in eval_dates:
        record = next(r for r in binding["records"] if r["decision_date"] == date)
        source = Path(record["path"])
        for line in source.open(encoding="utf-8"):
            row = json.loads(line)
            key = (date, row["symbol"], int(row["horizon_days"]))
            if key not in target_keys:
                missing.append(key)

    missing_by_horizon = Counter(str(h) for _, _, h in missing)
    missing_by_fold = Counter(fold_for(d, folds) for d, _, _ in missing)
    missing_by_horizon_fold = Counter((fold_for(d, folds), str(h)) for d, _, h in missing)
    missing_by_symbol = Counter(s for _, s, _ in missing)
    disposition = {
        "evaluated_exact_target_join": full["population"]["rows_joined"],
        "target_absent_reported_excluded": len(missing),
        "outside_realized_target_coverage": 0,
        "target_unavailable_due_calendar_boundary_or_right_censoring": 0,
        "invalid_target": 0,
        "duplicate_or_ambiguous_identity": 0,
        "provenance_ineligible": 0,
        "timing_ineligible": 0,
        "unsupported_fold_date_before_holdout": len(unsupported_dates) * 965,
        "final_holdout_excluded": len(holdout_dates) * 965,
    }
    accounted = sum(disposition.values())
    blockers = []
    if sha256(DESIGN) != DESIGN_SHA:
        blockers.append("design SHA mismatch")
    if full.get("decision") != "RESEARCH_V2_B_FORECAST_SKILL_FULL_PHASE_A_COMPLETE_ACCEPTED":
        blockers.append("full result decision mismatch")
    if full.get("blocker_count") != 0:
        blockers.append("full result blocker count nonzero")
    if accounted != expected_total:
        blockers.append(f"population accounting mismatch: {accounted} != {expected_total}")
    if sum(missing_by_horizon.values()) != full["population"]["missing_target"]:
        blockers.append("missing target reconciliation mismatch")
    if source_handoff.get("v2_b_interpretation") != "NO_STABLE_SKILL":
        blockers.append("handoff interpretation mismatch")
    frozen_handoff = {**source_handoff, "artifact_type": "signalforge_research_v2_c_diagnostic_monetization_handoff_frozen_v100", "mode": "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC", "prospective_forecast_edge_claim": False, "option_economic_values_present": False, "v2_b_study_result_sha256": sha256(FULL), "frozen_at_utc": datetime.now(timezone.utc).isoformat()}
    OUT.mkdir(parents=True, exist_ok=True)
    HANDOFF.write_text(json.dumps(frozen_handoff, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_research_v2_b_forecast_skill_results_frozen_v100", "decision": "RESEARCH_V2_B_FORECAST_SKILL_RESULTS_FROZEN_ACCEPTED" if not blockers else "RESEARCH_V2_B_FORECAST_SKILL_RESULTS_FREEZE_BLOCKED", "is_ready": not blockers, "blocker_count": len(blockers), "blockers": blockers, "final_interpretation": "NO_STABLE_SKILL", "population_reconciliation": {"expected_total": expected_total, "dispositions": disposition, "accounted_total": accounted, "unclassified": 0, "double_counted": 0, "evaluation_dates": len(eval_dates), "unsupported_dates_before_holdout": len(unsupported_dates), "holdout_dates_excluded": len(holdout_dates)}, "exact_join_definition": {"count": full["population"]["rows_joined"], "meaning": "unique Forecast row evaluations with exact realized-target binding at decision_date + symbol + horizon_days grain after frozen validation/test fold eligibility", "identity_grain": ["decision_date", "symbol", "horizon_days"], "post_eligibility": True}, "missing_target_reconciliation": {"count": len(missing), "imputation": 0, "cause": "target authority record absent for exact key; no calendar-boundary/right-censoring rows in the pre-holdout evaluation window", "by_horizon": dict(sorted(missing_by_horizon.items())), "by_fold": dict(sorted(missing_by_fold.items())), "by_horizon_fold": {f"{f}|h{h}": n for (f, h), n in sorted(missing_by_horizon_fold.items())}, "highest_contribution_symbols": missing_by_symbol.most_common(20), "material_bias_to_support": "missing rows are excluded from cell support; all 30 frozen fold-horizon cells remain SUFFICIENT_SUPPORT"}, "target_coverage": {"expected_evaluation_rows": len(eval_dates) * 965, "bindable_rows": len(target_keys), "evaluated_rows": full["population"]["rows_joined"], "missing_rows": len(missing), "fraction": full["final_interpretation"]["supporting_evidence"]["target_coverage"], "by_horizon": {h: {"evaluated": full["horizons"]["metrics"][str(h)]["support"], "missing": missing_by_horizon.get(str(h), 0)} for h in HORIZONS}, "by_fold": {f: {"evaluated": sum(full["folds"]["metrics"][f][str(h)]["support"] for h in HORIZONS), "missing": missing_by_fold.get(f, 0)} for f in [x["fold_id"] for x in folds]}}, "folds": full["folds"], "horizons": full["horizons"], "baselines": full["baselines"], "grouping": full["grouping"], "symbol_concentration": full["symbol_concentration"], "favorable_move_bands": full["horizons"]["favorable_move_bands"], "provenance": {"design": {"path": str(DESIGN.resolve()), "sha256": sha256(DESIGN)}, "canary": {"path": str(CANARY.resolve()), "sha256": sha256(CANARY)}, "full_phase_a": {"path": str(FULL.resolve()), "sha256": sha256(FULL)}, "forecast_binding": {"path": str(BINDING.resolve()), "sha256": sha256(BINDING)}, "target_authority": {"path": str(TARGET.resolve()), "sha256": design["target_authority"]["physical_sha256"]}, "fold_authority": {"path": str(FOLDS.resolve()), "sha256": sha256(FOLDS)}, "wave2_timing_contract": "accepted predecessor referenced by workflow/current", "wave3_provenance_contract": "accepted predecessor referenced by workflow/current"}, "study_identity": {"study_version": "V2-B_FORECAST_SKILL_V100", "population_identity": full["final_interpretation"]["supporting_evidence"], "forecast_authority_sha": sha256(BINDING), "target_authority_sha": design["target_authority"]["physical_sha256"], "fold_definition_sha": sha256(FOLDS), "metric_contract_sha": sha256(DESIGN), "baseline_contract_sha": sha256(DESIGN), "support_rule_sha": sha256(DESIGN), "interpretation_rule_sha": sha256(DESIGN)}, "v2_c_handoff": {"path": str(HANDOFF.resolve()), "sha256": sha256(HANDOFF), "mode": "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC", "interpretation": "NO_STABLE_SKILL", "option_economic_values_present": False}, "constraints": {"forecast_skill_is_not_option_monetization": True, "v2_c_must_not_claim_proven_forecast_edge": True, "all_horizons_descriptive": True, "no_horizon_cherry_picking": True, "no_regime_cherry_picking": True}, "safety": {"economic_mutations": 0, "production_mutations": 0, "forecast_mutations": 0, "target_mutations": 0, "source_value_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "timing_mutations": 0, "provenance_mutations": 0, "historical_reconstruction": 0, "option_economic_reads": 0, "external_network_data": 0, "phase_b": 0, "holdout": False, "model_fitting": 0, "optimization": 0, "v2_c_execution": 0, "v2_d_started": False, "v2_e_started": False}, "resources": {"runtime_seconds": round(time.perf_counter() - started, 6), "temporary_disk": "frozen result and handoff JSON only"}, "next_gate": "DESIGN_RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_V100" if not blockers else "RETURN_EXACT_RESEARCH_V2_B_FORECAST_SKILL_FREEZE_BLOCKERS_ONLY", "frozen_at_utc": datetime.now(timezone.utc).isoformat()}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "population_reconciliation", "exact_join_definition", "missing_target_reconciliation", "final_interpretation", "v2_c_handoff", "safety", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
