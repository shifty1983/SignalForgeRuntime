from __future__ import annotations

import pytest

from signalforge.runtime.historical_replay.research_outcome_valuation_v100 import (
    ResearchValuationError, multiplier_sensitivity, quote_mark_record,
    verified_economic_valuation,
)


def _basis():
    return {"entry_basis_status": "MODELED_ENTRY_BASIS_AVAILABLE", "consumer_row": {
        "execution_fill": {"marketable_quote_cost": {"leg_detail": [
            {"leg_index": 0, "symbol": "XYZ", "expiration": "2024-03-15", "right": "call", "strike": 10,
             "side": "long", "quantity": 2, "marketable_price": 1.2},
            {"leg_index": 1, "symbol": "XYZ", "expiration": "2024-03-15", "right": "call", "strike": 12,
             "side": "short", "quantity": 1, "marketable_price": 0.4},
        ]}}}}


def _candidate():
    return {"candidate_key": "c1", "legs": [{"strike": 10}, {"strike": 12}]}


def test_quote_marks_keep_leg_identity_sign_and_no_multiplier_or_structure_aggregate():
    quotes = {i: {"bid": 1.0, "ask": 1.2, "mid": 1.1, "timestamp": "2024-03-01T15:00:00Z"} for i in (0, 1)}
    result = quote_mark_record(_candidate(), _basis(), quotes, observation_timestamp="2024-03-01T15:00:00Z",
                               exit_quote_source_path="fixture.jsonl", exit_quote_source_sha256="a" * 64,
                               max_quote_age_seconds=0, max_leg_sync_seconds=0)
    assert result["status"] == "COMPLETE"
    assert result["leg_marks"][0]["signed_quote_side_contribution_per_contract_unit"] == pytest.approx(-0.2)
    assert result["leg_marks"][1]["signed_quote_side_contribution_per_contract_unit"] == pytest.approx(-0.8)
    assert all(x["multiplier_applied"] is False for x in result["leg_marks"])
    assert result["valuation_scope"].endswith("NO_STRUCTURE_DOLLAR_OR_PERCENT_RETURN")
    assert result["actual_transactions_claimed"] is False


def test_missing_exit_and_contract_authority_remain_reason_coded():
    mark = quote_mark_record(_candidate(), _basis(), {}, observation_timestamp="2024-03-01T15:00:00Z",
                             exit_quote_source_path="fixture.jsonl", exit_quote_source_sha256="a" * 64,
                             max_quote_age_seconds=0, max_leg_sync_seconds=0)
    assert mark["status"] == "PARTIAL"
    sens = multiplier_sensitivity(mark, owner_approval_id="research-assumption-v1")
    assert all(x["per_leg_gross_value_sensitivity"] is None for x in sens["leg_sensitivities"])
    verified = verified_economic_valuation(mark, {}, valuation_date="2024-03-01")
    assert all(x["status"] == "CONTRACT_SPEC_UNRESOLVED" for x in verified["leg_values"])
    assert verified["structure_value"] is None


def test_standard_multiplier_is_never_silent_and_verified_requires_effective_spec():
    mark = quote_mark_record(_candidate(), _basis(), {i: {"bid": 1, "ask": 1.2, "mid": 1.1,
        "timestamp": "2024-03-01T15:00:00Z"} for i in (0, 1)}, observation_timestamp="2024-03-01T15:00:00Z",
        exit_quote_source_path="fixture.jsonl", exit_quote_source_sha256="a" * 64,
        max_quote_age_seconds=0, max_leg_sync_seconds=0)
    with pytest.raises(ResearchValuationError, match="owner_approval"):
        multiplier_sensitivity(mark)
    verified = verified_economic_valuation(mark, {0: {"authority_status": "VERIFIED_STANDARD", "premium_multiplier": 100,
        "effective_from": "2024-01-01", "effective_to": "2024-12-31", "source_id": "ref-1", "physical_series_id": "phys-1",
        "contract_identity": {"symbol": "XYZ", "expiration": "2024-03-15", "right": "call", "strike": 10},
        "deliverable": {"shares": 100}}}, valuation_date="2024-03-01")
    assert verified["leg_values"][0]["status"] == "VERIFIED_ECONOMIC_LEG_VALUE"
    assert verified["leg_values"][1]["status"] == "CONTRACT_SPEC_UNRESOLVED"
    assert verified["structure_value"] is None
    stale = verified_economic_valuation(mark, {0: {"authority_status": "VERIFIED_STANDARD", "premium_multiplier": 100,
        "effective_from": "2025-01-01", "effective_to": "2025-12-31", "source_id": "ref-1", "physical_series_id": "phys-1",
        "contract_identity": {"symbol": "XYZ", "expiration": "2024-03-15", "right": "call", "strike": 10},
        "deliverable": {"shares": 100}}}, valuation_date="2024-03-01")
    assert stale["leg_values"][0]["status"] == "CONTRACT_AUTHORITY_OUTSIDE_EFFECTIVE_PERIOD"


def test_quote_target_rejects_future_stale_and_unsynchronized_observations():
    target = "2024-03-01T15:00:00Z"
    base = {"bid": 1, "ask": 1.2, "timestamp": target}
    future = quote_mark_record(_candidate(), _basis(), {0: base, 1: {**base, "timestamp": "2024-03-01T15:00:01Z"}},
        observation_timestamp=target, exit_quote_source_path="fixture.jsonl", exit_quote_source_sha256="a" * 64,
        max_quote_age_seconds=0, max_leg_sync_seconds=0)
    assert future["leg_marks"][1]["status"] == "FUTURE_QUOTE_AFTER_HORIZON"
    stale = quote_mark_record(_candidate(), _basis(), {0: {**base, "timestamp": "2024-03-01T14:00:00Z"}, 1: base},
        observation_timestamp=target, exit_quote_source_path="fixture.jsonl", exit_quote_source_sha256="a" * 64,
        max_quote_age_seconds=10, max_leg_sync_seconds=3600)
    assert stale["leg_marks"][0]["status"] == "STALE_EXIT_QUOTE"
    skewed = quote_mark_record(_candidate(), _basis(), {0: {**base, "timestamp": "2024-03-01T14:59:00Z"}, 1: base},
        observation_timestamp=target, exit_quote_source_path="fixture.jsonl", exit_quote_source_sha256="a" * 64,
        max_quote_age_seconds=60, max_leg_sync_seconds=30)
    assert {x["status"] for x in skewed["leg_marks"]} == {"UNSYNCHRONIZED_EXIT_QUOTES"}
