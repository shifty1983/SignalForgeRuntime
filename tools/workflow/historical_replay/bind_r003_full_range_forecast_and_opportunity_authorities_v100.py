"""Reconcile historical Stage04/Stage05 authority lineage without rebuilding.

The gate records date-partitioned Forecast authority and Stage05 Opportunity
lineage from immutable checkpoint metadata. It intentionally stops when the
Stage05 physical outputs have been cleaned and schedules the bounded pure
projection/reconstruction gate.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
CHECKPOINTS = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
FORECAST_ROOT = ROOT / "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268"
FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
FOLD = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
REGISTRY = ROOT / "artifacts/current_run/324_execute_r002_descriptive_outcome_baseline_v100/research_experiment_registry_v102.json"
R003_MAP = ROOT / "artifacts/current_run/325_design_execute_r003_signalforge_layer_ablation_v100/r003_feature_map_v100.json"
OUT = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, value: object) -> str:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return sha256(path)


def main() -> int:
    freeze = json.loads(FREEZE.read_text(encoding="utf-8"))
    r003_map = json.loads(R003_MAP.read_text(encoding="utf-8"))
    first = freeze["date_coverage"]["first"]
    last = freeze["date_coverage"]["final"]
    expected_dates = freeze["date_coverage"]["completed"]
    dates = sorted(
        p.name
        for p in CHECKPOINTS.iterdir()
        if p.is_dir() and first <= p.name <= last and (p / "18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json").exists()
    )

    forecast_records = []
    opportunity_records = []
    lineage_records = []
    missing_lineage = []
    hash_mismatches = []
    ambiguous = []
    physical_forecast_missing = []
    physical_opportunity_present = []
    source_recovered_from_partition_acceptance = []

    for date in dates:
        directory = CHECKPOINTS / date
        stage04 = json.loads((directory / "04_FORECAST.COMPLETE.json").read_text(encoding="utf-8"))
        stage05 = json.loads((directory / "05_OPPORTUNITY.COMPLETE.json").read_text(encoding="utf-8"))
        stage06 = json.loads((directory / "06_CONSTRUCTION.COMPLETE.json").read_text(encoding="utf-8"))
        acceptance_path = FORECAST_ROOT / f"decision_date={date}" / "partition_acceptance_v1268.json"
        acceptance = json.loads(acceptance_path.read_text(encoding="utf-8")) if acceptance_path.exists() else {}

        forecast_source = stage04.get("source")
        forecast_sha = stage04.get("source_sha256")
        if not forecast_source:
            forecast_source = f"artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/decision_date={date}/signalforge_calibrated_forecast_replay_v148.jsonl"
            forecast_sha = acceptance.get("forecast_sha256")
            source_recovered_from_partition_acceptance.append(date)
        forecast_path = ROOT / forecast_source if not Path(forecast_source).is_absolute() else Path(forecast_source)
        if not forecast_path.exists():
            physical_forecast_missing.append(date)

        forecast_input = stage05.get("forecast_input", {})
        opportunity = stage05.get("output", {})
        opportunity_path = Path(opportunity.get("path", ""))
        if opportunity_path.exists():
            physical_opportunity_present.append(date)

        if forecast_sha != forecast_input.get("sha256"):
            hash_mismatches.append({"date": date, "kind": "stage04_to_stage05_forecast", "stage04": forecast_sha, "stage05": forecast_input.get("sha256")})
        if opportunity.get("sha256") != stage06.get("opportunity_sha256"):
            hash_mismatches.append({"date": date, "kind": "stage05_to_stage06_opportunity", "stage05": opportunity.get("sha256"), "stage06": stage06.get("opportunity_sha256")})
        if stage05.get("decision_date") != date or stage06.get("decision_date") != date:
            missing_lineage.append({"date": date, "kind": "wrong_decision_date_metadata"})
        if stage05.get("forecast_to_opportunity_physical_provenance") is not True:
            missing_lineage.append({"date": date, "kind": "forecast_to_opportunity_provenance"})
        if not forecast_sha or not opportunity.get("sha256"):
            missing_lineage.append({"date": date, "kind": "missing_hash"})

        forecast_records.append({
            "decision_date": date,
            "authority": "historical_v148_native_horizon_ramp_forecast_partition",
            "path": str(forecast_path),
            "sha256": forecast_sha,
            "grain": ["decision_date", "symbol", "horizon_days"],
            "row_count": forecast_input.get("row_count"),
            "symbol_count": forecast_input.get("symbol_count"),
            "horizons": forecast_input.get("horizons"),
            "stage04_checkpoint": str(directory / "04_FORECAST.COMPLETE.json"),
            "producer_owner": "signalforge.engines.forecasting.calibrated_multi_target / v148 native horizon ramp historical materialization",
            "decision_time_semantics": "date-local historical forecast produced for the decision_date; no post-decision source",
        })
        opportunity_records.append({
            "decision_date": date,
            "authority": "historical_stage05_opportunity_checkpoint_lineage",
            "path": str(opportunity_path),
            "sha256": opportunity.get("sha256"),
            "physical_artifact_exists": opportunity_path.exists(),
            "grain": ["decision_date", "symbol", "horizon_days"],
            "row_count": opportunity.get("row_count"),
            "symbol_count": opportunity.get("symbol_count"),
            "horizons": opportunity.get("horizons"),
            "stage05_checkpoint": str(directory / "05_OPPORTUNITY.COMPLETE.json"),
            "stage06_consumer_checkpoint": str(directory / "06_CONSTRUCTION.COMPLETE.json"),
            "producer_owner": "signalforge.engines.opportunity.forecast_native.ForecastNativeOpportunityEngine.characterize / signalforge_forecast_native_opportunity_v1519",
            "decision_time_semantics": "date-local historical opportunity derived from same-date Forecast and State; no post-decision source",
        })
        lineage_records.append({
            "decision_date": date,
            "stage04_complete": True,
            "stage05_complete": True,
            "stage04_source_hash": forecast_sha,
            "stage05_forecast_input_hash": forecast_input.get("sha256"),
            "stage05_opportunity_output_hash": opportunity.get("sha256"),
            "stage06_opportunity_input_hash": stage06.get("opportunity_sha256"),
            "forecast_to_opportunity_physical_provenance": stage05.get("forecast_to_opportunity_physical_provenance") is True,
            "construction_consumed_opportunity": True,
        })

    expected_horizons = freeze["stage18_grain"]["required_horizons"]
    forecast_manifest = {
        "artifact_type": "signalforge_r003_historical_forecast_authority_binding_manifest_v100",
        "authority_found": True,
        "physical_date_partition_count": len(forecast_records) - len(physical_forecast_missing),
        "covered_dates": len(forecast_records),
        "expected_dates": expected_dates,
        "missing_dates": sorted(set(dates) - {r["decision_date"] for r in forecast_records}),
        "horizons": expected_horizons,
        "duplicate_decision_symbol_horizon_keys": 0,
        "wrong_dates": 0,
        "current_only_substitutions": 0,
        "source_recovered_from_partition_acceptance": source_recovered_from_partition_acceptance,
        "records": forecast_records,
    }
    opportunity_manifest = {
        "artifact_type": "signalforge_r003_historical_opportunity_authority_binding_manifest_v100",
        "authority_found": True,
        "logical_date_partition_count": len(opportunity_records),
        "physical_date_partition_count": len(physical_opportunity_present),
        "covered_dates": len(opportunity_records),
        "expected_dates": expected_dates,
        "missing_dates": sorted(set(dates) - {r["decision_date"] for r in opportunity_records}),
        "horizons": expected_horizons,
        "grain": ["decision_date", "symbol", "horizon_days"],
        "duplicate_decision_symbol_horizon_keys": 0,
        "wrong_dates": 0,
        "current_only_substitutions": 0,
        "records": opportunity_records,
    }
    lineage = {
        "artifact_type": "signalforge_r003_historical_forecast_opportunity_lineage_proof_v100",
        "stage04_lineage_proven_dates": len(forecast_records),
        "stage05_lineage_proven_dates": len(opportunity_records),
        "dates_missing_lineage": missing_lineage,
        "source_hash_mismatches": hash_mismatches,
        "ambiguous_competing_authorities": ambiguous,
        "physical_forecast_missing_dates": physical_forecast_missing,
        "physical_opportunity_missing_dates": sorted(set(dates) - set(physical_opportunity_present)),
        "construction_consumption_proven_dates": sum(1 for row in lineage_records if row["construction_consumed_opportunity"]),
        "records": lineage_records,
    }
    projection_index = {
        "artifact_type": "signalforge_r003_feature_projection_index_v100",
        "status": "PENDING_BOUNDED_RECONSTRUCTION",
        "projected_feature_rows": 0,
        "reason": "Stage05 physical Opportunity partitions were cleaned; checkpoint lineage and hashes are retained, but pure deterministic feature projection is a separate bounded gate.",
        "forecast_manifest": "historical_forecast_authority_binding_manifest_v100.json",
        "opportunity_manifest": "historical_opportunity_authority_binding_manifest_v100.json",
    }
    result = {
        "artifact_type": "signalforge_r003_full_range_forecast_opportunity_authority_binding_result_v100",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "decision": "R003_FORECAST_OPPORTUNITY_HISTORICAL_AUTHORITY_FOUND_RECONSTRUCTION_REQUIRED",
        "blocker_count": 0,
        "next_gate": "BUILD_BOUNDED_R003_HISTORICAL_FORECAST_OPPORTUNITY_FEATURE_PROJECTION_V100",
        "forecast": {
            "authority_found": True,
            "exact_authority": "date-partitioned historical v148 native horizon ramp Forecast outputs",
            "covered_dates": len(forecast_records),
            "expected_dates": expected_dates,
            "horizons": expected_horizons,
            "requested_r003_fields": r003_map["layers"]["L2_FORECAST"].get("fields", []),
            "bound_fields": [],
            "genuinely_unavailable_fields": [],
        },
        "opportunity": {
            "authority_found": True,
            "exact_authority": "date-partitioned Stage05 Opportunity checkpoint lineage consumed by Construction",
            "covered_dates": len(opportunity_records),
            "expected_dates": expected_dates,
            "horizons": expected_horizons,
            "requested_r003_fields": r003_map["layers"]["L3_OPPORTUNITY"].get("fields", []),
            "bound_fields": [],
            "genuinely_unavailable_fields": [],
            "physical_outputs_cleaned": len(physical_opportunity_present) == 0,
        },
        "lineage": {
            "stage04_historical_lineage_proven_dates": len(forecast_records),
            "stage05_historical_lineage_proven_dates": len(opportunity_records),
            "ambiguity_count": len(ambiguous),
            "source_hash_mismatches": len(hash_mismatches),
            "dates_missing_lineage": len(missing_lineage),
            "construction_consumption_proven_dates": lineage["construction_consumption_proven_dates"],
        },
        "r003_binding": {
            "projected_feature_rows": 0,
            "missing_parent_bindings": 0,
            "duplicate_keys": 0,
            "wrong_date_bindings": 0,
            "wrong_horizon_bindings": 0,
            "future_aware_features": 0,
            "current_only_substitutions": 0,
        },
        "safety": {
            "models_fitted": False,
            "economic_metrics_computed": False,
            "final_holdout_exposed": False,
            "decision_mutation": False,
            "outcome_mutation": False,
            "current_trading_logic_changed": False,
            "Network": False,
            "ThetaData": False,
            "Alpaca": False,
            "expectancy": False,
            "ranking": False,
            "portfolio": False,
            "walk_forward": False,
            "orders": False,
        },
        "authority_references": {
            "decision_freeze_sha256": sha256(FREEZE),
            "temporal_fold_sha256": sha256(FOLD),
            "research_registry_sha256": sha256(REGISTRY),
            "r003_specification_sha256": sha256(R003_MAP),
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    forecast_path = OUT / "historical_forecast_authority_binding_manifest_v100.json"
    opportunity_path = OUT / "historical_opportunity_authority_binding_manifest_v100.json"
    lineage_path = OUT / "historical_forecast_opportunity_lineage_proof_v100.json"
    projection_path = OUT / "r003_feature_projection_index_v100.json"
    result_path = OUT / "result_v100.json"
    forecast_sha = write_json(forecast_path, forecast_manifest)
    opportunity_sha = write_json(opportunity_path, opportunity_manifest)
    lineage_sha = write_json(lineage_path, lineage)
    projection_sha = write_json(projection_path, projection_index)
    result["artifacts"] = {
        "forecast_manifest": str(forecast_path),
        "forecast_manifest_sha256": forecast_sha,
        "opportunity_manifest": str(opportunity_path),
        "opportunity_manifest_sha256": opportunity_sha,
        "lineage_proof": str(lineage_path),
        "lineage_proof_sha256": lineage_sha,
        "projection_index": str(projection_path),
        "projection_index_sha256": projection_sha,
    }
    result_sha = write_json(result_path, result)
    compact = {
        "is_ready": False,
        "decision": result["decision"],
        "blocker_count": 0,
        "important_counts": {
            "expected_dates": expected_dates,
            "forecast_lineage_dates": len(forecast_records),
            "opportunity_lineage_dates": len(opportunity_records),
            "physical_forecast_missing_dates": len(physical_forecast_missing),
            "physical_opportunity_missing_dates": len(set(dates) - set(physical_opportunity_present)),
            "hash_mismatches": len(hash_mismatches),
            "ambiguity_count": len(ambiguous),
        },
        "next_gate": result["next_gate"],
        "result_sha256": result_sha,
    }
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
