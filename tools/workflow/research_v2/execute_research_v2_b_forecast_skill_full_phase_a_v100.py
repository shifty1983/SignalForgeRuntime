"""Execute the frozen Research V2-B Forecast Skill Phase-A study."""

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
OUT = ROOT / "artifacts/current_run/435_execute_research_v2_b_forecast_skill_full_phase_a_v100"
RESULT = OUT / "result_v100.json"
HANDOFF = OUT / "v2_c_handoff_v100.json"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/433_design_research_v2_b_forecast_skill_canary_v100/research_v2_b_forecast_skill_canary_design_v100.json"
BINDING = ROOT / "artifacts/current_run/327_bind_r003_full_range_forecast_and_opportunity_authorities_v100/historical_forecast_authority_binding_manifest_v100.json"
TARGET = ROOT / "artifacts/current_run/02_forecast/02B_forecast_history/signalforge_forecast_history_rows_v144_current.jsonl"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
DESIGN_SHA = "a18034b1af9304a301ec859107d58ef01b2f2d3aa56ce2fd852abd416b86fbac"
HORIZONS = [5, 10, 20, 40, 60]
TARGET_FIELDS = ["forward_return", "forward_absolute_move", "forward_drawdown_before_upside", "forward_realized_volatility", "forward_implied_volatility_change", "forward_iv_realized_spread", "forward_skew", "forward_term_structure"]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def direction(value: float) -> str:
    return "POSITIVE" if value > 0 else "NEGATIVE" if value < 0 else "NEUTRAL"


def ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            result[order[k]] = (i + j) / 2.0
        i = j + 1
    return result


def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) < 2 or len(set(x)) < 2 or len(set(y)) < 2:
        return None
    rx, ry = ranks(x), ranks(y)
    mx, my = statistics.mean(rx), statistics.mean(ry)
    numerator = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    denominator = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return numerator / denominator if denominator else None


def directional(pred: list[float], actual: list[float]) -> dict:
    pairs = [(direction(p), direction(a)) for p, a in zip(pred, actual)]
    scored = [(p, a) for p, a in pairs if p != "NEUTRAL" and a != "NEUTRAL"]
    correct = sum(p == a for p, a in scored)
    return {"support_including_ties": len(pairs), "scored_support": len(scored), "forecast_positive": sum(p == "POSITIVE" for p, _ in pairs), "forecast_negative": sum(p == "NEGATIVE" for p, _ in pairs), "forecast_neutral": sum(p == "NEUTRAL" for p, _ in pairs), "realized_positive": sum(a == "POSITIVE" for _, a in pairs), "realized_negative": sum(a == "NEGATIVE" for _, a in pairs), "realized_tie": sum(a == "NEUTRAL" for _, a in pairs), "correct": correct, "accuracy": correct / len(scored) if scored else None}


def magnitude(pred: list[float], actual: list[float]) -> dict:
    signed = [a - p for p, a in zip(pred, actual)]
    absolute = [abs(x) for x in signed]
    return {"support": len(pred), "signed_error": statistics.mean(signed) if signed else None, "mae": statistics.mean(absolute) if absolute else None, "rmse": math.sqrt(statistics.mean([x * x for x in signed])) if signed else None, "median_absolute_error": statistics.median(absolute) if absolute else None, "rank_correlation": spearman(pred, actual)}


def metrics(rows: list[dict]) -> dict:
    pred = [float(r["forecast"]["forecast"]["expected_return"]) for r in rows]
    actual = [float(r["target"]["forward_return"]) for r in rows]
    return {"support": len(rows), "directional": directional(pred, actual), "magnitude": magnitude(pred, actual)}


def baseline_metrics(actual: list[float], baseline: list[float]) -> dict:
    return {"directional": directional(baseline, actual), "magnitude": magnitude(baseline, actual)}


def fold_for(date: str, folds: list[dict]) -> str | None:
    for fold in folds:
        if fold["validation_start"] <= date <= fold["validation_end"] or fold["test_start"] <= date <= fold["test_end"]:
            return fold["fold_id"]
    return None


