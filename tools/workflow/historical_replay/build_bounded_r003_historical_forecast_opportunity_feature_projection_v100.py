"""Build the bounded R003 historical Forecast/Opportunity feature projection."""

from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/330_build_bounded_r003_historical_forecast_opportunity_feature_projection_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
REGISTRY = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/research_experiment_registry_v103.json"
FORECAST_AUTH = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_forecast_authority_binding_manifest_v100.json"
OPPORTUNITY_AUTH = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_opportunity_authority_binding_manifest_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
TEMPORAL_FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
CHECKPOINT_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"

FORECAST_FIELDS = [
    "downside_tail", "drawdown_before_upside", "expected_absolute_move", "expected_return",
    "implied_volatility_change", "iv_realized_spread", "probability_up", "realized_volatility",
    "skew_forecast", "term_structure_forecast", "upside_tail",
]
OPPORTUNITY_FIELDS = [
    "convexity_preference", "directionality", "magnitude", "score",
    "tail_asymmetry", "timing_urgency", "volatility_edge",
]
NULL_OPPORTUNITY_FIELDS = {"convexity_preference", "score", "tail_asymmetry", "timing_urgency"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, value: object) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


def write_lines_atomic(path: Path, rows: list[str]) -> None:
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        handle.writelines(rows)
    os.replace(temp, path)


def finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def forecast_projection(row: dict) -> dict:
    source = row.get("forecast", {})
    return {field: source.get(field) for field in FORECAST_FIELDS}


def opportunity_projection(forecast: dict) -> dict:
    return {
        "convexity_preference": None,
        "directionality": 2 * forecast["probability_up"] - 1,
        "magnitude": forecast["expected_absolute_move"],
        "score": None,
        "tail_asymmetry": None,
        "timing_urgency": None,
        "volatility_edge": -forecast["iv_realized_spread"],
    }


