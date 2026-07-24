from __future__ import annotations

from datetime import date

from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
    build_overlap_constrained_allocation,
)
from signalforge.engines.portfolio_construction.rank_weighted_sizing import (
    CONTINUOUS_RANK,
    EQUAL_RISK_CONTROL,
    GRADUAL_DURATION_ADJUSTED,
    GRADUAL_QUARTILE,
    apply_rank_weighted_sizing,
)


def trade(
    trade_id: str,
    score: float,
    *,
    holding: int = 5,
    symbol: str = "SPY",
) -> dict:
    return {
        "trade_id": trade_id,
        "sequence_id": trade_id,
        "trade_key": trade_id,
        "symbol": symbol,
        "strategy": "long_call",
        "entry_date": date(2026, 1, 2),
        "exit_date": date(2026, 1, 7),
        "holding_period_days": holding,
        "source_position_risk_dollars": 1000.0,
        "realized_return": 0.1,
        "selected_confidence_adjusted_expectancy_score": score,
        "selected_expectancy_score": score,
        "selected_expectancy_sample_count": 50,
        "selected_expectancy_state": "positive_expectancy_candidate",
        "selection_state": "selected",
    }


def test_equal_control_assigns_one_to_every_trade() -> None:
    rows = apply_rank_weighted_sizing(
        [trade("a", 0.1), trade("b", 0.2)],
        policy=EQUAL_RISK_CONTROL,
    )

    assert {row["risk_multiplier"] for row in rows} == {1.0}


def test_gradual_quartiles_are_monotonic() -> None:
    rows = apply_rank_weighted_sizing(
        [
            trade("a", 0.10, symbol="A"),
            trade("b", 0.20, symbol="B"),
            trade("c", 0.30, symbol="C"),
            trade("d", 0.40, symbol="D"),
        ],
        policy=GRADUAL_QUARTILE,
    )
    by_id = {row["trade_id"]: row for row in rows}

    assert by_id["d"]["risk_multiplier"] == 1.0
    assert by_id["c"]["risk_multiplier"] == 0.75
    assert by_id["b"]["risk_multiplier"] == 0.50
    assert by_id["a"]["risk_multiplier"] == 0.25


def test_continuous_policy_spans_floor_to_one() -> None:
    rows = apply_rank_weighted_sizing(
        [trade("low", 0.1), trade("high", 0.2)],
        policy=CONTINUOUS_RANK,
    )
    by_id = {row["trade_id"]: row for row in rows}

    assert by_id["high"]["risk_multiplier"] == 1.0
    assert by_id["low"]["risk_multiplier"] == 0.25


def test_duration_adjustment_reduces_long_horizon() -> None:
    rows = apply_rank_weighted_sizing(
        [trade("short", 0.2, holding=5), trade("long", 0.2, holding=45)],
        policy=GRADUAL_DURATION_ADJUSTED,
    )
    by_id = {row["trade_id"]: row for row in rows}

    assert by_id["short"]["duration_multiplier"] == 1.0
    assert by_id["long"]["duration_multiplier"] == 0.5
    assert by_id["long"]["risk_multiplier"] <= 0.5


def test_overlap_core_applies_multiplier_without_changing_caps() -> None:
    rows = apply_rank_weighted_sizing(
        [trade("low", 0.1, symbol="LOW"), trade("high", 0.2, symbol="HIGH")],
        policy=GRADUAL_QUARTILE,
    )
    policy = AllocationPolicy(
        policy_id="test",
        heat_cap=0.15,
        max_open_positions=15,
        max_open_positions_per_symbol=1,
        risk_mode="dynamic",
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
    )
    allocation, _, summary = build_overlap_constrained_allocation(
        rows,
        policy=policy,
        starting_equity=100000.0,
    )
    by_id = {row["trade_id"]: row for row in allocation}

    assert by_id["high"]["allocated_risk_dollars"] == 1000.0
    assert by_id["low"]["allocated_risk_dollars"] == 250.0
    assert summary["risk"]["maximum_portfolio_heat"] <= 0.15 + 1e-9


def test_rank_uses_confidence_adjusted_score_first() -> None:
    left = trade("left", 0.10, symbol="LEFT")
    right = trade("right", 0.20, symbol="RIGHT")
    left["selected_expectancy_score"] = 10.0
    right["selected_expectancy_score"] = 0.01
    rows = apply_rank_weighted_sizing(
        [left, right],
        policy=GRADUAL_QUARTILE,
    )
    by_id = {row["trade_id"]: row for row in rows}

    assert by_id["right"]["rank_position_within_entry_date"] == 1
    assert by_id["right"]["risk_multiplier"] == 1.0
