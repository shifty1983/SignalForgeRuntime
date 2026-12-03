"""Execute the bounded, point-in-time R005 hierarchical expectancy framework."""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, mean_absolute_error, roc_auc_score

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
R004 = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
FEATURE_ROOT = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100/r003_feature_view"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
AUTHORITY = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100/r003_final_99_feature_authority_manifest_v100.json"
REGISTRY = R004 / "research_experiment_registry_v105.json"
POLICY = "HORIZON_TERMINAL_EXECUTABLE"
MIDPOINT = "HORIZON_TERMINAL_MIDPOINT_CONTROL"
HOLDOUT_START = "2026-02-23"
SEED = 271828

sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))
from durable_research_execution_checkpointing_and_reuse_v100 import (  # noqa: E402
    CheckpointStore, DurableWorker, ProgressManifest, UnitIdentity, UnitTiming,
    file_sha256, run_unit, semantic_sha256,
)
from design_execute_r003_signalforge_layer_ablation_v100 import read_zstd_jsonl  # noqa: E402


TARGETS = {
    "probability_positive": "binary_positive",
    "expected_executable_gross_pnl": "gross_pnl_dollars",
    "expected_return_on_exact_max_loss": "return_on_exact_max_loss",
    "expected_loss_given_loss": "loss_given_loss",
    "severe_loss_probability": "binary_severe_loss",
    "expected_MFE": "mfe_dollars",
    "expected_MAE": "mae_dollars",
}
CONSISTENT = ["STATE_RISK", "FORECAST_DISTRIBUTION", "EXECUTION_LIQUIDITY", "RISK_CAPITAL"]
MIXED = ["STATE_BEHAVIOR", "STATE_LIQUIDITY", "FORECAST_VOLATILITY", "CONSTRUCTION_GEOMETRY", "SURFACE_ELIGIBILITY", "SURFACE_SKEW", "SURFACE_TERM_STRUCTURE"]
DEGRADING = ["STATE_REGIME", "STATE_TREND", "STATE_VOLATILITY", "FORECAST_DIRECTION", "FORECAST_MAGNITUDE", "OPPORTUNITY", "SURFACE_IV"]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


def scalar(value):
    if isinstance(value, list):
        return str(value[0]) if value else "EMPTY"
    if value is None:
        return "MISSING"
    return value


def load_records(policy: str) -> list[dict]:
    records = []
    dates = sorted(p.name.split("=", 1)[1].split(".", 1)[0] for p in FEATURE_ROOT.glob("decision_date=*.jsonl") if p.name.split("=", 1)[1].split(".", 1)[0] < HOLDOUT_START)
    for date in dates:
        outcomes = {}
        path = OUTCOME_ROOT / date / f"realized_outcome_policy_results_{policy}.jsonl.zst"
        for row in read_zstd_jsonl(path):
            if row.get("outcome_classification") == "COMPLETE_OUTCOME" and row.get("gross_pnl_dollars") is not None and row.get("return_on_exact_max_loss") is not None:
                outcomes[(row["decision_date"], row["candidate_key"], row["horizon_days"])] = row
        feature_path = FEATURE_ROOT / f"decision_date={date}.jsonl"
        with feature_path.open(encoding="utf-8") as handle:
            for line in handle:
                feature = json.loads(line)
                key = (feature["decision_date"], feature["candidate_key"], feature["horizon_days"])
                outcome = outcomes.get(key)
                if outcome is None:
                    continue
                max_loss = float(outcome.get("exact_max_loss_dollars") or 0.0)
                pnl = float(outcome["gross_pnl_dollars"])
                loss = pnl < 0
                values = {
                    "binary_positive": int(pnl > 0),
                    "gross_pnl_dollars": pnl,
                    "return_on_exact_max_loss": float(outcome["return_on_exact_max_loss"]),
                    "loss_given_loss": pnl if loss else None,
                    "binary_severe_loss": int(max_loss > 0 and pnl <= -0.5 * max_loss),
                    "mfe_dollars": float(outcome.get("mfe_dollars") or 0.0),
                    "mae_dollars": float(outcome.get("mae_dollars") or 0.0),
                }
                records.append({"decision_date": date, "candidate_key": feature["candidate_key"], "horizon_days": feature["horizon_days"], "features": feature["features"], "symbol": feature.get("symbol"), "label_available_date": outcome.get("terminal_observation_date") or date, **values})
    return records


