from __future__ import annotations

from datetime import date

from signalforge.engines.portfolio_construction.contract_executable_allocation import (
    ExecutableQuantityPolicy,
    build_contract_executable_allocation,
    normalize_contract_executable_trade,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
)


def allocation_policy() -> AllocationPolicy:
    return AllocationPolicy(
        policy_id="test",
        heat_cap=0.15,
        max_open_positions=15,
        max_open_positions_per_symbol=1,
        risk_mode="dynamic",
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
    )


def trade(
    *,
    trade_id: str,
    symbol: str,
    entry: str,
    exit_date: str,
    one_contract_capital_risk: float,
    one_contract_normalization_risk: float,
    realized_return: float,
    score: float = 0.1,
) -> dict:
    return {
        "trade_id": trade_id,
        "sequence_id": trade_id,
        "trade_key": trade_id,
        "symbol": symbol,
        "strategy": "long_call",
        "entry_date": date.fromisoformat(entry),
        "exit_date": date.fromisoformat(exit_date),
        "holding_period_days": 5,
        "source_position_risk_dollars": 1000.0,
        "realized_return": realized_return,
        "selected_expectancy_score": score,
        "selected_expectancy_sample_count": 50,
        "selected_expectancy_state": "positive",
        "selection_state": "selected",
        "one_contract_capital_risk_dollars": (
            one_contract_capital_risk
        ),
        "one_contract_normalization_risk_dollars": (
            one_contract_normalization_risk
        ),
        "minimum_leg_entry_volume": 100.0,
        "minimum_leg_entry_open_interest": 1000.0,
    }


def test_integer_quantity_floors_conservative_risk() -> None:
    rows = [
        trade(
            trade_id="a",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            one_contract_capital_risk=75.0,
            one_contract_normalization_risk=70.0,
            realized_return=1.0,
        )
    ]
    quantity = ExecutableQuantityPolicy(
        policy_id="uncapped",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=None,
    )
    allocation, _, summary = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity,
        starting_equity=20000.0,
    )

    assert allocation[0]["contract_count"] == 2
    assert allocation[0]["allocated_capital_risk_dollars"] == 150.0
    assert summary["capital"]["ending_equity"] == 20140.0


def test_ten_contract_cap_reports_unused_risk() -> None:
    rows = [
        trade(
            trade_id="a",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            one_contract_capital_risk=40.0,
            one_contract_normalization_risk=35.0,
            realized_return=1.0,
        )
    ]
    quantity = ExecutableQuantityPolicy(
        policy_id="cap10",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=10,
    )
    allocation, _, summary = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity,
        starting_equity=100000.0,
    )

    assert allocation[0]["desired_uncapped_contract_count"] == 25
    assert allocation[0]["contract_count"] == 10
    assert allocation[0]["contract_cap_bound"] is True
    assert allocation[0]["cap_unused_risk_dollars"] == 600.0
    assert summary["contracts"]["contract_cap_bound_trade_count"] == 1


def test_one_contract_too_large_is_rejected() -> None:
    rows = [
        trade(
            trade_id="a",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            one_contract_capital_risk=250.0,
            one_contract_normalization_risk=240.0,
            realized_return=1.0,
        )
    ]
    quantity = ExecutableQuantityPolicy(
        policy_id="uncapped",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=None,
    )
    allocation, _, summary = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity,
        starting_equity=20000.0,
    )

    assert allocation[0]["allocation_state"] == "rejected"
    assert (
        "one_contract_exceeds_trade_risk_budget"
        in allocation[0]["allocation_rejection_reasons"]
    )
    assert summary["admitted_trade_count"] == 0


def test_entry_before_exit_boundary_is_preserved() -> None:
    rows = [
        trade(
            trade_id="old",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            one_contract_capital_risk=100.0,
            one_contract_normalization_risk=100.0,
            realized_return=0.0,
            score=0.2,
        ),
        trade(
            trade_id="new",
            symbol="QQQ",
            entry="2026-01-05",
            exit_date="2026-01-10",
            one_contract_capital_risk=100.0,
            one_contract_normalization_risk=100.0,
            realized_return=0.0,
            score=0.1,
        ),
    ]
    policy = AllocationPolicy(
        policy_id="test",
        heat_cap=0.15,
        max_open_positions=1,
        max_open_positions_per_symbol=1,
        risk_mode="dynamic",
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
    )
    quantity = ExecutableQuantityPolicy(
        policy_id="one",
        quantity_mode="one_contract",
        maximum_contracts_per_trade=1,
    )
    allocation, _, _ = build_contract_executable_allocation(
        rows,
        allocation_policy=policy,
        quantity_policy=quantity,
        starting_equity=10000.0,
    )
    states = {
        row["trade_id"]: row["allocation_state"]
        for row in allocation
    }

    assert states["old"] == "admitted"
    assert states["new"] == "rejected"


def test_normalization_uses_actual_selected_legs() -> None:
    row = {
        "sizing_state": "sized",
        "decision_date": "2026-01-01",
        "portfolio_realization_date": "2026-01-05",
        "position_risk_dollars": 1000.0,
        "realized_return": 0.5,
        "position_sizing_id": "a",
        "sequence_id": "a",
        "trade_key": "a",
        "symbol": "SPY",
        "selected_strategy": "long_call",
        "selected_expectancy_score": 0.1,
        "selected_expectancy_sample_count": 50,
        "selected_legs": [
            {
                "action": "buy",
                "option_right": "call",
                "strike": 100.0,
                "bid": 1.9,
                "ask": 2.1,
                "mid_price": 2.0,
                "quantity": 1,
                "volume": 20,
                "open_interest": 100,
            }
        ],
    }
    normalized, reasons = normalize_contract_executable_trade(row)

    assert reasons == []
    assert normalized is not None
    assert normalized["one_contract_normalization_risk_dollars"] == 200.0
    assert normalized["one_contract_capital_risk_dollars"] == 210.0
    assert normalized["minimum_leg_entry_volume"] == 20.0
