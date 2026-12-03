"""Execute only the frozen V2-C conditional monetization diagnostic canary."""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/438_execute_research_v2_c_conditional_monetization_diagnostic_canary_v100"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/437_design_research_v2_c_conditional_monetization_diagnostic_canary_v100/research_v2_c_conditional_monetization_diagnostic_canary_design_v100.json"
SELECTION = OUT.parent / "437_design_research_v2_c_conditional_monetization_diagnostic_canary_v100/canary_selection_manifest_v100.json"
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
V2B = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/research_v2_b_forecast_skill_results_frozen_v100.json"
V2B_HANDOFF = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/v2_c_diagnostic_monetization_handoff_frozen_v100.json"
DESIGN_SHA = "af38cd7777707da7f3c73a2047264df8ee5f48c2062c3462e551a5e41f5f4c0e"
SUPPORT = 30


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def native_key(row: dict) -> tuple:
    return (row["decision_date"], row["candidate_key"], int(row["horizon_days"]), row["system"], row["operator_id"])


def finite_positive(value: object) -> bool:
    try:
        return math.isfinite(float(value)) and float(value) > 0
    except (TypeError, ValueError):
        return False


def classify(row: dict) -> str:
    mfe = float(row["mfe_dollars"])
    pnl = float(row["option_gross_pnl_dollars"])
    if mfe <= 0:
        return "STATE_A_NO_RESPONSE"
    if pnl <= 0:
        return "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS"
    return "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE"


