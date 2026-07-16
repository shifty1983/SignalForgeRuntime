from __future__ import annotations

import importlib.util
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "compare_exact_execution_policies.py"
)

SPEC = importlib.util.spec_from_file_location(
    "policy_comparison",
    SCRIPT,
)
assert SPEC is not None
assert SPEC.loader is not None

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_exact_uplift_attribution_reconciles() -> None:
    strict = [
        {
            "trade_key": "A",
            "realized_pnl_dollars": 10.0,
        },
        {
            "trade_key": "B",
            "realized_pnl_dollars": -2.0,
        },
    ]
    hybrid = [
        {
            "trade_key": "A",
            "realized_pnl_dollars": 12.0,
        },
        {
            "trade_key": "B",
            "realized_pnl_dollars": -1.0,
        },
        {
            "trade_key": "C",
            "realized_pnl_dollars": 5.0,
        },
    ]

    result = MODULE.exact_uplift_attribution(
        strict,
        hybrid,
    )

    assert result["recovered_trade_count"] == 1
    assert result["recovered_trade_pnl_dollars"] == 5.0
    assert result["common_trade_pnl_delta_dollars"] == 3.0
    assert result["total_uplift_dollars"] == 8.0
    assert result["actual_total_pnl_difference_dollars"] == 8.0
    assert result["reconciliation_error_dollars"] == 0.0


def test_annual_summary_compounds_within_year() -> None:
    rows = [
        {
            "trade_key": "A",
            "replay_index": 1,
            "decision_date": "2024-01-02",
            "equity_before_trade": 100.0,
            "equity_after_trade": 110.0,
            "realized_pnl_dollars": 10.0,
            "realized_return": 1.0,
            "position_risk_dollars": 10.0,
        },
        {
            "trade_key": "B",
            "replay_index": 2,
            "decision_date": "2024-02-02",
            "equity_before_trade": 110.0,
            "equity_after_trade": 99.0,
            "realized_pnl_dollars": -11.0,
            "realized_return": -1.0,
            "position_risk_dollars": 11.0,
        },
    ]

    result = MODULE.annual_summary(rows)

    assert len(result) == 1
    assert result[0]["starting_equity"] == 100.0
    assert result[0]["ending_equity"] == 99.0
    assert result[0]["annual_pnl_dollars"] == -1.0
    assert round(result[0]["annual_return_pct"], 6) == -0.01
    assert round(result[0]["max_drawdown_pct"], 6) == -0.10


def test_strategy_group_summary() -> None:
    rows = [
        {
            "trade_key": "A",
            "selected_strategy": "iron_butterfly",
            "realized_pnl_dollars": 10.0,
            "realized_return": 1.0,
            "position_risk_dollars": 10.0,
        },
        {
            "trade_key": "B",
            "selected_strategy": "iron_butterfly",
            "realized_pnl_dollars": -5.0,
            "realized_return": -0.5,
            "position_risk_dollars": 10.0,
        },
    ]

    result = MODULE.grouped_summary(
        rows,
        MODULE.strategy_name,
    )

    assert result[0]["key"] == "iron_butterfly"
    assert result[0]["trade_count"] == 2
    assert result[0]["net_pnl_dollars"] == 5.0
    assert result[0]["profit_factor"] == 2.0



def test_write_json_creates_parent_and_round_trips(tmp_path) -> None:
    path = tmp_path / "nested" / "report.json"
    value = {
        "artifact_type": "test_report",
        "is_ready": True,
    }

    MODULE.write_json(path, value)

    assert path.is_file()
    assert MODULE.read_json(path) == value
    assert not path.with_name(path.name + ".tmp").exists()
