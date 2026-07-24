from __future__ import annotations

import json
from pathlib import Path

from signalforge.backtesting.feature_native_historical_leg_selection_replay import (
    blocked_output_row,
    build_feature_native_construction_leg_selection_replay,
    candidate_key,
    selected_output_row,
)


def candidate() -> dict:
    return {
        "symbol": "SPY",
        "decision_date": "2025-01-02",
        "date": "2025-01-02",
        "strategy": "long_call",
        "strategy_candidate_id": (
            "2025-01-02_SPY_long_call__5d__feature_native_v1"
        ),
        "holding_period_days": 5,
        "can_backtest_new_entry": True,
        "strategy_map_status": "discouraged",
        "strategy_family_status": "allowed",
        "asset_thesis_score": -1.0,
        "option_structure_score": 0.5,
        "regime_context_score": 0.0,
        "economic_map_score": -0.5,
        "candidate_source": (
            "feature_native_core_concrete_strategy_map"
        ),
        "option_behavior": {},
        "asset_behavior": {},
    }


def option() -> dict:
    return {
        "underlying_symbol": "SPY",
        "quote_date": "2025-01-02",
        "option_symbol": "SPY250110C00600000",
        "option_right": "call",
        "expiration": "2025-01-10",
        "dte": 8,
        "strike": 600.0,
        "underlying_price": 600.0,
        "bid": 4.8,
        "ask": 5.2,
        "mid_price": 5.0,
        "spread_pct": 0.08,
        "delta": 0.50,
        "moneyness": 1.0,
    }


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(
            json.dumps(row) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def test_candidate_key_uses_feature_native_contract() -> None:
    assert candidate_key(candidate()) == (
        "SPY",
        "2025-01-02",
    )


def test_selected_output_preserves_map_status() -> None:
    selection = {
        "leg_selection_state": "selected",
        "leg_selection_block_reasons": [],
        "selection_rule": "fixture",
        "selection_assumptions": [],
        "selected_leg_count": 1,
        "selected_legs": [],
        "entry_net_mid_debit": 5.0,
        "entry_net_mid_credit": None,
        "data_state": "complete",
    }
    output = selected_output_row(
        candidate=candidate(),
        selection=selection,
    )

    assert output["strategy_map_status"] == "discouraged"
    assert output["leg_selection_state"] == "selected"
    assert output["construction_owner"].endswith(
        ".leg_selection"
    )


def test_blocked_output_is_compact() -> None:
    selection = {
        "leg_selection_state": "blocked",
        "leg_selection_block_reasons": [
            "no_call_contract_available"
        ],
    }
    output = blocked_output_row(
        candidate=candidate(),
        selection=selection,
    )

    assert output["strategy"] == "long_call"
    assert output["leg_selection_block_reasons"] == [
        "no_call_contract_available"
    ]
    assert "option_behavior" not in output


def test_small_streaming_replay_selects_fixture(
    tmp_path: Path,
    monkeypatch,
) -> None:
    candidate_path = tmp_path / "candidates.jsonl"
    option_path = tmp_path / "options.jsonl"
    output_dir = tmp_path / "out"

    write_jsonl(candidate_path, [candidate()])
    write_jsonl(option_path, [option()])

    monkeypatch.setattr(
        (
            "signalforge.engines.strategy_selection."
            "leg_execution_rule_alignment."
            "load_default_base_strategy_map"
        ),
        lambda: {"strategies": []},
    )

    summary = build_feature_native_construction_leg_selection_replay(
        qualified_candidate_rows_path=candidate_path,
        option_rows_path=option_path,
        output_dir=output_dir,
        max_spread_pct=0.50,
        exit_buffer_days=1,
        enforce_production_contract=False,
    )

    assert summary["is_ready"] is True
    assert summary["input_qualified_candidate_row_count"] == 1
    assert summary["selected_leg_row_count"] == 1
    assert summary["blocked_leg_row_count"] == 0
    assert summary["missing_option_group_count"] == 0


def test_small_streaming_replay_partitions_block(
    tmp_path: Path,
) -> None:
    candidate_path = tmp_path / "candidates.jsonl"
    option_path = tmp_path / "options.jsonl"
    output_dir = tmp_path / "out"

    blocked_candidate = candidate()
    blocked_candidate["holding_period_days"] = 21
    blocked_candidate["strategy_candidate_id"] = (
        "2025-01-02_SPY_long_call__21d__feature_native_v1"
    )

    write_jsonl(candidate_path, [blocked_candidate])
    write_jsonl(option_path, [option()])

    summary = build_feature_native_construction_leg_selection_replay(
        qualified_candidate_rows_path=candidate_path,
        option_rows_path=option_path,
        output_dir=output_dir,
        max_spread_pct=0.50,
        exit_buffer_days=1,
        enforce_production_contract=False,
    )

    assert summary["is_ready"] is False
    assert summary["selected_leg_row_count"] == 0
    assert summary["blocked_leg_row_count"] == 1
    assert (
        summary["selected_leg_row_count"]
        + summary["blocked_leg_row_count"]
        == 1
    )
