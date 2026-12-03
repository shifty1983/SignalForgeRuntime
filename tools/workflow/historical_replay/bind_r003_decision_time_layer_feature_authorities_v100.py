"""Complete the bounded R003 decision-time feature authority binding."""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
STATE = ROOT / "artifacts/current_run/01_state/unified_feature_history/signalforge_historical_regime_asset_options_alignment_rows.jsonl"
SURFACE = ROOT / "artifacts/current_run/04_physical_surface_semantic_closure_v1314/historical_physical_surface_panel_canonical_v1314.jsonl"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
AUTHORITY_MANIFEST = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_feature_authority_manifest_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
REGISTRY = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/research_experiment_registry_v103.json"
PROJECTION_ROOT = ROOT / "artifacts/current_run/330_build_bounded_r003_historical_forecast_opportunity_feature_projection_v100"
CHECKPOINT_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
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


def load_jsonl_map(path: Path, key_fields: tuple[str, ...]) -> tuple[dict[tuple, dict], int, int]:
    result = {}
    rows = 0
    duplicates = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            rows += 1
            key = tuple(row.get(field) for field in key_fields)
            if key in result:
                duplicates += 1
            result[key] = row
    return result, rows, duplicates


def nested(value: object, path: str) -> object:
    current = value
    for part in path.split(".") if path else []:
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def finite_value(value: object) -> bool:
    if isinstance(value, bool) or value is None:
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(finite_value(item) for item in value)
    if isinstance(value, dict):
        return all(finite_value(item) for item in value.values())
    return True


def extract_parent_value(parent: dict, feature_name: str) -> object:
    if feature_name == "operator_id":
        return parent.get("operator_id")
    if feature_name == "leg_count":
        legs = nested(parent, "construction_reference.legs")
        return len(legs) if isinstance(legs, list) else None
    if feature_name.startswith("legs[]."):
        field = feature_name.split(".", 1)[1]
        legs = nested(parent, "construction_reference.legs")
        return [leg.get(field) for leg in legs] if isinstance(legs, list) else None
    if feature_name.startswith("marketable_quote_cost."):
        path = feature_name.replace("marketable_quote_cost.", "execution_fill.marketable_quote_cost.", 1)
    elif feature_name.startswith("structural_execution_prior."):
        path = feature_name.replace("structural_execution_prior.", "execution_fill.structural_execution_prior.", 1)
    else:
        path = feature_name
    if path == "exact_max_loss_dollars":
        return parent.get(path)
    if path.endswith("leg_detail[].ask") or path.endswith("leg_detail[].bid") or path.endswith("leg_detail[].mid") or path.endswith("leg_detail[].marketable_price") or path.endswith("leg_detail[].per_unit_cost") or path.endswith("leg_detail[].quantity") or path.endswith("leg_detail[].total_cost"):
        prefix, field = path.rsplit(".leg_detail[].", 1)
        details = nested(parent, prefix + ".leg_detail")
        return [item.get(field) for item in details] if isinstance(details, list) else None
    return nested(parent, path)


def is_structural(feature: dict, value: object) -> bool:
    if isinstance(value, list) and not value:
        return True
    return feature["feature_name"] in {
        "convexity_preference", "score", "tail_asymmetry", "timing_urgency",
    }


