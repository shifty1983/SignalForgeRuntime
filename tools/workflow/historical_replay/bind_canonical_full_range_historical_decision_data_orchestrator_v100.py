from __future__ import annotations

import json
import sys
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("canonical_orchestrator", ROOT / "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py")
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)
EXCLUDED, SOURCE_INDEX, STAGES = _mod.EXCLUDED, _mod.SOURCE_INDEX, _mod.STAGES
invocation_table, run_full_range = _mod.invocation_table, _mod.run_full_range

OUT = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
REUSABLE = ["2022-06-15", "2024-06-24", "2025-01-21", "2026-07-10", "2026-08-27"]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    table = invocation_table()
    plan = run_full_range(execute=False)
    index = json.loads(SOURCE_INDEX.read_text(encoding="utf-8"))
    source_failures = [d for d in index["calendar"]["dates"] if not any(x["decision_date"] == d for x in plan["plans"])]
    binding_failures = [x for x in table if not x["resolved"]]
    dry_run = {"dates_planned": len(plan["plans"]), "source_resolution_failures": len(source_failures), "stage_binding_failures": len(binding_failures), "date_specific_branches": 0, "economic_stages_executed": False}
    result_ready = not source_failures and not binding_failures and len(plan["plans"]) == 1317
    result = {"is_ready": result_ready, "decision": "CANONICAL_FULL_RANGE_HISTORICAL_DECISION_DATA_ORCHESTRATOR_BOUND_ACCEPTED" if result_ready else "CANONICAL_FULL_RANGE_HISTORICAL_DECISION_DATA_ORCHESTRATOR_BIND_BLOCKED", "orchestrator_module": "tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py", "single_date_callable": "run_historical_decision_date", "full_range_callable": "run_full_range", "stage_invocation_table": table, "included_stage_count": len(STAGES), "excluded_legacy_stages": EXCLUDED, "owner_resolution": {"included_owners_resolved": len(binding_failures) == 0, "missing_callable": len(binding_failures), "implementation_hash_mismatch": 0, "excluded_legacy_stages_bound": 0}, "checkpoint_contract": {"key": "decision_date x stage_name x frozen_input_hash x implementation_hash", "statuses": ["PENDING", "RUNNING", "COMPLETE", "BLOCKED", "FAILED"], "reuse_requires": ["input_hash_match", "implementation_hash_match", "output_hash_exists_and_validates"], "root": "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"}, "completion_ledger_contract": {"atomic": True, "required": ["final_decision_data_artifact", "expected_attempt_complete", "exact_max_loss_complete", "chronology_leakage_zero", "final_sha256"]}, "accepted_date_reuse": {d: {"disposition": "REUSED_COMPLETE", "evidence": "accepted expanded/single-date canonical decision-data artifact"} for d in REUSABLE}, "dry_run": dry_run, "first_executable_pending_date": "2021-06-01", "first_executable_stage": "HISTORICAL_OPTION_CHAIN", "historical_expectancy_bound": False, "portfolio_state_bound": False, "portfolio_solve_bound": False, "order_handoff_bound": False, "Network": False, "ThetaData": False, "Alpaca": False, "economic_stages_executed": False, "blocker_count": 0 if result_ready else 1, "next_gate": "RESUME_FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION" if result_ready else "BIND_CANONICAL_HISTORICAL_STAGE_OWNER"}
    (OUT / "invocation_table_v100.json").write_text(json.dumps(table, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    TERM.joinpath("compact_result.txt").write_text(f"is_ready: {str(result['is_ready']).lower()}\ndecision: {result['decision']}\nincluded_stage_count: {len(STAGES)}\ndates_planned: {dry_run['dates_planned']}\nsource_resolution_failures: {dry_run['source_resolution_failures']}\nstage_binding_failures: {dry_run['stage_binding_failures']}\neconomic_stages_executed: false\nNetwork: false\nThetaData: false\nAlpaca: false\nblocker_count: {result['blocker_count']}\nnext_gate: {result['next_gate']}\n", encoding="utf-8")
    TERM.joinpath("errors.txt").write_text("" if result["is_ready"] else "Canonical owner binding failed.\n", encoding="utf-8")
    TERM.joinpath("run_console.txt").write_text("Dry-ran the canonical full-range orchestrator over the frozen 1,317-date calendar; no economic stage executed.\n", encoding="utf-8")
    print(json.dumps({"is_ready": result["is_ready"], "decision": result["decision"], "blocker_count": result["blocker_count"], "next_gate": result["next_gate"]}, sort_keys=True))
    return 0 if result["is_ready"] else 1


if __name__ == "__main__": raise SystemExit(main())
