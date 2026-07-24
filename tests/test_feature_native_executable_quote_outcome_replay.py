from __future__ import annotations

import json
from pathlib import Path

from signalforge.backtesting.feature_native_executable_quote_outcome_replay import (
    build_feature_native_executable_quote_outcome_replay,
)
from signalforge.backtesting.historical_strategy_quote_outcome_rows_builder import (
    build_historical_strategy_quote_outcome_rows_artifact,
)
from signalforge.engines.execution.historical_executable_outcome import PLANNING_POLICY_ID


def write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def fixture_rows(tmp_path: Path):
    leg_path = tmp_path / "legs.jsonl"
    option_path = tmp_path / "options.jsonl"
    row = {
        "leg_selection_id": "2021-01-04_SPY_long_call_5d__legs",
        "symbol": "SPY",
        "date": "2021-01-04",
        "decision_date": "2021-01-04",
        "strategy": "long_call",
        "holding_period_days": 5,
        "strategy_map_status": "allowed",
        "asset_thesis_score": 1,
        "option_structure_score": 1,
        "regime_context_score": 1,
        "economic_map_score": 1,
        "entry_net_mid_debit": 5.0,
        "selected_legs": [
            {
                "action": "buy",
                "quantity": 1,
                "option_right": "call",
                "strike": 100,
                "expiration": "2021-02-19",
                "option_symbol": "SPY_CALL",
                "bid": 4.0,
                "ask": 6.0,
                "mid_price": 5.0,
            }
        ],
    }
    option_rows = [
        {"option_symbol": "SPY_CALL", "quote_date": "2021-01-04", "bid": 4.0, "ask": 6.0, "mid_price": 5.0},
        {"option_symbol": "SPY_CALL", "quote_date": "2021-01-08", "bid": 7.0, "ask": 9.0, "mid_price": 8.0, "dte": 42},
    ]
    write_jsonl(leg_path, [row])
    write_jsonl(option_path, option_rows)
    return leg_path, option_path


def test_shadow_rebuild_has_exact_gross_parity_and_net_training_row(tmp_path):
    leg_path, option_path = fixture_rows(tmp_path)
    legacy_dir = tmp_path / "legacy"
    legacy_summary = build_historical_strategy_quote_outcome_rows_artifact(
        leg_selection_rows_path=leg_path,
        option_rows_path=option_path,
        output_dir=legacy_dir,
        max_exit_search_days=10,
    )
    result = build_feature_native_executable_quote_outcome_replay(
        selected_leg_rows_path=leg_path,
        option_rows_path=option_path,
        legacy_midpoint_rows_path=Path(legacy_summary["paths"]["rows_path"]),
        legacy_midpoint_summary_path=Path(legacy_summary["paths"]["summary_path"]),
        output_dir=tmp_path / "out",
        max_exit_search_days=10,
        chunk_size=1,
        training_policy_id=PLANNING_POLICY_ID,
        enforce_retained_contract=False,
    )
    assert result["is_ready"]
    assert result["output_row_count"] == 1
    assert result["gross_midpoint_control_parity"]["exact_match_count"] == 1
    assert result["complete_training_outcome_row_count"] == 1
    row = json.loads(Path(result["paths"]["rows_path"]).read_text(encoding="utf-8").strip())
    assert row["training_execution_policy_id"] == PLANNING_POLICY_ID
    assert row["strategy_adjusted_return"] < row["gross_midpoint_adjusted_return"]
    assert row["round_trip_fees_per_contract_dollars"] == 2.0
    assert row["outcome_availability_date"] == "2021-01-08"
    assert row["outcome_valuation_owner"] == "signalforge.engines.execution.historical_executable_outcome"


