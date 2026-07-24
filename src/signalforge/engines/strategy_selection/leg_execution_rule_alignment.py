from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


DEFAULT_MAP_RELATIVE_PATH = (
    Path("config")
    / "options_execution"
    / "base_strategy_execution_map_v1.json"
)


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _append_unique(
    values: list[str],
    value: str,
) -> None:
    if value not in values:
        values.append(value)


def load_default_base_strategy_map() -> dict[str, Any]:
    repo_root = Path(__file__).resolve().parents[4]

    path = (
        repo_root
        / DEFAULT_MAP_RELATIVE_PATH
    )

    if not path.is_file():
        raise FileNotFoundError(
            "Base strategy execution map was not found: "
            f"{path}"
        )

    payload = json.loads(
        path.read_text(
            encoding="utf-8",
        )
    )

    if not isinstance(payload, dict):
        raise TypeError(
            "Base strategy execution map must be "
            "a JSON object."
        )

    return payload


def find_strategy_execution_rule(
    base_strategy_map: Mapping[str, Any],
    *,
    strategy: str,
) -> Mapping[str, Any] | None:
    normalized_strategy = (
        str(strategy)
        .strip()
        .lower()
    )

    if not normalized_strategy:
        return None

    strategies = base_strategy_map.get(
        "strategies"
    )

    if isinstance(strategies, list):
        for row in strategies:
            if not isinstance(row, Mapping):
                continue

            row_strategy = (
                row.get("strategy")
                or row.get("strategy_name")
                or row.get("strategy_id")
                or row.get("name")
            )

            if (
                row_strategy is not None
                and str(row_strategy).strip().lower()
                == normalized_strategy
            ):
                return row

    if isinstance(strategies, Mapping):
        direct = strategies.get(strategy)

        if isinstance(direct, Mapping):
            return direct

        for key, row in strategies.items():
            if (
                str(key).strip().lower()
                == normalized_strategy
                and isinstance(row, Mapping)
            ):
                return row

    def visit(
        value: Any,
    ) -> Mapping[str, Any] | None:
        if isinstance(value, Mapping):
            row_strategy = (
                value.get("strategy")
                or value.get("strategy_name")
                or value.get("strategy_id")
                or value.get("name")
            )

            if (
                row_strategy is not None
                and str(row_strategy).strip().lower()
                == normalized_strategy
            ):
                return value

            for nested in value.values():
                match = visit(nested)

                if match is not None:
                    return match

        elif isinstance(value, list):
            for nested in value:
                match = visit(nested)

                if match is not None:
                    return match

        return None

    return visit(base_strategy_map)


