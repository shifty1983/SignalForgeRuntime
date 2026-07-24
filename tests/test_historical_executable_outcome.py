from __future__ import annotations

import math

from signalforge.engines.execution.historical_executable_outcome import (
    FULL_BID_ASK_POLICY_ID,
    GROSS_POLICY_ID,
    PLANNING_POLICY_ID,
    HistoricalFillPolicy,
    default_historical_fill_policies,
    evaluate_historical_executable_outcome,
)


def long_call_row():
    return {
        "strategy": "long_call",
        "entry_net_mid_debit": 5.0,
        "selected_legs": [
            {
                "action": "buy",
                "quantity": 1,
                "option_right": "call",
                "strike": 100,
                "bid": 4.0,
                "ask": 6.0,
                "mid_price": 5.0,
                "option_symbol": "CALL",
            }
        ],
    }


def long_call_exit():
    return [
        {
            "action": "buy",
            "quantity": 1,
            "option_right": "call",
            "strike": 100,
            "exit_bid": 7.0,
            "exit_ask": 9.0,
            "exit_mid_price": 8.0,
            "option_symbol": "CALL",
        }
    ]


def test_default_policy_contract_is_explicit():
    policies = default_historical_fill_policies()
    assert [policy.policy_id for policy in policies] == [
        GROSS_POLICY_ID,
        PLANNING_POLICY_ID,
        "conservative_50pct_adverse_half_spread_fees_v1",
        FULL_BID_ASK_POLICY_ID,
    ]
    assert policies[1].entry_adverse_half_spread_fraction == 0.25
    assert policies[1].exit_adverse_half_spread_fraction == 0.25
    assert policies[1].per_contract_leg_side_fee_dollars == 0.75
    assert policies[1].minimum_per_leg_order_dollars == 1.0


def test_gross_midpoint_reference_matches_midpoint_economics():
    result = evaluate_historical_executable_outcome(
        row=long_call_row(),
        exit_legs=long_call_exit(),
        policy=default_historical_fill_policies()[0],
    )
    assert result["data_state"] == "complete"
    assert result["entry_net_executable_debit"] == 5.0
    assert result["exit_strategy_executable_value"] == 8.0
    assert result["net_pnl_per_contract_dollars"] == 300.0
    assert result["net_executable_adjusted_return"] == 0.6
    assert result["round_trip_fees_per_contract_dollars"] == 0.0


def test_planning_policy_applies_both_fill_sides_and_fees():
    result = evaluate_historical_executable_outcome(
        row=long_call_row(),
        exit_legs=long_call_exit(),
        policy=default_historical_fill_policies()[1],
    )
    assert result["data_state"] == "complete"
    assert result["entry_net_executable_debit"] == 5.25
    assert result["exit_strategy_executable_value"] == 7.75
    assert result["entry_fill_concession_per_contract_dollars"] == 25.0
    assert result["exit_fill_concession_per_contract_dollars"] == 25.0
    assert result["round_trip_fees_per_contract_dollars"] == 2.0
    assert result["net_pnl_per_contract_dollars"] == 248.0
    assert math.isclose(result["executable_risk_capital_per_contract_dollars"], 527.0)
    assert math.isclose(result["net_executable_adjusted_return"], 248.0 / 527.0)


def test_full_bid_ask_uses_adverse_quotes():
    result = evaluate_historical_executable_outcome(
        row=long_call_row(),
        exit_legs=long_call_exit(),
        policy=default_historical_fill_policies()[3],
    )
    assert result["entry_net_executable_debit"] == 6.0
    assert result["exit_strategy_executable_value"] == 7.0
    assert result["net_pnl_per_contract_dollars"] == 98.0


def test_credit_spread_uses_executable_credit_for_max_loss():
    row = {
        "strategy": "put_credit_spread",
        "entry_net_mid_debit": -2.0,
        "selected_legs": [
            {"action": "sell", "quantity": 1, "option_right": "put", "strike": 100, "bid": 2.8, "ask": 3.2, "mid_price": 3.0},
            {"action": "buy", "quantity": 1, "option_right": "put", "strike": 95, "bid": 0.9, "ask": 1.1, "mid_price": 1.0},
        ],
    }
    exits = [
        {"action": "sell", "quantity": 1, "option_right": "put", "strike": 100, "exit_bid": 1.4, "exit_ask": 1.6, "exit_mid_price": 1.5},
        {"action": "buy", "quantity": 1, "option_right": "put", "strike": 95, "exit_bid": 0.3, "exit_ask": 0.5, "exit_mid_price": 0.4},
    ]
    result = evaluate_historical_executable_outcome(
        row=row,
        exit_legs=exits,
        policy=default_historical_fill_policies()[1],
    )
    assert result["data_state"] == "complete"
    assert math.isclose(result["entry_net_executable_debit"], -1.925)
    assert math.isclose(result["entry_max_loss_per_contract_dollars"], 307.5)
    assert math.isclose(result["round_trip_fees_per_contract_dollars"], 4.0)
    assert math.isclose(result["net_pnl_per_contract_dollars"], 73.5)
    assert result["net_executable_adjusted_return"] < result["gross_midpoint_adjusted_return"]


def test_credit_price_kind_flip_fails_closed():
    row = {
        "strategy": "put_credit_spread",
        "entry_net_mid_debit": -0.05,
        "selected_legs": [
            {"action": "sell", "quantity": 1, "option_right": "put", "strike": 100, "bid": 0.5, "ask": 1.5, "mid_price": 1.0},
            {"action": "buy", "quantity": 1, "option_right": "put", "strike": 95, "bid": 0.5, "ask": 1.4, "mid_price": 0.95},
        ],
    }
    exits = [
        {"action": "sell", "quantity": 1, "option_right": "put", "strike": 100, "exit_bid": 0.2, "exit_ask": 0.4, "exit_mid_price": 0.3},
        {"action": "buy", "quantity": 1, "option_right": "put", "strike": 95, "exit_bid": 0.1, "exit_ask": 0.3, "exit_mid_price": 0.2},
    ]
    result = evaluate_historical_executable_outcome(
        row=row,
        exit_legs=exits,
        policy=HistoricalFillPolicy(
            policy_id="flip",
            entry_adverse_half_spread_fraction=1.0,
            exit_adverse_half_spread_fraction=1.0,
        ),
    )
    assert result["data_state"] == "partial_execution_price_kind_flip"


def test_missing_bid_ask_fails_closed():
    exits = long_call_exit()
    exits[0]["exit_bid"] = None
    result = evaluate_historical_executable_outcome(
        row=long_call_row(),
        exit_legs=exits,
        policy=default_historical_fill_policies()[1],
    )
    assert result["data_state"] == "partial_bid_ask_quote_missing"