def test_missing_exit_quote_remains_temporally_partial(tmp_path):
    leg_path, option_path = fixture_rows(tmp_path)
    write_jsonl(option_path, [
        {"option_symbol": "SPY_CALL", "quote_date": "2021-01-04", "bid": 4.0, "ask": 6.0, "mid_price": 5.0}
    ])
    legacy_dir = tmp_path / "legacy"
    legacy_summary = build_historical_strategy_quote_outcome_rows_artifact(
        leg_selection_rows_path=leg_path,
        option_rows_path=option_path,
        output_dir=legacy_dir,
        max_exit_search_days=1,
    )
    result = build_feature_native_executable_quote_outcome_replay(
        selected_leg_rows_path=leg_path,
        option_rows_path=option_path,
        legacy_midpoint_rows_path=Path(legacy_summary["paths"]["rows_path"]),
        legacy_midpoint_summary_path=Path(legacy_summary["paths"]["summary_path"]),
        output_dir=tmp_path / "out",
        max_exit_search_days=1,
        chunk_size=1,
        training_policy_id=PLANNING_POLICY_ID,
        enforce_retained_contract=False,
    )
    assert not result["is_ready"]  # no gross complete overlap is intentionally fail-closed
    assert result["complete_training_outcome_row_count"] == 0
    assert result["partial_training_outcome_row_count"] == 1
    assert result["temporal_validation"]["future_outcome_availability_violation_count"] == 0


def test_legacy_gross_projection_preserves_complete_contract():
    from signalforge.backtesting.feature_native_executable_quote_outcome_replay import (
        legacy_gross_control_projection,
    )

    result = legacy_gross_control_projection({
        "data_state": "complete",
        "outcome_state": "complete",
        "strategy_adjusted_return": 0.25,
        "strategy_pnl": 1.5,
        "risk_capital": 6.0,
        "outcome_date": "2021-01-08",
        "outcome_availability_date": "2021-01-08",
        "entry_net_mid_debit": 5.0,
        "exit_strategy_value": 6.5,
    })
    assert result["data_state"] == "complete"
    assert result["net_executable_adjusted_return"] == 0.25
    assert result["net_pnl_per_contract_dollars"] == 150.0
    assert result["executable_risk_capital_per_contract_dollars"] == 600.0
    assert result["gross_control_source"] == "retained_midpoint_row_contract_projection"


def test_legacy_gross_projection_preserves_partial_risk_state():
    from signalforge.backtesting.feature_native_executable_quote_outcome_replay import (
        legacy_gross_control_projection,
    )

    result = legacy_gross_control_projection({
        "data_state": "partial_risk_capital_missing",
        "outcome_state": "partial_risk_capital_missing",
        "outcome_date": "2021-01-08",
    })
    assert result["data_state"] == "partial_risk_capital_missing"
    assert "net_executable_adjusted_return" not in result


def test_missing_outcome_bias_audit_covers_all_rows(tmp_path):
    from signalforge.backtesting.feature_native_executable_quote_outcome_replay import (
        build_missing_outcome_bias_audit,
    )

    rows_path = tmp_path / "rows.jsonl"
    write_jsonl(rows_path, [
        {
            "data_state": "complete",
            "symbol": "SPY",
            "decision_date": "2021-01-04",
            "strategy": "long_call",
            "holding_period_days": 5,
            "strategy_map_status": "favored",
            "selected_legs": [{"bid": 1.0, "ask": 1.1, "mid_price": 1.05, "volume": 100, "open_interest": 500}],
        },
        {
            "data_state": "partial_exit_quote_missing",
            "missing_exit_quote_reasons": ["missing_exit_quote_after_entry_within_search_window"],
            "symbol": "QQQ",
            "decision_date": "2021-01-05",
            "strategy": "long_put",
            "holding_period_days": 10,
            "strategy_map_status": "allowed",
            "selected_legs": [{"bid": 2.0, "ask": 2.4, "mid_price": 2.2, "volume": 5, "open_interest": 20}],
        },
    ])
    result = build_missing_outcome_bias_audit(rows_path=rows_path, output_dir=tmp_path / "audit")
    assert result["is_ready"]
    assert result["input_row_count"] == 2
    assert result["complete_row_count"] == 1
    assert Path(result["paths"]["dimension_csv_path"]).exists()
