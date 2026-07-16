from __future__ import annotations

import json
from pathlib import Path

from signalforge.engines.execution.capacity_policy import (
    HYBRID_BALANCED_EXECUTION_CAPACITY_POLICY,
)
from signalforge.engines.execution.translation_rulebook import (
    CURRENT_DECISION_MODE,
    build_portfolio_execution_translation_rulebook,
)
from signalforge.engines.portfolio_construction.position_sizing import (
    HISTORICAL_REPLAY_MODE,
    build_portfolio_position_sizing_replay,
)


BASE_MAP_PATH = Path("config/options_execution/base_strategy_execution_map_v1.json")


def base_map() -> dict:
    return json.loads(BASE_MAP_PATH.read_text(encoding="utf-8-sig"))


def resolved_rule(strategy: str = "long_call") -> dict:
    return {
        "underlying_symbol": "SPY",
        "quote_date": "2026-07-13",
        "strategy_name": strategy,
        "final_execution_state": "allowed",
        "can_backtest_new_entry": True,
        "fill_price_mode": "mid_limit_with_slippage_guard",
        "max_allowed_relative_spread": 0.60,
        "blockers": [],
        "warnings": [],
    }


def long_call_leg(*, spread_pct: float) -> list[dict]:
    return [
        {
            "role": "long_call",
            "action": "BUY",
            "quantity": 1,
            "option_symbol": "SPY_C_500",
            "option_right": "call",
            "expiration": "2026-08-21",
            "dte": 39,
            "strike": 500.0,
            "bid": 0.09,
            "ask": 0.11,
            "mid_price": 0.10,
            "delta": 0.55,
            "open_interest": 100,
            "volume": 20,
            "spread_pct": spread_pct,
        }
    ]


def current_row(*, spread_pct: float) -> dict:
    return {
        "position_sizing_id": "position_1",
        "decision_mode": CURRENT_DECISION_MODE,
        "sizing_scope": "risk_budget_only",
        "sizing_state": "sized",
        "decision_date": "2026-07-13",
        "symbol": "SPY",
        "selected_strategy": "long_call",
        "target_max_loss_dollars": 1000.0,
        "current_account_equity": 100000.0,
        "selected_legs": long_call_leg(spread_pct=spread_pct),
        "entry_net_mid_debit": 0.10,
        "realized_return": None,
        "realized_pnl_dollars": None,
    }


def sizing_summary() -> dict:
    return {
        "is_ready": True,
        "decision_mode": CURRENT_DECISION_MODE,
        "decision_state": "current_position_sizing_ready",
    }


def test_clean_trade_keeps_normal_risk_based_quantity(tmp_path) -> None:
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[current_row(spread_pct=0.10)],
        position_sizing_summary=sizing_summary(),
        resolved_execution_rule_rows=[resolved_rule()],
        base_strategy_map=base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        execution_capacity_policy=HYBRID_BALANCED_EXECUTION_CAPACITY_POLICY,
    )

    row = result.rows[0]
    assert row["translation_state"] == "current_execution_translation_ready"
    assert row["execution_policy_state"] == "clean_trade_normal_risk_size"
    assert row["contract_quantity_before_capacity"] == 98
    assert row["contract_quantity"] == 98
    assert row["max_loss_per_contract_dollars"] == 10.2


def test_recoverable_spread_blocker_is_capacity_limited(tmp_path) -> None:
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[current_row(spread_pct=0.50)],
        position_sizing_summary=sizing_summary(),
        resolved_execution_rule_rows=[resolved_rule()],
        base_strategy_map=base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        execution_capacity_policy="hybrid_balanced",
    )

    row = result.rows[0]
    assert row["translation_state"] == "current_execution_translation_ready"
    assert row["translation_blockers"] == []
    assert row["recoverable_execution_blockers"] == [
        "leg_1_spread_above_limit"
    ]
    assert row["execution_capacity_recovery_applied"] is True
    assert row["contract_quantity_before_capacity"] == 98
    assert row["contract_quantity"] == 10
    assert row["execution_capacity_diagnostics"]["limiting_capacity_sources"] == [
        "minimum_leg_volume_fraction"
    ]


