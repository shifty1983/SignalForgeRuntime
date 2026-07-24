from __future__ import annotations

from datetime import date

from signalforge.engines.portfolio_construction.contract_quantized_allocation import (
    ContractAllocationPolicy,
    derive_one_contract_risk,
    run_contract_quantized_allocation,
)


def long_call_legs() -> list[dict]:
    return [
        {
            "action": "buy",
            "option_right": "call",
            "strike": 100.0,
            "bid": 1.9,
            "ask": 2.1,
            "mid_price": 2.0,
            "quantity": 1,
        }
    ]


def iron_butterfly_legs() -> list[dict]:
    return [
        {
            "action": "buy",
            "option_right": "put",
            "strike": 95.0,
            "bid": 0.9,
            "ask": 1.1,
            "mid_price": 1.0,
            "quantity": 1,
        },
        {
            "action": "sell",
            "option_right": "put",
            "strike": 100.0,
            "bid": 2.9,
            "ask": 3.1,
            "mid_price": 3.0,
            "quantity": 1,
        },
        {
            "action": "sell",
            "option_right": "call",
            "strike": 100.0,
            "bid": 2.9,
            "ask": 3.1,
            "mid_price": 3.0,
            "quantity": 1,
        },
        {
            "action": "buy",
            "option_right": "call",
            "strike": 105.0,
            "bid": 0.9,
            "ask": 1.1,
            "mid_price": 1.0,
            "quantity": 1,
        },
    ]


def trade(
    *,
    trade_id: str,
    symbol: str,
    entry: str,
    exit_date: str,
    capital_requirement: float,
    normalization_risk: float,
    realized_return: float,
    score: float = 0.1,
) -> dict:
    return {
        "trade_id": trade_id,
        "sequence_id": trade_id,
        "trade_key": trade_id,
        "symbol": symbol,
        "strategy": "long_call",
        "entry_date": date.fromisoformat(entry),
        "exit_date": date.fromisoformat(exit_date),
        "holding_period_days": 5,
        "selected_expectancy_score": score,
        "selected_expectancy_sample_count": 50,
        "realized_return": realized_return,
        "capital_requirement_per_contract": (
            capital_requirement
        ),
        "normalization_max_loss_per_contract": (
            normalization_risk
        ),
    }


def test_long_call_uses_mid_for_normalization_and_ask_for_capital() -> None:
    risk, reasons = derive_one_contract_risk(
        strategy="long_call",
        selected_legs=long_call_legs(),
    )

    assert reasons == []
    assert risk is not None
    assert (
        risk[
            "normalization_max_loss_per_contract"
        ]
        == 200.0
    )
    assert (
        risk[
            "capital_requirement_per_contract"
        ]
        == 210.0
    )


def test_iron_butterfly_defined_risk_is_width_minus_credit() -> None:
    risk, reasons = derive_one_contract_risk(
        strategy="iron_butterfly",
        selected_legs=iron_butterfly_legs(),
    )

    assert reasons == []
    assert risk is not None
    assert (
        risk[
            "normalization_max_loss_per_contract"
        ]
        == 100.0
    )
    assert round(
        risk[
            "capital_requirement_per_contract"
        ],
        8,
    ) == 140.0


def test_one_contract_mode_rejects_contract_above_one_percent() -> None:
    rows = [
        trade(
            trade_id="a",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            capital_requirement=200.0,
            normalization_risk=190.0,
            realized_return=0.5,
        )
    ]
    policy = ContractAllocationPolicy(
        policy_id="test",
        starting_equity=10000.0,
        quantity_mode="one_contract",
    )

    allocation, _, summary = (
        run_contract_quantized_allocation(
            rows,
            policy=policy,
        )
    )

    assert summary["admitted_trade_count"] == 0
    assert allocation[0]["allocation_state"] == "rejected"
    assert (
        "one_contract_exceeds_trade_risk_budget"
        in allocation[0][
            "allocation_rejection_reasons"
        ]
    )


def test_integer_target_quantity_is_floored_and_capped() -> None:
    rows = [
        trade(
            trade_id="a",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            capital_requirement=40.0,
            normalization_risk=35.0,
            realized_return=1.0,
        )
    ]
    policy = ContractAllocationPolicy(
        policy_id="test",
        starting_equity=100000.0,
        quantity_mode="integer_risk_target_cap_10",
    )

    allocation, _, summary = (
        run_contract_quantized_allocation(
            rows,
            policy=policy,
        )
    )

    assert allocation[0]["contract_count"] == 10
    assert (
        allocation[0][
            "capital_at_risk_dollars"
        ]
        == 400.0
    )
    assert (
        summary["capital"][
            "ending_equity"
        ]
        == 100350.0
    )


def test_same_day_entry_occurs_before_exit() -> None:
    rows = [
        trade(
            trade_id="old",
            symbol="SPY",
            entry="2026-01-01",
            exit_date="2026-01-05",
            capital_requirement=100.0,
            normalization_risk=100.0,
            realized_return=0.0,
            score=0.2,
        ),
        trade(
            trade_id="new",
            symbol="QQQ",
            entry="2026-01-05",
            exit_date="2026-01-10",
            capital_requirement=100.0,
            normalization_risk=100.0,
            realized_return=0.0,
            score=0.1,
        ),
    ]
    policy = ContractAllocationPolicy(
        policy_id="test",
        starting_equity=10000.0,
        quantity_mode="one_contract",
        maximum_open_positions=1,
    )

    allocation, _, summary = (
        run_contract_quantized_allocation(
            rows,
            policy=policy,
        )
    )
    states = {
        row["trade_id"]: row[
            "allocation_state"
        ]
        for row in allocation
    }

    assert states["old"] == "admitted"
    assert states["new"] == "rejected"
    assert (
        summary[
            "rejection_reason_counts"
        ]["maximum_open_positions"]
        == 1
    )


def test_one_dollar_defined_risk_is_cent_quantized() -> None:
    legs = [
        {
            "action": "buy",
            "option_right": "put",
            "strike": 95.0,
            "bid": 0.005,
            "ask": 0.005,
            "mid_price": 0.005,
            "quantity": 1,
        },
        {
            "action": "sell",
            "option_right": "put",
            "strike": 100.0,
            "bid": 2.5,
            "ask": 2.5,
            "mid_price": 2.5,
            "quantity": 1,
        },
        {
            "action": "sell",
            "option_right": "call",
            "strike": 100.0,
            "bid": 2.5,
            "ask": 2.5,
            "mid_price": 2.5,
            "quantity": 1,
        },
        {
            "action": "buy",
            "option_right": "call",
            "strike": 105.0,
            "bid": 0.005,
            "ask": 0.005,
            "mid_price": 0.005,
            "quantity": 1,
        },
    ]

    risk, reasons = derive_one_contract_risk(
        strategy="iron_butterfly",
        selected_legs=legs,
    )

    assert reasons == []
    assert risk is not None
    assert (
        risk[
            "normalization_max_loss_per_contract"
        ]
        == 1.0
    )
    assert (
        risk[
            "capital_requirement_per_contract"
        ]
        == 1.0
    )
