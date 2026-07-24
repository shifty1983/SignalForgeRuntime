from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    all_structure_grouped_ranked_selection_replay as replay,
)


def test_grouping_contract() -> None:
    assert replay.GROUP_KEYS == ("decision_date", "symbol")


def test_status_priority() -> None:
    assert replay.status_priority("scored_walk_forward") == 0
    assert replay.status_priority(
        "unscored_insufficient_prior_history"
    ) == 1
    assert replay.status_priority("unknown") == 99
    assert replay.status_priority(
        "unscored_multi_expiration_no_comparable_label"
    ) == 99


def test_ranking_order_contract() -> None:
    assert replay.RANKING_ORDER[1] == (
        "historical_positive_outcome_probability DESC NULLS LAST"
    )
    assert replay.RANKING_ORDER[2] == (
        "historical_expected_adjusted_return DESC NULLS LAST"
    )
    assert replay.RANKING_ORDER[3] == (
        "historical_positive_outcome_probability_wilson_lower_95 "
        "DESC NULLS LAST"
    )
    assert replay.RANKING_ORDER[-1] == "structure_id ASC"


def test_probability_bucket() -> None:
    assert replay.probability_bucket(None) == "unscored"
    assert replay.probability_bucket(0.0) == "00_10pct"
    assert replay.probability_bucket(0.499) == "40_50pct"
    assert replay.probability_bucket(1.0) == "90_100pct"


def test_current_outcome_columns_are_banned() -> None:
    assert "net_pnl_per_contract_dollars" in (
        replay.BANNED_RANKING_COLUMNS
    )
    assert "net_executable_adjusted_return" in (
        replay.BANNED_RANKING_COLUMNS
    )
    assert "is_current_control" in replay.BANNED_RANKING_COLUMNS


def test_expected_counts_balance() -> None:
    assert (
        replay.EXPECTED_SCORED_ROWS
        + replay.EXPECTED_INSUFFICIENT_HISTORY_ROWS
        == replay.EXPECTED_TOTAL_ROWS
    )
    assert (
        replay.EXPECTED_SAME_EXPIRATION_ROWS
        + replay.EXPECTED_MULTI_EXPIRATION_ROWS
        == replay.EXPECTED_TOTAL_ROWS
    )
    assert replay.EXPECTED_UNSCORED_MULTI_EXPIRATION_ROWS == 0


def test_feature_inputs_are_pinned() -> None:
    assert replay.EXPECTED_FEATURE_SUMMARY_SHA256 == (
        "f3811f7ae498b7ee7c0b853cdad2c9129d06c9fd4c4dde087f0cd48870d81f64"
    )
    assert replay.EXPECTED_FEATURE_SOURCE_SHA256 == (
        "8f6d298f48bde07fb1045252d3fb0d62b4cc734425dcfd00324807e310a1b617"
    )


def test_multi_expiration_geometry_is_ranked_normally() -> None:
    source = Path(replay.__file__).read_text(encoding="utf-8")
    assert "unscored_multi_expiration_no_comparable_label" not in source
    assert "symbol_date_same_expiration_count" in source
    assert "symbol_date_multi_expiration_count" in source
    assert "selected_multi_expiration_count" in source
    assert (
        '"positive_or_negative_expectancy_used_as_filter": False'
        in source
    )
