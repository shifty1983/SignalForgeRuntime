"""Bounded option-chain retention using core strategy contract requirements."""

from __future__ import annotations

import math
from collections import Counter
from datetime import date
from typing import Any


POLICY_VERSION = "contract_requirement_retention_v1"

HARD_DTE_MIN = 7
HARD_DTE_MAX = 90
HARD_MONEYNESS_MIN = 0.80
HARD_MONEYNESS_MAX = 1.20
HARD_MAX_SPREAD_PCT = 0.15
HARD_MIN_OPEN_INTEREST = 100
HARD_MIN_VOLUME = 1


def _first(
    row: dict[str, Any],
    *fields: str,
) -> Any:
    for field in fields:
        value = row.get(field)

        if value is not None:
            return value

    return None


def _number(
    value: Any,
) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(number):
        return None

    return number


def _text(
    value: Any,
) -> str:
    return str(
        value or ""
    ).strip()


def _right(
    value: Any,
) -> str | None:
    text = _text(
        value
    ).lower()

    if (
        text in {"call", "c"}
        or text.endswith(".call")
    ):
        return "call"

    if (
        text in {"put", "p"}
        or text.endswith(".put")
    ):
        return "put"

    return None


def _iso_date(
    value: Any,
) -> date | None:
    text = _text(
        value
    )

    if not text:
        return None

    try:
        return date.fromisoformat(
            text[:10]
        )
    except ValueError:
        return None


def _contract_key(
    row: dict[str, Any],
) -> str:
    value = _first(
        row,
        "option_symbol",
        "contract_symbol",
        "symbol_id",
        "contract_id",
        "option_contract_symbol",
    )

    if value is not None:
        return _text(value)

    return "|".join([
        _text(
            _first(
                row,
                "symbol",
                "underlying_symbol",
            )
        ),
        _text(
            _first(
                row,
                "expiration",
                "expiration_date",
                "expiry",
            )
        ),
        _text(
            row.get("strike")
        ),
        _text(
            _first(
                row,
                "right",
                "option_right",
            )
        ),
    ])


def _normalize_row(
    row: dict[str, Any],
    *,
    quote_date: str,
) -> dict[str, Any]:
    bid = _number(
        row.get("bid")
    )

    ask = _number(
        row.get("ask")
    )

    strike = _number(
        row.get("strike")
    )

    underlying_price = _number(
        _first(
            row,
            "underlying_price",
            "spot_price",
            "underlying_last",
            "underlying_close",
        )
    )

    delta = _number(
        row.get("delta")
    )

    open_interest = _number(
        _first(
            row,
            "open_interest",
            "openinterest",
        )
    )

    volume = _number(
        row.get("volume")
    )

    expiration_text = _text(
        _first(
            row,
            "expiration",
            "expiration_date",
            "expiry",
        )
    )

    expiration = _iso_date(
        expiration_text
    )

    quote = _iso_date(
        _first(
            row,
            "quote_date",
            "date",
            "as_of_date",
        )
        or quote_date
    )

    dte = _number(
        row.get("dte")
    )

    if (
        dte is None
        and expiration is not None
        and quote is not None
    ):
        dte = float(
            (
                expiration
                - quote
            ).days
        )

    moneyness = _number(
        row.get("moneyness")
    )

    if (
        moneyness is None
        and strike is not None
        and underlying_price not in {
            None,
            0,
        }
    ):
        moneyness = (
            strike
            / underlying_price
        )

    spread_pct = _number(
        _first(
            row,
            "spread_pct",
            "bid_ask_spread_pct",
        )
    )

    if (
        spread_pct is None
        and bid is not None
        and ask is not None
    ):
        midpoint = (
            bid + ask
        ) / 2.0

        if midpoint > 0:
            spread_pct = (
                ask - bid
            ) / midpoint

    return {
        "row": row,
        "contract_key": (
            _contract_key(row)
        ),
        "right": _right(
            _first(
                row,
                "right",
                "option_right",
            )
        ),
        "expiration": (
            expiration_text
        ),
        "strike": strike,
        "bid": bid,
        "ask": ask,
        "delta": delta,
        "absolute_delta": (
            abs(delta)
            if delta is not None
            else None
        ),
        "open_interest": (
            open_interest
        ),
        "volume": volume,
        "dte": dte,
        "moneyness": (
            moneyness
        ),
        "spread_pct": (
            spread_pct
        ),
    }


