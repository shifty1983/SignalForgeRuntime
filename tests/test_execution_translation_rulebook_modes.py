from __future__ import annotations

import copy
import json
from pathlib import Path

from signalforge.engines.execution.translation_rulebook import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_execution_translation_rulebook,
    build_portfolio_execution_translation_rulebook,
)


BASE_MAP_PATH = Path("config/options_execution/base_strategy_execution_map_v1.json")


def load_base_map() -> dict:
    return json.loads(BASE_MAP_PATH.read_text(encoding="utf-8-sig"))


def debit_spread_legs() -> list[dict]:
    return [
        {
            "role": "long_call_debit_leg",
            "action": "BUY",
            "quantity": 1,
            "option_symbol": "SPY_C_500",
            "option_right": "call",
            "expiration": "2026-08-21",
            "dte": 39,
            "strike": 500.0,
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
            "option_symbol": "SPY_C_505",
            "option_right": "call",
            "expiration": "2026-08-21",
            "dte": 39,
            "strike": 505.0,
            "bid": 7.2,
            "ask": 7.6,
            "mid_price": 7.4,
            "delta": 0.36,
            "open_interest": 900,
            "volume": 200,
            "spread_pct": 0.055,
        },
    ]


def current_sized_row() -> dict:
    return {
        "position_sizing_id": "position_1",
        "decision_mode": CURRENT_DECISION_MODE,
        "sizing_scope": "risk_budget_only",
        "sizing_state": "sized",
        "decision_date": "2026-07-13",
        "symbol": "SPY",
        "selected_strategy": "bull_call_debit_spread",
        "target_max_loss_dollars": 1000.0,
        "current_account_equity": 100000.0,
        "selected_legs": debit_spread_legs(),
        "entry_net_mid_debit": 2.6,
        "realized_return": None,
        "realized_pnl_dollars": None,
    }


def resolved_rule(state: str = "allowed") -> dict:
    return {
        "underlying_symbol": "SPY",
        "quote_date": "2026-07-13",
        "strategy_name": "bull_call_debit_spread",
        "final_execution_state": state,
        "can_backtest_new_entry": state in {"allowed", "conditional"},
        "requires_manual_review": state == "manual_review",
        "fill_price_mode": "mid_limit_with_slippage_guard",
        "max_allowed_relative_spread": 0.10,
        "blockers": [],
        "warnings": [],
    }


def sizing_summary(mode: str, state: str = "current_position_sizing_ready") -> dict:
    return {
        "is_ready": True,
        "decision_mode": mode,
        "decision_state": state,
    }


def test_static_rulebook_maps_all_strategy_close_and_defense_rules():
    rulebook = build_execution_translation_rulebook(load_base_map())

    assert rulebook["is_ready"] is True
    assert rulebook["strategy_count"] == 10
    assert rulebook["close_rule_mapped_strategy_count"] == 10
    assert rulebook["defense_rule_mapped_strategy_count"] == 10
    assert rulebook["paper_trade_supported"] is True
    assert rulebook["live_trade_supported"] is False


def test_current_mode_translates_unresolved_sized_trade_and_calculates_quantity(tmp_path):
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[current_sized_row()],
        position_sizing_summary=sizing_summary(CURRENT_DECISION_MODE),
        resolved_execution_rule_rows=[resolved_rule()],
        base_strategy_map=load_base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "current_execution_translation_ready"
    row = result.rows[0]
    assert row["translation_state"] == "current_execution_translation_ready"
    assert row["midpoint_max_loss_per_contract_dollars"] == 260.0
    assert row["max_loss_per_contract_dollars"] == 265.2
    assert row["contract_quantity"] == 3
    assert row["estimated_total_max_loss_dollars"] == 795.6
    assert row["order_submission_allowed"] is False
    assert row["requires_manual_approval"] is True
    assert row["close_instruction"]["profit_target_price"] is not None
    assert row["defense_instruction"]["defense_rules"]


def test_current_mode_valid_no_trade_is_ready(tmp_path):
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[],
        position_sizing_summary=sizing_summary(CURRENT_DECISION_MODE, "valid_no_trade"),
        resolved_execution_rule_rows=[],
        base_strategy_map=load_base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "valid_no_trade"
    assert result.rows == []


def test_current_mode_blocks_realized_outcome_leakage(tmp_path):
    row = current_sized_row()
    row["realized_return"] = 1.25

    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[row],
        position_sizing_summary=sizing_summary(CURRENT_DECISION_MODE),
        resolved_execution_rule_rows=[resolved_rule()],
        base_strategy_map=load_base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is False
    assert result.summary["decision_state"] == "blocked"
    assert any(
        reason.startswith("current_mode_realized_outcome_present")
        for reason in result.summary["blockers"]
    )


def test_historical_translation_is_outcome_independent(tmp_path):
    row = current_sized_row()
    row["decision_mode"] = HISTORICAL_REPLAY_MODE
    row["contract_quantity"] = 2
    row["realized_return"] = -1.0
    row["realized_pnl_dollars"] = -520.0

    first = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[row],
        position_sizing_summary=sizing_summary(HISTORICAL_REPLAY_MODE, "historical_position_sizing_ready"),
        resolved_execution_rule_rows=[resolved_rule()],
        base_strategy_map=load_base_map(),
        output_dir=tmp_path / "first",
        mode=HISTORICAL_REPLAY_MODE,
    )

    changed = copy.deepcopy(row)
    changed["realized_return"] = 9.0
    changed["realized_pnl_dollars"] = 99999.0

    second = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[changed],
        position_sizing_summary=sizing_summary(HISTORICAL_REPLAY_MODE, "historical_position_sizing_ready"),
        resolved_execution_rule_rows=[resolved_rule()],
        base_strategy_map=load_base_map(),
        output_dir=tmp_path / "second",
        mode=HISTORICAL_REPLAY_MODE,
    )

    assert first.summary["is_ready"] is True
    assert second.summary["is_ready"] is True
    assert first.rows == second.rows
    assert first.summary["outcome_fields_used_for_translation"] == []


def test_missing_resolved_rule_is_system_blocker(tmp_path):
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[current_sized_row()],
        position_sizing_summary=sizing_summary(CURRENT_DECISION_MODE),
        resolved_execution_rule_rows=[],
        base_strategy_map=load_base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is False
    assert "missing_resolved_execution_rule" in result.summary["blockers"]


def test_manual_review_is_valid_paper_review_not_live_authorization(tmp_path):
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[current_sized_row()],
        position_sizing_summary=sizing_summary(CURRENT_DECISION_MODE),
        resolved_execution_rule_rows=[resolved_rule("manual_review")],
        base_strategy_map=load_base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "paper_review_required"
    assert result.rows[0]["translation_state"] == "paper_review_required"
    assert result.rows[0]["paper_trade_supported"] is True
    assert result.rows[0]["live_trade_supported"] is False
