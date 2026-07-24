from __future__ import annotations

from datetime import date

from signalforge.engines.portfolio_construction.feature_native_allocation_policy import (
    LOCKED_POLICY,
    policy_lock_payload,
    policy_lock_sha256,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    build_overlap_constrained_allocation,
)


def trade(
    trade_id: str,
    symbol: str,
    entry: str,
    exit_date: str,
    realized_return: float,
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
        "selected_expectancy_score": 0.10,
        "selected_expectancy_sample_count": 50,
        "selected_expectancy_state": "positive_expectancy_candidate",
        "selection_state": "selected",
    }


def test_policy_lock_is_exact() -> None:
    assert LOCKED_POLICY.heat_cap == 0.15
    assert LOCKED_POLICY.max_open_positions == 15
    assert LOCKED_POLICY.max_open_positions_per_symbol == 1
    assert LOCKED_POLICY.risk_mode == "dynamic"
    assert LOCKED_POLICY.risk_per_trade_pct == 0.01
    assert LOCKED_POLICY.max_trade_risk_dollars == 1000.0


def test_policy_lock_hash_is_deterministic() -> None:
    first = policy_lock_sha256()
    second = policy_lock_sha256()

    assert first == second
    assert len(first) == 64
    assert (
        policy_lock_payload()["selection_basis"][
            "policy_optimization_performed"
        ]
        is False
    )


def test_locked_policy_enforces_symbol_cap() -> None:
    rows = [
        trade(
            "first",
            "SPY",
            "2026-01-01",
            "2026-01-05",
            0.5,
        ),
        trade(
            "second",
            "SPY",
            "2026-01-02",
            "2026-01-06",
            0.5,
        ),
    ]

    _, _, summary = build_overlap_constrained_allocation(
        rows,
        policy=LOCKED_POLICY,
        starting_equity=100000.0,
    )

    assert summary["admitted_trade_count"] == 1
    assert summary["rejected_trade_count"] == 1
    assert (
        summary["rejection_reason_counts"][
            "max_open_positions_per_symbol"
        ]
        == 1
    )


def test_locked_policy_respects_heat_and_position_caps() -> None:
    rows = [
        trade(
            str(index),
            f"SYM{index}",
            "2026-01-01",
            "2026-01-05",
            0.0,
        )
        for index in range(30)
    ]

    _, _, summary = build_overlap_constrained_allocation(
        rows,
        policy=LOCKED_POLICY,
        starting_equity=100000.0,
    )

    assert summary["admitted_trade_count"] == 15
    assert summary["risk"]["maximum_active_position_count"] == 15
    assert summary["risk"]["maximum_portfolio_heat"] <= 0.15 + 1e-9
