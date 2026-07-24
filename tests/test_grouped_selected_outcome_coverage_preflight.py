from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_outcome_coverage_preflight as preflight,
)


def test_selected_counts_balance() -> None:
    assert (
        preflight.EXPECTED_SCORED_WINNERS
        + preflight.EXPECTED_INSUFFICIENT_WINNERS
        == preflight.EXPECTED_WINNERS
    )
    assert (
        preflight.EXPECTED_SAME_EXPIRATION_WINNERS
        + preflight.EXPECTED_MULTI_EXPIRATION_WINNERS
        == preflight.EXPECTED_WINNERS
    )


def test_outcome_counts_balance() -> None:
    assert (
        preflight.EXPECTED_COMPLETE_WINNERS
        + preflight.EXPECTED_NONCOMPLETE_WINNERS
        == preflight.EXPECTED_WINNERS
    )
    assert (
        preflight.EXPECTED_COMPLETE_SAME_EXPIRATION
        + preflight.EXPECTED_COMPLETE_MULTI_EXPIRATION
        == preflight.EXPECTED_COMPLETE_WINNERS
    )


def test_censoring_policy_prohibits_future_backfill() -> None:
    policy = preflight.CENSORING_POLICY
    assert policy[
        "all_selected_winners_retained_in_decision_stream"
    ]
    assert not policy[
        "noncomplete_outcomes_assigned_zero_pnl"
    ]
    assert not policy[
        "noncomplete_winners_replaced_by_lower_ranked_candidates"
    ]
    assert not policy[
        "capital_reallocated_after_observing_missing_outcome"
    ]


def test_probability_not_authorized_for_sizing() -> None:
    policy = preflight.CENSORING_POLICY
    assert not policy["raw_probability_allowed_for_position_sizing"]
    assert policy["rank_order_allowed_for_candidate_selection"]
    assert policy["fixed_prespecified_risk_sizing_required"]


def test_probability_bucket_sql() -> None:
    sql = preflight.probability_bucket_sql("x")
    assert "x.historical_positive_outcome_probability" in sql
    assert "'unscored'" in sql
    assert "'05_90_100pct'" in sql


def test_inputs_are_pinned() -> None:
    assert preflight.EXPECTED_SELECTION_SUMMARY_SHA256 == (
        "075835a61b2b2239f2c779226dc057e7c4cf30376c0d5204dfe6b9b9febcb16b"
    )
    assert preflight.EXPECTED_SELECTION_SOURCE_SHA256 == (
        "d08b58e3b0cd0a3d6f2c45a7f06c6a5ccef2cc93fa4aa9907daf45541a130dbe"
    )


def test_no_portfolio_execution_in_preflight() -> None:
    source = Path(preflight.__file__).read_text(encoding="utf-8")
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source
