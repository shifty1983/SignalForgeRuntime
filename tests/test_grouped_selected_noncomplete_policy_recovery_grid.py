from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_noncomplete_policy_recovery_grid as grid,
)


def test_selected_counts_balance() -> None:
    assert (
        grid.EXPECTED_SAME_NONCOMPLETE
        + grid.EXPECTED_MULTI_NONCOMPLETE
        == grid.EXPECTED_NONCOMPLETE_WINNERS
    )
    assert (
        grid.EXPECTED_NONCOMPLETE_WINNERS
        < grid.EXPECTED_SELECTED_WINNERS
    )


def test_same_policy_grid_is_unique_and_complete() -> None:
    rows = grid.same_policy_grid()
    ids = [row["policy_id"] for row in rows]
    assert len(rows) == (
        len(grid.SAME_FORWARD_CAPS)
        * len(grid.SAME_CROSS_LAYER_FLAGS)
        * len(grid.SAME_PRIOR_CONFIGS)
    )
    assert len(ids) == len(set(ids))
    assert grid.LOCKED_SAME_POLICY_ID in ids
    assert grid.REVIEW_SAME_ENVELOPE_POLICY_ID in ids


def test_multi_policy_grid_is_unique_and_complete() -> None:
    rows = grid.multi_policy_grid()
    ids = [row["policy_id"] for row in rows]
    assert len(rows) == (
        len(grid.MULTI_FORWARD_CAPS)
        * len(grid.MULTI_PRIOR_CONFIGS)
    )
    assert len(ids) == len(set(ids))
    assert grid.LOCKED_MULTI_POLICY_ID in ids
    assert grid.REVIEW_MULTI_ENVELOPE_POLICY_ID in ids


def test_policy_ids_are_stable() -> None:
    assert (
        grid.same_policy_id(10, False, 5, 0.20)
        == grid.LOCKED_SAME_POLICY_ID
    )
    assert (
        grid.same_policy_id(15, True, 15, 0.50)
        == grid.REVIEW_SAME_ENVELOPE_POLICY_ID
    )
    assert (
        grid.multi_policy_id(10, 5, 0.20)
        == grid.LOCKED_MULTI_POLICY_ID
    )


def test_inputs_are_pinned() -> None:
    assert grid.EXPECTED_ROOT_CAUSE_SUMMARY_SHA256 == (
        "abba55bcba8219e56e4ea443abc31d87bbe5849a4a5c57b77e0201ab3514065a"
    )
    assert grid.EXPECTED_PRIOR_SUMMARY_SHA256 == (
        "426073a278782469506050695276d2d7913840038d90931963a94cdac8f3740f"
    )
    assert grid.EXPECTED_MULTI_SUMMARY_SHA256 == (
        "6a516880eee87fcb9c253b21413c7c9bb64dc315c5bfce394424a09d3301d0e7"
    )


def test_review_envelope_is_not_policy_selection() -> None:
    source = Path(grid.__file__).read_text(encoding="utf-8")
    assert '"review_envelope_is_not_selected_policy": True' in source
    assert '"policy_selected": False' in source
    assert '"economic_preflight_performed": False' in source


def test_no_outcome_or_portfolio_execution() -> None:
    source = Path(grid.__file__).read_text(encoding="utf-8")
    assert '"outcome_rematerialization_performed": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source


def test_policy_grid_is_outcome_blind() -> None:
    source = Path(grid.__file__).read_text(encoding="utf-8")
    assert '"future_profitability_used": False' in source
    assert '"realized_outcome_used_to_choose_policy": False' in source