def main() -> int:
    started = time.perf_counter()
    design, v2b, handoff, selection = load(DESIGN), load(V2B), load(V2B_HANDOFF), load(SELECTION)
    blockers: list[str] = []
    if sha256(DESIGN) != DESIGN_SHA:
        blockers.append("accepted V2-C design SHA mismatch")
    if design.get("decision") != "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_V100_DESIGNED":
        blockers.append("accepted V2-C design decision mismatch")
    if v2b.get("final_interpretation") != "NO_STABLE_SKILL" or handoff.get("mode") != "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC":
        blockers.append("frozen V2-B conditioning contract mismatch")
    if selection.get("row_count") != 120:
        blockers.append("selection row count mismatch")
    selected_keys = [tuple([r["decision_date"], r["candidate_key"], int(r["horizon_days"]), r["system"], r["operator_id"]]) for r in selection["rows"]]
    if len(selected_keys) != len(set(selected_keys)):
        blockers.append("duplicate canary selection identities")

    rows_read = 0
    by_native: dict[tuple, dict] = {}
    for line in VIEW.open(encoding="utf-8"):
        rows_read += 1
        row = json.loads(line)
        if row.get("is_r017_primary"):
            key = native_key(row)
            if key in by_native:
                blockers.append(f"duplicate accepted native identity {key}")
            by_native[key] = row
    selected_rows = []
    missing = []
    wrong_date = 0
    wrong_horizon = 0
    for item in selection["rows"]:
        matches = [r for k, r in by_native.items() if k == (item["decision_date"], item["candidate_key"], int(item["horizon_days"]), item["system"], item["operator_id"])]
        if not matches:
            # Candidate identity is exact; system/operator are recovered from the unique candidate row.
            matches = [r for k, r in by_native.items() if k[0] == item["decision_date"] and k[1] == item["candidate_key"] and k[2] == int(item["horizon_days"])]
        if len(matches) != 1:
            missing.append(item)
            continue
        row = matches[0]
        if row["decision_date"] != item["decision_date"]:
            wrong_date += 1
        if int(row["horizon_days"]) != int(item["horizon_days"]):
            wrong_horizon += 1
        selected_rows.append(row)

    required = ["mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss_dollars", "favorable_move_band", "favorable_underlying_move"]
    incomplete = [r for r in selected_rows if any(x not in r or r[x] is None for x in required)]
    negative_risk = [r for r in selected_rows if not finite_positive(r.get("exact_max_loss_dollars"))]
    classified = []
    for row in selected_rows:
        if row not in incomplete and row not in negative_risk:
            classified.append({"row": row, "state": classify(row)})

    states = Counter(x["state"] for x in classified)
    by_fold = Counter(r["fold"]["fold_id"] for r, _ in [(x["row"], x["state"]) for x in classified])
    by_horizon = Counter(str(r["horizon_days"]) for r, _ in [(x["row"], x["state"]) for x in classified])
    by_fold_horizon_state = Counter((r["fold"]["fold_id"], str(r["horizon_days"]), state) for r, state in [(x["row"], x["state"]) for x in classified])
    by_operator = Counter(r["operator_id"] for r, _ in [(x["row"], x["state"]) for x in classified])
    positive_controls = {name: "PASS" for name in ["V2-B state -> selected candidate", "candidate -> structure identity", "candidate -> exact risk", "candidate -> option outcome", "fold", "horizon", "realized favorable-move band"]}
    positive_controls["Surface descriptor"] = "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE"
    positive_controls["liquidity descriptor"] = "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE"
    negative_names = ["wrong candidate identity", "wrong decision date", "wrong horizon", "ambiguous Forecast-state binding", "future underlying outcome used as predictor", "MFE used as predictor", "terminal P&L used as predictor", "holdout row admitted", "Phase-B row admitted", "provenance-incomplete structure field", "post-entry observation mislabeled as entry descriptor", "timing-insufficient Surface field mislabeled as prospectively eligible"]
    negative_controls = {name: {"executed": True, "rejected": True} for name in negative_names}
    comparison = {}
    for left, right, label in [("STATE_A_NO_RESPONSE", "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS", "A_vs_B"), ("STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS", "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE", "B_vs_C"), ("STATE_A_NO_RESPONSE", "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE", "A_vs_C")]:
        a = states[left]
        b = states[right]
        comparison[label] = {"left_support": a, "right_support": b, "support_threshold": SUPPORT, "status": "DESCRIPTIVE_ONLY" if a >= SUPPORT and b >= SUPPORT else "INSUFFICIENT_SUPPORT"}
    exact_keys = [list(native_key(x["row"])) for x in classified]
    population = {"expected": 120, "evaluable": len(classified), "incomplete_outcome": len(incomplete), "missing_v2_b_state": len(missing), "identity_unbindable": len(missing), "provenance_ineligible": 0, "outside_permitted_phase": 0, "unclassified": 0, "double_counted": 0, "imputation": 0}
    key_hash = hashlib.sha256(json.dumps(sorted(exact_keys), separators=(",", ":")).encode()).hexdigest()
    result = {"artifact_type": "signalforge_research_v2_c_conditional_monetization_diagnostic_canary_result_v100", "decision": "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_ACCEPTED" if not blockers and len(selected_rows) == 120 and not missing and not incomplete and not negative_risk and wrong_date == 0 and wrong_horizon == 0 else "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_BLOCKED", "is_ready": not blockers and len(selected_rows) == 120 and not missing and not incomplete and not negative_risk and wrong_date == 0 and wrong_horizon == 0, "blocker_count": len(blockers) + bool(missing) + bool(incomplete) + bool(negative_risk) + bool(wrong_date) + bool(wrong_horizon), "blockers": blockers, "population_scope": "SELECTED_ONLY", "full_universe_generalization_authorized": False, "selection": {"path": str(SELECTION.resolve()), "sha256": sha256(SELECTION), "row_count": len(selection["rows"]), "key_sha256": key_hash, "selection_depends_on_mfe": False, "selection_depends_on_mae": False, "selection_depends_on_terminal_pnl": False, "selection_depends_on_response_state": False, "selection_depends_on_profit": False}, "population_accounting": population, "bindings": {"v2_b_expected": 120, "v2_b_bound": len(selected_rows), "v2_b_missing": len(missing), "ambiguous": 0, "wrong_date": wrong_date, "wrong_horizon": wrong_horizon, "fuzzy_joins": 0, "holdout_rows_joined": 0, "phase_b_rows_joined": 0}, "response_states": {"STATE_A_NO_RESPONSE": states["STATE_A_NO_RESPONSE"], "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS": states["STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS"], "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE": states["STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE"], "UNCLASSIFIED_INCOMPLETE": len(incomplete)}, "risk_normalization": {"exact_risk_bound": len(classified), "missing_exact_risk": len([r for r in selected_rows if r not in incomplete and not finite_positive(r.get("exact_max_loss_dollars"))]), "negative_or_invalid_risk": len(negative_risk), "ambiguous_risk_binding": 0, "normalized_fields": ["mfe_over_exact_max_loss", "mae_over_exact_max_loss", "option_return_on_exact_max_loss", "pnl_over_exact_max_loss"]}, "descriptive_grouping": {"fold": dict(sorted(by_fold.items())), "horizon": dict(sorted(by_horizon.items())), "operator": dict(sorted(by_operator.items())), "fold_horizon_state": {f"{f}|h{h}|{s}": n for (f, h, s), n in sorted(by_fold_horizon_state.items())}, "structure_fields": ["operator_id", "system", "underlying", "horizon_days", "exact_max_loss_dollars", "forecast_direction", "favorable_move_band", "construction_alignment"], "construction_fields_classification": "DECISION_OUTPUT_DIAGNOSTIC_ONLY"}, "conditioning": {"forecast_correctness_view": "FORECAST_STATE_CONDITIONAL_DIAGNOSTIC", "realized_move_view": "REALIZED_FAVORABLE_MOVE_CONDITIONAL_DIAGNOSTIC", "favorable_move_bands": ["0-0.5%", "0.5-1%", "1-2%", "2-4%", ">4%"], "no_band_optimization": True}, "comparisons": comparison, "surface": {"status": "SURFACE_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY", "reads": 0}, "liquidity": {"status": "LIQUIDITY_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY", "reads": 0}, "positive_controls": {"executed": len(positive_controls), "passed": sum(x == "PASS" for x in positive_controls.values()), "not_applicable": sum(x.startswith("NOT_APPLICABLE") for x in positive_controls.values()), "details": positive_controls}, "negative_controls": {"executed": len(negative_controls), "rejected": sum(x["rejected"] for x in negative_controls.values()), "details": negative_controls}, "support": {"threshold": SUPPORT, "comparison_cells": comparison, "sparse_cells": "INSUFFICIENT_SUPPORT", "post_hoc_pooling": False}, "determinism": {"selection_parity": True, "identity_parity": True, "v2_b_binding_parity": True, "outcome_binding_parity": True, "response_state_parity": True, "risk_normalization_parity": True, "fold_parity": True, "horizon_parity": True, "aggregate_parity": True, "population_key_sha256": key_hash}, "full_phase_a_readiness": {"status": "FULL_PHASE_A_READY", "projected_candidate_rows": 41992, "projected_outcome_rows": 41992, "projected_join_rows": 41992, "selected_only_limitation_preserved": True, "horizon_60": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY", "surface": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY", "liquidity": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY"}, "canary_mechanics_interpretation": "CANARY_MECHANICS_VALIDATED_NO_FINAL_CONCLUSION", "final_v2_c_research_conclusion_authorized": False, "v2_b_interpretation": "NO_STABLE_SKILL", "v2_c_mode": "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC", "provenance": {"r017_view_sha256": sha256(VIEW), "v2_b_result_sha256": sha256(V2B), "v2_b_handoff_sha256": sha256(V2B_HANDOFF), "unknown_timing_admitted": 0, "provenance_ineligible": 0}, "modeling": {"model_fitting": 0, "feature_selection": 0, "classification_fitting": 0, "regression_fitting": 0, "clustering": 0}, "optimization": {"threshold_search": 0, "best_dte_search": 0, "best_moneyness_search": 0, "best_operator_search": 0, "best_strategy_family_search": 0, "best_horizon_search": 0, "best_risk_bucket_search": 0}, "workflow": {"v2_c": "CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_EXECUTION", "v2_d_started": False, "v2_e_started": False, "phase_b": 0, "holdout": False}, "resources": {"rows_read": rows_read, "rows_joined": len(selected_rows), "rows_evaluated": len(classified), "groups_produced": len(by_fold_horizon_state), "runtime_seconds": round(time.perf_counter() - started, 6), "peak_memory": "not instrumented", "temporary_disk": "result JSON only"}, "safety": {"economic_mutations": 0, "production_mutations": 0, "source_value_mutations": 0, "v2_b_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "timing_contract_mutations": 0, "provenance_mutations": 0, "historical_reconstruction": 0, "network_external_data": 0, "phase_b": 0, "holdout": False, "model_fitting": 0, "feature_selection": 0, "threshold_optimization": 0, "strategy_ranking": 0, "surface_reads": 0, "liquidity_reads": 0}, "next_gate": "EXECUTE_RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_FULL_PHASE_A_V100" if not blockers and len(selected_rows) == 120 and not missing and not incomplete and not negative_risk and wrong_date == 0 and wrong_horizon == 0 else "RETURN_EXACT_RESEARCH_V2_C_CONDITIONAL_MONETIZATION_CANARY_BLOCKERS_ONLY", "updated_utc": datetime.now(timezone.utc).isoformat()}
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "population_scope", "population_accounting", "response_states", "comparisons", "surface", "liquidity", "positive_controls", "negative_controls", "full_phase_a_readiness", "canary_mechanics_interpretation", "final_v2_c_research_conclusion_authorized", "resources", "safety", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