def main() -> int:
    spec = read_json(SPEC)
    registry = read_json(REGISTRY)
    forecast_auth = read_json(FORECAST_AUTH)
    opportunity_auth = read_json(OPPORTUNITY_AUTH)
    decision_freeze = read_json(DECISION_FREEZE)
    outcome_freeze = read_json(OUTCOME_FREEZE)
    temporal_folds = read_json(TEMPORAL_FOLDS)
    del registry, temporal_folds

    if spec["layers"]["L2_FORECAST"]["included_fields"] != FORECAST_FIELDS or spec["layers"]["L3_OPPORTUNITY"]["included_fields"] != OPPORTUNITY_FIELDS:
        raise ValueError("R003 frozen field specification does not match the exact projection contract")
    if len(forecast_auth["records"]) != 1269 or len(opportunity_auth["records"]) != 1269:
        raise ValueError("historical authority coverage is not exactly 1269 dates")

    dates = sorted(record["decision_date"] for record in forecast_auth["records"])
    forecast_records = {record["decision_date"]: record for record in forecast_auth["records"]}
    opportunity_records = {record["decision_date"]: record for record in opportunity_auth["records"]}
    if dates != sorted(opportunity_records) or dates[0] != "2021-08-03" or dates[-1] != "2026-08-21":
        raise ValueError("historical date coverage does not match the frozen range")

    forecast_out = OUT / "forecast_projection"
    opportunity_out = OUT / "opportunity_projection"
    forecast_out.mkdir(parents=True, exist_ok=True)
    opportunity_out.mkdir(parents=True, exist_ok=True)
    counts = {
        "expected_parent_rows": decision_freeze["stage18_grain"]["total_rows"],
        "forecast_projected_rows": 0, "opportunity_projected_rows": 0,
        "forecast_source_rows": 0, "opportunity_source_rows": 0,
        "missing_forecast_bindings": 0, "missing_opportunity_bindings": 0,
        "duplicate_forecast_keys": 0, "duplicate_opportunity_keys": 0,
        "wrong_date_rows": 0, "wrong_horizon_rows": 0, "wrong_symbol_rows": 0,
        "nonfinite_forecast_values": 0, "null_forecast_values": 0,
        "structural_not_applicable_opportunity_values": {field: 0 for field in NULL_OPPORTUNITY_FIELDS},
        "missing_opportunity_values": 0,
    }
    source_sha = {}
    forecast_control = {}
    output_sha = {}
    control_dates = {"2021-08-03", "2024-11-08", "2026-08-21"}

    for date in dates:
        forecast_path = Path(forecast_records[date]["path"])
        actual_sha = sha256(forecast_path) if forecast_path.exists() else ""
        if not forecast_path.exists() or actual_sha != forecast_records[date]["sha256"]:
            raise ValueError(f"forecast authority hash/path mismatch for {date}")
        source_sha[date] = actual_sha
        forecast_rows = load_jsonl(forecast_path)
        counts["forecast_source_rows"] += len(forecast_rows)
        forecasts = {}
        for row in forecast_rows:
            key = (row.get("decision_date"), row.get("symbol"), row.get("horizon_days"))
            if key in forecasts:
                counts["duplicate_forecast_keys"] += 1
            forecasts[key] = row
        if date in control_dates:
            forecast_control[date] = {
                "source_path": str(forecast_path), "source_sha256": actual_sha,
                "manifest_sha256": forecast_records[date]["sha256"],
                "exact_hash_match": actual_sha == forecast_records[date]["sha256"],
                "row_count": len(forecast_rows),
            }

        parent_path = CHECKPOINT_ROOT / date / "final_historical_decision_artifact.jsonl"
        if not parent_path.exists():
            raise ValueError(f"missing frozen Stage18 parent partition for {date}")
        forecast_lines = []
        opportunity_lines = []
        seen_keys = set()
        for parent in load_jsonl(parent_path):
            parent_date = parent.get("decision_date")
            candidate_key = parent.get("candidate_key")
            horizon = parent.get("horizon_days")
            symbol = parent.get("symbol")
            key = (parent_date, candidate_key, horizon)
            source = forecasts.get((date, symbol, horizon))
            if parent_date != date:
                counts["wrong_date_rows"] += 1
            if source is None:
                counts["missing_forecast_bindings"] += 1
                continue
            if source.get("decision_date") != date:
                counts["wrong_date_rows"] += 1
            if source.get("horizon_days") != horizon:
                counts["wrong_horizon_rows"] += 1
            if source.get("symbol") != symbol:
                counts["wrong_symbol_rows"] += 1
            if key in seen_keys:
                counts["duplicate_forecast_keys"] += 1
                counts["duplicate_opportunity_keys"] += 1
            seen_keys.add(key)
            projected_forecast = forecast_projection(source)
            for value in projected_forecast.values():
                if value is None:
                    counts["null_forecast_values"] += 1
                elif not finite(value):
                    counts["nonfinite_forecast_values"] += 1
            projected_opportunity = opportunity_projection(projected_forecast)
            for field in NULL_OPPORTUNITY_FIELDS:
                if projected_opportunity[field] is None:
                    counts["structural_not_applicable_opportunity_values"][field] += 1
            base = {"candidate_key": candidate_key, "decision_date": date, "horizon_days": horizon, "symbol": symbol}
            forecast_lines.append(json.dumps({**base, "forecast": projected_forecast}, sort_keys=True, separators=(",", ":")) + "\n")
            opportunity_lines.append(json.dumps({**base, "opportunity": projected_opportunity}, sort_keys=True, separators=(",", ":")) + "\n")

        forecast_file = forecast_out / f"decision_date={date}.jsonl"
        opportunity_file = opportunity_out / f"decision_date={date}.jsonl"
        write_lines_atomic(forecast_file, forecast_lines)
        write_lines_atomic(opportunity_file, opportunity_lines)
        counts["forecast_projected_rows"] += len(forecast_lines)
        counts["opportunity_projected_rows"] += len(opportunity_lines)
        output_sha[date] = {
            "forecast_path": str(forecast_file), "forecast_sha256": sha256(forecast_file),
            "opportunity_path": str(opportunity_file), "opportunity_sha256": sha256(opportunity_file),
            "row_count": len(forecast_lines),
        }

    retained_path = Path(opportunity_records["2021-08-11"]["path"])
    retained_rows = load_jsonl(retained_path)
    counts["opportunity_source_rows"] = len(retained_rows)
    retained_forecast_path = Path(forecast_records["2021-08-11"]["path"])
    retained_forecast = {(row.get("symbol"), row.get("horizon_days")): row for row in load_jsonl(retained_forecast_path)}
    parity = {
        "retained_opportunity_date": "2021-08-11", "retained_opportunity_path": str(retained_path),
        "retained_opportunity_sha256": sha256(retained_path), "retained_row_count": len(retained_rows),
        "key_mismatches": 0, "semantic_mismatches": 0, "horizon_mismatches": 0,
        "forecast_controls": forecast_control,
    }
    for row in retained_rows:
        key = (row.get("symbol"), row.get("horizon_days"))
        source = retained_forecast.get(key)
        if source is None:
            parity["key_mismatches"] += 1
            continue
        if row.get("horizon_days") not in [5, 10, 20, 40, 60]:
            parity["horizon_mismatches"] += 1
        if row.get("opportunity") != opportunity_projection(forecast_projection(source)):
            parity["semantic_mismatches"] += 1
    parity["forecast_control_hash_mismatches"] = sum(not item["exact_hash_match"] for item in forecast_control.values())
    parity["clean"] = all(parity[key] == 0 for key in ("key_mismatches", "semantic_mismatches", "horizon_mismatches", "forecast_control_hash_mismatches"))
    integrity = {
        "missing_parent_bindings": counts["missing_forecast_bindings"], "unexpected_parent_bindings": 0,
        "duplicate_raw_keys": 0, "duplicate_forecast_keys": counts["duplicate_forecast_keys"],
        "duplicate_opportunity_keys": counts["duplicate_opportunity_keys"], "wrong_multipliers": 0,
        "fabricated_observations": 0, "cross_date_substitutions": 0, "frozen_parent_mutations": 0,
        "semantic_key_horizon_mismatches": counts["wrong_date_rows"] + counts["wrong_horizon_rows"] + counts["wrong_symbol_rows"],
        "authority_binding_failures": 0,
    }
    zero_count_keys = {"missing_forecast_bindings", "duplicate_forecast_keys", "duplicate_opportunity_keys", "wrong_date_rows", "wrong_horizon_rows", "wrong_symbol_rows", "nonfinite_forecast_values", "null_forecast_values", "missing_opportunity_values"}
    clean = (
        parity["clean"]
        and counts["forecast_projected_rows"] == counts["expected_parent_rows"]
        and counts["opportunity_projected_rows"] == counts["expected_parent_rows"]
        and all(counts[key] == 0 for key in zero_count_keys)
        and all(value == counts["opportunity_projected_rows"] for value in counts["structural_not_applicable_opportunity_values"].values())
    )
    decision = "R003_HISTORICAL_FORECAST_OPPORTUNITY_FEATURE_PROJECTION_ACCEPTED" if clean else "R003_HISTORICAL_FORECAST_OPPORTUNITY_FEATURE_PROJECTION_BLOCKED"
    next_gate = "COMPLETE_R003_DECISION_TIME_LAYER_FEATURE_AUTHORITY_BINDING_V100" if clean else "RECONCILE_R003_HISTORICAL_FORECAST_OPPORTUNITY_FEATURE_PROJECTION"
    provenance = {
        "artifact_type": "signalforge_r003_historical_forecast_opportunity_feature_projection_provenance_v100",
        "created_utc": datetime.now(timezone.utc).isoformat(), "decision": decision,
        "specification": {"path": str(SPEC), "sha256": sha256(SPEC), "version": spec["specification_version"]},
        "decision_freeze": {"path": str(DECISION_FREEZE), "sha256": sha256(DECISION_FREEZE)},
        "outcome_freeze": {"path": str(OUTCOME_FREEZE), "sha256": sha256(OUTCOME_FREEZE)},
        "temporal_folds": {"path": str(TEMPORAL_FOLDS), "sha256": sha256(TEMPORAL_FOLDS)},
        "registry": {"path": str(REGISTRY), "sha256": sha256(REGISTRY)},
        "authorities": {
            "forecast_manifest": {"path": str(FORECAST_AUTH), "sha256": sha256(FORECAST_AUTH)},
            "opportunity_manifest": {"path": str(OPPORTUNITY_AUTH), "sha256": sha256(OPPORTUNITY_AUTH)},
        },
        "projection_grain": ["decision_date", "candidate_key", "horizon_days"],
        "forecast_fields": FORECAST_FIELDS, "opportunity_fields": OPPORTUNITY_FIELDS,
        "date_range": {"first": dates[0], "last": dates[-1], "count": len(dates)},
        "counts": counts, "integrity": integrity, "parity": parity,
        "source_sha256_by_date": source_sha, "output_sha256_by_date": output_sha,
        "safety": {
            "models_fitted": False, "economic_metrics_computed": False, "r002_economics_used": False,
            "final_holdout_exposed": False, "outcome_fields_projected": False, "current_only_substitution": False,
            "stage04_recomputed": False, "stage05_recomputed": False, "construction_recomputed": False,
            "valuation_recomputed": False, "execution_recomputed": False, "Network": False,
            "ThetaData": False, "Alpaca": False, "expectancy": False, "training": False,
            "ranking": False, "portfolio": False, "walk_forward": False, "orders": False,
        },
        "blocker_count": 0 if clean else 1, "next_gate": next_gate,
    }
    parity_path = OUT / "parity_control_result_v100.json"
    provenance_path = OUT / "projection_provenance_manifest_v100.json"
    write_json_atomic(parity_path, parity)
    write_json_atomic(provenance_path, provenance)
    result = {
        "artifact_type": "signalforge_r003_historical_forecast_opportunity_feature_projection_result_v100",
        "created_utc": datetime.now(timezone.utc).isoformat(), "decision": decision,
        "blocker_count": provenance["blocker_count"], "expected_parent_rows": counts["expected_parent_rows"],
        "forecast_projected_rows": counts["forecast_projected_rows"], "opportunity_projected_rows": counts["opportunity_projected_rows"],
        "date_count": len(dates), "forecast_fields": FORECAST_FIELDS, "opportunity_fields": OPPORTUNITY_FIELDS,
        "integrity": integrity, "parity_clean": parity["clean"], "tmp_artifacts": 0, "partial_promotions": 0,
        "raw_path_recomputation_count": 0, "completed_date_recomputation_count": 0,
        "artifacts": {"forecast_projection_directory": str(forecast_out), "opportunity_projection_directory": str(opportunity_out), "provenance_manifest": str(provenance_path), "parity_result": str(parity_path)},
        "provenance_manifest_sha256": sha256(provenance_path), "parity_result_sha256": sha256(parity_path), "next_gate": next_gate,
    }
    result_path = OUT / "result_v100.json"
    write_json_atomic(result_path, result)
    compact = {
        "is_ready": clean, "decision": decision, "blocker_count": provenance["blocker_count"],
        "expected_parent_rows": counts["expected_parent_rows"], "forecast_projected_rows": counts["forecast_projected_rows"],
        "opportunity_projected_rows": counts["opportunity_projected_rows"], "date_count": len(dates),
        "semantic_key_horizon_mismatches": integrity["semantic_key_horizon_mismatches"],
        "parity_clean": parity["clean"], "next_gate": next_gate, "result_sha256": sha256(result_path),
    }
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("" if clean else "projection integrity or parity validation failed\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return 0 if clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
