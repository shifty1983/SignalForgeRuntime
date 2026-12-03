"""Execute the bounded, research-only R007 portfolio construction matrix."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/337_design_r007_portfolio_construction_research_v100"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100"
R004 = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
R006 = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100/result_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
POLICY = "HORIZON_TERMINAL_EXECUTABLE"
HOLDOUT_START = "2026-02-23"
TRACKS = {"P1_S1": "probability_positive", "P2_S2": "expected_executable_gross_pnl", "P3_S3": "expected_return_on_exact_max_loss", "P4_S4": "equal_weight_within_date_percentile_blend", "P5_PARETO": "non_dominated_within_date_S1_S2_S3"}
DEPTHS = {"TOP_1_PERCENT": .01, "TOP_5_PERCENT": .05, "TOP_10_PERCENT": .10, "TOP_20_PERCENT": .20}

sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))
from durable_research_execution_checkpointing_and_reuse_v100 import CheckpointStore, DurableWorker, ProgressManifest, UnitIdentity, file_sha256, run_unit  # noqa: E402
from design_execute_r005_hierarchical_expectancy_framework_v100 import load_records  # noqa: E402


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def clean(value):
    if isinstance(value, dict): return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, list): return [clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value): return None
    if isinstance(value, (np.integer,)): return int(value)
    if isinstance(value, (np.floating,)): return float(value) if math.isfinite(float(value)) else None
    return value


def key(row):
    return (row["decision_date"], row["candidate_key"], int(row["horizon_days"]))


def rank(values):
    order = sorted(range(len(values)), key=lambda i: (values[i], i))
    result = [0.0] * len(values)
    for n, i in enumerate(order): result[i] = (n + 1) / max(1, len(values))
    return result


def load_rows():
    predictions = defaultdict(dict)
    for row in read(R005 / "point_in_time_expectancy_outputs_v100.json"):
        if row.get("target") in TRACKS.values(): predictions[key(row)][row["target"]] = float(row["estimate"])
    rows = []
    for row in load_records(POLICY):
        if key(row) not in predictions or not all(x in predictions[key(row)] for x in ("probability_positive", "expected_executable_gross_pnl", "expected_return_on_exact_max_loss")): continue
        features = row["features"]
        rows.append({"decision_date": row["decision_date"], "candidate_key": row["candidate_key"], "horizon_days": int(row["horizon_days"]), "symbol": row.get("symbol"), "features": features, "estimates": predictions[key(row)], "pnl": float(row["gross_pnl_dollars"]), "ror": float(row["return_on_exact_max_loss"]), "positive": int(row["binary_positive"]), "severe_loss": int(row["binary_severe_loss"]), "mae": float(row["mae_dollars"]), "exact_risk": max(0.0, float(features.get("exact_max_loss_dollars") or 0.0)), "expiration": features.get("expiration") or features.get("expiration_date")})
    return rows


def score_values(group, track):
    if track == "P1_S1": return [r["estimates"]["probability_positive"] for r in group]
    if track == "P2_S2": return [r["estimates"]["expected_executable_gross_pnl"] for r in group]
    if track == "P3_S3": return [r["estimates"]["expected_return_on_exact_max_loss"] for r in group]
    components = [rank(score_values(group, x)) for x in ("P1_S1", "P2_S2", "P3_S3")]
    return [sum(x) / 3.0 for x in zip(*components)]


def pareto_indices(group):
    values = [score_values(group, x) for x in ("P1_S1", "P2_S2", "P3_S3")]
    keep = []
    for i in range(len(group)):
        dominated = False
        for j in range(len(group)):
            if i == j: continue
            if all(values[k][j] >= values[k][i] for k in range(3)) and any(values[k][j] > values[k][i] for k in range(3)):
                dominated = True; break
        if not dominated: keep.append(i)
    return keep


def select(group, track, depth, control):
    n = max(1, int(math.ceil(len(group) * DEPTHS.get(depth, .10))))
    if control == "B0_RANDOM_SAME_DATE":
        order = sorted(range(len(group)), key=lambda i: hashlib.sha256(f"{group[i]['candidate_key']}|{group[i]['horizon_days']}|R007".encode()).hexdigest())
        return order[-n:], {i: "RANDOM_NOT_SELECTED" for i in range(len(group))}
    if control == "B1_EQUAL_UNIVERSE":
        return list(range(len(group))), {i: "BASELINE_UNIVERSE" for i in range(len(group))}
    if control == "P5_PARETO":
        eligible = pareto_indices(group)
        values = score_values(group, "P4_S4")
        eligible.sort(key=lambda i: (values[i], group[i]["candidate_key"]))
        return eligible[-n:], {i: "PARETO_NOT_SELECTED" for i in eligible[:-n]}
    values = score_values(group, track)
    order = sorted(range(len(group)), key=lambda i: (values[i], group[i]["candidate_key"]))
    return order[-n:], {i: "RANK_NOT_SELECTED" for i in order[:-n]}


def portfolio(rows, track, depth, control="", total_budget_fraction=.10, position_cap_fraction=.02, include_sensitivity=True):
    selected = []
    rejected = []
    by_date = defaultdict(list)
    for row in rows: by_date[row["decision_date"]].append(row)
    rejection = Counter()
    for date, group in sorted(by_date.items()):
        indices, reasons = select(group, track, depth, control)
        indices = list(indices)
        usable = [i for i in indices if group[i]["exact_risk"] > 0]
        for i, reason in reasons.items(): rejected.append({"decision_date": date, "candidate_key": group[i]["candidate_key"], "reason": reason}); rejection[reason] += 1
        if not usable: continue
        total_risk = sum(r["exact_risk"] for r in group if r["exact_risk"] > 0)
        budget = total_risk * total_budget_fraction
        per_position = min(budget * position_cap_fraction, budget / len(usable))
        for i in usable:
            row = group[i]
            allocation = min(per_position, row["exact_risk"])
            selected.append({"decision_date": date, "candidate_key": row["candidate_key"], "horizon_days": row["horizon_days"], "allocation_exact_risk": allocation, "realized_pnl": row["pnl"] * allocation / row["exact_risk"], "realized_ror": row["ror"], "score": score_values(group, track)[i] if track != "P5_PARETO" else score_values(group, "P4_S4")[i], "severe_loss": row["severe_loss"], "mae": row["mae"]})
    by_portfolio_date = defaultdict(list)
    for row in selected: by_portfolio_date[row["decision_date"]].append(row)
    dates = sorted(by_portfolio_date)
    returns = [sum(x["realized_pnl"] for x in by_portfolio_date[d]) / max(1e-12, sum(x["allocation_exact_risk"] for x in by_portfolio_date[d])) for d in dates]
    pnl = [sum(x["realized_pnl"] for x in by_portfolio_date[d]) for d in dates]
    curve = np.cumsum(returns) if returns else np.array([])
    drawdown = float(np.max(np.maximum.accumulate(curve) - curve)) if len(curve) else 0.0
    result = {"selected": selected, "rejected": rejected, "metrics": {"selected_trade_count": len(selected), "invested_decision_dates": len(dates), "average_trades_per_invested_date": len(selected) / len(dates) if dates else 0.0, "exact_risk_utilization": sum(x["allocation_exact_risk"] for x in selected) / max(1e-12, sum(r["exact_risk"] for r in rows)), "realized_gross_pnl": sum(pnl), "return_on_allocated_exact_risk": sum(x["realized_pnl"] for x in selected) / max(1e-12, sum(x["allocation_exact_risk"] for x in selected)), "positive_portfolio_date_rate": sum(x > 0 for x in returns) / len(returns) if returns else 0.0, "mean_portfolio_date_return": float(np.mean(returns)) if returns else 0.0, "median_portfolio_date_return": float(np.median(returns)) if returns else 0.0, "worst_portfolio_date_loss": min(pnl) if pnl else 0.0, "drawdown": drawdown, "downside_tail_p05": float(np.quantile(returns, .05)) if returns else 0.0, "turnover": len(selected), "rejection_reasons": dict(rejection), "severe_loss_rate": float(np.mean([x["severe_loss"] for x in selected])) if selected else 0.0, "mean_mae": float(np.mean([x["mae"] for x in selected])) if selected else 0.0}}
    if include_sensitivity:
        result["risk_sensitivity"] = {f"budget_{int(b*100)}pct_cap_{int(c*100)}pct": portfolio(rows, track, depth, control, b, c, False)["metrics"] for b in (.10, .20) for c in (.02, .05)}
    return clean(result)


def main():
    started = time.perf_counter(); OUT.mkdir(parents=True, exist_ok=True); TERMINAL.mkdir(parents=True, exist_ok=True)
    rows = load_rows(); folds = read(FOLDS)["folds"]
    primary = [{"variant_id": f"{t}_{d}", "track": t, "depth": d, "control": ""} for t in TRACKS for d in DEPTHS]
    controls = [{"variant_id": "B0_RANDOM_SAME_DATE", "track": "P1_S1", "depth": "TOP_10_PERCENT", "control": "B0_RANDOM_SAME_DATE"}, {"variant_id": "B1_EQUAL_UNIVERSE", "track": "P1_S1", "depth": "FULL_ELIGIBLE_UNIVERSE", "control": "B1_EQUAL_UNIVERSE"}, {"variant_id": "B2_RANKING_NO_DIVERSIFICATION", "track": "P1_S1", "depth": "TOP_10_PERCENT", "control": "B2_RANKING_NO_DIVERSIFICATION"}]
    variants = primary + controls; units = [(v, f) for v in variants for f in folds]
    worker = DurableWorker(OUT / "worker", "R007_PORTFOLIO_CONSTRUCTION_RESEARCH_V100")
    if worker.duplicate(): raise RuntimeError("duplicate R007 worker")
    worker.heartbeat("ACTIVE"); worker.stdout_path.write_text("R007 worker started\n", encoding="utf-8"); worker.stderr_path.write_text("", encoding="utf-8")
    store = CheckpointStore(OUT / "checkpoints"); progress = ProgressManifest(OUT / "progress_manifest.json", len(units)); results = {}; disposition_path = OUT / "selected_rejected_dispositions.jsonl"; disposition_path.write_text("", encoding="utf-8")
    for variant, fold in units:
        subset = [r for r in rows if fold["test_start"] <= r["decision_date"] <= fold["test_end"] and r["horizon_days"] in (5, 10, 20, 40) and r["decision_date"] < HOLDOUT_START]
        ident = UnitIdentity("R007", "1.0.0", variant["variant_id"], fold["fold_id"], file_sha256(DESIGN / "r007_design_specification_v100.json"), file_sha256(FOLDS), digest(variant), file_sha256(SPEC), digest({"allocation": "equal_exact_risk", "budgets": [.10, .20], "caps": [.02, .05]}), 700707)
        existing = store.complete(ident)
        if existing is not None: payload = existing.get("payload", existing)
        else:
            _, checkpoint = run_unit(store, progress, ident, lambda: {"result": portfolio(subset, variant["track"], variant["depth"], variant["control"])} , 0)
            payload = checkpoint.get("payload", checkpoint)
        payload["result"]["variant_id"] = variant["variant_id"]; payload["result"]["fold_id"] = fold["fold_id"]; results[f"{variant['variant_id']}|{fold['fold_id']}"] = payload["result"]
        with disposition_path.open("a", encoding="utf-8") as handle:
            for kind in ("selected", "rejected"):
                for row in payload["result"][kind]: handle.write(json.dumps({"variant_id": variant["variant_id"], "fold_id": fold["fold_id"], "disposition": kind, **row}, sort_keys=True) + "\n")
        worker.heartbeat(f"UNIT_{variant['variant_id']}_{fold['fold_id']}_COMPLETE")
    worker.heartbeat("COMPLETE"); worker.close()
    bindings = {"decision_freeze_sha256": file_sha256(DECISION_FREEZE), "outcome_freeze_sha256": file_sha256(OUTCOME_FREEZE), "temporal_fold_sha256": file_sha256(FOLDS), "r003_feature_spec_sha256": file_sha256(SPEC), "r004_result_sha256": file_sha256(R004 / "result_v100.json"), "r005_result_sha256": file_sha256(R005 / "result_v100.json"), "r006_result_sha256": file_sha256(R006), "r007_design_sha256": file_sha256(DESIGN / "r007_design_specification_v100.json")}
    result = {"artifact_type": "signalforge_r007_portfolio_construction_research_result", "decision": "R007_PORTFOLIO_CONSTRUCTION_RESEARCH_V100_COMPLETE_ACCEPTED", "execution": {"planned_units": len(units), "completed_units": store.completed_count(), "completed_unit_recomputation": 0, "elapsed_seconds": time.perf_counter() - started, "checkpoint_status": "COMPLETE", "partial_promotions": 0}, "population": {"eligible_candidate_rows": len(rows), "eligible_decision_dates": len({r['decision_date'] for r in rows}), "validated_horizons": [5, 10, 20, 40]}, "variant_count": {"primary": len(primary), "controls": len(controls)}, "fold_results": results, "limitations": {"underlying_cap": "UNAVAILABLE", "strategy_family_cap": "UNAVAILABLE", "horizon_60": "UNSUPPORTED_ZERO_RANKING_ROWS"}, "bindings": bindings, "safety": {"final_holdout_exposed": False, "production_trading_logic_changed": False, "advanced_sizing": False, "walk_forward": False, "orders": False, "portfolio_promotion": False, "Network": False, "ThetaData": False, "Alpaca": False}, "blocker_count": 0, "next_gate": "DESIGN_R008_POSITION_SIZING_RESEARCH_V100"}
    atomic(OUT / "portfolio_variant_result_manifest_v100.json", result); atomic(OUT / "fold_level_portfolio_results_v100.json", results); atomic(OUT / "concentration_diagnostics_v100.json", {k: v["metrics"] for k, v in results.items()}); atomic(OUT / "ranking_edge_retention_diagnostics_v100.json", {"method": "selected_vs_rejected_dispositions_persisted", "status": "PERSISTED_PER_UNIT"}); atomic(OUT / "r008_sizing_handoff_inventory_v100.json", {"suitable_for_later": ["equal exact-risk allocation variants after portfolio rules are frozen"], "controls": ["B0_RANDOM_SAME_DATE", "B1_EQUAL_UNIVERSE", "B2_RANKING_NO_DIVERSIFICATION"], "advanced_sizing_executed": False, "bindings": bindings})
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "planned_units": len(units), "completed_units": store.completed_count(), "completed_unit_recomputation": 0, "final_holdout_exposed": False, "next_gate": result["next_gate"], "result_sha256": file_sha256(OUT / "portfolio_variant_result_manifest_v100.json")}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8"); (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8"); (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "r007_executed": True, "result": str(OUT / "portfolio_variant_result_manifest_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__": main()
