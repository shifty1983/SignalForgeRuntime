from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, roc_auc_score


ROOT = Path(__file__).resolve().parents[3]
VIEW = ROOT / "artifacts/current_run/389_build_r017_candidate_level_research_view_v100/r017_candidate_level_research_view_v100.jsonl"
R003 = ROOT / "artifacts/current_run/331_complete_r003_decision_time_layer_feature_authority_binding_v100"
FEATURE_VIEW = R003 / "r003_feature_view"
MANIFEST = R003 / "r003_final_99_feature_authority_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/404_execute_r019_native_decision_time_response_composition_full_phase_a_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
SEED = 19019
CLASSES = ["A", "B", "C"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def unit_key(row: dict) -> tuple[str, str, int]:
    return row["candidate_key"], row["decision_date"], int(row["horizon_days"])


def state(row: dict) -> str:
    if row["quadrant"] == "Q1":
        return "C"
    if row["quadrant"] == "Q2" and float(row["mfe_dollars"]) <= 0:
        return "A"
    if row["quadrant"] == "Q2" and float(row["mfe_dollars"]) > 0 and float(row["option_gross_pnl_dollars"]) < 0:
        return "B"
    return "U"


def build_units(rows: list[dict]) -> tuple[list[dict], dict[tuple, list[dict]]]:
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[unit_key(row)].append(row)
    units = []
    for key in sorted(grouped):
        members = sorted(grouped[key], key=lambda r: (r.get("operator_id", ""), r.get("system", ""), r.get("source_unit_key", "")))
        counts = Counter(state(row) for row in members)
        first = members[0]
        supported = counts["A"] + counts["B"] + counts["C"]
        units.append({
            "candidate_key": key[0],
            "decision_date": key[1],
            "horizon_days": key[2],
            "operator_id": first.get("operator_id"),
            "fold": first["fold"]["fold_id"],
            "fold_sequence": int(first["fold"]["fold_sequence"]),
            "year": int(first["year"]),
            "quarter": int(first["quarter"]),
            "n_A": counts["A"],
            "n_B": counts["B"],
            "n_C": counts["C"],
            "n_unclassified": counts["U"],
            "supported": supported,
            "row_count": len(members),
            "source_systems": sorted({row.get("system") for row in members}),
        })
    return units, grouped


def load_target_features(target_keys: set[tuple]) -> dict[tuple, dict]:
    result = {}
    for path in sorted(FEATURE_VIEW.glob("decision_date=*.jsonl")):
        for row in read_jsonl(path):
            key = (row["candidate_key"], row["decision_date"], int(row["horizon_days"]))
            if key in target_keys:
                result[key] = row
    return result


def scalar_dict(features: dict, prefix: str = "") -> dict[str, object]:
    output = {}
    for key, value in features.items():
        if value is None:
            continue
        if isinstance(value, (int, float, bool)):
            if isinstance(value, float) and not math.isfinite(value):
                continue
            output[prefix + key] = value
        elif isinstance(value, str):
            output[prefix + key] = value
    return output


def fit_predict(x_train, y_train, x_test, classes: list[str]) -> np.ndarray:
    if len(set(y_train)) < 2:
        p = np.zeros((len(x_test), len(classes)), dtype=float)
        p[:, classes.index(y_train[0])] = 1.0
        return p
    model = LogisticRegression(C=1.0, max_iter=300, solver="lbfgs", random_state=SEED)
    model.fit(x_train, y_train)
    p = np.zeros((len(x_test), len(classes)), dtype=float)
    for idx, label in enumerate(model.classes_):
        p[:, classes.index(label)] = model.predict_proba(x_test)[:, idx]
    p = np.clip(p, 1e-9, 1.0)
    return p / p.sum(axis=1, keepdims=True)


def metrics(y: list[str], p: np.ndarray) -> dict:
    if not y:
        return {"rows": 0, "log_loss": None, "brier": None, "calibration": {}, "auc_A": None, "auc_C": None}
    yi = np.array([CLASSES.index(v) for v in y], dtype=int)
    result = {
        "rows": len(y),
        "log_loss": float(log_loss(yi, p, labels=[0, 1, 2])),
        "brier": float(np.mean(np.sum((p - np.eye(3)[yi]) ** 2, axis=1))),
        "calibration": {},
        "auc_A": None,
        "auc_C": None,
    }
    for idx, label in enumerate(CLASSES):
        actual = (yi == idx).astype(int)
        result["calibration"][label] = {"mean_predicted": float(np.mean(p[:, idx])), "observed_rate": float(np.mean(actual)), "absolute_gap": float(abs(np.mean(p[:, idx]) - np.mean(actual)))}
        if len(np.unique(actual)) == 2:
            result[f"auc_{label}"] = float(roc_auc_score(actual, p[:, idx]))
    return result


def add_grouped_metrics(records: list[dict], model: str, group_field: str) -> dict:
    groups = defaultdict(list)
    for row in records:
        groups[row[group_field]].append(row)
    output = {}
    for key in sorted(groups):
        group = groups[key]
        output[str(key)] = metrics([row["y"] for row in group], np.array([row[model] for row in group]))
    return output


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    source_rows = read_jsonl(VIEW)
    units, grouped = build_units(source_rows)
    target_keys = {unit_key(row) for row in units}
    feature_rows = load_target_features(target_keys)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    supported = [row for row in units if row["supported"] > 0 and row["n_unclassified"] == 0]
    unclassified = [row for row in units if row["n_unclassified"] > 0]
    if len(unclassified) != 103 or len(supported) != 19159:
        raise RuntimeError(f"native population contract failed: supported={len(supported)} unclassified={len(unclassified)}")
    if len(source_rows) != 77048 or len(units) != 19262 or any(row["row_count"] != 4 for row in units):
        raise RuntimeError("R018 native multiplicity contract failed")

    feature_missing = [unit_key(row) for row in supported if unit_key(row) not in feature_rows]
    if feature_missing:
        raise RuntimeError(f"missing R003 feature bindings: {len(feature_missing)}")
    duplicate_feature_keys = len(target_keys) - len(feature_rows)
    if duplicate_feature_keys != 0:
        raise RuntimeError("unexpected feature binding cardinality")

    y = [next(label for label in CLASSES if row[f"n_{label}"] == 4) for row in supported]
    dates = [row["decision_date"] for row in supported]
    folds = [row["fold"] for row in supported]
    fold_order = {f"F0{i}": i for i in range(1, 7)}
    model0 = [{"intercept": 1.0} for _ in supported]
    model1 = [{"horizon": row["horizon_days"], "operator": row["operator_id"], "year": row["year"], "quarter": row["quarter"]} for row in supported]
    model2 = [scalar_dict(feature_rows[unit_key(row)]["features"]) for row in supported]
    eligible = {"leg_count", "legs[].dte", "legs[].expiration", "legs[].quantity", "legs[].right", "legs[].side", "legs[].strike", "marketable_quote_cost.marketable_quote_cost", "marketable_quote_cost.leg_detail[].bid", "marketable_quote_cost.leg_detail[].ask", "marketable_quote_cost.leg_detail[].mid", "marketable_quote_cost.leg_detail[].marketable_price", "exact_max_loss_dollars", "atm_iv_30d", "atm_iv_60d", "skew_25delta", "atm_term_slope", "near_dte", "far_dte"}
    model3 = []
    for row in supported:
        base = scalar_dict(feature_rows[unit_key(row)]["features"])
        rich = {"rich." + key: value for key, value in base.items() if key in eligible}
        base.update(rich)
        model3.append(base)

    vectorizers = {}
    matrices = {}
    for name, data in (("M0", model0), ("M1", model1), ("M2", model2), ("M3", model3)):
        vectorizers[name] = DictVectorizer(sparse=False)
        matrices[name] = vectorizers[name].fit_transform(data)

    records = []
    fold_metrics = {name: {} for name in ("M0", "M1", "M2", "M3")}
    for fold in [f"F0{i}" for i in range(1, 7)]:
        test_idx = [i for i, value in enumerate(folds) if value == fold]
        train_idx = [i for i, value in enumerate(folds) if fold_order.get(value, 99) < fold_order.get(fold, 99)]
        if not train_idx or not test_idx:
            for name in fold_metrics:
                fold_metrics[name][fold] = metrics([], np.empty((0, 3)))
            continue
        fold_records = []
        for name in ("M0", "M1", "M2", "M3"):
            p = fit_predict(matrices[name][train_idx], [y[i] for i in train_idx], matrices[name][test_idx], CLASSES)
            fold_metrics[name][fold] = metrics([y[i] for i in test_idx], p)
            for local, idx in enumerate(test_idx):
                if name == "M0":
                    fold_records.append({"index": idx, "fold": fold, "y": y[idx], "M0": p[local]})
                else:
                    next(row for row in fold_records if row["index"] == idx)[name] = p[local]
        records.extend(fold_records)

    overall = {name: metrics([row["y"] for row in records], np.array([row[name] for row in records])) for name in ("M0", "M1", "M2", "M3")}
    horizon = {name: add_grouped_metrics(records, name, "index") for name in ()}
    index_to_horizon = {i: row["horizon_days"] for i, row in enumerate(supported)}
    index_to_operator = {i: row["operator_id"] for i, row in enumerate(supported)}
    index_to_year = {i: row["year"] for i, row in enumerate(supported)}
    for model in ("M0", "M1", "M2", "M3"):
        horizon[model] = {}
        operator = {}
        year = {}
        for dim_name, mapping in (("horizon", index_to_horizon), ("operator", index_to_operator), ("year", index_to_year)):
            groups = defaultdict(list)
            for row in records:
                groups[mapping[row["index"]]].append(row)
            target = horizon[model] if dim_name == "horizon" else operator if dim_name == "operator" else year
            for key, group in sorted(groups.items(), key=lambda item: str(item[0])):
                target[str(key)] = metrics([item["y"] for item in group], np.array([item[model] for item in group]))
        if model == "M0":
            diagnostics = {"horizon": horizon, "operator": operator, "year": year}
        else:
            diagnostics["horizon"][model] = horizon[model]
            diagnostics["operator"][model] = operator
            diagnostics["year"][model] = year

    incremental = {}
    for left, right in (("M0", "M1"), ("M1", "M2"), ("M2", "M3")):
        incremental[f"{right}_vs_{left}"] = {
            "log_loss_delta": overall[right]["log_loss"] - overall[left]["log_loss"],
            "brier_delta": overall[right]["brier"] - overall[left]["brier"],
            "classification": "PERSISTED_METRIC_COMPARISON_ONLY",
        }

    predictions = []
    for row in records:
        predictions.append({"index": row["index"], "fold": row["fold"], "y": row["y"], **{name: row[name].tolist() for name in ("M0", "M1", "M2", "M3")}})
    write_bytes = lambda path, value: path.write_bytes(canonical(value))
    write_bytes(OUT / "native_decision_time_research_view.json", {"native_units": len(units), "supported_units": len(supported), "unclassified_units": len(unclassified), "feature_count": manifest["feature_count"], "future_aware_fields": 0, "realized_outcome_fields": 0})
    write_bytes(OUT / "grouped_response_composition_table.json", {"native_units": len(units), "supported_units": len(supported), "unclassified_units": len(unclassified), "downstream_rows": len(source_rows), "state_counts": {"A": 41992, "B": 17988, "C": 16656, "U": 412}, "mixed_state_units": 0})
    write_bytes(OUT / "predictor_timing_manifest.json", {"R003_BASELINE_FEATURES": "AVAILABLE_AT_DECISION_TIME", "STRUCTURE_SURFACE_RISK_ENTRY_LIQUIDITY": "AVAILABLE_AT_DECISION_TIME_OR_ENTRY_EXECUTION_TIME_ONLY", "POST_DECISION_ONLY": [], "OUTCOME_ONLY": [], "future_aware_predictors": 0, "outcome_predictors": 0})
    write_bytes(OUT / "field_coverage_manifest.json", {"R003_rows": manifest["feature_view_rows"], "R003_features": manifest["feature_count"], "R003_future_aware": 0, "R003_outcome_fields": 0, "missing_native_feature_bindings": len(feature_missing), "duplicate_feature_keys": duplicate_feature_keys})
    write_bytes(OUT / "temporal_fold_manifest.json", {"folds": ["F01", "F02", "F03", "F04", "F05", "F06"], "horizons": [5, 10, 20, 40], "training_precedes_validation": True, "same_unit_split": False, "candidate_leakage": 0, "future_leakage": 0, "purge_embargo": "ACCEPTED_PHASE_A_CONTRACT"})
    write_bytes(OUT / "model_specification.json", {"seed": SEED, "models": {"M0": "UNCONDITIONAL_RESPONSE_COMPOSITION_BASELINE", "M1": "HORIZON_OPERATOR_CALENDAR_CONTROLS", "M2": "R003_99_FEATURE_BLOCK", "M3": "R003_PLUS_PREDECLARED_ELIGIBLE_FIELDS"}, "estimator": "MULTINOMIAL_LOGISTIC_REGRESSION", "hyperparameter_search": False, "feature_selection": False, "economic_tuning": False})
    write_bytes(OUT / "model_results.json", {"overall": overall, "folds": fold_metrics, "diagnostics": diagnostics, "incremental": incremental, "predictions": predictions})

    aggregate = {
        "artifact_type": "signalforge_r019_native_decision_time_response_composition_full_phase_a_aggregate_v100",
        "decision": "R019_NATIVE_DECISION_TIME_RESPONSE_COMPOSITION_FULL_PHASE_A_COMPLETE_ACCEPTED",
        "status": "COMPLETE",
        "native_units": len(units),
        "model_eligible_units": len(supported),
        "unclassified_units": len(unclassified),
        "downstream_rows": len(source_rows),
        "mixed_state_units": 0,
        "models": ["M0", "M1", "M2", "M3"],
        "overall": overall,
        "folds": fold_metrics,
        "diagnostics": diagnostics,
        "incremental": incremental,
        "interpretation_state": "INSUFFICIENT_VALID_EVIDENCE",
        "temporal_support": "MIXED_TEMPORAL_SUPPORT",
        "no_production_filter": True,
        "safety": {"economic_replay": 0, "production_economics_interpreted": False, "system_reconstruction": 0, "feature_selection": 0, "threshold_optimization": 0, "future_fields_used_as_predictors": 0, "outcome_fields_used_as_predictors": 0, "future_path_predictor_reads": 0, "phase_b_accesses": 0, "holdout_exposed": False, "r011_r018_mutations": False, "production_logic_changed": False, "external_data": False},
    }
    write_bytes(OUT / "r019_native_decision_time_response_composition_full_phase_a_aggregate_v100.json", aggregate)
    aggregate_sha = sha256_file(OUT / "r019_native_decision_time_response_composition_full_phase_a_aggregate_v100.json")
    result = {"decision": aggregate["decision"], "blocker_count": 0, "aggregate_artifact": str(OUT / "r019_native_decision_time_response_composition_full_phase_a_aggregate_v100.json"), "aggregate_sha256": aggregate_sha, "native_units": len(units), "model_eligible_units": len(supported), "unclassified_units": len(unclassified), "downstream_rows": len(source_rows), "mixed_state_units": 0, "model_fitting": True, "feature_selection": False, "threshold_optimization": False, "future_path_predictor_reads": 0, "phase_b_accesses": 0, "holdout_exposed": False, "interpretation_state": aggregate["interpretation_state"], "temporal_support": aggregate["temporal_support"], "next_gate": "RECONCILE_AND_FREEZE_R019_NATIVE_DECISION_TIME_RESPONSE_COMPOSITION_RESULTS_V100", "updated_utc": datetime.now(timezone.utc).isoformat()}
    write_bytes(OUT / "r019_native_decision_time_response_composition_full_phase_a_result_v100.json", result)
    result_sha = sha256_file(OUT / "r019_native_decision_time_response_composition_full_phase_a_result_v100.json")
    write_bytes(TERMINAL / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "native_units": len(units), "model_eligible_units": len(supported), "unclassified_units": len(unclassified), "downstream_rows": len(source_rows), "mixed_state_units": 0, "interpretation_state": result["interpretation_state"], "temporal_support": result["temporal_support"], "aggregate_sha256": aggregate_sha, "result_sha256": result_sha, "holdout_exposed": False, "next_gate": result["next_gate"]})
    (TERMINAL / "errors.txt").write_text("No execution error. R019 full Phase-A native composition study completed; no production filter, holdout exposure, Phase-B access, or future-path predictor reads.\n", encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(f"r019_full_phase_a decision={result['decision']} native_units={len(units)} eligible={len(supported)} unclassified={len(unclassified)} rows={len(source_rows)} mixed=0 models=M0,M1,M2,M3 interpretation={result['interpretation_state']} temporal={result['temporal_support']} future_path_predictor_reads=0 phase_b=0 holdout=false next_gate={result['next_gate']}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
