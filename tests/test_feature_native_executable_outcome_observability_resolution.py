import json
from pathlib import Path

from signalforge.backtesting.feature_native_executable_outcome_observability_resolution import (
    build_feature_native_executable_outcome_observability_resolution,
)


def write_jsonl(path: Path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def base_complete(outcome_id="a"):
    return {
        "quote_outcome_id": outcome_id,
        "source_leg_selection_id": outcome_id,
        "symbol": "SPY",
        "decision_date": "2024-01-02",
        "strategy": "long_call",
        "holding_period_days": 10,
        "data_state": "complete",
        "outcome_state": "complete",
        "outcome_date": "2024-01-12",
        "outcome_availability_date": "2024-01-12",
        "risk_capital": 2.0,
        "strategy_adjusted_return": 0.1,
        "training_execution_policy_id": "planning_25pct_adverse_half_spread_fees_v1",
        "selected_legs": [{
            "option_symbol": "SPYTEST",
            "expiration": "2024-02-16",
            "action": "buy",
            "quantity": 1,
            "bid": 1.9,
            "ask": 2.1,
            "mid_price": 2.0,
            "option_right": "call",
            "strike": 500,
        }],
    }


def test_synthetic_resolution_partition(tmp_path):
    complete = base_complete("complete")
    flip = base_complete("flip")
    flip["data_state"] = "partial_execution_price_kind_flip"
    flip["outcome_state"] = "partial_execution_price_kind_flip"
    missing = base_complete("missing")
    missing.update({
        "data_state": "partial_exit_quote_missing",
        "outcome_state": "partial_exit_quote_missing",
        "outcome_date": None,
        "outcome_availability_date": None,
        "target_exit_date": "2024-01-12",
        "entry_net_mid_debit": 2.0,
        "execution_policy_outcomes": {},
    })
    outcome_rows = tmp_path / "rows.jsonl"
    write_jsonl(outcome_rows, [complete, flip, missing])
    summary = tmp_path / "summary.json"
    summary.write_text(json.dumps({"output_row_count": 3}), encoding="utf-8")
    option_rows = tmp_path / "options.jsonl"
    # Recovery date is 12 days after target: outside 10-day window, inside +5 extension.
    write_jsonl(option_rows, [{
        "option_symbol": "SPYTEST",
        "quote_date": "2024-01-24",
        "bid": 2.4,
        "ask": 2.6,
        "mid_price": 2.5,
        "dte": 23,
    }])
    output = tmp_path / "out"
    result = build_feature_native_executable_outcome_observability_resolution(
        outcome_rows_path=outcome_rows,
        outcome_summary_path=summary,
        option_rows_path=option_rows,
        output_dir=output,
    )
    assert result["is_ready"] is True
    assert result["input_row_count"] == 3
    assert result["training_eligible_row_count"] == 2
    assert result["recovered_training_row_count"] == 1
    assert result["training_excluded_row_count"] == 1
    assert result["observability_category_counts"]["execution_price_kind_flip"] == 1
