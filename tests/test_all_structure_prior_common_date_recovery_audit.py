from __future__ import annotations

from signalforge.backtesting import all_structure_prior_common_date_recovery_audit as audit


def test_prior_window_bucket() -> None:
    assert audit.prior_window_bucket(None) == "99_not_recovered_within_15_days"
    assert audit.prior_window_bucket(1) == "01_within_1_calendar_days"
    assert audit.prior_window_bucket(2) == "03_within_3_calendar_days"
    assert audit.prior_window_bucket(5) == "05_within_5_calendar_days"
    assert audit.prior_window_bucket(9) == "10_within_10_calendar_days"
    assert audit.prior_window_bucket(15) == "15_within_15_calendar_days"


def test_expected_counts() -> None:
    assert audit.EXPECTED_RESIDUAL_ROWS == 2_346_562
    assert audit.EXPECTED_COMPLETE_ROWS == 2_588_664
    assert audit.EXPECTED_SOURCE_STRUCTURES == 6_023_199
    assert audit.EXPECTED_SOURCE_LEGS == 17_596_253


def test_prespecified_windows() -> None:
    assert audit.PRIOR_WINDOWS == (1, 3, 5, 10, 15)
    assert audit.DEFAULT_MAX_PRIOR_DAYS == 15
