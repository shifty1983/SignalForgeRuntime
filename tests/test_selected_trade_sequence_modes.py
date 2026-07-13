from __future__ import annotations

from pathlib import Path

from signalforge.engines.portfolio_construction.selected_trade_sequence import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_portfolio_selected_trade_sequence,
)


def _ready_summary() -> dict[str, object]:
    return {
        "artifact_type": "signalforge_historical_strategy_selection_rows",
        "is_ready": True,
        "blocker_count": 0,
        "blockers": [],
    }


def _historical_selected_row() -> dict[str, object]:
    return {
        "decision_date": "2026-06-10",
        "symbol": "SPY",
        "selection_state": "selected",
        "selected_strategy": "bull_call_debit_spread",
        "selected_strategy_adjusted_return": 0.12,
        "selected_training_window_end": "2026-06-09",
        "data_state": "complete",
        "outcome_state": "complete",
        "is_selected_trade": True,
        "is_portfolio_reconstructable": True,
        "selection_uses_realized_outcome": False,
        "selection_uses_current_row_outcome": False,
        "selection_uses_future_rows": False,
    }


def _current_selected_row(
    *,
    symbol: str = "SPY",
    strategy: str = "bull_call_debit_spread",
) -> dict[str, object]:
    return {
        "decision_date": "2026-06-10",
        "symbol": symbol,
        "selection_state": "selected",
        "selected_strategy": strategy,
        "selected_training_window_end": "2026-06-09",
        "selected_data_state": "partial_contract_outcome_missing",
        "selected_outcome_state": "outcome_pending",
        "selection_uses_realized_outcome": False,
        "selection_uses_current_row_outcome": False,
        "selection_uses_future_rows": False,
        "source_candidate": {
            "data_state": "partial_contract_outcome_missing",
            "training_window_end": "2026-06-09",
            "uses_current_row_outcome": False,
            "uses_future_rows": False,
        },
    }


def test_default_mode_matches_explicit_historical_mode(tmp_path: Path) -> None:
    default_result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[_historical_selected_row()],
        strategy_selection_summary=_ready_summary(),
        output_dir=tmp_path / "default",
    )
    explicit_result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[_historical_selected_row()],
        strategy_selection_summary=_ready_summary(),
        output_dir=tmp_path / "explicit",
        mode=HISTORICAL_REPLAY_MODE,
    )

    assert default_result.rows == explicit_result.rows
    assert default_result.summary["decision_mode"] == HISTORICAL_REPLAY_MODE
    assert default_result.summary["is_ready"] is True
    assert default_result.rows[0]["realized_return"] == 0.12
    assert "decision_mode" not in default_result.rows[0]


def test_current_mode_accepts_unresolved_selected_trade(tmp_path: Path) -> None:
    result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[_current_selected_row()],
        strategy_selection_summary=_ready_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "current_selected_trade_sequence_ready"
    assert result.summary["sequence_eligible_trade_count"] == 1
    assert result.summary["realized_return_required"] is False
    assert result.rows[0]["portfolio_usable"] is True
    assert result.rows[0]["sequence_eligible"] is True
    assert result.rows[0]["realized_return"] is None


def test_current_mode_treats_no_trade_as_ready(tmp_path: Path) -> None:
    no_trade_row = {
        "decision_date": "2026-06-10",
        "symbol": "SPY",
        "selection_state": "no_trade",
        "selected_strategy": None,
        "selection_uses_realized_outcome": False,
        "selection_uses_current_row_outcome": False,
        "selection_uses_future_rows": False,
    }
    no_trade_summary = {
        "is_ready": False,
        "blocker_count": 1,
        "blockers": ["no_selected_strategy_rows"],
    }

    result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[no_trade_row],
        strategy_selection_summary=no_trade_summary,
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "valid_no_trade"
    assert result.summary["sequence_eligible_trade_count"] == 0
    assert result.summary["warning_count"] == 1
    assert result.rows[0]["portfolio_skip_reasons"] == ["no_trade"]


def test_symbol_date_duplicate_blocks_even_when_strategy_differs(tmp_path: Path) -> None:
    rows = [
        _current_selected_row(strategy="bull_call_debit_spread"),
        _current_selected_row(strategy="put_credit_spread"),
    ]

    result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=rows,
        strategy_selection_summary=_ready_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is False
    assert "duplicate_symbol_date_trade_keys" in result.summary["blockers"]
    assert result.summary["duplicate_symbol_date_key_count"] == 1


def test_current_mode_blocks_future_or_outcome_dependent_selection(
    tmp_path: Path,
) -> None:
    row = _current_selected_row()
    row["selected_training_window_end"] = "2026-06-11"
    row["selection_uses_current_row_outcome"] = True

    result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[row],
        strategy_selection_summary=_ready_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
    )

    assert result.summary["is_ready"] is False
    assert "future_expectancy_asof_date_detected" in result.summary["blockers"]
    assert "current_row_outcome_usage_detected" in result.summary["blockers"]


def test_historical_mode_still_requires_realized_return(tmp_path: Path) -> None:
    row = _historical_selected_row()
    row.pop("selected_strategy_adjusted_return")

    result = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[row],
        strategy_selection_summary=_ready_summary(),
        output_dir=tmp_path,
        mode=HISTORICAL_REPLAY_MODE,
    )

    assert result.summary["is_ready"] is False
    assert "no_portfolio_usable_selected_trades" in result.summary["blockers"]
    assert result.summary["skip_reason_counts"]["missing_realized_return"] == 1
