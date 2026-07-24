"""Quote-native historical executable outcome economics.

This module owns the economic conversion from exact selected option legs plus
historical entry/exit quotes into gross midpoint and executable net outcomes.
It deliberately contains no artifact discovery or file I/O so live/current and
historical adapters can share the same fill and fee rules.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

from signalforge.engines.execution.capacity_policy import (
    CONTRACT_MULTIPLIER,
    entry_max_loss_per_contract,
)

BUY = "buy"
SELL = "sell"

GROSS_POLICY_ID = "gross_mid_reference"
PLANNING_POLICY_ID = "planning_25pct_adverse_half_spread_fees_v1"
CONSERVATIVE_POLICY_ID = "conservative_50pct_adverse_half_spread_fees_v1"
FULL_BID_ASK_POLICY_ID = "full_bid_ask_fees_stress"

SCHEMA_VERSION = "signalforge_historical_executable_outcome.v1"


@dataclass(frozen=True)
class HistoricalFillPolicy:
    """Versioned historical fill and fee assumption.

    Fractions are measured from midpoint toward the adverse quote. A value of
    0.25 means 25% of the distance from midpoint to ask for buys, or midpoint
    to bid for sells, on each leg and side of the round trip.
    """

    policy_id: str
    entry_adverse_half_spread_fraction: float
    exit_adverse_half_spread_fraction: float
    per_contract_leg_side_fee_dollars: float = 0.0
    minimum_per_leg_order_dollars: float = 0.0
    maximum_relative_spread: float | None = None

    def validate(self) -> None:
        if not self.policy_id.strip():
            raise ValueError("policy_id is required")
        for name, value in (
            ("entry_adverse_half_spread_fraction", self.entry_adverse_half_spread_fraction),
            ("exit_adverse_half_spread_fraction", self.exit_adverse_half_spread_fraction),
        ):
            if not math.isfinite(value) or not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0, 1]")
        for name, value in (
            ("per_contract_leg_side_fee_dollars", self.per_contract_leg_side_fee_dollars),
            ("minimum_per_leg_order_dollars", self.minimum_per_leg_order_dollars),
        ):
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be nonnegative")
        if self.maximum_relative_spread is not None:
            if (
                not math.isfinite(self.maximum_relative_spread)
                or self.maximum_relative_spread <= 0
            ):
                raise ValueError("maximum_relative_spread must be positive")

    def contract(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


def default_historical_fill_policies() -> tuple[HistoricalFillPolicy, ...]:
    """Return the Phase-2 shadow policy set.

    The fee values are configured modeling assumptions retained from the prior
    robustness work. They are not a claim that every venue/order receives the
    same fee schedule.
    """

    return (
        HistoricalFillPolicy(
            policy_id=GROSS_POLICY_ID,
            entry_adverse_half_spread_fraction=0.0,
            exit_adverse_half_spread_fraction=0.0,
        ),
        HistoricalFillPolicy(
            policy_id=PLANNING_POLICY_ID,
            entry_adverse_half_spread_fraction=0.25,
            exit_adverse_half_spread_fraction=0.25,
            per_contract_leg_side_fee_dollars=0.75,
            minimum_per_leg_order_dollars=1.0,
        ),
        HistoricalFillPolicy(
            policy_id=CONSERVATIVE_POLICY_ID,
            entry_adverse_half_spread_fraction=0.50,
            exit_adverse_half_spread_fraction=0.50,
            per_contract_leg_side_fee_dollars=0.75,
            minimum_per_leg_order_dollars=1.0,
        ),
        HistoricalFillPolicy(
            policy_id=FULL_BID_ASK_POLICY_ID,
            entry_adverse_half_spread_fraction=1.0,
            exit_adverse_half_spread_fraction=1.0,
            per_contract_leg_side_fee_dollars=0.75,
            minimum_per_leg_order_dollars=1.0,
        ),
    )


def _number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _integer(value: Any, default: int = 1) -> int:
    parsed = _number(value)
    if parsed is None:
        return default
    result = int(round(abs(parsed)))
    return result if result > 0 else default


def _action(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if text in {BUY, SELL}:
        return text
    return None


def _reverse_action(action: str) -> str:
    if action == BUY:
        return SELL
    if action == SELL:
        return BUY
    raise ValueError(f"Unsupported action: {action!r}")


def _quote_triplet(
    leg: Mapping[str, Any],
    *,
    prefix: str,
) -> tuple[float, float, float] | None:
    bid = _number(leg.get(f"{prefix}bid"))
    ask = _number(leg.get(f"{prefix}ask"))
    mid = _number(
        leg.get(f"{prefix}mid_price")
        if prefix
        else leg.get("mid_price") or leg.get("mid")
    )

    if bid is None or ask is None or bid < 0 or ask < bid:
        return None
    if mid is None:
        mid = (bid + ask) / 2.0
    if mid < bid - 1e-9 or mid > ask + 1e-9:
        return None
    return bid, ask, mid


def _adverse_fill_price(
    *,
    action: str,
    bid: float,
    ask: float,
    mid: float,
    adverse_half_spread_fraction: float,
) -> float:
    if action == BUY:
        return mid + adverse_half_spread_fraction * max(ask - mid, 0.0)
    if action == SELL:
        return mid - adverse_half_spread_fraction * max(mid - bid, 0.0)
    raise ValueError(f"Unsupported action: {action!r}")


def _signed_value(action: str, price: float, quantity: int) -> float:
    if action == BUY:
        return price * quantity
    if action == SELL:
        return -price * quantity
    raise ValueError(f"Unsupported action: {action!r}")


def _relative_spread(bid: float, ask: float, mid: float) -> float | None:
    if mid <= 0:
        return None
    return max(ask - bid, 0.0) / mid


def _entry_midpoint_debit(row: Mapping[str, Any]) -> float | None:
    explicit = _number(row.get("entry_net_mid_debit"))
    if explicit is not None:
        return explicit

    total = 0.0
    legs = row.get("selected_legs") or []
    if not legs:
        return None
    for leg in legs:
        if not isinstance(leg, Mapping):
            return None
        action = _action(leg.get("action"))
        quote = _quote_triplet(leg, prefix="")
        if action is None or quote is None:
            return None
        quantity = _integer(leg.get("quantity"))
        total += _signed_value(action, quote[2], quantity)
    return total


def _max_strike_width(legs: Sequence[Mapping[str, Any]]) -> float | None:
    rights: dict[str, list[float]] = {"call": [], "put": []}
    for leg in legs:
        right = str(leg.get("option_right") or leg.get("right") or "").strip().lower()
        strike = _number(leg.get("strike"))
        if right in rights and strike is not None:
            rights[right].append(strike)
    widths = [max(values) - min(values) for values in rights.values() if len(values) >= 2]
    return max(widths) if widths else None


def _round_trip_fees_dollars(
    legs: Sequence[Mapping[str, Any]],
    policy: HistoricalFillPolicy,
) -> float:
    if policy.per_contract_leg_side_fee_dollars <= 0 and policy.minimum_per_leg_order_dollars <= 0:
        return 0.0
    total = 0.0
    for leg in legs:
        quantity = _integer(leg.get("quantity"))
        per_side = max(
            policy.minimum_per_leg_order_dollars,
            policy.per_contract_leg_side_fee_dollars * quantity,
        )
        total += 2.0 * per_side
    return total


def _bounded_net_pnl_dollars(
    *,
    strategy: str,
    price_kind: str,
    executable_entry_price: float,
    defined_risk_width: float | None,
    entry_max_loss_dollars: float,
    round_trip_fees_dollars: float,
    raw_net_pnl_dollars: float,
) -> tuple[float, dict[str, Any]]:
    minimum = -entry_max_loss_dollars - round_trip_fees_dollars
    maximum: float | None = None

    if price_kind == "net_credit":
        maximum = executable_entry_price * CONTRACT_MULTIPLIER - round_trip_fees_dollars
    elif (
        price_kind == "net_debit"
        and defined_risk_width is not None
        and defined_risk_width > executable_entry_price
        and strategy in {"bull_call_debit_spread", "bear_put_debit_spread"}
    ):
        maximum = (
            (defined_risk_width - executable_entry_price) * CONTRACT_MULTIPLIER
            - round_trip_fees_dollars
        )

    bounded = max(raw_net_pnl_dollars, minimum)
    if maximum is not None:
        bounded = min(bounded, maximum)

    return bounded, {
        "minimum_theoretical_net_pnl_per_contract_dollars": minimum,
        "maximum_theoretical_net_pnl_per_contract_dollars": maximum,
        "raw_net_pnl_per_contract_dollars": raw_net_pnl_dollars,
        "net_pnl_was_theoretically_bounded": abs(bounded - raw_net_pnl_dollars) > 1e-9,
    }


def evaluate_historical_executable_outcome(
    *,
    row: Mapping[str, Any],
    exit_legs: Sequence[Mapping[str, Any]],
    policy: HistoricalFillPolicy,
) -> dict[str, Any]:
    """Evaluate one exact structure under one fill policy.

    Returns a compact policy result. The caller owns row identifiers and
    temporal fields. All monetary outputs are per one strategy unit/contract.
    """

    policy.validate()
    selected_legs = [leg for leg in row.get("selected_legs") or [] if isinstance(leg, Mapping)]
    exit_leg_rows = [leg for leg in exit_legs if isinstance(leg, Mapping)]

    if not selected_legs or len(selected_legs) != len(exit_leg_rows):
        return {
            "policy_id": policy.policy_id,
            "data_state": "partial_leg_alignment_missing",
            "outcome_state": "partial_leg_alignment_missing",
        }

    entry_midpoint = _entry_midpoint_debit(row)
    if entry_midpoint is None or abs(entry_midpoint) <= 1e-12:
        return {
            "policy_id": policy.policy_id,
            "data_state": "partial_entry_midpoint_missing",
            "outcome_state": "partial_entry_midpoint_missing",
        }

    entry_exec = 0.0
    exit_mid_value = 0.0
    exit_exec_value = 0.0
    entry_concession_points = 0.0
    exit_concession_points = 0.0
    relative_spreads: list[float] = []
    fill_observations: list[dict[str, Any]] = []

    for index, (entry_leg, exit_leg) in enumerate(zip(selected_legs, exit_leg_rows), start=1):
        action = _action(entry_leg.get("action"))
        entry_quote = _quote_triplet(entry_leg, prefix="")
        exit_quote = _quote_triplet(exit_leg, prefix="exit_")
        if action is None or entry_quote is None or exit_quote is None:
            return {
                "policy_id": policy.policy_id,
                "data_state": "partial_bid_ask_quote_missing",
                "outcome_state": "partial_bid_ask_quote_missing",
                "failed_leg_index": index,
            }

        quantity = _integer(entry_leg.get("quantity"))
        close_action = _reverse_action(action)
        entry_bid, entry_ask, entry_mid = entry_quote
        exit_bid, exit_ask, exit_mid = exit_quote
        entry_fill = _adverse_fill_price(
            action=action,
            bid=entry_bid,
            ask=entry_ask,
            mid=entry_mid,
            adverse_half_spread_fraction=policy.entry_adverse_half_spread_fraction,
        )
        exit_fill = _adverse_fill_price(
            action=close_action,
            bid=exit_bid,
            ask=exit_ask,
            mid=exit_mid,
            adverse_half_spread_fraction=policy.exit_adverse_half_spread_fraction,
        )

        entry_mid_signed = _signed_value(action, entry_mid, quantity)
        entry_exec_signed = _signed_value(action, entry_fill, quantity)
        exit_mid_signed = _signed_value(close_action, exit_mid, quantity) * -1.0
        exit_exec_signed = _signed_value(close_action, exit_fill, quantity) * -1.0

        # Closing value follows the historical contract: long assets are
        # positive value; short liabilities are negative value.
        entry_exec += entry_exec_signed
        exit_mid_value += exit_mid_signed
        exit_exec_value += exit_exec_signed
        entry_concession_points += entry_exec_signed - entry_mid_signed
        exit_concession_points += exit_mid_signed - exit_exec_signed

        for bid, ask, mid in (entry_quote, exit_quote):
            spread = _relative_spread(bid, ask, mid)
            if spread is not None:
                relative_spreads.append(spread)

        fill_observations.append(
            {
                "leg_index": index,
                "option_symbol": entry_leg.get("option_symbol"),
                "action": action,
                "close_action": close_action,
                "quantity": quantity,
                "entry_mid_price": entry_mid,
                "entry_fill_price": entry_fill,
                "exit_mid_price": exit_mid,
                "exit_fill_price": exit_fill,
            }
        )

    if (
        policy.entry_adverse_half_spread_fraction == 0.0
        and policy.exit_adverse_half_spread_fraction == 0.0
        and policy.per_contract_leg_side_fee_dollars == 0.0
        and policy.minimum_per_leg_order_dollars == 0.0
    ):
        # Preserve the retained midpoint row contract exactly when the source
        # row carries a precomputed net debit/credit.
        entry_exec = entry_midpoint
        entry_concession_points = 0.0

    maximum_relative_spread = max(relative_spreads) if relative_spreads else None
    if (
        policy.maximum_relative_spread is not None
        and maximum_relative_spread is not None
        and maximum_relative_spread > policy.maximum_relative_spread + 1e-12
    ):
        return {
            "policy_id": policy.policy_id,
            "data_state": "rejected_execution_spread_threshold",
            "outcome_state": "rejected_execution_spread_threshold",
            "maximum_relative_spread": maximum_relative_spread,
            "maximum_allowed_relative_spread": policy.maximum_relative_spread,
        }

    midpoint_kind = "net_debit" if entry_midpoint > 0 else "net_credit"
    if midpoint_kind == "net_debit" and entry_exec <= 1e-12:
        return {
            "policy_id": policy.policy_id,
            "data_state": "partial_execution_price_kind_flip",
            "outcome_state": "partial_execution_price_kind_flip",
            "entry_net_mid_debit": entry_midpoint,
            "entry_net_executable_debit": entry_exec,
        }
    if midpoint_kind == "net_credit" and entry_exec >= -1e-12:
        return {
            "policy_id": policy.policy_id,
            "data_state": "partial_execution_price_kind_flip",
            "outcome_state": "partial_execution_price_kind_flip",
            "entry_net_mid_debit": entry_midpoint,
            "entry_net_executable_debit": entry_exec,
        }

    executable_price = abs(entry_exec)
    defined_risk_width = _max_strike_width(selected_legs)
    max_loss_dollars, max_loss_basis = entry_max_loss_per_contract(
        price_kind=midpoint_kind,
        initial_limit_price=executable_price,
        defined_risk_width=defined_risk_width,
    )
    if max_loss_dollars is None or max_loss_dollars <= 0:
        return {
            "policy_id": policy.policy_id,
            "data_state": "partial_executable_risk_capital_missing",
            "outcome_state": "partial_executable_risk_capital_missing",
            "entry_max_loss_basis": max_loss_basis,
            "entry_net_executable_debit": entry_exec,
            "defined_risk_width": defined_risk_width,
        }

    round_trip_fees = _round_trip_fees_dollars(selected_legs, policy)
    gross_mid_pnl_points = exit_mid_value - entry_midpoint
    execution_pnl_before_fees_points = exit_exec_value - entry_exec
    raw_net_pnl_dollars = (
        execution_pnl_before_fees_points * CONTRACT_MULTIPLIER
        - round_trip_fees
    )
    bounded_net_pnl_dollars, bound_diagnostics = _bounded_net_pnl_dollars(
        strategy=str(row.get("strategy") or "").strip().lower(),
        price_kind=midpoint_kind,
        executable_entry_price=executable_price,
        defined_risk_width=defined_risk_width,
        entry_max_loss_dollars=max_loss_dollars,
        round_trip_fees_dollars=round_trip_fees,
        raw_net_pnl_dollars=raw_net_pnl_dollars,
    )
    executable_risk_capital_dollars = max_loss_dollars + round_trip_fees
    net_return = bounded_net_pnl_dollars / executable_risk_capital_dollars
    gross_mid_risk_dollars, _ = entry_max_loss_per_contract(
        price_kind=midpoint_kind,
        initial_limit_price=abs(entry_midpoint),
        defined_risk_width=defined_risk_width,
    )
    gross_mid_return = (
        gross_mid_pnl_points * CONTRACT_MULTIPLIER / gross_mid_risk_dollars
        if gross_mid_risk_dollars not in (None, 0)
        else None
    )

    return {
        "policy_id": policy.policy_id,
        "schema_version": SCHEMA_VERSION,
        "data_state": "complete",
        "outcome_state": "complete",
        "price_kind": midpoint_kind,
        "defined_risk_width": defined_risk_width,
        "entry_net_mid_debit": entry_midpoint,
        "entry_net_executable_debit": entry_exec,
        "exit_strategy_mid_value": exit_mid_value,
        "exit_strategy_executable_value": exit_exec_value,
        "gross_midpoint_pnl_per_contract_dollars": gross_mid_pnl_points * CONTRACT_MULTIPLIER,
        "gross_midpoint_adjusted_return": gross_mid_return,
        "execution_pnl_before_fees_per_contract_dollars": execution_pnl_before_fees_points * CONTRACT_MULTIPLIER,
        "entry_fill_concession_per_contract_dollars": entry_concession_points * CONTRACT_MULTIPLIER,
        "exit_fill_concession_per_contract_dollars": exit_concession_points * CONTRACT_MULTIPLIER,
        "round_trip_fees_per_contract_dollars": round_trip_fees,
        "net_pnl_per_contract_dollars": bounded_net_pnl_dollars,
        "net_pnl_per_contract_points": bounded_net_pnl_dollars / CONTRACT_MULTIPLIER,
        "entry_max_loss_per_contract_dollars": max_loss_dollars,
        "entry_max_loss_basis": max_loss_basis,
        "executable_risk_capital_per_contract_dollars": executable_risk_capital_dollars,
        "net_executable_adjusted_return": net_return,
        "maximum_relative_spread": maximum_relative_spread,
        "fill_observations": fill_observations,
        **bound_diagnostics,
    }


def evaluate_policy_set(
    *,
    row: Mapping[str, Any],
    exit_legs: Sequence[Mapping[str, Any]],
    policies: Sequence[HistoricalFillPolicy] | None = None,
) -> dict[str, dict[str, Any]]:
    selected = tuple(policies or default_historical_fill_policies())
    policy_ids = [policy.policy_id for policy in selected]
    if len(policy_ids) != len(set(policy_ids)):
        raise ValueError("Historical fill policy IDs must be unique")
    return {
        policy.policy_id: evaluate_historical_executable_outcome(
            row=row,
            exit_legs=exit_legs,
            policy=policy,
        )
        for policy in selected
    }
