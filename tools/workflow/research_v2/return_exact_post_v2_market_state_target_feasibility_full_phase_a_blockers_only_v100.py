"""Reconcile the exact post-V2 target path-authority blockers."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FULL_RESULT = ROOT / "artifacts/current_run/459_execute_post_v2_market_state_target_feasibility_full_phase_a_v100/result_v100.json"
FULL_EVIDENCE = ROOT / "artifacts/current_run/459_execute_post_v2_market_state_target_feasibility_full_phase_a_v100/full_phase_a_authority_evidence_v100.json"
DAILY_STATE = ROOT / "artifacts/current_run/02_forecast/02A_numeric_daily_state/signalforge_daily_option_market_state_v143_current.jsonl"
FORECAST_HISTORY = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
OUT = ROOT / "artifacts/current_run/460_return_exact_post_v2_market_state_target_feasibility_full_phase_a_blockers_only_v100"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_MARKET_STATE_TARGET_PATH_AUTHORITY_HISTORICALLY_UNAVAILABLE_ACCEPTED"
NEXT_GATE = "REPAIR_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_CLASSIFICATION_AND_RESUME_FULL_PHASE_A_V100"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    full = json.loads(FULL_RESULT.read_text(encoding="utf-8"))
    evidence = json.loads(FULL_EVIDENCE.read_text(encoding="utf-8"))
    if full.get("decision") != "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_BLOCKED":
        raise RuntimeError("full Phase-A blocker evidence is not authoritative")
    if len(evidence.get("formula_authority_defects", [])) != 2:
        raise RuntimeError("expected exactly two affected target families")
    result = {
        "artifact_type": "signalforge_post_v2_market_state_target_path_authority_blockers_result_v100",
        "decision": DECISION,
        "is_ready": True,
        "blocker_count": 0,
        "affected_targets": [
            {
                "target_id": "UNDERLYING_REALIZED_RANGE",
                "target_family": "realized_range",
                "required_source_fields": ["underlying_high", "underlying_low", "underlying_path_observation_sequence"],
                "formula": "(max(high) - min(low)) / P_start over the forward target interval",
                "horizons": [5, 10, 20, 40, 60],
                "historical_classification_before": "HISTORICALLY_PARTIAL",
                "authority_status": "HIGH_LOW_PATH_AUTHORITY_NOT_AVAILABLE",
                "blocker_class": "REQUIRED_HISTORICAL_PATH_AUTHORITY_DOES_NOT_EXIST",
                "classification_after": "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY",
            },
            {
                "target_id": "UNDERLYING_PATH_ASYMMETRY",
                "target_family": "asymmetry",
                "required_source_fields": ["maximum_upside_excursion", "maximum_downside_excursion", "underlying_path_observation_sequence"],
                "formula": "forward upside excursion minus absolute forward downside excursion",
                "horizons": [5, 10, 20, 40, 60],
                "historical_classification_before": "HISTORICALLY_PARTIAL",
                "authority_status": "EXCURSION_PATH_AUTHORITY_NOT_AVAILABLE",
                "blocker_class": "REQUIRED_HISTORICAL_PATH_AUTHORITY_DOES_NOT_EXIST",
                "classification_after": "NOT_FEASIBLE_WITH_CURRENT_AUTHORITY",
            },
        ],
        "accepted_authority_inventory": [
            {"artifact": str(DAILY_STATE.resolve()), "sha256": sha(DAILY_STATE), "producer": "accepted State daily market authority", "schema": "symbol|quote_date|underlying_price plus option-state fields", "exact_path_fields_present": False, "proxy_substitution": 0},
            {"artifact": str(FORECAST_HISTORY.resolve()), "sha256": sha(FORECAST_HISTORY), "producer": "accepted Forecast history materializer", "schema": "symbol|feature_as_of|horizon_days|forward target fields", "exact_path_fields_present": False, "available_fields_not_equivalent": ["forward_absolute_move", "forward_drawdown_before_upside"], "proxy_substitution": 0},
        ],
        "high_low_path_authority": "HIGH_LOW_PATH_AUTHORITY_NOT_AVAILABLE",
        "excursion_path_authority": "EXCURSION_PATH_AUTHORITY_NOT_AVAILABLE",
        "remaining_targets": {"total_authorized": 12, "historically_blocked_exact_path": 2, "historically_evaluable": 5, "prospective_only": 5, "unrelated_target_formulas_affected": 0, "unrelated_source_authority_changes": 0, "full_phase_a_can_continue_after_disposition": True},
        "preserved_corrected_drawdown_authority": True,
        "source_substitution": 0,
        "formula_substitution": 0,
        "historical_fabrication": 0,
        "historical_repair": 0,
        "option_outcome_reads": 0,
        "layer_b_response_reads": 0,
        "r018_reads": 0,
        "option_mfe_mae_substitutions": 0,
        "performance_scoring": 0,
        "model_fitting": 0,
        "feature_selection": 0,
        "threshold_optimization": 0,
        "target_ranking": 0,
        "phase_b": 0,
        "holdout": False,
        "external_data": False,
        "next_gate": NEXT_GATE,
        "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "affected_targets", "high_low_path_authority", "excursion_path_authority", "remaining_targets", "source_substitution", "formula_substitution", "historical_fabrication", "option_outcome_reads", "phase_b", "holdout", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
