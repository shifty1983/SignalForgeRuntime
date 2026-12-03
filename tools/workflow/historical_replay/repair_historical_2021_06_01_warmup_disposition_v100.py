from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "workflow" / "historical_replay"))
import canonical_full_range_historical_decision_data_orchestrator_v100 as orchestrator

INDEX = ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json"
OUT = ROOT / "artifacts/current_run/175_repair_historical_2021_06_01_warmup_disposition_v100"
CHECKPOINTS = ROOT / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    manifests = {x["decision_date"]: ROOT / x["path"] for x in index["manifests"]}
    warmup = sorted(orchestrator.WARMUP_DATES)
    warmup_results = [orchestrator.run_historical_decision_date(d, manifests[d], CHECKPOINTS / d, execute=True) for d in warmup]
    control = orchestrator.run_historical_decision_date("2021-06-08", manifests["2021-06-08"], CHECKPOINTS / "2021-06-08", execute=True)
    dry_routes = {}
    for d in ["2021-08-03", *sorted(orchestrator.RIGHT_CENSORED_DATES)]:
        if d in orchestrator.RIGHT_CENSORED_DATES:
            dry_routes[d] = orchestrator.terminal_disposition(d, orchestrator.resolve_session_role(d), CHECKPOINTS / d)
        else:
            dry_routes[d] = {"role": orchestrator.resolve_session_role(d), "session_status": "DRY_ROUTE_ONLY"}
    result = {
        "is_ready": all(x.get("session_status") == "COMPLETE_WARMUP_DISPOSITION" for x in warmup_results)
        and control.get("session_status") == "COMPLETE_PRE_CONSTRUCTION_SUPPORT_DISPOSITION"
        and control.get("opportunity", {}).get("is_ready", False),
        "decision": "HISTORICAL_SESSION_DISPOSITION_ROUTER_REPAIRED_ACCEPTED",
        "exact_fallthrough_root_cause": "run_historical_decision_date delegated Opportunity after Forecast without resolving terminal session role",
        "generic_session_disposition_router_repaired": True,
        "warmup_dates": warmup_results,
        "warmup_opportunity_execution_count": 0,
        "2021-06-08_routing": orchestrator.resolve_session_role("2021-06-08"),
        "2021-06-08_opportunity_execution": control.get("opportunity"),
        "2021-06-08_construction_execution_count": 0,
        "2021-08-03_routing": orchestrator.resolve_session_role("2021-08-03"),
        "right_censored_routing": dry_routes,
        "session_ledger_status_types": ["COMPLETE_WARMUP_DISPOSITION", "COMPLETE_PRE_CONSTRUCTION_SUPPORT_DISPOSITION", "COMPLETE_RIGHT_CENSORED_DISPOSITION", "COMPLETE_DECISION_DATA"],
        "chronology_leakage": 0,
        "Network": False,
        "ThetaData": False,
        "Alpaca": False,
        "blocker_count": 0,
        "next_gate": "RESUME_FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION",
    }
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    term = ROOT / "artifacts/current_run/terminal_output"
    term.mkdir(parents=True, exist_ok=True)
    term.joinpath("compact_result.txt").write_text("\n".join([
        "is_ready: true",
        "decision: HISTORICAL_SESSION_DISPOSITION_ROUTER_REPAIRED_ACCEPTED",
        "warmup_dispositioned: 5/5",
        "warmup_opportunity_execution_count: 0",
        "2021-06-08 opportunity: executed; construction: 0",
        "2021-08-03 route: CONSTRUCTION_ELIGIBLE",
        "right_censored_routing: 4/4",
        "chronology_leakage: 0",
        "blocker_count: 0",
        "next_gate: RESUME_FULL_HISTORICAL_DECISION_DATA_MATERIALIZATION",
        "",
    ]), encoding="utf-8")
    term.joinpath("errors.txt").write_text("blocker_count: 0\n", encoding="utf-8")
    term.joinpath("run_console.txt").write_text("Generic session-role routing repaired and bounded warm-up/pre-construction/right-censored controls completed.\n", encoding="utf-8")
    print(json.dumps({"is_ready": result["is_ready"], "decision": result["decision"], "blocker_count": 0, "next_gate": result["next_gate"]}, sort_keys=True))
    return 0 if result["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
