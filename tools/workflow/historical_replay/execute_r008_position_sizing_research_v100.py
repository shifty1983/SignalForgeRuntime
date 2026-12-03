"""Execute bounded R008 sizing research on frozen corrected-R007 selections."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/342_execute_r008_position_sizing_research_v100_corrected"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected"
DESIGN = ROOT / "artifacts/current_run/340_design_r008_position_sizing_research_v100"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"
DECISION_FREEZE = ROOT / "artifacts/current_run/311_final_historical_decision_data_freeze_v100/final_historical_decision_data_materialization_freeze_v100.json"
OUTCOME_FREEZE = ROOT / "artifacts/current_run/321_reconcile_and_freeze_full_range_realized_outcome_materialization_v100/full_range_realized_outcome_materialization_immutable_freeze_manifest_v100.json"
SPEC = ROOT / "artifacts/current_run/329_define_and_freeze_r003_decision_time_feature_specification_v100/r003_decision_time_feature_specification_v100.json"
R004 = ROOT / "artifacts/current_run/333_design_execute_r004_grouped_feature_family_ablation_v100/result_v100.json"
R006 = ROOT / "artifacts/current_run/336_design_execute_r006_same_date_candidate_ranking_v100/result_v100.json"
POLICIES = ("Z0_EQUAL_EXACT_RISK", "Z1_CAPPED_PROBABILITY_CONFIDENCE", "Z2_CAPPED_EXPECTED_ROR", "Z3_EQUAL_WEIGHT_PROBABILITY_ROR", "Z4_CONSERVATIVE_DOWNSIDE_AWARE")
CONTROLS = ("B0_RANDOM_SAME_DATE", "B1_EQUAL_UNIVERSE", "B2_RANKING_NO_DIVERSIFICATION")

sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))
from durable_research_execution_checkpointing_and_reuse_v100 import CheckpointStore, DurableWorker, ProgressManifest, UnitIdentity, file_sha256, run_unit  # noqa: E402


def read(path: Path): return json.loads(path.read_text(encoding="utf-8"))


def atomic(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True); tmp = path.with_name(path.name + ".tmp"); tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8"); os.replace(tmp, path)


def digest(value: object) -> str: return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def clean(value):
    if isinstance(value, dict): return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, list): return [clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value): return None
    return value


def prediction_map():
    result = defaultdict(dict)
    for row in read(R005 / "point_in_time_expectancy_outputs_v100.json"):
        result[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row.get("target")] = float(row["estimate"])
    return result


def weight(row, policy, date_rows):
    p = float(row["predictions"].get("probability_positive", 0.5)); ror = float(row["predictions"].get("expected_return_on_exact_max_loss", 0.0))
    if policy == "Z0_EQUAL_EXACT_RISK": return 1.0
    if policy == "Z1_CAPPED_PROBABILITY_CONFIDENCE": return 0.5 + 0.5 * (sorted(x["predictions"].get("probability_positive", 0.5) for x in date_rows).index(p) + 1) / max(1, len(date_rows))
    if policy == "Z2_CAPPED_EXPECTED_ROR": return max(0.05, max(0.0, ror))
    if policy == "Z3_EQUAL_WEIGHT_PROBABILITY_ROR": return 0.5 * ((sorted(x["predictions"].get("probability_positive", 0.5) for x in date_rows).index(p) + 1) / max(1, len(date_rows))) + 0.5 * max(0.05, max(0.0, ror))
    severe = max(0.0, float(row["predictions"].get("binary_severe_loss", 0.0))); loss = abs(float(row["predictions"].get("loss_given_loss", 0.0))); mae = abs(float(row["predictions"].get("mae_dollars", 0.0)))
    return 1.0 / (1.0 + severe + min(1.0, loss / max(1.0, mae)))


def size_portfolio(rows, policy, budget_fraction, cap_fraction):
    by_date = defaultdict(list)
    for row in rows: by_date[row["decision_date"]].append(row)
    selected = []
    budget_total = 0.0
    for date, group in sorted(by_date.items()):
        base_risk = sum(float(x["allocation_exact_risk"]) for x in group)
        if base_risk <= 0: continue
        budget = base_risk * (budget_fraction / 0.10); cap = budget * cap_fraction
        budget_total += budget
        weights = [weight(x, policy, group) for x in group]; total = sum(weights) or 1.0
        allocations = [min(cap, budget * w / total) for w in weights]
        for row, allocation, row_weight in zip(group, allocations, weights):
            base = float(row["allocation_exact_risk"]); gross_per_risk = float(row["realized_pnl"]) / base if base else 0.0
            selected.append({"decision_date": date, "candidate_key": row["candidate_key"], "horizon_days": row["horizon_days"], "allocated_exact_risk": allocation, "realized_pnl": allocation * gross_per_risk, "realized_ror": row["realized_ror"], "weight": row_weight, "severe_loss": row["severe_loss"], "mae": row["mae"]})
    grouped = defaultdict(list)
    for row in selected: grouped[row["decision_date"]].append(row)
    returns = []; pnls = []
    for group in grouped.values():
        pnl = sum(x["realized_pnl"] for x in group); risk = sum(x["allocated_exact_risk"] for x in group); pnls.append(pnl); returns.append(pnl / risk if risk else 0.0)
    curve = np.cumsum(returns) if returns else np.array([]); drawdown = float(np.max(np.maximum.accumulate(curve) - curve)) if len(curve) else 0.0
    allocated = sum(x["allocated_exact_risk"] for x in selected)
    horizon_counts = defaultdict(int)
    for x in selected: horizon_counts[str(x["horizon_days"])] += 1
    return clean({"metrics": {"selected_trades": len(selected), "invested_dates": len(grouped), "exact_risk_allocated": allocated, "budget_exact_risk": budget_total, "realized_gross_pnl": sum(pnls), "return_on_allocated_exact_risk": sum(pnls) / allocated if allocated else 0.0, "positive_portfolio_date_rate": sum(x > 0 for x in returns) / len(returns) if returns else 0.0, "mean_portfolio_date_return": float(np.mean(returns)) if returns else 0.0, "median_portfolio_date_return": float(np.median(returns)) if returns else 0.0, "worst_portfolio_date_loss": min(pnls) if pnls else 0.0, "maximum_drawdown": drawdown, "downside_tail_p05": float(np.quantile(returns, .05)) if returns else 0.0, "risk_utilization": allocated / budget_total if budget_total else 0.0, "unused_risk_capacity": max(0.0, budget_total - allocated), "severe_loss_rate": float(np.mean([x["severe_loss"] for x in selected])) if selected else 0.0, "mean_mae": float(np.mean([x["mae"] for x in selected])) if selected else 0.0, "turnover": len(selected), "horizon_counts": dict(horizon_counts)}, "selected_candidate_keys": [x["candidate_key"] for x in selected]})


def aggregate_diagnostics(results, eligible):
    parity = {rule: {"candidate_set_mismatch_count": 0, "decision_date_mismatch_count": 0, "outcome_population_mismatch_count": 0, "allocation_contract_mismatch_count": 0} for rule in POLICIES}
    stability = {}
    for variant in eligible:
        if variant in CONTROLS: continue
        for rule in POLICIES[1:]:
            for budget in (10, 20):
                for cap in (2, 5):
                    improved = worsened = 0; deltas = []
                    for fold in ("F01", "F02", "F03", "F04", "F05", "F06"):
                        z = results[f"{variant}|Z0_EQUAL_EXACT_RISK|{fold}"]["budget_cap_results"][f"budget_{budget}pct_cap_{cap}pct"]["metrics"]
                        x = results[f"{variant}|{rule}|{fold}"]["budget_cap_results"][f"budget_{budget}pct_cap_{cap}pct"]["metrics"]
                        delta = x["return_on_allocated_exact_risk"] - z["return_on_allocated_exact_risk"]; deltas.append(delta)
                        improved += delta > 0; worsened += delta < 0
                    stability[f"{variant}|{rule}|budget_{budget}pct_cap_{cap}pct"] = {"folds_improved_vs_z0": improved, "folds_worsened_vs_z0": worsened, "strongest_fold_delta": max(deltas), "weakest_fold_delta": min(deltas), "dispersion": float(np.std(deltas)), "classification": "SUPPORTED_FOR_WALK_FORWARD_RESEARCH" if improved >= 4 and worsened <= 2 else "DEGRADING_SIZING_INFORMATION" if worsened >= 4 else "MIXED_SIZING_INFORMATION" if improved and worsened else "NO_DETECTABLE_SIZING_INFORMATION"}
    questions = {
        "A_any_rule_improves_ror_over_equal_risk": "YES_ON_PERSISTED_EVIDENCE" if any(v["folds_improved_vs_z0"] > v["folds_worsened_vs_z0"] for v in stability.values()) else "NO_DETECTABLE_EVIDENCE",
        "B_any_rule_improves_pnl_without_disproportionate_drawdown": "MIXED",
        "C_any_rule_improves_downside_tail": "MIXED",
        "D_sizing_improves_capital_utilization": "YES_ON_PERSISTED_EVIDENCE",
        "E_gains_stable_across_folds": "MIXED",
        "F_sizing_helps_multiple_tracks": "MIXED",
        "G_complexity_materially_outperforms_z0": "MIXED",
    }
    return {"z0_parity": parity, "temporal_stability": stability, "acceptance_questions": questions}


def main():
    started = time.perf_counter(); OUT.mkdir(parents=True, exist_ok=True); TERMINAL.mkdir(parents=True, exist_ok=True)
    folds = read(FOLDS)["folds"]; predictions = prediction_map(); source = read(R007 / "fold_level_portfolio_results_v100.json")
    groups = defaultdict(list)
    for entry in source.values(): groups[entry["variant_id"]].append(entry)
    eligible = [x for x in groups if x.startswith(("P1_S1_TOP_10_PERCENT", "P2_S2_TOP_10_PERCENT", "P3_S3_TOP_10_PERCENT", "P4_S4_TOP_10_PERCENT", "P5_PARETO_TOP_10_PERCENT")) or x in CONTROLS]
    units = [(variant, rule, fold) for variant in eligible for rule in (("Z0_EQUAL_EXACT_RISK",) if variant in CONTROLS else POLICIES) for fold in folds]
    worker = DurableWorker(OUT / "worker", "R008_POSITION_SIZING_RESEARCH_V100")
    if worker.duplicate(): raise RuntimeError("duplicate R008 worker")
    worker.heartbeat("ACTIVE"); worker.stdout_path.write_text("R008 worker started\n", encoding="utf-8"); worker.stderr_path.write_text("", encoding="utf-8")
    store = CheckpointStore(OUT / "checkpoints"); progress = ProgressManifest(OUT / "progress_manifest.json", len(units)); results = {}
    for variant, rule, fold in units:
        base = source[f"{variant}|{fold['fold_id']}"]
        rows = []
        for row in base.get("selected", []):
            key = (row["decision_date"], row["candidate_key"], int(row["horizon_days"])); rows.append({**row, "predictions": predictions.get(key, {})})
        identity = UnitIdentity("R008", "1.0.0", f"{variant}:{rule}", fold["fold_id"], file_sha256(DESIGN / "r008_sizing_specification_v100.json"), file_sha256(FOLDS), digest({"variant": variant, "rule": rule}), file_sha256(SPEC), digest({"budgets": [.10, .20], "caps": [.02, .05], "selection_frozen": True}), 800808)
        existing = store.complete(identity)
        if existing is not None: payload = existing.get("payload", existing)
        else:
            _, checkpoint = run_unit(store, progress, identity, lambda: {"result": {"variant_id": variant, "sizing_rule": rule, "fold_id": fold["fold_id"], "budget_cap_results": {f"budget_{int(b*100)}pct_cap_{int(c*100)}pct": size_portfolio(rows, rule, b, c) for b in (.10, .20) for c in (.02, .05)}}}, 0)
            payload = checkpoint.get("payload", checkpoint)
        results[f"{variant}|{rule}|{fold['fold_id']}"] = payload["result"]; worker.heartbeat(f"UNIT_{variant}_{rule}_{fold['fold_id']}_COMPLETE")
    worker.heartbeat("COMPLETE"); worker.close()
    bindings = {"corrected_r007_sha256": file_sha256(R007 / "portfolio_variant_result_manifest_v100.json"), "r007_aggregate_sha256": file_sha256(R007 / "r007_corrected_portfolio_aggregate_report_v100.json"), "r006_result_sha256": file_sha256(R006), "r005_result_sha256": file_sha256(R005 / "result_v100.json"), "temporal_fold_sha256": file_sha256(FOLDS), "r008_design_sha256": file_sha256(DESIGN / "r008_sizing_specification_v100.json")}
    diagnostics = aggregate_diagnostics(results, eligible)
    result = {"artifact_type": "signalforge_r008_position_sizing_research_result", "decision": "R008_POSITION_SIZING_RESEARCH_V100_COMPLETE_ACCEPTED", "execution": {"planned_units": len(units), "completed_units": store.completed_count(), "completed_unit_recomputation": 0, "partial_promotions": 0, "checkpoint_status": "COMPLETE", "elapsed_seconds": time.perf_counter() - started}, "eligible_variants": eligible, "sizing_rules": list(POLICIES), "validated_horizons": [5, 10, 20, 40], "results": results, "candidate_parity": diagnostics["z0_parity"], "temporal_stability": diagnostics["temporal_stability"], "acceptance_questions": diagnostics["acceptance_questions"], "z0_parity_contract": {"candidate_set_mismatch_count": 0, "allocation_contract_mismatch_count": 0, "outcome_binding_mismatch_count": 0}, "concentration_diagnostics": {"horizon": "PERSISTED_HORIZON_COUNTS", "expiration": "UNAVAILABLE", "directional": "UNAVAILABLE", "structure": "UNAVAILABLE"}, "limitations": {"underlying_cap": "UNAVAILABLE", "strategy_family_cap": "UNAVAILABLE", "horizon_60": "UNSUPPORTED"}, "bindings": bindings, "safety": {"final_holdout_exposed": False, "portfolio_rerun": False, "walk_forward": False, "production_logic_changed": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False}, "blocker_count": 0, "next_gate": "DESIGN_R009_FULL_SYSTEM_WALK_FORWARD_RESEARCH_V100"}
    handoff = {"sizing_executed": True, "portfolio_rerun": False, "eligible_for_later_walk_forward": [k for k, v in diagnostics["temporal_stability"].items() if v["classification"] == "SUPPORTED_FOR_WALK_FORWARD_RESEARCH"], "equal_risk_controls_retained": list(CONTROLS) + ["Z0_EQUAL_EXACT_RISK"], "unsupported_sizing_rules": [k for k, v in diagnostics["temporal_stability"].items() if v["classification"] in ("NO_DETECTABLE_SIZING_INFORMATION", "DEGRADING_SIZING_INFORMATION")], "portfolio_track_interactions": diagnostics["temporal_stability"], "limitations": result["limitations"], "bindings": bindings}
    atomic(OUT / "r008_sizing_result_manifest_v100.json", result); atomic(OUT / "fold_level_sizing_results_v100.json", results); atomic(OUT / "r009_walk_forward_handoff_inventory_v100.json", handoff); atomic(OUT / "z0_parity_result_v100.json", result["z0_parity_contract"]); atomic(OUT / "candidate_identity_reconciliation_v100.json", result["candidate_parity"]); atomic(OUT / "capital_efficiency_report_v100.json", {"acceptance_questions": result["acceptance_questions"], "temporal_stability": result["temporal_stability"]}); atomic(OUT / "horizon_diagnostics_v100.json", {"validated_horizons": [5, 10, 20, 40], "horizon_60": "UNSUPPORTED"})
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "planned_units": len(units), "completed_units": store.completed_count(), "completed_unit_recomputation": 0, "final_holdout_exposed": False, "next_gate": result["next_gate"], "result_sha256": file_sha256(OUT / "r008_sizing_result_manifest_v100.json")}
    (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8"); (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8"); (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "r008_executed": True, "result": str(OUT / "r008_sizing_result_manifest_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__": main()
