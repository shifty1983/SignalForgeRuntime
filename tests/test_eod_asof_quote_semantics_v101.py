from __future__ import annotations

import pytest

from signalforge.runtime.historical_replay.eod_outcome_observation_v101 import (
    build_eod_observation_record,
)
from signalforge.runtime.historical_replay.research_outcome_valuation_v101 import verified_economic_valuation


def _candidate(*, two_legs: bool = False) -> dict:
    legs = [{"symbol": "SPY", "expiration": "2026-07-17", "right": "call",
             "strike": 600.0, "side": "long", "quantity": 1}]
    if two_legs:
        legs.append({"symbol": "SPY", "expiration": "2026-07-17", "right": "call",
                     "strike": 605.0, "side": "short", "quantity": 2})
    return {"decision_date": "2026-07-10", "candidate_key": "candidate-1",
            "operator_id": "long_call", "legs": legs,
            "provenance": {"option_chain_source_sha256": "a" * 64}}


def _quotes(candidate: dict, timestamps: list[str] | None = None) -> dict:
    from tools.workflow.historical_replay.stage06_decision_time_entry_basis_adapter_v100 import quote_identity

    rows = {}
    for index, leg in enumerate(candidate["legs"]):
        timestamp = timestamps[index] if timestamps else "2026-07-13T15:44:00-04:00"
        rows[quote_identity(leg)] = {
            **leg, "quote_date": "2026-07-13", "quote_timestamp": timestamp,
            "bid": 2.0 + index, "ask": 2.2 + index, "mid_price": 2.1 + index,
            "source_streams": ["at_time_quote"],
        }
    return rows


def _decision_quotes(candidate: dict) -> dict:
    rows = _quotes(candidate, ["2026-07-10T15:44:00-04:00"] * len(candidate["legs"]))
    for row in rows.values():
        row["quote_date"] = "2026-07-10"
    return rows


def _record(candidate: dict, observation_quotes: dict, *, max_age: int = 900,
            max_sync: float = 0, complete_through: str | None = None,
            decision_quotes: dict | None = None, expected: str = "a" * 64) -> dict:
    return build_eod_observation_record(
        candidate, observation_date="2026-07-13", candidate_archive_sha256="c" * 64,
        decision_timestamp="2026-07-10T15:45:00-04:00",
        observation_timestamp="2026-07-13T15:45:00-04:00",
        observation_availability_status="OBSERVATION_DATE_KNOWN_AVAILABILITY_TIMESTAMP_ASSUMED_AFTER_SESSION_CLOSE",
        decision_quote_source_path="decision.jsonl.zst", decision_quote_source_sha256="a" * 64,
        decision_quote_source_expected_sha256=expected, decision_quotes=decision_quotes,
        observation_quotes=observation_quotes, observation_quote_source_path="observation.jsonl.zst",
        observation_quote_source_sha256="d" * 64, max_quote_age_seconds=max_age,
        max_leg_sync_seconds=max_sync, source_complete_through=complete_through,
    )


def test_valid_observation_keeps_price_units_and_unvalued_contracts() -> None:
    candidate = _candidate()
    decision = _decision_quotes(candidate)
    row = _record(candidate, _quotes(candidate), decision_quotes=decision)
    assert row["quality"]["candidate_status_codes"] == ["VALID_EOD_RESEARCH_OBSERVATION"]
    assert row["entry_price_tracks"][0]["price_unit"] == "option_premium_price_per_contract_unit"
    assert row["entry_price_tracks"][0]["multiplier_applied"] is False
    assert row["quote_mark_track"]["actual_transactions_claimed"] is False
    assert row["quote_mark_track"]["leg_marks"][0]["price_unit"] == "option_premium_price_per_contract_unit"
    assert row["economic_value_track"]["leg_values"][0]["status"] == "CONTRACT_SPEC_UNRESOLVED"
    sensitivity = row["price_sensitivity_track"]
    assert sensitivity["status"] == "PER_LEG_ONLY_NO_STRUCTURE_AGGREGATION"
    assert sensitivity["legs"][0]["midpoint_entry_to_midpoint_exit_change_premium_points_weighted_by_quantity"] == 0.0
    assert abs(sensitivity["legs"][0]["marketable_entry_to_quote_side_exit_change_premium_points_weighted_by_quantity"] + 0.2) < 1e-12
    assert sensitivity["legs"][0]["contract_multiplier_applied"] is False
    assert row["outcome_policy"]["status"] == "NOT_SELECTED_UNAPPROVED"
    assert row["lifecycle_policy"]["status"] == "NOT_EVALUATED"


def test_missing_decision_binding_preserves_later_observation_without_entry_mark() -> None:
    candidate = _candidate()
    row = _record(candidate, _quotes(candidate), decision_quotes=None, expected="b" * 64)
    assert row["entry_basis_status"] == "DECISION_DATE_QUOTE_SOURCE_BINDING_MISMATCH"
    assert row["leg_observations"][0]["quote"]["bid"] == 2.0
    assert row["quote_mark_track"]["status"] == "ENTRY_UNAVAILABLE"
    assert row["entry_price_tracks"] == []
    assert row["candidate_snapshot"] == candidate