def test_strict_default_still_rejects_recoverable_blocker(tmp_path) -> None:
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[current_row(spread_pct=0.50)],
        position_sizing_summary=sizing_summary(),
        resolved_execution_rule_rows=[resolved_rule()],
        base_strategy_map=base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    row = result.rows[0]
    assert row["translation_state"] == "valid_no_trade"
    assert row["translation_blockers"] == ["leg_1_spread_above_limit"]
    assert row["contract_quantity"] == 0


def test_execution_aware_historical_replay_uses_shared_policy(tmp_path) -> None:
    sequence_row = {
        "sequence_id": "sequence_1",
        "sequence_index": 1,
        "trade_key": "2026-07-13|SPY|long_call",
        "decision_date": "2026-07-13",
        "selected_outcome_availability_date": "2026-08-13",
        "portfolio_realization_date": "2026-08-13",
        "symbol": "SPY",
        "selected_strategy": "long_call",
        "portfolio_usable": True,
        "portfolio_skip_reasons": [],
        "realized_return": 1.0,
        "selected_legs": long_call_leg(spread_pct=0.50),
        "entry_net_mid_debit": 0.10,
    }

    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[sequence_row],
        selected_trade_sequence_summary={"is_ready": True},
        output_dir=tmp_path,
        mode=HISTORICAL_REPLAY_MODE,
        execution_aware_historical_replay=True,
        base_strategy_map=base_map(),
        resolved_execution_rule_rows=[resolved_rule()],
        execution_capacity_policy="hybrid_balanced",
        starting_equity=100000.0,
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
        min_realized_return=-1.0,
        max_realized_return=10.0,
    )

    assert result.summary["is_ready"] is True
    assert result.summary["execution_capacity_recovered_trade_count"] == 1
    row = result.rows[0]
    assert row["sizing_state"] == "sized"
    assert row["contract_quantity"] == 10
    assert row["position_risk_dollars"] == 102.0
    assert row["realized_pnl_dollars"] == 98.0
    assert row["equity_after_trade"] == 100098.0


def test_hybrid_policy_does_not_recover_debit_cap_failure(tmp_path) -> None:
    row = {
        "position_sizing_id": "position_debit_cap",
        "decision_mode": CURRENT_DECISION_MODE,
        "sizing_scope": "risk_budget_only",
        "sizing_state": "sized",
        "decision_date": "2026-07-13",
        "symbol": "SPY",
        "selected_strategy": "bull_call_debit_spread",
        "target_max_loss_dollars": 1000.0,
        "current_account_equity": 100000.0,
        "selected_legs": [
            {
                "role": "long_call_debit_leg",
                "action": "BUY",
                "option_symbol": "SPY_C_500",
                "option_right": "call",
                "expiration": "2026-08-21",
                "strike": 500.0,
                "bid": 9.9,
                "ask": 10.1,
                "mid_price": 10.0,
                "delta": 0.60,
                "open_interest": 1000,
                "volume": 200,
                "spread_pct": 0.02,
            },
            {
                "role": "short_call_debit_leg",
                "action": "SELL",
                "option_symbol": "SPY_C_505",
                "option_right": "call",
                "expiration": "2026-08-21",
                "strike": 505.0,
                "bid": 6.9,
                "ask": 7.1,
                "mid_price": 7.0,
                "delta": 0.35,
                "open_interest": 1000,
                "volume": 200,
                "spread_pct": 0.03,
            },
        ],
        "entry_net_mid_debit": 3.0,
        "realized_return": None,
        "realized_pnl_dollars": None,
    }

    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=[row],
        position_sizing_summary=sizing_summary(),
        resolved_execution_rule_rows=[resolved_rule("bull_call_debit_spread")],
        base_strategy_map=base_map(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        execution_capacity_policy="hybrid_balanced",
    )

    translated = result.rows[0]
    assert translated["translation_state"] == "valid_no_trade"
    assert "entry_mid_debit_above_max_pct_of_width" in translated[
        "translation_blockers"
    ]
    assert translated["execution_capacity_recovery_applied"] is False
    assert translated["contract_quantity"] == 0
