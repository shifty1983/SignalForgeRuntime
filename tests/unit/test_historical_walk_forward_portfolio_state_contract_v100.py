"""Bounded state-mechanics trace using accepted, frozen research evidence only."""
from __future__ import annotations

from datetime import date
import copy
import hashlib
import json
import os
from pathlib import Path
import uuid


ROOT = Path(__file__).resolve().parents[2]
KEY = "03838ec5432a04021f69febb60a93fe3d939b56989208cb8b5ca3ad05b46217d"
DECISION = "2021-09-08"
D1 = "2021-09-09"
D2 = "2021-09-10"
D3 = "2021-09-13"


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _find(path: Path, predicate):
    found = []
    with path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            if predicate(row):
                found.append(row)
    return found


def _trace():
    p563 = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/date_partitions_v100/2021-09-08"
    p564 = ROOT / "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100/date_partitions_v100/2021-09-08"
    candidate_path = p563 / "candidate_evidence.jsonl"
    scenario_path = p563 / "scenario_results.jsonl"
    window_path = p564 / "candidate_windows.jsonl"
    daily_path = p564 / "daily_mark_observations.jsonl"
    tracks_path = p564 / "scenario_value_tracks.jsonl"
    manifest563_path = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/evidence_manifest_v100.json"
    manifest564_path = ROOT / "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100/evidence_manifest_v100.json"

    candidates = _find(candidate_path, lambda r: r["candidate_identity"]["candidate_key"] == KEY)
    entries = _find(scenario_path, lambda r: r["candidate_key"] == KEY and r["scenario"] == "MARKETABLE")
    windows = _find(window_path, lambda r: r["candidate_key"] == KEY)
    marks = _find(daily_path, lambda r: r["candidate_key"] == KEY and r["observation_session"] in {D2, D3})
    tracks = _find(tracks_path, lambda r: r["candidate_key"] == KEY and r["scenario"] == "MARKETABLE" and r["observation_session"] == D2)
    assert len(candidates) == len(entries) == len(windows) == len(tracks) == 1
    candidate, entry, window, track = candidates[0], entries[0], windows[0], tracks[0]
    mark_by_date = {r["observation_session"]: r for r in marks}
    assert set(mark_by_date) == {D2, D3}

    # Exact date mapping and source manifest reconciliation.
    date_manifest = json.loads((p563 / "date_manifest.json").read_text(encoding="utf-8-sig"))
    assert date_manifest["date"] == DECISION and date_manifest["D_plus_1_session"] == D1
    manifest563 = json.loads(manifest563_path.read_text(encoding="utf-8-sig"))["files"]
    manifest564 = json.loads(manifest564_path.read_text(encoding="utf-8-sig"))["files"]
    for rel, path in (
        ("date_partitions_v100\\2021-09-08\\candidate_evidence.jsonl", candidate_path),
        ("date_partitions_v100\\2021-09-08\\scenario_results.jsonl", scenario_path),
        ("date_partitions_v100\\2021-09-08\\date_manifest.json", p563 / "date_manifest.json"),
    ):
        assert _sha(path) == manifest563[rel]["sha256"]
    for rel, path in (
        ("date_partitions_v100\\2021-09-08\\candidate_windows.jsonl", window_path),
        ("date_partitions_v100\\2021-09-08\\daily_mark_observations.jsonl", daily_path),
        ("date_partitions_v100\\2021-09-08\\scenario_value_tracks.jsonl", tracks_path),
    ):
        assert _sha(path) == manifest564[rel]["sha256"]
    assert candidate["D1_quote_availability"] == "AVAILABLE"
    assert {x["contract_identifier"] for x in candidate["D1_quote_legs"]} == {
        x["contract_id"] for x in candidate["parent_candidate"]["legs"]
    }
    assert all(x["source_partition_integrity"]["status"] == "PHYSICAL_PARTITION_HASH_VERIFIED"
               for x in candidate["D1_quote_legs"])
    assert all(x["quote_timestamp"][:10] == D1 and x["quote_timestamp"][11:19] <= "15:45:00"
               for x in candidate["D1_quote_legs"])
    assert window["precommitted_observation_sessions"][:2] == [D2, D3]
    assert entry["classification_without_inside_spread_assumption"] == "MODELED_MARKETABLE_AT_D1_SNAPSHOT"
    assert entry["actual_fill_or_realized_pnl_claim"] is False
    assert track["entry_reference_is_actual_fill"] is False
    assert track["hypothetical_entry_cashflow_reference_premium_units"] == entry["D_package_cashflow_limit_premium_units"]

    # Test-only event-sourced state: no production action selection or paper snapshot.
    state = {
        "as_of": DECISION,
        "cash_usd": None,
        "capital_disposition": "UNRESOLVED_CONTRACT_MULTIPLIER_AUTHORITY",
        "pending_orders": {},
        "open_positions": {},
        "unresolved_lifecycle": {},
        "premium_unit_ledger": [],
        "actual_execution_count": 0,
    }
    checkpoints = []
    previous_state_sha256 = None

    def persist_checkpoint(phase: str):
        nonlocal previous_state_sha256
        payload = {
            "checkpoint_id": f"{state['as_of']}|{phase}",
            "session": state["as_of"],
            "phase": phase,
            "previous_state_sha256": previous_state_sha256,
            "state": copy.deepcopy(state),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        payload["state_sha256"] = hashlib.sha256(encoded).hexdigest()
        previous_state_sha256 = payload["state_sha256"]
        checkpoints.append(payload)

    candidate_id = candidate["candidate_identity"]["candidate_key"]
    scenario_id = f"{candidate_id}|MARKETABLE"
    order_id = f"HYPOTHETICAL|{scenario_id}"
    assert state["open_positions"] == {}  # cold start: no inherited incumbent
    persist_checkpoint("COLD_START")

    # Prespecified mechanics-only action at D. Future D+1 outcome is not consulted.
    state["pending_orders"][order_id] = {
        "candidate_key": candidate_id,
        "scenario_id": scenario_id,
        "decision_date": DECISION,
        "eligible_session": D1,
        "status": "PENDING_HYPOTHETICAL_ENTRY",
        "actual": False,
    }
    assert not state["open_positions"]
    persist_checkpoint("ORDER_PENDING")

    # At D+1 only, apply the accepted modeled scenario classification.
    order = state["pending_orders"].pop(order_id)
    assert order["eligible_session"] == D1 and D1 > order["decision_date"]
    position_id = f"SIMULATED|{scenario_id}"
    legs = candidate["parent_candidate"]["legs"]
    assert len({leg["contract_id"] for leg in legs}) == len(legs)
    state["open_positions"][position_id] = {
        "candidate_key": candidate_id,
        "scenario_id": scenario_id,
        "legs": [{"contract_id": x["contract_id"], "quantity": x["quantity"], "side": x["side"]} for x in legs],
        "entry_status": "HYPOTHETICAL_MODELED_FILL",
        "entry_session": D1,
        "entry_reference_premium_units": entry["D_package_cashflow_limit_premium_units"],
        "entry_evidence_sha256": entry["candidate_evidence_sha256"],
        "actual_execution": False,
        "current_mark_status": "NOT_YET_OBSERVED",
    }
    state["premium_unit_ledger"].append({"event": "HYPOTHETICAL_ENTRY_REFERENCE", "order_id": order_id,
                                        "amount": entry["D_package_cashflow_limit_premium_units"],
                                        "unit": entry["valuation_unit"], "actual": False})
    assert order_id not in state["pending_orders"]
    assert len(state["open_positions"]) == 1
    assert state["cash_usd"] is None
    persist_checkpoint("MODELED_ENTRY")

    # First subsequent EOD mark on D+2 carries exact-source quote and mark status.
    d2 = mark_by_date[D2]
    assert d2["candidate_mark_status"] == "COMPLETE_PACKAGE_MARK"
    assert d2["observation_available_date"] == D2
    state["as_of"] = D2
    state["open_positions"][position_id]["current_mark_status"] = d2["candidate_mark_status"]
    state["open_positions"][position_id]["mark_source_checkpoint_hashes"] = d2["source_checkpoint_physical_sha256s"]
    state["open_positions"][position_id]["mark_session"] = D2
    state["open_positions"][position_id]["midpoint_mark_premium_units"] = d2["signed_package_midpoint_mark_premium_units"]
    assert state["open_positions"][position_id]["mark_session"] > state["open_positions"][position_id]["entry_session"]
    persist_checkpoint("D2_MARK")

    # Post-expiration no-settlement is a lifecycle-unresolved item, never an assumed close.
    d3 = mark_by_date[D3]
    assert d3["candidate_mark_status"] == "ALL_LEGS_EXPIRED_NO_SETTLEMENT"
    state["as_of"] = D3
    position = state["open_positions"].pop(position_id)
    position["current_mark_status"] = d3["candidate_mark_status"]
    position["close_status"] = "UNRESOLVED_NO_SETTLEMENT_EVIDENCE"
    state["unresolved_lifecycle"][position_id] = position
    assert not state["open_positions"] and len(state["unresolved_lifecycle"]) == 1
    assert state["cash_usd"] is None and state["actual_execution_count"] == 0
    assert state["unresolved_lifecycle"][position_id]["actual_execution"] is False
    persist_checkpoint("EXPIRATION_UNRESOLVED")

    # The same frozen inputs must yield byte-stable trace state.
    return {
        "decision_date": DECISION,
        "sessions": [DECISION, D1, D2, D3],
        "candidate_key": candidate_id,
        "scenario_id": scenario_id,
        "entry_status": "HYPOTHETICAL_MODELED_FILL",
        "d2_mark_status": d2["candidate_mark_status"],
        "d3_disposition": d3["candidate_mark_status"],
        "open_positions_final": len(state["open_positions"]),
        "unresolved_lifecycle_final": len(state["unresolved_lifecycle"]),
        "pending_orders_final": len(state["pending_orders"]),
        "cash_usd": state["cash_usd"],
        "actual_executions": state["actual_execution_count"],
        "premium_ledger": state["premium_unit_ledger"],
        "checkpoints": checkpoints,
        "source_hashes": {p.name: _sha(p) for p in (candidate_path, scenario_path, window_path, daily_path, tracks_path, manifest563_path, manifest564_path)},
        "d2_source_hashes": d2["source_checkpoint_physical_sha256s"],
        "d2_mark_premium_units": d2["signed_package_midpoint_mark_premium_units"],
    }


def test_real_historical_state_transition_is_causal_and_deterministic():
    one = _trace()
    two = _trace()
    assert json.dumps(one, sort_keys=True, separators=(",", ":")) == json.dumps(two, sort_keys=True, separators=(",", ":"))
    assert one["sessions"] == [DECISION, D1, D2, D3]
    assert one["open_positions_final"] == 0
    assert one["unresolved_lifecycle_final"] == 1
    assert one["pending_orders_final"] == 0
    assert one["cash_usd"] is None
    assert one["actual_executions"] == 0


def test_future_mark_cannot_create_prior_day_position_or_order():
    # The transition contract's D state has no position, no D+1 quote-derived
    # execution and no later mark available; only a D decision may create pending intent.
    trace = _trace()
    assert trace["sessions"][0] < trace["sessions"][1]
    assert trace["entry_status"] == "HYPOTHETICAL_MODELED_FILL"
    assert trace["d2_mark_status"] == "COMPLETE_PACKAGE_MARK"
    assert trace["actual_executions"] == 0


def test_checkpoint_persistence_hash_chain_and_accounting_round_trip():
    trace = _trace()
    checkpoints = trace["checkpoints"]
    ids = [row["checkpoint_id"] for row in checkpoints]
    assert len(ids) == len(set(ids)) == 5
    assert checkpoints[0]["previous_state_sha256"] is None
    assert all(checkpoints[i]["previous_state_sha256"] == checkpoints[i - 1]["state_sha256"]
               for i in range(1, len(checkpoints)))
    assert all(row["state"]["cash_usd"] is None for row in checkpoints)

    package_dir = ROOT / "artifacts/current_run/577_historical_walk_forward_portfolio_state_v100"
    unique = uuid.uuid4().hex
    final_path = package_dir / f"state_ledger_fixture_{unique}.jsonl"
    temporary_path = package_dir / f"state_ledger_fixture_{unique}.tmp"
    try:
        temporary_path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in checkpoints), encoding="utf-8")
        os.replace(temporary_path, final_path)
        restored = [json.loads(line) for line in final_path.read_text(encoding="utf-8").splitlines()]
        assert restored == checkpoints
        assert not temporary_path.exists()
    finally:
        if temporary_path.exists():
            temporary_path.unlink()
        if final_path.exists():
            final_path.unlink()
