from __future__ import annotations

from datetime import date

from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
    build_overlap_constrained_allocation,
)


def trade(
    *,
    trade_id: str,
    symbol: str,
    entry: str,
    exit_date: str,
    source_risk: float = 1000.0,
    realized_return: float = 0.1,
    score: float = 0.1,
    samples: int = 50,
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
        "source_position_risk_dollars": source_risk,
        "realized_return": realized_return,
        "selected_expectancy_score": score,
        "selected_expectancy_sample_count": samples,
        "selected_expectancy_state": (
            "positive_expectancy_candidate"
        ),
        "selection_state": "selected",
    }


def test_same_day_exit_remains_active_during_entry() -> None:
    rows = [
        trade(
            trade_id="old",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
        ),
        trade(
            trade_id="new",
            symbol="QQQ",
            entry="2026-01-05",
            exit_date="2026-01-10",
        ),
    ]
    policy = AllocationPolicy(
        policy_id="test",
        heat_cap=0.01,
        max_open_positions=1,
        max_open_positions_per_symbol=1,
    )
    allocation, _, summary = (
        build_overlap_constrained_allocation(
            rows,
            policy=policy,
            starting_equity=100000.0,
        )
    )

    states = {
        row["trade_id"]: row["allocation_state"]
        for row in allocation
    }

    assert states["old"] == "admitted"
    assert states["new"] == "rejected"
    assert (
        summary["rejection_reason_counts"][
            "max_open_positions"
        ]
        == 1
    )


def test_higher_prior_score_gets_same_day_slot() -> None:
    rows = [
        trade(
            trade_id="low",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            score=0.05,
        ),
        trade(
            trade_id="high",
            symbol="QQQ",
            entry="2026-01-01",
            exit_date="2026-01-05",
            score=0.20,
        ),
    ]
    policy = AllocationPolicy(
        policy_id="test",
        heat_cap=0.01,
        max_open_positions=1,
        max_open_positions_per_symbol=1,
    )
    allocation, _, _ = (
        build_overlap_constrained_allocation(
            rows,
            policy=policy,
            starting_equity=100000.0,
        )
    )
    states = {
        row["trade_id"]: row["allocation_state"]
        for row in allocation
    }

    assert states["high"] == "admitted"
    assert states["low"] == "rejected"


def test_symbol_cap_prevents_duplicate_underlying() -> None:
    rows = [
        trade(
            trade_id="first",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            score=0.20,
        ),
        trade(
            trade_id="second",
            symbol="SPY",
            entry="2026-01-02",
            exit_date="2026-01-06",
            score=0.10,
        ),
    ]
    policy = AllocationPolicy(
        policy_id="test",
        heat_cap=0.10,
        max_open_positions=10,
        max_open_positions_per_symbol=1,
    )
    _, _, summary = (
        build_overlap_constrained_allocation(
            rows,
            policy=policy,
            starting_equity=100000.0,
        )
    )

    assert summary["admitted_trade_count"] == 1
    assert (
        summary["rejection_reason_counts"][
            "max_open_positions_per_symbol"
        ]
        == 1
    )


def test_dynamic_risk_compounds_after_realization() -> None:
    rows = [
        trade(
            trade_id="first",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-02",
            realized_return=1.0,
        ),
        trade(
            trade_id="second",
            symbol="QQQ",
            entry="2026-01-03",
            exit_date="2026-01-04",
            realized_return=0.0,
        ),
    ]
    policy = AllocationPolicy(
        policy_id="test",
        heat_cap=None,
        max_open_positions=None,
        max_open_positions_per_symbol=None,
        risk_mode="dynamic",
        max_trade_risk_dollars=5000.0,
    )
    allocation, _, summary = (
        build_overlap_constrained_allocation(
            rows,
            policy=policy,
            starting_equity=100000.0,
        )
    )
    by_id = {
        row["trade_id"]: row
        for row in allocation
    }

    assert (
        by_id["first"][
            "allocated_risk_dollars"
        ]
        == 1000.0
    )
    assert (
        by_id["second"][
            "allocated_risk_dollars"
        ]
        == 1010.0
    )
    assert summary["capital"]["ending_equity"] == 101000.0


def test_source_risk_control_reproduces_source_pnl() -> None:
    rows = [
        trade(
            trade_id="a",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-02",
            source_risk=900.0,
            realized_return=0.5,
        ),
        trade(
            trade_id="b",
            symbol="QQQ",
            entry="2026-01-01",
            exit_date="2026-01-03",
            source_risk=1000.0,
            realized_return=-1.0,
        ),
    ]
    policy = AllocationPolicy(
        policy_id="control",
        heat_cap=None,
        max_open_positions=None,
        max_open_positions_per_symbol=None,
        risk_mode="source",
    )
    _, _, summary = (
        build_overlap_constrained_allocation(
            rows,
            policy=policy,
            starting_equity=100000.0,
        )
    )

    assert (
        summary["capital"][
            "total_pnl_dollars"
        ]
        == -550.0
    )
    assert (
        summary["capital"][
            "ending_equity"
        ]
        == 99450.0
    )