def test_quote_age_is_descriptive_but_future_and_censored_remain_reason_coded() -> None:
    candidate = _candidate()
    old = _quotes(candidate, ["2026-07-13T15:00:00-04:00"])
    row = _record(candidate, old, max_age=60, complete_through="2026-07-12", decision_quotes=_decision_quotes(candidate))
    assert row["quote_mark_track"]["status"] == "COMPLETE"
    assert row["leg_observations"][0]["quote"]["quote_age_seconds"] == 2700.0
    assert "STALE_QUOTE" not in row["quality"]["candidate_status_codes"]
    assert "RIGHT_CENSORED_OBSERVATION" in row["quality"]["candidate_status_codes"]

    future = _quotes(candidate, ["2026-07-13T15:46:00-04:00"])
    future_row = _record(candidate, future, max_age=900, decision_quotes=_decision_quotes(candidate))
    assert "QUOTE_AFTER_OBSERVATION_CUTOFF" in future_row["quality"]["candidate_status_codes"]
    assert future_row["quote_mark_track"]["status"] == "PARTIAL"


def test_asynchronous_legs_remain_complete_and_skew_is_preserved() -> None:
    candidate = _candidate(two_legs=True)
    quotes = _quotes(candidate, ["2026-07-13T15:44:00-04:00", "2026-07-13T15:20:00-04:00"])
    row = _record(candidate, quotes, max_sync=0, decision_quotes=_decision_quotes(candidate))
    assert "UNSYNCHRONIZED_MULTILEG_EVIDENCE" not in row["quality"]["candidate_status_codes"]
    assert row["quality"]["leg_timestamp_skew_seconds"] == 1440.0
    assert row["quote_mark_track"]["status"] == "COMPLETE"
    assert all(mark.get("status") == "MARK_AVAILABLE" for mark in row["quote_mark_track"]["leg_marks"])


def test_wrong_session_invalid_prices_and_expired_contract_are_rejected() -> None:
    candidate = _candidate()
    wrong_session = _quotes(candidate, ["2026-07-10T15:44:00-04:00"])
    row = _record(candidate, wrong_session, decision_quotes=_decision_quotes(candidate))
    assert "QUOTE_TIMESTAMP_DATE_MISMATCH" in row["quality"]["candidate_status_codes"]
    assert row["quote_mark_track"]["status"] == "PARTIAL"

    invalid = _quotes(candidate)
    invalid[next(iter(invalid))]["bid"] = 3.0
    invalid_row = _record(candidate, invalid, decision_quotes=_decision_quotes(candidate))
    assert "INVALID_OR_CROSSED_QUOTE" in invalid_row["quality"]["candidate_status_codes"]
    assert "MIDPOINT_OUTSIDE_QUOTED_SPREAD" in invalid_row["quality"]["candidate_status_codes"]

    expired_candidate = _candidate()
    expired_candidate["legs"][0]["expiration"] = "2026-07-13"
    expired_quotes = _quotes(expired_candidate)
    expired = _record(expired_candidate, expired_quotes, decision_quotes=_decision_quotes(expired_candidate))
    assert "EXPIRATION_OR_LIFECYCLE_BOUNDARY" in expired["quality"]["candidate_status_codes"]


def test_missing_and_wrong_contract_observations_are_not_marked() -> None:
    candidate = _candidate()
    missing = _record(candidate, {}, decision_quotes=_decision_quotes(candidate))
    assert "MISSING_MARKET_OBSERVATION" in missing["quality"]["candidate_status_codes"]
    assert missing["quote_mark_track"]["status"] == "PARTIAL"

    other_contract = {("SPY", "2026-07-17", "call", 601.0): {
        "symbol": "SPY", "expiration": "2026-07-17", "right": "call", "strike": 601.0,
        "quote_timestamp": "2026-07-13T15:44:00-04:00", "bid": 2.0, "ask": 2.2,
        "mid_price": 2.1,
    }}
    wrong = _record(candidate, other_contract, decision_quotes=_decision_quotes(candidate))
    assert "MISSING_MARKET_OBSERVATION" in wrong["quality"]["candidate_status_codes"]
    assert wrong["quote_mark_track"]["status"] == "PARTIAL"


def test_source_identity_hash_mismatch_is_rejected() -> None:
    from pathlib import Path
    from signalforge.runtime.historical_replay.eod_outcome_observation_v101 import (
        EODObservationError, load_daily_quote_lookup,
    )

    archive = Path("data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576/normalized/at_time_quote/symbol=AAXJ/year=2021/q=4.ndjson.zst")
    with pytest.raises(EODObservationError, match="daily_quote_archive_decoded_hash_mismatch"):
        load_daily_quote_lookup(archive, observation_date="2021-10-04",
            expected_decoded_sha256="0"*64, required_contracts=set())


def test_dollar_value_requires_exact_effective_contract_authority() -> None:
    mark = {"leg_marks": [{"leg_index": 0, "status": "MARK_AVAILABLE",
            "contract_identity": {"symbol": "SPY", "expiration": "2026-07-17",
                                  "right": "call", "strike": 600.0},
            "quote_side_executable_reference_price_change": -0.2,
            "signed_quantity": 1.0}]}
    unresolved = verified_economic_valuation(mark, {}, valuation_date="2026-07-13")
    assert unresolved["leg_values"][0]["status"] == "CONTRACT_SPEC_UNRESOLVED"
    spec = {0: {"authority_status": "VERIFIED_STANDARD", "effective_from": "2026-01-01",
                "effective_to": "2026-12-31", "source_id": "test-authority",
                "physical_series_id": "SPY-2026-07-17-C-600", "deliverable": "100 shares SPY",
                "contract_identity": mark["leg_marks"][0]["contract_identity"],
                "premium_multiplier": 100}}
    valued = verified_economic_valuation(mark, spec, valuation_date="2026-07-13")
    assert valued["leg_values"][0]["status"] == "VERIFIED_ECONOMIC_LEG_VALUE"
    assert valued["leg_values"][0]["value"] == -20.0
    assert valued["structure_value"] is None
