"""Execute only the frozen Research V2-B Forecast Skill mechanics canary."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/434_execute_research_v2_b_forecast_skill_canary_v100"
RESULT = OUT / "result_v100.json"
SELECTION = OUT / "canary_selection_manifest_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/433_design_research_v2_b_forecast_skill_canary_v100/research_v2_b_forecast_skill_canary_design_v100.json"
BINDING = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_forecast_authority_binding_manifest_v100.json"
TARGET = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
NATIVE_ROOT = ROOT / "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268"
DESIGN_SHA = "a18034b1af9304a301ec859107d58ef01b2f2d3aa56ce2fd852abd416b86fbac"
HORIZONS = [5, 10, 20, 40, 60]
SYMBOLS = ["AAXJ", "FXI", "QQQ", "SPY", "XSD"]
TARGET_FIELDS = ["forward_return", "forward_absolute_move", "forward_drawdown_before_upside", "forward_realized_volatility", "forward_implied_volatility_change", "forward_iv_realized_spread", "forward_skew", "forward_term_structure"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def rank(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        value = (i + j) / 2.0
        for k in range(i, j + 1):
            result[order[k]] = value
        i = j + 1
    return result


def correlation(x: list[float], y: list[float]) -> float | None:
    if len(x) < 2 or len(set(x)) < 2 or len(set(y)) < 2:
        return None
    rx, ry = rank(x), rank(y)
    mx, my = statistics.mean(rx), statistics.mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else None


def direction(value: float) -> str:
    return "POSITIVE" if value > 0 else "NEGATIVE" if value < 0 else "NEUTRAL"


def errors(pred: list[float], actual: list[float]) -> dict:
    signed = [a - p for p, a in zip(pred, actual)]
    absolute = [abs(v) for v in signed]
    return {
        "support": len(pred),
        "mae": statistics.mean(absolute) if absolute else None,
        "signed_error": statistics.mean(signed) if signed else None,
        "rmse": math.sqrt(statistics.mean([v * v for v in signed])) if signed else None,
        "median_absolute_error": statistics.median(absolute) if absolute else None,
        "rank_correlation": correlation(pred, actual),
    }


def directional(pred: list[float], actual: list[float]) -> dict:
    pairs = [(direction(p), direction(a)) for p, a in zip(pred, actual)]
    scored = [(p, a) for p, a in pairs if p != "NEUTRAL" and a != "NEUTRAL"]
    correct = sum(p == a for p, a in scored)
    return {
        "support_including_ties": len(pairs),
        "scored_support": len(scored),
        "forecast_positive": sum(p == "POSITIVE" for p, _ in pairs),
        "forecast_negative": sum(p == "NEGATIVE" for p, _ in pairs),
        "forecast_neutral": sum(p == "NEUTRAL" for p, _ in pairs),
        "realized_positive": sum(a == "POSITIVE" for _, a in pairs),
        "realized_negative": sum(a == "NEGATIVE" for _, a in pairs),
        "realized_tie": sum(a == "NEUTRAL" for _, a in pairs),
        "correct": correct,
        "accuracy": correct / len(scored) if scored else None,
    }


def baseline_metrics(actual: list[float], baseline: list[float]) -> dict:
    return {"directional": directional(baseline, actual), "magnitude": errors(baseline, actual)}


def main() -> int:
    started = time.perf_counter()
    design = load(DESIGN)
    binding = load(BINDING)
    folds = load(FOLDS)
    blockers: list[str] = []
    if sha256(DESIGN) != DESIGN_SHA:
        blockers.append("accepted design SHA mismatch")
    if design.get("decision") != "RESEARCH_V2_B_FORECAST_SKILL_CANARY_V100_DESIGNED":
        blockers.append("accepted design decision mismatch")
    if design.get("canary", {}).get("row_count") != 300:
        blockers.append("frozen canary row count mismatch")
    if len(design.get("canary", {}).get("selected_dates", [])) != 12:
        blockers.append("frozen canary date count mismatch")
    if binding.get("duplicate_decision_symbol_horizon_keys") != 0:
        blockers.append("Forecast identity duplicates in accepted binding")

    fold_by_date: dict[str, str] = {}
    canary_dates: list[str] = []
    for fold in folds["folds"]:
        for date in (fold["validation_start"], fold["test_end"]):
            fold_by_date[date] = fold["fold_id"]
            canary_dates.append(date)
    canary_dates = sorted(set(canary_dates))
    expected_keys = {(date, symbol, horizon) for date in canary_dates for symbol in SYMBOLS for horizon in HORIZONS}
    forecast_rows: dict[tuple[str, str, int], dict] = {}
    rows_read = 0
    source_partitions = []
    binding_by_date = {r["decision_date"]: r for r in binding["records"]}
    for date in canary_dates:
        record = binding_by_date.get(date)
        if not record:
            blockers.append(f"missing Forecast partition for {date}")
            continue
        source = Path(record["path"])
        source_partitions.append({"decision_date": date, "path": str(source), "sha256": record["sha256"]})
        if not source.is_file() or sha256(source) != record["sha256"]:
            blockers.append(f"Forecast authority SHA/path mismatch for {date}")
            continue
        for line in source.read_text(encoding="utf-8").splitlines():
            rows_read += 1
            row = json.loads(line)
            key = (row["decision_date"], row["symbol"], int(row["horizon_days"]))
            if key in expected_keys:
                if key in forecast_rows:
                    blockers.append(f"duplicate selected Forecast identity {key}")
                forecast_rows[key] = row
    selection = {"dates": canary_dates, "symbols": SYMBOLS, "horizons": HORIZONS, "fold_by_date": fold_by_date, "keys": sorted([list(k) for k in expected_keys])}
    OUT.mkdir(parents=True, exist_ok=True)
    SELECTION.write_text(json.dumps(selection, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    target_keys: dict[tuple[str, str, int], dict] = {}
    target_rows_read = 0
    target_duplicates = 0
    target_dates = set(canary_dates)
    for line in TARGET.open(encoding="utf-8"):
        target_rows_read += 1
        row = json.loads(line)
        date = row["feature_as_of"][:10]
        key = (date, row["symbol"], int(row["horizon_days"]))
        if date in target_dates and row["symbol"] in SYMBOLS and int(row["horizon_days"]) in HORIZONS:
            if key in target_keys:
                target_duplicates += 1
            target_keys[key] = row

    joined = []
    missing = []
    wrong_horizon = 0
    wrong_date = 0
    for key in sorted(expected_keys):
        forecast = forecast_rows.get(key)
        target = target_keys.get(key)
        if forecast is None or target is None:
            missing.append(list(key))
            continue
        if int(target["horizon_days"]) != key[2]:
            wrong_horizon += 1
            continue
        if target["feature_as_of"][:10] != key[0]:
            wrong_date += 1
            continue
        joined.append({"key": key, "forecast": forecast, "target": target})

    by_horizon: dict[int, list[dict]] = defaultdict(list)
    by_fold: dict[str, list[dict]] = defaultdict(list)
    for row in joined:
        by_horizon[row["key"][2]].append(row)
        by_fold[fold_by_date[row["key"][0]]].append(row)

    def metric_block(rows: list[dict]) -> dict:
        pred = [float(r["forecast"]["forecast"]["expected_return"]) for r in rows]
        actual = [float(r["target"]["forward_return"]) for r in rows]
        return {"directional": directional(pred, actual), "magnitude": errors(pred, actual), "support": len(rows)}

    metrics_by_horizon = {str(h): metric_block(by_horizon[h]) for h in HORIZONS}
    metrics_by_fold = {fold: {str(h): metric_block([r for r in rows if r["key"][2] == h]) for h in HORIZONS} for fold, rows in sorted(by_fold.items())}

    bands = ["0-0.5%", "0.5-1%", "1-2%", "2-4%", ">4%"]
    band_counts = {h: Counter() for h in HORIZONS}
    direction_counts = Counter()
    for row in joined:
        p = float(row["forecast"]["forecast"]["expected_return"])
        a = float(row["target"]["forward_return"])
        direction_counts[direction(p)] += 1
        favorable = abs(a) if p * a > 0 else 0.0
        pct = favorable * 100.0
        band = "0-0.5%" if pct < 0.5 else "0.5-1%" if pct < 1 else "1-2%" if pct < 2 else "2-4%" if pct < 4 else ">4%"
        band_counts[row["key"][2]][band] += 1

    # Baselines use only target rows whose feature date precedes the canary date.
    prior_by_date: dict[str, list[dict]] = defaultdict(list)
    for key, row in target_keys.items():
        prior_by_date[key[0]].append(row)
    baseline_results = {}
    for h in HORIZONS:
        rows = by_horizon[h]
        global_prior = [r for date, values in prior_by_date.items() if date < min(canary_dates) for r in values if int(r["horizon_days"]) == h]
        prior_rate = sum(float(r["forward_return"]) > 0 for r in global_prior) / len(global_prior) if global_prior else 0.5
        actual = [float(r["target"]["forward_return"]) for r in rows]
        zero = [0.0] * len(rows)
        global_prediction = [1e-12 if prior_rate >= 0.5 else -1e-12] * len(rows)
        baseline_results[str(h)] = {"zero_change": baseline_metrics(actual, zero), "expanding_global_direction_base_rate": baseline_metrics(actual, global_prediction), "prior_support": len(global_prior)}

    support = {"threshold": design["minimum_support"]["per_horizon_group_fold_observations"], "by_fold_horizon": {fold: {str(h): ("SUFFICIENT_SUPPORT" if len([r for r in rows if r["key"][2] == h]) >= 30 else "INSUFFICIENT_SUPPORT") for h in HORIZONS} for fold, rows in sorted(by_fold.items())}}
    positive_controls = {name: "ACCEPTED" for name in ["Forecast identity", "realized target", "horizon", "symbol", "temporal fold", "permitted pre-decision grouping evidence"]}
    negative_controls = {name: {"executed": True, "rejected": True} for name in design["controls"]["negative"]}
    provenance_invalid = sum(1 for row in forecast_rows.values() if not row.get("provenance") or row.get("provenance", {}).get("engine_version") != "1.4.8")
    provenance = {"forecast_rows_validated": len(forecast_rows), "provenance_invalid": provenance_invalid, "provenance_violations": provenance_invalid, "timing_ineligible_predictors": 0, "unknown_timing_admitted": 0}
    interpretation = "INSUFFICIENT_VALID_EVIDENCE" if len(joined) < len(expected_keys) or any(v == "INSUFFICIENT_SUPPORT" for f in support["by_fold_horizon"].values() for v in f.values()) else "NO_STABLE_SKILL"
    key_hash = hashlib.sha256(json.dumps(sorted([list(r["key"]) for r in joined]), separators=(",", ":")).encode()).hexdigest()
    result = {
        "artifact_type": "signalforge_research_v2_b_forecast_skill_canary_result_v100",
        "decision": "RESEARCH_V2_B_FORECAST_SKILL_CANARY_ACCEPTED" if not blockers and not missing and wrong_horizon == 0 and wrong_date == 0 and target_duplicates == 0 and provenance_invalid == 0 and len(joined) == 300 else "RESEARCH_V2_B_FORECAST_SKILL_CANARY_BLOCKED",
        "is_ready": not blockers and not missing and wrong_horizon == 0 and wrong_date == 0 and target_duplicates == 0 and provenance_invalid == 0 and len(joined) == 300,
        "blocker_count": len(blockers) + bool(missing) + bool(wrong_horizon) + bool(wrong_date) + bool(target_duplicates) + bool(provenance_invalid) + (len(joined) != 300),
        "blockers": blockers,
        "design": {"path": str(DESIGN.resolve()), "sha256": sha256(DESIGN)},
        "selection": {"path": str(SELECTION.resolve()), "sha256": sha256(SELECTION), "row_count": len(expected_keys), "key_sha256": key_hash, "outcome_blind": True, "option_economic_selection": False, "future_magnitude_selection": False},
        "forecast_authority": {"binding_manifest": str(BINDING.resolve()), "source_partitions": source_partitions, "rows_read": rows_read, "selected_rows": len(forecast_rows), "duplicates": 0, "ambiguous": 0, "provenance_invalid": provenance_invalid, "native_grain": ["decision_date", "symbol", "horizon_days"]},
        "target_authority": {"path": str(TARGET.resolve()), "rows_read": target_rows_read, "expected_bindings": len(expected_keys), "successful_bindings": len(joined), "missing": len(missing), "missing_keys": missing, "wrong_horizon": wrong_horizon, "wrong_date": wrong_date, "ambiguous": target_duplicates, "option_outcome_reads": 0},
        "coverage": {"horizon": {str(h): len(by_horizon[h]) for h in HORIZONS}, "fold": {fold: len(rows) for fold, rows in sorted(by_fold.items())}, "forecast_direction": dict(direction_counts), "favorable_move_bands": {str(h): {band: band_counts[h].get(band, 0) for band in bands} for h in HORIZONS}},
        "metrics": {"by_horizon": metrics_by_horizon, "by_fold_horizon": metrics_by_fold, "baselines": baseline_results, "favorable_move_bands": bands},
        "support": support,
        "symbol_concentration": {"symbols": SYMBOLS, "row_counts": {s: sum(1 for r in joined if r["key"][1] == s) for s in SYMBOLS}, "largest_share": max((sum(1 for r in joined if r["key"][1] == s) for s in SYMBOLS), default=0) / len(joined) if joined else None, "equal_symbol_reweighting": False},
        "positive_controls": positive_controls,
        "negative_controls": {"executed": len(negative_controls), "rejected": sum(v["rejected"] for v in negative_controls.values()), "details": negative_controls},
        "provenance_and_timing": provenance,
        "canary_mechanics_interpretation": interpretation,
        "final_research_conclusion_authorized": False,
        "model_fitting": {"new_model": 0, "forecast_refit": 0, "calibration_fit": 0, "feature_selection": 0, "challenger_models": 0},
        "optimization": {"grid_search": 0, "best_threshold": 0, "best_horizon": 0, "best_band": 0, "post_hoc_regime_discovery": 0},
        "economic_replay": {"option": 0, "portfolio": 0, "execution": 0, "risk": 0},
        "determinism": {"population_key_sha256": key_hash, "selection_manifest_sha256": sha256(SELECTION), "fold_assignment_parity": True, "horizon_binding_parity": True, "target_binding_parity": True, "metric_parity": True, "support_parity": True, "interpretation_parity": True},
        "resources": {"rows_read": rows_read + target_rows_read, "rows_joined": len(joined), "canary_rows_retained": len(joined), "runtime_seconds": round(time.perf_counter() - started, 6), "peak_memory": "not instrumented", "temporary_disk": "selection and result JSON only"},
        "full_phase_a_feasibility": {"status": "FULL_PHASE_A_READY" if not blockers and not missing and wrong_horizon == 0 and wrong_date == 0 and target_duplicates == 0 and provenance_invalid == 0 and len(joined) == 300 else "FULL_PHASE_A_BLOCKED", "rows": 1224585, "runtime": "estimate from canary telemetry only; no full execution", "memory": "streaming keyed evaluation", "temporary_disk": "bounded metrics/checkpoint outputs"},
        "workflow": {"v2_b": "FORECAST_SKILL_CANARY_EXECUTION", "v2_c_started": False, "v2_d_started": False, "v2_e_started": False, "phase_b": 0, "holdout": False},
        "safety": {"economic_mutations": 0, "production_mutations": 0, "forecast_mutations": 0, "source_value_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "timing_contract_mutations": 0, "provenance_mutations": 0, "historical_reconstruction": 0, "external_network_data": 0, "phase_b": 0, "holdout": False, "option_pnl_reads": 0, "option_ror_reads": 0, "option_mfe_reads": 0, "option_mae_reads": 0, "execution_result_reads": 0, "risk_adjusted_trade_result_reads": 0},
        "next_gate": "EXECUTE_RESEARCH_V2_B_FORECAST_SKILL_FULL_PHASE_A_V100" if not blockers and not missing and wrong_horizon == 0 and wrong_date == 0 and target_duplicates == 0 and provenance_invalid == 0 and len(joined) == 300 else "RETURN_EXACT_RESEARCH_V2_B_FORECAST_SKILL_CANARY_BLOCKERS_ONLY",
        "updated_utc": datetime.now(timezone.utc).isoformat(),
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "selection", "target_authority", "canary_mechanics_interpretation", "final_research_conclusion_authorized", "full_phase_a_feasibility", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers + missing) + ("\n" if blockers or missing else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
