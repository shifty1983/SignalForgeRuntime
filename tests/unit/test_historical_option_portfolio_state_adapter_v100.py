from __future__ import annotations

from pathlib import Path
import hashlib
import importlib.util
import json
import sys
import uuid
from dataclasses import replace

import pytest

from signalforge.runtime.historical_replay.historical_option_portfolio_state_adapter_v100 import (
    PortfolioStateError,
    append_event_record,
    append_checkpoint,
    checkpoint_record,
    make_event,
    replay,
    simulated_snapshot,
)
from signalforge.engines.portfolio_construction.current_incumbent_position_source_v100 import validate_snapshot
from signalforge.decision_architecture.shared_daily_opportunity_evaluation_v100 import evaluate


ROOT = Path(__file__).resolve().parents[2]
H = "a" * 64
CAL = "fixture-session-calendar"
LEGS = [
    {"contract_id": "GLD|2021-09-10|call|166.00000000", "side": "SHORT", "quantity": 1},
    {"contract_id": "GLD|2021-09-10|call|168.00000000", "side": "LONG", "quantity": 1},
]


def ev(kind, day, payload, *, digest=H, record="record"):
    return make_event(kind, day, CAL, "fixture-source", digest, record, payload)


def trace_events():
    return [
        ev("ORDER_INTENT", "2021-09-08", {
            "order_id": "order-1", "action": "OPEN", "candidate_key": "candidate-1",
            "scenario_id": "candidate-1|MARKETABLE", "strategy_family": "bear_call_credit_spread",
            "decision_date": "2021-09-08", "eligible_session": "2021-09-09", "legs": LEGS,
        }),
        ev("MODELED_ENTRY_FILL", "2021-09-09", {
            "order_id": "order-1", "position_id": "position-1", "candidate_key": "candidate-1",
            "scenario_id": "candidate-1|MARKETABLE", "legs": LEGS,
            "entry_reference_premium_units": -1.18, "actual_execution": False,
        }),
        ev("EOD_MARK", "2021-09-10", {
            "position_id": "position-1", "session_date": "2021-09-10",
            "mark_status": "COMPLETE_PACKAGE_MARK", "contract_ids": [x["contract_id"] for x in LEGS],
            "midpoint_mark_premium_units": -1.07,
            "leg_observations": [{"contract_identifier": leg["contract_id"], "observation_session": "2021-09-10",
                                  "quote_timestamp": f"2021-09-10T15:44:5{idx}-04:00", "bid": 1.0, "ask": 1.2,
                                  "midpoint": 1.1, "source_row_sha256": H,
                                  "source_checkpoint_physical_sha256": H} for idx, leg in enumerate(LEGS)],
        }),
        ev("LIFECYCLE_UNRESOLVED", "2021-09-13", {
            "position_id": "position-1", "disposition": "EXPIRED_NO_SETTLEMENT",
        }),
    ]


