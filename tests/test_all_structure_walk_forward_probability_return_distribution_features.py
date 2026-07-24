from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    all_structure_walk_forward_probability_return_distribution_features as features,
)


def test_expected_counts_balance() -> None:
    assert (
        features.EXPECTED_SAME_EXPIRATION_ROWS
        + features.EXPECTED_MULTI_EXPIRATION_ROWS
        == features.EXPECTED_TOTAL_ROWS
    )
    assert (
        features.EXPECTED_SCORED_ROWS
        + features.EXPECTED_INSUFFICIENT_HISTORY_ROWS
        == features.EXPECTED_TOTAL_ROWS
    )
    assert features.EXPECTED_UNSCORED_MULTI_EXPIRATION_ROWS == 0


def test_locked_hierarchy_and_threshold() -> None:
    assert features.MINIMUM_PRIOR_LABELED_COUNT == 100
    assert features.HIERARCHY == (
        "exact",
        "strategy_horizon_symbol",
        "strategy_horizon_profile",
        "strategy_horizon",
        "strategy",
        "global_geometry",
    )


def test_chosen_level_counts_balance() -> None:
    assert (
        sum(features.EXPECTED_CHOSEN_LEVEL_COUNTS.values())
        == features.EXPECTED_TOTAL_ROWS
    )
    assert (
        features.EXPECTED_CHOSEN_LEVEL_COUNTS[
            "insufficient_prior_labels"
        ]
        == features.EXPECTED_INSUFFICIENT_HISTORY_ROWS
    )


def test_wilson_lower_bound() -> None:
    value = features.wilson_lower_bound(60, 100)
    assert value is not None
    assert 0.49 < value < 0.51
    assert features.wilson_lower_bound(0, 0) is None


def test_confidence_tiers() -> None:
    assert features.confidence_tier(99) == "00_unscored_lt_100"
    assert features.confidence_tier(100) == "01_moderate_100_249"
    assert features.confidence_tier(250) == "02_strong_250_999"
    assert features.confidence_tier(1000) == "03_deep_1000_4999"
    assert features.confidence_tier(5000) == "04_very_deep_ge_5000"


def test_output_contract_excludes_current_outcomes() -> None:
    for column in features.BANNED_OUTPUT_COLUMNS:
        assert column not in features.OUTPUT_COLUMNS
    assert "historical_positive_outcome_probability" in features.OUTPUT_COLUMNS
    assert "historical_expected_adjusted_return" in features.OUTPUT_COLUMNS
    assert (
        "historical_multi_expiration_close_label_fraction"
        in features.OUTPUT_COLUMNS
    )


def test_history_window_excludes_current_date() -> None:
    source = Path(features.__file__).read_text(encoding="utf-8")
    assert "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING" in source


def test_wilson_output_is_explicitly_clamped() -> None:
    source = Path(features.__file__).read_text(encoding="utf-8")
    wilson_section = source.split(
        "AS historical_positive_outcome_probability_wilson_lower_95", 1
    )[0].rsplit("CASE", 1)[-1]
    assert "GREATEST(" in wilson_section
    assert "LEAST(" in wilson_section
    assert "clamp_floating_point_result_to_closed_unit_interval" in source


def test_multi_expiration_candidates_are_scored() -> None:
    source = Path(features.__file__).read_text(encoding="utf-8")
    assert "unscored_multi_expiration_no_comparable_label" not in source
    assert "not_applicable_multi_expiration" not in source
    assert '"multi_expiration_candidates_scored": True' in source
    assert features.MULTI_EXPIRATION_LABEL_SOURCE in source


def test_expanded_input_hashes_are_pinned() -> None:
    assert features.EXPECTED_BASIS_LOCK_SUMMARY_SHA256 == (
        "843d6f495b7a64a63ef2f62492b38a1d2fc1351ebd2d1d5327a34e62030db017"
    )
    assert features.EXPECTED_BASIS_LOCK_SOURCE_SHA256 == (
        "b305b480ac24e061bb63c9a0756cfaa02151e2ed13ba4b9853401e3e6113df62"
    )
    assert features.EXPECTED_FEATURE_SUMMARY_SHA256 == (
        "ab543bfa3d656e1b0a66cddabf4a30dd465ff20fac7c56ded36d9060cc1a94cc"
    )
    assert features.EXPECTED_FEATURE_SOURCE_SHA256 == (
        "061147e2a27ee5cd2f32705204c8d105ff9eff012cb7389ce27dbb682778735a"
    )
