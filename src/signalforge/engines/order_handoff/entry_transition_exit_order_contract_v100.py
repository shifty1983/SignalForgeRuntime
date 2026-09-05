from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Iterable, Mapping, Sequence

MODEL_ID = "signalforge_entry_transition_exit_order_contract_v100"
MODEL_VERSION = "1.0.0"

SUPPORTED_ACTIONS = (
    "ENTRY",
    "HOLD",
    "CLOSE",
    "REDUCE",
    "ROLL",
    "DEFEND",
    "RESTRUCTURE",
    "REPLACE",
)

LONG_VALUES = {
    "LONG", "BUY", "B", "BTO", "BUY_TO_OPEN", "BUYTOOPEN",
}
SHORT_VALUES = {
    "SHORT", "SELL", "S", "STO", "SELL_TO_OPEN", "SELLTOOPEN",
}


def normalize_side(value: Any) -> str:
    text = str(value or "").strip().upper().replace("-", "_").replace(" ", "_")
    if text in LONG_VALUES:
        return "LONG"
    if text in SHORT_VALUES:
        return "SHORT"
    raise ValueError(f"unsupported_leg_side:{value}")


def positive_quantity(value: Any, field: str = "quantity") -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_missing")
    try:
        x = float(value)
    except Exception as exc:
        raise ValueError(f"{field}_invalid") from exc
    if not math.isfinite(x) or x <= 0:
        raise ValueError(f"{field}_must_be_positive_finite")
    return x


def entry_position_intent(side: str) -> tuple[str, str]:
    side = normalize_side(side)
    if side == "LONG":
        return "buy", "buy_to_open"
    return "sell", "sell_to_open"


def close_position_intent(side: str) -> tuple[str, str]:
    side = normalize_side(side)
    if side == "LONG":
        return "sell", "sell_to_close"
    return "buy", "buy_to_close"


def action_leg_intent(action: str, incumbent_side: str | None, target_side: str | None):
    action = str(action or "").strip().upper()
    if action not in SUPPORTED_ACTIONS:
        raise ValueError(f"unsupported_action:{action}")

    if action == "HOLD":
        return None

    if action == "ENTRY":
        if target_side is None:
            raise ValueError("ENTRY_requires_target_side")
        return entry_position_intent(target_side)

    if action in ("CLOSE", "REDUCE"):
        if incumbent_side is None:
            raise ValueError(f"{action}_requires_incumbent_side")
        return close_position_intent(incumbent_side)

    # ROLL / DEFEND / RESTRUCTURE / REPLACE are transition actions.
    # They are represented as explicit close-leg and open-leg components,
    # each with its own position_intent. Whether they can be combined into
    # one broker-native MLeg request is validated by the broker adapter.
    raise ValueError(
        f"{action}_requires_explicit_transition_components"
    )


def deterministic_intent_id(
    *,
    allocation_id: str,
    candidate_key: str,
    horizon: int,
    action: str,
) -> str:
    material = (
        f"{allocation_id}|{candidate_key}|{int(horizon)}|{action}"
    ).encode("utf-8")
    return "intent_" + hashlib.sha256(material).hexdigest()[:24]


def validate_entry_plan(plan: Mapping[str, Any]) -> None:
    if plan.get("action") != "ENTRY":
        raise ValueError("entry_plan_action_must_be_ENTRY")
    if int(plan.get("structure_quantity", 0)) != 1:
        raise ValueError("current_base_quantity_entry_must_equal_one")

    legs = plan.get("legs")
    if not isinstance(legs, list) or not legs:
        raise ValueError("entry_plan_legs_required")
    if len(legs) > 4:
        raise ValueError("entry_plan_exceeds_four_legs")

    broker_symbols = set()
    for leg in legs:
        symbol = str(leg.get("broker_symbol") or "").strip().upper()
        if not symbol:
            raise ValueError("broker_symbol_required")
        if symbol in broker_symbols:
            raise ValueError(f"duplicate_broker_symbol:{symbol}")
        broker_symbols.add(symbol)

        if leg.get("side") not in ("buy", "sell"):
            raise ValueError(f"invalid_order_side:{leg.get('side')}")
        if leg.get("position_intent") not in (
            "buy_to_open",
            "sell_to_open",
        ):
            raise ValueError(
                f"invalid_entry_position_intent:{leg.get('position_intent')}"
            )
        positive_quantity(leg.get("ratio_qty"), "ratio_qty")


def plan_dict(
    *,
    allocation_id: str,
    candidate_key: str,
    symbol: str,
    horizon: int,
    structure_quantity: int,
    strategy_operator: str | None,
    legs: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if int(structure_quantity) != 1:
        raise ValueError("current_allocation_structure_quantity_must_equal_one")

    normalized_legs = []
    for leg in legs:
        side, intent = entry_position_intent(leg["structure_side"])
        normalized_legs.append(
            {
                "internal_contract_id": leg["internal_contract_id"],
                "broker_symbol": leg["broker_symbol"],
                "structure_side": normalize_side(leg["structure_side"]),
                "ratio_qty": positive_quantity(
                    leg["ratio_qty"],
                    "ratio_qty",
                ),
                "side": side,
                "position_intent": intent,
            }
        )

    plan = {
        "order_intent_id": deterministic_intent_id(
            allocation_id=allocation_id,
            candidate_key=candidate_key,
            horizon=horizon,
            action="ENTRY",
        ),
        "allocation_id": allocation_id,
        "action": "ENTRY",
        "symbol": str(symbol).upper(),
        "candidate_key": candidate_key,
        "forecast_horizon": int(horizon),
        "strategy_operator": strategy_operator,
        "structure_quantity": 1,
        "legs": normalized_legs,
        "hold_has_no_order": True,
        "price_refresh_required_at_emission": True,
        "order_emission_authorized": False,
    }
    validate_entry_plan(plan)
    return plan
