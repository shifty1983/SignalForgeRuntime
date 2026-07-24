from __future__ import annotations

from datetime import date

from signalforge.backtesting.feature_native_position_count_capacity_ablation import (
    allocation_policy,
)
from signalforge.engines.portfolio_construction.contract_executable_allocation import (
    ExecutableQuantityPolicy,
    build_contract_executable_allocation,
)


def quantity_policy() -> ExecutableQuantityPolicy:
    return ExecutableQuantityPolicy(
        policy_id="cap25",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=25,
    )


def trade(
    trade_id: str,
    symbol: str,
    entry: str = "2026-01-01",
    exit_date: str = "2026-01-05",
    risk: float = 100.0,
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
        "selected_expectancy_score": 0.1,
        "selected_expectancy_sample_count": 50,
        "realized_return": 0.1,
        "one_contract_capital_risk_dollars": risk,
        "one_contract_normalization_risk_dollars": risk,
    }


def test_only_position_count_changes() -> None:
    control = allocation_policy(15)
    candidate = allocation_policy(20)

    assert control.heat_cap == candidate.heat_cap == 0.15
    assert (
        control.risk_per_trade_pct
        == candidate.risk_per_trade_pct
        == 0.01
    )
    assert (
        control.max_trade_risk_dollars
        == candidate.max_trade_risk_dollars
        == 1000.0
    )
    assert (
        control.max_open_positions_per_symbol
        == candidate.max_open_positions_per_symbol
        == 1
    )
    assert control.max_open_positions == 15
    assert candidate.max_open_positions == 20


def test_twenty_positions_admits_more_than_fifteen() -> None:
    rows = [
        trade(str(index), f"S{index:02d}", risk=150.0)
        for index in range(20)
    ]
    _, _, control = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(15),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )
    _, _, candidate = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(20),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )

    assert control["admitted_trade_count"] == 15
    assert candidate["admitted_trade_count"] == 20


def test_heat_cap_remains_binding() -> None:
    rows = [
        trade(str(index), f"S{index:02d}", risk=200.0)
        for index in range(20)
    ]
    _, _, summary = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(25),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )

    assert summary["risk"]["maximum_portfolio_heat"] <= 0.15
    assert summary["admitted_trade_count"] == 15


def test_symbol_cap_remains_one() -> None:
    rows = [
        trade("a", "SPY"),
        trade("b", "SPY"),
    ]
    allocation, _, summary = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(25),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )
    admitted = [
        row
        for row in allocation
        if row["allocation_state"] == "admitted"
    ]

    assert len(admitted) == 1
    assert summary["risk"]["maximum_open_positions_per_symbol"] == 1


def test_entry_before_exit_boundary_is_preserved() -> None:
    rows = [
        trade(
            "old",
            "SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
        ),
        trade(
            "new",
            "QQQ",
            entry="2026-01-05",
            exit_date="2026-01-10",
        ),
    ]
    policy = allocation_policy(1)
    allocation, _, _ = build_contract_executable_allocation(
        rows,
        allocation_policy=policy,
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )
    states = {
        row["trade_id"]: row["allocation_state"]
        for row in allocation
    }

    assert states["old"] == "admitted"
    assert states["new"] == "rejected"