def test_genuine_frozen_four_session_state_replay_and_source_bindings():
    p563 = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/date_partitions_v100/2021-09-08"
    p564 = ROOT / "artifacts/current_run/564_bounded_daily_eod_mark_continuation_v100/date_partitions_v100/2021-09-08"
    cpath, spath = p563 / "candidate_evidence.jsonl", p563 / "scenario_results.jsonl"
    dpath = p564 / "daily_mark_observations.jsonl"
    m563 = json.loads((p563.parents[1] / "evidence_manifest_v100.json").read_text(encoding="utf-8-sig"))["files"]
    m564 = json.loads((p564.parents[1] / "evidence_manifest_v100.json").read_text(encoding="utf-8-sig"))["files"]

    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    for rel, path in (("date_partitions_v100\\2021-09-08\\candidate_evidence.jsonl", cpath),
                      ("date_partitions_v100\\2021-09-08\\scenario_results.jsonl", spath)):
        assert sha(path) == m563[rel]["sha256"]
    assert sha(dpath) == m564["date_partitions_v100\\2021-09-08\\daily_mark_observations.jsonl"]["sha256"]
    candidate = next(json.loads(x) for x in cpath.read_text(encoding="utf-8-sig").splitlines()
                     if json.loads(x)["candidate_identity"]["candidate_key"] ==
                     "03838ec5432a04021f69febb60a93fe3d939b56989208cb8b5ca3ad05b46217d")
    scenario = next(json.loads(x) for x in spath.read_text(encoding="utf-8-sig").splitlines()
                    if json.loads(x)["candidate_key"] == candidate["candidate_identity"]["candidate_key"]
                    and json.loads(x)["scenario"] == "MARKETABLE")
    marks = [json.loads(x) for x in dpath.read_text(encoding="utf-8-sig").splitlines()]
    d2 = next(x for x in marks if x["candidate_key"] == candidate["candidate_identity"]["candidate_key"]
              and x["observation_session"] == "2021-09-10")
    d3 = next(x for x in marks if x["candidate_key"] == candidate["candidate_identity"]["candidate_key"]
              and x["observation_session"] == "2021-09-13")
    legs = [{"contract_id": x["contract_id"], "side": x["side"].upper(), "quantity": x["quantity"]}
            for x in candidate["parent_candidate"]["legs"]]
    key = candidate["candidate_identity"]["candidate_key"]
    events = [
        make_event("ORDER_INTENT", "2021-09-08", CAL, "package563:candidate", sha(cpath), key,
                   {"order_id": f"{key}|MARKETABLE", "action": "OPEN", "candidate_key": key,
                    "scenario_id": f"{key}|MARKETABLE", "strategy_family": candidate["candidate_identity"]["strategy_family"],
                    "decision_date": "2021-09-08", "eligible_session": "2021-09-09", "legs": legs}),
        make_event("MODELED_ENTRY_FILL", "2021-09-09", CAL, "package563:scenario", sha(spath),
                   f"{key}|MARKETABLE", {"order_id": f"{key}|MARKETABLE", "position_id": f"SIMULATED|{key}|MARKETABLE",
                    "candidate_key": key, "scenario_id": f"{key}|MARKETABLE", "legs": legs,
                    "entry_reference_premium_units": scenario["D_package_cashflow_limit_premium_units"],
                    "actual_execution": False}),
        make_event("EOD_MARK", "2021-09-10", CAL, "package564:daily-mark", sha(dpath), f"{key}|2021-09-10",
                   {"position_id": f"SIMULATED|{key}|MARKETABLE", "session_date": "2021-09-10",
                    "mark_status": d2["candidate_mark_status"],
                    "contract_ids": [x["contract_id"] for x in legs],
                    "midpoint_mark_premium_units": d2["signed_package_midpoint_mark_premium_units"],
                    "leg_observations": d2["leg_observations"],
                    "source_checkpoint_physical_sha256s": d2["source_checkpoint_physical_sha256s"]}),
        make_event("LIFECYCLE_UNRESOLVED", "2021-09-13", CAL, "package564:daily-mark", sha(dpath), f"{key}|2021-09-13",
                   {"position_id": f"SIMULATED|{key}|MARKETABLE", "disposition": "EXPIRED_NO_SETTLEMENT",
                    "source_checkpoint_physical_sha256s": d3["source_checkpoint_physical_sha256s"]}),
    ]
    one = replay(events, initial_session="2021-09-08")
    two = replay(events, initial_session="2021-09-08")
    assert one == two
    state = one["state"]
    assert len(state["applied_event_ids"]) == 4
    assert not state["open_positions"] and not state["pending_orders"]
    assert len(state["unresolved_lifecycle"]) == 1
    assert state["cash_usd"] is None and state["exact_risk_usd"] is None
    assert state["unresolved_lifecycle"][f"SIMULATED|{key}|MARKETABLE"]["lifecycle_disposition"] == "EXPIRED_NO_SETTLEMENT"


def test_nofill_never_creates_position_and_duplicates_fail_closed():
    intent, fill = trace_events()[:2]
    nonfill = ev("MODELED_NONFILL", "2021-09-09", {"order_id": "order-1"})
    out = replay([intent, nonfill], initial_session="2021-09-08")
    assert not out["state"]["open_positions"]
    assert not out["state"]["pending_orders"]
    assert out["state"]["order_history"]["order-1"]["status"] == "MODELED_NONFILL"
    with pytest.raises(PortfolioStateError, match="duplicate_event"):
        replay([intent, intent], initial_session="2021-09-08")
    with pytest.raises(PortfolioStateError, match="before_eligible"):
        replay([intent, ev("MODELED_ENTRY_FILL", "2021-09-08", {
            "order_id": "order-1", "position_id": "p", "candidate_key": "candidate-1",
            "scenario_id": "candidate-1|MARKETABLE", "legs": LEGS,
            "entry_reference_premium_units": -1.18, "actual_execution": False,
        })], initial_session="2021-09-08")


