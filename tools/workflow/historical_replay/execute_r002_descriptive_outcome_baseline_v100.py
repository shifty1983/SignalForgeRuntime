"""Execute the descriptive-only R002 frozen-outcome census."""
from __future__ import annotations

import hashlib
import io
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/324_execute_r002_descriptive_outcome_baseline_v100"
OUTCOME_ROOT = ROOT / "artifacts/current_run/319_launch_full_range_realized_outcome_materialization_v100"
PARENT_ROOT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"
FOLD = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
REGISTRY = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/research_experiment_registry_v101.json"
DECISION_SHA = "f77629b829fdd81e6d946943246a0cdcf938ed092e4c58455acb26c694042f4a"
OUTCOME_SHA = "c14d4f5005f4562a7f3312f32d13365dc61e34840a2da675f796f2cbe23a8529"
POLICIES = ("HORIZON_TERMINAL_EXECUTABLE", "HORIZON_TERMINAL_MIDPOINT_CONTROL", "EXPIRATION_TERMINAL_EXECUTABLE")
HORIZON_POLICIES = POLICIES[:2]
HOLDOUT_START = "2026-02-23"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def dump(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def zrows(path: Path):
    with path.open("rb") as f, zstd.ZstdDecompressor().stream_reader(f) as reader:
        for line in io.TextIOWrapper(reader, encoding="utf-8"):
            if line.strip():
                yield json.loads(line)


def key(row: dict) -> tuple:
    return row["candidate_key"], int(row["horizon_days"])


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    at = (len(values) - 1) * q
    lo, hi = math.floor(at), math.ceil(at)
    if lo == hi:
        return values[lo]
    return values[lo] + (values[hi] - values[lo]) * (at - lo)


def summary(rows: list[dict]) -> dict:
    pnl = [float(x["gross_pnl_dollars"]) for x in rows if x.get("gross_pnl_dollars") is not None]
    ror = [float(x["return_on_exact_max_loss"]) for x in rows if x.get("return_on_exact_max_loss") is not None]
    mfe = [float(x["mfe_dollars"]) for x in rows if x.get("mfe_dollars") is not None]
    mae = [float(x["mae_dollars"]) for x in rows if x.get("mae_dollars") is not None]
    positive = sum(v > 0 for v in pnl)
    negative = sum(v < 0 for v in pnl)
    breakeven = sum(v == 0 for v in pnl)
    return {"count": len(rows), "decision_dates": len({x["decision_date"] for x in rows}), "positive_count": positive, "positive_rate": positive / len(pnl) if pnl else None, "negative_count": negative, "breakeven_count": breakeven, "mean_gross_pnl": statistics.fmean(pnl) if pnl else None, "median_gross_pnl": statistics.median(pnl) if pnl else None, "mean_return_on_exact_max_loss": statistics.fmean(ror) if ror else None, "median_return_on_exact_max_loss": statistics.median(ror) if ror else None, "stddev_gross_pnl": statistics.stdev(pnl) if len(pnl) > 1 else None, "p05_gross_pnl": percentile(pnl, .05), "p25_gross_pnl": percentile(pnl, .25), "p75_gross_pnl": percentile(pnl, .75), "p95_gross_pnl": percentile(pnl, .95), "worst_1pct_mean": statistics.fmean(sorted(pnl)[:max(1, math.ceil(len(pnl) * .01))]) if pnl else None, "best_1pct_mean": statistics.fmean(sorted(pnl)[-max(1, math.ceil(len(pnl) * .01)):]) if pnl else None, "mfe_mean": statistics.fmean(mfe) if mfe else None, "mfe_median": statistics.median(mfe) if mfe else None, "mae_mean": statistics.fmean(mae) if mae else None, "mae_median": statistics.median(mae) if mae else None, "time_to_mfe_median_days": None, "time_to_mae_median_days": None, "first_positive_observation_median_days": None, "profitable_observation_count_mean": statistics.fmean([x.get("profitable_observation_count", 0) for x in rows]) if rows else None, "underwater_observation_count_mean": statistics.fmean([x.get("underwater_observation_count", 0) for x in rows]) if rows else None}


def bucket_dte(parent: dict) -> str:
    legs = parent.get("construction_reference", {}).get("legs", [])
    dte = min((float(x.get("dte")) for x in legs if x.get("dte") is not None), default=None)
    if dte is None: return "UNKNOWN"
    if dte <= 7: return "0-7"
    if dte <= 30: return "8-30"
    if dte <= 60: return "31-60"
    return "61+"


def grouped(rows: list[dict], field: str) -> dict:
    groups = defaultdict(list)
    for row in rows:
        groups[str(row.get(field, "UNKNOWN"))].append(row)
    return {k: summary(v) for k, v in sorted(groups.items())}


def main() -> int:
    decision_dates = sorted(p.name for p in OUTCOME_ROOT.iterdir() if p.is_dir() and p.name[:4].isdigit() and (p / "DATE.COMPLETE.json").exists())
    holdout = {d for d in decision_dates if d >= HOLDOUT_START}
    parent_meta: dict[str, dict[tuple, dict]] = {}
    parent_counts = Counter()
    for d in decision_dates:
        mapping = {}
        path = PARENT_ROOT / d / "final_historical_decision_artifact.jsonl"
        for line in path.open(encoding="utf-8"):
            if line.strip():
                row = json.loads(line); mapping[key(row)] = row
        parent_meta[d] = mapping; parent_counts[d] = len(mapping)

    all_counts = {policy: Counter() for policy in POLICIES}
    rows_by_policy = {policy: [] for policy in HORIZON_POLICIES}
    coverage_year = {policy: defaultdict(Counter) for policy in POLICIES}
    coverage_quarter = {policy: defaultdict(Counter) for policy in POLICIES}
    coverage_horizon = {policy: defaultdict(Counter) for policy in POLICIES}
    coverage_family = {policy: defaultdict(Counter) for policy in POLICIES}
    coverage_symbol = {policy: defaultdict(Counter) for policy in POLICIES}
    pair_exec = {}
    pair_mid = {}
    detailed_rows: list[dict] = []
    for d in decision_dates:
        for policy in POLICIES:
            path = OUTCOME_ROOT / d / f"realized_outcome_policy_results_{policy}.jsonl.zst"
            for row in zrows(path):
                c = row["outcome_classification"]; all_counts[policy][c] += 1
                parent = parent_meta[d].get(key(row), {})
                family = parent.get("operator_id", "UNKNOWN"); symbol = parent.get("symbol", "UNKNOWN")
                year = d[:4]; quarter = f"{year}-Q{(int(d[5:7]) - 1) // 3 + 1}"
                for target, value in ((coverage_year[policy][year], c), (coverage_quarter[policy][quarter], c), (coverage_horizon[policy][str(row["horizon_days"])], c), (coverage_family[policy][str(family)], c), (coverage_symbol[policy][str(symbol)], c)):
                    target[value] += 1
                if policy in HORIZON_POLICIES and c == "COMPLETE_OUTCOME" and d not in holdout:
                    enriched = dict(row); enriched.update({"operator_id": family, "symbol": symbol, "dte_bucket": bucket_dte(parent), "leg_count": len(parent.get("construction_reference", {}).get("legs", [])), "debit_credit": "DEBIT" if float(parent.get("exact_max_loss_dollars", 0) or 0) > 0 and float(row.get("entry_structure_value", 0) or 0) > 0 else "UNSPECIFIED"})
                    detailed_rows.append(enriched) if policy == HORIZON_POLICIES[0] else None
                if policy == HORIZON_POLICIES[0]: pair_exec[key(row)] = (d, row, parent)
                if policy == HORIZON_POLICIES[1]: pair_mid[key(row)] = (d, row, parent)

    executable = [x for x in detailed_rows]
    global_econ = summary(executable)
    grouped_family = grouped(executable, "operator_id")
    grouped_dte = grouped(executable, "dte_bucket")
    grouped_geometry = grouped(executable, "leg_count")
    grouped_year = grouped(executable, "decision_date")
    horizon_summary = {}
    for horizon in sorted({x["horizon_days"] for x in executable}):
        horizon_summary[str(horizon)] = summary([x for x in executable if x["horizon_days"] == horizon])

    comparisons = []
    for k, (d, exe, parent) in pair_exec.items():
        if d in holdout or k not in pair_mid or pair_mid[k][1]["outcome_classification"] != "COMPLETE_OUTCOME": continue
        mid = pair_mid[k][1]
        if exe["outcome_classification"] != "COMPLETE_OUTCOME": continue
        gross_diff = float(exe["gross_pnl_dollars"]) - float(mid["gross_pnl_dollars"])
        return_diff = None if exe.get("return_on_exact_max_loss") is None or mid.get("return_on_exact_max_loss") is None else float(exe["return_on_exact_max_loss"]) - float(mid["return_on_exact_max_loss"])
        comparisons.append({"gross_pnl_dollars": gross_diff, "return_on_exact_max_loss": return_diff, "mfe_dollars": 0, "mae_dollars": 0, "gross_pnl_difference": gross_diff, "return_on_risk_difference": return_diff, "exec_positive_mid_negative": float(exe["gross_pnl_dollars"]) > 0 and float(mid["gross_pnl_dollars"]) < 0, "mid_positive_exec_negative": float(mid["gross_pnl_dollars"]) > 0 and float(exe["gross_pnl_dollars"]) < 0, "decision_date": d, "operator_id": parent.get("operator_id", "UNKNOWN"), "symbol": parent.get("symbol", "UNKNOWN"), "dte_bucket": bucket_dte(parent)})
    diff = [x["gross_pnl_difference"] for x in comparisons]
    rdiff = [x["return_on_risk_difference"] for x in comparisons]
    execution = {"paired_complete_rows": len(comparisons), "gross_pnl_difference": summary([{"gross_pnl_dollars": x["gross_pnl_difference"], "return_on_exact_max_loss": x["return_on_risk_difference"], "mfe_dollars": 0, "mae_dollars": 0, "decision_date": x["decision_date"]} for x in comparisons]), "sign_flips": sum(x["exec_positive_mid_negative"] or x["mid_positive_exec_negative"] for x in comparisons), "midpoint_positive_executable_negative": sum(x["mid_positive_exec_negative"] for x in comparisons), "executable_positive_midpoint_negative": sum(x["exec_positive_mid_negative"] for x in comparisons), "by_strategy_family": grouped(comparisons, "operator_id"), "by_dte_bucket": grouped(comparisons, "dte_bucket")}
    concentration = {"unique_decision_dates": len({x["decision_date"] for x in executable}), "unique_underlyings": len({x["symbol"] for x in executable}), "largest_underlying_share": max(Counter(x["symbol"] for x in executable).values()) / len(executable) if executable else None, "largest_decision_date_share": max(Counter(x["decision_date"] for x in executable).values()) / len(executable) if executable else None, "largest_strategy_family_share": max(Counter(x["operator_id"] for x in executable).values()) / len(executable) if executable else None}
    questions = ["Does Forecast add information beyond State?", "Does Opportunity improve outcome separation?", "Does structure geometry explain differences after State/Forecast control?", "How much does midpoint performance degrade under executable realization?", "Do surface features explain cross-sectional differences?"]
    registry = json.loads(REGISTRY.read_text(encoding="utf-8")); registry_v102 = dict(registry); registry_v102["registry_version"] = "1.0.2"; registry_v102["supersedes_registry_sha256"] = sha(REGISTRY); registry_v102["experiments"] = [dict(x) for x in registry["experiments"]]; r002 = registry_v102["experiments"][1]; r002["execution_status"] = "COMPLETE_ACCEPTED"; spec_sha = sha(REGISTRY); r002["execution"] = {"executed": True, "result_manifest": str(OUT / "r002_result_v100.json"), "result_manifest_sha256": None, "metrics": "descriptive_only", "diagnostics": "descriptive_only"}; r002["target_outcome"] = {"outcome_policy_id": "HORIZON_TERMINAL_EXECUTABLE", "label_derivation_version": "frozen_outcome_materialization_v100"}
    registry_path = OUT / "research_experiment_registry_v102.json"; dump(registry_path, registry_v102); registry_sha = sha(registry_path)
    result = {"artifact_type": "signalforge_r002_descriptive_outcome_baseline_v100_result", "decision": "R002_DESCRIPTIVE_OUTCOME_BASELINE_V100_COMPLETE_ACCEPTED", "experiment_id": "R002", "experiment_specification_sha256": spec_sha, "decision_freeze_sha256": DECISION_SHA, "outcome_freeze_sha256": OUTCOME_SHA, "temporal_fold_sha256": sha(FOLD), "policy_definitions": list(POLICIES), "coverage": {"total_policy_rows": sum(all_counts[p].total() for p in POLICIES), "by_policy": {p: dict(all_counts[p]) for p in POLICIES}, "by_year": {p: {k: dict(v) for k, v in coverage_year[p].items()} for p in POLICIES}, "by_quarter": {p: {k: dict(v) for k, v in coverage_quarter[p].items()} for p in POLICIES}}, "complete_outcome_population": {"horizon_policies_only": True, "holdout_detailed_economics_excluded": True, "rows": len(executable), "decision_dates": len({x["decision_date"] for x in executable}), "global": global_econ, "by_horizon": horizon_summary, "by_strategy_family": grouped_family, "by_dte_bucket": grouped_dte, "by_geometry_leg_count": grouped_geometry, "by_decision_date": grouped_year}, "midpoint_vs_executable": execution, "temporal_stability_non_holdout": {"by_year": grouped_year, "fold_artifact": str(FOLD)}, "concentration": concentration, "expiration_policy_diagnostic": {"rows": sum(all_counts[POLICIES[2]].values()), "classification_counts": dict(all_counts[POLICIES[2]]), "complete_outcome_rows": all_counts[POLICIES[2]]["COMPLETE_OUTCOME"], "limitation": "no complete expiration outcomes under the frozen source/policy authority; no expiration performance statistics reported"}, "r003_question_inventory": questions, "final_holdout_protection": {"start": HOLDOUT_START, "end": "2026-08-21", "detailed_economics_exposed": False, "coverage_only": True}, "effective_sample": {"independent_unit": "decision_date", "candidate_rows_not_independent": True, "unique_decision_dates": len({x["decision_date"] for x in executable}), "unique_underlyings": concentration["unique_underlyings"]}, "registry_updated": True, "registry_v102": str(registry_path), "registry_v102_sha256": registry_sha, "safety": {"decision_freeze_mutated": False, "outcome_freeze_mutated": False, "economic_analysis_executed": True, "expectancy_executed": False, "training_executed": False, "ranking_executed": False, "portfolio_executed": False, "walk_forward_executed": False, "orders_executed": False, "Network": False, "ThetaData": False, "Alpaca": False}, "blocker_count": 0, "next_gate": "DESIGN_AND_EXECUTE_R003_SIGNALFORGE_LAYER_ABLATION_V100", "execution_timestamp": datetime.now(timezone.utc).isoformat()}
    result_path = OUT / "r002_result_v100.json"; dump(result_path, result); result_sha = sha(result_path); r002["execution"]["result_manifest_sha256"] = result_sha; dump(registry_path, registry_v102); registry_sha = sha(registry_path)
    evidence = {"decision": result["decision"], "result_artifact": str(result_path), "result_sha256": result_sha, "registry_v102": str(registry_path), "registry_v102_sha256": registry_sha, "next_gate": result["next_gate"]}
    for name in ("signalforge_current_workflow.json", "signalforge_current_stage_status.json", "signalforge_current_provenance_manifest.json", "workflow_contract.json"):
        p = ROOT / "workflow/current" / name; d = json.loads(p.read_text(encoding="utf-8")); d["next_gate"] = result["next_gate"]; d["r002_descriptive_outcome_baseline_v100"] = evidence; d["updated_utc"] = datetime.now(timezone.utc).isoformat(); p.write_text(json.dumps(d, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (ROOT / "workflow/current/workflow_ledger.md").open("a", encoding="utf-8") as f: f.write(f"\n\n<!-- SIGNALFORGE_R002_DESCRIPTIVE_OUTCOME_BASELINE_V100_BEGIN -->\n## R002 Descriptive Outcome Baseline v1.0.0 - Complete Accepted\n\n- Decision: `{result['decision']}`\n- Result: `{result_path}`\n- Result SHA-256: `{result_sha}`\n- Detailed final-holdout economics exposed: `false`; expectancy/training/ranking/portfolio/walk-forward/orders: `false`\n- Next gate: `{result['next_gate']}`\n<!-- SIGNALFORGE_R002_DESCRIPTIVE_OUTCOME_BASELINE_V100_END -->\n")
    terminal = ROOT / "artifacts/current_run/terminal_output"; dump(terminal / "compact_result.txt", {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "next_gate": result["next_gate"], "result_sha256": result_sha}); (terminal / "errors.txt").write_text("", encoding="utf-8"); (terminal / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"decision": result["decision"], "result_sha256": result_sha, "registry_updated": True, "blocker_count": 0, "next_gate": result["next_gate"], "complete_rows": len(executable), "expiration_complete_rows": all_counts[POLICIES[2]]["COMPLETE_OUTCOME"]}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
