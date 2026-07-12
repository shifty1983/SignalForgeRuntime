"""Compile strategy execution-map rules into pre-chain contract requirements."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterator


POLICY_VERSION = "strategy_contract_requirements_v1"


class ContractRequirementError(ValueError):
    """Raised when an execution-map strategy cannot be compiled."""


def _iter_dicts(
    value: Any,
) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value

        for child in value.values():
            yield from _iter_dicts(child)

    elif isinstance(value, list):
        for child in value:
            yield from _iter_dicts(child)


def load_strategy_execution_rows(
    path: str | Path,
) -> dict[str, dict[str, Any]]:
    config_path = Path(path)

    payload = json.loads(
        config_path.read_text(
            encoding="utf-8-sig"
        )
    )

    rows: dict[str, dict[str, Any]] = {}

    for record in _iter_dicts(payload):
        strategy = record.get("strategy")
        entry = record.get("entry")

        if (
            not strategy
            or not isinstance(entry, dict)
        ):
            continue

        rows[str(strategy)] = record

    if not rows:
        raise ContractRequirementError(
            "No strategy execution rows were found."
        )

    return dict(sorted(rows.items()))


def _number(
    value: Any,
    *,
    field: str,
) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ContractRequirementError(
            f"{field} must be numeric."
        ) from error

    if not math.isfinite(number):
        raise ContractRequirementError(
            f"{field} must be finite."
        )

    return number


def _optional_number(
    mapping: dict[str, Any],
    field: str,
) -> float | None:
    if field not in mapping:
        return None

    value = mapping.get(field)

    if value is None:
        return None

    return _number(
        value,
        field=field,
    )


def _delta_range(
    entry: dict[str, Any],
    minimum_field: str,
    maximum_field: str,
) -> tuple[float, float]:
    minimum = _optional_number(
        entry,
        minimum_field,
    )

    maximum = _optional_number(
        entry,
        maximum_field,
    )

    if minimum is None or maximum is None:
        raise ContractRequirementError(
            "Missing delta range fields: "
            f"{minimum_field}/{maximum_field}"
        )

    if not (
        0 <= minimum <= maximum <= 1
    ):
        raise ContractRequirementError(
            "Invalid absolute-delta range for "
            f"{minimum_field}/{maximum_field}: "
            f"{minimum}/{maximum}"
        )

    return minimum, maximum


def _delta_ceiling(
    entry: dict[str, Any],
    maximum_field: str,
) -> float:
    maximum = _optional_number(
        entry,
        maximum_field,
    )

    if maximum is None:
        raise ContractRequirementError(
            f"Missing delta ceiling: {maximum_field}"
        )

    if not 0 <= maximum <= 1:
        raise ContractRequirementError(
            f"Invalid delta ceiling for {maximum_field}: "
            f"{maximum}"
        )

    return maximum


def _structure(
    entry: dict[str, Any],
) -> dict[str, float]:
    fields = (
        "dte_min",
        "dte_max",
        "spread_width_min",
        "spread_width_max",
        "wing_width_min",
        "wing_width_max",
    )

    return {
        field: _number(
            entry[field],
            field=field,
        )
        for field in fields
        if entry.get(field) is not None
    }


def _normalize_right_hint(
    right_hint: str | None,
) -> str | None:
    if right_hint is None:
        return None

    value = str(
        right_hint
    ).strip().lower()

    if value not in {
        "call",
        "put",
    }:
        raise ContractRequirementError(
            "right_hint must be call, put, or null."
        )

    return value


def _delta_requirement(
    *,
    role: str,
    right: str,
    action: str,
    minimum: float,
    maximum: float,
    source_fields: list[str],
    expiration_role: str | None = None,
    same_strike_group: str | None = None,
) -> dict[str, Any]:
    requirement: dict[str, Any] = {
        "role": role,
        "right": right,
        "action": action,
        "selector": "absolute_delta_range",
        "absolute_delta_min": minimum,
        "absolute_delta_max": maximum,
        "source_fields": source_fields,
    }

    if expiration_role is not None:
        requirement[
            "expiration_role"
        ] = expiration_role

    if same_strike_group is not None:
        requirement[
            "same_strike_group"
        ] = same_strike_group

    return requirement


def _delta_ceiling_requirement(
    *,
    role: str,
    right: str,
    action: str,
    maximum: float,
    source_field: str,
    parent_role: str | None = None,
) -> dict[str, Any]:
    requirement: dict[str, Any] = {
        "role": role,
        "right": right,
        "action": action,
        "selector": "absolute_delta_ceiling",
        "absolute_delta_max": maximum,
        "source_fields": [
            source_field
        ],
    }

    if parent_role is not None:
        requirement[
            "parent_role"
        ] = parent_role

    return requirement


def _atm_requirement(
    *,
    role: str,
    right: str,
    action: str,
) -> dict[str, Any]:
    return {
        "role": role,
        "right": right,
        "action": action,
        "selector": "nearest_atm",
        "ranking_field": (
            "absolute_moneyness_distance"
        ),
        "source_fields": [
            "strategy_structure"
        ],
    }


def _wing_requirement(
    *,
    role: str,
    right: str,
    action: str,
    parent_role: str,
    width_min: float,
    width_max: float,
) -> dict[str, Any]:
    return {
        "role": role,
        "right": right,
        "action": action,
        "selector": "strike_width_from_parent",
        "parent_role": parent_role,
        "width_min": width_min,
        "width_max": width_max,
        "source_fields": [
            "entry.wing_width_min",
            "entry.wing_width_max",
        ],
    }


def compile_strategy_contract_requirements(
    strategy_row: dict[str, Any],
    *,
    right_hint: str | None = None,
) -> dict[str, Any]:
    strategy = str(
        strategy_row.get("strategy")
        or ""
    ).strip()

    if not strategy:
        raise ContractRequirementError(
            "Strategy row has no strategy name."
        )

    entry = strategy_row.get("entry")

    if not isinstance(entry, dict):
        raise ContractRequirementError(
            f"{strategy} has no entry configuration."
        )

    normalized_hint = _normalize_right_hint(
        right_hint
    )

    requirements: list[
        dict[str, Any]
    ] = []

    right_resolution = "fixed_by_strategy"

    if strategy == "long_call":
        minimum, maximum = _delta_range(
            entry,
            "target_delta_min",
            "target_delta_max",
        )

        requirements.append(
            _delta_requirement(
                role="long_call",
                right="call",
                action="buy",
                minimum=minimum,
                maximum=maximum,
                source_fields=[
                    "entry.target_delta_min",
                    "entry.target_delta_max",
                ],
            )
        )

    elif strategy == "long_put":
        minimum, maximum = _delta_range(
            entry,
            "target_delta_min",
            "target_delta_max",
        )

        requirements.append(
            _delta_requirement(
                role="long_put",
                right="put",
                action="buy",
                minimum=minimum,
                maximum=maximum,
                source_fields=[
                    "entry.target_delta_min",
                    "entry.target_delta_max",
                ],
            )
        )

    elif strategy in {
        "bull_call_debit_spread",
        "bear_put_debit_spread",
    }:
        right = (
            "call"
            if strategy
            == "bull_call_debit_spread"
            else "put"
        )

        long_min, long_max = _delta_range(
            entry,
            "long_leg_delta_min",
            "long_leg_delta_max",
        )

        short_min, short_max = _delta_range(
            entry,
            "short_leg_delta_min",
            "short_leg_delta_max",
        )

        requirements.extend([
            _delta_requirement(
                role=f"long_{right}",
                right=right,
                action="buy",
                minimum=long_min,
                maximum=long_max,
                source_fields=[
                    "entry.long_leg_delta_min",
                    "entry.long_leg_delta_max",
                ],
            ),
            _delta_requirement(
                role=f"short_{right}",
                right=right,
                action="sell",
                minimum=short_min,
                maximum=short_max,
                source_fields=[
                    "entry.short_leg_delta_min",
                    "entry.short_leg_delta_max",
                ],
            ),
        ])

    elif strategy in {
        "put_credit_spread",
        "call_credit_spread",
    }:
        right = (
            "put"
            if strategy
            == "put_credit_spread"
            else "call"
        )

        short_min, short_max = _delta_range(
            entry,
            "short_leg_delta_min",
            "short_leg_delta_max",
        )

        long_max = _delta_ceiling(
            entry,
            "long_leg_delta_max",
        )

        requirements.extend([
            _delta_requirement(
                role=f"short_{right}",
                right=right,
                action="sell",
                minimum=short_min,
                maximum=short_max,
                source_fields=[
                    "entry.short_leg_delta_min",
                    "entry.short_leg_delta_max",
                ],
            ),
            _delta_ceiling_requirement(
                role=f"long_{right}_wing",
                right=right,
                action="buy",
                maximum=long_max,
                source_field=(
                    "entry.long_leg_delta_max"
                ),
                parent_role=f"short_{right}",
            ),
        ])

    elif strategy == "iron_condor":
        put_min, put_max = _delta_range(
            entry,
            "short_put_delta_min",
            "short_put_delta_max",
        )

        call_min, call_max = _delta_range(
            entry,
            "short_call_delta_min",
            "short_call_delta_max",
        )

        wing_min = _number(
            entry.get("wing_width_min"),
            field="wing_width_min",
        )

        wing_max = _number(
            entry.get("wing_width_max"),
            field="wing_width_max",
        )

        requirements.extend([
            _delta_requirement(
                role="short_put",
                right="put",
                action="sell",
                minimum=put_min,
                maximum=put_max,
                source_fields=[
                    "entry.short_put_delta_min",
                    "entry.short_put_delta_max",
                ],
            ),
            _delta_requirement(
                role="short_call",
                right="call",
                action="sell",
                minimum=call_min,
                maximum=call_max,
                source_fields=[
                    "entry.short_call_delta_min",
                    "entry.short_call_delta_max",
                ],
            ),
            _wing_requirement(
                role="long_put_wing",
                right="put",
                action="buy",
                parent_role="short_put",
                width_min=wing_min,
                width_max=wing_max,
            ),
            _wing_requirement(
                role="long_call_wing",
                right="call",
                action="buy",
                parent_role="short_call",
                width_min=wing_min,
                width_max=wing_max,
            ),
        ])

    elif strategy == "iron_butterfly":
        wing_min = _number(
            entry.get("wing_width_min"),
            field="wing_width_min",
        )

        wing_max = _number(
            entry.get("wing_width_max"),
            field="wing_width_max",
        )

        requirements.extend([
            _atm_requirement(
                role="short_put_body",
                right="put",
                action="sell",
            ),
            _atm_requirement(
                role="short_call_body",
                right="call",
                action="sell",
            ),
            _wing_requirement(
                role="long_put_wing",
                right="put",
                action="buy",
                parent_role="short_put_body",
                width_min=wing_min,
                width_max=wing_max,
            ),
            _wing_requirement(
                role="long_call_wing",
                right="call",
                action="buy",
                parent_role="short_call_body",
                width_min=wing_min,
                width_max=wing_max,
            ),
        ])

        right_resolution = (
            "both_sides_required_by_strategy"
        )

    elif strategy == "calendar_spread":
        minimum, maximum = _delta_range(
            entry,
            "target_delta_min",
            "target_delta_max",
        )

        rights = (
            [normalized_hint]
            if normalized_hint
            else ["call", "put"]
        )

        right_resolution = (
            "candidate_right_hint"
            if normalized_hint
            else "both_sides_until_candidate_right"
        )

        for right in rights:
            requirements.extend([
                _delta_requirement(
                    role=f"short_front_{right}",
                    right=right,
                    action="sell",
                    minimum=minimum,
                    maximum=maximum,
                    source_fields=[
                        "entry.target_delta_min",
                        "entry.target_delta_max",
                    ],
                    expiration_role="front",
                    same_strike_group=(
                        f"calendar_{right}"
                    ),
                ),
                _delta_requirement(
                    role=f"long_back_{right}",
                    right=right,
                    action="buy",
                    minimum=minimum,
                    maximum=maximum,
                    source_fields=[
                        "entry.target_delta_min",
                        "entry.target_delta_max",
                    ],
                    expiration_role="back",
                    same_strike_group=(
                        f"calendar_{right}"
                    ),
                ),
            ])

    elif strategy == "diagonal_spread":
        long_min, long_max = _delta_range(
            entry,
            "long_leg_delta_min",
            "long_leg_delta_max",
        )

        short_min, short_max = _delta_range(
            entry,
            "short_leg_delta_min",
            "short_leg_delta_max",
        )

        rights = (
            [normalized_hint]
            if normalized_hint
            else ["call", "put"]
        )

        right_resolution = (
            "candidate_right_hint"
            if normalized_hint
            else "both_sides_until_candidate_right"
        )

        for right in rights:
            requirements.extend([
                _delta_requirement(
                    role=f"long_back_{right}",
                    right=right,
                    action="buy",
                    minimum=long_min,
                    maximum=long_max,
                    source_fields=[
                        "entry.long_leg_delta_min",
                        "entry.long_leg_delta_max",
                    ],
                    expiration_role="back",
                ),
                _delta_requirement(
                    role=f"short_front_{right}",
                    right=right,
                    action="sell",
                    minimum=short_min,
                    maximum=short_max,
                    source_fields=[
                        "entry.short_leg_delta_min",
                        "entry.short_leg_delta_max",
                    ],
                    expiration_role="front",
                ),
            ])

    else:
        raise ContractRequirementError(
            f"Unsupported strategy: {strategy}"
        )

    return {
        "contract": (
            "strategy_contract_requirements"
        ),
        "policy_version": POLICY_VERSION,
        "strategy": strategy,
        "enabled": strategy_row.get(
            "enabled"
        ),
        "position_type": strategy_row.get(
            "position_type"
        ),
        "directional_bias": strategy_row.get(
            "directional_bias"
        ),
        "right_hint": normalized_hint,
        "right_resolution": right_resolution,
        "structure": _structure(entry),
        "requirement_count": len(
            requirements
        ),
        "requirements": requirements,
        "source_contract": (
            "base_strategy_execution_map"
        ),
        "source_policy_rule": (
            "preserve_configured_ranges_"
            "without_midpoint_conversion"
        ),
    }


def compile_all_strategy_contract_requirements(
    path: str | Path,
) -> dict[str, dict[str, Any]]:
    strategy_rows = load_strategy_execution_rows(
        path
    )

    return {
        strategy: (
            compile_strategy_contract_requirements(
                row
            )
        )
        for strategy, row
        in strategy_rows.items()
        if row.get("enabled") is True
    }
