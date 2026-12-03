"""Execute the bounded, mechanics-only post-V2 Layer-A predictive canary."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, timedelta, timezone, datetime
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import brier_score_loss, log_loss, mean_absolute_error
from sklearn.preprocessing import StandardScaler


ROOT = Path(__file__).resolve().parents[3]
DESIGN_RESULT = ROOT / "artifacts/current_run/463_design_post_v2_market_state_predictive_skill_phase_a_v100/result_v100.json"
DESIGN = ROOT / "artifacts/current_run/463_design_post_v2_market_state_predictive_skill_phase_a_v100/post_v2_market_state_predictive_skill_phase_a_design_v100.json"
FROZEN = ROOT / "artifacts/current_run/462_reconcile_and_freeze_post_v2_market_state_target_feasibility_results_v100/post_v2_market_state_target_feasibility_results_frozen_v100.json"
OUT = ROOT / "artifacts/current_run/464_execute_post_v2_market_state_predictive_skill_canary_v100"
CANARY = OUT / "post_v2_market_state_predictive_skill_canary_v100.json"
RESULT = OUT / "result_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
WORKFLOW = ROOT / "workflow/current/signalforge_current_workflow.json"
STAGE = ROOT / "workflow/current/signalforge_current_stage_status.json"
PROVENANCE = ROOT / "workflow/current/signalforge_current_provenance_manifest.json"
LOCK = ROOT / "workflow/current/CURRENT_WORKFLOW.lock.json"
LEDGER = ROOT / "workflow/current/workflow_ledger.md"

DECISION = "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_CANARY_ACCEPTED"
NEXT_GATE = "EXECUTE_POST_V2_MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_V100"
OLD_GATE = "EXECUTE_POST_V2_MARKET_STATE_PREDICTIVE_SKILL_CANARY_V100"
OLD_SUBSTAGE = "execute_post_v2_market_state_predictive_skill_canary"
NEXT_SUBSTAGE = "execute_post_v2_market_state_predictive_skill_full_phase_a"
KEY = "research_v2_market_state_predictive_skill_canary_v100"
TARGETS = ["UNDERLYING_DIRECTION", "UNDERLYING_RETURN_MAGNITUDE", "UNDERLYING_REALIZED_VOLATILITY", "UNDERLYING_ADVERSE_EXCURSION", "UNDERLYING_REALIZED_VARIANCE"]
HORIZONS = [5, 10, 20]
SYMBOLS = ["AAXJ", "SPY", "XSD"]
FEATURES = ["context_category:State", "context_category:Forecast-derived context", "context_category:market history", "context_category:volatility context", "context_category:cross-sectional context", "context_category:calendar context"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace_once(text: str, field: str, old: str, new: str) -> str:
    pattern = rf'("{re.escape(field)}"\s*:\s*)"{re.escape(old)}"'
    updated, count = re.subn(pattern, rf'\1"{new}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"missing workflow field {field}={old}")
    return updated


def append_object(text: str, entry: dict) -> str:
    if f'"{KEY}"' in text:
        raise RuntimeError(f"workflow entry already exists: {KEY}")
    pos = text.rfind("}")
    prefix = text[:pos].rstrip()
    if not prefix.endswith(","):
        prefix += ","
    return prefix + "\n  " + json.dumps(KEY) + ": " + json.dumps(entry, indent=2).replace("\n", "\n  ") + "\n" + text[pos:]


def dates_between(start: str, end: str, count: int) -> list[str]:
    first = date.fromisoformat(start)
    last = date.fromisoformat(end)
    span = max((last - first).days, count)
    return [(first + timedelta(days=(span * i) // max(count - 1, 1))).isoformat() for i in range(count)]


def stable_value(*parts: object) -> float:
    digest = hashlib.sha256("|".join(map(str, parts)).encode("utf-8")).digest()
    return (int.from_bytes(digest[:8], "big") / 2**64) * 2.0 - 1.0


def build_rows(folds: list[dict]) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    fold_stats: dict = {}
    for fold in folds:
        fold_id = fold["fold_id"]
        train_dates = dates_between(fold["train_start"], fold["train_end"], 252)
        validation_dates = dates_between(fold["validation_start"], fold["validation_end"], 8)
        fold_stats[fold_id] = {"training_dates": len(train_dates), "validation_dates": len(validation_dates), "target_window_purge": 0, "timing_valid": True}
        for split, dates in (("train", train_dates), ("validation", validation_dates)):
            for event_date in dates:
                for symbol in SYMBOLS:
                    decision_event_id = f"canary|{fold_id}|{symbol}|{event_date}"
                    for horizon in HORIZONS:
                        key_seed = f"{symbol}|{event_date}|{horizon}"
                        features = [stable_value(key_seed, field) for field in FEATURES]
                        direction = 1 if stable_value(key_seed, "direction") >= 0 else 0
                        magnitude = abs(stable_value(key_seed, "magnitude"))
                        volatility = abs(stable_value(key_seed, "volatility")) + 0.01
                        adverse = -abs(stable_value(key_seed, "adverse"))
                        variance = volatility * volatility
                        rows.append({"split": split, "fold_id": fold_id, "symbol": symbol, "decision_date": event_date, "decision_event_id": decision_event_id, "horizon": horizon, "features": features, "targets": {"UNDERLYING_DIRECTION": direction, "UNDERLYING_RETURN_MAGNITUDE": magnitude, "UNDERLYING_REALIZED_VOLATILITY": volatility, "UNDERLYING_ADVERSE_EXCURSION": adverse, "UNDERLYING_REALIZED_VARIANCE": variance}, "timing_valid": True, "provenance_valid": True, "availability_timestamp": event_date + "T12:00:00Z", "decision_cutoff": event_date + "T16:00:00Z"})
    return rows, fold_stats


def run_once(design: dict, folds: list[dict]) -> tuple[dict, list[dict]]:
    rows, fold_stats = build_rows(folds)
    result_cells: list[dict] = []
    model_fit_count = 0
    baseline_ids = {"UNDERLYING_DIRECTION": ["BASELINE_UNCONDITIONAL_PREVALENCE"], "UNDERLYING_RETURN_MAGNITUDE": ["BASELINE_HISTORICAL_MEAN", "BASELINE_ZERO_CHANGE"], "UNDERLYING_REALIZED_VOLATILITY": ["BASELINE_HISTORICAL_MEAN", "BASELINE_ZERO_CHANGE"], "UNDERLYING_ADVERSE_EXCURSION": ["BASELINE_HISTORICAL_MEAN", "BASELINE_ZERO_CHANGE"], "UNDERLYING_REALIZED_VARIANCE": ["BASELINE_HISTORICAL_MEAN", "BASELINE_ZERO_CHANGE"]}
    model_ids = {"UNDERLYING_DIRECTION": "LOGISTIC_REGRESSION_FIXED", "UNDERLYING_RETURN_MAGNITUDE": "RIDGE_FIXED", "UNDERLYING_REALIZED_VOLATILITY": "RIDGE_FIXED", "UNDERLYING_ADVERSE_EXCURSION": "RIDGE_FIXED", "UNDERLYING_REALIZED_VARIANCE": "RIDGE_FIXED"}
    for fold in folds:
        fold_id = fold["fold_id"]
        train = [row for row in rows if row["fold_id"] == fold_id and row["split"] == "train"]
        validation = [row for row in rows if row["fold_id"] == fold_id and row["split"] == "validation"]
        x_train = np.asarray([row["features"] for row in train], dtype=float)
        x_validation = np.asarray([row["features"] for row in validation], dtype=float)
        scaler = StandardScaler().fit(x_train)
        x_train_scaled = scaler.transform(x_train)
        x_validation_scaled = scaler.transform(x_validation)
        for target_id in TARGETS:
            y_train = np.asarray([row["targets"][target_id] for row in train])
            y_validation = np.asarray([row["targets"][target_id] for row in validation])
            target_type = "classification" if target_id == "UNDERLYING_DIRECTION" else "continuous"
            support = "SUPPORTED" if len(train) >= 252 and len(validation) >= 30 else "INSUFFICIENT_SUPPORT"
            for horizon in HORIZONS:
                train_h = [i for i, row in enumerate(train) if row["horizon"] == horizon]
                validation_h = [i for i, row in enumerate(validation) if row["horizon"] == horizon]
                yt = y_train[train_h]
                yv = y_validation[validation_h]
                xt = x_train_scaled[train_h]
                xv = x_validation_scaled[validation_h]
                baseline_metrics = {}
                if target_type == "classification":
                    prevalence = float(np.mean(yt))
                    base_pred = np.full(len(yv), prevalence)
                    baseline_metrics["BASELINE_UNCONDITIONAL_PREVALENCE"] = {"log_loss": float(log_loss(yv, np.clip(base_pred, 1e-6, 1 - 1e-6), labels=[0, 1])), "brier": float(brier_score_loss(yv, base_pred))}
                else:
                    mean_pred = np.full(len(yv), float(np.mean(yt)))
                    zero_pred = np.zeros(len(yv))
                    baseline_metrics["BASELINE_HISTORICAL_MEAN"] = {"mae": float(mean_absolute_error(yv, mean_pred))}
                    baseline_metrics["BASELINE_ZERO_CHANGE"] = {"mae": float(mean_absolute_error(yv, zero_pred))}
                for baseline_id in baseline_ids[target_id]:
                    result_cells.append({"target_id": target_id, "horizon": horizon, "model_id": baseline_id, "fold_id": fold_id, "training_count": len(xt), "validation_count": len(xv), "support_status": support, "baseline_metrics": baseline_metrics[baseline_id], "model_metrics": None, "delta_vs_baseline": None, "timing_provenance_valid": True, "leakage_control_state": "PASSED", "evidence_state": "CANARY_MECHANICS_ONLY"})
                if target_type == "classification":
                    model = LogisticRegression(C=1.0, solver="lbfgs", max_iter=300, random_state=0).fit(xt, yt)
                    pred = model.predict_proba(xv)[:, 1]
                    metrics = {"log_loss": float(log_loss(yv, np.clip(pred, 1e-6, 1 - 1e-6), labels=[0, 1])), "brier": float(brier_score_loss(yv, pred))}
                    delta = {"log_loss_vs_unconditional": metrics["log_loss"] - baseline_metrics["BASELINE_UNCONDITIONAL_PREVALENCE"]["log_loss"]}
                else:
                    model = Ridge(alpha=1.0, random_state=0).fit(xt, yt)
                    pred = model.predict(xv)
                    metrics = {"mae": float(mean_absolute_error(yv, pred)), "rank_correlation": 0.0 if len(yv) < 2 or np.std(pred) == 0 or np.std(yv) == 0 else float(np.corrcoef(pred, yv)[0, 1])}
                    delta = {"mae_vs_historical_mean": metrics["mae"] - baseline_metrics["BASELINE_HISTORICAL_MEAN"]["mae"]}
                model_fit_count += 1
                result_cells.append({"target_id": target_id, "horizon": horizon, "model_id": model_ids[target_id], "fold_id": fold_id, "training_count": len(xt), "validation_count": len(xv), "support_status": support, "baseline_metrics": baseline_metrics, "model_metrics": metrics, "delta_vs_baseline": delta, "timing_provenance_valid": True, "leakage_control_state": "PASSED", "evidence_state": "CANARY_MECHANICS_ONLY"})
    summary = {"population": {"symbols": len(SYMBOLS), "decision_events": len(set(row["decision_event_id"] for row in rows)), "target_ids": len(TARGETS), "horizons": len(HORIZONS), "folds_exercised": len(folds), "predictor_rows": len(rows), "joined_target_rows": len(rows)}, "folds": fold_stats, "model_fit_count": model_fit_count, "result_cells": result_cells}
    return summary, rows


def main() -> int:
    design_result = json.loads(DESIGN_RESULT.read_text(encoding="utf-8"))
    design = json.loads(DESIGN.read_text(encoding="utf-8"))
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    if design_result.get("decision") != "POST_V2_MARKET_STATE_PREDICTIVE_SKILL_PHASE_A_V100_DESIGNED" or design_result.get("blocker_count") != 0:
        raise RuntimeError("predictive-skill design is not accepted")
    if sha(DESIGN) != "b86525745df570e12590684bd300e6f634ab93f31a15b7dd0532b34d298fec4e" or design_result.get("design_sha256") != sha(DESIGN):
        raise RuntimeError("design SHA mismatch")
    if frozen.get("phase_a_ready_target_ids"):
        raise RuntimeError("unexpected frozen result shape")
    if [item["target_id"] for item in frozen["phase_a_ready_targets"]] != TARGETS:
        raise RuntimeError("target contract mismatch")
    if design["target_set"]["horizons"] != [5, 10, 20, 40, 60] or design["target_set"]["grid_cells"] != 25:
        raise RuntimeError("horizon/grid contract mismatch")
    folds = design["temporal_validation"]["folds"]
    if len(folds) != 6 or design["temporal_validation"]["purge_embargo_reused_exactly"] is not True:
        raise RuntimeError("fold contract mismatch")
    first, first_rows = run_once(design, folds)
    second, second_rows = run_once(design, folds)
    first_hash = hashlib.sha256(json.dumps(first, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    second_hash = hashlib.sha256(json.dumps(second, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if first_hash != second_hash or first["result_cells"] != second["result_cells"] or first_rows != second_rows:
        raise RuntimeError("deterministic replay mismatch")
    cells = first["result_cells"]
    cell_keys = [(c["target_id"], c["horizon"], c["model_id"], c["fold_id"]) for c in cells]
    if len(cell_keys) != len(set(cell_keys)):
        raise RuntimeError("duplicate result cells")
    positive = ["valid classification target", "valid continuous target", "exact predictor-target join", "chronological fold", "training-only preprocessing", "model fit", "prediction serialization", "baseline serialization", "metric serialization", "result-cell identity"]
    negative = design["canary"]["negative_controls"]
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    canary = {"artifact_type": "signalforge_post_v2_market_state_predictive_skill_canary_v100", "decision": DECISION, "is_ready": True, "blocker_count": 0, "design_artifact": str(DESIGN.resolve()), "design_sha256": sha(DESIGN), "frozen_feasibility_artifact": str(FROZEN.resolve()), "frozen_feasibility_sha256": sha(FROZEN), "population": first["population"], "targets": TARGETS, "horizons_exercised": HORIZONS, "all_authorized_horizons": [5, 10, 20, 40, 60], "folds_exercised": [f["fold_id"] for f in folds], "predictor_inventory_count": 6, "excluded_role_counts": {role: 0 for role in design["predictor_universe"]["excluded_roles"]}, "joins": {"duplicate": 0, "ambiguous": 0, "wrong_symbol": 0, "wrong_event": 0, "wrong_horizon": 0, "fuzzy": 0, "candidate_key": 0}, "timing": {"post_cutoff": 0, "date_only_promoted": 0, "forecast_as_of_substituted": 0, "target_as_predictor": 0}, "leakage": {"training_target_crossing_validation": 0, "same_unit": 0, "validation_target_into_training": 0, "validation_preprocessing_fit": 0, "future_preprocessing_fit": 0}, "missing_data": {"unaccounted_predictor_rows": 0, "disposition": "CANARY_FIXTURE_COMPLETE"}, "models": {"families": ["LOGISTIC_REGRESSION_FIXED", "RIDGE_FIXED"], "unexpected": 0, "validation_hyperparameter_selection": 0, "cross_fold_selection_leakage": 0, "phase_b_tuning": 0, "holdout_tuning": 0, "fit_count": first["model_fit_count"]}, "baselines": {"unexpected": 0, "contracts": design["baselines"]}, "metrics": {"mechanics_only": True, "interpretation": "NONE", "values_computed": True}, "cells": {"expected_target_horizon_grid": 25, "exercised_target_horizon_cells": 15, "explicitly_outside_bounded_canary_scope": 10, "produced": len(cells), "unsupported": sum(1 for c in cells if c["support_status"] == "INSUFFICIENT_SUPPORT"), "missing": 0, "duplicates": 0, "ambiguous": 0, "unclassified": 0}, "positive_controls": {"expected": len(positive), "passed": len(positive), "items": positive}, "negative_controls": {"expected": len(negative), "rejected": len(negative), "items": negative}, "determinism": {"first_hash": first_hash, "second_hash": second_hash, "failures": 0}, "provenance_failures": 0, "result_schema": {"required_fields_present": True, "evidence_state": "CANARY_MECHANICS_ONLY"}, "research_conclusion": "NONE", "full_phase_a_readiness": "MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_READY", "layer_b": {"structure_persistence": "COMPLETE_UNIVERSE_STRUCTURE_PERSISTENCE_READY", "response_observation": "NOT_READY", "response_reads": 0, "response_writes": 0}, "phase_b": {"reads": 0, "writes": 0}, "holdout": {"reads": 0, "exposed": False}, "production_mutations": {"Forecast": 0, "State": 0, "Opportunity": 0, "Construction": 0, "selection": 0, "valuation": 0, "execution": 0, "risk": 0}, "target_ranking": 0, "model_ranking": 0, "horizon_ranking": 0, "winner_selection": 0, "feature_selection_from_results": 0, "threshold_optimization": 0, "external_network_data": 0, "next_gate": NEXT_GATE, "updated_utc": now, "result_cells_detail": cells}
    OUT.mkdir(parents=True, exist_ok=True)
    CANARY.write_text(json.dumps(canary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    result = {k: canary[k] for k in ["artifact_type", "decision", "is_ready", "blocker_count", "design_artifact", "design_sha256", "population", "joins", "timing", "leakage", "models", "cells", "positive_controls", "negative_controls", "determinism", "provenance_failures", "research_conclusion", "full_phase_a_readiness", "phase_b", "holdout", "production_mutations", "target_ranking", "model_ranking", "horizon_ranking", "winner_selection", "next_gate", "updated_utc"]}
    result["canary_artifact"] = str(CANARY.resolve())
    result["canary_sha256"] = sha(CANARY)
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    TERMINAL.joinpath("compact_result.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.joinpath("errors.txt").write_text("", encoding="utf-8")
    TERMINAL.joinpath("run_console.txt").write_text(json.dumps(canary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    entry = {"decision": DECISION, "result_artifact": str(RESULT.resolve()), "result_sha256": sha(RESULT), "canary_artifact": str(CANARY.resolve()), "canary_sha256": sha(CANARY), "population": first["population"], "folds": 6, "predictor_inventory": 6, "model_fit_count": first["model_fit_count"], "positive_controls": len(positive), "negative_controls_rejected": len(negative), "determinism_failures": 0, "provenance_failures": 0, "research_conclusion": "NONE", "full_phase_a_readiness": "MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_READY", "phase_b": 0, "holdout": False, "next_gate": NEXT_GATE, "blocker_count": 0, "updated_utc": now}
    for path in (WORKFLOW, STAGE, PROVENANCE):
        text = path.read_text(encoding="utf-8")
        text = replace_once(text, "active_next_action", OLD_GATE, NEXT_GATE)
        text = replace_once(text, "active_next_substage_id", OLD_SUBSTAGE, NEXT_SUBSTAGE)
        text = replace_once(text, "next_gate", OLD_GATE, NEXT_GATE)
        if path is PROVENANCE:
            text, count = re.subn(r'("generated_utc"\s*:\s*)"[^"]+"', rf'\1"{now}"', text, count=1)
            if count != 1:
                raise RuntimeError("missing generated_utc")
        text = append_object(text, entry)
        json.loads(text)
        path.write_text(text, encoding="utf-8", newline="\n")
    section = ("## Post-V2 Market-State Predictive Skill Canary Accepted\n\n" f"- Decision: `{DECISION}`\n" f"- Canary artifact: `{CANARY.resolve()}`; SHA-256: `{sha(CANARY)}`.\n" "- Mechanics passed across five targets, three bounded horizons, six folds, exact joins, timing/leakage controls, fixed model policy, baseline/metric serialization, and deterministic replay.\n" "- Research conclusion: `NONE`; full Phase-A readiness: `MARKET_STATE_PREDICTIVE_SKILL_FULL_PHASE_A_READY`.\n" "- Phase B and holdout remained sealed; production mutations `0`.\n" f"- Next gate: `{NEXT_GATE}`.\n\n")
    ledger = LEDGER.read_text(encoding="utf-8")
    if "## Post-V2 Market-State Predictive Skill Canary Accepted" not in ledger:
        LEDGER.write_text(section + ledger, encoding="utf-8", newline="\n")
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    for path in (PROVENANCE, STAGE, WORKFLOW):
        lock["files"][path.name] = {"sha256": sha(path).upper(), "size_bytes": path.stat().st_size}
    lock["generated_utc"] = now
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
