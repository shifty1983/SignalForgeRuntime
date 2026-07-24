from __future__ import annotations

import datetime as dt
from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_held_contract_external_backfill_request_manifest as manifest,
)


def test_passing_inputs_are_pinned() -> None:
    assert manifest.EXPECTED_SOURCE_AUDIT_SUMMARY_SHA256 == (
        "54c73a0b56c20888bf67fa4cf11fb399ce6017f324dfdc5ef1fc5c4840daffac"
    )
    assert manifest.EXPECTED_SOURCE_AUDIT_SOURCE_SHA256 == (
        "02ff4b2f11b9d30ba08e8c21847d7462562b5e34d3d950b9c5e0737f45f39046"
    )
    assert manifest.EXPECTED_LEG_AUDIT_SHA256 == (
        "78dd48f447af0214100a61ef744893f61a711820471b429eea666cbe03d33ebb"
    )


def test_scope_counts_are_pinned() -> None:
    assert manifest.EXPECTED_STRUCTURE_COUNT == 1544
    assert manifest.EXPECTED_HISTORY_ENDED_LEG_COUNT == 2392
    assert manifest.EXPECTED_TARGET_OPTION_SYMBOL_COUNT == 2107
    assert manifest.EXPECTED_DIRECT_RAW_RECOVERY_COUNT == 0


def test_priority_mapping_is_prespecified() -> None:
    assert manifest.priority_for_leg(
        "raw_rows_present_in_outcome_window_but_quote_invalid"
    ) == (1, "replace_invalid_outcome_window_quotes")
    assert manifest.priority_for_leg(
        "raw_invalid_rows_continue_but_stop_before_target"
    ) == (2, "replace_invalid_partial_history_and_extend")
    assert manifest.priority_for_leg(
        "source_contract_history_ends_at_valid_cache"
    ) == (3, "acquire_missing_contract_lifecycle_quotes")


def test_intervals_merge_when_adjacent() -> None:
    result = manifest.merge_intervals(
        [
            (dt.date(2025, 1, 1), dt.date(2025, 1, 5)),
            (dt.date(2025, 1, 6), dt.date(2025, 1, 10)),
        ]
    )
    assert result == [
        (dt.date(2025, 1, 1), dt.date(2025, 1, 10))
    ]


def test_disjoint_intervals_remain_separate() -> None:
    result = manifest.merge_intervals(
        [
            (dt.date(2025, 1, 1), dt.date(2025, 1, 5)),
            (dt.date(2025, 1, 8), dt.date(2025, 1, 10)),
        ]
    )
    assert result == [
        (dt.date(2025, 1, 1), dt.date(2025, 1, 5)),
        (dt.date(2025, 1, 8), dt.date(2025, 1, 10)),
    ]


def test_occ_parser_extracts_identity() -> None:
    result = manifest.parse_occ_symbol(
        "XOP250321P00125000"
    )
    assert result["contract_root"] == "XOP"
    assert result["expiration"] == "2025-03-21"
    assert result["option_right"] == "put"
    assert result["strike"] == 125.0
    assert result["occ_parse_state"] == "parsed"


def test_required_quote_fields_are_minimal() -> None:
    assert manifest.REQUIRED_QUOTE_FIELDS == (
        "option_symbol",
        "quote_date",
        "bid",
        "ask",
    )


def test_manifest_preserves_common_date_requirement() -> None:
    source = Path(manifest.__file__).read_text(encoding="utf-8")
    assert '"same_layer_common_date_required": True' in source
    assert "acceptable_primary_outcome_window" in source
    assert "acceptable_extension_window" in source


def test_data_receipt_does_not_authorize_outcome_fill() -> None:
    source = Path(manifest.__file__).read_text(encoding="utf-8")
    assert '"ingestion_authorized": False' in source
    assert '"outcome_fill_authorized": False' in source
    assert '"data_acquisition_performed": False' in source


def test_no_mutation_or_training() -> None:
    source = Path(manifest.__file__).read_text(encoding="utf-8")
    assert '"outcomes_recomputed": False' in source
    assert '"outcome_stream_mutated": False' in source
    assert '"recovery_policy_changed": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source
    assert '"promotion_performed": False' in source
    assert '"commit_performed": False' in source



def test_optional_extension_window_is_empty_when_no_days_exist() -> None:
    result = manifest.format_optional_window(
        dt.date(2025, 3, 22),
        dt.date(2025, 3, 21),
    )
    assert result == (False, 0, "")


def test_optional_extension_window_is_ordered_when_available() -> None:
    result = manifest.format_optional_window(
        dt.date(2025, 3, 22),
        dt.date(2025, 3, 26),
    )
    assert result == (
        True,
        5,
        "2025-03-22..2025-03-26",
    )


def test_manifest_forbids_reversed_extension_window_strings() -> None:
    source = Path(manifest.__file__).read_text(encoding="utf-8")
    assert "no_reversed_extension_window_strings" in source
    assert "all_extension_windows_valid_or_empty" in source
    assert '"extension_window_available"' in source
    assert '"extension_window_days"' in source
