from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Mapping, Any

MODEL_ID = "signalforge_marketable_quoted_execution_cost_v100"
MODEL_VERSION = "1.0.0"
MODEL_ROLE = "DETERMINISTIC_CURRENT_QUOTE_EXECUTION_FRICTION_ONLY"

_TOL = 1e-12


@dataclass(frozen=True)
class LegQuotedExecutionCost:
    action: str
    quantity: float
    bid: float
    ask: float
    mid: float
    marketable_price: float
    per_unit_cost: float
    total_cost: float


def _finite(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_not_finite")
    try:
        x = float(value)
    except Exception as exc:
        raise ValueError(f"{field}_not_finite") from exc
    if not math.isfinite(x):
        raise ValueError(f"{field}_not_finite")
    return x


def normalize_action(value: Any) -> str:
    text = str(value or "").strip().upper().replace("-", "_").replace(" ", "_")
    if "BUY" in text or text in {"LONG", "BOT", "B"}:
        return "BUY"
    if "SELL" in text or text in {"SHORT", "SLD", "S"}:
        return "SELL"
    raise ValueError(f"unsupported_action:{value}")


def leg_marketable_quote_cost(
    *,
    action: Any,
    quantity: Any,
    bid: Any,
    ask: Any,
    mid: Any,
) -> LegQuotedExecutionCost:
    side = normalize_action(action)
    qty = _finite(quantity, "quantity")
    bid_v = _finite(bid, "bid")
    ask_v = _finite(ask, "ask")
    mid_v = _finite(mid, "mid")

    if qty <= 0:
        raise ValueError("quantity_not_positive")
    if bid_v < 0 or ask_v < 0 or mid_v < 0:
        raise ValueError("negative_quote_value")
    if ask_v + _TOL < bid_v:
        raise ValueError("crossed_quote")
    if mid_v < bid_v - _TOL or mid_v > ask_v + _TOL:
        raise ValueError("mid_outside_bid_ask")

    if side == "BUY":
        marketable = ask_v
        per_unit = ask_v - mid_v
    else:
        marketable = bid_v
        per_unit = mid_v - bid_v

    if per_unit < -_TOL:
        raise ValueError("negative_marketable_quote_cost")
    if abs(per_unit) <= _TOL:
        per_unit = 0.0

    return LegQuotedExecutionCost(
        action=side,
        quantity=qty,
        bid=bid_v,
        ask=ask_v,
        mid=mid_v,
        marketable_price=marketable,
        per_unit_cost=per_unit,
        total_cost=per_unit * qty,
    )


def structure_marketable_quote_cost(
    legs: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    detail = []
    total = 0.0
    for index, leg in enumerate(legs):
        result = leg_marketable_quote_cost(
            action=leg["action"],
            quantity=leg["quantity"],
            bid=leg["bid"],
            ask=leg["ask"],
            mid=leg["mid"],
        )
        total += result.total_cost
        detail.append(
            {
                "leg_index": index,
                "action": result.action,
                "quantity": result.quantity,
                "bid": result.bid,
                "ask": result.ask,
                "mid": result.mid,
                "marketable_price": result.marketable_price,
                "per_unit_cost": result.per_unit_cost,
                "total_cost": result.total_cost,
            }
        )

    return {
        "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "model_role": MODEL_ROLE,
        "leg_count": len(detail),
        "marketable_quote_cost": total,
        "leg_detail": detail,
        "fill_probability_modeled": False,
        "realized_slippage_modeled": False,
        "capacity_modeled": False,
        "partial_fill_modeled": False,
        "legging_risk_modeled": False,
    }


def shift_additive_pnl_metric(metric_value: Any, marketable_quote_cost: Any) -> float:
    value = _finite(metric_value, "metric_value")
    cost = _finite(marketable_quote_cost, "marketable_quote_cost")
    if cost < -_TOL:
        raise ValueError("marketable_quote_cost_negative")
    if abs(cost) <= _TOL:
        cost = 0.0
    return value - cost