def test_actual_fill_invalid_sources_and_missing_leg_authority_rejected():
    intent = trace_events()[0]
    bad_actual = ev("MODELED_ENTRY_FILL", "2021-09-09", {
        "order_id": "order-1", "position_id": "p", "candidate_key": "candidate-1",
        "scenario_id": "candidate-1|MARKETABLE", "legs": LEGS,
        "entry_reference_premium_units": -1.18, "actual_execution": True,
    })
    with pytest.raises(PortfolioStateError, match="actual_execution_not_allowed"):
        replay([intent, bad_actual], initial_session="2021-09-08")
    with pytest.raises(PortfolioStateError, match="source_sha256_invalid"):
        make_event("ORDER_INTENT", "2021-09-08", CAL, "src", "bad", "r", {})
    bad_legs = [{"contract_id": LEGS[0]["contract_id"], "side": "SHORT"}]
    bad_intent = ev("ORDER_INTENT", "2021-09-08", {"order_id": "bad", "action": "OPEN", "candidate_key": "c",
                       "scenario_id": "s", "decision_date": "2021-09-08", "eligible_session": "2021-09-09", "legs": bad_legs})
    with pytest.raises(PortfolioStateError, match="leg_quantity_required"):
        replay([bad_intent], initial_session="2021-09-08")


def test_simulated_snapshot_matches_existing_incumbent_validator_and_no_replace_checkpoint():
    result = replay(trace_events()[:2], initial_session="2021-09-08")
    snapshot = simulated_snapshot(result["state"], snapshot_id="sim-event", as_of_timestamp="2021-09-09T20:00:00+00:00")
    validated = validate_snapshot(snapshot)
    assert validated["environment"] == "SIMULATED"
    assert validated["position_count"] == 1
    cp = checkpoint_record(result, checkpoint_id="2021-09-09", previous_checkpoint_sha256=None)
    dest = ROOT / "artifacts/current_run/578_historical_walk_forward_option_state_adapter_v100" / f"checkpoint-{uuid.uuid4().hex}.json"
    try:
        append_checkpoint(dest, cp)
        append_checkpoint(dest, cp)
        assert json.loads(dest.read_text(encoding="utf-8")) == cp
        bad = checkpoint_record(result, checkpoint_id="different-valid-checkpoint", previous_checkpoint_sha256=None)
        with pytest.raises(PortfolioStateError, match="checkpoint_conflicting_duplicate"):
            append_checkpoint(dest, bad)
    finally:
        dest.unlink(missing_ok=True)


def test_close_order_partial_close_and_unavailable_dollar_values():
    events = trace_events()[:2]
    events += [ev("CLOSE_ORDER_INTENT", "2021-09-10", {"position_id": "position-1", "order_id": "close-1",
                "eligible_session": "2021-09-13"}),
               ev("MODELED_CLOSE_FILL", "2021-09-13", {"position_id": "position-1", "order_id": "close-1",
                "closed_fraction": 0.5, "actual_execution": False})]
    state = replay(events, initial_session="2021-09-08")["state"]
    assert state["open_positions"]["position-1"]["legs"][0]["quantity"] == 0.5
    assert state["cash_usd"] is None


def test_future_or_wrong_session_leg_quote_is_rejected():
    intent, fill, mark = trace_events()[:3]
    payload = dict(mark["payload"])
    obs = [dict(row) for row in payload["leg_observations"]]
    obs[0]["quote_timestamp"] = "2021-09-11T10:00:00-04:00"
    payload["leg_observations"] = obs
    bad = ev("EOD_MARK", "2021-09-10", payload)
    with pytest.raises(PortfolioStateError, match="post_cutoff_or_naive_timestamp|wrong_session_timestamp"):
        replay([intent, fill, bad], initial_session="2021-09-08")


def test_checkpoint_payload_hash_tampering_is_rejected():
    result = replay(trace_events()[:2], initial_session="2021-09-08")
    cp = checkpoint_record(result, checkpoint_id="tamper", previous_checkpoint_sha256=None)
    bad = dict(cp, checkpoint_id="changed")
    dest = ROOT / "artifacts/current_run/578_historical_walk_forward_option_state_adapter_v100" / f"checkpoint-tamper-{uuid.uuid4().hex}.json"
    with pytest.raises(PortfolioStateError, match="checkpoint_hash_invalid"):
        append_checkpoint(dest, bad)
    assert not dest.exists()


def test_event_records_are_immutable_and_idempotent():
    event = trace_events()[0]
    dest = ROOT / "artifacts/current_run/578_historical_walk_forward_option_state_adapter_v100" / f"{event['event_id']}.json"
    try:
        first_sha = append_event_record(dest, event)
        assert append_event_record(dest, event) == first_sha
        alternate = make_event("ORDER_INTENT", "2021-09-08", CAL, "fixture-source", H, "other-record",
                               {"order_id": "other", "action": "OPEN", "candidate_key": "x",
                                "scenario_id": "x|s", "decision_date": "2021-09-08",
                                "eligible_session": "2021-09-09", "legs": LEGS})
        alternate["event_id"] = event["event_id"]
        with pytest.raises(PortfolioStateError, match="event_identity_hash_mismatch"):
            append_event_record(dest, alternate)
        assert hashlib.sha256(dest.read_bytes()).hexdigest() == first_sha
    finally:
        dest.unlink(missing_ok=True)


