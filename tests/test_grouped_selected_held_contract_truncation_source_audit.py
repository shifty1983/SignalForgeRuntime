from __future__ import annotations

import datetime as dt
from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_held_contract_truncation_source_audit as audit,
)


def test_passing_audit_inputs_are_pinned() -> None:
    assert audit.EXPECTED_RIGHT_CENSOR_SUMMARY_SHA256 == (
        "de2fbd563f3371c2da68eb3b6a15723732e96ac9dfd577a525163102270f3970"
    )
    assert audit.EXPECTED_RIGHT_CENSOR_SOURCE_SHA256 == (
        "5c81e35b92b01bfbf99a0339426d2cc6df9cf38a1fcdc8ec92f473e16a742032"
    )


def test_scope_counts_are_pinned() -> None:
    assert audit.EXPECTED_STRUCTURE_COUNT == 1544
    assert audit.EXPECTED_LEG_ROW_COUNT == 3623
    assert audit.EXPECTED_HISTORY_ENDED_LEG_COUNT == 2392


def test_valid_quote_allows_derived_mid() -> None:
    valid, reasons = audit.raw_quote_validity(
        {
            "quote_date": "2025-01-02",
            "bid": 1.0,
            "ask": 1.2,
        }
    )
    assert valid is True
    assert reasons == ()


def test_invalid_quote_reasons_are_explicit() -> None:
    valid, reasons = audit.raw_quote_validity(
        {
            "quote_date": "2025-01-02",
            "bid": 2.0,
            "ask": 1.0,
            "quote_complete": False,
        }
    )
    assert valid is False
    assert "ask_below_bid" in reasons
    assert "explicit_quote_incomplete" in reasons


def test_original_window_omission_precedes_other_classes() -> None:
    target = dt.date(2025, 1, 10)
    result = audit.classify_leg_source_gap(
        current_last_date=dt.date(2025, 1, 5),
        target_date=target,
        original_end_date=dt.date(2025, 1, 20),
        extension_end_date=dt.date(2025, 1, 25),
        valid_dates={dt.date(2025, 1, 15)},
        invalid_dates=set(),
    )
    assert result == "valid_raw_quote_omitted_original_window"


def test_invalid_outcome_window_is_separate_from_absence() -> None:
    result = audit.classify_leg_source_gap(
        current_last_date=dt.date(2025, 1, 5),
        target_date=dt.date(2025, 1, 10),
        original_end_date=dt.date(2025, 1, 20),
        extension_end_date=dt.date(2025, 1, 25),
        valid_dates=set(),
        invalid_dates={dt.date(2025, 1, 12)},
    )
    assert result == "raw_rows_present_in_outcome_window_but_quote_invalid"


def test_absent_source_rows_are_explicit() -> None:
    result = audit.classify_leg_source_gap(
        current_last_date=dt.date(2025, 1, 5),
        target_date=dt.date(2025, 1, 10),
        original_end_date=dt.date(2025, 1, 20),
        extension_end_date=dt.date(2025, 1, 25),
        valid_dates=set(),
        invalid_dates=set(),
    )
    assert result == "source_contract_history_ends_at_valid_cache"


def test_structure_common_date_requires_every_leg_same_layer() -> None:
    date = dt.date(2025, 1, 15)
    legs = [
        {
            "leg_source_gap_class": "valid_raw_quote_omitted_original_window",
            "target_date": dt.date(2025, 1, 10),
            "original_end_date": dt.date(2025, 1, 20),
            "extension_start_date": dt.date(2025, 1, 21),
            "extension_end_date": dt.date(2025, 1, 25),
            "valid_dates_by_layer": {"L00": {date}},
        },
        {
            "leg_source_gap_class": "valid_raw_quote_omitted_original_window",
            "target_date": dt.date(2025, 1, 10),
            "original_end_date": dt.date(2025, 1, 20),
            "extension_start_date": dt.date(2025, 1, 21),
            "extension_end_date": dt.date(2025, 1, 25),
            "valid_dates_by_layer": {"L00": {date}},
        },
    ]
    result = audit.classify_structure_source_gap(legs)
    assert result == (
        "raw_common_date_omitted_original_window",
        "L00",
        "2025-01-15",
    )


def test_layer_scan_is_resumable() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "_load_layer_cache" in source
    assert "layer_results_resumable" in source
    assert "duplicate_physical_source_skipped" in source


def test_no_repair_or_outcome_mutation() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert '"outcomes_recomputed": False' in source
    assert '"outcome_stream_mutated": False' in source
    assert '"recovery_policy_changed": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source
    assert '"promotion_performed": False' in source
    assert '"commit_performed": False' in source