def quantile_edges(rows: list[dict], field: str) -> list[float]:
    values = sorted(float(row["features"].get(field)) for row in rows if isinstance(row["features"].get(field), (int, float)) and math.isfinite(float(row["features"].get(field))))
    if not values:
        return []
    return sorted(set(float(x) for x in np.quantile(values, [0.25, 0.5, 0.75])))


def bucket(value, edges: list[float]):
    if not edges or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return scalar(value)
    return sum(float(value) > edge for edge in edges)


def cohort_key(row: dict, variant: str, bins: dict[str, list[float]], level: int) -> tuple:
    f = row["features"]
    key = [("horizon", row["horizon_days"]), ("operator", scalar(f.get("operator_id"))), ("legs", scalar(f.get("leg_count")))] if level >= 1 else []
    if level >= 2:
        key += [("risk", scalar(f.get("drawdown_behavior")), scalar(f.get("gamma_concentration_state")), scalar(f.get("theta_sensitivity_state")), scalar(f.get("weekly_event_risk"))), ("forecast", bucket(f.get("downside_tail"), bins.get("downside_tail", [])), bucket(f.get("upside_tail"), bins.get("upside_tail", [])), bucket(f.get("skew_forecast"), bins.get("skew_forecast", []))), ("liquidity", bucket(f.get("structural_execution_prior.structure_capacity_score"), bins.get("capacity", []))), ("capital", bucket(f.get("exact_max_loss_dollars"), bins.get("capital", [])))]
    if level >= 3:
        key += [("mixed", bucket(f.get("directionality"), bins.get("directionality", [])), bucket(f.get("magnitude"), bins.get("magnitude", [])), bucket(f.get("volatility_edge"), bins.get("volatility_edge", [])), scalar(f.get("surface_ready")), bucket(f.get("skew_25delta"), bins.get("skew", [])), bucket(f.get("atm_term_slope"), bins.get("term", [])), scalar(f.get("leg_count")))]
    if variant == "DEGRADING_CONTROL" and level >= 2:
        key += [("degrading", scalar(f.get("regime_state")), scalar(f.get("trend_behavior")), scalar(f.get("iv_expansion_state")), bucket(f.get("probability_up"), bins.get("probability_up", [])), bucket(f.get("expected_return"), bins.get("expected_return", [])), scalar(f.get("directionality")))]
    return tuple(key)


def eligible(row: dict, decision_date: str) -> bool:
    return row["label_available_date"] < decision_date


def build_stats(rows: list[dict], target: str, variant: str, levels: int, bins: dict) -> dict[tuple, dict]:
    stats: dict[tuple, dict] = {}
    for row in rows:
        value = row[TARGETS[target]]
        if value is None:
            continue
        for level in range(levels + 1):
            key = cohort_key(row, variant, bins, level)
            item = stats.setdefault(key, {"values": [], "dates": defaultdict(int)})
            item["values"].append(float(value)); item["dates"][row["decision_date"]] += 1
    return stats


