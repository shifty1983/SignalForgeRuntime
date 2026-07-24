from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_noncomplete_policy_recovery_lock as lock,
)


def test_recovery_counts_balance() -> None:
    assert (
        lock.EXPECTED_SAME_RECOVERABLE
        + lock.EXPECTED_MULTI_RECOVERABLE
        == lock.EXPECTED_COMBINED_RECOVERABLE
    )
    assert (
        lock.EXPECTED_COMBINED_RECOVERABLE
        + lock.EXPECTED_REMAINING_NONCOMPLETE
        == lock.EXPECTED_NONCOMPLETE_WINNERS
    )
    assert (
        lock.EXPECTED_CURRENT_COMPLETE_WINNERS
        + lock.EXPECTED_COMBINED_RECOVERABLE
        == lock.EXPECTED_POTENTIAL_COMPLETE
    )


def test_same_policy_breakdown() -> None:
    assert (
        lock.EXPECTED_SAME_FORWARD
        + lock.EXPECTED_SAME_CROSS_LAYER
        + lock.EXPECTED_SAME_PRIOR
        == lock.EXPECTED_SAME_RECOVERABLE
    )
    assert lock.EXPECTED_SAME_PRIOR == 0


def test_multi_policy_breakdown() -> None:
    assert (
        lock.EXPECTED_MULTI_FORWARD
        + lock.EXPECTED_MULTI_PRIOR
        == lock.EXPECTED_MULTI_RECOVERABLE
    )
    assert (
        lock.EXPECTED_MULTI_RECOVERABLE
        == 42
    )


def test_candidate_type_counts_balance() -> None:
    assert (
        lock.EXPECTED_SAME_CONTROLS
        + lock.EXPECTED_SAME_ALTERNATIVES
        == lock.EXPECTED_SAME_RECOVERABLE
    )
    assert (
        lock.EXPECTED_MULTI_CONTROLS
        + lock.EXPECTED_MULTI_ALTERNATIVES
        == lock.EXPECTED_MULTI_RECOVERABLE
    )


def test_policy_ids_are_locked() -> None:
    assert (
        lock.SELECTED_SAME_POLICY_ID
        == "same_f15_x1_p05_s2000"
    )
    assert (
        lock.SELECTED_MULTI_POLICY_ID
        == "multi_f15_p10_s4000"
    )


def test_same_prior_close_bound_is_preserved() -> None:
    rationale = lock.LOCK_RATIONALE["same_expiration"]
    assert not rationale["prior_close_bound_changed"]
    assert rationale["outcome_blind"]


def test_multi_policy_is_bounded_elbow() -> None:
    assert (
        lock.EXPECTED_MULTI_RECOVERABLE
        / lock.REVIEW_MULTI_ENVELOPE_RECOVERABLE
        > 0.97
    )
    assert lock.LOCK_RATIONALE["multi_expiration"]["outcome_blind"]


def test_inputs_are_pinned() -> None:
    assert lock.EXPECTED_GRID_SUMMARY_SHA256 == (
        "f7b3dac056a9078ab755f91b1b410c53f7b1509ac417bfa586214f125e015f27"
    )
    assert lock.EXPECTED_GRID_SOURCE_SHA256 == (
        "c0cfc2abdbfaf69c61f52d8714bc782d44ccb340b755f9d7424621c36d631481"
    )


def test_lock_does_not_run_economics_or_portfolio() -> None:
    source = Path(lock.__file__).read_text(encoding="utf-8")
    assert '"economic_preflight_performed": False' in source
    assert '"outcome_rematerialization_performed": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source
