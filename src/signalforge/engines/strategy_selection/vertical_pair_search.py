from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal


PAIR_SEARCH_VERSION = (
    "execution_rule_aligned_vertical_pair_search.v2"
)


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _absolute_delta(
    option: Mapping[str, Any],
) -> float | None:
    value = _number(
        option.get("delta")
    )

    if value is None:
        return None

    return abs(value)


def _entry_number(
    entry: Mapping[str, Any],
    key: str,
) -> float | None:
    return _number(
        entry.get(key)
    )


def _delta_bounds(
    entry: Mapping[str, Any],
    *,
    side: Literal["long", "short"],
    right: str,
) -> tuple[
    float | None,
    float | None,
]:
    if side == "long":
        return (
            _entry_number(
                entry,
                "long_leg_delta_min",
            ),
            _entry_number(
                entry,
                "long_leg_delta_max",
            ),
        )

    specific_minimum = _entry_number(
        entry,
        f"short_{right}_delta_min",
    )

    specific_maximum = _entry_number(
        entry,
        f"short_{right}_delta_max",
    )

    if (
        specific_minimum is not None
        or specific_maximum is not None
    ):
        return (
            specific_minimum,
            specific_maximum,
        )

    return (
        _entry_number(
            entry,
            "short_leg_delta_min",
        ),
        _entry_number(
            entry,
            "short_leg_delta_max",
        ),
    )


def _delta_allowed(
    option: Mapping[str, Any],
    *,
    entry: Mapping[str, Any],
    side: Literal["long", "short"],
    right: str,
) -> bool:
    minimum, maximum = _delta_bounds(
        entry,
        side=side,
        right=right,
    )

    if (
        minimum is None
        and maximum is None
    ):
        return True

    value = _absolute_delta(
        option
    )

    if value is None:
        return False

    if (
        minimum is not None
        and value < minimum
    ):
        return False

    if (
        maximum is not None
        and value > maximum
    ):
        return False

    return True


def _width_allowed(
    first_option: Mapping[str, Any],
    second_option: Mapping[str, Any],
    *,
    entry: Mapping[str, Any],
    leg_selection: Any,
) -> bool:
    first_strike = leg_selection._strike(
        first_option
    )

    second_strike = leg_selection._strike(
        second_option
    )

    if (
        first_strike is None
        or second_strike is None
    ):
        return False

    width = abs(
        first_strike
        - second_strike
    )

    minimum = _entry_number(
        entry,
        "spread_width_min",
    )

    maximum = _entry_number(
        entry,
        "spread_width_max",
    )

    if width <= 0:
        return False

    if (
        minimum is not None
        and width < minimum
    ):
        return False

    if (
        maximum is not None
        and width > maximum
    ):
        return False

    return True


def _eligible_expirations(
    options: list[Mapping[str, Any]],
    *,
    holding_period_days: int,
    exit_buffer_days: int,
    entry: Mapping[str, Any],
    leg_selection: Any,
) -> list[
    tuple[
        float,
        str,
        int,
        list[Mapping[str, Any]],
    ]
]:
    target_dte = (
        holding_period_days
        + exit_buffer_days
    )

    minimum_dte = float(
        target_dte
    )

    configured_minimum = _entry_number(
        entry,
        "dte_min",
    )

    configured_maximum = _entry_number(
        entry,
        "dte_max",
    )

    if configured_minimum is not None:
        minimum_dte = max(
            minimum_dte,
            configured_minimum,
        )

    eligible = []

    groups = (
        leg_selection
        ._group_by_expiration(
            options
        )
    )

    for expiration, group in groups.items():
        dte = (
            leg_selection
            ._expiration_dte(
                group
            )
        )

        if dte is None:
            continue

        if dte < minimum_dte:
            continue

        if (
            configured_maximum is not None
            and dte > configured_maximum
        ):
            continue

        eligible.append(
            (
                abs(
                    float(dte)
                    - float(target_dte)
                ),
                expiration,
                dte,
                list(group),
            )
        )

    eligible.sort(
        key=lambda item: (
            item[0],
            item[1],
        )
    )

    return eligible


def _delta_rank(
    option: Mapping[str, Any],
    *,
    target: float,
    leg_selection: Any,
) -> tuple[
    float,
    float,
    str,
]:
    delta = _absolute_delta(
        option
    )

    strike = leg_selection._strike(
        option
    )

    return (
        (
            abs(delta - target)
            if delta is not None
            else float("inf")
        ),
        (
            strike
            if strike is not None
            else float("inf")
        ),
        str(
            option.get("option_symbol")
            or ""
        ),
    )


def _strategy_context(
    strategy: str,
) -> tuple[
    Mapping[str, Any],
    Mapping[str, Any],
]:
    from signalforge.engines.strategy_selection import (
        leg_execution_rule_alignment as alignment,
    )

    strategy_map = (
        alignment
        .load_default_base_strategy_map()
    )

    strategy_rule = (
        alignment
        .find_strategy_execution_rule(
            strategy_map,
            strategy=strategy,
        )
    )

    if not isinstance(
        strategy_rule,
        Mapping,
    ):
        return strategy_map, {}

    entry = strategy_rule.get("entry")

    if not isinstance(entry, Mapping):
        return strategy_map, {}

    return strategy_map, entry