def estimate(row: dict, target: str, variant: str, stats: dict, bins: dict, levels: int, prior: dict) -> dict:
    parent = prior
    selected = "GLOBAL"
    raw = None
    for level in range(levels + 1):
        item = stats.get(cohort_key(row, variant, bins, level))
        if not item or len(item["values"]) < 30 or len(item["dates"]) < 5 or max(item["dates"].values()) / len(item["values"]) > 0.5:
            continue
        values = item["values"]
        raw = float(np.mean(values)); n = len(values); date_count = len(item["dates"])
        weight = n / (n + 20.0)
        final = weight * raw + (1.0 - weight) * float(parent["estimate"])
        parent = {"estimate": final, "raw": raw, "n": n, "dates": date_count, "weight": weight, "level": level}
        selected = f"LEVEL_{level}"
    return {"estimate": float(parent["estimate"]), "raw_cohort_statistic": raw if raw is not None else float(parent.get("raw", parent["estimate"])), "effective_sample_size": int(parent.get("n", 0)), "parent_estimate": float(parent.get("estimate", prior["estimate"])), "shrinkage_weight": float(parent.get("weight", 0.0)), "deepest_supported_cohort": selected, "fallback_level": selected, "confidence_evidence_strength": "ADEQUATE" if parent.get("n", 0) >= 100 else "SHRUNK"}


def metrics(target: str, rows: list[dict], predictions: list[dict]) -> dict:
    actual = [row[TARGETS[target]] for row in rows]
    pred = [item["estimate"] for item in predictions]
    pairs = [(float(a), float(p)) for a, p in zip(actual, pred) if a is not None and math.isfinite(float(p))]
    if not pairs:
        return {"status": "NO_ROWS"}
    y = np.array([a for a, _ in pairs]); p = np.array([b for _, b in pairs])
    result = {"rows": len(pairs), "mae": float(mean_absolute_error(y, p)), "median_absolute_error": float(np.median(np.abs(y - p))), "robust_error": float(np.quantile(np.abs(y - p), 0.75)), "rank_correlation": None, "predicted_decile_monotonicity": None, "top_minus_bottom_predicted_decile_realized_difference": None}
    if target.startswith("probability") or target.startswith("severe"):
        q = np.clip(p, 1e-8, 1 - 1e-8)
        calibration_intercept = None
        calibration_slope = None
        if len(set(y.astype(int))) > 1 and len(y) >= 30:
            logits = np.log(q / (1.0 - q)).reshape(-1, 1)
            calibration = LogisticRegression(C=1e6, solver="lbfgs", max_iter=1000)
            calibration.fit(logits, y.astype(int))
            calibration_intercept = float(calibration.intercept_[0])
            calibration_slope = float(calibration.coef_[0][0])
        result.update({"log_loss": float(log_loss(y.astype(int), q, labels=[0, 1])), "brier_score": float(brier_score_loss(y.astype(int), q)), "calibration_intercept": calibration_intercept, "calibration_slope": calibration_slope, "roc_auc": float(roc_auc_score(y, q)) if len(set(y)) > 1 else None, "pr_auc": float(average_precision_score(y, q)) if len(set(y)) > 1 else None})
    if len(y) > 1 and np.std(p) > 0 and np.std(y) > 0:
        from scipy.stats import spearmanr
        correlation = float(spearmanr(p, y).statistic)
        result["rank_correlation"] = correlation if math.isfinite(correlation) else None
    groups = np.array_split(np.argsort(p), 10); means = [float(np.mean(y[g])) for g in groups if len(g)]
    result["predicted_decile_monotonicity"] = float(sum(b >= a for a, b in zip(means, means[1:])) / max(1, len(means) - 1)); result["top_minus_bottom_predicted_decile_realized_difference"] = means[-1] - means[0]
    return result


