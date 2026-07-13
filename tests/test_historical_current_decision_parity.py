from __future__ import annotations

import json
from pathlib import Path

from signalforge.validation.historical_current_parity import (
    build_historical_current_decision_parity_audit,
)


BASE_MAP_PATH = Path("config/options_execution/base_strategy_execution_map_v1.json")


def _base_map() -> dict:
    return json.loads(BASE_MAP_PATH.read_text(encoding="utf-8-sig"))


def _legs(offset: float = 0.0) -> list[dict]:
    return [
        {
            "role": "long_call_debit_leg",
            "action": "BUY",
            "quantity": 1,
            "option_symbol": f"SPY_C_{500 + offset:g}",
            "option_right": "call",
            "expiration": "2026-08-21",
            "dte": 39,
            "strike": 500.0 + offset,
            "bid": 9.8,
            "ask": 10.2,
            "mid_price": 10.0,
            "delta": 0.58,
            "open_interest": 1000,
            "volume": 250,
            "spread_pct": 0.04,
        },
        {
            "role": "short_call_debit_leg",
            "action": "SELL",
            "quantity": 1,
            "option_symbol": f"SPY_C_{505 + offset:g}",
            "option_right": "call",
            "expiration": "2026-08-21",
            "dte": 39,
            "strike": 505.0 + offset,
            "bid": 7.2,
            "ask": 7.6,
            "mid_price": 7.4,
            "delta": 0.36,
            "open_interest": 900,
            "volume": 200,
            "spread_pct": 0.055,
        },
    ]


def _selection_row(day: int, symbol: str, realized_return: float) -> dict:
    decision_date = f"2026-06-{day:02d}"
    return {
        "decision_date": decision_date,
        "date": decision_date,
        "symbol": symbol,
        "selection_state": "selected",
        "selected_strategy": "bull_call_debit_spread",
        "selected_strategy_adjusted_return": realized_return,
        "selected_outcome_availability_date": "2026-07-10",
        "selected_training_window_end": "2026-05-31",
        "selected_data_state": "complete",
        "selected_outcome_state": "complete",
        "data_state": "complete",
        "outcome_state": "complete",
        "selection_uses_realized_outcome": False,
        "selection_uses_current_row_outcome": False,
        "selection_uses_future_rows": False,
        "selected_legs": _legs(float(day)),
        "entry_net_mid_debit": 2.6,
    }


def _resolved_rule(day: int, symbol: str) -> dict:
    return {
        "underlying_symbol": symbol,
        "quote_date": f"2026-06-{day:02d}",
        "strategy_name": "bull_call_debit_spread",
        "final_execution_state": "allowed",
        "can_backtest_new_entry": True,
        "requires_manual_review": False,
        "fill_price_mode": "mid_limit_with_slippage_guard",
        "max_allowed_relative_spread": 0.10,
        "blockers": [],
        "warnings": [],
    }


def test_real_historical_current_parity_passes_for_multiple_dates(tmp_path: Path) -> None:
    selection_rows = [
        _selection_row(3, "SPY", 0.25),
        _selection_row(10, "QQQ", -0.4),
        _selection_row(17, "IWM", 0.8),
    ]
    resolved = [
        _resolved_rule(3, "SPY"),
        _resolved_rule(10, "QQQ"),
        _resolved_rule(17, "IWM"),
    ]

    result = build_historical_current_decision_parity_audit(
        historical_selection_rows=selection_rows,
        resolved_execution_rule_rows=resolved,
        base_strategy_map=_base_map(),
        output_dir=tmp_path,
        sample_count=3,
    )

    assert result.report["is_ready"] is True
    assert result.report["blocker_count"] == 0
    assert result.report["ready_sample_count"] == 3
    assert all(result.report["checks"].values())
    assert all(detail["is_ready"] for detail in result.sample_details)


def test_parity_requires_requested_number_of_ready_samples(tmp_path: Path) -> None:
    result = build_historical_current_decision_parity_audit(
        historical_selection_rows=[_selection_row(3, "SPY", 0.25)],
        resolved_execution_rule_rows=[_resolved_rule(3, "SPY")],
        base_strategy_map=_base_map(),
        output_dir=tmp_path,
        sample_count=2,
    )

    assert result.report["is_ready"] is False
    assert "insufficient_ready_parity_samples" in result.report["blockers"]
    assert result.report["checks"]["minimum_sample_count_met"] is False