def _entry_rules(
    strategy_rule: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    value = strategy_rule.get("entry")

    if isinstance(value, Mapping):
        return value

    value = strategy_rule.get(
        "entry_rules"
    )

    if isinstance(value, Mapping):
        return value

    return None


def _leg_side(
    leg: Mapping[str, Any],
) -> str:
    action = str(
        leg.get("action")
        or ""
    ).strip().lower()

    role = str(
        leg.get("role")
        or ""
    ).strip().lower()

    if (
        action == "sell"
        or "short" in role
    ):
        return "short"

    if (
        action == "buy"
        or "long" in role
    ):
        return "long"

    return "unknown"


def _rule_bounds(
    entry: Mapping[str, Any],
    *,
    leg: Mapping[str, Any],
    side: str,
) -> tuple[
    float | None,
    float | None,
]:
    option_right = str(
        leg.get("option_right")
        or leg.get("right")
        or ""
    ).strip().lower()

    if side == "short":
        if option_right == "put":
            minimum = _number(
                entry.get(
                    "short_put_delta_min"
                )
            )

            maximum = _number(
                entry.get(
                    "short_put_delta_max"
                )
            )

            if (
                minimum is not None
                or maximum is not None
            ):
                return minimum, maximum

        if option_right == "call":
            minimum = _number(
                entry.get(
                    "short_call_delta_min"
                )
            )

            maximum = _number(
                entry.get(
                    "short_call_delta_max"
                )
            )

            if (
                minimum is not None
                or maximum is not None
            ):
                return minimum, maximum

        return (
            _number(
                entry.get(
                    "short_leg_delta_min"
                )
            ),
            _number(
                entry.get(
                    "short_leg_delta_max"
                )
            ),
        )

    if side == "long":
        return (
            _number(
                entry.get(
                    "long_leg_delta_min"
                )
            ),
            _number(
                entry.get(
                    "long_leg_delta_max"
                )
            ),
        )

    return None, None


def validate_selected_structure_against_execution_rules(
    selection: Mapping[str, Any],
    *,
    base_strategy_map: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    selection_state = str(
        selection.get(
            "leg_selection_state"
        )
        or ""
    ).strip().lower()

    if selection_state != "selected":
        return {
            "is_valid": True,
            "validation_state": (
                "not_applicable_non_selected"
            ),
            "rule_found": False,
            "strategy": None,
            "block_reasons": [],
        }

    strategy = str(
        selection.get("strategy")
        or selection.get(
            "selected_strategy"
        )
        or ""
    ).strip()

    strategy_map = (
        dict(base_strategy_map)
        if isinstance(
            base_strategy_map,
            Mapping,
        )
        else load_default_base_strategy_map()
    )

    strategy_rule = (
        find_strategy_execution_rule(
            strategy_map,
            strategy=strategy,
        )
    )

    if strategy_rule is None:
        return {
            "is_valid": True,
            "validation_state": (
                "strategy_execution_rule_not_found"
            ),
            "rule_found": False,
            "strategy": strategy,
            "block_reasons": [],
        }

    entry = _entry_rules(
        strategy_rule
    )

    if entry is None:
        return {
            "is_valid": True,
            "validation_state": (
                "strategy_entry_rules_not_found"
            ),
            "rule_found": True,
            "entry_rules_found": False,
            "strategy": strategy,
            "block_reasons": [],
        }

    raw_legs = selection.get(
        "selected_legs"
    )

    legs = [
        leg
        for leg in (
            raw_legs
            if isinstance(raw_legs, list)
            else []
        )
        if isinstance(leg, Mapping)
    ]

    reasons: list[str] = []
    leg_observations = []

    dte_min = _number(
        entry.get("dte_min")
    )

    dte_max = _number(
        entry.get("dte_max")
    )

    for index, leg in enumerate(
        legs,
        start=1,
    ):
        dte = _number(
            leg.get("dte")
        )

        delta = _number(
            leg.get("delta")
        )

        absolute_delta = (
            abs(delta)
            if delta is not None
            else None
        )

        side = _leg_side(leg)

        delta_min, delta_max = (
            _rule_bounds(
                entry,
                leg=leg,
                side=side,
            )
        )

        if (
            dte is not None
            and dte_min is not None
            and dte < dte_min
        ):
            _append_unique(
                reasons,
                f"leg_{index}_dte_below_minimum",
            )

        if (
            dte is not None
            and dte_max is not None
            and dte > dte_max
        ):
            _append_unique(
                reasons,
                f"leg_{index}_dte_above_maximum",
            )

        if (
            absolute_delta is not None
            and delta_min is not None
            and absolute_delta < delta_min
        ):
            _append_unique(
                reasons,
                (
                    f"leg_{index}_{side}_delta_"
                    "below_minimum"
                ),
            )

        if (
            absolute_delta is not None
            and delta_max is not None
            and absolute_delta > delta_max
        ):
            _append_unique(
                reasons,
                (
                    f"leg_{index}_{side}_delta_"
                    "above_maximum"
                ),
            )

        leg_observations.append({
            "leg_index": index,
            "side": side,
            "role": leg.get("role"),
            "action": leg.get("action"),
            "option_right": (
                leg.get("option_right")
            ),
            "dte": dte,
            "absolute_delta": (
                absolute_delta
            ),
            "delta_min": delta_min,
            "delta_max": delta_max,
        })

    spread_width = None

    if len(legs) == 2:
        strikes = [
            strike
            for leg in legs
            if (
                strike := _number(
                    leg.get("strike")
                )
            )
            is not None
        ]

        if len(strikes) == 2:
            spread_width = abs(
                strikes[0]
                - strikes[1]
            )

    if spread_width is not None:
        spread_width_min = _number(
            entry.get(
                "spread_width_min"
            )
        )

        spread_width_max = _number(
            entry.get(
                "spread_width_max"
            )
        )

        if (
            spread_width_min is not None
            and spread_width
            < spread_width_min
        ):
            _append_unique(
                reasons,
                "spread_width_below_minimum",
            )

        if (
            spread_width_max is not None
            and spread_width
            > spread_width_max
        ):
            _append_unique(
                reasons,
                "spread_width_above_maximum",
            )

        if spread_width > 0:
            net_debit = _number(
                selection.get(
                    "entry_net_mid_debit"
                )
            )

            net_credit = _number(
                selection.get(
                    "entry_net_mid_credit"
                )
            )

            if (
                net_credit is None
                and net_debit is not None
                and net_debit < 0
            ):
                net_credit = abs(
                    net_debit
                )

            max_debit_pct = _number(
                entry.get(
                    "max_debit_pct_of_width"
                )
            )

            minimum_credit_pct = _number(
                entry.get(
                    "minimum_credit_pct_of_width"
                )
            )

            if (
                net_debit is not None
                and net_debit > 0
                and max_debit_pct is not None
                and (
                    net_debit
                    / spread_width
                )
                > max_debit_pct
            ):
                _append_unique(
                    reasons,
                    (
                        "entry_mid_debit_above_"
                        "max_pct_of_width"
                    ),
                )

            if (
                net_credit is not None
                and net_credit > 0
                and minimum_credit_pct
                is not None
                and (
                    net_credit
                    / spread_width
                )
                < minimum_credit_pct
            ):
                _append_unique(
                    reasons,
                    (
                        "entry_mid_credit_below_"
                        "minimum_pct_of_width"
                    ),
                )

    return {
        "is_valid": not reasons,
        "validation_state": (
            "execution_rule_aligned"
            if not reasons
            else (
                "selected_structure_violates_"
                "execution_rules"
            )
        ),
        "rule_found": True,
        "entry_rules_found": True,
        "strategy": strategy,
        "block_reasons": reasons,
        "entry_rule_keys": sorted(
            str(key)
            for key in entry
        ),
        "leg_observations": (
            leg_observations
        ),
        "spread_width": spread_width,
    }
