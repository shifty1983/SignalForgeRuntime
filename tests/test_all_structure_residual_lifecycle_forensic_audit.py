from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from signalforge.backtesting import all_structure_residual_lifecycle_forensic_audit as audit


def test_normalized_option_symbol() -> None:
    assert audit.normalized_option_symbol(" spy  260117c00100000 ") == "SPY260117C00100000"


def test_raw_quote_validity_contract() -> None:
    assert audit.raw_quote_is_valid(quote_complete=1, bid=1.0, ask=1.2, mid=1.1)
    assert not audit.raw_quote_is_valid(quote_complete=0, bid=1.0, ask=1.2, mid=1.1)
    assert not audit.raw_quote_is_valid(quote_complete=1, bid=1.3, ask=1.2, mid=1.25)
    assert not audit.raw_quote_is_valid(quote_complete=1, bid=None, ask=1.2, mid=1.1)


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"target_after_expiration": True}, audit.REASON_INVALID_HORIZON),
        ({"original_common_layer_exists": True}, audit.REASON_MATERIALIZATION_INCONSISTENCY),
        ({"extension_common_layer_exists": True}, audit.REASON_RECOVERABLE_EXTENSION),
        ({"no_history_leg_count": 1, "legs_with_original_quote_count": 1}, audit.REASON_MISSING_HISTORY),
        ({"history_ended_before_target_leg_count": 1, "legs_with_original_quote_count": 1}, audit.REASON_HISTORY_ENDED),
        ({"history_starts_after_window_leg_count": 1, "legs_with_original_quote_count": 1}, audit.REASON_HISTORY_STARTS_LATE),
        ({"internal_window_gap_leg_count": 1, "legs_with_original_quote_count": 1}, audit.REASON_INTERNAL_GAP),
        (
            {"no_history_leg_count": 1, "history_ended_before_target_leg_count": 1, "legs_with_original_quote_count": 0},
            audit.REASON_MIXED_MISSING,
        ),
        ({"legs_with_original_quote_count": 2, "original_common_any_layer_exists": True}, audit.REASON_CROSS_LAYER),
        ({"legs_with_original_quote_count": 2}, audit.REASON_ASYNCHRONOUS),
    ],
)
def test_choose_primary_reason(kwargs: dict[str, object], expected: str) -> None:
    values: dict[str, object] = {
        "target_after_expiration": False,
        "original_common_layer_exists": False,
        "extension_common_layer_exists": False,
        "no_history_leg_count": 0,
        "history_ended_before_target_leg_count": 0,
        "history_starts_after_window_leg_count": 0,
        "internal_window_gap_leg_count": 0,
        "legs_with_original_quote_count": 0,
        "selected_leg_count": 2,
        "original_common_any_layer_exists": False,
    }
    values.update(kwargs)
    assert audit.choose_primary_reason(**values) == expected


def test_all_reason_names_are_unique() -> None:
    assert len(audit.ALL_REASONS) == len(set(audit.ALL_REASONS))


