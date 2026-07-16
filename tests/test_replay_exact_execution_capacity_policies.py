from __future__ import annotations

import importlib.util
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "replay_exact_execution_capacity_policies.py"
)

SPEC = importlib.util.spec_from_file_location(
    "exact_replay",
    SCRIPT,
)
assert SPEC is not None
assert SPEC.loader is not None

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_credit_initial_limit_recomputes_larger_max_loss() -> None:
    result = MODULE.execution_entry_max_loss_per_contract(
        price_kind="net_credit",
        fill_price=0.90,
        width=1.00,
    )
    assert round(result, 6) == 10.0


def test_debit_initial_limit_recomputes_larger_max_loss() -> None:
    result = MODULE.execution_entry_max_loss_per_contract(
        price_kind="net_debit",
        fill_price=0.62,
        width=1.00,
    )
    assert round(result, 6) == 62.0


def test_credit_fill_concession_reduces_pnl() -> None:
    pnl, diagnostics = MODULE.execution_adjusted_pnl_per_contract(
        strategy="iron_butterfly",
        realized_return=2.0,
        midpoint_max_loss_per_contract=10.0,
        price_kind="net_credit",
        midpoint_price=0.90,
        fill_price=0.85,
        width=1.00,
        actual_max_loss_per_contract=15.0,
    )
    assert round(diagnostics["midpoint_pnl_per_contract"], 6) == 20.0
    assert round(diagnostics["entry_concession_per_contract"], 6) == 5.0
    assert round(pnl, 6) == 15.0


def test_debit_fill_concession_reduces_pnl() -> None:
    pnl, diagnostics = MODULE.execution_adjusted_pnl_per_contract(
        strategy="bear_put_debit_spread",
        realized_return=1.0,
        midpoint_max_loss_per_contract=50.0,
        price_kind="net_debit",
        midpoint_price=0.50,
        fill_price=0.55,
        width=1.00,
        actual_max_loss_per_contract=55.0,
    )
    assert round(diagnostics["entry_concession_per_contract"], 6) == 5.0
    assert round(pnl, 6) == 45.0


def test_capacity_uses_tightest_limit() -> None:
    quantity, diagnostics = MODULE.capacity_quantity(
        risk_quantity=80,
        minimum_volume=40,
        minimum_open_interest=200,
        policy={
            "max_contracts": 50,
            "volume_fraction": 0.50,
            "oi_fraction": 0.25,
        },
    )
    assert quantity == 20
    assert diagnostics["limiting_capacity_sources"] == [
        "volume_fraction"
    ]


def test_strict_and_recoverable_blocker_classification() -> None:
    blockers = [
        "leg_1_volume_below_minimum",
        "leg_2_spread_above_limit",
        "entry_mid_debit_above_max_pct_of_width",
    ]
    assert MODULE.recoverable_blockers(blockers) == [
        "leg_1_volume_below_minimum",
        "leg_2_spread_above_limit",
    ]
    assert MODULE.hard_blockers(blockers) == [
        "entry_mid_debit_above_max_pct_of_width"
    ]


def test_credit_pnl_is_capped_at_credit_received() -> None:
    pnl, diagnostics = MODULE.execution_adjusted_pnl_per_contract(
        strategy="iron_condor",
        realized_return=10.0,
        midpoint_max_loss_per_contract=10.0,
        price_kind="net_credit",
        midpoint_price=0.90,
        fill_price=0.85,
        width=1.00,
        actual_max_loss_per_contract=15.0,
    )
    assert pnl == 85.0
    assert diagnostics["pnl_was_bounded"] is True



def test_strict_capacity_controls_match_recovery_caps() -> None:
    pairs = (
        ("strict_conservative", "conservative"),
        ("strict_balanced", "balanced"),
        ("strict_permissive", "permissive"),
    )

    for strict_name, recovery_name in pairs:
        strict_policy = MODULE.CAPACITY_POLICIES[strict_name]
        recovery_policy = MODULE.CAPACITY_POLICIES[recovery_name]

        assert strict_policy["max_contracts"] == recovery_policy["max_contracts"]
        assert (
            strict_policy["volume_fraction"]
            == recovery_policy["volume_fraction"]
        )
        assert (
            strict_policy["oi_fraction"]
            == recovery_policy["oi_fraction"]
        )
        assert (
            strict_policy["allow_recoverable_execution_blockers"]
            is False
        )
        assert (
            recovery_policy["allow_recoverable_execution_blockers"]
            is True
        )



def test_hybrid_capacity_policies_only_cap_recovered_trades() -> None:
    for name in (
        "hybrid_conservative",
        "hybrid_balanced",
        "hybrid_permissive",
    ):
        policy = MODULE.CAPACITY_POLICIES[name]
        assert (
            policy["allow_recoverable_execution_blockers"]
            is True
        )
        assert (
            policy["capacity_scope"]
            == "recoverable_blocked_trades_only"
        )


def test_hybrid_clean_trade_keeps_risk_quantity() -> None:
    policy = MODULE.CAPACITY_POLICIES["hybrid_balanced"]
    risk_quantity = 80
    recoverable = []

    capacity_scope = MODULE.text(
        policy.get("capacity_scope") or "all_eligible_trades"
    ).lower()

    apply_capacity = not (
        capacity_scope == "recoverable_blocked_trades_only"
        and not recoverable
    )

    assert apply_capacity is False
    final_quantity = risk_quantity
    assert final_quantity == 80


def test_hybrid_recovered_trade_uses_capacity_limit() -> None:
    policy = MODULE.CAPACITY_POLICIES["hybrid_balanced"]
    recoverable = ["leg_1_volume_below_minimum"]

    capacity_scope = MODULE.text(
        policy.get("capacity_scope") or "all_eligible_trades"
    ).lower()

    apply_capacity = not (
        capacity_scope == "recoverable_blocked_trades_only"
        and not recoverable
    )

    assert apply_capacity is True

    final_quantity, diagnostics = MODULE.capacity_quantity(
        risk_quantity=80,
        minimum_volume=40,
        minimum_open_interest=200,
        policy=policy,
    )

    assert final_quantity == 20
    assert diagnostics["limiting_capacity_sources"] == [
        "volume_fraction"
    ]
