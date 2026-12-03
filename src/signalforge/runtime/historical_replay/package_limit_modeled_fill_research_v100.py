"""Isolated package-limit scenario math. No execution authority or calibrated fill model."""
from __future__ import annotations
from datetime import date
from typing import Any

FILL_RATES = (0.0, 0.25, 0.50, 0.75, 1.0)
SCENARIOS = {"MARKETABLE": 0.0, "MIDPOINT": 0.5, "INSIDE_25": 0.25, "INSIDE_50": 0.5, "INSIDE_75": 0.75}

def package_quote(legs: list[dict[str, Any]]) -> dict[str, float]:
    """Quote package as signed cash outflow: positive debit, negative credit."""
    if not legs:
        raise ValueError("legs required")
    bid = ask = mid = 0.0
    for leg in legs:
        side = str(leg["action"]).upper()
        if side not in ("BUY", "SELL"):
            raise ValueError("unsupported action")
        q, b, a = float(leg["quantity_contracts"]), float(leg["bid"]), float(leg["ask"])
        if q <= 0 or b < 0 or a < b:
            raise ValueError("invalid quantity or market")
        m = (a + b) / 2
        sign = 1 if side == "BUY" else -1
        bid += q * (b if sign > 0 else -a)
        ask += q * (a if sign > 0 else -b)
        mid += q * sign * m
    return {"bid": bid, "ask": ask, "midpoint": mid, "spread": ask-bid,
            "direction": "NET_DEBIT" if mid > 1e-12 else "NET_CREDIT" if mid < -1e-12 else "ZERO_NET"}

def scenario_limit(d_quote: dict[str, float], improvement: float) -> float:
    if not 0 <= improvement <= 1: raise ValueError("improvement must be [0,1]")
    return d_quote["ask"] + 2 * improvement * (d_quote["midpoint"] - d_quote["ask"])

def classify(d1: dict[str, float] | None, limit: float, expired: bool, inside_assumption: bool = True) -> str:
    if expired: return "EXPIRED_OR_LIFECYCLE_BLOCKED"
    if d1 is None: return "UNOBSERVABLE_OR_INVALID"
    if d1["ask"] <= limit + 1e-12: return "MODELED_MARKETABLE_AT_D1_SNAPSHOT"
    if d1["bid"] - 1e-12 <= limit <= d1["ask"] + 1e-12 and inside_assumption:
        return "MODELED_INSIDE_SPREAD_FILL_ASSUMED"
    return "MODELED_NO_FILL"

def expected_attempt_value(conditional_filled_value: float, assumed_fill_rate: float) -> float:
    if not 0 <= assumed_fill_rate <= 1: raise ValueError("fill rate must be [0,1]")
    return conditional_filled_value * assumed_fill_rate
