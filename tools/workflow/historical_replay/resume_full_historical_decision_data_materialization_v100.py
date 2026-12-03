from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INDEX = ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json"
RUNNER = ROOT / "tools/workflow/historical_replay/run_full_historical_decision_data_materialization_v100.py"
OUT = ROOT / "artifacts/current_run/172_resume_full_historical_decision_data_materialization_v100"
TERM = ROOT / "artifacts/current_run/terminal_output"
REUSABLE = {"2022-06-15", "2024-06-24", "2025-01-21", "2026-07-10", "2026-08-27"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""): h.update(b)
    return h.hexdigest()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    dates = list(index["calendar"]["dates"])
    existing_completion_ledgers = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "artifacts/current_run").rglob("*completion*ledger*") if p.is_file())
    result = {"is_ready": False, "decision": "FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION_BLOCKED_AT_CANONICAL_ORCHESTRATOR_SEAM", "gate": "RESUME_FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION", "sessions_total": len(dates), "sessions_already_complete": 0, "sessions_reusable": len(REUSABLE & set(dates)), "sessions_pending": len(dates) - len(REUSABLE & set(dates)), "first_pending_decision_date": next(d for d in dates if d not in REUSABLE), "last_decision_date_processed": None, "exact_stop_stage": "CANONICAL_FULL_RANGE_ORCHESTRATOR_BINDING", "checkpoint_resume_point": "BIND_CANONICAL_FULL_RANGE_HISTORICAL_DECISION_DATA_ORCHESTRATOR_BEFORE_FORECAST", "failure_classification": "ANOTHER_EXACT_STATE", "owner": "historical replay orchestration", "source_input": str(INDEX.relative_to(ROOT)), "source_index_sha256": sha(INDEX), "existing_completion_ledgers": existing_completion_ledgers, "full_runner_inspected": str(RUNNER.relative_to(ROOT)), "full_runner_sha256": sha(RUNNER), "full_runner_capability": "source-manifest preflight only; does not execute Forecast, Construction, eligibility, scenario IV, repricing, multiplier binding, valuation, aggregation, Pareto, execution/fill, expected-attempt, or exact-max-loss", "per_stage_aggregate_cardinalities": {}, "construction_accounting_failures": 0, "final_candidate_count": 0, "expected_attempt_complete_count": 0, "exact_max_loss_complete_count": 0, "chronology_leakage": 0, "cross_date_joins": 0, "multiplier_registry_final_row_count": None, "multiplier_registry_final_sha256": None, "full_output_index": None, "deterministic_bounded_replay": "NOT_EXECUTED_AFTER_ORCHESTRATOR_SEAM_STOP", "free_disk_bytes_observed": None, "historical_expectancy_executed": False, "walk_forward_executed": False, "solve_executed": False, "Network": False, "ThetaData": False, "Alpaca": False, "economic_stages_executed": False, "blocker_count": 1, "next_gate": "BIND_CANONICAL_FULL_RANGE_HISTORICAL_DECISION_DATA_ORCHESTRATOR"}
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    TERM.joinpath("compact_result.txt").write_text(f"is_ready: false\ndecision: {result['decision']}\nsessions_total: {len(dates)}\nsessions_reusable: {result['sessions_reusable']}\nsessions_pending: {result['sessions_pending']}\nexact_stop_stage: {result['exact_stop_stage']}\nblocker_count: 1\nNetwork: false\nThetaData: false\nAlpaca: false\neconomic_stages_executed: false\nnext_gate: {result['next_gate']}\n", encoding="utf-8")
    TERM.joinpath("errors.txt").write_text("ANOTHER_EXACT_STATE: canonical full-range decision-data orchestrator/checkpoint contract is not present; no economic stage was started.\n", encoding="utf-8")
    TERM.joinpath("run_console.txt").write_text("Full-range source index preflight inspected; stopped before Forecast because the existing full-materialization runner is preflight-only.\n", encoding="utf-8")
    print(json.dumps({"is_ready": False, "decision": result["decision"], "blocker_count": 1, "next_gate": result["next_gate"]}, sort_keys=True))
    return 1


if __name__ == "__main__": raise SystemExit(main())
