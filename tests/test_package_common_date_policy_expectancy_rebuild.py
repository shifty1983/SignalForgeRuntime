from __future__ import annotations

import json
from pathlib import Path

from signalforge.backtesting.package_common_date_policy_expectancy_rebuild import (
    LIFECYCLE_POLICY_ID,
    PLANNING_POLICY_ID,
    _policy_return,
    _rank_buckets,
    row_id,
)


def test_row_id_prefers_quote_outcome_id():
    assert row_id({"quote_outcome_id": "x", "symbol": "SPY"}) == "x"


def test_policy_return_reads_planning_and_stress_policies():
    row = {
        "strategy_adjusted_return": -0.25,
        "execution_policy_outcomes": {
            "full_bid_ask_fees_stress": {
                "data_state": "complete",
                "net_executable_adjusted_return": -0.75,
            }
        },
    }
    assert _policy_return(row, PLANNING_POLICY_ID) == -0.25
    assert _policy_return(row, "full_bid_ask_fees_stress") == -0.75


def test_rank_buckets_preserve_negative_scores():
    rows = [
        {"quote_outcome_id": "a", "expectancy_score": -3.0},
        {"quote_outcome_id": "b", "expectancy_score": -2.0},
        {"quote_outcome_id": "c", "expectancy_score": -1.0},
    ]
    buckets = _rank_buckets(rows, bucket_count=3)
    assert buckets == {"a": 1, "b": 2, "c": 3}


def test_policy_id_is_versioned_scheduled_close_contract():
    assert LIFECYCLE_POLICY_ID.endswith(".v1")
    assert "scheduled_close_common_date" in LIFECYCLE_POLICY_ID