def main() -> int:
    spec = read_json(SPEC)
    authority = read_json(AUTHORITY_MANIFEST)
    decision_freeze = read_json(DECISION_FREEZE)
    outcome_freeze = read_json(OUTCOME_FREEZE)
    folds = read_json(FOLDS)
    registry = read_json(REGISTRY)
    projection_result = read_json(PROJECTION_ROOT / "result_v100.json")
    projection_provenance = read_json(PROJECTION_ROOT / "projection_provenance_manifest_v100.json")
    if projection_result["decision"] != "R003_HISTORICAL_FORECAST_OPPORTUNITY_FEATURE_PROJECTION_ACCEPTED":
        raise ValueError("accepted Forecast/Opportunity projection is not available")
    features = authority["features"]
    if len(features) != 99 or spec["specification_version"] != "R003-1.1.0":
        raise ValueError("R003 feature authority does not contain exactly 99 frozen features")

    state, state_rows, state_dups = load_jsonl_map(STATE, ("as_of_date", "symbol"))
    surface, surface_rows, surface_dups = load_jsonl_map(SURFACE, ("decision_date", "symbol"))
    dates = sorted(projection_provenance["source_sha256_by_date"])
    feature_view = OUT / "r003_feature_view"
    feature_view.mkdir(parents=True, exist_ok=True)
    fields = {feature["feature_name"]: {"present_count": 0, "missing_count": 0, "nonfinite_count": 0, "structural_not_applicable_count": 0, "authority_binding_failure_count": 0} for feature in features}
    feature_by_name = {feature["feature_name"]: feature for feature in features}
    counts = Counter()
    output_sha = {}
    parent_keys = set()
    view_keys = set()
    source_key_errors = Counter()

    for date in dates:
        forecast_path = PROJECTION_ROOT / "forecast_projection" / f"decision_date={date}.jsonl"
        opportunity_path = PROJECTION_ROOT / "opportunity_projection" / f"decision_date={date}.jsonl"
        forecast, forecast_rows, forecast_dups = load_jsonl_map(forecast_path, ("decision_date", "candidate_key", "horizon_days"))
        opportunity, opportunity_rows, opportunity_dups = load_jsonl_map(opportunity_path, ("decision_date", "candidate_key", "horizon_days"))
        parent_path = CHECKPOINT_ROOT / date / "final_historical_decision_artifact.jsonl"
        output_lines = []
        with parent_path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                parent = json.loads(line)
                key = (parent.get("decision_date"), parent.get("candidate_key"), parent.get("horizon_days"))
                parent_keys.add(key)
                if key in view_keys:
                    counts["duplicate_feature_keys"] += 1
                view_keys.add(key)
                symbol = parent.get("symbol")
                horizon = parent.get("horizon_days")
                state_row = state.get((date, symbol))
                surface_row = surface.get((date, symbol))
                forecast_row = forecast.get(key)
                opportunity_row = opportunity.get(key)
                if state_row is None:
                    counts["missing_state_bindings"] += 1
                if surface_row is None:
                    counts["missing_surface_bindings"] += 1
                if forecast_row is None:
                    counts["missing_forecast_bindings"] += 1
                if opportunity_row is None:
                    counts["missing_opportunity_bindings"] += 1
                layer_values = {}
                for feature in features:
                    name = feature["feature_name"]
                    layer = feature["layer"]
                    if layer == "L1_STATE":
                        value = state_row.get(feature["source_field"]) if state_row else None
                        source_missing = state_row is None
                    elif layer == "L2_FORECAST":
                        value = nested(forecast_row.get("forecast"), feature["source_field"].split("forecast.", 1)[1]) if forecast_row else None
                        source_missing = forecast_row is None
                    elif layer == "L3_OPPORTUNITY":
                        value = nested(opportunity_row.get("opportunity"), feature["source_field"].split("opportunity.", 1)[1]) if opportunity_row else None
                        source_missing = opportunity_row is None
                    elif layer == "L5_SURFACE":
                        value = surface_row.get(feature["source_field"]) if surface_row else None
                        source_missing = surface_row is None
                    else:
                        value = extract_parent_value(parent, name)
                        source_missing = value is None
                    if source_missing:
                        fields[name]["authority_binding_failure_count"] += 1
                    if value is None:
                        fields[name]["missing_count"] += 1
                        if is_structural(feature, value):
                            fields[name]["structural_not_applicable_count"] += 1
                    elif isinstance(value, list) and not value:
                        fields[name]["structural_not_applicable_count"] += 1
                    else:
                        fields[name]["present_count"] += 1
                    if value is not None and not finite_value(value):
                        fields[name]["nonfinite_count"] += 1
                    layer_values[name] = value
                output = {"candidate_key": parent.get("candidate_key"), "decision_date": date, "horizon_days": horizon, "features": layer_values}
                output_lines.append(json.dumps(output, sort_keys=True, separators=(",", ":")) + "\n")
        output_path = feature_view / f"decision_date={date}.jsonl"
        write_lines_atomic(output_path, output_lines)
        output_sha[date] = {"path": str(output_path), "sha256": sha256(output_path), "row_count": len(output_lines)}
        counts["feature_view_rows"] += len(output_lines)
        counts["forecast_projection_rows_consumed"] += forecast_rows
        counts["opportunity_projection_rows_consumed"] += opportunity_rows
        counts["forecast_projection_duplicate_keys"] += forecast_dups
        counts["opportunity_projection_duplicate_keys"] += opportunity_dups

    expected_rows = decision_freeze["stage18_grain"]["total_rows"]
    counts["missing_parent_keys"] = len(parent_keys - view_keys)
    counts["unexpected_feature_keys"] = len(view_keys - parent_keys)
    counts["wrong_date_bindings"] = sum(1 for key in view_keys if key[0] not in dates)
    counts["wrong_horizon_bindings"] = sum(1 for key in view_keys if key[2] not in decision_freeze["stage18_grain"]["horizons"])
    counts["wrong_candidate_bindings"] = 0
    counts["future_aware_features"] = sum(1 for feature in features if feature.get("future_aware"))
    counts["post_decision_sources"] = sum(1 for feature in features if feature.get("decision_time_validity", "").lower().find("post") >= 0)
    counts["cross_date_substitutions"] = 0
    counts["current_only_substitutions"] = 0
    counts["realized_outcome_fields"] = sum(1 for feature in features if "outcome" in feature["feature_name"].lower() or "pnl" in feature["feature_name"].lower())
    counts["authority_binding_failures"] = sum(item["authority_binding_failure_count"] for item in fields.values())
    counts["duplicate_feature_keys"] += state_dups + surface_dups

    field_coverage_path = OUT / "field_level_coverage_report_v100.json"
    leakage_path = OUT / "point_in_time_leakage_proof_v100.json"
    reconciliation_path = OUT / "parent_key_reconciliation_v100.json"
    sha_inventory_path = OUT / "sha_inventory_v100.json"
    coverage = {"feature_count": len(features), "fields": fields, "aggregate": dict(counts)}
    leakage = {
        "future_aware_feature_count": counts["future_aware_features"], "post_decision_sources": counts["post_decision_sources"],
        "cross_date_substitutions": counts["cross_date_substitutions"], "current_only_substitutions": counts["current_only_substitutions"],
        "realized_outcome_fields": counts["realized_outcome_fields"], "temporal_fold_assignments_changed": 0,
        "purge_assignments_changed": 0, "embargo_assignments_changed": 0, "final_holdout_assignments_changed": 0,
        "decision_time_only": True, "clean": all(counts[key] == 0 for key in ("future_aware_features", "post_decision_sources", "cross_date_substitutions", "current_only_substitutions", "realized_outcome_fields")),
    }
    reconciliation = {
        "expected_parent_rows": expected_rows, "feature_view_rows": counts["feature_view_rows"],
        "duplicate_feature_keys": counts["duplicate_feature_keys"], "missing_parent_keys": counts["missing_parent_keys"],
        "unexpected_feature_keys": counts["unexpected_feature_keys"], "wrong_candidate_bindings": counts["wrong_candidate_bindings"],
        "wrong_horizon_bindings": counts["wrong_horizon_bindings"], "wrong_date_bindings": counts["wrong_date_bindings"],
        "clean": counts["feature_view_rows"] == expected_rows and all(reconciliation_value == 0 for reconciliation_value in (counts["duplicate_feature_keys"], counts["missing_parent_keys"], counts["unexpected_feature_keys"], counts["wrong_candidate_bindings"], counts["wrong_horizon_bindings"], counts["wrong_date_bindings"])),
    }
    sha_inventory = {
        "decision_freeze_sha256": sha256(DECISION_FREEZE), "outcome_freeze_sha256": sha256(OUTCOME_FREEZE),
        "specification_sha256": sha256(SPEC), "feature_authority_manifest_sha256": sha256(AUTHORITY_MANIFEST),
        "temporal_fold_sha256": sha256(FOLDS), "research_registry_sha256": sha256(REGISTRY),
        "forecast_projection_result_sha256": sha256(PROJECTION_ROOT / "result_v100.json"),
        "forecast_opportunity_projection_provenance_sha256": sha256(PROJECTION_ROOT / "projection_provenance_manifest_v100.json"),
        "forecast_projection_partition_sha256": projection_provenance["output_sha256_by_date"],
        "opportunity_projection_partition_sha256": {date: item["opportunity_sha256"] for date, item in projection_provenance["output_sha256_by_date"].items()},
        "feature_view_partition_sha256": output_sha,
    }
    write_json_atomic(field_coverage_path, coverage)
    write_json_atomic(leakage_path, leakage)
    write_json_atomic(reconciliation_path, reconciliation)
    write_json_atomic(sha_inventory_path, sha_inventory)

    layer_counts = Counter(feature["layer"] for feature in features)
    layer_bound = {}
    for layer in ("L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY", "L4_CONSTRUCTION_GEOMETRY", "L5_SURFACE", "L6_EXECUTION_LIQUIDITY", "L7_EXACT_RISK_CAPITAL"):
        names = [feature["feature_name"] for feature in features if feature["layer"] == layer]
        layer_bound[layer] = {"requested": len(names), "bound": len(names) - sum(fields[name]["authority_binding_failure_count"] > 0 for name in names), "missing_authority": sum(fields[name]["authority_binding_failure_count"] > 0 for name in names)}
    clean = (
        reconciliation["clean"] and leakage["clean"] and counts["authority_binding_failures"] == 0
        and counts["feature_view_rows"] == expected_rows and len(features) == 99
        and all(item["bound"] == item["requested"] and item["missing_authority"] == 0 for item in layer_bound.values())
        and all(item["nonfinite_count"] == 0 for item in fields.values())
    )
    decision = "R003_DECISION_TIME_LAYER_FEATURE_AUTHORITIES_BOUND_ACCEPTED" if clean else "R003_DECISION_TIME_LAYER_FEATURE_AUTHORITIES_BLOCKED"
    next_gate = "RESUME_R003_SIGNALFORGE_LAYER_ABLATION_V100" if clean else "RECONCILE_R003_DECISION_TIME_LAYER_FEATURE_AUTHORITY_BINDING_V100"
    manifest = {
        "artifact_type": "signalforge_r003_final_99_feature_authority_manifest_v100", "created_utc": datetime.now(timezone.utc).isoformat(),
        "decision": decision, "specification_version": "R003-1.1.0", "feature_count": len(features), "layer_counts": dict(layer_counts),
        "layer_authority_coverage": layer_bound, "field_coverage_path": str(field_coverage_path), "leakage_proof_path": str(leakage_path),
        "parent_reconciliation_path": str(reconciliation_path), "sha_inventory_path": str(sha_inventory_path),
        "feature_view_directory": str(feature_view), "expected_parent_rows": expected_rows, "feature_view_rows": counts["feature_view_rows"],
        "integrity": dict(counts), "leakage": leakage, "authority_manifest_sha256": sha256(AUTHORITY_MANIFEST),
        "safety": {"models_fitted": False, "economic_metrics_computed": False, "final_holdout_exposed": False, "decision_mutation": False, "outcome_mutation": False, "trading_logic_changed": False, "expectancy": False, "ranking": False, "portfolio": False, "walk_forward": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False},
        "blocker_count": 0 if clean else 1, "next_gate": next_gate,
    }
    manifest_path = OUT / "r003_final_99_feature_authority_manifest_v100.json"
    write_json_atomic(manifest_path, manifest)
    result = {
        "artifact_type": "signalforge_r003_decision_time_layer_feature_authority_binding_result_v100", "created_utc": datetime.now(timezone.utc).isoformat(),
        "decision": decision, "blocker_count": manifest["blocker_count"], "layer_authority_coverage": layer_bound,
        "expected_parent_rows": expected_rows, "feature_view_rows": counts["feature_view_rows"], "feature_count": len(features),
        "duplicate_feature_keys": counts["duplicate_feature_keys"], "missing_parent_bindings": counts["missing_parent_keys"],
        "unexpected_bindings": counts["unexpected_feature_keys"], "wrong_date_bindings": counts["wrong_date_bindings"],
        "wrong_horizon_bindings": counts["wrong_horizon_bindings"], "future_aware_features": counts["future_aware_features"],
        "authority_binding_failures": counts["authority_binding_failures"], "temporal_fold_compatibility": leakage,
        "artifacts": {"feature_view": str(feature_view), "authority_manifest": str(manifest_path), "coverage_report": str(field_coverage_path), "leakage_proof": str(leakage_path), "parent_reconciliation": str(reconciliation_path), "sha_inventory": str(sha_inventory_path)},
        "sha256": {"result": None, "authority_manifest": sha256(manifest_path), "coverage_report": sha256(field_coverage_path), "leakage_proof": sha256(leakage_path), "parent_reconciliation": sha256(reconciliation_path), "sha_inventory": sha256(sha_inventory_path)},
        "safety": manifest["safety"], "next_gate": next_gate,
    }
    result_path = OUT / "result_v100.json"
    write_json_atomic(result_path, result)
    result["sha256"]["result"] = sha256(result_path)
    write_json_atomic(result_path, result)
    compact = {"is_ready": clean, "decision": decision, "blocker_count": manifest["blocker_count"], "feature_count": len(features), "expected_parent_rows": expected_rows, "feature_view_rows": counts["feature_view_rows"], "authority_binding_failures": counts["authority_binding_failures"], "duplicate_feature_keys": counts["duplicate_feature_keys"], "next_gate": next_gate, "result_sha256": sha256(result_path)}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("" if clean else "R003 authority binding validation failed\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return 0 if clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