def _validate_pair(
    *,
    candidate: Mapping[str, Any],
    strategy: str,
    legs: list[Mapping[str, Any]],
    strategy_map: Mapping[str, Any],
    expiration: str,
    dte: int,
    pair_rank: int,
    leg_selection: Any,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
]:
    from signalforge.engines.strategy_selection import (
        leg_execution_rule_alignment as alignment,
    )

    selection = (
        leg_selection
        ._selection_payload(
            candidate=candidate,
            legs=legs,
            selection_rule=(
                f"{strategy}_execution_"
                "rule_aligned_pair_search"
            ),
            assumptions=[
                (
                    "execution_rule_aligned_"
                    "vertical_pair_search"
                )
            ],
        )
    )

    validation_input = dict(
        selection
    )

    validation_input["strategy"] = strategy

    validation = (
        alignment
        .validate_selected_structure_against_execution_rules(
            validation_input,
            base_strategy_map=strategy_map,
        )
    )

    selection[
        "execution_rule_validation"
    ] = validation

    selection[
        "execution_rule_pair_search"
    ] = {
        "pair_search_version": (
            PAIR_SEARCH_VERSION
        ),
        "search_state": (
            "compliant_pair_selected"
            if validation.get("is_valid")
            else "pair_rejected"
        ),
        "strategy": strategy,
        "expiration": expiration,
        "dte": dte,
        "pair_rank": pair_rank,
    }

    return selection, validation


def _blocked_result(
    *,
    strategy: str,
    structure_type: str,
    expiration_count: int,
    evaluated_pair_count: int,
    rejection_counts: Mapping[str, int],
    leg_selection: Any,
) -> dict[str, Any]:
    reason = (
        "no_execution_rule_compliant_"
        f"vertical_{structure_type}_pair"
    )

    result = (
        leg_selection
        ._blocked_payload(
            reason=reason
        )
    )

    result[
        "execution_rule_pair_search"
    ] = {
        "pair_search_version": (
            PAIR_SEARCH_VERSION
        ),
        "search_state": (
            "no_compliant_pair"
        ),
        "strategy": strategy,
        "eligible_expiration_count": (
            expiration_count
        ),
        "evaluated_pair_count": (
            evaluated_pair_count
        ),
        "rejection_reason_counts": dict(
            sorted(
                rejection_counts.items()
            )
        ),
    }

    return result