def test_adapter_snapshot_and_new_candidate_share_one_real_decision_event():
    # Reuse package 576's real bounded SCHV request builder, then replace its
    # fixture incumbent with the adapter's prior-session modeled-fill state.
    sys.path.insert(0, str(ROOT / "tests" / "unit"))
    spec = importlib.util.spec_from_file_location("shared_eval_test_helpers",
        ROOT / "tests/unit/test_shared_daily_opportunity_evaluation_v100.py")
    helper = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(helper)
    request = helper._request(include_real=True, incumbent=True)
    candidate = request.new_structures[0]
    candidate_path = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/date_partitions_v100/2026-08-26/candidate_evidence.jsonl"
    scenario_path = ROOT / "artifacts/current_run/563_reconcile_twelve_date_d1_research_v100/date_partitions_v100/2026-08-26/scenario_results.jsonl"
    scenario = next(json.loads(line) for line in scenario_path.read_text(encoding="utf-8-sig").splitlines()
                    if json.loads(line)["candidate_key"] == candidate.candidate_id
                    and json.loads(line)["scenario"] == "INSIDE_25")
    assert scenario["classification_with_inside_spread_assumption"] == "MODELED_INSIDE_SPREAD_FILL_ASSUMED"
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    legs = [{"contract_id": x.contract_id, "side": x.side, "quantity": x.quantity} for x in candidate.legs]
    order = make_event("ORDER_INTENT", "2026-08-26", "theta-source-calendar", "stage06-candidate",
                       digest(candidate_path), candidate.candidate_id,
                       {"order_id": candidate.candidate_id + "|INSIDE_25", "action": "OPEN",
                        "candidate_key": candidate.candidate_id, "scenario_id": candidate.candidate_id + "|INSIDE_25",
                        "strategy_family": candidate.strategy_family, "decision_date": "2026-08-26",
                        "eligible_session": "2026-08-27", "legs": legs})
    fill = make_event("MODELED_ENTRY_FILL", "2026-08-27", "theta-source-calendar", "modeled-scenario",
                      digest(scenario_path), candidate.candidate_id + "|INSIDE_25",
                      {"order_id": candidate.candidate_id + "|INSIDE_25",
                       "position_id": "SIMULATED|" + candidate.candidate_id + "|INSIDE_25",
                       "candidate_key": candidate.candidate_id, "scenario_id": candidate.candidate_id + "|INSIDE_25",
                       "legs": legs, "entry_reference_premium_units": scenario["D_package_cashflow_limit_premium_units"],
                       "actual_execution": False})
    state = replay([order, fill], initial_session="2026-08-26")["state"]
    position_id = "SIMULATED|" + candidate.candidate_id + "|INSIDE_25"
    snapshot = simulated_snapshot(state, snapshot_id="event-2026-08-27", as_of_timestamp="2026-08-27T20:00:00+00:00")
    validated = validate_snapshot(snapshot)
    assert validated["positions"][0]["position_id"] == position_id
    existing = request.existing_positions[0]

    def binding(old, role, record):
        return replace(old, role=role, source_id="adapter-event-ledger", source_path=str(scenario_path),
                       source_sha256=digest(scenario_path), record_id=record, observed_at=None,
                       effective_date="2026-08-27", available_at=request.context.as_of,
                       availability_basis=helper.AvailabilityBasis.COMPLETED_SNAPSHOT_BOUNDARY_ASSUMED)

    updated_existing = replace(
        existing, position_id=position_id, snapshot=snapshot,
        snapshot_evidence=binding(existing.snapshot_evidence, "PORTFOLIO_POSITION_SNAPSHOT", position_id),
        order_state_evidence=binding(existing.order_state_evidence, "ACTUAL_ORDER_STATE", order["event_id"]),
        execution_state_evidence=binding(existing.execution_state_evidence, "ACTUAL_EXECUTION_STATE", fill["event_id"]),
        legs=tuple(candidate.legs),
    )
    result = evaluate(replace(request, existing_positions=(updated_existing,)))
    assert result.decision_event_id == request.decision_event_id
    assert [row.population for row in result.items] == ["NEW_STRUCTURE", "INCUMBENT_POSITION"]
    assert result.items[0].item_id == candidate.candidate_id
    assert result.items[1].item_id == position_id
    assert result.items[0].shared_opportunity == result.items[1].shared_opportunity
    assert not result.action_selected and not result.portfolio_optimized and not result.orders_emitted
