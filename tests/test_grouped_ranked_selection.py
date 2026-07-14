from signalforge.engines.strategy_selection.grouped_ranked_selection import (
    CURRENT_DECISION_MODE,
    build_grouped_ranked_strategy_selection,
)


def _candidate(strategy: str, average_return: float, sample_count: int = 40):
    return {
        "decision_date": "2026-07-10",
        "date": "2026-07-10",
        "symbol": "SPY",
        "decision_row_id": "2026-07-10_SPY",
        "strategy": strategy,
        "strategy_instance": f"{strategy}_30d",
        "strategy_family": "debit_spread",
        "strategy_structure": strategy,
        "holding_period_days": 30,
        "leg_selection_state": "selected",
        "strategy_candidate_state": "available",
        "expectancy_state": "positive_expectancy_candidate",
        "expectancy_average_return": average_return,
        "expectancy_median_return": average_return * 0.8,
        "expectancy_win_rate": 0.60,
        "expectancy_sample_count": sample_count,
        "expectancy_scope": "symbol_strategy_regime_asset_option",
        "uses_current_row_outcome": False,
        "uses_future_rows": False,
        "selected_legs": [],
    }


def test_grouped_selection_emits_explicit_no_trade_for_empty_group():
    rows, summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=[],
        decision_groups=[
            {
                "decision_date": "2026-07-10",
                "symbol": "SPY",
                "decision_row_id": "2026-07-10_SPY",
            }
        ],
        mode=CURRENT_DECISION_MODE,
    )

    assert summary["is_ready"] is True
    assert summary["decision_state"] == "valid_no_trade"
    assert summary["no_trade_row_count"] == 1
    assert rows[0]["selection_state"] == "no_trade"
    assert rows[0]["selection_uses_realized_outcome"] is False
    assert rows[0]["selection_uses_future_rows"] is False


def test_grouped_selection_uses_existing_rank_helpers():
    rows, summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=[
            _candidate("call_debit_spread", 0.08),
            _candidate("long_call", 0.04),
        ],
        decision_groups=[],
        mode=CURRENT_DECISION_MODE,
    )

    assert summary["is_ready"] is True
    assert summary["selected_row_count"] == 1
    assert rows[0]["selection_state"] == "selected"
    assert rows[0]["selected_strategy"] == "call_debit_spread"
    assert rows[0]["source_candidate"]["expectancy_average_return"] == 0.08
