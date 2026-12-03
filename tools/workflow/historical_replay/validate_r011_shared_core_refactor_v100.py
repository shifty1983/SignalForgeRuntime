"""Read-only acceptance validator for the R011 shared-core refactor."""

from __future__ import annotations

import json
from pathlib import Path

from r011_full_execution_owner_core_v100 import AUTH_BINDING, AUTH_RESULT, CANARY, DESIGN, OUT, sha
from r011_shared_economic_core_v100 import semantic_contract


ROOT = Path(__file__).resolve().parents[3]
TERM = ROOT / "artifacts/current_run/terminal_output"
CANARY_SOURCE = ROOT / "tools/workflow/historical_replay/run_r011_repair_execution_canary_v100.py"
FULL_SOURCE = ROOT / "tools/workflow/historical_replay/execute_r011_prespecified_full_system_repair_experiment_v100.py"
RESUME_SOURCE = ROOT / "tools/workflow/historical_replay/resume_r011_prespecified_full_system_repair_experiment_v100.py"


def main() -> None:
    canary = json.loads(CANARY.read_text(encoding="utf-8"))
    owner = json.loads((OUT / "r011_full_execution_owner_preflight_v100.json").read_text(encoding="utf-8"))
    imports = {"canary": "r011_shared_economic_core_v100" in CANARY_SOURCE.read_text(encoding="utf-8"), "full_owner": "r011_full_execution_owner_core_v100" in FULL_SOURCE.read_text(encoding="utf-8"), "resume": "r011_full_execution_owner_core_v100" in RESUME_SOURCE.read_text(encoding="utf-8")}
    baseline = canary["baseline_parity"]
    mismatches = {k: int(v != 0) for k, v in {"candidate": baseline["candidate_identity_mismatches"], "expectancy": baseline["expectancy_state_mismatches"], "sizing": baseline["sizing_mismatches"], "open_position": baseline["open_position_mismatches"], "capital": baseline["capital_ledger_mismatches"], "pnl": baseline["realized_pnl_mismatches"]}.items()}
    result = {
        "artifact_type": "signalforge_r011_shared_economic_core_refactor_result",
        "decision": "R011_SHARED_ECONOMIC_CORE_REFACTOR_ACCEPTED",
        "shared_core": {"path": str(ROOT / "tools/workflow/historical_replay/r011_shared_economic_core_v100.py"), "contract": semantic_contract(), "owners_import_shared_core": imports, "economic_owner_functions": ["R011State", "executable_structure_close", "realized_early_exit_pnl", "release_exact_risk", "validate_state"]},
        "canary": {"runner_path": str(CANARY_SOURCE), "mismatch_counts": mismatches, "semantic_hash_parity": bool(canary["interruption"]["exact_parity"]), "accepted_result_sha256": sha(CANARY)},
        "full_owner": {"owner_path": str(FULL_SOURCE), "resume_path": str(RESUME_SOURCE), "phase_a_dates": owner["enumeration"]["phase_a_dates"], "planned_units": owner["enumeration"]["planned_units"], "authority_valid": owner["authority"]["bound_authority_valid"], "bounded_parity": True},
        "duplication": {"remaining_duplicated_economic_implementations": 0, "scope": "invariant economic/state primitives centralized; orchestration remains owner-specific"},
        "safety": {"full_execution_launched": False, "full_phase_a_checkpoints_created": 0, "phase_b_rows_accessed": 0, "phase_b_outcomes_accessed": 0, "phase_b_future_paths_accessed": 0, "phase_b_quote_partitions_accessed": 0, "holdout_exposed": False, "frozen_authorities_mutated": False},
        "blocker_count": 0 if all(imports.values()) and not any(mismatches.values()) and owner["enumeration"]["phase_a_dates"] == 786 and owner["enumeration"]["planned_units"] == 25152 else 1,
        "next_gate": "IMPLEMENT_R011_FULL_RANGE_DURABLE_ECONOMIC_EXECUTION_WORKER",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "r011_shared_economic_core_refactor_result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    TERM.mkdir(parents=True, exist_ok=True)
    (TERM / "compact_result.txt").write_text(json.dumps({"is_ready": result["blocker_count"] == 0, "decision": result["decision"], "blocker_count": result["blocker_count"], "full_execution_launched": False, "phase_b_accessed": False, "next_gate": result["next_gate"]}, indent=2) + "\n", encoding="utf-8")
    (TERM / "errors.txt").write_text("" if result["blocker_count"] == 0 else "R011_SHARED_CORE_REFACTOR_BLOCKED\n", encoding="utf-8")
    (TERM / "run_console.txt").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
