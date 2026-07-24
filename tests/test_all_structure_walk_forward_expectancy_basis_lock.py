from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    all_structure_walk_forward_expectancy_basis_lock as lock,
)


def test_locked_hierarchy() -> None:
    assert lock.HIERARCHY == (
        "exact",
        "strategy_horizon_symbol",
        "strategy_horizon_profile",
        "strategy_horizon",
        "strategy",
        "global_geometry",
    )
    assert lock.MINIMUM_PRIOR_LABELED_COUNT == 100


def test_expected_chosen_counts_balance() -> None:
    assert (
        sum(lock.EXPECTED_CHOSEN_LEVEL_COUNTS.values())
        == lock.EXPECTED_LABEL_ELIGIBLE_ROWS
    )
    assert (
        lock.EXPECTED_CHOSEN_LEVEL_COUNTS[
            "insufficient_prior_labels"
        ]
        == lock.EXPECTED_REFERENCE_UNCOVERED_100
    )


def test_reference_coverage() -> None:
    assert (
        lock.EXPECTED_REFERENCE_COVERED_100
        + lock.EXPECTED_REFERENCE_UNCOVERED_100
        == lock.EXPECTED_LABEL_ELIGIBLE_ROWS
    )


def test_threshold_100_contract() -> None:
    assert (
        lock.EXPECTED_THRESHOLD_100_COUNTS["global_geometry"]
        == lock.EXPECTED_REFERENCE_COVERED_100
    )
    assert (
        lock.EXPECTED_THRESHOLD_100_COUNTS["exact"]
        == lock.EXPECTED_CHOSEN_LEVEL_COUNTS["exact"]
    )


def test_same_and_multi_expiration_balance() -> None:
    assert (
        lock.EXPECTED_SAME_EXPIRATION_ROWS
        + lock.EXPECTED_MULTI_EXPIRATION_ROWS
        == lock.EXPECTED_TOTAL_ROWS
    )
    assert (
        lock.EXPECTED_LABEL_ELIGIBLE_ROWS
        == lock.EXPECTED_TOTAL_ROWS
    )


def test_feature_input_hashes_pinned() -> None:
    assert lock.EXPECTED_FEATURE_SUMMARY_SHA256 == (
        "ab543bfa3d656e1b0a66cddabf4a30dd465ff20fac7c56ded36d9060cc1a94cc"
    )
    assert lock.EXPECTED_FEATURE_SOURCE_SHA256 == (
        "061147e2a27ee5cd2f32705204c8d105ff9eff012cb7389ce27dbb682778735a"
    )


def test_lock_retains_every_candidate() -> None:
    source = Path(lock.__file__).read_text(encoding="utf-8")
    assert (
        '"all_rule_compliant_structures_candidate_eligible": True'
        in source
    )
    assert '"multi_expiration_candidate_eligible": True' in source
    assert (
        '"positive_or_negative_expectancy_used_as_filter": False'
        in source
    )
    assert '"grouped_selection_authorized": False' in source
