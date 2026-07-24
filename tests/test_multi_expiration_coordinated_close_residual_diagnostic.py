from __future__ import annotations

from signalforge.backtesting import (
    multi_expiration_coordinated_close_residual_diagnostic as diagnostic,
)


def test_expected_counts_balance() -> None:
    assert (
        diagnostic.EXPECTED_COMPLETE_ROWS
        + diagnostic.EXPECTED_NON_COMPLETE_ROWS
        == diagnostic.EXPECTED_SELECTED_ROWS
    )


def test_expected_blocker_counts() -> None:
    assert diagnostic.EXPECTED_SELECTED_DATE_MISMATCHES == 10_067
    assert diagnostic.EXPECTED_MISSING_COMMON_DATE == 95_935
    assert diagnostic.EXPECTED_CONTRACT_ONLY_ROWS == 0


def test_summary_hash_is_pinned() -> None:
    assert (
        diagnostic.EXPECTED_PREFLIGHT_SUMMARY_SHA256
        == "6929c2ebc73a6c21315e9847d2f59f7c061ba94254f96ca0dedca7c2a03822ef"
    )


def test_exact_date_classification_sql_present() -> None:
    source = diagnostic.Path(diagnostic.__file__).read_text(
        encoding="utf-8"
    )
    assert "exact_same_layer_common" in source
    assert "exact_cross_layer_only" in source
    assert "exact_date_missing_one_or_more_legs" in source


def test_no_native_change_authorization() -> None:
    source = diagnostic.Path(diagnostic.__file__).read_text(
        encoding="utf-8"
    )
    assert '"economic_preflight_ready": False' in source
    assert '"native_engine_change_authorized": False' in source
