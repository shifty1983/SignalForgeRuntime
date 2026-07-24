from __future__ import annotations

import pytest

from signalforge.backtesting import (
    historical_strategy_quote_outcome_rows_builder
    as builder,
)


def _leg(
    *,
    action: str,
    strike: float,
    mid: float,
    option_right: str,
    expiration: str = "2026-02-20",
) -> dict[str, object]:
    normalized_right = option_right.lower()

    return {
        "action": action,
        "quantity": 1,
        "strike": strike,
        "mid_price": mid,
        "expiration": expiration,
        "option_right": normalized_right,
        "option_type": normalized_right.upper(),
    }


def _exit_leg(
    *,
    action: str,
    strike: float,
    mid: float,
    option_right: str,
    expiration: str = "2026-02-20",
) -> dict[str, object]:
    quantity = 1
    normalized_right = option_right.lower()

    return {
        "action": action,
        "quantity": quantity,
        "strike": strike,
        "expiration": expiration,
        "option_right": normalized_right,
        "option_type": normalized_right.upper(),
        "exit_mid_price": mid,
        "exit_leg_value": (
            mid * quantity
            if action == "BUY"
            else -mid * quantity
        ),
    }


def test_crossed_bull_call_exit_is_bounded_at_total_debit_loss() -> None:
    row = {
        "strategy": "bull_call_debit_spread",
        "entry_net_mid_debit": 2.0,
        "selected_legs": [
            _leg(
                action="BUY",
                strike=100.0,
                mid=4.0,
                option_right="call",
            ),
            _leg(
                action="SELL",
                strike=105.0,
                mid=2.0,
                option_right="call",
            ),
        ],
    }

    payload = builder._complete_outcome_payload(
        row=row,
        exit_legs=[
            _exit_leg(
                action="BUY",
                strike=100.0,
                mid=1.0,
                option_right="call",
            ),
            _exit_leg(
                action="SELL",
                strike=105.0,
                mid=2.0,
                option_right="call",
            ),
        ],
        target_exit_date="2026-01-02",
        outcome_date="2026-01-02",
    )

    assert payload["data_state"] == "complete", payload
    assert payload["outcome_state"] == "complete", payload

    assert payload[
        "strategy_adjusted_return_raw"
    ] == pytest.approx(-1.5)

    assert payload[
        "strategy_adjusted_return"
    ] == pytest.approx(-1.0)

    assert payload[
        "strategy_pnl_raw"
    ] == pytest.approx(-3.0)

    assert payload[
        "strategy_pnl"
    ] == pytest.approx(-2.0)

    assert payload[
        "exit_strategy_value"
    ] == pytest.approx(0.0)

    assert payload[
        "pnl_was_theoretically_bounded"
    ] is True


def test_invalid_zero_risk_credit_structure_is_partial(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        builder,
        "_max_strike_width",
        lambda legs: 0.5,
    )

    row = {
        "strategy": "iron_butterfly",
        "entry_net_mid_debit": -0.5,
        "selected_legs": [
            _leg(
                action="BUY",
                strike=99.5,
                mid=0.25,
                option_right="put",
            ),
            _leg(
                action="SELL",
                strike=100.0,
                mid=0.75,
                option_right="put",
            ),
        ],
    }

    assert builder._risk_capital(
        row,
        -0.5,
    ) is None

    payload = builder._complete_outcome_payload(
        row=row,
        exit_legs=[],
        target_exit_date="2026-01-02",
        outcome_date="2026-01-02",
    )

    assert (
        payload["data_state"]
        == "partial_risk_capital_missing"
    )

    assert (
        payload["outcome_state"]
        == "partial_risk_capital_missing"
    )


def test_valid_credit_spread_loss_is_bounded_at_defined_risk() -> None:
    row = {
        "strategy": "put_credit_spread",
        "entry_net_mid_debit": -1.0,
        "selected_legs": [
            _leg(
                action="SELL",
                strike=100.0,
                mid=2.0,
                option_right="put",
            ),
            _leg(
                action="BUY",
                strike=95.0,
                mid=1.0,
                option_right="put",
            ),
        ],
    }

    payload = builder._complete_outcome_payload(
        row=row,
        exit_legs=[
            _exit_leg(
                action="SELL",
                strike=100.0,
                mid=7.0,
                option_right="put",
            ),
            _exit_leg(
                action="BUY",
                strike=95.0,
                mid=1.0,
                option_right="put",
            ),
        ],
        target_exit_date="2026-01-02",
        outcome_date="2026-01-02",
    )

    assert payload["data_state"] == "complete", payload
    assert payload["outcome_state"] == "complete", payload

    assert payload[
        "strategy_adjusted_return_raw"
    ] == pytest.approx(-1.25)

    assert payload[
        "strategy_adjusted_return"
    ] == pytest.approx(-1.0)

    assert payload[
        "risk_capital"
    ] == pytest.approx(4.0)

    assert payload[
        "strategy_pnl_raw"
    ] == pytest.approx(-5.0)

    assert payload[
        "strategy_pnl"
    ] == pytest.approx(-4.0)

    assert payload[
        "pnl_was_theoretically_bounded"
    ] is True


def test_long_call_midpoint_outcome_remains_unchanged() -> None:
    row = {
        "strategy": "long_call",
        "entry_net_mid_debit": 2.0,
        "selected_legs": [
            _leg(
                action="BUY",
                strike=100.0,
                mid=2.0,
                option_right="call",
            ),
        ],
    }

    payload = builder._complete_outcome_payload(
        row=row,
        exit_legs=[
            _exit_leg(
                action="BUY",
                strike=100.0,
                mid=3.0,
                option_right="call",
            ),
        ],
        target_exit_date="2026-01-02",
        outcome_date="2026-01-02",
    )

    assert payload["data_state"] == "complete", payload

    assert payload[
        "strategy_adjusted_return_raw"
    ] == pytest.approx(0.5)

    assert payload[
        "strategy_adjusted_return"
    ] == pytest.approx(0.5)

    assert payload[
        "strategy_pnl_raw"
    ] == pytest.approx(1.0)

    assert payload[
        "strategy_pnl"
    ] == pytest.approx(1.0)

    assert payload[
        "pnl_was_theoretically_bounded"
    ] is False

    assert payload[
        "outcome_valuation_owner"
    ].endswith(
        "execution_adjusted_pnl_per_contract"
    )