def _hard_filter(
    records: list[
        dict[str, Any]
    ],
) -> tuple[
    list[dict[str, Any]],
    dict[str, int],
]:
    retained = []
    rejections: Counter[str] = Counter()

    for record in records:
        bid = record["bid"]
        ask = record["ask"]
        dte = record["dte"]
        moneyness = record[
            "moneyness"
        ]
        spread_pct = record[
            "spread_pct"
        ]
        open_interest = record[
            "open_interest"
        ]
        volume = record[
            "volume"
        ]

        reason = None

        if (
            bid is None
            or ask is None
            or ask <= 0
            or bid < 0
            or ask < bid
        ):
            reason = (
                "incomplete_bid_ask"
            )

        elif (
            dte is None
            or dte < HARD_DTE_MIN
            or dte > HARD_DTE_MAX
        ):
            reason = (
                "dte_outside_7_90"
            )

        elif (
            moneyness is None
            or moneyness
            < HARD_MONEYNESS_MIN
            or moneyness
            > HARD_MONEYNESS_MAX
        ):
            reason = (
                "moneyness_outside_"
                "080_120"
            )

        elif (
            spread_pct is None
            or spread_pct
            > HARD_MAX_SPREAD_PCT
        ):
            reason = (
                "spread_above_15_pct"
            )

        elif (
            open_interest is None
            or open_interest
            < HARD_MIN_OPEN_INTEREST
        ):
            reason = (
                "open_interest_below_100"
            )

        elif (
            volume is None
            or volume
            < HARD_MIN_VOLUME
        ):
            reason = (
                "volume_below_1"
            )

        elif record[
            "absolute_delta"
        ] is None:
            reason = (
                "delta_missing"
            )

        elif record[
            "right"
        ] not in {
            "call",
            "put",
        }:
            reason = (
                "right_missing"
            )

        if reason is not None:
            rejections[reason] += 1
            continue

        retained.append(
            record
        )

    return (
        retained,
        dict(
            sorted(
                rejections.items()
            )
        ),
    )


def _liquidity_score(
    record: dict[str, Any],
) -> float:
    open_interest = (
        record["open_interest"]
        or 0.0
    )

    volume = (
        record["volume"]
        or 0.0
    )

    return (
        min(
            open_interest / 1000.0,
            2.0,
        )
        + min(
            volume / 100.0,
            2.0,
        )
    )


def _general_rank(
    record: dict[str, Any],
) -> tuple[Any, ...]:
    score = (
        record[
            "absolute_delta"
        ]
        + 0.1
        * _liquidity_score(
            record
        )
        - min(
            record[
                "spread_pct"
            ],
            1.0,
        )
    )

    return (
        -score,
        record["contract_key"],
    )


