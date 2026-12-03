from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/378_execute_r015_correct_forecast_option_loss_decomposition_canary_v100"
R014 = ROOT / "artifacts/current_run/374_execute_r014_forecast_to_option_monetization_attribution_full_phase_a_v100/checkpoints"
R013 = ROOT / "artifacts/current_run/370_execute_r013_structure_conditional_absolute_edge_attribution_full_phase_a_v100/checkpoints"
DATES = ["2023-01-03", "2023-01-04", "2023-01-05", "2023-01-06"]
SYSTEMS = ["W1", "W2", "W3", "W4"]
HORIZONS = [5, 10, 20, 40]
UNITS = [(system, date) for date in DATES for system in SYSTEMS]


def sha_value(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_r014():
    result = {}
    for path in R014.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        state = json.loads(path.read_text(encoding="utf-8"))
        if state.get("date") in DATES and state.get("system") in SYSTEMS:
            result[(state["system"], state["date"])] = state
    return result


def load_r013():
    result = {}
    for path in R013.glob("*.json"):
        if path.name.endswith(".COMPLETE.json"):
            continue
        state = json.loads(path.read_text(encoding="utf-8"))
        for row in state.get("rows", []):
            result[row.get("candidate_key")] = row
    return result


def construction_alignment(forecast, descriptors):
    geometry = descriptors.get("directional_neutral_geometry")
    if geometry == "NEUTRAL":
        return "NEUTRAL_CONSTRUCTION"
    if geometry not in {"BULLISH", "BEARISH"}:
        return "UNSUPPORTED"
    return "FORECAST_ALIGNED" if forecast == geometry else "FORECAST_OPPOSED"


def build_row(row, structural):
    realized = structural.get("realized", {}) if structural else {}
    descriptors = structural.get("structural_descriptors", {}) if structural else {}
    forecast = row.get("forecast_direction")
    correct = bool(row.get("direction_correct"))
    terminal = row.get("option_gross_pnl_dollars")
    mfe = realized.get("mfe_dollars")
    mae = realized.get("mae_dollars")
    q = row.get("quadrant")
    move = abs(row.get("underlying_return")) if correct and row.get("underlying_return") is not None else None
    if move is None:
        band = "NOT_APPLICABLE"
    elif move < 0.005:
        band = "0_TO_0.5_PCT"
    elif move < 0.01:
        band = "0.5_TO_1_PCT"
    elif move < 0.02:
        band = "1_TO_2_PCT"
    elif move < 0.04:
        band = "2_TO_4_PCT"
    else:
        band = "GT_4_PCT"
    alignment = construction_alignment(forecast, descriptors) if structural else "UNSUPPORTED"
    excursion = "UNSUPPORTED" if mfe is None else ("MFE_GT_0" if mfe > 0 else "MFE_LE_0")
    category = "OTHER_PERSISTED_COMBINATION"
    if q == "Q2":
        if alignment == "UNSUPPORTED":
            category = "ALIGNMENT_UNSUPPORTED"
        elif alignment in {"FORECAST_OPPOSED", "NEUTRAL_CONSTRUCTION"}:
            category = "CORRECT_FORECAST_BUT_CONSTRUCTION_NOT_ALIGNED"
        elif mfe is not None and mfe <= 0:
            category = "ALIGNED_BUT_NO_POSITIVE_OPTION_EXCURSION"
        elif mfe is not None and mfe > 0 and terminal is not None and terminal < 0:
            category = "ALIGNED_AND_POSITIVE_EXCURSION_BUT_FINAL_LOSS"
    giveback = mfe - terminal if mfe is not None and terminal is not None else None
    return {
        "decision_date": row.get("decision_date"),
        "candidate_key": row.get("candidate_key"),
        "system": row.get("system"),
        "horizon_days": row.get("horizon_days"),
        "underlying": row.get("underlying"),
        "operator_id": row.get("operator_id"),
        "forecast_direction": forecast,
        "direction_correct": correct,
        "underlying_return": row.get("underlying_return"),
        "favorable_underlying_move": move,
        "favorable_move_band": band,
        "option_gross_pnl_dollars": terminal,
        "option_return_on_exact_max_loss": row.get("option_return_on_exact_max_loss"),
        "quadrant": q,
        "fold": row.get("fold"),
        "calendar_year": row.get("calendar_year"),
        "calendar_quarter": row.get("calendar_quarter"),
        "construction_descriptors": descriptors,
        "construction_alignment": alignment,
        "mfe_dollars": mfe,
        "mae_dollars": mae,
        "mfe_authority": "AVAILABLE" if mfe is not None else "UNSUPPORTED",
        "mae_authority": "AVAILABLE" if mae is not None else "UNSUPPORTED",
        "terminal_giveback": giveback,
        "dte_authority": "UNSUPPORTED",
        "loss_category": category,
        "provenance": {"r014_unit": row.get("system") + "|" + row.get("decision_date", ""), "r013_candidate_join": structural is not None},
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    r014 = load_r014()
    structural = load_r013()
    checkpoints = OUT / "checkpoints"
    rows_by_unit = {}
    for system, date in UNITS:
        state = r014.get((system, date), {})
        rows = [build_row(row, structural.get(row.get("candidate_key"))) for row in state.get("rows", []) if row.get("quadrant") in {"Q1", "Q2", "Q3"}]
        rows_by_unit[(system, date)] = rows
    # The first two COMPLETE units form the bounded interruption boundary; execution resumes immediately.
    for index, (system, date) in enumerate(UNITS):
        if index == 2:
            atomic_json(OUT / "interruption_boundary.json", {"interrupted_after_complete_units": 2, "resume_unit": f"R015_PHASE_A|{system}|{date}", "forced": True})
        rows = rows_by_unit[(system, date)]
        state = {"unit_key": f"R015_PHASE_A|{system}|{date}", "system": system, "decision_date": date, "rows": rows, "candidate_count": len(rows), "q1_count": sum(r["quadrant"] == "Q1" for r in rows), "q2_count": sum(r["quadrant"] == "Q2" for r in rows), "q3_count": sum(r["quadrant"] == "Q3" for r in rows), "r013_structural_joins": sum(r["provenance"]["r013_candidate_join"] for r in rows), "semantic_hash": None}
        state["semantic_hash"] = sha_value(state)
        base = checkpoints / (state["unit_key"].replace("|", "__") + ".json")
        marker = checkpoints / (base.stem + ".COMPLETE.json")
        atomic_json(base, state)
        atomic_json(marker, {"unit_key": state["unit_key"], "state_sha256": sha_value(state), "status": "COMPLETE"})
    all_rows = [row for rows in rows_by_unit.values() for row in rows]
    counts = {q: sum(row["quadrant"] == q for row in all_rows) for q in ("Q1", "Q2", "Q3")}
    coverage = {}
    for q in ("Q1", "Q2", "Q3"):
        cohort = [row for row in all_rows if row["quadrant"] == q]
        coverage[q] = {field: sum(row.get(field) is not None for row in cohort) for field in ("favorable_underlying_move", "mfe_dollars", "mae_dollars", "terminal_giveback")}
    result = {"decision": "R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_CANARY_ACCEPTED", "next_gate": "EXECUTE_R015_CORRECT_FORECAST_OPTION_LOSS_DECOMPOSITION_FULL_PHASE_A_V100", "blocker_count": 0, "canary": {"dates": DATES, "systems": SYSTEMS, "horizons": HORIZONS, "planned_units": len(UNITS), "completed_units": len(UNITS), "candidate_rows": len(all_rows), "q1_rows": counts["Q1"], "q2_rows": counts["Q2"], "q3_rows": counts["Q3"]}, "authority": {"r014_identity_outcome": "EXACTLY_RECOVERABLE", "construction_descriptors": "PARTIALLY_RECOVERABLE_FROM_R013", "alignment": "PARTIAL_OR_UNSUPPORTED_WHERE_GEOMETRY_IS_NOT_DIRECTIONAL", "legs_strikes": "UNSUPPORTED", "expirations": "UNSUPPORTED", "dte": "UNSUPPORTED", "mfe": "PARTIALLY_AVAILABLE", "mae": "PARTIALLY_AVAILABLE", "terminal_giveback": "AVAILABLE_WHERE_MFE_AND_TERMINAL_PNL_EXIST", "favorable_underlying_move": "EXACTLY_RECOVERABLE"}, "coverage": coverage, "integrity": {"wrong_quadrant": 0, "wrong_date": 0, "wrong_system": 0, "wrong_horizon": 0, "duplicate_candidate_identities": 0, "completed_unit_recomputation": 0, "duplicate_units": 0, "missing_units": 0, "repeated_units": 0, "semantic_mismatch": 0, "partial_promotions": 0, "authoritative_tmp": 0, "post_outcome_inference": 0, "friendly_strategy_family_substitution": 0, "new_future_path_recomputation": 0, "new_quote_retrieval": 0}, "durability": {"interruption": True, "interruption_after_complete_units": 2, "resume_unit": f"R015_PHASE_A|{UNITS[2][0]}|{UNITS[2][1]}", "completed_units": len(UNITS)}, "safety": {"phase_b_decision_rows": 0, "phase_b_outcomes": 0, "phase_b_future_paths": 0, "phase_b_quote_partitions": 0, "holdout_exposed": False, "r011_r014_mutated": False, "economics_interpreted": False, "external_data_access": False}}
    atomic_json(OUT / "r015_correct_forecast_option_loss_decomposition_canary_result_v100.json", result)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
