from __future__ import annotations

import json
from pathlib import Path

from signalforge.backtesting.feature_native_streaming_quote_outcome_replay import (
    build_feature_native_streaming_quote_outcome_replay,
    leg_row_key,
    scan_leg_contract,
)


def leg_row() -> dict:
    return {
        "symbol": "SPY",
        "date": "2025-01-02",
        "decision_date": "2025-01-02",
        "strategy": "long_call",
        "holding_period_days": 5,
        "leg_selection_id": "fixture__legs",
        "leg_selection_state": "selected",
        "strategy_map_status": "allowed",
        "economic_map_score": 0.5,
        "entry_net_mid_debit": 5.0,
        "selected_legs": [
            {
                "option_symbol": "SPY250110C00600000",
                "option_right": "call",
                "expiration": "2025-01-10",
                "strike": 600.0,
                "quantity": 1,
                "action": "buy",
                "mid_price": 5.0,
            }
        ],
    }


def option_rows() -> list[dict]:
    return [
        {
            "underlying_symbol": "SPY",
            "quote_date": "2025-01-02",
            "option_symbol": "SPY250110C00600000",
            "option_right": "call",
            "expiration": "2025-01-10",
            "dte": 8,
            "strike": 600.0,
            "bid": 4.8,
            "ask": 5.2,
            "mid_price": 5.0,
        },
        {
            "underlying_symbol": "SPY",
            "quote_date": "2025-01-07",
            "option_symbol": "SPY250110C00600000",
            "option_right": "call",
            "expiration": "2025-01-10",
            "dte": 3,
            "strike": 600.0,
            "bid": 5.8,
            "ask": 6.2,
            "mid_price": 6.0,
        },
    ]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(
            json.dumps(row) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def test_leg_row_key() -> None:
    assert leg_row_key(leg_row()) == (
        "SPY",
        "2025-01-02",
        "long_call",
        5,
    )


def test_scan_contract_collects_option_symbols(
    tmp_path: Path,
) -> None:
    path = tmp_path / "legs.jsonl"
    write_jsonl(path, [leg_row()])
    result = scan_leg_contract(path)

    assert result["row_count"] == 1
    assert result["needed_option_symbol_count"] == 1
    assert result["duplicate_leg_id_count"] == 0


def test_small_streaming_outcome_replay(
    tmp_path: Path,
) -> None:
    leg_path = tmp_path / "legs.jsonl"
    option_path = tmp_path / "options.jsonl"
    output_dir = tmp_path / "out"
    write_jsonl(leg_path, [leg_row()])
    write_jsonl(option_path, option_rows())

    summary = build_feature_native_streaming_quote_outcome_replay(
        selected_leg_rows_path=leg_path,
        option_rows_path=option_path,
        output_dir=output_dir,
        max_exit_search_days=2,
        chunk_size=1,
        enforce_production_contract=False,
    )

    assert summary["is_ready"] is True
    assert summary["input_leg_row_count"] == 1
    assert summary["output_row_count"] == 1
    assert summary["complete_outcome_row_count"] == 1
    assert summary["partial_outcome_row_count"] == 0
    assert summary["theoretical_lower_bound_violation_count"] == 0
    assert (
        summary["future_outcome_availability_violation_count"]
        == 0
    )


def test_partial_outcome_is_explicit(
    tmp_path: Path,
) -> None:
    leg_path = tmp_path / "legs.jsonl"
    option_path = tmp_path / "options.jsonl"
    output_dir = tmp_path / "out"
    write_jsonl(leg_path, [leg_row()])
    write_jsonl(option_path, option_rows()[:1])

    summary = build_feature_native_streaming_quote_outcome_replay(
        selected_leg_rows_path=leg_path,
        option_rows_path=option_path,
        output_dir=output_dir,
        max_exit_search_days=1,
        chunk_size=1,
        enforce_production_contract=False,
    )

    assert summary["is_ready"] is False
    assert summary["output_row_count"] == 1
    assert summary["complete_outcome_row_count"] == 0
    assert summary["partial_outcome_row_count"] == 1


def test_production_contract_is_term_fix_locked() -> None:
    from pathlib import Path

    source = Path(__file__).parents[1] / (
        "src/signalforge/backtesting/"
        "feature_native_streaming_quote_outcome_replay.py"
    )
    text = source.read_text(encoding="utf-8")

    assert 'contract["row_count"] != 77470' in text
    assert 'len(contract["strategy_counts"]) != 10' in text
    assert "selected_leg_input_count_not_70716" not in text
