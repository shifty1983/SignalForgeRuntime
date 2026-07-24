from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    all_structure_label_availability_confidence_features as features,
)


def test_expected_counts_balance() -> None:
    assert (
        features.EXPECTED_SAME_EXPIRATION_ROWS
        + features.EXPECTED_MULTI_EXPIRATION_ROWS
        == features.EXPECTED_TOTAL_ROWS
    )
    assert (
        features.EXPECTED_SAME_EXPIRATION_LABELED_ROWS
        + features.EXPECTED_CENSORED_SAME_EXPIRATION_ROWS
        == features.EXPECTED_SAME_EXPIRATION_ROWS
    )
    assert (
        features.EXPECTED_MULTI_EXPIRATION_LABELED_ROWS
        + features.EXPECTED_CENSORED_MULTI_EXPIRATION_ROWS
        == features.EXPECTED_MULTI_EXPIRATION_ROWS
    )
    assert (
        features.EXPECTED_SAME_EXPIRATION_LABELED_ROWS
        + features.EXPECTED_MULTI_EXPIRATION_LABELED_ROWS
        == features.EXPECTED_LABELED_ROWS
    )
    assert features.EXPECTED_LABEL_ELIGIBLE_ROWS == features.EXPECTED_TOTAL_ROWS


def test_label_source_counts_balance() -> None:
    assert (
        features.EXPECTED_SCHEDULED_LABEL_ROWS
        + features.EXPECTED_PRIOR_CLOSE_LABEL_ROWS
        + features.EXPECTED_MULTI_EXPIRATION_CLOSE_LABEL_ROWS
        == features.EXPECTED_LABELED_ROWS
    )


def test_bucket_boundaries() -> None:
    assert features.entry_dte_bucket(None) == "missing"
    assert features.entry_dte_bucket(14) == "00_le_14"
    assert features.entry_dte_bucket(15) == "01_15_30"
    assert features.spread_bucket(0.10) == "00_0_to_10pct"
    assert features.spread_bucket(0.11) == "01_10_to_25pct"
    assert features.open_interest_bucket(0) == "00_zero"
    assert features.open_interest_bucket(10) == "02_10_to_49"
    assert features.volume_bucket(500) == "05_ge_500"


def test_confidence_tiers() -> None:
    assert features.confidence_tier(0) == "00_none"
    assert features.confidence_tier(29) == "01_thin_1_29"
    assert features.confidence_tier(30) == "02_basic_30_99"
    assert features.confidence_tier(100) == "03_moderate_100_249"
    assert features.confidence_tier(250) == "04_strong_250_999"
    assert features.confidence_tier(1000) == "05_deep_ge_1000"


def test_hierarchy_contract() -> None:
    assert features.HIERARCHY_LEVELS[0] == "exact"
    assert features.HIERARCHY_LEVELS[-1] == "global_geometry"
    assert features.REFERENCE_MIN_LABELED_COUNT == 100
    assert features.EVIDENCE_THRESHOLDS == (30, 100, 250, 500)


def test_feature_sql_excludes_same_day_history() -> None:
    source = Path(features.__file__).read_text(encoding="utf-8")
    assert "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING" in source
    assert "outcome_values_used_in_confidence_features" in source


def test_all_rule_compliant_structures_are_feature_eligible() -> None:
    source = Path(features.__file__).read_text(encoding="utf-8")
    assert "1::INTEGER AS label_eligible_flag" in source
    assert '"current_period_label_availability_used_as_filter": False' in source


def test_multi_expiration_geometry_contract() -> None:
    source = Path(features.__file__).read_text(encoding="utf-8")
    assert features.MULTI_EXPIRATION_LABEL_SOURCE in source
    assert "o.data_state='multi_expiration_contract_only'" in source
    assert "'multi_expiration_close'" in source
    assert "'censored_multi_expiration'" in source


def test_merged_input_contract_is_pinned() -> None:
    assert features.EXPECTED_MERGED_SUMMARY_SHA256 == (
        "ef32184bca103bd59edb63c980e7ce3091698b53a2123fa306e02d87019efc80"
    )
    assert features.EXPECTED_MERGED_SOURCE_SHA256 == (
        "58efa734e7bbc71baade17b3392def824f1324f8e4e09041ad7011845edaece3"
    )