def test_year_partition_synthetic(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    connection = duckdb.connect()
    connection.execute("PRAGMA preserve_insertion_order=false")
    connection.execute(
        """
        CREATE TABLE outcomes_all(
            structure_id VARCHAR, source_strategy_candidate_id VARCHAR, symbol VARCHAR,
            decision_date DATE, decision_year INTEGER, strategy VARCHAR,
            holding_period_days INTEGER, lifecycle_policy_id VARCHAR,
            is_current_control BOOLEAN, target_exit_date DATE,
            earliest_expiration DATE, selected_leg_count INTEGER, data_state VARCHAR
        )
        """
    )
    structures = [
        ("s_async", "2026-01-01", "2026-02-01"),
        ("s_cross", "2026-01-01", "2026-02-01"),
        ("s_ext", "2026-01-01", "2026-02-01"),
        ("s_nohistory", "2026-01-01", "2026-02-01"),
        ("s_ended", "2026-01-01", "2026-02-01"),
        ("s_late", "2026-01-01", "2026-02-01"),
        ("s_gap", "2026-01-01", "2026-02-01"),
        ("s_consistency", "2026-01-01", "2026-02-01"),
        ("s_invalid", "2026-02-05", "2026-02-01"),
    ]
    for sid, target, expiration in structures:
        connection.execute(
            "INSERT INTO outcomes_all VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid,
                f"candidate_{sid}",
                "SPY",
                date(2025, 12, 20),
                2026,
                "test_spread",
                12,
                "scheduled_close_common_date.planning_25pct_fees.v1",
                False,
                target,
                expiration,
                2,
                "partial_missing_target_through_forward_common_date",
            ),
        )
    connection.execute("CREATE TABLE structures_all(structure_id VARCHAR)")
    connection.execute(
        """
        CREATE TABLE legs_all(
            structure_id VARCHAR, leg_index INTEGER, option_symbol VARCHAR,
            bid DOUBLE, ask DOUBLE, mid_price DOUBLE, volume DOUBLE,
            open_interest DOUBLE, dte DOUBLE
        )
        """
    )
    for sid, _, _ in structures:
        connection.execute("INSERT INTO structures_all VALUES (?)", (sid,))
        connection.execute("INSERT INTO legs_all VALUES (?,?,?,?,?,?,?,?,?)", (sid, 1, f"{sid}_A", 1.0, 1.2, 1.1, 10, 100, 30))
        connection.execute("INSERT INTO legs_all VALUES (?,?,?,?,?,?,?,?,?)", (sid, 2, f"{sid}_B", 1.0, 1.2, 1.1, 10, 100, 30))
    connection.execute(
        """
        CREATE TABLE quotes_valid(
            option_symbol_norm VARCHAR, quote_date DATE, layer_id VARCHAR,
            layer_type VARCHAR, source_path VARCHAR, bid DOUBLE, ask DOUBLE, mid DOUBLE
        )
        """
    )

    def quote(symbol: str, qdate: str, layer: str = "L1") -> None:
        connection.execute(
            "INSERT INTO quotes_valid VALUES (?,?,?,?,?,?,?,?)",
            (symbol.upper(), qdate, layer, "execution_feature", f"{layer}.jsonl", 1.0, 1.2, 1.1),
        )

    quote("s_async_A", "2026-01-01")
    quote("s_async_B", "2026-01-02")
    quote("s_cross_A", "2026-01-03", "L1")
    quote("s_cross_B", "2026-01-03", "L2")
    quote("s_ext_A", "2026-01-12")
    quote("s_ext_B", "2026-01-12")
    quote("s_nohistory_B", "2026-01-02")
    quote("s_ended_A", "2025-12-31")
    quote("s_ended_B", "2026-01-02")
    quote("s_late_A", "2026-01-13")
    quote("s_late_B", "2026-01-02")
    quote("s_gap_A", "2025-12-31")
    quote("s_gap_A", "2026-01-20")
    quote("s_gap_B", "2026-01-02")
    quote("s_consistency_A", "2026-01-04")
    quote("s_consistency_B", "2026-01-04")

    cache_root = tmp_path / "cache"
    stats = audit._ensure_quote_symbol_stats(connection, cache_root)
    entry = audit._build_year_partition(
        connection=connection,
        cache_root=cache_root,
        quote_symbol_stats_path=Path(stats["path"]),
        decision_year=2026,
        expected_row_count=len(structures),
        extension_days=5,
    )
    assert entry["row_count"] == len(structures)
    rows = dict(
        connection.execute("SELECT structure_id, primary_reason FROM audit_classifications").fetchall()
    )
    assert rows["s_async"] == audit.REASON_ASYNCHRONOUS
    assert rows["s_cross"] == audit.REASON_CROSS_LAYER
    assert rows["s_ext"] == audit.REASON_RECOVERABLE_EXTENSION
    assert rows["s_nohistory"] == audit.REASON_MISSING_HISTORY
    assert rows["s_ended"] == audit.REASON_HISTORY_ENDED
    assert rows["s_late"] == audit.REASON_HISTORY_STARTS_LATE
    assert rows["s_gap"] == audit.REASON_INTERNAL_GAP
    assert rows["s_consistency"] == audit.REASON_MATERIALIZATION_INCONSISTENCY
    assert rows["s_invalid"] == audit.REASON_INVALID_HORIZON


def test_expanded_cache_expected_state_counts() -> None:
    assert audit.EXPECTED_COMPLETE == 2_588_664
    assert audit.EXPECTED_MISSING_COMMON_DATE == 2_346_562
    assert audit.EXPECTED_MULTI_EXPIRATION == 1_087_756
    assert audit.EXPECTED_RISK_MISSING == 215
    assert audit.EXPECTED_EXECUTION_PRICE_KIND_FLIP == 2
