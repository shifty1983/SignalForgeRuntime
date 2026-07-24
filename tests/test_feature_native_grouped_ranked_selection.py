from __future__ import annotations

from signalforge.engines.strategy_selection.grouped_ranked_selection import (
    HISTORICAL_REPLAY_MODE,
    build_grouped_ranked_strategy_selection,
)
from signalforge.engines.strategy_selection.selection_decision import (
    _confidence_adjusted_selection_score,
    _rank_tuple,
)


def candidate(
    *,
    row_id: str,
    strategy: str,
    horizon: int,
    average: float,
    sample_count: int,
    scope: str,
    current_return: float,
    map_status: str = "favored",
) -> dict:
    return {
        "quote_outcome_id": row_id,
        "decision_row_id": "SPY|2025-01-02",
        "symbol": "SPY",
        "decision_date": "2025-01-02",
        "date": "2025-01-02",
        "strategy": strategy,
        "holding_period_days": horizon,
        "leg_selection_state": "selected",
        "strategy_candidate_state": "available",
        "expectancy_state": "positive_expectancy_candidate",
        "expectancy_scope": scope,
        "expectancy_average_return": average,
        "expectancy_median_return": 0.05,
        "expectancy_win_rate": 0.55,
        "expectancy_profit_factor": 1.4,
        "expectancy_sample_count": sample_count,
        "uses_current_row_outcome": False,
        "uses_future_rows": False,
        "strategy_map_status": map_status,
        "data_state": "complete",
        "strategy_adjusted_return": current_return,
    }


def test_rank_ignores_current_realized_outcome() -> None:
    left = candidate(
        row_id="left",
        strategy="long_call",
        horizon=5,
        average=0.20,
        sample_count=100,
        scope="symbol_strategy_horizon_feature_signature",
        current_return=-1.0,
    )
    right = candidate(
        row_id="right",
        strategy="long_put",
        horizon=5,
        average=0.10,
        sample_count=100,
        scope="symbol_strategy_horizon_feature_signature",
        current_return=20.0,
    )
    assert _rank_tuple(left) > _rank_tuple(right)


def test_scope_and_sample_confidence_affect_rank() -> None:
    specific = candidate(
        row_id="specific",
        strategy="long_call",
        horizon=5,
        average=0.10,
        sample_count=100,
        scope="symbol_strategy_horizon_feature_signature",
        current_return=0.0,
    )
    broad = candidate(
        row_id="broad",
        strategy="long_call",
        horizon=5,
        average=0.10,
        sample_count=20,
        scope="strategy_horizon",
        current_return=0.0,
    )
    assert (
        _confidence_adjusted_selection_score(specific)
        > _confidence_adjusted_selection_score(broad)
    )
    assert _rank_tuple(specific) > _rank_tuple(broad)


def test_map_status_is_not_a_rank_preference() -> None:
    favored = candidate(
        row_id="favored",
        strategy="long_call",
        horizon=5,
        average=0.10,
        sample_count=100,
        scope="symbol_strategy_horizon_feature_signature",
        current_return=0.0,
        map_status="favored",
    )
    allowed = dict(favored)
    allowed["quote_outcome_id"] = "allowed"
    allowed["strategy_map_status"] = "allowed"
    assert _rank_tuple(favored)[:-1] == _rank_tuple(allowed)[:-1]


def test_grouped_selection_emits_one_symbol_date_row() -> None:
    rows = [
        candidate(
            row_id="a",
            strategy="long_call",
            horizon=5,
            average=0.10,
            sample_count=100,
            scope="symbol_strategy_horizon_feature_signature",
            current_return=-1.0,
        ),
        candidate(
            row_id="b",
            strategy="long_put",
            horizon=5,
            average=0.05,
            sample_count=100,
            scope="symbol_strategy_horizon_feature_signature",
            current_return=20.0,
        ),
    ]
    output, summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=rows,
        decision_groups=[
            {
                "decision_date": "2025-01-02",
                "symbol": "SPY",
                "decision_row_id": "SPY|2025-01-02",
            }
        ],
        minimum_sample_count=20,
        allowed_construction_qualities=(),
        mode=HISTORICAL_REPLAY_MODE,
    )
    assert summary["output_row_count"] == 1
    assert summary["selected_row_count"] == 1
    assert output[0]["selected_candidate_id"] == "a"
    assert output[0]["selected_confidence_adjusted_expectancy_score"] > 0


def test_nonpositive_candidate_is_not_selected() -> None:
    row = candidate(
        row_id="a",
        strategy="long_call",
        horizon=5,
        average=0.10,
        sample_count=100,
        scope="symbol_strategy_horizon_feature_signature",
        current_return=1.0,
    )
    row["expectancy_state"] = "mixed_expectancy"

    output, summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=[row],
        decision_groups=[
            {
                "decision_date": "2025-01-02",
                "symbol": "SPY",
                "decision_row_id": "SPY|2025-01-02",
            }
        ],
        minimum_sample_count=20,
        allowed_construction_qualities=(),
        mode=HISTORICAL_REPLAY_MODE,
    )
    assert summary["selected_row_count"] == 0
    assert summary["no_trade_row_count"] == 1
    assert output[0]["selection_state"] == "no_trade"
