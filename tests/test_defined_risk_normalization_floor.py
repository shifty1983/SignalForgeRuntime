from __future__ import annotations

from signalforge.engines.execution.capacity_policy import (
    entry_max_loss_per_contract,
)


def test_sub_dollar_defined_risk_max_loss_is_rejected() -> None:
    value, reason = entry_max_loss_per_contract(
        price_kind="net_credit",
        initial_limit_price=4.999999999999999,
        defined_risk_width=5.0,
    )

    assert value is None
    assert reason == (
        "defined_risk_max_loss_below_normalization_floor"
    )


def test_one_dollar_defined_risk_max_loss_is_allowed() -> None:
    value, reason = entry_max_loss_per_contract(
        price_kind="net_credit",
        initial_limit_price=4.99,
        defined_risk_width=5.0,
    )

    assert value is not None
    assert abs(value - 1.0) < 1e-6
    assert reason == (
        "configured_initial_limit_defined_risk_less_credit"
    )


def test_normal_credit_max_loss_is_unchanged() -> None:
    value, reason = entry_max_loss_per_contract(
        price_kind="net_credit",
        initial_limit_price=4.50,
        defined_risk_width=5.0,
    )

    assert value == 50.0
    assert reason == (
        "configured_initial_limit_defined_risk_less_credit"
    )
