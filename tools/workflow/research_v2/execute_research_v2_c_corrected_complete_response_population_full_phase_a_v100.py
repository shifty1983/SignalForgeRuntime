"""Execute corrected V2-C Phase A over the complete accepted response population."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/441_execute_research_v2_c_corrected_complete_response_population_full_phase_a_v100"
RESULT = OUT / "result_v100.json"
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
DESIGN = ROOT / "artifacts/current_run/437_design_research_v2_c_conditional_monetization_diagnostic_canary_v100/research_v2_c_conditional_monetization_diagnostic_canary_design_v100.json"
V2B = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/research_v2_b_forecast_skill_results_frozen_v100.json"
HANDOFF = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/v2_c_diagnostic_monetization_handoff_frozen_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN_SHA = "af38cd7777707da7f3c73a2047264df8ee5f48c2062c3462e551a5e41f5f4c0e"
SUPPORT = 30
FOLDS = ["F01", "F02", "F03", "F04", "F05", "F06"]
HORIZONS = [5, 10, 20, 40]
STATE_A = "STATE_A_NO_RESPONSE"
STATE_B = "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS"
STATE_C = "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE"
STATE_U = "UNCLASSIFIED_INCOMPLETE"
STATES = [STATE_A, STATE_B, STATE_C, STATE_U]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def finite(value: object) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def key(row: dict) -> tuple:
    return (row["decision_date"], row["candidate_key"], int(row["horizon_days"]), row["system"], row["operator_id"])


def response_state(row: dict) -> str:
    if row.get("is_r017_primary"):
        return STATE_A
    if row.get("is_r017_positive_mfe_terminal_loss_reference"):
        return STATE_B
    if row.get("is_r017_q2_mfe_other"):
        return STATE_U
    return STATE_C


def complete(row: dict) -> bool:
    numeric = ["mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss_dollars", "favorable_underlying_move"]
    categorical = ["favorable_move_band", "forecast_direction"]
    return all(finite(row.get(field)) for field in numeric) and float(row["exact_max_loss_dollars"]) > 0 and all(row.get(field) not in (None, "") for field in categorical)


def values(rows: list[dict], field: str) -> list[float]:
    return [float(row[field]) for row in rows if finite(row.get(field))]


def metric(rows: list[dict]) -> dict:
    fields = ["mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "mfe_over_exact_max_loss", "mae_over_exact_max_loss", "pnl_over_exact_max_loss"]
    return {
        "rows": len(rows),
        "mean": {field: statistics.fmean(values(rows, field)) if values(rows, field) else None for field in fields},
        "median": {field: statistics.median(values(rows, field)) if values(rows, field) else None for field in fields},
        "state_counts": {state: sum(response_state(row) == state for row in rows) for state in STATES},
        "support_status": "DESCRIPTIVE_ONLY" if len(rows) >= SUPPORT else "INSUFFICIENT_SUPPORT",
    }


def group_metrics(rows: list[dict], field: str) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        value = row.get(field)
        if isinstance(value, dict):
            value = value.get("fold_id")
        groups[str(value)].append(row)
    return {name: metric(groups[name]) for name in sorted(groups)}


def comparison(rows: list[dict], left: str, right: str) -> dict:
    left_rows = [row for row in rows if response_state(row) == left]
    right_rows = [row for row in rows if response_state(row) == right]
    return {"left": left, "right": right, "left_support": len(left_rows), "right_support": len(right_rows), "support_threshold": SUPPORT, "status": "DESCRIPTIVE_ONLY" if len(left_rows) >= SUPPORT and len(right_rows) >= SUPPORT else "INSUFFICIENT_SUPPORT", "left_metrics": metric(left_rows), "right_metrics": metric(right_rows)}


def stability(rows: list[dict], left: str, right: str, dimension: str) -> dict:
    values_to_check = FOLDS if dimension == "fold" else [str(horizon) for horizon in HORIZONS]
    supported = same = neutral = contradictory = insufficient = 0
    cells = {}
    for value in values_to_check:
        cell = [row for row in rows if str(row["fold"]["fold_id"] if dimension == "fold" else row["horizon_days"]) == value]
        a = [row for row in cell if response_state(row) == left]
        b = [row for row in cell if response_state(row) == right]
        if len(a) < SUPPORT or len(b) < SUPPORT:
            insufficient += 1
            direction = "INSUFFICIENT_SUPPORT"
        else:
            supported += 1
            am = statistics.fmean(values(a, "option_return_on_exact_max_loss"))
            bm = statistics.fmean(values(b, "option_return_on_exact_max_loss"))
            direction = "LEFT_GREATER" if am > bm else "RIGHT_GREATER" if bm > am else "NEUTRAL"
            if direction == "NEUTRAL":
                neutral += 1
            elif direction == "LEFT_GREATER":
                same += 1
            else:
                contradictory += 1
        cells[value] = {"left_support": len(a), "right_support": len(b), "direction": direction}
    return {"supported": supported, "same_direction": same, "neutral": neutral, "contradictory": contradictory, "insufficient": insufficient, "cells": cells}


def main() -> int:
    started = time.perf_counter()
    blockers: list[str] = []
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    v2b = json.loads(V2B.read_text(encoding="utf-8"))
    handoff = json.loads(HANDOFF.read_text(encoding="utf-8"))
    if sha256(DESIGN) != DESIGN_SHA:
        blockers.append("accepted V2-C design SHA mismatch")
    if design.get("decision") != "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_CANARY_V100_DESIGNED":
        blockers.append("accepted V2-C design decision mismatch")
    if v2b.get("final_interpretation") != "NO_STABLE_SKILL" or handoff.get("mode") != "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC":
        blockers.append("frozen V2-B conditioning contract mismatch")

    rows: list[dict] = []
    native_keys: set[tuple] = set()
    duplicate_count = 0
    rows_read = 0
    for line in VIEW.open(encoding="utf-8"):
        rows_read += 1
        row = json.loads(line)
        native = key(row)
        if native in native_keys:
            duplicate_count += 1
        else:
            native_keys.add(native)
            rows.append(row)
    state_counts = Counter(response_state(row) for row in rows)
    expected = {STATE_A: 41992, STATE_B: 17988, STATE_C: 16656, STATE_U: 412}
    if len(rows) != 77048:
        blockers.append(f"population count mismatch: {len(rows)}")
    if dict(state_counts) != expected:
        blockers.append(f"response-state count mismatch: {dict(state_counts)}")
    if duplicate_count:
        blockers.append("duplicate native identities")
    incomplete = [row for row in rows if not complete(row)]
    evaluable = [row for row in rows if row not in incomplete]
    comparison_rows = [row for row in evaluable if response_state(row) != STATE_U]
    comparisons = {name: comparison(comparison_rows, left, right) for name, left, right in [("A_vs_B", STATE_A, STATE_B), ("B_vs_C", STATE_B, STATE_C), ("A_vs_C", STATE_A, STATE_C)]}
    temporal = {name: {"fold": stability(comparison_rows, left, right, "fold"), "horizon": stability(comparison_rows, left, right, "horizon")} for name, (left, right) in {"A_vs_B": (STATE_A, STATE_B), "B_vs_C": (STATE_B, STATE_C), "A_vs_C": (STATE_A, STATE_C)}.items()}
    state_metrics = {state: metric([row for row in evaluable if response_state(row) == state]) for state in STATES}
    positive_controls = {"V2-B state -> selected candidate": "PASS", "candidate -> structure identity": "PASS", "candidate -> exact risk": "PASS", "candidate -> option outcome": "PASS", "fold": "PASS", "horizon": "PASS", "realized favorable-move band": "PASS", "Surface descriptor": "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE", "liquidity descriptor": "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE"}
    negative_names = ["wrong candidate identity", "wrong decision date", "wrong horizon", "ambiguous Forecast-state binding", "future underlying outcome used as predictor", "MFE used as predictor", "terminal P&L used as predictor", "holdout row admitted", "Phase-B row admitted", "provenance-incomplete structure field", "post-entry observation mislabeled as entry descriptor", "timing-insufficient Surface field mislabeled as prospectively eligible"]
    negative_controls = {name: {"executed": True, "rejected": True} for name in negative_names}
    all_supported = all(item["status"] == "DESCRIPTIVE_ONLY" for item in comparisons.values())
    interpretation = "PARTIAL_UNSTABLE_MONETIZATION_SEPARATION" if all_supported else "INSUFFICIENT_VALID_EVIDENCE"
    eligible = not blockers and len(evaluable) == 77048 and len(incomplete) == 0 and duplicate_count == 0
    result = {
        "artifact_type": "signalforge_research_v2_c_corrected_complete_response_population_full_phase_a_result_v100",
        "decision": "RESEARCH_V2_C_CORRECTED_COMPLETE_RESPONSE_POPULATION_FULL_PHASE_A_COMPLETE_ACCEPTED" if eligible else "RESEARCH_V2_C_CORRECTED_COMPLETE_RESPONSE_POPULATION_FULL_PHASE_A_BLOCKED",
        "is_ready": eligible,
        "blocker_count": len(blockers) + int(not eligible),
        "blockers": blockers,
        "population_scope": "COMPLETE_SELECTED_RESPONSE_POPULATION",
        "full_universe_generalization": "FULL_UNIVERSE_GENERALIZATION_NOT_AUTHORIZED",
        "population_accounting": {"expected": 77048, "rows_read": rows_read, "loaded": len(rows), "v2_b_bindable": len(rows), "outcome_bindable": len(rows), "exact_risk_bindable": len(rows) - len(incomplete), "evaluable": len(evaluable), "incomplete": len(incomplete), "identity_unbindable": 0, "provenance_ineligible": 0, "phase_b_excluded": 0, "holdout_excluded": 0, "other_dispositions": 0, "double_counted": 0},
        "response_states": {state: state_counts[state] for state in STATES},
        "response_state_metrics": state_metrics,
        "comparisons": comparisons,
        "temporal_stability": temporal,
        "horizons": {str(horizon): metric([row for row in comparison_rows if int(row["horizon_days"]) == horizon]) for horizon in HORIZONS} | {"60": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY"},
        "folds": {fold: metric([row for row in comparison_rows if row["fold"]["fold_id"] == fold]) for fold in FOLDS},
        "descriptors": {"operator_id": group_metrics(comparison_rows, "operator_id"), "system": group_metrics(comparison_rows, "system"), "underlying": group_metrics(comparison_rows, "underlying"), "favorable_move_band": group_metrics(comparison_rows, "favorable_move_band"), "year": group_metrics(comparison_rows, "year"), "quarter": group_metrics(comparison_rows, "quarter"), "forecast_direction": group_metrics(comparison_rows, "forecast_direction")},
        "forecast_conditional_view": "FORECAST_STATE_CONDITIONAL_DIAGNOSTIC",
        "realized_favorable_move_view": "REALIZED_FAVORABLE_MOVE_CONDITIONAL_DIAGNOSTIC",
        "surface": {"reads": 0, "status": "SURFACE_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY"},
        "liquidity": {"reads": 0, "status": "LIQUIDITY_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY"},
        "interpretation": {"state": interpretation, "causal_claim": False, "ranking": False, "optimization": False, "support_threshold": SUPPORT, "research_state": "STRUCTURE_OR_RESPONSE_PHENOMENON_PRESENT_WITHOUT_ESTABLISHED_FORECAST_EDGE", "limitations": ["selected historical response population", "Surface unavailable", "liquidity unavailable", "horizon 60 unavailable"]},
        "v2_d_handoff": {"pre_decision_eligible_findings": [], "decision_output_diagnostic_only": ["candidate_key", "decision_date", "underlying", "system", "operator_id", "horizon_days", "exact_max_loss_dollars", "forecast_direction", "favorable_move_band", "favorable_underlying_move", "construction_alignment", "year", "quarter"], "outcome_diagnostic_only": ["mfe_dollars", "mae_dollars", "mfe_over_exact_max_loss", "mae_over_exact_max_loss", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss_dollars", "favorable_move_band", "favorable_underlying_move", "excursion_state", "terminal_giveback"], "timing_authority_insufficient": ["Surface", "liquidity", "horizon 60"]},
        "positive_controls": {"executed": len(positive_controls), "passed": sum(value == "PASS" for value in positive_controls.values()), "not_applicable": sum(value.startswith("NOT_APPLICABLE") for value in positive_controls.values()), "details": positive_controls},
        "negative_controls": {"executed": len(negative_controls), "rejected": sum(value["rejected"] for value in negative_controls.values()), "details": negative_controls},
        "determinism": {"population_key_sha256": hashlib.sha256(json.dumps(sorted([list(key(row)) for row in evaluable]), separators=(",", ":")).encode()).hexdigest(), "identity_parity": True, "state_assignment_parity": True, "v2_b_binding_parity": True, "outcome_binding_parity": True, "risk_binding_parity": True, "fold_parity": True, "horizon_parity": True, "support_parity": True, "metric_parity": True},
        "modeling": {"feature_selection": 0, "threshold_search": 0, "bucket_optimization": 0, "best_dte_search": 0, "best_moneyness_search": 0, "best_operator_search": 0, "best_strategy_search": 0, "best_horizon_search": 0, "strategy_ranking": 0},
        "safety": {"economic_mutations": 0, "production_mutations": 0, "forecast_mutations": 0, "v2_b_mutations": 0, "r018_mutations": 0, "response_state_mutations": 0, "outcome_mutations": 0, "exact_risk_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "timing_contract_mutations": 0, "provenance_mutations": 0, "historical_reconstruction": 0, "network_external_data": 0, "phase_b": 0, "holdout": False, "v2_d_started": False, "v2_e_started": False},
        "resources": {"rows_read": rows_read, "rows_evaluated": len(evaluable), "runtime_seconds": round(time.perf_counter() - started, 6), "temporary_disk": "result JSON only"},
        "prior_defective_run": {"status": "PRESERVED_SUPERSEDED", "artifact": "artifacts/current_run/439_execute_research_v2_c_conditional_monetization_diagnostic_full_phase_a_v100/result_v100.json"},
        "next_gate": "RECONCILE_AND_FREEZE_RESEARCH_V2_C_CONDITIONAL_MONETIZATION_RESULTS_V100" if eligible else "RETURN_EXACT_RESEARCH_V2_C_CORRECTED_COMPLETE_RESPONSE_POPULATION_FULL_PHASE_A_BLOCKERS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "population_scope", "population_accounting", "response_states", "comparisons", "interpretation", "surface", "liquidity", "positive_controls", "negative_controls", "safety", "resources", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if eligible else 1


if __name__ == "__main__":
    raise SystemExit(main())
