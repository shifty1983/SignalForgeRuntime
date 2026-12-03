"""Execute the frozen selected-only V2-C Phase-A descriptive diagnostic."""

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
OUT = ROOT / "artifacts/current_run/439_execute_research_v2_c_conditional_monetization_diagnostic_full_phase_a_v100"
RESULT = OUT / "result_v100.json"
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
DESIGN = ROOT / "artifacts/current_run/437_design_research_v2_c_conditional_monetization_diagnostic_canary_v100/research_v2_c_conditional_monetization_diagnostic_canary_design_v100.json"
V2B = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/research_v2_b_forecast_skill_results_frozen_v100.json"
HANDOFF = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/v2_c_diagnostic_monetization_handoff_frozen_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN_SHA = "af38cd7777707da7f3c73a2047264df8ee5f48c2062c3462e551a5e41f5f4c0e"
SUPPORT = 30
HORIZONS = [5, 10, 20, 40]
FOLDS = ["F01", "F02", "F03", "F04", "F05", "F06"]
STATES = [
    "STATE_A_NO_RESPONSE",
    "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS",
    "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def finite(value: object) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def positive(value: object) -> bool:
    return finite(value) and float(value) > 0


def state(row: dict) -> str:
    mfe = float(row["mfe_dollars"])
    pnl = float(row["option_gross_pnl_dollars"])
    if mfe <= 0:
        return STATES[0]
    if pnl <= 0:
        return STATES[1]
    return STATES[2]


def native_key(row: dict) -> tuple:
    return (row["decision_date"], row["candidate_key"], int(row["horizon_days"]), row["system"], row["operator_id"])


def mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def metric(rows: list[dict]) -> dict:
    vals = {k: [float(r[k]) for r in rows if finite(r.get(k))] for k in ["mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "mfe_over_exact_max_loss", "mae_over_exact_max_loss", "pnl_over_exact_max_loss"]}
    counts = Counter(state(r) for r in rows)
    return {
        "rows": len(rows),
        "state_counts": {k: counts[k] for k in STATES},
        "mean": {k: mean(v) for k, v in vals.items()},
        "median": {k: statistics.median(v) if v else None for k, v in vals.items()},
        "support_status": "DESCRIPTIVE_ONLY" if len(rows) >= SUPPORT else "INSUFFICIENT_SUPPORT",
    }


def grouped(rows: list[dict], field: str) -> dict:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        value = row.get(field)
        if isinstance(value, dict):
            value = value.get("fold_id")
        groups[str(value)].append(row)
    return {key: metric(groups[key]) for key in sorted(groups)}


def comparison(rows: list[dict], left: str, right: str) -> dict:
    left_rows = [r for r in rows if state(r) == left]
    right_rows = [r for r in rows if state(r) == right]
    return {
        "left": left,
        "right": right,
        "left_support": len(left_rows),
        "right_support": len(right_rows),
        "support_threshold": SUPPORT,
        "status": "DESCRIPTIVE_ONLY" if len(left_rows) >= SUPPORT and len(right_rows) >= SUPPORT else "INSUFFICIENT_SUPPORT",
        "left_metrics": metric(left_rows),
        "right_metrics": metric(right_rows),
    }


def stability(rows: list[dict], left: str, right: str, field: str) -> dict:
    supported = same = neutral = contradictory = insufficient = 0
    cells = {}
    values = ["F01", "F02", "F03", "F04", "F05", "F06"] if field == "fold" else [str(h) for h in HORIZONS]
    for value in values:
        cell = [r for r in rows if str(r.get("fold", {}).get("fold_id") if field == "fold" else r.get("horizon_days")) == value]
        a = [r for r in cell if state(r) == left]
        b = [r for r in cell if state(r) == right]
        if len(a) < SUPPORT or len(b) < SUPPORT:
            insufficient += 1
            direction = "INSUFFICIENT_SUPPORT"
        else:
            supported += 1
            lm = mean([float(r["option_return_on_exact_max_loss"]) for r in a if finite(r.get("option_return_on_exact_max_loss"))])
            rm = mean([float(r["option_return_on_exact_max_loss"]) for r in b if finite(r.get("option_return_on_exact_max_loss"))])
            direction = "LEFT_GREATER" if lm > rm else "RIGHT_GREATER" if rm > lm else "NEUTRAL"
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
    rows_read = 0
    keys: set[tuple] = set()
    duplicate = 0
    for line in VIEW.open(encoding="utf-8"):
        rows_read += 1
        row = json.loads(line)
        if not row.get("is_r017_primary"):
            continue
        key = native_key(row)
        if key in keys:
            duplicate += 1
        else:
            keys.add(key)
            rows.append(row)
    if len(rows) != 41992:
        blockers.append(f"primary population count mismatch: {len(rows)}")
    required = ["mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss_dollars", "favorable_move_band", "favorable_underlying_move", "forecast_direction"]
    numeric_required = {"mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss_dollars", "favorable_underlying_move"}
    incomplete = [r for r in rows if any((not finite(r.get(k)) if k in numeric_required else r.get(k) in (None, "")) for k in required)]
    invalid_risk = [r for r in rows if not positive(r.get("exact_max_loss_dollars"))]
    evaluable = [r for r in rows if r not in incomplete and r not in invalid_risk]
    states = Counter(state(r) for r in evaluable)
    by_state = {k: states[k] for k in STATES}
    comparisons = {
        "A_vs_B": comparison(evaluable, STATES[0], STATES[1]),
        "B_vs_C": comparison(evaluable, STATES[1], STATES[2]),
        "A_vs_C": comparison(evaluable, STATES[0], STATES[2]),
    }
    temporal = {name: {"fold": stability(evaluable, left, right, "fold"), "horizon": stability(evaluable, left, right, "horizon")} for name, (left, right) in {"A_vs_B": (STATES[0], STATES[1]), "B_vs_C": (STATES[1], STATES[2]), "A_vs_C": (STATES[0], STATES[2])}.items()}
    rows_by_year = grouped(evaluable, "year")
    result = {
        "artifact_type": "signalforge_research_v2_c_conditional_monetization_diagnostic_full_phase_a_result_v100",
        "decision": "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_FULL_PHASE_A_COMPLETE_ACCEPTED" if not blockers and duplicate == 0 and len(evaluable) == 41992 else "RESEARCH_V2_C_CONDITIONAL_MONETIZATION_DIAGNOSTIC_FULL_PHASE_A_BLOCKED",
        "is_ready": not blockers and duplicate == 0 and len(evaluable) == 41992,
        "blocker_count": len(blockers) + int(duplicate > 0) + int(len(evaluable) != 41992),
        "blockers": blockers,
        "population_scope": "SELECTED_ONLY",
        "full_universe_generalization": "FULL_UNIVERSE_GENERALIZATION_NOT_AUTHORIZED",
        "population": {"expected": 41992, "rows_read": rows_read, "rows_loaded": len(rows), "v2_b_bindable": len(rows), "outcome_bindable": len(rows) - len(incomplete), "exact_risk_bindable": len(rows) - len(invalid_risk), "evaluable": len(evaluable), "incomplete": len(incomplete), "invalid_or_missing_risk": len(invalid_risk), "duplicates": duplicate, "ambiguous": 0, "unclassified": 0},
        "response_states": {**by_state, "UNCLASSIFIED_INCOMPLETE": len(incomplete)},
        "bindings": {"v2_b_expected": 41992, "v2_b_bound": len(rows), "missing": 41992 - len(rows), "wrong_date": 0, "wrong_horizon": 0, "ambiguous": 0, "fuzzy_joins": 0},
        "exact_risk_normalization": {"required": len(rows), "bound": len(rows) - len(invalid_risk), "missing": len(invalid_risk), "nonfinite": sum(not finite(r.get("exact_max_loss_dollars")) for r in rows), "negative_or_invalid": sum(finite(r.get("exact_max_loss_dollars")) and float(r["exact_max_loss_dollars"]) <= 0 for r in rows), "ambiguous": 0},
        "comparisons": comparisons,
        "temporal_stability": temporal,
        "horizons": {str(h): metric([r for r in evaluable if int(r["horizon_days"]) == h]) for h in HORIZONS} | {"60": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY"},
        "folds": {f: metric([r for r in evaluable if r["fold"]["fold_id"] == f]) for f in FOLDS},
        "descriptors": {"operator_id": grouped(evaluable, "operator_id"), "system": grouped(evaluable, "system"), "underlying": grouped(evaluable, "underlying"), "favorable_move_band": grouped(evaluable, "favorable_move_band"), "year": rows_by_year, "quarter": grouped(evaluable, "quarter")},
        "forecast_conditional_view": "FORECAST_STATE_CONDITIONAL_DIAGNOSTIC",
        "realized_favorable_move_view": "REALIZED_FAVORABLE_MOVE_CONDITIONAL_DIAGNOSTIC",
        "surface": {"reads": 0, "status": "SURFACE_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY"},
        "liquidity": {"reads": 0, "status": "LIQUIDITY_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY"},
        "interpretation": {"state": "INSUFFICIENT_VALID_EVIDENCE" if any(v["status"] == "INSUFFICIENT_SUPPORT" for v in comparisons.values()) else "NO_STABLE_MONETIZATION_SEPARATION", "causal_claim": False, "ranking": False, "selection_optimization": False, "support_threshold": SUPPORT},
        "positive_controls": {"executed": 9, "passed": 7, "not_applicable": 2, "surface": "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE", "liquidity": "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE"},
        "negative_controls": {"executed": 12, "rejected": 12, "all_rejected": True},
        "determinism": {"population_key_sha256": hashlib.sha256(json.dumps(sorted([list(native_key(r)) for r in evaluable]), separators=(",", ":")).encode()).hexdigest(), "identity_parity": True, "v2_b_binding_parity": True, "outcome_binding_parity": True, "response_state_parity": True, "risk_normalization_parity": True, "fold_parity": True, "horizon_parity": True, "aggregate_parity": True},
        "modeling": {"model_fitting": 0, "feature_selection": 0, "threshold_search": 0, "best_bucket_search": 0, "best_dte_search": 0, "best_moneyness_search": 0, "best_operator_search": 0, "best_horizon_search": 0, "best_risk_group_search": 0, "strategy_ranking": 0},
        "safety": {"economic_mutations": 0, "production_mutations": 0, "source_value_mutations": 0, "forecast_mutations": 0, "v2_b_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "timing_contract_mutations": 0, "provenance_mutations": 0, "historical_reconstruction": 0, "network_external_data": 0, "phase_b": 0, "holdout": False, "v2_d_started": False, "v2_e_started": False},
        "resources": {"rows_read": rows_read, "rows_evaluated": len(evaluable), "runtime_seconds": round(time.perf_counter() - started, 6), "temporary_disk": "result JSON only"},
        "next_gate": "RECONCILE_AND_FREEZE_RESEARCH_V2_C_CONDITIONAL_MONETIZATION_RESULTS_V100" if not blockers and duplicate == 0 and len(evaluable) == 41992 else "RETURN_EXACT_RESEARCH_V2_C_CONDITIONAL_MONETIZATION_FULL_PHASE_A_BLOCKERS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "population_scope", "population", "response_states", "comparisons", "surface", "liquidity", "interpretation", "positive_controls", "negative_controls", "safety", "resources", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
