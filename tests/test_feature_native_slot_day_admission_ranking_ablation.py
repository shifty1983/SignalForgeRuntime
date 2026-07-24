from __future__ import annotations

from datetime import date
import json
import math

from signalforge.engines.portfolio_construction.contract_executable_allocation import (
    ExecutableQuantityPolicy,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
)
from signalforge.engines.portfolio_construction.slot_day_admission_ranking import (
    CURRENT_EXPECTANCY_CONTROL,
    EXPECTANCY_PER_SLOT_DAY,
    EXPECTANCY_PER_SQRT_SLOT_DAY,
    EXPECTED_PNL_PER_CAPITAL_DAY,
    EXPECTED_PNL_PER_SLOT_DAY,
    build_slot_day_ranked_allocation,
    ranking_components,
    ranking_key,
)


def allocation_policy(
    *,
    max_positions: int = 15,
) -> AllocationPolicy:
    return AllocationPolicy(
        policy_id="test",
        heat_cap=0.15,
        max_open_positions=max_positions,
        max_open_positions_per_symbol=1,
        risk_mode="dynamic",
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
    )


def quantity_policy() -> ExecutableQuantityPolicy:
    return ExecutableQuantityPolicy(
        policy_id="cap25",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=25,
    )


def trade(
    *,
    trade_id: str,
    symbol: str,
    score: float,
    days: int,
    capital_risk: float = 100.0,
    normalization_risk: float = 100.0,
    realized_return: float = 0.0,
) -> dict:
    entry = date(2026, 1, 1)
    return {
        "trade_id": trade_id,
        "sequence_id": trade_id,
        "trade_key": trade_id,
        "symbol": symbol,
        "strategy": "long_call",
        "entry_date": entry,
        "exit_date": date(
            2026,
            1,
            1 + days,
        ),
        "holding_period_days": days,
        "selected_expectancy_score": score,
        "selected_expectancy_sample_count": 50,
        "realized_return": realized_return,
        "one_contract_capital_risk_dollars": capital_risk,
        "one_contract_normalization_risk_dollars": normalization_risk,
    }


def test_current_control_prefers_higher_expectancy() -> None:
    high = trade(
        trade_id="high",
        symbol="SPY",
        score=0.20,
        days=20,
    )
    low = trade(
        trade_id="low",
        symbol="QQQ",
        score=0.15,
        days=5,
    )

    assert ranking_key(
        high,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=CURRENT_EXPECTANCY_CONTROL,
    ) > ranking_key(
        low,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=CURRENT_EXPECTANCY_CONTROL,
    )


def test_per_day_prefers_shorter_slot_occupation() -> None:
    slow = trade(
        trade_id="slow",
        symbol="SPY",
        score=0.20,
        days=20,
    )
    fast = trade(
        trade_id="fast",
        symbol="QQQ",
        score=0.15,
        days=5,
    )

    assert ranking_key(
        fast,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTANCY_PER_SLOT_DAY,
    ) > ranking_key(
        slow,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTANCY_PER_SLOT_DAY,
    )


def test_expected_pnl_per_slot_day_uses_executable_quantity() -> None:
    small = trade(
        trade_id="small",
        symbol="SPY",
        score=0.12,
        days=5,
        capital_risk=40.0,
        normalization_risk=40.0,
    )
    large = trade(
        trade_id="large",
        symbol="QQQ",
        score=0.15,
        days=5,
        capital_risk=150.0,
        normalization_risk=150.0,
    )

    assert ranking_key(
        small,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTED_PNL_PER_SLOT_DAY,
    ) > ranking_key(
        large,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTED_PNL_PER_SLOT_DAY,
    )


def test_capital_day_ranking_rewards_normalization_efficiency() -> None:
    efficient = trade(
        trade_id="efficient",
        symbol="SPY",
        score=0.10,
        days=5,
        capital_risk=100.0,
        normalization_risk=100.0,
    )
    inefficient = trade(
        trade_id="inefficient",
        symbol="QQQ",
        score=0.10,
        days=5,
        capital_risk=100.0,
        normalization_risk=80.0,
    )

    assert ranking_key(
        efficient,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTED_PNL_PER_CAPITAL_DAY,
    ) > ranking_key(
        inefficient,
        equity=20000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTED_PNL_PER_CAPITAL_DAY,
    )


def test_slot_day_policy_changes_admission_not_risk_limits() -> None:
    rows = [
        trade(
            trade_id="slow",
            symbol="SPY",
            score=0.20,
            days=20,
            realized_return=-0.5,
        ),
        trade(
            trade_id="fast",
            symbol="QQQ",
            score=0.15,
            days=5,
            realized_return=1.0,
        ),
    ]
    allocation, _, summary = build_slot_day_ranked_allocation(
        rows,
        allocation_policy=allocation_policy(
            max_positions=1,
        ),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTANCY_PER_SQRT_SLOT_DAY,
        starting_equity=20000.0,
    )
    states = {
        row["trade_id"]: row["allocation_state"]
        for row in allocation
    }

    assert states["fast"] == "admitted"
    assert states["slow"] == "rejected"
    assert summary["risk"]["maximum_active_position_count"] == 1
    assert summary["risk"]["maximum_portfolio_heat"] <= 0.15



def test_non_executable_capital_day_score_is_finite_and_json_safe() -> None:
    too_large = trade(
        trade_id="too_large",
        symbol="SPY",
        score=0.10,
        days=5,
        capital_risk=500.0,
        normalization_risk=500.0,
    )
    components = ranking_components(
        too_large,
        equity=15000.0,
        allocation_policy=allocation_policy(),
        quantity_policy=quantity_policy(),
        ranking_policy=EXPECTED_PNL_PER_CAPITAL_DAY,
    )

    assert components["contract_count"] == 0
    assert math.isfinite(components["ranking_primary_score"])
    json.dumps(components, allow_nan=False)
