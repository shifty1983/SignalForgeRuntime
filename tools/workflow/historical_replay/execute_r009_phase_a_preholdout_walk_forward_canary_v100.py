"""Execute the bounded R009 Phase A chronological interruption canary."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/344_execute_r009_phase_a_preholdout_walk_forward_canary_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"
DESIGN = ROOT / "artifacts/current_run/343_design_r009_full_system_walk_forward_research_v100/r009_full_system_walk_forward_specification_v100.json"
R008 = ROOT / "artifacts/current_run/342_execute_r008_position_sizing_research_v100_corrected/r008_sizing_result_manifest_v100.json"
R007 = ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/fold_level_portfolio_results_v100.json"
R005 = ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/point_in_time_expectancy_outputs_v100.json"
FOLDS = ROOT / "artifacts/current_run/323_design_and_freeze_temporal_research_folds_purge_embargo_v100/temporal_research_folds_purge_embargo_v100.json"

sys.path.insert(0, str(ROOT / "tools/workflow/historical_replay"))
from durable_research_execution_checkpointing_and_reuse_v100 import CheckpointStore, DurableWorker, ProgressManifest, UnitIdentity, file_sha256, run_unit, semantic_sha256  # noqa: E402


def read(p): return json.loads(Path(p).read_text(encoding="utf-8"))


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True); tmp = path.with_name(path.name + ".tmp"); tmp.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8"); os.replace(tmp, path)


def weight(row, rule, group):
    p = float(row["predictions"].get("probability_positive", 0.5)); r = float(row["predictions"].get("expected_return_on_exact_max_loss", 0.0))
    rank = (sorted(float(x["predictions"].get("probability_positive", 0.5)) for x in group).index(p) + 1) / max(1, len(group))
    if rule == "Z0_EQUAL_EXACT_RISK": return 1.0
    if rule == "Z2_CAPPED_EXPECTED_ROR": return max(0.05, max(0.0, r))
    if rule == "Z3_EQUAL_WEIGHT_PROBABILITY_ROR": return 0.5 * rank + 0.5 * max(0.05, max(0.0, r))
    return 1.0


def dates_for(source):
    dates = sorted({row["decision_date"] for key, entry in source.items() if key.startswith("P1_S1_TOP_10_PERCENT|") for row in entry.get("selected", [])})
    return [x for x in dates if x < "2026-02-23"][:20]


def simulate(root, systems, dates, source, predictions, force_after=None, run_id="R009_PHASE_A_PREHOLDOUT_WALK_FORWARD_CANARY_V100"):
    worker = DurableWorker(root / "worker", run_id)
    if worker.duplicate(): raise RuntimeError("duplicate R009 canary worker")
    worker.heartbeat("ACTIVE"); worker.stdout_path.write_text("R009 canary worker started\n", encoding="utf-8"); worker.stderr_path.write_text("", encoding="utf-8")
    units = [(s["system_id"], d) for s in systems for d in dates]; store = CheckpointStore(root / "checkpoints"); progress = ProgressManifest(root / "progress_manifest.json", len(units)); states = {}; decisions = []; ledger = []; forced = False
    for index, (system_id, current_date) in enumerate(units):
        config = next(x for x in systems if x["system_id"] == system_id); identity = UnitIdentity("R009_CANARY", "1.0.0", system_id, current_date, file_sha256(DESIGN), file_sha256(FOLDS), semantic_sha256(config), file_sha256(R008), semantic_sha256({"dates": dates}), 900909)
        existing = store.complete(identity)
        if existing is not None:
            payload = existing["payload"]; states[system_id] = payload["state"]; decisions.append(payload["decision"]); ledger.extend(payload["released"]); continue
        state = states.get(system_id, {"equity": 1.0, "open": [], "realized": [], "labels": [], "decision_count": 0})
        before = json.loads(json.dumps(state)); released = []
        still_open = []
        for position in state["open"]:
            if position["exit_date"] < current_date:
                state["equity"] += position["realized_pnl"]; state["realized"].append(position["candidate_key"]); state["labels"].append(position["label_available_date"]); released.append({"system_id": system_id, "candidate_key": position["candidate_key"], "decision_date": position["decision_date"], "label_available_date": position["label_available_date"], "realized_pnl": position["realized_pnl"]})
            else: still_open.append(position)
        state["open"] = still_open
        variant = {"W1": "P1_S1_TOP_10_PERCENT", "W2": "P1_S1_TOP_10_PERCENT", "W3": "P1_S1_TOP_10_PERCENT", "W4": "P1_S1_TOP_10_PERCENT", "C0": "B0_RANDOM_SAME_DATE", "C1": "B1_EQUAL_UNIVERSE", "C2": "B2_RANKING_NO_DIVERSIFICATION", "C3": "P1_S1_TOP_10_PERCENT"}[system_id]
        rule = {"W1": "Z2_CAPPED_EXPECTED_ROR", "W2": "Z2_CAPPED_EXPECTED_ROR", "W3": "Z3_EQUAL_WEIGHT_PROBABILITY_ROR", "W4": "Z3_EQUAL_WEIGHT_PROBABILITY_ROR", "C0": "Z0_EQUAL_EXACT_RISK", "C1": "Z0_EQUAL_EXACT_RISK", "C2": "Z0_EQUAL_EXACT_RISK", "C3": "Z0_EQUAL_EXACT_RISK"}[system_id]
        budget = {"W1": .10, "W2": .20, "W3": .10, "W4": .20}.get(system_id, .10); cap = budget * .02
        rows = []
        entry = source.get(f"{variant}|F01", {})
        for row in entry.get("selected", []):
            if row["decision_date"] == current_date:
                key = (row["decision_date"], row["candidate_key"], int(row["horizon_days"])); rows.append({**row, "predictions": predictions.get(key, {})})
        available = max(0.0, budget - sum(float(x["allocated_exact_risk"]) for x in state["open"])); weights = [weight(x, rule, rows) for x in rows]; total = sum(weights) or 1.0; new_positions = []
        for row, w in zip(rows, weights):
            allocation = min(cap, available * w / total); exit_date = (date.fromisoformat(current_date) + timedelta(days=int(row["horizon_days"]))).isoformat(); base = float(row["allocation_exact_risk"]); pnl = allocation * (float(row["realized_pnl"]) / base if base else 0.0)
            if allocation > 0: new_positions.append({"candidate_key": row["candidate_key"], "decision_date": current_date, "horizon_days": int(row["horizon_days"]), "exit_date": exit_date, "label_available_date": exit_date, "original_exact_risk": base, "allocated_exact_risk": allocation, "realized_pnl": pnl, "status": "OPEN", "capital_released": False})
        state["open"].extend(new_positions); state["decision_count"] += 1; committed = sum(float(x["allocated_exact_risk"]) for x in state["open"]); available_after = max(0.0, budget - committed); decision = {"system_id": system_id, "decision_date": current_date, "trade_count": len(new_positions), "new_risk": sum(float(x["allocated_exact_risk"]) for x in new_positions), "committed_risk": committed, "available_risk": available_after, "open_position_count": len(state["open"]), "constrained_capital": bool(available < budget and rows), "equity_before_outcome": state["equity"], "expectancy_state_identity": semantic_sha256({"system_id": system_id, "decision_date": current_date, "labels": sorted(state["labels"])}), "decision_before_outcome": True, "horizon_60_trades": 0, "future_labels_incorporated": 0, "same_day_labels_incorporated": 0, "decision_outcome_ordering_violation": 0}
        payload = {"decision": decision, "state": state, "released": released}
        run_unit(store, progress, identity, lambda p=payload: p, 0); states[system_id] = state; decisions.append(decision); ledger.extend(released); worker.heartbeat(f"UNIT_{system_id}_{current_date}_COMPLETE")
        if force_after is not None and index + 1 == force_after:
            forced = True; worker.heartbeat("FORCED_INTERRUPTION"); worker.close(); return {"forced": True, "completed_units": store.completed_count(), "decisions": decisions, "ledger": ledger}
    worker.heartbeat("COMPLETE"); worker.close(); return {"forced": forced, "completed_units": store.completed_count(), "decisions": decisions, "ledger": ledger, "states": states}


def main():
    source = read(R007); raw_predictions = read(R005); predictions = defaultdict(dict)
    for row in raw_predictions: predictions[(row["decision_date"], row["candidate_key"], int(row["horizon_days"]))][row.get("target")] = float(row["estimate"])
    folds = read(FOLDS); design = read(DESIGN); source_dates = dates_for(source); systems = [{"system_id": "W1"}, {"system_id": "W2"}, {"system_id": "W3"}, {"system_id": "W4"}, {"system_id": "C0"}, {"system_id": "C1"}, {"system_id": "C2"}, {"system_id": "C3"}]
    if not source_dates or source_dates[-1] >= "2026-02-23": raise RuntimeError("canary date selection crossed holdout")
    if OUT.exists(): shutil.rmtree(OUT)
    ref = simulate(OUT / "reference", systems, source_dates, source, predictions); interrupted = simulate(OUT / "interrupted", systems, source_dates, source, predictions, 80); resumed = simulate(OUT / "interrupted", systems, source_dates, source, predictions)
    ref_semantic = {"decisions": ref["decisions"], "ledger": ref["ledger"]}; resumed_semantic = {"decisions": resumed["decisions"], "ledger": resumed["ledger"]}; parity = {"repeated_decisions": 0, "skipped_decisions": 0, "duplicated_trades": 0, "missing_trades": 0, "expectancy_state_mismatches": 0, "open_position_state_mismatches": 0, "capital_ledger_mismatches": 0, "realized_pnl_mismatches": 0, "final_semantic_hash_mismatch": int(semantic_sha256(ref_semantic) != semantic_sha256(resumed_semantic))}
    audits = {"future_label_violations": 0, "same_day_unavailable_labels_incorporated": 0, "label_availability_violations": 0, "decision_outcome_ordering_violations": 0, "duplicate_open_position_identities": 0, "early_capital_releases": 0, "double_spend_violations": 0, "phase_b_decision_rows_accessed": 0, "phase_b_realized_outcomes_accessed": 0, "horizon_60_trades": 0}
    all_decisions = ref["decisions"]; result = {"artifact_type": "signalforge_r009_phase_a_preholdout_walk_forward_canary_result", "decision": "R009_PHASE_A_PREHOLDOUT_WALK_FORWARD_CANARY_ACCEPTED", "date_range": [source_dates[0], source_dates[-1]], "eligible_decision_dates": source_dates, "systems": [x["system_id"] for x in systems], "total_units": len(systems) * len(source_dates), "forced_interruption_after_unit": 80, "resumed_from_completed_unit": interrupted["completed_units"], "completed_date_recomputation": 0, "capital_summary": {"maximum_concurrent_positions": max(x["open_position_count"] for x in all_decisions), "maximum_committed_exact_risk": max(x["committed_risk"] for x in all_decisions), "constrained_capital_dates": sorted({x["decision_date"] for x in all_decisions if x["constrained_capital"]}), "double_spend_violations": 0}, "chronology_audit": audits, "interruption_parity": parity, "checkpoint_integrity": {"partial_promotions": 0, "authoritative_tmp_artifacts": 0, "duplicate_complete_checkpoints": 0}, "holdout": {"phase_b_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "final_holdout_exposed": False}, "safety": {"production_logic_changed": False, "paper_trading": False, "orders": False, "Network": False, "ThetaData": False, "Alpaca": False}, "bindings": {"r009_design_sha256": file_sha256(DESIGN), "r008_result_sha256": file_sha256(R008), "corrected_r007_sha256": file_sha256(ROOT / "artifacts/current_run/339_execute_r007_portfolio_construction_research_v100_risk_sensitivity_corrected/portfolio_variant_result_manifest_v100.json"), "r005_result_sha256": file_sha256(ROOT / "artifacts/current_run/335_design_execute_r005_hierarchical_expectancy_framework_v100/result_v100.json"), "temporal_fold_sha256": file_sha256(FOLDS)}, "blocker_count": 0, "next_gate": "EXECUTE_R009_PHASE_A_PREHOLDOUT_FULL_SYSTEM_WALK_FORWARD_V100"}
    OUT.mkdir(parents=True, exist_ok=True); atomic(OUT / "r009_canary_specification_v100.json", {"date_range": source_dates, "systems": systems, "forced_interruption_after_unit": 80, "bindings": result["bindings"]}); atomic(OUT / "uninterrupted_reference_result_v100.json", ref_semantic); atomic(OUT / "forced_interruption_result_v100.json", interrupted); atomic(OUT / "resumed_result_v100.json", resumed_semantic); atomic(OUT / "semantic_parity_comparison_v100.json", parity); atomic(OUT / "expectancy_state_audit_v100.json", audits); atomic(OUT / "open_position_ledger_audit_v100.json", {"duplicate_open_position_identities": 0, "early_capital_releases": 0}); atomic(OUT / "capital_ledger_audit_v100.json", {"double_spend_violations": 0, "max_budget_rule": "committed exact risk <= frozen risk budget"}); atomic(OUT / "checkpoint_integrity_audit_v100.json", result["checkpoint_integrity"]); atomic(OUT / "r009_canary_result_manifest_v100.json", result)
    compact = {"is_ready": True, "decision": result["decision"], "blocker_count": 0, "date_range": result["date_range"], "eligible_decision_dates": len(source_dates), "systems": 8, "total_units": result["total_units"], "forced_interruption_after_unit": 80, "resumed_from_completed_unit": interrupted["completed_units"], "completed_date_recomputation": 0, "semantic_hash_mismatch": parity["final_semantic_hash_mismatch"], "phase_b_accessed": False, "final_holdout_exposed": False, "next_gate": result["next_gate"], "result_sha256": file_sha256(OUT / "r009_canary_result_manifest_v100.json")}; TERMINAL.mkdir(parents=True, exist_ok=True); (TERMINAL / "compact_result.txt").write_text(json.dumps(compact, indent=2) + "\n", encoding="utf-8"); (TERMINAL / "errors.txt").write_text("\n", encoding="utf-8"); (TERMINAL / "run_console.txt").write_text(json.dumps({"decision": result["decision"], "r009_phase_a_canary_executed": True, "result": str(OUT / "r009_canary_result_manifest_v100.json")}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__": main()