def _strategy_structures(
    bundle: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    return {
        str(
            contract.get(
                "strategy"
            )
        ): (
            contract.get(
                "structure"
            )
            or {}
        )
        for contract in bundle.get(
            "strategy_contracts",
            []
        )
    }


def _requirements(
    bundle: dict[str, Any],
) -> list[dict[str, Any]]:
    requirements = []

    raw_requirements = bundle.get(
        "retention_requirements"
    )

    if isinstance(
        raw_requirements,
        list,
    ):
        for index, requirement in enumerate(
            raw_requirements
        ):
            if not isinstance(
                requirement,
                dict,
            ):
                continue

            normalized = dict(
                requirement
            )

            normalized[
                "requirement_id"
            ] = "|".join([
                str(
                    normalized.get(
                        "strategy"
                    )
                    or ""
                ),
                str(
                    normalized.get(
                        "role"
                    )
                    or ""
                ),
                str(
                    normalized.get(
                        "selector"
                    )
                    or ""
                ),
                str(index),
            ])

            requirements.append(
                normalized
            )

    return requirements


def _dte_matches(
    record: dict[str, Any],
    structure: dict[str, Any],
) -> bool:
    dte = record["dte"]

    if dte is None:
        return False

    minimum = _number(
        structure.get(
            "dte_min"
        )
    )

    maximum = _number(
        structure.get(
            "dte_max"
        )
    )

    if (
        minimum is not None
        and dte < minimum
    ):
        return False

    if (
        maximum is not None
        and dte > maximum
    ):
        return False

    return True


def _base_requirement_matches(
    record: dict[str, Any],
    requirement: dict[str, Any],
    structure: dict[str, Any],
) -> bool:
    required_right = _right(
        requirement.get(
            "right"
        )
    )

    if (
        required_right is not None
        and record["right"]
        != required_right
    ):
        return False

    return _dte_matches(
        record,
        structure,
    )


def _delta_distance_to_range(
    value: float,
    minimum: float,
    maximum: float,
) -> float:
    if value < minimum:
        return minimum - value

    if value > maximum:
        return value - maximum

    return 0.0


def _ordinary_requirement_rank(
    records: list[
        dict[str, Any]
    ],
    requirement: dict[str, Any],
    structure: dict[str, Any],
) -> list[dict[str, Any]]:
    selector = requirement.get(
        "selector"
    )

    ranked = []

    for record in records:
        if not _base_requirement_matches(
            record,
            requirement,
            structure,
        ):
            continue

        absolute_delta = record[
            "absolute_delta"
        ]

        if selector == (
            "absolute_delta_range"
        ):
            minimum = _number(
                requirement.get(
                    "absolute_delta_min"
                )
            )

            maximum = _number(
                requirement.get(
                    "absolute_delta_max"
                )
            )

            if (
                minimum is None
                or maximum is None
            ):
                continue

            primary_distance = (
                _delta_distance_to_range(
                    absolute_delta,
                    minimum,
                    maximum,
                )
            )

            midpoint_distance = abs(
                absolute_delta
                - (
                    minimum
                    + maximum
                )
                / 2.0
            )

        elif selector == (
            "absolute_delta_ceiling"
        ):
            maximum = _number(
                requirement.get(
                    "absolute_delta_max"
                )
            )

            if maximum is None:
                continue

            primary_distance = max(
                0.0,
                absolute_delta
                - maximum,
            )

            midpoint_distance = abs(
                absolute_delta
                - maximum
            )

        elif selector == (
            "nearest_atm"
        ):
            if record[
                "moneyness"
            ] is None:
                continue

            primary_distance = abs(
                record[
                    "moneyness"
                ]
                - 1.0
            )

            midpoint_distance = (
                primary_distance
            )

        else:
            continue

        ranked.append((
            (
                primary_distance,
                midpoint_distance,
                record[
                    "spread_pct"
                ],
                -_liquidity_score(
                    record
                ),
                record[
                    "contract_key"
                ],
            ),
            record,
        ))

    ranked.sort(
        key=lambda item: item[0]
    )

    return [
        record
        for _score, record
        in ranked
    ]


def _wing_requirement_rank(
    records: list[
        dict[str, Any]
    ],
    requirement: dict[str, Any],
    structure: dict[str, Any],
    parent_records: list[
        dict[str, Any]
    ],
) -> list[dict[str, Any]]:
    width_min = _number(
        requirement.get(
            "width_min"
        )
    )

    width_max = _number(
        requirement.get(
            "width_max"
        )
    )

    if (
        width_min is None
        or width_max is None
    ):
        return []

    required_right = _right(
        requirement.get(
            "right"
        )
    )

    anchors = parent_records[:20]

    ranked = []

    for record in records:
        if not _base_requirement_matches(
            record,
            requirement,
            structure,
        ):
            continue

        if (
            record["strike"] is None
            or record[
                "expiration"
            ] == ""
        ):
            continue

        best_distance = None

        for parent in anchors:
            if (
                parent["strike"]
                is None
                or parent[
                    "expiration"
                ]
                != record[
                    "expiration"
                ]
            ):
                continue

            if (
                required_right == "put"
                and record["strike"]
                >= parent["strike"]
            ):
                continue

            if (
                required_right == "call"
                and record["strike"]
                <= parent["strike"]
            ):
                continue

            width = abs(
                record["strike"]
                - parent["strike"]
            )

            if not (
                width_min
                <= width
                <= width_max
            ):
                continue

            midpoint = (
                width_min
                + width_max
            ) / 2.0

            distance = abs(
                width - midpoint
            )

            if (
                best_distance is None
                or distance
                < best_distance
            ):
                best_distance = (
                    distance
                )

        if best_distance is None:
            continue

        ranked.append((
            (
                best_distance,
                record[
                    "spread_pct"
                ],
                -_liquidity_score(
                    record
                ),
                record[
                    "contract_key"
                ],
            ),
            record,
        ))

    ranked.sort(
        key=lambda item: item[0]
    )

    return [
        record
        for _score, record
        in ranked
    ]


def retain_option_rows(
    option_rows: list[
        dict[str, Any]
    ],
    *,
    bundle: dict[str, Any],
    general_limit: int = 100,
    requirement_limit: int = 100,
    total_limit: int = 200,
) -> dict[str, Any]:
    quote_date = str(
        bundle.get(
            "decision_date"
        )
        or bundle.get(
            "quote_date"
        )
        or ""
    )

    normalized = [
        _normalize_row(
            row,
            quote_date=quote_date,
        )
        for row in option_rows
    ]

    eligible, rejection_counts = (
        _hard_filter(
            normalized
        )
    )

    general_ranked = sorted(
        eligible,
        key=_general_rank,
    )

    general_selected = (
        general_ranked[
            :general_limit
        ]
    )

    structures = (
        _strategy_structures(
            bundle
        )
    )

    requirements = _requirements(
        bundle
    )

    ranked_by_requirement: dict[
        str,
        list[dict[str, Any]]
    ] = {}

    role_lookup: dict[
        tuple[str, str],
        dict[str, Any]
    ] = {}

    for requirement in requirements:
        role_lookup[
            (
                str(
                    requirement.get(
                        "strategy"
                    )
                ),
                str(
                    requirement.get(
                        "role"
                    )
                ),
            )
        ] = requirement

    for requirement in requirements:
        if requirement.get(
            "selector"
        ) == (
            "strike_width_from_parent"
        ):
            continue

        strategy = str(
            requirement.get(
                "strategy"
            )
            or ""
        )

        ranked_by_requirement[
            requirement[
                "requirement_id"
            ]
        ] = (
            _ordinary_requirement_rank(
                eligible,
                requirement,
                structures.get(
                    strategy,
                    {},
                ),
            )
        )

    for requirement in requirements:
        if requirement.get(
            "selector"
        ) != (
            "strike_width_from_parent"
        ):
            continue

        strategy = str(
            requirement.get(
                "strategy"
            )
            or ""
        )

        parent_role = str(
            requirement.get(
                "parent_role"
            )
            or ""
        )

        parent_requirement = (
            role_lookup.get(
                (
                    strategy,
                    parent_role,
                )
            )
        )

        parent_records = []

        if parent_requirement is not None:
            parent_records = (
                ranked_by_requirement.get(
                    parent_requirement[
                        "requirement_id"
                    ],
                    [],
                )
            )

        ranked_by_requirement[
            requirement[
                "requirement_id"
            ]
        ] = _wing_requirement_rank(
            eligible,
            requirement,
            structures.get(
                strategy,
                {},
            ),
            parent_records,
        )

    requirement_selected = []
    requirement_seen = set()

    active_lists = [
        ranked_by_requirement.get(
            requirement[
                "requirement_id"
            ],
            [],
        )
        for requirement in requirements
    ]

    depth = 0

    while (
        len(
            requirement_selected
        )
        < requirement_limit
    ):
        added_at_depth = False

        for ranked in active_lists:
            if depth >= len(ranked):
                continue

            record = ranked[depth]
            key = record[
                "contract_key"
            ]

            if key in requirement_seen:
                continue

            requirement_seen.add(
                key
            )

            requirement_selected.append(
                record
            )

            added_at_depth = True

            if (
                len(
                    requirement_selected
                )
                >= requirement_limit
            ):
                break

        if not added_at_depth:
            if all(
                depth >= len(ranked)
                for ranked in active_lists
            ):
                break

        depth += 1

    final_records = []
    final_seen = set()

    for record in (
        general_selected
        + requirement_selected
        + general_ranked
    ):
        key = record[
            "contract_key"
        ]

        if key in final_seen:
            continue

        final_seen.add(
            key
        )

        final_records.append(
            record
        )

        if len(
            final_records
        ) >= total_limit:
            break

    final_keys = {
        record[
            "contract_key"
        ]
        for record in final_records
    }

    requirement_coverage = []

    for requirement in requirements:
        requirement_id = (
            requirement[
                "requirement_id"
            ]
        )

        ranked = (
            ranked_by_requirement.get(
                requirement_id,
                [],
            )
        )

        selected_count = sum(
            1
            for record in ranked
            if record[
                "contract_key"
            ] in final_keys
        )

        requirement_coverage.append({
            "requirement_id": (
                requirement_id
            ),
            "strategy": (
                requirement.get(
                    "strategy"
                )
            ),
            "role": requirement.get(
                "role"
            ),
            "right": requirement.get(
                "right"
            ),
            "selector": (
                requirement.get(
                    "selector"
                )
            ),
            "candidate_count": len(
                ranked
            ),
            "selected_count": (
                selected_count
            ),
        })

    empty_requirement_pool_count = sum(
        1
        for item
        in requirement_coverage
        if item[
            "candidate_count"
        ] == 0
    )

    uncovered_requirement_count = sum(
        1
        for item
        in requirement_coverage
        if (
            item[
                "candidate_count"
            ] > 0
            and item[
                "selected_count"
            ] == 0
        )
    )

    overlap_count = len({
        record[
            "contract_key"
        ]
        for record
        in general_selected
    }.intersection({
        record[
            "contract_key"
        ]
        for record
        in requirement_selected
    }))

    retained_rows = [
        record["row"]
        for record in final_records
    ]

    manifest = {
        "policy_version": (
            POLICY_VERSION
        ),
        "symbol": bundle.get(
            "symbol"
        ),
        "decision_date": (
            quote_date
        ),
        "source_row_count": len(
            option_rows
        ),
        "hard_filter_pass_count": len(
            eligible
        ),
        "hard_filter_rejection_counts": (
            rejection_counts
        ),
        "general_selected_count": len(
            general_selected
        ),
        "requirement_selected_count": len(
            requirement_selected
        ),
        "general_requirement_overlap_count": (
            overlap_count
        ),
        "final_retained_count": len(
            retained_rows
        ),
        "final_unique_contract_count": len(
            final_keys
        ),
        "requirement_count": len(
            requirements
        ),
        "empty_requirement_pool_count": (
            empty_requirement_pool_count
        ),
        "uncovered_requirement_count": (
            uncovered_requirement_count
        ),
        "requirement_coverage": (
            requirement_coverage
        ),
        "limits": {
            "general_limit": (
                general_limit
            ),
            "requirement_limit": (
                requirement_limit
            ),
            "total_limit": (
                total_limit
            ),
        },
    }

    return {
        "retained_rows": (
            retained_rows
        ),
        "manifest": manifest,
    }