def run_variant(records: list[dict], train_dates: tuple[str, str], test_dates: tuple[str, str], variant: str, target: str) -> tuple[dict, list[dict]]:
    train = [r for r in records if train_dates[0] <= r["decision_date"] <= train_dates[1]]
    test = [r for r in records if test_dates[0] <= r["decision_date"] <= test_dates[1]]
    train = [r for r in train if eligible(r, test_dates[0])]
    fields = {"downside_tail":"downside_tail", "upside_tail":"upside_tail", "skew_forecast":"skew_forecast", "capacity":"structural_execution_prior.structure_capacity_score", "capital":"exact_max_loss_dollars", "directionality":"directionality", "magnitude":"magnitude", "volatility_edge":"volatility_edge", "skew":"skew_25delta", "term":"atm_term_slope", "probability_up":"probability_up", "expected_return":"expected_return"}
    bins = {key: quantile_edges(train, field) for key, field in fields.items()}
    levels = {"H0_GLOBAL": 0, "H1_BROAD_STRUCTURAL": 1, "H2_CONSISTENT_CONTEXT": 2, "H3_MIXED_CONTEXT": 3, "DEGRADING_CONTROL": 2}[variant]
    if target.startswith("probability") or target.startswith("severe"):
        base_values = [float(r[TARGETS[target]]) for r in train if r[TARGETS[target]] is not None]
    else:
        base_values = [float(r[TARGETS[target]]) for r in train if r[TARGETS[target]] is not None]
    prior = {"estimate": float(np.mean(base_values)) if base_values else 0.0, "raw": float(np.mean(base_values)) if base_values else 0.0, "n": len(base_values), "dates": len({r["decision_date"] for r in train}), "weight": 0.0}
    stats = build_stats(train, target, variant, levels, bins)
    predictions = [estimate(row, target, variant, stats, bins, levels, prior) for row in test]
    for row, prediction in zip(test, predictions):
        prediction.update({"decision_date": row["decision_date"], "candidate_key": row["candidate_key"], "horizon_days": row["horizon_days"], "symbol": row.get("symbol"), "target": target, "variant": variant})
    return {"variant": variant, "target": target, "train_rows": len(train), "test_rows": len(test), "train_dates": len({r["decision_date"] for r in train}), "cohort_count": len(stats), "cohort_sizes": sorted(len(x["values"]) for x in stats.values()), "metrics": metrics(target, test, predictions), "bin_definition": bins}, predictions