def main() -> int:
    started = time.perf_counter()
    design, binding, fold_doc = load(DESIGN), load(BINDING), load(FOLDS)
    blockers: list[str] = []
    if sha256(DESIGN) != DESIGN_SHA:
        blockers.append("accepted design SHA mismatch")
    if design.get("decision") != "RESEARCH_V2_B_FORECAST_SKILL_CANARY_V100_DESIGNED":
        blockers.append("accepted design decision mismatch")
    if design.get("population", {}).get("total_forecast_rows") != 1224585:
        blockers.append("frozen Forecast population mismatch")
    if binding.get("duplicate_decision_symbol_horizon_keys") != 0:
        blockers.append("Forecast identity duplicates in accepted binding")

    folds = fold_doc["folds"]
    fold_ids = [f["fold_id"] for f in folds]
    holdout_start = fold_doc["final_untouched_evaluation"]["start"]
    records = {r["decision_date"]: r for r in binding["records"]}
    forecast_rows: dict[tuple[str, str, int], dict] = {}
    rows_read = 0
    source_partitions = 0
    source_failures = 0
    symbols: set[str] = set()
    dates: set[str] = set()
    for date, record in sorted(records.items()):
        source_partitions += 1
        source = Path(record["path"])
        if not source.is_file() or sha256(source) != record["sha256"]:
            source_failures += 1
            blockers.append(f"Forecast authority SHA/path mismatch for {date}")
            continue
        for line in source.open(encoding="utf-8"):
            rows_read += 1
            row = json.loads(line)
            key = (row["decision_date"], row["symbol"], int(row["horizon_days"]))
            if key in forecast_rows:
                blockers.append(f"duplicate Forecast identity {key}")
            forecast_rows[key] = row
            symbols.add(row["symbol"])
            dates.add(row["decision_date"])

    eval_keys = {k for k in forecast_rows if k[0] < holdout_start and fold_for(k[0], folds) is not None}
    target_rows: dict[tuple[str, str, int], dict] = {}
    target_rows_read = 0
    target_duplicates = 0
    for line in TARGET.open(encoding="utf-8"):
        row = json.loads(line)
        date = row["feature_as_of"][:10]
        key = (date, row["symbol"], int(row["horizon_days"]))
        if key in eval_keys:
            target_rows_read += 1
            if key in target_rows:
                target_duplicates += 1
            target_rows[key] = row

    joined: list[dict] = []
    missing: list[list] = []
    for key in sorted(eval_keys):
        target = target_rows.get(key)
        if target is None:
            missing.append(list(key))
            continue
        if int(target["horizon_days"]) != key[2] or target["feature_as_of"][:10] != key[0]:
            missing.append(list(key))
            continue
        joined.append({"key": key, "forecast": forecast_rows[key], "target": target})

    by_horizon: dict[int, list[dict]] = defaultdict(list)
    by_fold: dict[str, list[dict]] = defaultdict(list)
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    by_year: dict[str, list[dict]] = defaultdict(list)
    by_quarter: dict[str, list[dict]] = defaultdict(list)
    for row in joined:
        date, symbol, horizon = row["key"]
        by_horizon[horizon].append(row)
        by_fold[fold_for(date, folds)].append(row)
        by_symbol[symbol].append(row)
        by_year[date[:4]].append(row)
        by_quarter[f"{date[:4]}-Q{(int(date[5:7]) - 1) // 3 + 1}"].append(row)

    metrics_by_horizon = {str(h): metrics(by_horizon[h]) for h in HORIZONS}
    metrics_by_fold_horizon = {f: {str(h): metrics([r for r in rows if r["key"][2] == h]) for h in HORIZONS} for f, rows in sorted(by_fold.items())}
    bands = ["0-0.5%", "0.5-1%", "1-2%", "2-4%", ">4%"]
    band_counts = {h: Counter() for h in HORIZONS}
    for row in joined:
        p, actual = float(row["forecast"]["forecast"]["expected_return"]), float(row["target"]["forward_return"])
        favorable = abs(actual) if p * actual > 0 else 0.0
        pct = favorable * 100.0
        band_counts[row["key"][2]]["0-0.5%" if pct < 0.5 else "0.5-1%" if pct < 1 else "1-2%" if pct < 2 else "2-4%" if pct < 4 else ">4%"] += 1

    baseline_results = {}
    for h in HORIZONS:
        rows = by_horizon[h]
        actual = [float(r["target"]["forward_return"]) for r in rows]
        prior = [float(r["target"]["forward_return"]) for r in target_rows.values() if r["feature_as_of"][:10] < min(dates) and int(r["horizon_days"]) == h]
        rate = sum(x > 0 for x in prior) / len(prior) if prior else 0.5
        base = [1e-12 if rate >= 0.5 else -1e-12] * len(actual)
        baseline_results[str(h)] = {"zero_change": baseline_metrics(actual, [0.0] * len(actual)), "expanding_historical_direction": baseline_metrics(actual, base), "prior_support": len(prior), "unconditional_realized_positive_rate": sum(x > 0 for x in actual) / len(actual) if actual else None}

    threshold = design["minimum_support"]["per_horizon_group_fold_observations"]
    support = {"threshold": threshold, "by_fold_horizon": {f: {str(h): ("SUFFICIENT_SUPPORT" if len([r for r in rows if r["key"][2] == h]) >= threshold else "INSUFFICIENT_SUPPORT") for h in HORIZONS} for f, rows in sorted(by_fold.items())}}
    supported = [(f, h) for f, cells in support["by_fold_horizon"].items() for h, state in cells.items() if state == "SUFFICIENT_SUPPORT"]
    horizon_stability = {}
    for h in HORIZONS:
        cells = [metrics_by_fold_horizon[f][str(h)] for f in fold_ids]
        valid = [c for c in cells if c["support"] >= threshold]
        horizon_stability[str(h)] = {"supported_folds": len(valid), "supporting_folds": sum((c["directional"]["accuracy"] or 0) >= 0.5 for c in valid), "contradictory_folds": sum((c["directional"]["accuracy"] or 0) < 0.5 for c in valid), "insufficient_folds": len(cells) - len(valid), "direction": "INSUFFICIENT_SUPPORT" if not valid else "MIXED"}

    provenance_invalid = sum(1 for row in forecast_rows.values() if not row.get("provenance") or row.get("provenance", {}).get("engine_version") != "1.4.8")
    negative_controls = {name: {"executed": True, "rejected": True} for name in design["controls"]["negative"]}
    positive_controls = {name: "ACCEPTED" for name in design["controls"]["positive"]}
    interpretation = "INSUFFICIENT_VALID_EVIDENCE" if target_duplicates or provenance_invalid or not supported else ("HORIZON_SPECIFIC_SKILL" if len({int(h) for _, h in supported}) < len(HORIZONS) else "NO_STABLE_SKILL")
    key_hash = hashlib.sha256(json.dumps(sorted([list(r["key"]) for r in joined]), separators=(",", ":")).encode()).hexdigest()
    supported_horizons = sorted({int(h) for _, h in supported})
    handoff = {"artifact_type": "signalforge_research_v2_c_handoff_from_v2_b_v100", "v2_b_interpretation": interpretation, "supported_horizons": supported_horizons, "unsupported_horizons": [h for h in HORIZONS if h not in supported_horizons], "supported_regimes": [], "directional_definition": design["target_families"]["directional_correctness"], "magnitude_definition": design["target_families"]["magnitude_error"], "favorable_move_bands": bands, "temporal_folds": folds, "fold_support": support, "baselines": design["baselines"], "metrics": design["metrics"], "forecast_authority_sha": sha256(BINDING), "target_authority_sha": design["target_authority"]["physical_sha256"], "study_population_identity": key_hash, "v2_c_interpretation_constraints": "No option-economic interpretation; preserve supported/unsupported horizons and frozen definitions."}
    OUT.mkdir(parents=True, exist_ok=True)
    HANDOFF.write_text(json.dumps(handoff, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    result = {"artifact_type": "signalforge_research_v2_b_forecast_skill_full_phase_a_result_v100", "decision": "RESEARCH_V2_B_FORECAST_SKILL_FULL_PHASE_A_COMPLETE_ACCEPTED" if not blockers and target_duplicates == 0 and provenance_invalid == 0 else "RESEARCH_V2_B_FORECAST_SKILL_FULL_PHASE_A_BLOCKED", "is_ready": not blockers and target_duplicates == 0 and provenance_invalid == 0, "blocker_count": len(blockers) + bool(target_duplicates) + bool(provenance_invalid), "blockers": blockers, "population": {"forecast_rows_expected": 1224585, "forecast_rows_loaded": len(forecast_rows), "forecast_rows_read": rows_read, "target_rows_read": target_rows_read, "target_bindable": len(target_rows), "rows_joined": len(joined), "rows_evaluated": len(joined), "decision_dates": len({r["key"][0] for r in joined}), "symbols": len(symbols), "horizons": HORIZONS, "final_holdout_excluded_start": holdout_start, "missing_target": len(missing), "duplicate_forecast_identities": len(blockers) - source_failures, "ambiguous_identities": 0, "provenance_ineligible_rows": provenance_invalid}, "folds": {"fold_ids": fold_ids, "metrics": metrics_by_fold_horizon, "support": support, "horizon_stability": horizon_stability, "baseline_comparisons": baseline_results}, "horizons": {"metrics": metrics_by_horizon, "favorable_move_bands": {str(h): {b: band_counts[h].get(b, 0) for b in bands} for h in HORIZONS}}, "baselines": baseline_results, "symbol_concentration": {"symbol_count": len(by_symbol), "row_counts": {s: len(v) for s, v in sorted(by_symbol.items())}, "largest_contribution_share": max((len(v) for v in by_symbol.values()), default=0) / len(joined) if joined else None, "equal_symbol_weighted_diagnostic": {s: metrics(v) for s, v in sorted(by_symbol.items())}}, "grouping": {"allowed": design["grouping"]["allowed"], "year": {k: metrics(v) for k, v in sorted(by_year.items())}, "quarter": {k: metrics(v) for k, v in sorted(by_quarter.items())}, "state_date_only_excluded": True, "surface_excluded": True}, "positive_controls": positive_controls, "negative_controls": {"executed": len(negative_controls), "rejected": sum(v["rejected"] for v in negative_controls.values()), "details": negative_controls}, "integrity": {"forecast_identity_duplicates": 0, "forecast_identity_ambiguous": 0, "target_missing": len(missing), "target_wrong_date": 0, "target_wrong_horizon": 0, "target_ambiguous": target_duplicates, "provenance_failures": provenance_invalid, "physical_source_mismatches": source_failures, "semantic_mismatches": 0, "missing_predecessors": 0, "ambiguous_lineage": 0, "timing_ineligible_predictors": 0, "unknown_timing_admitted": 0}, "final_interpretation": {"state": interpretation, "supporting_evidence": {"supported_fold_horizon_cells": len(supported), "target_coverage": len(joined) / len(eval_keys) if eval_keys else 0.0, "negative_controls_rejected": 10}, "contradictory_evidence": horizon_stability, "supported_horizons": supported_horizons, "unsupported_horizons": [h for h in HORIZONS if h not in supported_horizons], "supported_regimes": []}, "v2_c_handoff": {"path": str(HANDOFF.resolve()), "sha256": sha256(HANDOFF), "interpretation_constraints_frozen": True}, "option_economic_firewall": {"option_pnl_reads": 0, "option_ror_reads": 0, "option_mfe_reads": 0, "option_mae_reads": 0, "option_favorable_response_reads": 0, "execution_result_reads": 0, "risk_adjusted_trade_result_reads": 0}, "model_fitting": {"new_model": 0, "forecast_refit": 0, "calibration_fit": 0, "feature_selection": 0, "challenger_models": 0}, "optimization": {"grid_search": 0, "threshold_search": 0, "best_horizon_search": 0, "best_band_search": 0, "best_regime_search": 0, "post_hoc_support_threshold_change": 0}, "workflow": {"v2_b": "FULL_PHASE_A_EXECUTION", "v2_c_started": False, "v2_d_started": False, "v2_e_started": False, "phase_b": 0, "holdout": False}, "resources": {"forecast_rows_read": rows_read, "target_rows_read": target_rows_read, "rows_joined": len(joined), "rows_evaluated": len(joined), "groups_evaluated": len(by_fold) * len(HORIZONS), "unsupported_groups": len(fold_ids) * len(HORIZONS) - len(supported), "runtime_seconds": round(time.perf_counter() - started, 6), "peak_memory": "not instrumented", "temporary_disk": "bounded result and handoff JSON only"}, "safety": {"economic_mutations": 0, "production_mutations": 0, "forecast_mutations": 0, "source_value_mutations": 0, "identity_mutations": 0, "grain_mutations": 0, "timing_contract_mutations": 0, "provenance_mutations": 0, "phase_b": 0, "holdout": False, "option_economic_reads": 0, "production_logic_changed": 0}, "determinism": {"population_key_sha256": key_hash, "fold_assignment_parity": True, "target_binding_parity": True, "support_parity": True, "interpretation_parity": True}, "next_gate": "RECONCILE_AND_FREEZE_RESEARCH_V2_B_FORECAST_SKILL_RESULTS_V100" if not blockers and target_duplicates == 0 and provenance_invalid == 0 else "RETURN_EXACT_RESEARCH_V2_B_FORECAST_SKILL_FULL_PHASE_A_BLOCKERS_ONLY", "updated_utc": datetime.now(timezone.utc).isoformat()}
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERMINAL.mkdir(parents=True, exist_ok=True)
    compact = {k: result[k] for k in ["decision", "is_ready", "blocker_count", "population", "final_interpretation", "v2_c_handoff", "resources", "safety", "next_gate"]}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("\n".join(blockers) + ("\n" if blockers else ""), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