def select_vertical_pair(
    *,
    candidate: Mapping[str, Any],
    options: list[Mapping[str, Any]],
    strategy: str,
    right: str,
    holding_period_days: int,
    exit_buffer_days: int,
    structure_type: Literal["debit", "credit"],
) -> dict[str, Any]:
    from signalforge.engines.strategy_selection import (
        leg_selection,
    )

    strategy_map, entry = (
        _strategy_context(
            strategy
        )
    )

    if not entry:
        return (
            leg_selection
            ._blocked_payload(
                reason=(
                    f"vertical_{structure_type}_"
                    "execution_entry_rules_not_found"
                )
            )
        )

    expiration_groups = (
        _eligible_expirations(
            options,
            holding_period_days=(
                holding_period_days
            ),
            exit_buffer_days=(
                exit_buffer_days
            ),
            entry=entry,
            leg_selection=leg_selection,
        )
    )

    if not expiration_groups:
        result = (
            leg_selection
            ._blocked_payload(
                reason=(
                    "no_execution_rule_eligible_"
                    f"vertical_{structure_type}_expiration"
                )
            )
        )

        result[
            "execution_rule_pair_search"
        ] = {
            "pair_search_version": (
                PAIR_SEARCH_VERSION
            ),
            "search_state": (
                "no_eligible_expiration"
            ),
            "strategy": strategy,
            "eligible_expiration_count": 0,
            "evaluated_pair_count": 0,
            "rejection_reason_counts": {},
        }

        return result

    rejection_counts: dict[str, int] = {}
    evaluated_pair_count = 0
    pair_rank = 0

    for (
        _,
        expiration,
        dte,
        group,
    ) in expiration_groups:
        right_options = (
            leg_selection
            ._filter_right(
                group,
                right,
            )
        )

        if structure_type == "debit":
            primary_side = "long"
            primary_target = 0.50
        else:
            primary_side = "short"
            primary_target = 0.30

        primary_options = [
            option
            for option in right_options
            if _delta_allowed(
                option,
                entry=entry,
                side=primary_side,
                right=right,
            )
        ]

        primary_options.sort(
            key=lambda option: _delta_rank(
                option,
                target=primary_target,
                leg_selection=leg_selection,
            )
        )

        for primary in primary_options:
            primary_strike = (
                leg_selection
                ._strike(
                    primary
                )
            )

            if primary_strike is None:
                continue

            if structure_type == "debit":
                secondary_side = "short"

                if (
                    strategy
                    == "bull_call_debit_spread"
                ):
                    secondary_role = (
                        "short_higher_strike_call"
                    )

                    secondary_options = [
                        option
                        for option in right_options
                        if (
                            leg_selection._strike(
                                option
                            )
                            is not None
                            and leg_selection._strike(
                                option
                            )
                            > primary_strike
                        )
                    ]

                elif (
                    strategy
                    == "bear_put_debit_spread"
                ):
                    secondary_role = (
                        "short_lower_strike_put"
                    )

                    secondary_options = [
                        option
                        for option in right_options
                        if (
                            leg_selection._strike(
                                option
                            )
                            is not None
                            and leg_selection._strike(
                                option
                            )
                            < primary_strike
                        )
                    ]

                else:
                    return (
                        leg_selection
                        ._blocked_payload(
                            reason=(
                                "unsupported_vertical_"
                                "debit_strategy"
                            )
                        )
                    )

            else:
                secondary_side = "long"

                if strategy == "put_credit_spread":
                    secondary_role = (
                        "long_lower_strike_"
                        "put_protection"
                    )

                    secondary_options = [
                        option
                        for option in right_options
                        if (
                            leg_selection._strike(
                                option
                            )
                            is not None
                            and leg_selection._strike(
                                option
                            )
                            < primary_strike
                        )
                    ]

                elif strategy == "call_credit_spread":
                    secondary_role = (
                        "long_higher_strike_"
                        "call_protection"
                    )

                    secondary_options = [
                        option
                        for option in right_options
                        if (
                            leg_selection._strike(
                                option
                            )
                            is not None
                            and leg_selection._strike(
                                option
                            )
                            > primary_strike
                        )
                    ]

                else:
                    return (
                        leg_selection
                        ._blocked_payload(
                            reason=(
                                "unsupported_vertical_"
                                "credit_strategy"
                            )
                        )
                    )

            secondary_options = [
                option
                for option in secondary_options
                if (
                    _delta_allowed(
                        option,
                        entry=entry,
                        side=secondary_side,
                        right=right,
                    )
                    and _width_allowed(
                        primary,
                        option,
                        entry=entry,
                        leg_selection=leg_selection,
                    )
                )
            ]

            secondary_target = (
                0.35
                if structure_type == "debit"
                else 0.10
            )

            secondary_options.sort(
                key=lambda option: (
                    abs(
                        (
                            leg_selection._strike(
                                option
                            )
                            or primary_strike
                        )
                        - primary_strike
                    ),
                    _delta_rank(
                        option,
                        target=secondary_target,
                        leg_selection=leg_selection,
                    ),
                )
            )

            for secondary in secondary_options:
                pair_rank += 1

                if structure_type == "debit":
                    legs = [
                        leg_selection._leg(
                            action=leg_selection.BUY,
                            quantity=1,
                            option=primary,
                            role=(
                                f"long_{right}_"
                                "debit_leg"
                            ),
                        ),
                        leg_selection._leg(
                            action=leg_selection.SELL,
                            quantity=1,
                            option=secondary,
                            role=secondary_role,
                        ),
                    ]

                else:
                    legs = [
                        leg_selection._leg(
                            action=leg_selection.SELL,
                            quantity=1,
                            option=primary,
                            role=(
                                f"short_{right}_"
                                "credit_leg"
                            ),
                        ),
                        leg_selection._leg(
                            action=leg_selection.BUY,
                            quantity=1,
                            option=secondary,
                            role=secondary_role,
                        ),
                    ]

                selection, validation = (
                    _validate_pair(
                        candidate=candidate,
                        strategy=strategy,
                        legs=legs,
                        strategy_map=strategy_map,
                        expiration=expiration,
                        dte=dte,
                        pair_rank=pair_rank,
                        leg_selection=leg_selection,
                    )
                )

                evaluated_pair_count += 1

                if (
                    validation.get("is_valid")
                    is True
                ):
                    diagnostics = selection[
                        "execution_rule_pair_search"
                    ]

                    diagnostics.update({
                        "eligible_expiration_count": (
                            len(expiration_groups)
                        ),
                        "evaluated_pair_count": (
                            evaluated_pair_count
                        ),
                        "prior_rejection_reason_counts": dict(
                            sorted(
                                rejection_counts.items()
                            )
                        ),
                    })

                    return selection

                for reason in (
                    validation.get(
                        "block_reasons"
                    )
                    or []
                ):
                    rejection_counts[reason] = (
                        rejection_counts.get(
                            reason,
                            0,
                        )
                        + 1
                    )

    return _blocked_result(
        strategy=strategy,
        structure_type=structure_type,
        expiration_count=len(
            expiration_groups
        ),
        evaluated_pair_count=(
            evaluated_pair_count
        ),
        rejection_counts=(
            rejection_counts
        ),
        leg_selection=leg_selection,
    )
