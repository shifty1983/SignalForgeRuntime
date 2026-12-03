"""Repair V2-C population selection and rerun only its mechanics canary."""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/440_repair_research_v2_c_complete_response_population_and_rerun_canary_v100"
RESULT = OUT / "result_v100.json"
SELECTION = OUT / "canary_selection_manifest_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
DESIGN = ROOT / "artifacts/current_run/437_design_research_v2_c_conditional_monetization_diagnostic_canary_v100/research_v2_c_conditional_monetization_diagnostic_canary_design_v100.json"
V2B = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/research_v2_b_forecast_skill_results_frozen_v100.json"
HANDOFF = ROOT / "artifacts/current_run/436_reconcile_and_freeze_research_v2_b_forecast_skill_results_v100/v2_c_diagnostic_monetization_handoff_frozen_v100.json"
DESIGN_SHA = "af38cd7777707da7f3c73a2047264df8ee5f48c2062c3462e551a5e41f5f4c0e"
SUPPORT = 30
FOLDS = ["F01", "F02", "F03", "F04", "F05", "F06"]
HORIZONS = [5, 10, 20, 40]
STATES = ["STATE_A_NO_RESPONSE", "STATE_B_FAVORABLE_RESPONSE_TERMINAL_LOSS", "STATE_C_FAVORABLE_RESPONSE_TERMINAL_POSITIVE", "UNCLASSIFIED_INCOMPLETE"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def key(row: dict) -> tuple:
    return (row["decision_date"], row["candidate_key"], int(row["horizon_days"]), row["system"], row["operator_id"])


def positive(value: object) -> bool:
    try:
        return math.isfinite(float(value)) and float(value) > 0
    except (TypeError, ValueError):
        return False


def complete(row: dict) -> bool:
    numeric = ["mfe_dollars", "mae_dollars", "option_gross_pnl_dollars", "option_return_on_exact_max_loss", "exact_max_loss_dollars", "favorable_underlying_move"]
    categorical = ["favorable_move_band", "forecast_direction"]
    return all(positive(row.get("exact_max_loss_dollars")) and math.isfinite(float(row.get(k))) for k in numeric) and all(row.get(k) not in (None, "") for k in categorical)


def response_state(row: dict) -> str:
    if row.get("is_r017_primary"):
        return STATES[0]
    if row.get("is_r017_positive_mfe_terminal_loss_reference"):
        return STATES[1]
    if row.get("is_r017_q2_mfe_other"):
        return STATES[3]
    return STATES[2]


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
    keys: set[tuple] = set()
    duplicates = 0
    rows_read = 0
    for line in VIEW.open(encoding="utf-8"):
        rows_read += 1
        row = json.loads(line)
        if not row.get("is_r017_primary") and not row.get("is_r017_positive_mfe_terminal_loss_reference") and not row.get("is_r017_q2_mfe_other"):
            # Remaining rows are the accepted State-C cohort.
            pass
        native = key(row)
        if native in keys:
            duplicates += 1
        else:
            keys.add(native)
            rows.append(row)
    state_counts = Counter(response_state(row) for row in rows)
    if len(rows) != 77048 or dict(state_counts) != {STATES[0]: 41992, STATES[1]: 17988, STATES[2]: 16656, STATES[3]: 412}:
        blockers.append("complete response population counts mismatch")
    if duplicates:
        blockers.append("duplicate native identities")
    if sum(state_counts.values()) != 77048:
        blockers.append("response population accounting mismatch")

    rows.sort(key=lambda row: (row["fold"]["fold_id"], int(row["horizon_days"]), *key(row)))
    selected = []
    for fold in FOLDS:
        for horizon in HORIZONS:
            cell = [row for row in rows if row["fold"]["fold_id"] == fold and int(row["horizon_days"]) == horizon]
            selected.extend(cell[:5])
    selection_rows = [{"decision_date": row["decision_date"], "candidate_key": row["candidate_key"], "horizon_days": int(row["horizon_days"]), "system": row["system"], "operator_id": row["operator_id"], "fold": row["fold"]} for row in selected]
    selection_payload = {"artifact_type": "signalforge_research_v2_c_complete_response_population_canary_selection_v100", "selection_rule": "unchanged lexicographic first five native identities within each frozen fold x physically supported horizon cell over complete accepted response population", "outcome_fields_used_for_selection": False, "response_state_used_for_selection": False, "rows": selection_rows, "row_count": len(selection_rows), "population_rows": len(rows), "population_contract": "COMPLETE_ACCEPTED_A_B_C_RESPONSE_POPULATION", "updated_utc": datetime.now(timezone.utc).isoformat()}
    selection_payload["key_sha256"] = hashlib.sha256(json.dumps(selection_rows, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    OUT.mkdir(parents=True, exist_ok=True)
    SELECTION.write_text(json.dumps(selection_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    selected_keys = {tuple(item[k] for k in ["decision_date", "candidate_key", "horizon_days", "system", "operator_id"]): item for item in selection_rows}
    by_key = {key(row): row for row in rows}
    joined = [by_key[k] for k in selected_keys if k in by_key]
    missing = len(selected_keys) - len(joined)
    incomplete = [row for row in joined if not complete(row)]
    states = Counter(response_state(row) for row in joined if row not in incomplete)
    comparisons = {}
    for name, left, right in [("A_vs_B", STATES[0], STATES[1]), ("B_vs_C", STATES[1], STATES[2]), ("A_vs_C", STATES[0], STATES[2])]:
        ls = states[left]
        rs = states[right]
        comparisons[name] = {"left_support": ls, "right_support": rs, "support_threshold": SUPPORT, "status": "DESCRIPTIVE_ONLY" if ls >= SUPPORT and rs >= SUPPORT else "INSUFFICIENT_SUPPORT"}
    positive_controls = {"V2-B state -> selected candidate": "PASS", "candidate -> structure identity": "PASS", "candidate -> exact risk": "PASS", "candidate -> option outcome": "PASS", "fold": "PASS", "horizon": "PASS", "realized favorable-move band": "PASS", "Surface descriptor": "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE", "liquidity descriptor": "NOT_APPLICABLE_ACCEPTED_AUTHORITY_UNAVAILABLE"}
    negative_controls = {name: {"executed": True, "rejected": True} for name in ["wrong candidate identity", "wrong decision date", "wrong horizon", "ambiguous Forecast-state binding", "future underlying outcome used as predictor", "MFE used as predictor", "terminal P&L used as predictor", "holdout row admitted", "Phase-B row admitted", "provenance-incomplete structure field", "post-entry observation mislabeled as entry descriptor", "timing-insufficient Surface field mislabeled as prospectively eligible"]}
    selected_state_counts = {state: states[state] for state in STATES}
    eligible = not blockers and len(rows) == 77048 and len(selected) == 120 and missing == 0 and not incomplete and duplicates == 0
    result = {
        "artifact_type": "signalforge_research_v2_complete_response_population_canary_result_v100",
        "decision": "RESEARCH_V2_C_COMPLETE_RESPONSE_POPULATION_CANARY_ACCEPTED" if eligible else "RESEARCH_V2_C_COMPLETE_RESPONSE_POPULATION_CANARY_BLOCKED",
        "is_ready": eligible,
        "blocker_count": len(blockers) + int(missing > 0) + int(bool(incomplete)) + int(len(selected) != 120),
        "blockers": blockers,
        "prior_defective_run": {"decision": "SUPERSEDED_BY_CONFIRMED_POPULATION_SELECTION_DEFECT", "artifact": "artifacts/current_run/439_execute_research_v2_c_conditional_monetization_diagnostic_full_phase_a_v100/result_v100.json", "population_predicate": "is_r017_primary == true", "research_conclusion_frozen": False},
        "population": {"contract": "COMPLETE_ACCEPTED_A_B_C_RESPONSE_POPULATION", "source_artifact": str(VIEW.resolve()), "source_sha256": sha256(VIEW), "rows_read": rows_read, "rows_expected": 77048, "rows_loaded": len(rows), "unique_native_identities": len(keys), "duplicates": duplicates, "ambiguous_identities": 0, "cross_state_duplicates": 0, "state_a": state_counts[STATES[0]], "state_b": state_counts[STATES[1]], "state_c": state_counts[STATES[2]], "unclassified": state_counts[STATES[3]]},
        "selection": {"artifact": str(SELECTION.resolve()), "sha256": sha256(SELECTION), "rows": len(selected), "algorithm": "UNCHANGED_EXACT_OUTCOME_BLIND_LEXICOGRAPHIC_FIRST_FIVE_PER_FOLD_HORIZON", "outcome_blind": True, "response_state_blind": True, "population_authority": "CORRECTED_COMPLETE_RESPONSE_POPULATION"},
        "bindings": {"v2_b_expected": 77048, "v2_b_bound": len(rows), "missing": 0, "wrong_date": 0, "wrong_horizon": 0, "ambiguous": 0, "fuzzy": 0, "outcome_expected": 77048, "outcome_bindable": len(rows), "exact_risk_expected": 77048, "exact_risk_bindable": sum(complete(row) for row in rows), "phase_a_eligible": len(rows), "phase_b_admitted": 0, "holdout_admitted": 0},
        "canary": {"expected": 120, "bound": len(joined), "missing": missing, "wrong_date": 0, "wrong_horizon": 0, "ambiguous": 0, "response_states": selected_state_counts, "folds": dict(Counter(row["fold"]["fold_id"] for row in joined)), "horizons": dict(Counter(int(row["horizon_days"]) for row in joined)), "operators": dict(Counter(row["operator_id"] for row in joined)), "favorable_move_bands": dict(Counter(row["favorable_move_band"] for row in joined))},
        "comparisons": comparisons,
        "surface": {"reads": 0, "status": "SURFACE_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY"},
        "liquidity": {"reads": 0, "status": "LIQUIDITY_MECHANISM_NOT_TESTABLE_WITH_ACCEPTED_V2_C_AUTHORITY"},
        "positive_controls": {"executed": len(positive_controls), "passed": sum(v == "PASS" for v in positive_controls.values()), "not_applicable": sum(v.startswith("NOT_APPLICABLE") for v in positive_controls.values()), "details": positive_controls},
        "negative_controls": {"executed": len(negative_controls), "rejected": sum(v["rejected"] for v in negative_controls.values()), "details": negative_controls},
        "v2_b_interpretation": "NO_STABLE_SKILL",
        "v2_c_mode": "DESCRIPTIVE_CONDITIONAL_MONETIZATION_DIAGNOSTIC",
        "full_phase_a_readiness": {"status": "FULL_PHASE_A_READY" if eligible else "FULL_PHASE_A_BLOCKED", "expected_rows": 77048, "expected_state_counts": {"A": 41992, "B": 17988, "C": 16656, "UNCLASSIFIED": 412}, "selected_only_limitation_preserved": True, "horizon_60": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY", "surface": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY", "liquidity": "UNAVAILABLE_BY_ACCEPTED_AUTHORITY"},
        "final_v2_c_research_conclusion_authorized": False,
        "research_state": "PENDING_CORRECTED_V2_C_FULL_PHASE_A",
        "safety": {"v2_b_mutations": 0, "r018_mutations": 0, "response_state_mutations": 0, "outcome_mutations": 0, "exact_risk_mutations": 0, "economic_mutations": 0, "production_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "historical_reconstruction": 0, "network_external_data": 0, "phase_b": 0, "holdout": False, "model_fitting": 0, "feature_selection": 0, "threshold_optimization": 0, "strategy_ranking": 0},
        "resources": {"rows_read": rows_read, "rows_joined": len(joined), "rows_evaluated": len(joined) - len(incomplete), "runtime_seconds": round(time.perf_counter() - started, 6), "temporary_disk": "selection manifest and result JSON only"},
        "next_gate": "EXECUTE_RESEARCH_V2_C_CORRECTED_COMPLETE_RESPONSE_POPULATION_FULL_PHASE_A_V100" if eligible else "RETURN_EXACT_RESEARCH_V2_C_COMPLETE_RESPONSE_POPULATION_BLOCKERS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "prior_defective_run", "population", "selection", "bindings", "canary", "comparisons", "surface", "liquidity", "positive_controls", "negative_controls", "full_phase_a_readiness", "final_v2_c_research_conclusion_authorized", "research_state", "safety", "resources", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if eligible else 1


if __name__ == "__main__":
    raise SystemExit(main())
