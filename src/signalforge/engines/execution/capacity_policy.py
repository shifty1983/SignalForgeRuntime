"""Shared execution-capacity policy helpers.

This module is a helper owned by the execution core.  It does not own a new
workflow stage.  Both current execution translation and execution-aware
historical sizing call these functions so blocker classification, entry-risk
sizing, and recovered-trade capacity limits remain identical.
"""

from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence


CONTRACT_MULTIPLIER = 100.0

_DEFINED_RISK_NORMALIZATION_FLOOR_V1 = True
MINIMUM_NORMALIZABLE_DEFINED_RISK_MAX_LOSS_PER_CONTRACT_DOLLARS = 1.0

RECOVERABLE_EXECUTION_BLOCKER_PATTERN = re.compile(
    r"^leg_\d+_(?:volume_below_minimum|open_interest_below_minimum|spread_above_limit)$"
)

STRICT_BINARY_EXECUTION_CAPACITY_POLICY: dict[str, Any] = {
    "policy_name": "strict_binary",
    "allow_recoverable_execution_blockers": False,
    "capacity_scope": "none",
    "max_contracts": None,
    "minimum_leg_volume_fraction": None,
    "minimum_leg_open_interest_fraction": None,
    "entry_price_basis": "configured_initial_limit",
}

HYBRID_BALANCED_EXECUTION_CAPACITY_POLICY: dict[str, Any] = {
    "policy_name": "hybrid_balanced",
    "allow_recoverable_execution_blockers": True,
    "capacity_scope": "recoverable_blocked_trades_only",
    "max_contracts": 50,
    "minimum_leg_volume_fraction": 0.50,
    "minimum_leg_open_interest_fraction": 0.25,
    "entry_price_basis": "configured_initial_limit",
}

NAMED_EXECUTION_CAPACITY_POLICIES: dict[str, dict[str, Any]] = {
    "strict_binary": STRICT_BINARY_EXECUTION_CAPACITY_POLICY,
    "hybrid_balanced": HYBRID_BALANCED_EXECUTION_CAPACITY_POLICY,
}