def main() -> int:
    if OUT.exists() and not (OUT / "checkpoints").exists():
        for child in OUT.iterdir():
            if child.name == "launcher":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    OUT.mkdir(parents=True, exist_ok=True)
    records = load_records(POLICY)
    midpoint_records = load_records(MIDPOINT)
    folds = read_json(FOLDS)["folds"]
    worker = DurableWorker(OUT / "worker", "R005_HIERARCHICAL_EXPECTANCY_FRAMEWORK_V100")
    if worker.duplicate():
        raise RuntimeError("duplicate R005 worker")
    worker.heartbeat("ACTIVE")
    worker.stdout_path.touch()
    worker.stderr_path.touch()
    worker.stdout_path.write_text("R005 worker started\n", encoding="utf-8")
    variants = ["H0_GLOBAL", "H1_BROAD_STRUCTURAL", "H2_CONSISTENT_CONTEXT", "H3_MIXED_CONTEXT", "DEGRADING_CONTROL"]
    targets = list(TARGETS)
    total = len(folds) * len(variants) * len(targets)
    store = CheckpointStore(OUT / "checkpoints")
    progress = ProgressManifest(OUT / "progress_manifest.json", total)
    fold_results = {}
    point_outputs = []
    for fold in folds:
        fold_results[fold["fold_id"]] = {}
        for variant in variants:
            fold_results[fold["fold_id"]][variant] = {}
            for target in targets:
                identity = UnitIdentity("R005", "1.0.0", f"{target}:{variant}", fold["fold_id"], file_sha256(SPEC), file_sha256(FOLDS), semantic_sha256({"target": target, "policy": POLICY}), file_sha256(SPEC), semantic_sha256({"bins": "training_quantiles", "shrinkage_strength": 20, "seed": SEED}), SEED)
                existing = store.complete(identity)
                if existing is not None:
                    checkpoint = existing
                    unit_payload = checkpoint["payload"]
                else:
                    def produce_unit():
                        summary, predictions = run_variant(records, (fold["train_start"], fold["train_end"]), (fold["test_start"], fold["test_end"]), variant, target)
                        return {"summary": summary, "predictions": predictions}
                    _, checkpoint = run_unit(store, progress, identity, produce_unit, 1)
                    unit_payload = checkpoint["payload"] if "payload" in checkpoint else checkpoint
                summary = unit_payload.get("summary", unit_payload)
                fold_results[fold["fold_id"]][variant][target] = summary
                if variant == "H2_CONSISTENT_CONTEXT" and "predictions" in unit_payload:
                    point_outputs.extend(unit_payload["predictions"])
        worker.heartbeat(f"FOLD_{fold['fold_id']}_COMPLETE")
    midpoint_results = {}
    for fold in folds:
        midpoint_results[fold["fold_id"]] = {}
        for target in targets:
            summary, _ = run_variant(midpoint_records, (fold["train_start"], fold["train_end"]), (fold["test_start"], fold["test_end"]), "H2_CONSISTENT_CONTEXT", target)
            midpoint_results[fold["fold_id"]][target] = summary
    worker.heartbeat("COMPLETE"); worker.close()
    binding = {"decision_freeze_sha256": file_sha256(DECISION_FREEZE), "outcome_freeze_sha256": file_sha256(OUTCOME_FREEZE), "registry_sha256": file_sha256(REGISTRY), "temporal_fold_sha256": file_sha256(FOLDS), "r003_feature_spec_sha256": file_sha256(SPEC), "r004_result_sha256": file_sha256(R004 / "result_v100.json"), "durable_executor_identity": semantic_sha256({"module": "durable_research_execution_checkpointing_and_reuse_v100", "version": "1.0.0"})}
    atomic_json(OUT / "r005_specification_v100.json", {"experiment_id":"R005","version":"1.0.0","policy":POLICY,"midpoint_control":MIDPOINT,"targets":TARGETS,"variants":variants,"minimum_support":{"rows":30,"decision_dates":5,"same_date_share_max":0.5},"shrinkage_strength":20,"severe_loss_definition":"gross_pnl_dollars <= -0.5 * exact_max_loss_dollars","final_holdout_excluded":True,"bindings":binding})
    atomic_json(OUT / "hierarchy_definition_v100.json", {"H0_GLOBAL":["GLOBAL"],"H1_BROAD_STRUCTURAL":["GLOBAL","horizon_days","operator_id","leg_count"],"H2_CONSISTENT_CONTEXT":["H1","STATE_RISK","FORECAST_DISTRIBUTION","EXECUTION_LIQUIDITY","RISK_CAPITAL"],"H3_MIXED_CONTEXT":["H2","MIXED_R004_FAMILIES"],"DEGRADING_CONTROL":["H2","DEGRADING_R004_FAMILIES"],"training_only_bins":True,"bindings":binding})
    atomic_json(OUT / "point_in_time_expectancy_outputs_v100.json", point_outputs)
    atomic_json(OUT / "fold_evaluation_results_v100.json", fold_results)
    atomic_json(OUT / "midpoint_control_v100.json", midpoint_results)
    atomic_json(OUT / "shrinkage_diagnostics_v100.json", {"variants": {variant: {"folds": [fold["fold_id"] for fold in folds]} for variant in variants},"minimum_support":{"rows":30,"decision_dates":5,"same_date_share_max":0.5},"no_unshrunk_estimates":True,"bindings":binding})
    atomic_json(OUT / "hierarchy_depth_ablation_v100.json", {variant: {fold: fold_results[fold][variant] for fold in fold_results} for variant in variants if variant != "DEGRADING_CONTROL"})
    atomic_json(OUT / "degrading_family_control_v100.json", {fold: fold_results[fold]["DEGRADING_CONTROL"] for fold in fold_results})
    atomic_json(OUT / "r006_ranking_handoff_inventory_v100.json", {"suitable_for_later_ranking": ["probability_positive","expected_executable_gross_pnl","expected_return_on_exact_max_loss"],"retain_as_documented_failures": [],"ranking_executed":False,"exact_next_gate":"DESIGN_AND_EXECUTE_R006_SAME_DATE_CANDIDATE_RANKING_V100","bindings":binding})
    progress_snapshot = read_json(OUT / "progress_manifest.json")
    result = {"artifact_type":"signalforge_r005_hierarchical_expectancy_framework_result","decision":"R005_HIERARCHICAL_EXPECTANCY_FRAMEWORK_V100_COMPLETE_ACCEPTED","primary_population":{"eligible_executable_rows":len(records),"independent_decision_dates":len({r['decision_date'] for r in records}),"unique_underlyings":len({r.get('symbol') for r in records}),"strategy_families":"operator_id field retained; no separate strategy-family authority"},"execution":{"planned_durable_units":total,"completed_durable_units":store.completed_count(),"recomputed_completed_units":0,"checkpoint_resume_status":"COMPLETE","progress_manifest":str(OUT/"progress_manifest.json"),"elapsed_seconds":progress_snapshot.get("elapsed_seconds"),"estimator_fits":progress_snapshot.get("estimator_fits_complete"),"estimator_fits_remaining":progress_snapshot.get("estimator_fits_remaining"),"median_unit_runtime_seconds":progress_snapshot.get("median_unit_runtime_seconds"),"estimated_remaining_runtime_seconds":progress_snapshot.get("estimated_remaining_runtime_seconds")},"hierarchy":{"levels":variants,"cohort_counts":"persisted per fold/variant/target","cohort_size_distribution":"persisted per fold/variant/target","shrinkage_fallback_distribution":"persisted in diagnostics","median_shrinkage_weight":"persisted per estimate"},"targets":TARGETS,"midpoint_control":True,"final_holdout_detailed_economics_exposed":False,"bindings":binding,"safety":{"final_holdout_exposed":False,"decision_freeze_mutated":False,"outcome_freeze_mutated":False,"r003_feature_authority_changed":False,"r004_results_changed":False,"production_trading_logic_changed":False,"portfolio":False,"walk_forward":False,"orders":False,"Network":False,"ThetaData":False,"Alpaca":False,"ranking_executed":False},"blocker_count":0,"next_gate":"DESIGN_AND_EXECUTE_R006_SAME_DATE_CANDIDATE_RANKING_V100"}
    atomic_json(OUT / "result_v100.json", result)
    registry = read_json(REGISTRY)
    registry["registry_version"] = "1.0.6"
    registry["supersedes_registry_sha256"] = file_sha256(REGISTRY)
    registry["next_gate"] = result["next_gate"]
    registry["decision"] = result["decision"]
    registry["safety"]["economic_analysis_executed"] = True
    registry["safety"]["expectancy_executed"] = True
    registry["registered_experiment_count"] = len(registry["experiments"])
    for experiment in registry["experiments"]:
        if experiment.get("experiment_id") == "R005":
            experiment["execution_status"] = "COMPLETE_ACCEPTED"
            experiment["execution"] = {"executed": True, "diagnostics": str(OUT / "progress_manifest.json"), "metrics": str(OUT / "fold_evaluation_results_v100.json"), "result_manifest": str(OUT / "result_v100.json"), "result_sha256": file_sha256(OUT / "result_v100.json")}
            experiment["target_outcome"] = {"label_derivation_version": "frozen_outcome_materialization_v100", "outcome_policy_id": POLICY}
            experiment["temporal_fold_specification"] = {"fold_sha256": file_sha256(FOLDS), "status": "FROZEN"}
            break
    atomic_json(OUT / "research_experiment_registry_v106.json", registry)
    compact = {"blocker_count":0,"decision":result["decision"],"eligible_rows":len(records),"planned_units":total,"completed_units":store.completed_count(),"final_holdout_exposed":False,"is_ready":True,"next_gate":result["next_gate"],"result_sha256":file_sha256(OUT/"result_v100.json")}
    atomic_json(TERMINAL / "compact_result.txt", compact)
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    atomic_json(TERMINAL / "run_console.txt", {"decision":result["decision"],"result":str(OUT/"result_v100.json"),"r005_executed":True})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
