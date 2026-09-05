from __future__ import annotations

import math
import re
from typing import Any, Mapping

MODEL_ID = "signalforge_alpaca_option_order_payload_v100"
MODEL_VERSION = "1.0.0"

OCC_RE = re.compile(
    r"^(?P<root>[A-Z0-9.\-]{1,12})"
    r"(?P<date>\d{6})(?P<right>[CP])(?P<strike>\d{8})$"
)


def _finite(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_missing")
    try:
        x = float(value)
    except Exception as exc:
        raise ValueError(f"{field}_invalid") from exc
    if not math.isfinite(x):
        raise ValueError(f"{field}_nonfinite")
    return x


def occ_root(symbol: str) -> str:
    match = OCC_RE.match(str(symbol or "").strip().upper())
    if not match:
        raise ValueError(f"invalid_occ_symbol:{symbol}")
    return match.group("root")


def validate_entry_plan_for_alpaca(plan: Mapping[str, Any]) -> None:
    if plan.get("action") != "ENTRY":
        raise ValueError("current_alpaca_contract_only_materializes_ENTRY")
    if int(plan.get("structure_quantity", 0)) != 1:
        raise ValueError("alpaca_base_quantity_must_equal_one")

    legs = plan.get("legs")
    if not isinstance(legs, list) or not legs:
        raise ValueError("legs_required")
    if len(legs) > 4:
        raise ValueError("alpaca_mleg_supports_at_most_four_legs")

    roots = {occ_root(leg["broker_symbol"]) for leg in legs}
    if len(roots) != 1:
        raise ValueError(f"alpaca_mleg_underlying_mismatch:{sorted(roots)}")

    for leg in legs:
        if leg["side"] not in ("buy", "sell"):
            raise ValueError("alpaca_invalid_side")
        if leg["position_intent"] not in (
            "buy_to_open",
            "sell_to_open",
        ):
            raise ValueError("alpaca_invalid_entry_position_intent")
        ratio = _finite(leg["ratio_qty"], "ratio_qty")
        if ratio <= 0:
            raise ValueError("ratio_qty_must_be_positive")


def reference_marketable_price(
    plan: Mapping[str, Any],
    quote_by_internal_contract: Mapping[str, Mapping[str, Any]],
) -> float:
    legs = plan["legs"]

    # For MLeg, Alpaca uses signed net price:
    # positive = debit, negative = credit.
    if len(legs) > 1:
        debit = 0.0
        credit = 0.0
        for leg in legs:
            quote = quote_by_internal_contract[
                leg["internal_contract_id"]
            ]
            ratio = _finite(
                leg["ratio_qty"],
                "ratio_qty",
            )
            if leg["side"] == "buy":
                debit += ratio * _finite(
                    quote["ask"],
                    "ask",
                )
            else:
                credit += ratio * _finite(
                    quote["bid"],
                    "bid",
                )
        return debit - credit

    # Simple option orders use a conventional positive option premium.
    leg = legs[0]
    quote = quote_by_internal_contract[
        leg["internal_contract_id"]
    ]
    if leg["side"] == "buy":
        return _finite(quote["ask"], "ask")
    return _finite(quote["bid"], "bid")


def payload_template(
    plan: Mapping[str, Any],
) -> dict[str, Any]:
    validate_entry_plan_for_alpaca(plan)
    legs = plan["legs"]

    if len(legs) == 1:
        leg = legs[0]
        return {
            "order_class": "simple",
            "symbol": leg["broker_symbol"],
            "qty": "1",
            "side": leg["side"],
            "position_intent": leg["position_intent"],
            "type": "limit",
            "time_in_force": "day",
            "limit_price": None,
        }

    return {
        "order_class": "mleg",
        "qty": "1",
        "type": "limit",
        "time_in_force": "day",
        "limit_price": None,
        "legs": [
            {
                "symbol": leg["broker_symbol"],
                "ratio_qty": (
                    str(int(leg["ratio_qty"]))
                    if float(leg["ratio_qty"]).is_integer()
                    else str(leg["ratio_qty"])
                ),
                "side": leg["side"],
                "position_intent": leg["position_intent"],
            }
            for leg in legs
        ],
    }


def price_semantics(plan: Mapping[str, Any]) -> dict[str, Any]:
    if len(plan["legs"]) == 1:
        return {
            "limit_price_sign": "POSITIVE_OPTION_PREMIUM",
            "buy_reference": "ASK",
            "sell_reference": "BID",
        }
    return {
        "limit_price_sign": (
            "POSITIVE_DEBIT_NEGATIVE_CREDIT"
        ),
        "buy_leg_reference": "ASK",
        "sell_leg_reference": "BID",
        "net_reference": (
            "SUM(BUY_RATIO*ASK)-SUM(SELL_RATIO*BID)"
        ),
    }
