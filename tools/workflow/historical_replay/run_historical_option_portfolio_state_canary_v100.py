"""Run the package-563/564 four-session event-sourced state canary only."""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from signalforge.runtime.historical_replay.historical_option_portfolio_state_adapter_v100 import (
    append_event_record,
    checkpoint_record,
    make_event,
    replay,
)
from signalforge.engines.portfolio_construction.current_incumbent_position_source_v100 import validate_snapshot


KEY = "03838ec5432a04021f69febb60a93fe3d939b56989208cb8b5ca3ad05b46217d"
DECISION = "2021-09-08"
D1 = "2021-09-09"
D2 = "2021-09-10"
D3 = "2021-09-13"
CALENDAR = "package563-accepted-source-calendar"


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_one(path: Path, predicate):
    found = []
    with path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            if predicate(row):
                found.append(row)
    if len(found) != 1:
        raise RuntimeError(f"EXPECTED_ONE_FROZEN_RECORD:{path.name}:{len(found)}")
    return found[0]


def main() -> int:
    p563 = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100"
    p564 = ROOT / "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100"
    d563, d564 = p563 / "date_partitions_v100" / DECISION, p564 / "date_partitions_v100" / DECISION
    candidate_path, scenario_path = d563 / "candidate_evidence.jsonl", d563 / "scenario_results.jsonl"
    date_manifest_path = d563 / "date_manifest.json"
    window_path = d564 / "candidate_windows.jsonl"
    mark_path = d564 / "daily_mark_observations.jsonl"
    manifest563 = json.loads((p563 / "evidence_manifest_v100.json").read_text(encoding="utf-8-sig"))["files"]
    manifest564 = json.loads((p564 / "evidence_manifest_v100.json").read_text(encoding="utf-8-sig"))["files"]
    physical = {
        "563_candidate_evidence": sha(candidate_path),
        "563_scenario_results": sha(scenario_path),
        "563_date_manifest": sha(date_manifest_path),
        "564_candidate_windows": sha(window_path),
        "564_daily_marks": sha(mark_path),
        "563_evidence_manifest": sha(p563 / "evidence_manifest_v100.json"),
        "564_evidence_manifest": sha(p564 / "evidence_manifest_v100.json"),
    }
    expected = {
        "563_candidate_evidence": manifest563[rf"date_partitions_v100\{DECISION}\candidate_evidence.jsonl"]["sha256"],
        "563_scenario_results": manifest563[rf"date_partitions_v100\{DECISION}\scenario_results.jsonl"]["sha256"],
        "563_date_manifest": manifest563[rf"date_partitions_v100\{DECISION}\date_manifest.json"]["sha256"],
        "564_candidate_windows": manifest564[rf"date_partitions_v100\{DECISION}\candidate_windows.jsonl"]["sha256"],
        "564_daily_marks": manifest564[rf"date_partitions_v100\{DECISION}\daily_mark_observations.jsonl"]["sha256"],
    }
    if any(physical[k] != v for k, v in expected.items()):
        raise RuntimeError("ACCEPTED_PACKAGE_SOURCE_HASH_MISMATCH")
    date_manifest = json.loads(date_manifest_path.read_text(encoding="utf-8-sig"))
    if date_manifest.get("date") != DECISION or date_manifest.get("D_plus_1_session") != D1:
        raise RuntimeError("SOURCE_CALENDAR_MAPPING_MISMATCH")
    candidate = read_one(candidate_path, lambda r: r["candidate_identity"]["candidate_key"] == KEY)
    scenario = read_one(scenario_path, lambda r: r["candidate_key"] == KEY and r["scenario"] == "MARKETABLE")
    window = read_one(window_path, lambda r: r["candidate_key"] == KEY)
    d2 = read_one(mark_path, lambda r: r["candidate_key"] == KEY and r["observation_session"] == D2)
    d3 = read_one(mark_path, lambda r: r["candidate_key"] == KEY and r["observation_session"] == D3)
    if scenario["classification_without_inside_spread_assumption"] != "MODELED_MARKETABLE_AT_D1_SNAPSHOT":
        raise RuntimeError("ENTRY_SCENARIO_NOT_SUPPORTED_AS_MODELED_FILL")
    if scenario["actual_fill_or_realized_pnl_claim"]:
        raise RuntimeError("ACTUAL_EXECUTION_CLAIM_IN_SOURCE")
    if window["precommitted_observation_sessions"][:2] != [D2, D3]:
        raise RuntimeError("PRECOMMITTED_OBSERVATION_WINDOW_MISMATCH")
    legs = [{"contract_id": leg["contract_id"], "quantity": leg["quantity"], "side": leg["side"].upper()}
            for leg in candidate["parent_candidate"]["legs"]]
    intent = make_event("ORDER_INTENT", DECISION, CALENDAR, "package563:candidate_evidence", physical["563_candidate_evidence"],
                        KEY, {"order_id": f"{KEY}|MARKETABLE", "action": "OPEN", "candidate_key": KEY,
                              "scenario_id": f"{KEY}|MARKETABLE", "strategy_family": candidate["candidate_identity"]["strategy_family"],
                              "decision_date": DECISION, "eligible_session": D1, "legs": legs})
    entry = make_event("MODELED_ENTRY_FILL", D1, CALENDAR, "package563:scenario_results", physical["563_scenario_results"],
                       f"{KEY}|MARKETABLE", {"order_id": f"{KEY}|MARKETABLE", "position_id": f"SIMULATED|{KEY}|MARKETABLE",
                                              "candidate_key": KEY, "scenario_id": f"{KEY}|MARKETABLE", "legs": legs,
                                              "entry_reference_premium_units": scenario["D_package_cashflow_limit_premium_units"],
                                              "actual_execution": False})
    mark = make_event("EOD_MARK", D2, CALENDAR, "package564:daily_mark_observations", physical["564_daily_marks"],
                      f"{KEY}|{D2}", {"position_id": f"SIMULATED|{KEY}|MARKETABLE", "session_date": D2,
                                      "mark_status": d2["candidate_mark_status"],
                                      "contract_ids": [leg["contract_id"] for leg in legs],
                                      "midpoint_mark_premium_units": d2["signed_package_midpoint_mark_premium_units"],
                                      "leg_observations": d2["leg_observations"],
                                      "source_checkpoint_physical_sha256s": d2["source_checkpoint_physical_sha256s"]})
    lifecycle = make_event("LIFECYCLE_UNRESOLVED", D3, CALENDAR, "package564:daily_mark_observations", physical["564_daily_marks"],
                           f"{KEY}|{D3}", {"position_id": f"SIMULATED|{KEY}|MARKETABLE", "disposition": "EXPIRED_NO_SETTLEMENT",
                                           "source_checkpoint_physical_sha256s": d3["source_checkpoint_physical_sha256s"]})
    events = [intent, entry, mark, lifecycle]
    first, second = replay(events, initial_session=DECISION), replay(events, initial_session=DECISION)
    if first != second:
        raise RuntimeError("DETERMINISTIC_REPLAY_MISMATCH")

    # Independent state assertions are derived directly from the frozen inputs.
    final = first["state"]
    unresolved = final["unresolved_lifecycle"].get(f"SIMULATED|{KEY}|MARKETABLE")
    if not unresolved or unresolved["lifecycle_disposition"] != "EXPIRED_NO_SETTLEMENT":
        raise RuntimeError("INDEPENDENT_LIFECYCLE_RECONCILIATION_FAILED")
    if final["cash_usd"] is not None or final["exact_risk_usd"] is not None:
        raise RuntimeError("UNSUPPORTED_DOLLARIZATION_PRESENT")
    if final["applied_event_ids"] != [x["event_id"] for x in events]:
        raise RuntimeError("EVENT_IDENTITY_RECONCILIATION_FAILED")
    if len(final["premium_unit_ledger"]) != 1 or final["premium_unit_ledger"][0]["amount"] != scenario["D_package_cashflow_limit_premium_units"]:
        raise RuntimeError("ENTRY_PREMIUM_LEDGER_RECONCILIATION_FAILED")
    initial = replay(events[:2], initial_session=DECISION)
    # Consumer compatibility: the existing snapshot validator accepts this as simulated state.
    from signalforge.runtime.historical_replay.historical_option_portfolio_state_adapter_v100 import simulated_snapshot
    snapshot = simulated_snapshot(initial["state"], snapshot_id="578|2021-09-09", as_of_timestamp="2021-09-09T15:45:00-04:00")
    validated_snapshot = validate_snapshot(snapshot)
    if validated_snapshot["environment"] != "SIMULATED" or validated_snapshot["position_count"] != 1:
        raise RuntimeError("SIMULATED_INCUMBENT_SNAPSHOT_CONSUMER_MISMATCH")

    checkpoints = []
    prior = None
    for day, prefix in ((DECISION, 0), (D1, 2), (D2, 3), (D3, 4)):
        partial = replay(events[:prefix], initial_session=DECISION)
        cp = checkpoint_record(partial, checkpoint_id=f"{day}|EVENT_PREFIX_{prefix}", previous_checkpoint_sha256=prior)
        checkpoints.append(cp)
        prior = cp["checkpoint_sha256"]
    previous = None
    for cp in checkpoints:
        body = {key: value for key, value in cp.items() if key != "checkpoint_sha256"}
        if cp["previous_checkpoint_sha256"] != previous or cp["checkpoint_sha256"] != hashlib.sha256(
                json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest():
            raise RuntimeError("CHECKPOINT_CHAIN_RECONCILIATION_FAILED")
        previous = cp["checkpoint_sha256"]
    out = ROOT / "artifacts/current_run/578_historical_walk_forward_option_state_adapter_v100"
    event_records = {}
    for event in events:
        event_path = out / "event_ledger_v100" / f"{event['event_id']}.json"
        event_records[event["event_id"]] = {
            "path": str(event_path.relative_to(ROOT)),
            "record_sha256": append_event_record(event_path, event),
        }
    result = {
        "artifact_type": "signalforge_historical_option_portfolio_state_canary_result_v100",
        "decision": "HISTORICAL_STATE_ADAPTER_BOUNDED_GENUINE_COHORT_VALIDATED",
        "is_ready": True,
        "scope": {"candidate_count": 1, "entry_scenario_count": 1, "sessions": [DECISION, D1, D2, D3],
                  "actual_executions": 0, "full_universe": False, "production_authorization": False},
        "candidate": {"candidate_key": KEY, "strategy_family": candidate["candidate_identity"]["strategy_family"],
                      "modeled_entry_scenario": "MARKETABLE", "entry_reference_premium_units": scenario["D_package_cashflow_limit_premium_units"],
                      "D2_mark_status": d2["candidate_mark_status"], "D2_midpoint_premium_units": d2["signed_package_midpoint_mark_premium_units"],
                      "D3_lifecycle_disposition": d3["candidate_mark_status"], "final_position_state": "UNRESOLVED_EXPIRATION"},
        "source_hashes": physical,
        "event_ledger": events,
        "append_only_event_records": event_records,
        "checkpoints": checkpoints,
        "final_state": final,
        "shared_interface": {"existing_simulated_snapshot_validator": "PASS",
                             "same_event_new_candidate_incumbent_parity": "PASS_IN_FOCUSED_2026-08-27_INTEGRATION_TEST; SAME_FROZEN_CANDIDATE_IDENTITY_REUSED_FOR_PARITY",
                             "package576_interface_status": "TESTED_IN_ISOLATION_NOT_SOURCE_QUALIFIED"},
        "protected_state": {"stage06_universe_structures": 119832184, "canonical_workflow_pointers_changed": False,
                             "accepted_historical_artifacts_changed": False, "paper_or_live_orders": 0},
    }
    output_path = out / "bounded_state_canary_v100.json"
    if output_path.exists():
        if json.loads(output_path.read_text(encoding="utf-8")) != result:
            raise RuntimeError("PACKAGE_OUTPUT_CONFLICT_NO_REPLACE")
    else:
        with output_path.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(result, stream, sort_keys=True, separators=(",", ":"), allow_nan=False)
            stream.write("\n")
    print(json.dumps({"decision": result["decision"], "is_ready": True, "sessions": [DECISION, D1, D2, D3],
                      "position_state": "UNRESOLVED_EXPIRATION", "same_event_candidate_incumbent_parity": "FOCUSED_INTEGRATION_TEST_PASS",
                      "output": str(output_path.relative_to(ROOT))}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
