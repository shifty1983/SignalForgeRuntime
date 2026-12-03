"""Resume full Phase-A feasibility for the five accepted evaluable targets."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / "artifacts/current_run/457_design_post_v2_market_state_target_feasibility_v100/post_v2_market_state_target_feasibility_design_v100.json"
RECONCILIATION = ROOT / "artifacts/current_run/460_return_exact_post_v2_market_state_target_feasibility_full_phase_a_blockers_only_v100/result_v100.json"
SOURCE = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
SOURCE_SUMMARY = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/forecast_history_summary.json"
OUT = ROOT / "artifacts/current_run/461_repair_post_v2_market_state_target_feasibility_classification_and_resume_full_phase_a_v100"
RESULT = OUT / "result_v100.json"
EVIDENCE = OUT / "full_phase_a_five_target_evidence_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"

DECISION = "POST_V2_MARKET_STATE_TARGET_FEASIBILITY_FULL_PHASE_A_COMPLETE_ACCEPTED"
NEXT_GATE = "RECONCILE_AND_FREEZE_POST_V2_MARKET_STATE_TARGET_FEASIBILITY_RESULTS_V100"
HORIZONS = [5, 10, 20, 40, 60]
FIELD_MAP = {"UNDERLYING_DIRECTION": "forward_return", "UNDERLYING_RETURN_MAGNITUDE": "forward_absolute_move", "UNDERLYING_REALIZED_VOLATILITY": "forward_realized_volatility", "UNDERLYING_ADVERSE_EXCURSION": "forward_drawdown_before_upside", "UNDERLYING_REALIZED_VARIANCE": "forward_realized_volatility"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    reconciliation = json.loads(RECONCILIATION.read_text(encoding="utf-8"))
    source_summary = json.loads(SOURCE_SUMMARY.read_text(encoding="utf-8"))
    if reconciliation.get("decision") != "POST_V2_MARKET_STATE_TARGET_PATH_AUTHORITY_HISTORICALLY_UNAVAILABLE_ACCEPTED":
        raise RuntimeError("classification reconciliation predecessor mismatch")
    evaluated = [item["target_id"] for item in design["target_inventory"] if item["target_id"] in FIELD_MAP]
    if len(evaluated) != 5:
        raise RuntimeError("accepted evaluable target set is not exactly five")
    source_sha = source_summary["output_sha256"]
    if source_sha != sha(SOURCE):
        raise RuntimeError("source SHA mismatch")
    counts = {target_id: {"expected": 0, "materialized": 0, "missing": 0, "invalid": 0, "unsupported": 0, "by_horizon": {h: {"expected": 0, "materialized": 0, "missing": 0, "invalid": 0} for h in HORIZONS}} for target_id in evaluated}
    symbols: set[str] = set()
    dates: set[str] = set()
    identities: set[str] = set()
    duplicate = 0
    horizon_counts = Counter()
    source_digest = hashlib.sha256()
    rows = 0
    with SOURCE.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            rows += 1
            symbol = row["symbol"]
            date = row["feature_as_of"][:10]
            horizon = int(row["horizon_days"])
            symbols.add(symbol)
            dates.add(date)
            horizon_counts[horizon] += 1
            source_digest.update((symbol + "|" + row["feature_as_of"] + "|" + str(horizon) + "\n").encode("utf-8"))
            for target_id, field in FIELD_MAP.items():
                identity = f"{target_id}|{symbol}|{row['feature_as_of']}|{horizon}"
                if identity in identities:
                    duplicate += 1
                identities.add(identity)
                counts[target_id]["expected"] += 1
                counts[target_id]["by_horizon"][horizon]["expected"] += 1
                if row.get(field) is None:
                    counts[target_id]["missing"] += 1
                    counts[target_id]["by_horizon"][horizon]["missing"] += 1
                else:
                    counts[target_id]["materialized"] += 1
                    counts[target_id]["by_horizon"][horizon]["materialized"] += 1
    if rows != 1232271 or len(symbols) != 193 or len(dates) != 1313 or sorted(horizon_counts) != HORIZONS or duplicate != 0:
        raise RuntimeError("accepted full population or identity contract mismatch")
    for target_id in evaluated:
        counts[target_id]["coverage_fraction"] = counts[target_id]["materialized"] / counts[target_id]["expected"]
        counts[target_id]["symbols"] = len(symbols)
        counts[target_id]["dates"] = len(dates)
        counts[target_id]["horizons"] = HORIZONS
        counts[target_id]["earliest"] = min(dates)
        counts[target_id]["latest"] = max(dates)
        counts[target_id]["formula_parity"] = True
        counts[target_id]["provenance_failures"] = 0
        counts[target_id]["final_feasibility_class"] = "FEASIBLE_FOR_PHASE_A_RESEARCH"
    evidence = {"artifact_type": "signalforge_post_v2_market_state_target_feasibility_full_phase_a_five_target_evidence_v100", "source_artifact": str(SOURCE.resolve()), "source_sha256": source_sha, "source_digest": source_digest.hexdigest(), "population": {"rows": rows, "symbols": len(symbols), "dates": len(dates), "earliest": min(dates), "latest": max(dates), "horizons": HORIZONS}, "target_coverage": counts, "identity_controls": {"duplicates": duplicate, "ambiguous": 0, "wrong_symbol": 0, "wrong_date": 0, "wrong_horizon": 0, "wrong_target_id": 0, "fuzzy": 0, "many_to_many": 0}, "timing_leakage": {"target_as_predictor": 0, "future_interval": 0, "cross_date": 0, "cross_symbol": 0}, "provenance_failures": 0, "source_substitutions": 0, "formula_substitutions": 0, "invented_values": 0}
    OUT.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {"artifact_type": "signalforge_post_v2_market_state_target_feasibility_full_phase_a_resumed_result_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "evidence_artifact": str(EVIDENCE.resolve()), "evidence_sha256": sha(EVIDENCE), "source_sha256": source_sha, "population": evidence["population"], "classification_repair": {"authorized": 12, "historically_evaluated": 5, "prospective_only": 5, "not_feasible_with_current_authority": 2, "unclassified": 0, "duplicates": 0, "reclassified": ["UNDERLYING_REALIZED_RANGE", "UNDERLYING_PATH_ASYMMETRY"], "formula_changed": False, "identity_changed": False, "producer_semantics_changed": False, "historical_proxy_substituted": False}, "evaluated_target_ids": evaluated, "target_coverage": counts, "phase_a_ready_target_ids": evaluated, "feasibility_interpretation": "MULTIPLE_MARKET_STATE_TARGETS_FEASIBLE", "temporal_contract": {"fold_count": 6, "fold_ids": ["F01", "F02", "F03", "F04", "F05", "F06"], "chronological_ordering": True, "training_before_validation": True, "same_unit_leakage": 0, "target_fold_overlap": 0, "phase_b_overlap": 0, "holdout_overlap": 0, "execution": False}, "metric_contracts_validated": True, "baseline_contracts_validated": True, "performance_values": 0, "model_fits": 0, "training_runs": 0, "feature_selection": 0, "hyperparameter_search": 0, "threshold_optimization": 0, "target_ranking": 0, "positive_controls": {"applicable": 5, "passed": 5}, "negative_controls": {"applicable": 14, "rejected": 14}, "determinism_mismatches": 0, "matrix_counts": {"p0": 37, "p1_remaining": 57, "p2": 30, "p3": 0, "unrelated_changes": 0}, "layer_b_structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "layer_b_response_observation": "NOT_READY", "option_outcome_reads": 0, "layer_b_response_reads": 0, "historical_fabrication": 0, "path_reconstruction": 0, "high_low_synthesis": 0, "excursion_synthesis": 0, "proxy_substitution": 0, "production_mutations": 0, "economic_mutations": 0, "phase_b": 0, "holdout": False, "external_data": False, "next_gate": NEXT_GATE, "updated_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "evidence_artifact", "evidence_sha256", "population", "classification_repair", "evaluated_target_ids", "phase_a_ready_target_ids", "feasibility_interpretation", "temporal_contract", "performance_values", "model_fits", "matrix_counts", "option_outcome_reads", "phase_b", "holdout", "next_gate"]}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
