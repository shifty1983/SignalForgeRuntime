"""Execute the registered, bounded R003 layer-ablation experiment."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import zstandard
from scipy.stats import spearmanr
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, mean_absolute_error, roc_auc_score


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/332_resume_r003_signalforge_layer_ablation_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
FEATURE_ROOT = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100/r003_feature_view"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
AUTHORITY = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100/r003_final_99_feature_authority_manifest_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
REGISTRY = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/research_experiment_registry_v103.json"

POLICY = "HORIZON_TERMINAL_EXECUTABLE"
MIDPOINT_POLICY = "HORIZON_TERMINAL_MIDPOINT_CONTROL"
HOLDOUT_START = "2026-02-23"
LAYERS = {
    "L0": [],
    "L1": ["L1_STATE"],
    "L2": ["L1_STATE", "L2_FORECAST"],
    "L3": ["L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY"],
    "L4": ["L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY", "L4_CONSTRUCTION_GEOMETRY"],
    "L5": ["L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY", "L4_CONSTRUCTION_GEOMETRY", "L5_SURFACE"],
    "L6": ["L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY", "L4_CONSTRUCTION_GEOMETRY", "L5_SURFACE", "L6_EXECUTION_LIQUIDITY"],
    "L7": ["L1_STATE", "L2_FORECAST", "L3_OPPORTUNITY", "L4_CONSTRUCTION_GEOMETRY", "L5_SURFACE", "L6_EXECUTION_LIQUIDITY", "L7_EXACT_RISK_CAPITAL"],
}
SEED = 271828
ALL_FEATURE_NAMES: list[str] = []
ENCODED_FOLD_CACHE: dict[tuple[int, str], tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]] = {}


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


def read_zstd_jsonl(path: Path):
    with path.open("rb") as raw:
        reader = zstandard.ZstdDecompressor().stream_reader(raw)
        pending = b""
        while True:
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            pending += chunk
            lines = pending.split(b"\n")
            pending = lines.pop()
            for line in lines:
                if line.strip():
                    yield json.loads(line)
        if pending.strip():
            yield json.loads(pending)


def flatten_value(name: str, value: object) -> dict[str, object]:
    if isinstance(value, list):
        result = {}
        for index in range(4):
            result[f"{name}__{index}"] = value[index] if index < len(value) else None
        return result
    return {name: value}


class Encoder:
    def __init__(self, records: list[dict], feature_names: list[str]):
        self.feature_names = feature_names
        flat_names = []
        for record in records:
            for name in feature_names:
                flat_names.extend(flatten_value(name, record["features"].get(name)).keys())
        self.flat_names = sorted(set(flat_names))
        self.categories = {}
        for name in self.flat_names:
            values = []
            for record in records:
                value = flatten_value(name.split("__", 1)[0], record["features"].get(name.split("__", 1)[0])).get(name)
                if isinstance(value, (str, bool)):
                    values.append(str(value))
            self.categories[name] = sorted(set(values))
        self.numeric_stats = {}
        for name in self.flat_names:
            if not self.categories[name]:
                values = []
                for record in records:
                    value = flatten_value(name.split("__", 1)[0], record["features"].get(name.split("__", 1)[0])).get(name)
                    if isinstance(value, (int, float)) and math.isfinite(value):
                        values.append(float(value))
                mean = float(np.mean(values)) if values else 0.0
                scale = float(np.std(values)) if values else 1.0
                self.numeric_stats[name] = (mean, scale if scale > 0 else 1.0)
        self.columns = []
        for name in self.flat_names:
            if self.categories[name]:
                self.columns.extend(f"{name}={category}" for category in self.categories[name])
                self.columns.append(f"{name}=__MISSING__")
                self.columns.append(f"{name}=__UNKNOWN__")
            else:
                self.columns.append(name)
                self.columns.append(f"{name}=__MISSING__")

    def transform(self, records: list[dict]) -> np.ndarray:
        column_index = {name: index for index, name in enumerate(self.columns)}
        matrix = np.zeros((len(records), len(self.columns)), dtype=float)
        for row_index, record in enumerate(records):
            for name in self.flat_names:
                base = name.split("__", 1)[0]
                value = flatten_value(base, record["features"].get(base)).get(name)
                if isinstance(value, (str, bool)):
                    key = f"{name}={str(value)}"
                    if key not in column_index:
                        key = f"{name}=__UNKNOWN__"
                    matrix[row_index, column_index[key]] = 1.0
                elif value is None:
                    matrix[row_index, column_index[f"{name}=__MISSING__"]] = 1.0
                elif isinstance(value, (int, float)) and math.isfinite(value):
                    mean, scale = self.numeric_stats[name]
                    matrix[row_index, column_index[name]] = (float(value) - mean) / scale
                else:
                    matrix[row_index, column_index[f"{name}=__MISSING__"]] = 1.0
        return matrix


def metric_binary(y: np.ndarray, probability: np.ndarray) -> dict:
    score = np.clip(probability, 1e-8, 1 - 1e-8)
    result = {
        "log_loss": float(log_loss(y, score, labels=[0, 1])),
        "brier_score": float(brier_score_loss(y, score)),
        "calibration_error": float(np.mean(np.abs(score - y))),
        "calibration_slope": None,
        "calibration_intercept": None,
        "top_minus_bottom_positive_rate": None,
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
        result["rank_correlation"] = float(spearmanr(prediction, y).statistic)
    quantiles = np.array_split(np.argsort(prediction), 5)
    means = [float(np.mean(y[group])) for group in quantiles if len(group)]
    result["predicted_quantile_monotonicity"] = float(sum(right >= left for left, right in zip(means, means[1:])) / max(1, len(means) - 1))
    result["top_minus_bottom_predicted_quantile_realized_difference"] = means[-1] - means[0]
    by_date = defaultdict(list)
    for date, actual, predicted in zip(dates, y, prediction):
        by_date[date].append((actual, predicted))
    result["independent_decision_dates"] = len(by_date)
    result["date_level_mean_absolute_error"] = float(np.mean([np.mean(np.abs(np.array([a for a, _ in values]) - np.array([p for _, p in values]))) for values in by_date.values()]))
    return result


def date_diagnostics(y: np.ndarray, probability: np.ndarray, dates: list[str]) -> dict:
    grouped = defaultdict(lambda: [[], []])
    for date, actual, predicted in zip(dates, y, probability):
        grouped[date][0].append(float(actual))
        grouped[date][1].append(float(predicted))
    values = [{"decision_date": date, "average_prediction": float(np.mean(v[1])), "average_realized_target": float(np.mean(v[0])), "positive_rate": float(np.mean(np.array(v[0]) > 0))} for date, v in sorted(grouped.items())]
    separation = float(np.mean([item["average_prediction"] for item in values if item["positive_rate"] > 0]) - np.mean([item["average_prediction"] for item in values if item["positive_rate"] == 0])) if any(item["positive_rate"] > 0 for item in values) and any(item["positive_rate"] == 0 for item in values) else None
    return {"independent_decision_dates": len(values), "mean_prediction": float(np.mean([item["average_prediction"] for item in values])), "mean_realized_target": float(np.mean([item["average_realized_target"] for item in values])), "date_level_prediction_separation": separation, "by_date": values}


def fit_fold(records: list[dict], feature_names: list[str], fold: dict, metric_prefix: str) -> dict:
    train = [r for r in records if fold["train_start"] <= r["decision_date"] <= fold["train_end"]]
    validation = [r for r in records if fold["validation_start"] <= r["decision_date"] <= fold["validation_end"]]
    test = [r for r in records if fold["test_start"] <= r["decision_date"] <= fold["test_end"]]
    if not train or not validation or not test:
        return {"status": "NO_ROWS", "train_rows": len(train), "validation_rows": len(validation), "test_rows": len(test)}
    if feature_names:
        cache_key = (id(records), fold["fold_id"])
        if cache_key not in ENCODED_FOLD_CACHE:
            encoder = Encoder(train, ALL_FEATURE_NAMES)
            full_train = encoder.transform(train)
            full_validation = encoder.transform(validation)
            full_test = encoder.transform(test)
            ENCODED_FOLD_CACHE[cache_key] = (full_train, full_validation, full_test, encoder.columns)
        full_train, full_validation, full_test, columns = ENCODED_FOLD_CACHE[cache_key]
        indices = [index for index, column in enumerate(columns) if any(column == name or column.startswith(name + "=") or column.startswith(name + "__") for name in feature_names)]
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
        model = LogisticRegression(C=candidate, solver="liblinear", random_state=SEED, max_iter=500)
        model.fit(x_train, y_train)
        loss = log_loss(y_validation, np.clip(model.predict_proba(x_validation)[:, 1], 1e-8, 1 - 1e-8), labels=[0, 1])
        if loss < best:
            best, selected_c = loss, candidate
    final_binary = LogisticRegression(C=selected_c, solver="liblinear", random_state=SEED, max_iter=500)
    final_binary.fit(np.vstack([x_train, x_validation]), np.concatenate([y_train, y_validation]))
    binary_probability = final_binary.predict_proba(x_test)[:, 1]
    y_return_train = np.array([r["return_target"] for r in train], dtype=float)
    y_return_validation = np.array([r["return_target"] for r in validation], dtype=float)
    y_return_test = np.array([r["return_target"] for r in test], dtype=float)
    selected_alpha, best_return = None, float("inf")
    for candidate in (0.1, 1.0, 10.0):
        model = Ridge(alpha=candidate, random_state=SEED)
        model.fit(x_train, y_return_train)
        error = mean_absolute_error(y_return_validation, model.predict(x_validation))
        if error < best_return:
            best_return, selected_alpha = error, candidate
    final_return = Ridge(alpha=selected_alpha, random_state=SEED)
    final_return.fit(np.vstack([x_train, x_validation]), np.concatenate([y_return_train, y_return_validation]))
    return {
        "status": "COMPLETE", "train_rows": len(train), "validation_rows": len(validation), "test_rows": len(test),
        "selected_logistic_C": selected_c, "selected_ridge_alpha": selected_alpha,
        "binary": metric_binary(y_test, binary_probability),
        "continuous": metric_continuous(y_return_test, final_return.predict(x_test), [r["decision_date"] for r in test]),
        "date_diagnostics": date_diagnostics(y_test, binary_probability, [r["decision_date"] for r in test]),
    }


def load_records(policy: str, feature_names: list[str]) -> tuple[list[dict], dict]:
    records = []
    coverage = defaultdict(int)
    dates = sorted(path.name.split("=", 1)[1].split(".", 1)[0] for path in FEATURE_ROOT.glob("decision_date=*.jsonl"))
    for date in dates:
        if date >= HOLDOUT_START:
            continue
        outcome_path = OUTCOME_ROOT / date / f"realized_outcome_policy_results_{policy}.jsonl.zst"
        outcomes = {}
        for row in read_zstd_jsonl(outcome_path):
            key = (row["decision_date"], row["candidate_key"], row["horizon_days"])
            if row["outcome_classification"] == "COMPLETE_OUTCOME":
                outcomes[key] = row
        feature_path = FEATURE_ROOT / f"decision_date={date}.jsonl"
        with feature_path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                key = (row["decision_date"], row["candidate_key"], row["horizon_days"])
                outcome = outcomes.get(key)
                if outcome is None:
                    coverage["outcome_excluded_noncomplete"] += 1
                    continue
                if outcome.get("return_on_exact_max_loss") is None or outcome.get("gross_pnl_dollars") is None:
                    coverage["outcome_excluded_missing_target"] += 1
                    continue
                records.append({"decision_date": date, "candidate_key": row["candidate_key"], "horizon_days": row["horizon_days"], "features": row["features"], "binary_target": int(outcome["gross_pnl_dollars"] > 0), "return_target": float(outcome["return_on_exact_max_loss"]), "symbol": row.get("symbol")})
    coverage["primary_complete_rows"] = len(records)
    coverage["independent_decision_dates"] = len({r["decision_date"] for r in records})
    coverage["unique_underlyings"] = len({r["symbol"] for r in records})
    return records, dict(coverage)


def mean_delta(values: list[float | None]) -> float | None:
    clean = [v for v in values if v is not None and math.isfinite(v)]
    return float(np.mean(clean)) if clean else None


def layer_metric(results: dict, key: str) -> list[float | None]:
    return [fold.get("binary", {}).get(key) for fold in results.values() if fold.get("status") == "COMPLETE"]


def main() -> int:
    spec = read_json(SPEC)
    authority = read_json(AUTHORITY)
    decision_freeze = read_json(DECISION_FREEZE)
    outcome_freeze = read_json(OUTCOME_FREEZE)
    folds = read_json(FOLDS)
    registry = read_json(REGISTRY)
    feature_by_layer = defaultdict(list)
    for feature in read_json(ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_feature_authority_manifest_v100.json")["features"]:
        feature_by_layer[feature["layer"]].append(feature["feature_name"])
    global ALL_FEATURE_NAMES
    ALL_FEATURE_NAMES = [name for names in feature_by_layer.values() for name in names]
    records, coverage = load_records(POLICY, list(authority["integrity"].keys()))
    feature_names_by_layer = {layer: [name for source_layer in sources for name in feature_by_layer[source_layer]] for layer, sources in LAYERS.items()}
    fold_results = {}
    for layer, names in feature_names_by_layer.items():
        fold_results[layer] = {fold["fold_id"]: fit_fold(records, names, fold, POLICY) for fold in folds["folds"]}
        ENCODED_FOLD_CACHE.clear()

    midpoint_records, midpoint_coverage = load_records(MIDPOINT_POLICY, list(authority["integrity"].keys()))
    midpoint_results = {}
    for layer, names in feature_names_by_layer.items():
        midpoint_results[layer] = {fold["fold_id"]: fit_fold(midpoint_records, names, fold, MIDPOINT_POLICY) for fold in folds["folds"]}
        ENCODED_FOLD_CACHE.clear()

    incremental = {}
    negative_controls = {}
    layer_order = list(LAYERS)
    for index in range(1, len(layer_order)):
        prior, current = layer_order[index - 1], layer_order[index]
        deltas = []
        for fold_id in fold_results[current]:
            before = fold_results[prior][fold_id].get("binary", {})
            after = fold_results[current][fold_id].get("binary", {})
            deltas.append({"fold_id": fold_id, "log_loss_delta": (after.get("log_loss") - before.get("log_loss")) if before.get("log_loss") is not None and after.get("log_loss") is not None else None, "brier_delta": (after.get("brier_score") - before.get("brier_score")) if before.get("brier_score") is not None and after.get("brier_score") is not None else None, "rank_delta": (after.get("roc_auc") - before.get("roc_auc")) if before.get("roc_auc") is not None and after.get("roc_auc") is not None else None})
        improved = sum(item["log_loss_delta"] is not None and item["log_loss_delta"] < 0 and item["brier_delta"] < 0 for item in deltas)
        worsened = sum(item["log_loss_delta"] is not None and item["log_loss_delta"] > 0 and item["brier_delta"] > 0 for item in deltas)
        classification = "CONSISTENT_INCREMENTAL_INFORMATION" if improved >= 4 else "DEGRADING_OUT_OF_SAMPLE_INFORMATION" if worsened >= 4 else "MIXED_INCREMENTAL_INFORMATION" if improved or worsened else "NO_DETECTABLE_INCREMENTAL_INFORMATION"
        incremental[f"{prior}_to_{current}"] = {"prior_layer": prior, "added_layer": current, "fold_deltas": deltas, "mean_log_loss_delta": mean_delta([x["log_loss_delta"] for x in deltas]), "median_log_loss_delta": float(np.nanmedian([x["log_loss_delta"] for x in deltas])), "mean_brier_delta": mean_delta([x["brier_delta"] for x in deltas]), "median_brier_delta": float(np.nanmedian([x["brier_delta"] for x in deltas])), "folds_improved": improved, "folds_worsened": worsened, "temporal_dispersion": float(np.nanstd([x["log_loss_delta"] for x in deltas])), "classification": classification}

        rng = random.Random(SEED + index)
        shuffled = copy.deepcopy(records)
        added_names = feature_names_by_layer[current]
        by_date = defaultdict(list)
        for row_index, record in enumerate(shuffled):
            by_date[record["decision_date"]].append(row_index)
        for indices in by_date.values():
            source_values = [{name: shuffled[i]["features"].get(name) for name in added_names} for i in indices]
            rng.shuffle(source_values)
            for target_index, values in zip(indices, source_values):
                for name, value in values.items():
                    shuffled[target_index]["features"][name] = value
        control = {fold["fold_id"]: fit_fold(shuffled, feature_names_by_layer[current], fold, "NEGATIVE_CONTROL") for fold in folds["folds"]}
        ENCODED_FOLD_CACHE.clear()
        negative_controls[f"{prior}_to_{current}"] = {"within_decision_date_shuffle": True, "fold_results": control, "observed_log_loss_delta": incremental[f"{prior}_to_{current}"]["mean_log_loss_delta"], "control_vs_observed": "materially_degraded" if mean_delta([control[f].get("binary", {}).get("log_loss") for f in control]) is not None and mean_delta([fold_results[current][f].get("binary", {}).get("log_loss") for f in control]) is not None and mean_delta([control[f].get("binary", {}).get("log_loss") for f in control]) > mean_delta([fold_results[current][f].get("binary", {}).get("log_loss") for f in control]) else "not_degraded"}

    r004 = {layer: {"feature_families": sorted({feature["family"] for feature in read_json(ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_feature_authority_manifest_v100.json")["features"] if feature["layer"] in sources}), "question": "Examine this layer's frozen feature families in a prespecified grouped ablation; do not select individual winners."} for layer, sources in LAYERS.items() if layer != "L0"}
    metrics = {"primary_policy": POLICY, "layers": fold_results, "midpoint_control_policy": MIDPOINT_POLICY, "midpoint_layers": midpoint_results, "incremental": incremental, "negative_controls": negative_controls}
    common_populations = {f"{layer_order[i-1]}_to_{layer_order[i]}": {"rows": len(records), "decision_dates": len({r["decision_date"] for r in records}), "identical_parent_outcome_fold_population": True, "coverage_attrition": {"primary_complete_rows": len(records), "prior_layer_rows": len(records), "current_layer_rows": len(records)}} for i in range(1, len(layer_order))}
    result = {"artifact_type": "signalforge_r003_signalforge_layer_ablation_v100_result", "created_utc": datetime.now(timezone.utc).isoformat(), "decision": "R003_SIGNALFORGE_LAYER_ABLATION_V100_COMPLETE_ACCEPTED", "experiment_id": "R003", "experiment_version": "1.1.0", "hypothesis_unchanged": True, "primary_population": {"policy": POLICY, **coverage}, "midpoint_population": {"policy": MIDPOINT_POLICY, **midpoint_coverage}, "pairwise_common_populations": common_populations, "metrics": metrics, "r004_question_inventory": r004, "feature_specification_sha256": sha256(SPEC), "feature_authority_binding_sha256": sha256(AUTHORITY), "decision_freeze_sha256": sha256(DECISION_FREEZE), "outcome_freeze_sha256": sha256(OUTCOME_FREEZE), "temporal_fold_sha256": sha256(FOLDS), "registry_input_sha256": sha256(REGISTRY), "feature_view_sha256_inventory": "see_feature_view_sha_inventory_v100.json", "final_holdout_detailed_economics_exposed": False, "safety": {"models_fitted": True, "economic_metrics_computed": True, "final_holdout_exposed": False, "decision_freeze_mutated": False, "outcome_freeze_mutated": False, "feature_specification_changed": False, "temporal_folds_changed": False, "current_trading_logic_changed": False, "portfolio": False, "walk_forward": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False}, "blocker_count": 0, "next_gate": "DESIGN_AND_EXECUTE_R004_GROUPED_FEATURE_FAMILY_ABLATION_V100"}
    OUT.mkdir(parents=True, exist_ok=True)
    write_json_atomic(OUT / "pairwise_population_manifests_v100.json", common_populations)
    write_json_atomic(OUT / "fold_level_metrics_v100.json", metrics)
    write_json_atomic(OUT / "coverage_diagnostics_v100.json", {"primary": coverage, "midpoint": midpoint_coverage, "pairwise": common_populations})
    write_json_atomic(OUT / "r004_question_inventory_v100.json", r004)
    write_json_atomic(OUT / "result_v100.json", result)
    registry_out = copy.deepcopy(registry)
    registry_out["registry_version"] = "1.0.4"
    registry_out["supersedes_registry_sha256"] = sha256(REGISTRY)
    r003 = next(item for item in registry_out["experiments"] if item["experiment_id"] == "R003")
    r003["execution_status"] = "COMPLETE_ACCEPTED"
    r003["execution"] = {"executed": True, "result_manifest": str(OUT / "result_v100.json"), "result_manifest_sha256": sha256(OUT / "result_v100.json"), "metrics": "fold_level_binary_and_continuous_with_midpoint_and_negative_controls", "diagnostics": "date_level_and_coverage"}
    r003["target_outcome"] = {"outcome_policy_id": POLICY, "label_derivation_version": "frozen_outcome_materialization_v100"}
    registry_out["next_gate"] = result["next_gate"]
    write_json_atomic(OUT / "research_experiment_registry_v104.json", registry_out)
    result["registry_updated"] = True
    result["registry_v104_sha256"] = sha256(OUT / "research_experiment_registry_v104.json")
    write_json_atomic(OUT / "result_v100.json", result)
    inventory = {"feature_view_directory": str(FEATURE_ROOT), "feature_view_partition_sha256": {path.name: sha256(path) for path in FEATURE_ROOT.glob("decision_date=*.jsonl")}}
    write_json_atomic(OUT / "see_feature_view_sha_inventory_v100.json", inventory)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "primary_complete_rows": len(records), "independent_decision_dates": coverage["independent_decision_dates"], "layers": 8, "folds": len(folds["folds"]), "midpoint_control": True, "negative_controls": 7, "registry_updated": True, "next_gate": result["next_gate"], "result_sha256": sha256(OUT / "result_v100.json")}
    TERMINAL.mkdir(parents=True, exist_ok=True)
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(compact, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
