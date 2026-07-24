from __future__ import annotations

from datetime import date

from signalforge.backtesting.feature_native_trade_risk_ablation import (
    allocation_policy,
    return_to_drawdown,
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
    risk: float = 100.0,
) -> dict:
    return {
        "trade_id": trade_id,
        "sequence_id": trade_id,
        "trade_key": trade_id,
        "symbol": symbol,
        "strategy": "long_call",
        "entry_date": date(2026, 1, 1),
        "exit_date": date(2026, 1, 5),
        "holding_period_days": 4,
        "selected_expectancy_score": 0.1,
        "selected_expectancy_sample_count": 50,
        "realized_return": 0.1,
        "one_contract_capital_risk_dollars": risk,
        "one_contract_normalization_risk_dollars": risk,
    }


def test_only_trade_risk_changes() -> None:
    control = allocation_policy(0.01)
    candidate = allocation_policy(0.0125)

    assert control.heat_cap == candidate.heat_cap == 0.15
    assert control.max_open_positions == candidate.max_open_positions == 15
    assert (
        control.max_open_positions_per_symbol
        == candidate.max_open_positions_per_symbol
        == 1
    )
    assert (
        control.max_trade_risk_dollars
        == candidate.max_trade_risk_dollars
        == 1000.0
    )
    assert control.risk_per_trade_pct == 0.01
    assert candidate.risk_per_trade_pct == 0.0125


def test_higher_trade_risk_allows_more_contracts() -> None:
    rows = [trade("a", "SPY", risk=50.0)]
    allocation_100, _, _ = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(0.01),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )
    allocation_125, _, _ = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(0.0125),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )

    assert allocation_100[0]["contract_count"] == 4
    assert allocation_125[0]["contract_count"] == 5


def test_higher_trade_risk_can_make_one_contract_feasible() -> None:
    rows = [trade("a", "SPY", risk=225.0)]
    allocation_100, _, _ = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(0.01),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )
    allocation_125, _, _ = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(0.0125),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )

    assert allocation_100[0]["allocation_state"] == "rejected"
    assert allocation_125[0]["allocation_state"] == "admitted"


def test_heat_cap_stays_binding() -> None:
    rows = [
        trade(str(index), f"S{index:02d}", risk=250.0)
        for index in range(20)
    ]
    _, _, summary = build_contract_executable_allocation(
        rows,
        allocation_policy=allocation_policy(0.015),
        quantity_policy=quantity_policy(),
        starting_equity=20000.0,
    )

    assert summary["risk"]["maximum_portfolio_heat"] <= 0.15


def test_return_to_drawdown() -> None:
    summary = {
        "capital": {"total_return": 1.0},
        "risk": {"max_drawdown_pct": -0.10},
    }
    assert return_to_drawdown(summary) == 10.0