def _as_float(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _as_int(value: Any) -> int | None:
    parsed = _as_float(value)
    if parsed is None or not float(parsed).is_integer():
        return None
    return int(parsed)


def normalize_execution_capacity_policy(
    policy: str | Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Return a validated policy contract.

    ``None`` intentionally preserves strict binary behavior while using the
    configured initial limit for entry-risk sizing.
    """

    if policy is None:
        raw: dict[str, Any] = dict(STRICT_BINARY_EXECUTION_CAPACITY_POLICY)
    elif isinstance(policy, str):
        name = policy.strip().lower()
        if name not in NAMED_EXECUTION_CAPACITY_POLICIES:
            raise ValueError(f"Unsupported execution capacity policy: {policy!r}")
        raw = dict(NAMED_EXECUTION_CAPACITY_POLICIES[name])
    elif isinstance(policy, Mapping):
        name = str(policy.get("policy_name") or policy.get("name") or "").strip().lower()
        if name:
            if name not in NAMED_EXECUTION_CAPACITY_POLICIES:
                raise ValueError(f"Unsupported execution capacity policy: {name!r}")
            raw = dict(NAMED_EXECUTION_CAPACITY_POLICIES[name])
        else:
            raw = dict(STRICT_BINARY_EXECUTION_CAPACITY_POLICY)
        raw.update(dict(policy))
        raw["policy_name"] = name or str(raw.get("policy_name") or "strict_binary")
    else:
        raise TypeError("execution capacity policy must be a string, mapping, or None")

    allow_recovery = bool(raw.get("allow_recoverable_execution_blockers"))
    scope = str(raw.get("capacity_scope") or "none").strip().lower()
    max_contracts = _as_int(raw.get("max_contracts"))
    volume_fraction = _as_float(raw.get("minimum_leg_volume_fraction"))
    oi_fraction = _as_float(raw.get("minimum_leg_open_interest_fraction"))

    if max_contracts is not None and max_contracts < 1:
        raise ValueError("max_contracts must be at least one when supplied")
    for field_name, value in (
        ("minimum_leg_volume_fraction", volume_fraction),
        ("minimum_leg_open_interest_fraction", oi_fraction),
    ):
        if value is not None and not 0 < value <= 1:
            raise ValueError(f"{field_name} must be in (0, 1]")

    if allow_recovery:
        if scope != "recoverable_blocked_trades_only":
            raise ValueError(
                "recoverable execution policies must use "
                "capacity_scope='recoverable_blocked_trades_only'"
            )
        if max_contracts is None or volume_fraction is None or oi_fraction is None:
            raise ValueError(
                "recoverable execution policies require max_contracts, "
                "minimum_leg_volume_fraction, and "
                "minimum_leg_open_interest_fraction"
            )
    else:
        scope = "none"

    return {
        "policy_name": str(raw.get("policy_name") or "strict_binary").strip().lower(),
        "allow_recoverable_execution_blockers": allow_recovery,
        "capacity_scope": scope,
        "max_contracts": max_contracts,
        "minimum_leg_volume_fraction": volume_fraction,
        "minimum_leg_open_interest_fraction": oi_fraction,
        "entry_price_basis": "configured_initial_limit",
    }


def is_recoverable_execution_blocker(reason: str) -> bool:
    return bool(RECOVERABLE_EXECUTION_BLOCKER_PATTERN.fullmatch(str(reason)))


def classify_execution_blockers(
    blockers: Sequence[str],
) -> dict[str, list[str]]:
    observed = sorted(set(str(reason) for reason in blockers if reason))
    recoverable = [reason for reason in observed if is_recoverable_execution_blocker(reason)]
    hard = [reason for reason in observed if not is_recoverable_execution_blocker(reason)]
    return {
        "observed_execution_blockers": observed,
        "recoverable_execution_blockers": recoverable,
        "hard_execution_blockers": hard,
    }


def minimum_leg_liquidity(
    legs: Sequence[Mapping[str, Any]],
) -> tuple[int | None, int | None]:
    if not legs:
        return None, None

    volumes: list[int] = []
    open_interests: list[int] = []
    for leg in legs:
        volume = _as_int(leg.get("volume"))
        open_interest = _as_int(leg.get("open_interest"))
        if volume is None or open_interest is None:
            return None, None
        volumes.append(volume)
        open_interests.append(open_interest)

    return min(volumes), min(open_interests)


def apply_execution_capacity_policy(
    *,
    base_contract_quantity: int | None,
    legs: Sequence[Mapping[str, Any]],
    blockers: Sequence[str],
    policy: str | Mapping[str, Any] | None,
) -> dict[str, Any]:
    normalized = normalize_execution_capacity_policy(policy)
    classified = classify_execution_blockers(blockers)
    observed = classified["observed_execution_blockers"]
    recoverable = classified["recoverable_execution_blockers"]
    hard = classified["hard_execution_blockers"]

    quantity = int(base_contract_quantity or 0)
    minimum_volume, minimum_oi = minimum_leg_liquidity(legs)
    capacity_caps: list[dict[str, Any]] = [
        {"source": "risk_based_quantity", "quantity": quantity}
    ]
    limiting_sources: list[str] = []

    if hard:
        policy_state = "rejected_hard_execution_blocker"
        effective_blockers = list(observed)
        final_quantity = 0
    elif recoverable and not normalized["allow_recoverable_execution_blockers"]:
        policy_state = "rejected_recoverable_blocker_under_strict_policy"
        effective_blockers = list(observed)
        final_quantity = 0
    elif recoverable:
        policy_state = "recovered_with_capacity_limit"
        effective_blockers = []
        caps: list[tuple[str, int]] = [("risk_based_quantity", quantity)]

        max_contracts = int(normalized["max_contracts"])
        caps.append(("max_contracts", max_contracts))

        if minimum_volume is None or minimum_volume <= 0:
            effective_blockers.append("execution_capacity_missing_minimum_leg_volume")
        else:
            caps.append(
                (
                    "minimum_leg_volume_fraction",
                    max(
                        math.floor(
                            minimum_volume
                            * float(normalized["minimum_leg_volume_fraction"])
                        ),
                        0,
                    ),
                )
            )

        if minimum_oi is None or minimum_oi <= 0:
            effective_blockers.append(
                "execution_capacity_missing_minimum_leg_open_interest"
            )
        else:
            caps.append(
                (
                    "minimum_leg_open_interest_fraction",
                    max(
                        math.floor(
                            minimum_oi
                            * float(
                                normalized[
                                    "minimum_leg_open_interest_fraction"
                                ]
                            )
                        ),
                        0,
                    ),
                )
            )

        capacity_caps = [
            {"source": source, "quantity": value}
            for source, value in caps
        ]

        if effective_blockers:
            final_quantity = 0
            policy_state = "recovery_rejected_missing_capacity_data"
        else:
            final_quantity = min(value for _, value in caps)
            limiting_sources = sorted(
                source for source, value in caps if value == final_quantity
            )
            if final_quantity < 1:
                effective_blockers.append("execution_capacity_below_one_contract")
                final_quantity = 0
                policy_state = "recovery_rejected_below_one_contract"
    else:
        policy_state = "clean_trade_normal_risk_size"
        effective_blockers = []
        final_quantity = quantity
        limiting_sources = ["risk_based_quantity"]

    return {
        "policy": normalized,
        **classified,
        "effective_translation_blockers": sorted(set(effective_blockers)),
        "execution_policy_state": policy_state,
        "recovery_applied": policy_state == "recovered_with_capacity_limit",
        "base_contract_quantity": quantity,
        "final_contract_quantity": final_quantity,
        "minimum_leg_volume": minimum_volume,
        "minimum_leg_open_interest": minimum_oi,
        "capacity_caps": capacity_caps,
        "limiting_capacity_sources": limiting_sources,
    }


def entry_max_loss_per_contract(
    *,
    price_kind: str | None,
    initial_limit_price: float | None,
    defined_risk_width: float | None,
) -> tuple[float | None, str]:
    price = _as_float(initial_limit_price)
    width = _as_float(defined_risk_width)
    normalized_kind = str(price_kind or "").strip().lower()

    if price is None or price <= 0:
        return None, "missing_or_invalid_initial_limit_price"

    if normalized_kind == "net_debit":
        return price * CONTRACT_MULTIPLIER, "configured_initial_limit_debit_paid"

    if normalized_kind == "net_credit":
        if width is None or width <= 0:
            return None, "missing_defined_risk_width"

        max_loss = (width - price) * CONTRACT_MULTIPLIER

        if (
            max_loss
            < MINIMUM_NORMALIZABLE_DEFINED_RISK_MAX_LOSS_PER_CONTRACT_DOLLARS
            - 1e-9
        ):
            return (
                None,
                "defined_risk_max_loss_below_normalization_floor",
            )

        return max_loss, "configured_initial_limit_defined_risk_less_credit"

    return None, "unsupported_entry_price_kind"


def entry_concession_per_contract(
    *,
    price_kind: str,
    midpoint_price: float,
    fill_price: float,
) -> float:
    if price_kind == "net_debit":
        return max(fill_price - midpoint_price, 0.0) * CONTRACT_MULTIPLIER
    if price_kind == "net_credit":
        return max(midpoint_price - fill_price, 0.0) * CONTRACT_MULTIPLIER
    raise ValueError(f"Unsupported price kind: {price_kind}")


def execution_adjusted_pnl_per_contract(
    *,
    strategy: str,
    realized_return: float,
    midpoint_max_loss_per_contract: float,
    price_kind: str,
    midpoint_price: float,
    fill_price: float,
    defined_risk_width: float | None,
    entry_max_loss_per_contract_dollars: float,
) -> tuple[float, dict[str, Any]]:
    midpoint_pnl = realized_return * midpoint_max_loss_per_contract
    concession = entry_concession_per_contract(
        price_kind=price_kind,
        midpoint_price=midpoint_price,
        fill_price=fill_price,
    )
    raw_pnl = midpoint_pnl - concession

    minimum = -entry_max_loss_per_contract_dollars
    maximum: float | None = None

    if price_kind == "net_credit":
        maximum = fill_price * CONTRACT_MULTIPLIER
    elif (
        price_kind == "net_debit"
        and defined_risk_width is not None
        and defined_risk_width > fill_price
        and strategy in {"bull_call_debit_spread", "bear_put_debit_spread"}
    ):
        maximum = (defined_risk_width - fill_price) * CONTRACT_MULTIPLIER

    bounded = max(raw_pnl, minimum)
    if maximum is not None:
        bounded = min(bounded, maximum)

    return bounded, {
        "midpoint_pnl_per_contract_dollars": midpoint_pnl,
        "entry_concession_per_contract_dollars": concession,
        "raw_execution_adjusted_pnl_per_contract_dollars": raw_pnl,
        "minimum_theoretical_pnl_per_contract_dollars": minimum,
        "maximum_theoretical_pnl_per_contract_dollars": maximum,
        "pnl_was_bounded": abs(bounded - raw_pnl) > 1e-9,
    }
