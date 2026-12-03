from __future__ import annotations

import copy

import pytest

from signalforge.runtime.historical_replay.counterfactual_outcome_parent_v100 import (
    OutcomePolicy,
    ParentContractError,
    attach_outcomes,
    build_candidate_parent,
    build_outcome_child,
    classify_horizon_evidence,
    horizon_target_timestamp,
    select_observation_at_or_before,
)


def candidate():
    return {"candidate_key": "cand-1", "strategy_family": "put_credit_spread", "legs": [{"symbol": "SPY", "expiration": "2024-03-15", "right": "P", "strike": 500, "side": "short", "quantity": 1}]}


def parent(entry="AVAILABLE_MODELED", contract="VERIFIED_STANDARD"):
    return build_candidate_parent(candidate(), decision_date="2024-01-02", source_archive_sha256="a" * 64, entry_state=entry, contract_state=contract)


def test_preserves_candidate_and_emits_multiple_distinct_policy_children():
    source = candidate()
    snapshot = copy.deepcopy(source)
    p = parent()
    policies = [OutcomePolicy("H5", "FIXED_ELAPSED_DAYS", 5, "NO_EARLY_EXERCISE_ASSUMPTION", "OWNER_APPROVED_SPEC"), OutcomePolicy("H10", "FIXED_ELAPSED_DAYS", 10, "NO_EARLY_EXERCISE_ASSUMPTION", "OWNER_APPROVED_SPEC")]
    out = attach_outcomes(p, policies)
    assert source == snapshot
    assert out["identity"]["candidate_key"] == "cand-1"
    assert [(x["identity"]["candidate_key"], x["identity"]["horizon_days"]) for x in out["outcomes"]] == [("cand-1", 5), ("cand-1", 10)]
    assert all(x["result"] is None and x["reason_code"] == "OWNER_HORIZON_OR_POLICY_DECISION_REQUIRED" for x in out["outcomes"])


def test_no_horizon_is_inferred_and_missing_evidence_is_preserved():
    p = parent(entry="MISSING", contract="UNRESOLVED")
    child = build_outcome_child(p, OutcomePolicy("EXPIRY", "EXPIRATION_SETTLEMENT", None, "SETTLEMENT_AND_ASSIGNMENT_UNRESOLVED", "OWNER_APPROVED_SPEC"))
    assert child["identity"]["horizon_days"] is None
    assert child["entry_availability"] == "MISSING"
    assert child["result"] is None
    assert p["parent_disposition"] == "PRESERVED_INELIGIBLE_WITH_EVIDENCE_GAP"


def test_refuses_returns_without_verified_entry_and_contract():
    p = parent(entry="MISSING", contract="UNRESOLVED")
    policy = OutcomePolicy("H5", "FIXED_ELAPSED_DAYS", 5, "LIFECYCLE_V1", "OWNER_APPROVED_SPEC")
    with pytest.raises(ParentContractError, match="cannot_attach_return"):
        build_outcome_child(p, policy, result={"pnl": 0})


def test_rejects_implicit_or_invalid_horizon_and_duplicate_children():
    with pytest.raises(ParentContractError, match="fixed_horizon"):
        OutcomePolicy("H?", "FIXED_ELAPSED_DAYS", None, "LIFE", "AUTH").validate()
    p = parent()
    policy = OutcomePolicy("H5", "FIXED_ELAPSED_DAYS", 5, "LIFE", "AUTH")
    with pytest.raises(ParentContractError, match="duplicate_outcome"):
        attach_outcomes(p, [policy, policy])


def test_horizon_timestamp_uses_elapsed_calendar_days_and_never_selects_future_quote():
    target = horizon_target_timestamp("2024-02-05T15:00:00-05:00", 5)
    assert target.isoformat() == "2024-02-10T20:00:00+00:00"
    observations = [
        {"timestamp": "2024-02-09T15:44:59-05:00", "observation_date": "2024-02-09"},
        {"timestamp": "2024-02-12T15:44:59-05:00", "observation_date": "2024-02-12"},
    ]
    assert select_observation_at_or_before(observations, target) == observations[0]
    with pytest.raises(ParentContractError, match="timezone_required"):
        horizon_target_timestamp("2024-02-05T15:00:00", 5)


def test_expiration_and_right_censoring_are_separate_from_horizon_marks():
    target = horizon_target_timestamp("2024-02-05T15:00:00-05:00", 10)
    assert classify_horizon_evidence(target_timestamp=target, expirations=["2024-02-15"], source_complete_through=target, selected_leg_observations=1) == "EXPIRATION_LIFECYCLE_REQUIRED"
    assert classify_horizon_evidence(target_timestamp=target, expirations=["2024-03-15"], source_complete_through=target.replace(day=12), selected_leg_observations=1) == "RIGHT_CENSORED"
    assert classify_horizon_evidence(target_timestamp=target, expirations=["2024-03-15"], source_complete_through=target, selected_leg_observations=0) == "MISSING_FUTURE_MARKET_DATA"
