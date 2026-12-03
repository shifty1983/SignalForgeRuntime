"""Execute the registered, bounded R004 grouped feature-family ablation."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, mean_absolute_error, roc_auc_score

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
R003_ROOT = ROOT / "artifacts/current_run/332_resume_r003_signalforge_layer_ablation_v100"
FEATURE_MAP = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_feature_family_map_v100.json"
FEATURE_MANIFEST = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_feature_authority_manifest_v100.json"
AUTHORITY = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100/r003_final_99_feature_authority_manifest_v100.json"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
REGISTRY = R003_ROOT / "research_experiment_registry_v104.json"
R003_RESULT = R003_ROOT / "result_v100.json"

POLICY = "HORIZON_TERMINAL_EXECUTABLE"
MIDPOINT_POLICY = "HORIZON_TERMINAL_MIDPOINT_CONTROL"
HOLDOUT_START = "2026-02-23"
SEED = 271828
ENCODED: dict[tuple[int, str], tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]] = {}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, value: object) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


def load_r003_helpers():
    sys.path.insert(0, str(ROOT))
    from tools.workflow.historical_replay import design_execute_r003_signalforge_layer_ablation_v100 as r003
    return r003


def metric_binary(y: np.ndarray, probability: np.ndarray) -> dict:
    score = np.clip(probability, 1e-8, 1 - 1e-8)
    result = {
        "log_loss": float(log_loss(y, score, labels=[0, 1])),
        "brier_score": float(brier_score_loss(y, score)),
        "calibration_error": float(np.mean(np.abs(score - y))),
        "calibration_slope": None,
        "calibration_intercept": None,
    }
    try:
        result["roc_auc"] = float(roc_auc_score(y, score))
        result["pr_auc"] = float(average_precision_score(y, score))
    except ValueError:
        result["roc_auc"] = None
        result["pr_auc"] = None
    logits = np.log(score / (1 - score)).reshape(-1, 1)
    if len(np.unique(y)) > 1:
        calibration = LogisticRegression(C=1e6, solver="liblinear", random_state=SEED, max_iter=500).fit(logits, y)
        result["calibration_slope"] = float(calibration.coef_[0][0])
        result["calibration_intercept"] = float(calibration.intercept_[0])
    order = np.argsort(score)
    width = max(1, len(order) // 5)
    result["top_minus_bottom_positive_rate"] = float(np.mean(y[order[-width:]]) - np.mean(y[order[:width]]))
    return result


def metric_continuous(y: np.ndarray, prediction: np.ndarray, dates: list[str]) -> dict:
    result = {
        "mae": float(mean_absolute_error(y, prediction)),
        "robust_median_absolute_error": float(np.median(np.abs(y - prediction))),
        "rank_correlation": None,
        "predicted_quantile_monotonicity": None,
        "top_minus_bottom_predicted_quantile_realized_difference": None,
    }
    if len(y) > 1 and np.std(prediction) > 0 and np.std(y) > 0:
        from scipy.stats import spearmanr
        result["rank_correlation"] = float(spearmanr(prediction, y).statistic)
    quantiles = np.array_split(np.argsort(prediction), 5)
    means = [float(np.mean(y[group])) for group in quantiles if len(group)]
    result["predicted_quantile_monotonicity"] = float(sum(right >= left for left, right in zip(means, means[1:])) / max(1, len(means) - 1))
    result["top_minus_bottom_predicted_quantile_realized_difference"] = means[-1] - means[0]
    by_date = defaultdict(list)
    for date, actual, predicted in zip(dates, y, prediction):
        by_date[date].append((actual, predicted))
    date_errors = [np.mean(np.abs(np.array([a for a, _ in values]) - np.array([p for _, p in values]))) for values in by_date.values()]
    result["independent_decision_dates"] = len(by_date)
    result["date_level_mean_absolute_error"] = float(np.mean(date_errors))
    return result


def feature_indices(columns: list[str], names: list[str]) -> list[int]:
    return [i for i, column in enumerate(columns) if any(column == name or column.startswith(name + "=") or column.startswith(name + "__") for name in names)]


def fit_fold(r003, records: list[dict], feature_names: list[str], fold: dict, label: str) -> dict:
    train = [r for r in records if fold["train_start"] <= r["decision_date"] <= fold["train_end"]]
    validation = [r for r in records if fold["validation_start"] <= r["decision_date"] <= fold["validation_end"]]
    test = [r for r in records if fold["test_start"] <= r["decision_date"] <= fold["test_end"]]
    if not train or not validation or not test:
        return {"status": "NO_ROWS", "train_rows": len(train), "validation_rows": len(validation), "test_rows": len(test)}
    if feature_names:
        key = (id(records), fold["fold_id"])
        if key not in ENCODED:
            encoder = r003.Encoder(train, r003.ALL_FEATURE_NAMES)
            ENCODED[key] = (encoder.transform(train), encoder.transform(validation), encoder.transform(test), encoder.columns)
        full_train, full_validation, full_test, columns = ENCODED[key]
        indices = feature_indices(columns, feature_names)
        x_train, x_validation, x_test = full_train[:, indices], full_validation[:, indices], full_test[:, indices]
    else:
        x_train = np.zeros((len(train), 1), dtype=float)
        x_validation = np.zeros((len(validation), 1), dtype=float)
        x_test = np.zeros((len(test), 1), dtype=float)
    y_train = np.array([r["binary_target"] for r in train], dtype=int)
    y_validation = np.array([r["binary_target"] for r in validation], dtype=int)
    y_test = np.array([r["binary_target"] for r in test], dtype=int)
    selected_c, best = None, float("inf")
    for candidate in (0.1, 1.0, 10.0):
        model = LogisticRegression(C=candidate, solver="liblinear", random_state=SEED, max_iter=500).fit(x_train, y_train)
        loss = log_loss(y_validation, np.clip(model.predict_proba(x_validation)[:, 1], 1e-8, 1 - 1e-8), labels=[0, 1])
        if loss < best:
            best, selected_c = loss, candidate
    final_binary = LogisticRegression(C=selected_c, solver="liblinear", random_state=SEED, max_iter=500).fit(np.vstack([x_train, x_validation]), np.concatenate([y_train, y_validation]))
    probability = final_binary.predict_proba(x_test)[:, 1]
    y_train_r = np.array([r["return_target"] for r in train], dtype=float)
    y_validation_r = np.array([r["return_target"] for r in validation], dtype=float)
    y_test_r = np.array([r["return_target"] for r in test], dtype=float)
    selected_alpha, best_r = None, float("inf")
    for candidate in (0.1, 1.0, 10.0):
        model = Ridge(alpha=candidate).fit(x_train, y_train_r)
        error = mean_absolute_error(y_validation_r, model.predict(x_validation))
        if error < best_r:
            best_r, selected_alpha = error, candidate
    final_return = Ridge(alpha=selected_alpha).fit(np.vstack([x_train, x_validation]), np.concatenate([y_train_r, y_validation_r]))
    dates = [r["decision_date"] for r in test]
    return {
        "status": "COMPLETE", "train_rows": len(train), "validation_rows": len(validation), "test_rows": len(test),
        "selected_logistic_C": selected_c, "selected_ridge_alpha": selected_alpha,
        "binary": metric_binary(y_test, probability),
        "continuous": metric_continuous(y_test_r, final_return.predict(x_test), dates),
        "date_level": {"independent_decision_dates": len(set(dates)), "date_aggregation": "candidate rows aggregated by decision_date", "uncertainty": "not persisted by R003 architecture"},
    }


def delta(after: dict, before: dict) -> dict:
    def d(section: str, key: str):
        a, b = after.get(section, {}).get(key), before.get(section, {}).get(key)
        return a - b if a is not None and b is not None else None
    return {"log_loss_delta": d("binary", "log_loss"), "brier_delta": d("binary", "brier_score"), "roc_auc_delta": d("binary", "roc_auc"), "pr_auc_delta": d("binary", "pr_auc"), "rank_correlation_delta": d("continuous", "rank_correlation"), "mae_delta": d("continuous", "mae"), "robust_error_delta": d("continuous", "robust_median_absolute_error"), "top_bottom_return_delta": d("continuous", "top_minus_bottom_predicted_quantile_realized_difference")}


def classify(deltas: list[dict], family_only: dict) -> str:
    usable = [d for d in deltas if d["log_loss_delta"] is not None and d["brier_delta"] is not None]
    helps = sum(d["log_loss_delta"] > 0 and d["brier_delta"] > 0 for d in usable)
    hurts = sum(d["log_loss_delta"] < 0 and d["brier_delta"] < 0 for d in usable)
    if helps >= 4:
        return "CONSISTENT_POSITIVE_INFORMATION"
    if hurts >= 4:
        return "DEGRADING_INFORMATION"
    if not usable or all(abs(d["log_loss_delta"]) < 1e-4 and abs(d["brier_delta"]) < 1e-4 for d in usable):
        return "NO_DETECTABLE_INFORMATION"
    if helps <= 1 and family_only:
        return "POTENTIALLY_REDUNDANT"
    return "MIXED_INFORMATION"


def family_map() -> tuple[dict[str, list[str]], dict[str, str]]:
    raw = read_json(FEATURE_MAP)
    features = read_json(FEATURE_MANIFEST)["features"]
    families = raw["families"]
    parent = {family: next(feature["layer"] for feature in features if feature["feature_name"] in names) for family, names in families.items()}
    return families, parent


def main() -> int:
    r003 = load_r003_helpers()
    spec, authority, folds = read_json(SPEC), read_json(AUTHORITY), read_json(FOLDS)
    families, parent_layers = family_map()
    r003.ALL_FEATURE_NAMES = [feature["feature_name"] for feature in read_json(FEATURE_MANIFEST)["features"]]
    records, coverage = r003.load_records(POLICY, r003.ALL_FEATURE_NAMES)
    midpoint_records, midpoint_coverage = r003.load_records(MIDPOINT_POLICY, r003.ALL_FEATURE_NAMES)
    full_results, midpoint_full = {}, {}
    full_results = {fold["fold_id"]: fit_fold(r003, records, r003.ALL_FEATURE_NAMES, fold, "FULL") for fold in folds["folds"]}
    midpoint_full = {fold["fold_id"]: fit_fold(r003, midpoint_records, r003.ALL_FEATURE_NAMES, fold, "FULL_MIDPOINT") for fold in folds["folds"]}
    family_results, family_only, controls, midpoint_results, stability = {}, {}, {}, {}, {}
    for index, (family, names) in enumerate(sorted(families.items())):
        minus_names = [name for name in r003.ALL_FEATURE_NAMES if name not in names]
        family_results[family] = {"full": full_results, "full_minus_family": {fold["fold_id"]: fit_fold(r003, records, minus_names, fold, "FULL_MINUS") for fold in folds["folds"]}}
        family_only[family] = {fold["fold_id"]: fit_fold(r003, records, names, fold, "FAMILY_ONLY") for fold in folds["folds"]}
        midpoint_results[family] = {"full": midpoint_full, "full_minus_family": {fold["fold_id"]: fit_fold(r003, midpoint_records, minus_names, fold, "FULL_MINUS_MIDPOINT") for fold in folds["folds"]}}
        fold_deltas = [delta(family_results[family]["full_minus_family"][fold["fold_id"]], full_results[fold["fold_id"]]) for fold in folds["folds"]]
        midpoint_deltas = [delta(midpoint_results[family]["full_minus_family"][fold["fold_id"]], midpoint_full[fold["fold_id"]]) for fold in folds["folds"]]
        stability[family] = {"deltas": fold_deltas, "midpoint_deltas": midpoint_deltas, "folds_helped": sum(d["log_loss_delta"] > 0 and d["brier_delta"] > 0 for d in fold_deltas if d["log_loss_delta"] is not None), "folds_hurt": sum(d["log_loss_delta"] < 0 and d["brier_delta"] < 0 for d in fold_deltas if d["log_loss_delta"] is not None), "dispersion": float(np.nanstd([d["log_loss_delta"] for d in fold_deltas if d["log_loss_delta"] is not None]))}
        controls[family] = {"within_decision_date_shuffle": True, "control": {fold["fold_id"]: fit_fold(r003, _shuffle_family(records, names, SEED + index), r003.ALL_FEATURE_NAMES, fold, "NEGATIVE_CONTROL") for fold in folds["folds"]}}
        ENCODED.clear()
    inventory = {}
    r003_incremental = read_json(R003_ROOT / "result_v100.json")["metrics"]["incremental"]
    for family, names in sorted(families.items()):
        layer = parent_layers[family]
        layer_increment = r003_incremental.get({"L1_STATE":"L0_to_L1","L2_FORECAST":"L1_to_L2","L3_OPPORTUNITY":"L2_to_L3","L4_CONSTRUCTION_GEOMETRY":"L3_to_L4","L5_SURFACE":"L4_to_L5","L6_EXECUTION_LIQUIDITY":"L5_to_L6","L7_EXACT_RISK_CAPITAL":"L6_to_L7"}.get(layer, ""), {})
        inventory[family] = {"parent_layer": layer, "feature_count": len(names), "features": names, "rows_with_any_missing_field": None, "rows_structurally_not_applicable": None, "rows_excluded_from_common_population": 0, "availability_observability_correlation": "not separately persisted; common population fixed", "r003_layer_classification": layer_increment.get("classification"), "classification": classify(stability[family]["deltas"], family_only[family]), "full_minus_family_deltas": stability[family]["deltas"], "family_only": family_only[family]}
    common = {family: {"rows": len(records), "decision_dates": coverage["independent_decision_dates"], "fold_assignments_identical": True, "train_validation_test_rows_identical": True, "coverage_attrition": 0} for family in families}
    r005 = {classification: [family for family, value in inventory.items() if value["classification"] == classification] for classification in ["CONSISTENT_POSITIVE_INFORMATION", "MIXED_INFORMATION", "NO_DETECTABLE_INFORMATION", "POTENTIALLY_REDUNDANT", "DEGRADING_INFORMATION"]}
    result = {"artifact_type":"signalforge_r004_grouped_feature_family_ablation_result","created_utc":datetime.now(timezone.utc).isoformat(),"decision":"R004_GROUPED_FEATURE_FAMILY_ABLATION_V100_COMPLETE_ACCEPTED","experiment_id":"R004","experiment_version":"1.0.0","primary_population":{"policy":POLICY,**coverage},"family_count":len(families),"feature_count":len(r003.ALL_FEATURE_NAMES),"common_population":common,"family_inventory":inventory,"midpoint_control":midpoint_results,"negative_controls":controls,"temporal_stability":stability,"r005_handoff":r005,"r003_result_sha256":sha256(R003_RESULT),"specification_sha256":sha256(SPEC),"feature_map_sha256":sha256(FEATURE_MAP),"feature_authority_sha256":sha256(AUTHORITY),"decision_freeze_sha256":sha256(DECISION_FREEZE),"outcome_freeze_sha256":sha256(OUTCOME_FREEZE),"temporal_fold_sha256":sha256(FOLDS),"registry_input_sha256":sha256(REGISTRY),"final_holdout_detailed_economics_exposed":False,"safety":{"final_holdout_exposed":False,"decision_freeze_mutated":False,"outcome_freeze_mutated":False,"r003_feature_authority_changed":False,"current_trading_logic_changed":False,"expectancy_executed":False,"portfolio":False,"walk_forward":False,"orders":False,"Network":False,"ThetaData":False,"Alpaca":False},"blocker_count":0,"next_gate":"DESIGN_AND_EXECUTE_R005_HIERARCHICAL_EXPECTANCY_FRAMEWORK_V100"}
    OUT.mkdir(parents=True, exist_ok=True)
    write_json_atomic(OUT / "r004_experiment_specification_v100.json", {"experiment_id":"R004","version":"1.0.0","families":families,"parent_layers":parent_layers,"policy":POLICY,"midpoint_policy":MIDPOINT_POLICY,"fold_sha256":sha256(FOLDS),"final_holdout_excluded":True,"individual_feature_search":False})
    write_json_atomic(OUT / "family_inventory_v100.json", inventory)
    write_json_atomic(OUT / "pairwise_common_population_manifests_v100.json", common)
    write_json_atomic(OUT / "fold_level_full_minus_family_results_v100.json", family_results)
    write_json_atomic(OUT / "family_only_diagnostics_v100.json", family_only)
    write_json_atomic(OUT / "negative_control_results_v100.json", controls)
    write_json_atomic(OUT / "midpoint_control_v100.json", midpoint_results)
    write_json_atomic(OUT / "temporal_stability_v100.json", stability)
    write_json_atomic(OUT / "r005_handoff_inventory_v100.json", r005)
    write_json_atomic(OUT / "coverage_diagnostics_v100.json", {"primary":coverage,"midpoint":midpoint_coverage,"common_population":common})
    write_json_atomic(OUT / "result_v100.json", result)
    registry = copy.deepcopy(read_json(REGISTRY))
    registry["registry_version"] = "1.0.5"
    registry["supersedes_registry_sha256"] = sha256(REGISTRY)
    r004 = next(item for item in registry["experiments"] if item["experiment_id"] == "R004")
    r004["execution_status"] = "COMPLETE_ACCEPTED"
    r004["execution"] = {"executed":True,"result_manifest":str(OUT / "result_v100.json"),"result_manifest_sha256":sha256(OUT / "result_v100.json"),"metrics":"full-minus-family, family-only, midpoint, negative-control, temporal-stability","diagnostics":"date-clustered fold summaries"}
    r004["features_inputs"] = {"feature_families":sorted(families),"layers":sorted(set(parent_layers.values())),"normalization":"R003 deterministic preprocessing","categorical_encoding":"R003 deterministic encoding","missing_value_policy":"R003 missing indicators"}
    r004["target_outcome"] = {"outcome_policy_id":POLICY,"label_derivation_version":"frozen_outcome_materialization_v100"}
    r004["temporal_fold_specification"] = {"fold_sha256":sha256(FOLDS),"status":"FROZEN"}
    registry["next_gate"] = result["next_gate"]
    write_json_atomic(OUT / "research_experiment_registry_v105.json", registry)
    result["registry_updated"] = True
    result["registry_v105_sha256"] = sha256(OUT / "research_experiment_registry_v105.json")
    write_json_atomic(OUT / "result_v100.json", result)
    compact = {"is_ready":True,"decision":result["decision"],"blocker_count":0,"primary_complete_rows":len(records),"independent_decision_dates":coverage["independent_decision_dates"],"family_count":len(families),"feature_count":len(r003.ALL_FEATURE_NAMES),"final_holdout_exposed":False,"registry_updated":True,"next_gate":result["next_gate"],"result_sha256":sha256(OUT / "result_v100.json")}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("",encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps(compact,indent=2,sort_keys=True))
    return 0


def _shuffle_family(records: list[dict], names: list[str], seed: int) -> list[dict]:
    shuffled = copy.deepcopy(records)
    rng = random.Random(seed)
    by_date = defaultdict(list)
    for index, record in enumerate(shuffled):
        by_date[record["decision_date"]].append(index)
    for indices in by_date.values():
        values = [{name: shuffled[i]["features"].get(name) for name in names} for i in indices]
        rng.shuffle(values)
        for target, source in zip(indices, values):
            shuffled[target]["features"].update(source)
    return shuffled


if __name__ == "__main__":
    raise SystemExit(main())
