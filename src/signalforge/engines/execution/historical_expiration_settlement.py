"""Pure expiration-date payoff proxy for same-expiration option structures.

This engine values exact selected legs at intrinsic value using an externally
supplied underlying close proxy. It does not discover files, decide whether a
strategy should be held to expiration, or claim the proxy is an official OCC
settlement value. The adapter owns those audit classifications.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

from signalforge.engines.execution.capacity_policy import (
    CONTRACT_MULTIPLIER,
    entry_max_loss_per_contract,
)

SCHEMA_VERSION = "signalforge_historical_expiration_settlement_proxy.v1"
PLANNING_SETTLEMENT_PROXY_ID = "planning_entry_fill_expiration_close_proxy_v1"
BUY = "buy"
SELL = "sell"


@dataclass(frozen=True)
class ExpirationSettlementProxyPolicy:
    policy_id: str = PLANNING_SETTLEMENT_PROXY_ID
    entry_adverse_half_spread_fraction: float = 0.25
    per_contract_leg_entry_fee_dollars: float = 0.75
    minimum_per_leg_entry_order_dollars: float = 1.0
    per_itm_leg_settlement_fee_dollars: float = 0.0

    def validate(self) -> None:
        if not self.policy_id.strip():
            raise ValueError("policy_id is required")
        if not 0.0 <= self.entry_adverse_half_spread_fraction <= 1.0:
            raise ValueError("entry_adverse_half_spread_fraction must be in [0,1]")
        for name, value in (
            ("per_contract_leg_entry_fee_dollars", self.per_contract_leg_entry_fee_dollars),
            ("minimum_per_leg_entry_order_dollars", self.minimum_per_leg_entry_order_dollars),
            ("per_itm_leg_settlement_fee_dollars", self.per_itm_leg_settlement_fee_dollars),
        ):
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be nonnegative")

    def contract(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)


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
    return text if text in {BUY, SELL} else None


def _right(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if text in {"c", "call"} or text.endswith(".call"):
        return "call"
    if text in {"p", "put"} or text.endswith(".put"):
        return "put"
    return None


def intrinsic_value(*, right: Any, strike: Any, underlying_price: Any) -> float | None:
    normalized = _right(right)
    strike_value = _number(strike)
    spot = _number(underlying_price)
    if normalized is None or strike_value is None or spot is None or strike_value < 0 or spot < 0:
        return None
    if normalized == "call":
        return max(spot - strike_value, 0.0)
    return max(strike_value - spot, 0.0)


def _entry_quote(leg: Mapping[str, Any]) -> tuple[float, float, float] | None:
    bid = _number(leg.get("bid"))
    ask = _number(leg.get("ask"))
    mid = _number(leg.get("mid_price") if leg.get("mid_price") not in (None, "") else leg.get("mid"))
    if bid is None or ask is None or bid < 0 or ask < bid:
        return None
    if mid is None:
        mid = (bid + ask) / 2.0
    if mid < bid - 1e-9 or mid > ask + 1e-9:
        return None
    return bid, ask, mid


def _signed(action: str, value: float, quantity: int) -> float:
    return value * quantity if action == BUY else -value * quantity


def _max_strike_width(legs: Sequence[Mapping[str, Any]]) -> float | None:
    rights: dict[str, list[float]] = {"call": [], "put": []}
    for leg in legs:
        right = _right(leg.get("option_right") or leg.get("right"))
        strike = _number(leg.get("strike"))
        if right in rights and strike is not None:
            rights[right].append(strike)
    widths = [max(values) - min(values) for values in rights.values() if len(values) >= 2]
    return max(widths) if widths else None


def evaluate_expiration_close_proxy(
    *,
    row: Mapping[str, Any],
    underlying_close_proxy: Any,
    policy: ExpirationSettlementProxyPolicy | None = None,
) -> dict[str, Any]:
    selected_policy = policy or ExpirationSettlementProxyPolicy()
    selected_policy.validate()
    spot = _number(underlying_close_proxy)
    legs = [leg for leg in row.get("selected_legs") or [] if isinstance(leg, Mapping)]
    if spot is None or spot < 0:
        return {"data_state": "partial_underlying_close_proxy_missing", "outcome_state": "partial_underlying_close_proxy_missing"}
    if not legs:
        return {"data_state": "partial_selected_legs_missing", "outcome_state": "partial_selected_legs_missing"}

    entry_mid = 0.0
    entry_exec = 0.0
    settlement_value = 0.0
    entry_fees = 0.0
    settlement_fees = 0.0
    strike_distances: list[float] = []
    observations: list[dict[str, Any]] = []

    for index, leg in enumerate(legs, start=1):
        action = _action(leg.get("action"))
        quote = _entry_quote(leg)
        right = _right(leg.get("option_right") or leg.get("right"))
        strike = _number(leg.get("strike"))
        intrinsic = intrinsic_value(right=right, strike=strike, underlying_price=spot)
        if action is None or quote is None or right is None or strike is None or intrinsic is None:
            return {
                "data_state": "partial_entry_or_contract_fields_missing",
                "outcome_state": "partial_entry_or_contract_fields_missing",
                "failed_leg_index": index,
            }
        quantity = _integer(leg.get("quantity"))
        bid, ask, mid = quote
        fill = (
            mid + selected_policy.entry_adverse_half_spread_fraction * max(ask - mid, 0.0)
            if action == BUY
            else mid - selected_policy.entry_adverse_half_spread_fraction * max(mid - bid, 0.0)
        )
        entry_mid += _signed(action, mid, quantity)
        entry_exec += _signed(action, fill, quantity)
        settlement_value += _signed(action, intrinsic, quantity)
        entry_fees += max(
            selected_policy.minimum_per_leg_entry_order_dollars,
            selected_policy.per_contract_leg_entry_fee_dollars * quantity,
        )
        if intrinsic > 0:
            settlement_fees += selected_policy.per_itm_leg_settlement_fee_dollars * quantity
        strike_distances.append(abs(spot - strike))
        observations.append({
            "leg_index": index,
            "option_symbol": leg.get("option_symbol"),
            "action": action,
            "right": right,
            "strike": strike,
            "quantity": quantity,
            "entry_mid_price": mid,
            "entry_fill_price": fill,
            "expiration_intrinsic_value": intrinsic,
        })

    explicit_mid = _number(row.get("entry_net_mid_debit"))
    midpoint_basis = explicit_mid if explicit_mid is not None and abs(explicit_mid) > 1e-12 else entry_mid
    if abs(midpoint_basis) <= 1e-12:
        return {"data_state": "partial_entry_midpoint_missing", "outcome_state": "partial_entry_midpoint_missing"}
    price_kind = "net_debit" if midpoint_basis > 0 else "net_credit"
    if (price_kind == "net_debit" and entry_exec <= 1e-12) or (price_kind == "net_credit" and entry_exec >= -1e-12):
        return {
            "data_state": "partial_execution_price_kind_flip",
            "outcome_state": "partial_execution_price_kind_flip",
            "entry_net_mid_debit": midpoint_basis,
            "entry_net_executable_debit": entry_exec,
        }

    executable_price = abs(entry_exec)
    width = _max_strike_width(legs)
    max_loss, max_loss_basis = entry_max_loss_per_contract(
        price_kind=price_kind,
        initial_limit_price=executable_price,
        defined_risk_width=width,
    )
    if max_loss is None or max_loss <= 0:
        return {
            "data_state": "partial_executable_risk_capital_missing",
            "outcome_state": "partial_executable_risk_capital_missing",
            "entry_max_loss_basis": max_loss_basis,
            "entry_net_executable_debit": entry_exec,
            "defined_risk_width": width,
        }

    raw_net = (settlement_value - entry_exec) * CONTRACT_MULTIPLIER - entry_fees - settlement_fees
    minimum = -max_loss - entry_fees - settlement_fees
    maximum: float | None = None
    strategy = str(row.get("strategy") or "").strip().lower()
    if price_kind == "net_credit":
        maximum = executable_price * CONTRACT_MULTIPLIER - entry_fees - settlement_fees
    elif strategy in {"bull_call_debit_spread", "bear_put_debit_spread"} and width is not None and width > executable_price:
        maximum = (width - executable_price) * CONTRACT_MULTIPLIER - entry_fees - settlement_fees
    bounded = max(raw_net, minimum)
    if maximum is not None:
        bounded = min(bounded, maximum)
    risk_capital = max_loss + entry_fees + settlement_fees

    nearest_strike_distance = min(strike_distances) if strike_distances else None
    return {
        "policy_id": selected_policy.policy_id,
        "schema_version": SCHEMA_VERSION,
        "data_state": "complete",
        "outcome_state": "complete",
        "price_kind": price_kind,
        "underlying_close_proxy": spot,
        "entry_net_mid_debit": midpoint_basis,
        "entry_net_executable_debit": entry_exec,
        "expiration_intrinsic_strategy_value": settlement_value,
        "entry_fee_per_contract_dollars": entry_fees,
        "settlement_fee_per_contract_dollars": settlement_fees,
        "entry_max_loss_per_contract_dollars": max_loss,
        "entry_max_loss_basis": max_loss_basis,
        "executable_risk_capital_per_contract_dollars": risk_capital,
        "net_pnl_per_contract_dollars": bounded,
        "net_executable_adjusted_return": bounded / risk_capital,
        "raw_net_pnl_per_contract_dollars": raw_net,
        "net_pnl_was_theoretically_bounded": abs(raw_net - bounded) > 1e-9,
        "defined_risk_width": width,
        "nearest_strike_distance": nearest_strike_distance,
        "pin_risk_within_0_05": bool(nearest_strike_distance is not None and nearest_strike_distance <= 0.05 + 1e-12),
        "pin_risk_within_0_10": bool(nearest_strike_distance is not None and nearest_strike_distance <= 0.10 + 1e-12),
        "leg_observations": observations,
    }
