from __future__ import annotations

from pathlib import Path

from signalforge.engines.portfolio_construction.position_sizing import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_portfolio_position_sizing_replay,
)


def _historical_row(*, realized_return: float | None = 0.25) -> dict:
    return {
        "portfolio_usable": True,
        "realized_return": realized_return,
        "sequence_id": "portfolio_selected_trade_00000001",
        "sequence_index": 1,
        "trade_key": "2026-06-10|SPY|bull_call_debit_spread",
        "decision_date": "2026-06-10",
        "selected_outcome_availability_date": "2026-07-10",
        "symbol": "SPY",
        "selected_strategy": "bull_call_debit_spread",
        "original_index": 0,
        "source_fields": {},
        "source_row": {
            "selection_state": "selected",
            "selected_expectancy_score": 0.2,
            "selected_expectancy_sample_count": 50,
        },
    }


def _current_row(
    *,
    symbol: str = "SPY",
    sequence_index: int = 1,
) -> dict:
    return {
        "decision_mode": CURRENT_DECISION_MODE,
        "portfolio_usable": True,
        "portfolio_skip_reasons": [],
        "realized_return": None,
        "sequence_id": f"portfolio_selected_trade_{sequence_index:08d}",
        "sequence_index": sequence_index,
        "trade_key": f"2026-07-13|{symbol}|bull_call_debit_spread",
        "decision_date": "2026-07-13",
        "symbol": symbol,
        "selected_strategy": "bull_call_debit_spread",
        "original_index": sequence_index - 1,
        "source_fields": {},
        "source_row": {
            "selection_state": "selected",
            "selection_uses_future_rows": False,
            "selection_uses_current_row_outcome": False,
            "selection_uses_realized_outcome": False,
        },
    }


def _current_summary(*, state: str = "current_selected_trade_sequence_ready") -> dict:
    return {
        "is_ready": True,
        "decision_mode": CURRENT_DECISION_MODE,
        "decision_state": state,
    }


def _current_kwargs() -> dict:
    return {
        "mode": CURRENT_DECISION_MODE,
        "current_account_equity": 100000.0,
        "risk_per_trade_pct": 0.01,
        "max_trade_risk_dollars": 1000.0,
        "max_portfolio_heat_pct": 0.10,
        "existing_open_risk_dollars": 0.0,
        "max_new_positions": 10,
        "existing_open_symbols": [],
        "pending_order_symbols": [],
    }


def test_historical_default_matches_explicit_mode(tmp_path: Path) -> None:
    rows = [_historical_row()]
    summary = {"is_ready": True}
    output = tmp_path / "same"

    default_result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=rows,
        selected_trade_sequence_summary=summary,
        output_dir=output,
    )
    explicit_result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=rows,
        selected_trade_sequence_summary=summary,
        output_dir=output,
        mode=HISTORICAL_REPLAY_MODE,
    )

    assert default_result.rows == explicit_result.rows
    assert default_result.summary == explicit_result.summary


def test_historical_mode_still_requires_realized_return(tmp_path: Path) -> None:
    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[_historical_row(realized_return=None)],
        selected_trade_sequence_summary={"is_ready": True},
        output_dir=tmp_path,
        mode=HISTORICAL_REPLAY_MODE,
    )

    assert result.summary["is_ready"] is False
    assert "no_sized_trades" in result.summary["blockers"]
    assert "missing_realized_return" in result.rows[0]["sizing_skip_reasons"]


def test_current_mode_sizes_unresolved_trade_without_outcome(tmp_path: Path) -> None:
    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[_current_row()],
        selected_trade_sequence_summary=_current_summary(),
        output_dir=tmp_path,
        **_current_kwargs(),
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "current_position_sizing_ready"
    assert result.rows[0]["sizing_state"] == "sized"
    assert result.rows[0]["position_risk_dollars"] == 1000.0
    assert result.rows[0]["realized_return"] is None
    assert result.rows[0]["realized_pnl_dollars"] is None
    assert result.rows[0]["contract_quantity"] is None


def test_current_mode_no_trade_is_valid(tmp_path: Path) -> None:
    row = _current_row()
    row["portfolio_usable"] = False
    row["portfolio_skip_reasons"] = ["no_trade"]
    row["source_row"] = {"selection_state": "no_trade", "is_no_trade": True}

    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[row],
        selected_trade_sequence_summary=_current_summary(state="valid_no_trade"),
        output_dir=tmp_path,
        **_current_kwargs(),
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "valid_no_trade"
    assert result.summary["sized_trade_count"] == 0
    assert result.rows[0]["sizing_state"] == "skipped"
    assert "no_trade" in result.rows[0]["sizing_skip_reasons"]


def test_current_mode_enforces_aggregate_heat(tmp_path: Path) -> None:
    kwargs = _current_kwargs()
    kwargs["max_portfolio_heat_pct"] = 0.015

    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[
            _current_row(symbol="SPY", sequence_index=1),
            _current_row(symbol="QQQ", sequence_index=2),
        ],
        selected_trade_sequence_summary=_current_summary(),
        output_dir=tmp_path,
        **kwargs,
    )

    assert result.summary["is_ready"] is True
    assert [row["position_risk_dollars"] for row in result.rows] == [1000.0, 500.0]
    assert result.summary["capital_model"]["newly_allocated_risk_dollars"] == 1500.0
    assert result.summary["capital_model"]["remaining_portfolio_heat_dollars"] == 0.0


def test_current_mode_blocks_missing_account_state(tmp_path: Path) -> None:
    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[_current_row()],
        selected_trade_sequence_summary=_current_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        current_account_equity=None,
        max_portfolio_heat_pct=None,
        existing_open_risk_dollars=None,
        max_new_positions=None,
        existing_open_symbols=None,
        pending_order_symbols=None,
    )

    assert result.summary["is_ready"] is False
    assert "invalid_or_missing_current_account_equity" in result.summary["blockers"]
    assert "invalid_or_missing_max_portfolio_heat_pct" in result.summary["blockers"]
    assert "existing_open_symbols_not_supplied" in result.summary["blockers"]
    assert "pending_order_symbols_not_supplied" in result.summary["blockers"]


def test_current_mode_blocks_selection_leakage(tmp_path: Path) -> None:
    row = _current_row()
    row["source_row"]["selection_uses_realized_outcome"] = True

    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[row],
        selected_trade_sequence_summary=_current_summary(),
        output_dir=tmp_path,
        **_current_kwargs(),
    )

    assert result.summary["is_ready"] is False
    assert "selection_leakage_flags_detected" in result.summary["blockers"]
    assert "selection_uses_realized_outcome" in result.rows[0]["sizing_skip_reasons"]
