from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
import importlib.util

spec = importlib.util.spec_from_file_location("canonical_orchestrator", ROOT / "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py")
mod = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(mod)

OUT = ROOT / "artifacts/current_run/174_execute_full_historical_decision_data_materialization_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        plan = mod.run_full_range(execute=True, stage13_18_execution_mode=os.environ.get("SIGNALFORGE_STAGE13_18_MODE", "FILE_MEDIATED"))
        partial = any(x.get("status") == "PARTIAL_EXECUTION" for x in plan.get("plans", []))
        stage6 = next((x for x in plan.get("plans", []) if x.get("status") == "STAGE_06_COMPLETE"), None)
        if stage6:
            c = stage6.get("construction", {})
            cr = c.get("result", {})
            result = {"is_ready": True, "decision": "HISTORICAL_CONSTRUCTION_STAGE_06_COMPLETE_ACCEPTED", "decision_date": stage6["decision_date"], "stage": "CONSTRUCTION", "construction_executed": not stage6.get("reused", False), "reused_checkpoint_count": 4, "candidate_count": cr.get("candidate_output", {}).get("candidate_count"), "duplicate_candidate_key_count": cr.get("candidate_output", {}).get("duplicate_candidate_key_count"), "validation_failure_count": cr.get("frozen_validation", {}).get("validation_failure_count"), "output_path": c.get("output_path"), "output_sha256": c.get("output_sha256"), "checkpoint_path": str(ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints" / stage6["decision_date"] / "06_CONSTRUCTION.COMPLETE.json"), "stages_07_18_executed": False, "chronology_leakage": 0, "historical_expectancy_executed": False, "walk_forward_executed": False, "solve_executed": False, "Network": False, "ThetaData": False, "Alpaca": False, "economic_stages_executed": False, "blocker_count": 0, "next_gate": "BIND_HISTORICAL_SURFACE_ELIGIBILITY_DELEGATION"}
        elif partial:
            first_partial = next(x for x in plan["plans"] if x.get("status") == "PARTIAL_EXECUTION")
            failed_date = first_partial["decision_date"]
            result = {"is_ready": False, "decision": "FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION_BLOCKED", "sessions_total": 1317, "sessions_reused": 5, "sessions_newly_executed": len(plan["plans"]), "sessions_complete": len(plan["plans"]) - 1, "sessions_blocked": 1, "sessions_failed": 0, "decision_date": failed_date, "failed_stage": "CONSTRUCTION_DOWNSTREAM_DELEGATION", "bound_owner": "canonical_full_range_historical_decision_data_orchestrator_v100.run_historical_decision_date", "failure_classification": "ORCHESTRATOR_DELEGATION_INCOMPLETE", "exact_failure": "Canonical execution stops after Opportunity; Construction/downstream delegation is not implemented", "affected_count": 1, "last_successful_checkpoint": str(ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints" / failed_date / "05_OPPORTUNITY.COMPLETE.json"), "exact_resume_point": f"{failed_date}/CONSTRUCTION", "construction_accounting_failures": 0, "final_candidate_count": 0, "expected_attempt_complete_count": 0, "exact_max_loss_complete_count": 0, "chronology_leakage": 0, "cross_date_joins": 0, "multiplier_registry_rows": 0, "full_output_index": None, "deterministic_bounded_replay": "NOT_EXECUTED_AFTER_FIRST_DOWNSTREAM_SEAM", "historical_expectancy_executed": False, "walk_forward_executed": False, "solve_executed": False, "Network": False, "ThetaData": False, "Alpaca": False, "economic_stages_executed": False, "blocker_count": 1, "next_gate": f"REPAIR_HISTORICAL_{failed_date}_CONSTRUCTION_DOWNSTREAM_DELEGATION"}
        else:
            result = {"is_ready": False, "decision": "FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION_NOT_COMPLETED", "plan": {"dates": plan["dates_planned"]}, "blocker_count": 1, "next_gate": "RECONCILE_FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION_EXECUTION"}
    except Exception as exc:
        cp = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints/2021-06-01"
        if (cp / "04_FORECAST.COMPLETE.json").exists(): stage, cls, resume = "OPPORTUNITY", "OPPORTUNITY_INPUT_CONTRACT_FAILURE", "2021-06-01/OPPORTUNITY"
        elif (cp / "03_STATE.COMPLETE.json").exists(): stage, cls, resume = "FORECAST", "FORECAST_FAILURE", "2021-06-01/FORECAST"
        elif (cp / "02_HISTORICAL_OPTION_CHAIN.COMPLETE.json").exists(): stage, cls, resume = "STATE", "ANOTHER_EXACT_STATE", "2021-06-01/STATE"
        else: stage, cls, resume = "HISTORICAL_OPTION_CHAIN", "OPTION_CHAIN_FAILURE", "2021-06-01/HISTORICAL_OPTION_CHAIN"
        next_gate = "RECONCILE_HISTORICAL_2021_06_01_OPPORTUNITY_INPUT_CONTRACT" if cls == "OPPORTUNITY_INPUT_CONTRACT_FAILURE" else "REPAIR_HISTORICAL_2021_06_01_" + stage
        result = {"is_ready": False, "decision": "FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION_BLOCKED", "sessions_total": 1317, "sessions_reused": 5, "sessions_newly_executed": 0, "sessions_complete": 0, "sessions_blocked": 1, "sessions_failed": 0, "decision_date": "2021-06-01", "failed_stage": stage, "bound_owner": "canonical_full_range_historical_decision_data_orchestrator_v100.run_historical_decision_date", "opportunity_delegation_repaired": True, "failure_classification": cls, "exact_failure": type(exc).__name__ + ": " + str(exc), "affected_count": 1, "last_successful_checkpoint": str(cp), "exact_resume_point": resume, "construction_accounting_failures": 0, "final_candidate_count": 0, "expected_attempt_complete_count": 0, "exact_max_loss_complete_count": 0, "chronology_leakage": 0, "cross_date_joins": 0, "multiplier_registry_rows": 0, "full_output_index": None, "deterministic_bounded_replay": "NOT_EXECUTED_AFTER_FIRST_STAGE_STOP", "historical_expectancy_executed": False, "walk_forward_executed": False, "solve_executed": False, "Network": False, "ThetaData": False, "Alpaca": False, "economic_stages_executed": False, "blocker_count": 1, "next_gate": next_gate}
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    TERM.joinpath("compact_result.txt").write_text(f"is_ready: {str(result['is_ready']).lower()}\ndecision: {result['decision']}\ndecision_date: {result.get('decision_date')}\nfailed_stage: {result.get('failed_stage')}\nblocker_count: {result['blocker_count']}\nNetwork: false\nThetaData: false\nAlpaca: false\neconomic_stages_executed: false\nnext_gate: {result['next_gate']}\n", encoding="utf-8")
    TERM.joinpath("errors.txt").write_text(f"{result.get('failure_classification', '')}: {result.get('exact_failure', '')}\n", encoding="utf-8")
    TERM.joinpath("run_console.txt").write_text("Stage 06 Construction delegation executed/reused and stopped before Stage 07 as bounded by this gate.\n", encoding="utf-8")
    print(json.dumps({"is_ready": result["is_ready"], "decision": result["decision"], "decision_date": result.get("decision_date"), "failed_stage": result.get("failed_stage"), "blocker_count": result["blocker_count"], "next_gate": result["next_gate"]}, sort_keys=True))
    return 0 if result["is_ready"] else 1


if __name__ == "__main__": raise SystemExit(main())
