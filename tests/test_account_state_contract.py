from __future__ import annotations

from pathlib import Path
import math

from signalforge.engines.portfolio_construction.account_state import (
    validate_account_state_payload,
)
from signalforge.engines.portfolio_construction.position_sizing import (
    CURRENT_DECISION_MODE,
    build_portfolio_position_sizing_replay,
)


def _payload() -> dict:
    return {
        "account_state_id": "paper_20260713",
        "as_of_utc": "2026-07-13T21:00:00Z",
        "source": {
            "source_type": "manual_paper",
            "account_id": "paper",
        },
        "currency": "USD",
        "account_metrics": {
            "net_liquidation_value": 100000.0,
            "buying_power": 80000.0,
            "available_funds": 7000.0,
        },
        "open_positions": [
            {
                "position_id": "open_1",
                "symbol": "IWM",
                "quantity": 1,
                "status": "open",
                "strategy": "iron_condor",
                "regime_label": "risk_on",
                "maximum_loss_dollars": 2000.0,
            }
        ],
        "pending_orders": [
            {
                "order_id": "pending_1",
                "symbol": "QQQ",
                "status": "working",
                "strategy": "bull_call_debit_spread",
                "action": "BUY",
                "reserved_max_loss_dollars": 1000.0,
            }
        ],
    }


def _current_row(symbol: str = "SPY", decision_date: str = "2026-07-13") -> dict:
    return {
        "decision_mode": CURRENT_DECISION_MODE,
        "portfolio_usable": True,
        "portfolio_skip_reasons": [],
        "realized_return": None,
        "sequence_id": "portfolio_selected_trade_00000001",
        "sequence_index": 1,
        "trade_key": f"{decision_date}|{symbol}|bull_call_debit_spread",
        "decision_date": decision_date,
        "symbol": symbol,
        "selected_strategy": "bull_call_debit_spread",
        "original_index": 0,
        "source_fields": {},
        "source_row": {
            "selection_state": "selected",
            "selection_uses_future_rows": False,
            "selection_uses_current_row_outcome": False,
            "selection_uses_realized_outcome": False,
        },
    }


def _summary() -> dict:
    return {
        "is_ready": True,
        "decision_mode": CURRENT_DECISION_MODE,
        "decision_state": "current_selected_trade_sequence_ready",
    }


def test_valid_account_state_derives_open_and_pending_risk() -> None:
    result = validate_account_state_payload(_payload())

    assert result.summary["is_ready"] is True
    derived = result.account_state["derived_risk_state"]
    assert derived["existing_open_risk_dollars"] == 2000.0
    assert derived["pending_order_reserved_risk_dollars"] == 1000.0
    assert derived["total_committed_risk_dollars"] == 3000.0
    assert derived["existing_open_symbols"] == ["IWM"]
    assert derived["pending_order_symbols"] == ["QQQ"]
    assert derived["risk_by_symbol_dollars"] == {"IWM": 2000.0, "QQQ": 1000.0}


def test_unknown_open_position_risk_is_blocked() -> None:
    payload = _payload()
    payload["open_positions"][0].pop("maximum_loss_dollars")

    result = validate_account_state_payload(payload)

    assert result.summary["is_ready"] is False
    assert any(
        "unknown_or_invalid_maximum_loss_dollars" in blocker
        for blocker in result.summary["blockers"]
    )


def test_unknown_pending_order_risk_is_blocked() -> None:
    payload = _payload()
    payload["pending_orders"][0].pop("reserved_max_loss_dollars")

    result = validate_account_state_payload(payload)

    assert result.summary["is_ready"] is False
    assert any(
        "unknown_or_invalid_reserved_max_loss_dollars" in blocker
        for blocker in result.summary["blockers"]
    )


def test_terminal_pending_order_is_excluded_with_warning() -> None:
    payload = _payload()
    payload["pending_orders"][0]["status"] = "filled"

    result = validate_account_state_payload(payload)

    assert result.summary["is_ready"] is True
    assert result.summary["pending_order_reserved_risk_dollars"] == 0.0
    assert any("terminal_status_excluded" in warning for warning in result.summary["warnings"])


def test_position_sizing_reserves_pending_order_risk(tmp_path: Path) -> None:
    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[_current_row()],
        selected_trade_sequence_summary=_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        account_state=_payload(),
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
        max_portfolio_heat_pct=0.035,
        max_new_positions=5,
    )

    assert result.summary["is_ready"] is True
    capital = result.summary["capital_model"]
    assert capital["existing_open_risk_dollars"] == 2000.0
    assert capital["pending_order_reserved_risk_dollars"] == 1000.0
    assert capital["total_committed_risk_before_new_allocations_dollars"] == 3000.0
    assert math.isclose(result.rows[0]["position_risk_dollars"], 500.0, abs_tol=0.01)
    assert capital["remaining_portfolio_heat_dollars"] == 0.0


def test_position_sizing_blocks_account_state_that_predates_decision(tmp_path: Path) -> None:
    payload = _payload()
    payload["as_of_utc"] = "2026-07-12T21:00:00Z"

    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[_current_row()],
        selected_trade_sequence_summary=_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        account_state=payload,
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
        max_portfolio_heat_pct=0.10,
        max_new_positions=5,
    )

    assert result.summary["is_ready"] is False
    assert "account_state_predates_decision_date" in result.summary["blockers"]


def test_position_sizing_blocks_symbol_overlap_from_contract(tmp_path: Path) -> None:
    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[_current_row(symbol="QQQ")],
        selected_trade_sequence_summary=_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        account_state=_payload(),
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
        max_portfolio_heat_pct=0.10,
        max_new_positions=5,
    )

    assert result.summary["is_ready"] is True
    assert result.summary["decision_state"] == "valid_no_trade"
    assert "pending_order_symbol" in result.rows[0]["sizing_skip_reasons"]


def test_legacy_scalar_account_state_remains_backward_compatible(tmp_path: Path) -> None:
    result = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=[_current_row()],
        selected_trade_sequence_summary=_summary(),
        output_dir=tmp_path,
        mode=CURRENT_DECISION_MODE,
        current_account_equity=100000.0,
        risk_per_trade_pct=0.01,
        max_trade_risk_dollars=1000.0,
        max_portfolio_heat_pct=0.10,
        existing_open_risk_dollars=0.0,
        max_new_positions=5,
        existing_open_symbols=[],
        pending_order_symbols=[],
    )

    assert result.summary["is_ready"] is True
    assert "legacy_scalar_account_state_inputs_deprecated" in result.summary["warnings"]
