from __future__ import annotations

import argparse
import ast
import base64
import gzip
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from generate_signalforge_daily_eod_research_export import load_ingestion_universe


DEFAULT_SYMBOLS = ("SPY", "QQQ", "IWM")
DEFAULT_OBJECT_STORE_ROOT = "signalforge/daily"


BACKTEST_TEMPLATE = r"""
from AlgorithmImports import *

import base64
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone


RUN_DATE = __RUN_DATE__
SYMBOLS = __SYMBOLS__
OBJECT_STORE_ROOT = __OBJECT_STORE_ROOT__

MIN_DTE = 7
MAX_DTE = 90
MIN_MONEYNESS = 0.80
MAX_MONEYNESS = 1.20
MAX_CHAIN_SPREAD_PCT = 0.15
MIN_OPEN_INTEREST = 100
MIN_VOLUME = 1
GENERAL_RETENTION_LIMIT = 100
REQUIREMENT_RETENTION_LIMIT = 100
TOTAL_RETENTION_LIMIT = 200
QUOTE_SHORTLIST_MULTIPLIER = 1

# Production EOD acquisition profile.  The option universe is sampled from
# the final hourly bar instead of streaming every contract every minute.
OPTION_CHAIN_CAPTURE_HOUR = 15
OPTION_CHAIN_CAPTURE_MINUTE = 30
EXACT_QUOTE_WINDOW_START_HOUR = 15
EXACT_QUOTE_WINDOW_START_MINUTE = 0
EXACT_QUOTE_WINDOW_END_HOUR = 16
EXACT_QUOTE_WINDOW_END_MINUTE = 1
EXACT_QUOTE_LOOKBACK_MINUTES = 61

REQUIRED_FILES = [
    "underlying_eod_prices.json",
    "option_universe_eod.json",
    "option_quote_eod.json",
    "manifest.json",
]


# SIGNALFORGE_ORIGINAL_RETENTION_POLICY_BEGIN
POLICY_VERSION = "contract_requirement_retention_v2_structural_surface"

SOURCE_DTE_MIN = 7
SOURCE_DTE_MAX = 90
SOURCE_MONEYNESS_MIN = 0.80
SOURCE_MONEYNESS_MAX = 1.20
QUALITY_MAX_SPREAD_PCT = 0.15
QUALITY_MIN_OPEN_INTEREST = 100
QUALITY_MIN_VOLUME = 1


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


def _source_filter(
    records: list[
        dict[str, Any]
    ],
) -> tuple[
    list[dict[str, Any]],
    dict[str, int],
]:
    # Keep a bounded, structurally useful source surface.
    # Liquidity and spread thresholds are deliberately not source filters.
    # Those measurements are retained as quality annotations for downstream
    # option behavior, construction, leg selection, and execution gates.
    retained = []
    rejections: Counter[str] = Counter()

    for record in records:
        bid = record["bid"]
        ask = record["ask"]
        dte = record["dte"]
        moneyness = record[
            "moneyness"
        ]

        reason = None

        if (
            not _text(
                record.get(
                    "contract_key"
                )
            )
            or not _text(
                record.get(
                    "expiration"
                )
            )
            or record.get(
                "strike"
            ) is None
        ):
            reason = (
                "invalid_contract_identity"
            )

        elif (
            bid is None
            or ask is None
            or ask <= 0
            or bid < 0
            or ask < bid
        ):
            # Canonical v21 rows still require usable exact quote evidence.
            # Wide spreads remain source rows; missing/crossed quotes do not.
            reason = (
                "incomplete_bid_ask"
            )

        elif (
            dte is None
            or dte < SOURCE_DTE_MIN
            or dte > SOURCE_DTE_MAX
        ):
            reason = (
                "dte_outside_7_90"
            )

        elif (
            moneyness is None
            or moneyness
            < SOURCE_MONEYNESS_MIN
            or moneyness
            > SOURCE_MONEYNESS_MAX
        ):
            reason = (
                "moneyness_outside_"
                "080_120"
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


def _quality_profile(
    record: dict[str, Any],
) -> dict[str, Any]:
    liquidity_reasons = []
    execution_reasons = []

    open_interest = record[
        "open_interest"
    ]

    volume = record[
        "volume"
    ]

    spread_pct = record[
        "spread_pct"
    ]

    if (
        open_interest is None
        or open_interest
        < QUALITY_MIN_OPEN_INTEREST
    ):
        liquidity_reasons.append(
            "open_interest_below_100"
        )

    if (
        volume is None
        or volume
        < QUALITY_MIN_VOLUME
    ):
        liquidity_reasons.append(
            "volume_below_1"
        )

    if spread_pct is None:
        execution_reasons.append(
            "spread_unavailable"
        )

    elif (
        spread_pct
        > QUALITY_MAX_SPREAD_PCT
    ):
        execution_reasons.append(
            "spread_above_15_pct"
        )

    liquidity_eligible = (
        not liquidity_reasons
    )

    execution_eligible = (
        not execution_reasons
    )

    return {
        "source_eligible": True,
        "liquidity_eligible": (
            liquidity_eligible
        ),
        "execution_eligible": (
            execution_eligible
        ),
        "trade_quality_eligible": (
            liquidity_eligible
            and execution_eligible
        ),
        "liquidity_reasons": (
            liquidity_reasons
        ),
        "execution_reasons": (
            execution_reasons
        ),
    }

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
        _source_filter(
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

    retained_rows = []
    liquidity_reason_counts: Counter[str] = Counter()
    execution_reason_counts: Counter[str] = Counter()
    liquidity_eligible_count = 0
    execution_eligible_count = 0
    trade_quality_eligible_count = 0

    for record in final_records:
        quality = _quality_profile(
            record
        )

        output_row = dict(
            record["row"]
        )
        output_row.update(
            quality
        )
        retained_rows.append(
            output_row
        )

        if quality[
            "liquidity_eligible"
        ]:
            liquidity_eligible_count += 1

        if quality[
            "execution_eligible"
        ]:
            execution_eligible_count += 1

        if quality[
            "trade_quality_eligible"
        ]:
            trade_quality_eligible_count += 1

        liquidity_reason_counts.update(
            quality[
                "liquidity_reasons"
            ]
        )

        execution_reason_counts.update(
            quality[
                "execution_reasons"
            ]
        )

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
        # Legacy names are retained for audit compatibility.  In v2 they
        # represent structural source/integrity filters, not trade-quality
        # eligibility gates.
        "hard_filter_semantics": (
            "source_structural_and_exact_quote_integrity_only"
        ),
        "hard_filter_pass_count": len(
            eligible
        ),
        "hard_filter_rejection_counts": (
            rejection_counts
        ),
        "source_filter_pass_count": len(
            eligible
        ),
        "source_filter_rejection_counts": (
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
        "liquidity_eligible_count": (
            liquidity_eligible_count
        ),
        "liquidity_ineligible_count": (
            len(retained_rows)
            - liquidity_eligible_count
        ),
        "execution_eligible_count": (
            execution_eligible_count
        ),
        "execution_ineligible_count": (
            len(retained_rows)
            - execution_eligible_count
        ),
        "trade_quality_eligible_count": (
            trade_quality_eligible_count
        ),
        "liquidity_reason_counts": dict(
            sorted(
                liquidity_reason_counts.items()
            )
        ),
        "execution_reason_counts": dict(
            sorted(
                execution_reason_counts.items()
            )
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


def number_or_none(value):
    if value is None:
        return None

    try:
        number = float(value)
    except Exception:
        return None

    if not math.isfinite(number):
        return None

    return number


def build_quote_history_shortlist(
    option_rows: list[dict[str, Any]],
    *,
    bundle: dict[str, Any],
    general_limit: int,
    requirement_limit: int,
    total_limit: int,
    multiplier: int = 4,
) -> tuple[
    list[dict[str, Any]],
    dict[str, Any],
]:
    if not option_rows:
        return [], {
            "source_row_count": 0,
            "shortlisted_row_count": 0,
            "shortlist_multiplier": multiplier,
            "state": "no_source_rows",
        }

    provisional_rows = []

    for source_row in option_rows:
        row = dict(
            source_row
        )

        anchor = number_or_none(
            row.get("last")
        )

        if anchor is None or anchor <= 0:
            anchor = 1.0

        synthetic_spread = max(
            0.01,
            anchor * 0.01,
        )

        synthetic_bid = max(
            0.01,
            anchor
            - synthetic_spread / 2.0,
        )

        synthetic_ask = (
            synthetic_bid
            + synthetic_spread
        )

        synthetic_mid = (
            synthetic_bid
            + synthetic_ask
        ) / 2.0

        row.update({
            "bid": synthetic_bid,
            "ask": synthetic_ask,
            "bid_size": 1.0,
            "ask_size": 1.0,
            "mid": synthetic_mid,
            "mid_price": synthetic_mid,
            "spread": synthetic_spread,
            "spread_pct": (
                synthetic_spread
                / synthetic_mid
            ),
            "quote_complete": True,
        })

        provisional_rows.append(
            row
        )

    expanded_general_limit = max(
        general_limit,
        general_limit * multiplier,
    )

    expanded_requirement_limit = max(
        requirement_limit,
        requirement_limit * multiplier,
    )

    expanded_total_limit = max(
        total_limit,
        total_limit * multiplier,
    )

    provisional_result = retain_option_rows(
        provisional_rows,
        bundle=bundle,
        general_limit=(
            expanded_general_limit
        ),
        requirement_limit=(
            expanded_requirement_limit
        ),
        total_limit=(
            expanded_total_limit
        ),
    )

    selected_symbols = {
        str(
            row.get(
                "option_symbol"
            )
            or row.get(
                "contract_symbol"
            )
            or ""
        )
        for row
        in provisional_result[
            "retained_rows"
        ]
    }

    shortlisted_rows = [
        row
        for row in option_rows
        if str(
            row.get(
                "option_symbol"
            )
            or row.get(
                "contract_symbol"
            )
            or ""
        )
        in selected_symbols
    ]

    return shortlisted_rows, {
        "source_row_count": len(
            option_rows
        ),
        "shortlisted_row_count": len(
            shortlisted_rows
        ),
        "shortlist_multiplier": multiplier,
        "expanded_limits": {
            "general_limit": (
                expanded_general_limit
            ),
            "requirement_limit": (
                expanded_requirement_limit
            ),
            "total_limit": (
                expanded_total_limit
            ),
        },
        "provisional_retention_manifest": (
            provisional_result[
                "manifest"
            ]
        ),
        "state": (
            "ready"
            if shortlisted_rows
            else "no_rows_survived_structural_shortlist"
        ),
    }
# SIGNALFORGE_ORIGINAL_RETENTION_POLICY_END


class SignalForgeDailyBacktestExport(QCAlgorithm):

    def Initialize(self):
        target = datetime.strptime(
            RUN_DATE,
            "%Y-%m-%d",
        )

        self.SetStartDate(
            target.year,
            target.month,
            target.day,
        )
        self.SetEndDate(
            target.year,
            target.month,
            target.day,
        )
        self.SetCash(100000)

        try:
            self.SetTimeZone(
                TimeZones.NewYork
            )
        except Exception:
            pass

        try:
            self.Settings.DailyPreciseEndTime = True
        except Exception:
            pass

        try:
            self.UniverseSettings.Asynchronous = True
        except Exception:
            pass

        self._equities = {}
        self._option_roots = {}
        self._market = {}
        self._chain_rows = {}
        self._contract_symbols = {}
        self._chain_observation_counts = Counter()
        self._chain_snapshot_times = {}
        self._chain_snapshot_counts = Counter()
        self._preclose_chain_event_counts = Counter()
        self._equity_subscription_errors = {}
        self._option_subscription_errors = {}
        self._errors = []
        self._exported = False

        for ticker in SYMBOLS:
            try:
                equity = self.AddEquity(
                    ticker,
                    Resolution.Daily,
                )
            except Exception as exc:
                self._equity_subscription_errors[ticker] = [
                    type(exc).__name__ + ": " + str(exc)
                ]
                continue

            try:
                equity.SetDataNormalizationMode(
                    DataNormalizationMode.Raw
                )
            except Exception:
                pass

            self._equities[ticker] = equity.Symbol
            option = None
            option_errors = []

            for option_target in (
                equity.Symbol,
                ticker,
            ):
                try:
                    option = self.AddOption(
                        option_target,
                        Resolution.Hour,
                    )
                    break
                except Exception as exc:
                    option_errors.append(
                        type(exc).__name__ + ": " + str(exc)
                    )

            if option is None:
                self._option_subscription_errors[ticker] = option_errors
                continue

            option.SetFilter(
                lambda universe: (
                    universe
                    .IncludeWeeklys()
                    .Expiration(
                        MIN_DTE,
                        MAX_DTE,
                    )
                    .Strikes(-20, 20)
                )
            )

            if option_errors:
                self._option_subscription_errors[ticker] = option_errors

            self._option_roots[
                str(option.Symbol)
            ] = ticker

        self.SetRuntimeStatistic(
            "SignalForgeDailyExport",
            "collecting",
        )

    def OnData(self, data):
        self._capture_market_bars(data)
        self._capture_option_chains(data)

    def OnEndOfAlgorithm(self):
        if self._exported:
            return

        self._exported = True

        try:
            self._build_and_store_export()
            self.SetRuntimeStatistic(
                "SignalForgeDailyExport",
                "stored",
            )
        except Exception as exc:
            self._errors.append(
                type(exc).__name__
                + ": "
                + str(exc)
            )
            self.SetRuntimeStatistic(
                "SignalForgeDailyExport",
                "failed",
            )
            self.Debug(
                "SignalForge daily export failed: "
                + str(exc)
            )
            raise

    def _capture_market_bars(self, data):
        bars = getattr(
            data,
            "Bars",
            None,
        )

        if bars is None:
            return

        for ticker, symbol in (
            self._equities.items()
        ):
            bar = None

            try:
                if bars.ContainsKey(symbol):
                    bar = bars[symbol]
            except Exception:
                try:
                    bar = bars.get(symbol)
                except Exception:
                    bar = None

            if bar is None:
                continue

            open_price = self._safe_float(
                getattr(bar, "Open", None)
            )
            high_price = self._safe_float(
                getattr(bar, "High", None)
            )
            low_price = self._safe_float(
                getattr(bar, "Low", None)
            )
            close_price = self._safe_float(
                getattr(bar, "Close", None)
            )
            volume = self._safe_float(
                getattr(bar, "Volume", None)
            )

            if (
                open_price is None
                or high_price is None
                or low_price is None
                or close_price is None
            ):
                continue

            current = self._market.get(
                ticker
            )

            if current is None:
                current = {
                    "date": RUN_DATE,
                    "symbol": ticker,
                    "open": open_price,
                    "high": high_price,
                    "low": low_price,
                    "close": close_price,
                    "volume": (
                        volume
                        if volume is not None
                        else 0.0
                    ),
                    "source": (
                        "quantconnect_backtest_daily_tradebar"
                    ),
                }
                self._market[ticker] = current
                continue

            current["high"] = max(
                float(current["high"]),
                high_price,
            )
            current["low"] = min(
                float(current["low"]),
                low_price,
            )
            current["close"] = close_price
            current["volume"] = (
                float(current["volume"])
                + (
                    volume
                    if volume is not None
                    else 0.0
                )
            )

    def _capture_option_chains(self, data):
        chains = getattr(
            data,
            "OptionChains",
            None,
        )

        snapshot_time = self.Time
        is_close_snapshot = (
            snapshot_time.hour > OPTION_CHAIN_CAPTURE_HOUR
            or (
                snapshot_time.hour == OPTION_CHAIN_CAPTURE_HOUR
                and snapshot_time.minute >= OPTION_CHAIN_CAPTURE_MINUTE
            )
        )

        for chain in self._iter_values(
            chains
        ):
            ticker = self._chain_ticker(
                chain
            )

            if ticker not in SYMBOLS:
                continue

            if not is_close_snapshot:
                self._preclose_chain_event_counts[ticker] += 1
                continue

            previous_snapshot = self._chain_snapshot_times.get(
                ticker
            )

            if (
                previous_snapshot is not None
                and snapshot_time <= previous_snapshot
            ):
                continue

            # The final close snapshot is authoritative.  Clear any earlier
            # snapshot for this symbol so expired/missing contracts cannot
            # leak forward from a prior hourly event.
            stale_keys = [
                exact_key
                for exact_key, row in self._chain_rows.items()
                if str(
                    row.get("underlying_symbol") or ""
                ).upper() == ticker
            ]

            for exact_key in stale_keys:
                self._chain_rows.pop(exact_key, None)
                self._contract_symbols.pop(exact_key, None)

            self._chain_observation_counts[ticker] = 0
            self._chain_snapshot_times[ticker] = snapshot_time
            self._chain_snapshot_counts[ticker] += 1

            underlying_price = self._safe_float(
                getattr(
                    getattr(
                        chain,
                        "Underlying",
                        None,
                    ),
                    "Price",
                    None,
                )
            )

            for contract in self._iter_values(
                getattr(
                    chain,
                    "Contracts",
                    chain,
                )
            ):
                row = self._chain_contract_row(
                    ticker=ticker,
                    contract=contract,
                    underlying_price=(
                        underlying_price
                    ),
                )

                if row is None:
                    continue

                exact_key = row["exact_key"]
                self._chain_rows[
                    exact_key
                ] = row
                self._contract_symbols[
                    exact_key
                ] = contract.Symbol
                self._chain_observation_counts[
                    ticker
                ] += 1

    def _chain_ticker(self, chain):
        underlying = getattr(
            chain,
            "Underlying",
            None,
        )
        symbol = getattr(
            underlying,
            "Symbol",
            None,
        )
        value = str(
            getattr(
                symbol,
                "Value",
                "",
            )
            or ""
        ).strip().upper()

        if value:
            return value

        root = str(
            getattr(
                chain,
                "Symbol",
                "",
            )
            or ""
        )

        return self._option_roots.get(
            root,
            "",
        )

    def _chain_contract_row(
        self,
        *,
        ticker,
        contract,
        underlying_price,
    ):
        symbol = getattr(
            contract,
            "Symbol",
            None,
        )

        if symbol is None:
            return None

        sid = getattr(
            symbol,
            "ID",
            None,
        )

        expiration_value = getattr(
            contract,
            "Expiry",
            None,
        )

        if expiration_value is None:
            expiration_value = getattr(
                sid,
                "Date",
                None,
            )

        expiration = self._date_text(
            expiration_value
        )

        if not expiration:
            return None

        try:
            dte = (
                datetime.strptime(
                    expiration,
                    "%Y-%m-%d",
                ).date()
                - datetime.strptime(
                    RUN_DATE,
                    "%Y-%m-%d",
                ).date()
            ).days
        except Exception:
            return None

        strike = self._safe_float(
            getattr(
                contract,
                "Strike",
                None,
            )
        )

        if strike is None:
            strike = self._safe_float(
                getattr(
                    sid,
                    "StrikePrice",
                    None,
                )
            )

        if strike is None or strike <= 0:
            return None

        right = self._right_text(
            getattr(
                contract,
                "Right",
                getattr(
                    sid,
                    "OptionRight",
                    None,
                ),
            )
        )

        if right not in (
            "call",
            "put",
        ):
            return None

        if (
            underlying_price is None
            or underlying_price <= 0
        ):
            underlying_symbol = (
                self._equities.get(ticker)
            )

            if underlying_symbol is not None:
                security = self.Securities[
                    underlying_symbol
                ]
                underlying_price = (
                    self._safe_float(
                        security.Price
                    )
                )

        moneyness = None
        log_moneyness = None

        if (
            underlying_price is not None
            and underlying_price > 0
        ):
            moneyness = (
                strike
                / underlying_price
            )

            if moneyness > 0:
                log_moneyness = math.log(
                    moneyness
                )

        greeks = getattr(
            contract,
            "Greeks",
            None,
        )

        delta = self._safe_float(
            getattr(
                greeks,
                "Delta",
                None,
            )
        )
        gamma = self._safe_float(
            getattr(
                greeks,
                "Gamma",
                None,
            )
        )
        theta = self._safe_float(
            getattr(
                greeks,
                "Theta",
                None,
            )
        )
        vega = self._safe_float(
            getattr(
                greeks,
                "Vega",
                None,
            )
        )
        rho = self._safe_float(
            getattr(
                greeks,
                "Rho",
                None,
            )
        )

        option_symbol = str(symbol)
        exact_key = "|".join([
            ticker,
            RUN_DATE,
            option_symbol,
            expiration,
            self._strike_text(strike),
            right,
        ])

        chain_bid = self._safe_float(
            getattr(
                contract,
                "BidPrice",
                None,
            )
        )
        chain_ask = self._safe_float(
            getattr(
                contract,
                "AskPrice",
                None,
            )
        )

        chain_mid = None
        chain_spread = None
        chain_spread_pct = None

        if (
            chain_bid is not None
            and chain_ask is not None
            and chain_bid >= 0
            and chain_ask > 0
            and chain_ask >= chain_bid
        ):
            chain_mid = (
                chain_bid + chain_ask
            ) / 2.0
            chain_spread = (
                chain_ask - chain_bid
            )

            if chain_mid > 0:
                chain_spread_pct = (
                    chain_spread
                    / chain_mid
                )

        return {
            "date": RUN_DATE,
            "quote_date": RUN_DATE,
            "underlying_symbol": ticker,
            "contract_symbol": option_symbol,
            "option_symbol": option_symbol,
            "expiration": expiration,
            "dte": dte,
            "right": right,
            "strike": strike,
            "underlying_price": (
                underlying_price
            ),
            "bid": chain_bid,
            "ask": chain_ask,
            "bid_size": None,
            "ask_size": None,
            "last": self._safe_float(
                getattr(
                    contract,
                    "LastPrice",
                    None,
                )
            ),
            "mid": chain_mid,
            "mid_price": chain_mid,
            "spread": chain_spread,
            "spread_pct": (
                chain_spread_pct
            ),
            "volume": self._safe_float(
                getattr(
                    contract,
                    "Volume",
                    None,
                )
            ),
            "open_interest": (
                self._safe_float(
                    getattr(
                        contract,
                        "OpenInterest",
                        None,
                    )
                )
            ),
            "implied_volatility": (
                self._safe_float(
                    getattr(
                        contract,
                        "ImpliedVolatility",
                        None,
                    )
                )
            ),
            "delta": delta,
            "abs_delta": (
                abs(delta)
                if delta is not None
                else None
            ),
            "gamma": gamma,
            "theta": theta,
            "vega": vega,
            "rho": rho,
            "is_call": right == "call",
            "is_put": right == "put",
            "moneyness": moneyness,
            "log_moneyness": (
                log_moneyness
            ),
            "quote_complete": False,
            "greeks_complete": all(
                value is not None
                for value in (
                    delta,
                    gamma,
                    theta,
                    vega,
                )
            ),
            "open_interest_available": (
                getattr(
                    contract,
                    "OpenInterest",
                    None,
                )
                is not None
            ),
            "volume_available": (
                getattr(
                    contract,
                    "Volume",
                    None,
                )
                is not None
            ),
            "source": (
                "quantconnect_backtest_option_chain"
            ),
            "exact_key": exact_key,
        }

    def _build_and_store_export(self):
        market_rows = self._market_rows()
        (
            shortlisted_rows,
            shortlist_manifests,
        ) = self._quote_history_shortlist_rows()

        resolved_candidate_rows = []

        for row in shortlisted_rows:
            exact_key = row["exact_key"]
            contract_symbol = self._contract_symbols.get(
                exact_key
            )
            resolved = dict(row)

            if contract_symbol is None:
                resolved.update({
                    "bid": None,
                    "ask": None,
                    "bid_size": None,
                    "ask_size": None,
                    "mid": None,
                    "mid_price": None,
                    "spread": None,
                    "spread_pct": None,
                    "quote_complete": False,
                    "quote_resolution_state": (
                        "contract_symbol_missing"
                    ),
                    "execution_reject_reasons": [
                        "contract_symbol_missing"
                    ],
                    "quote_source": (
                        "typed_quote_bar_history"
                    ),
                    "source": (
                        "quantconnect_option_universe_"
                        "without_quote_history"
                    ),
                })
            else:
                quote = self._exact_quote(
                    contract_symbol
                )
                resolved.update(
                    self._quote_update(quote)
                )
                resolved["source"] = (
                    "quantconnect_option_universe_"
                    "plus_quote_bar_history"
                )

            resolved_candidate_rows.append(
                resolved
            )

        shortlist_state_counts = Counter(
            str(
                row.get(
                    "quote_resolution_state"
                )
                or "unknown"
            )
            for row in resolved_candidate_rows
        )

        quote_rows = []
        retention_manifests = {}
        per_symbol_output_counts = {}

        for ticker in SYMBOLS:
            symbol_candidates = [
                row
                for row in resolved_candidate_rows
                if str(
                    row.get(
                        "underlying_symbol"
                    )
                    or ""
                ).upper() == ticker
            ]

            retention_result = retain_option_rows(
                symbol_candidates,
                bundle=self._bundle_for_symbol(
                    ticker
                ),
                general_limit=(
                    GENERAL_RETENTION_LIMIT
                ),
                requirement_limit=(
                    REQUIREMENT_RETENTION_LIMIT
                ),
                total_limit=(
                    TOTAL_RETENTION_LIMIT
                ),
            )

            retained = retention_result[
                "retained_rows"
            ]
            quote_rows.extend(retained)
            retention_manifests[ticker] = (
                retention_result["manifest"]
            )
            per_symbol_output_counts[ticker] = len(
                retained
            )

        quote_rows.sort(
            key=lambda row: (
                str(
                    row.get(
                        "underlying_symbol"
                    )
                    or ""
                ),
                str(row.get("expiration") or ""),
                str(row.get("right") or ""),
                float(row.get("strike") or 0.0),
                str(row.get("option_symbol") or ""),
            )
        )

        universe_rows = [
            {
                "date": row["date"],
                "quote_date": row["quote_date"],
                "underlying_symbol": row[
                    "underlying_symbol"
                ],
                "contract_symbol": row[
                    "contract_symbol"
                ],
                "option_symbol": row[
                    "option_symbol"
                ],
                "expiration": row["expiration"],
                "dte": row["dte"],
                "right": row["right"],
                "strike": row["strike"],
                "underlying_price": row[
                    "underlying_price"
                ],
                "source": row["source"],
                "exact_key": row["exact_key"],
            }
            for row in quote_rows
        ]

        final_state_counts = Counter(
            str(
                row.get(
                    "quote_resolution_state"
                )
                or "unknown"
            )
            for row in quote_rows
        )

        final_incomplete_count = sum(
            not bool(row.get("quote_complete"))
            for row in quote_rows
        )

        exact_keys = sorted(
            str(row["exact_key"])
            for row in quote_rows
        )
        duplicate_count = (
            len(exact_keys)
            - len(set(exact_keys))
        )

        blockers = []

        if len(market_rows) != len(SYMBOLS):
            blockers.append(
                "market_price_symbol_coverage_incomplete"
            )

        if not quote_rows:
            blockers.append(
                "retained_option_rows_empty"
            )

        if duplicate_count:
            blockers.append(
                "duplicate_exact_contract_keys"
            )

        if final_incomplete_count:
            blockers.append(
                "retained_rows_have_incomplete_quotes"
            )

        over_limit_symbols = [
            ticker
            for ticker, count in (
                per_symbol_output_counts.items()
            )
            if count > TOTAL_RETENTION_LIMIT
        ]

        if over_limit_symbols:
            blockers.append(
                "per_symbol_total_retention_limit_exceeded"
            )

        base_key = (
            OBJECT_STORE_ROOT
            + "/"
            + RUN_DATE.replace("-", "")
        )

        payload_rows = {
            "underlying_eod_prices.json": market_rows,
            "option_universe_eod.json": universe_rows,
            "option_quote_eod.json": quote_rows,
        }

        payload_texts = {}
        payload_reports = {}

        for file_name, rows in payload_rows.items():
            encoded, report = self._encode_payload_wrapper(
                key=base_key + "/" + file_name,
                name=file_name,
                rows=rows,
            )
            payload_texts[file_name] = encoded
            payload_reports[file_name] = report

        manifest = {
            "adapter_type": (
                "signalforge_daily_backtest_export"
            ),
            "artifact_type": (
                "signalforge_quantconnect_daily_eod_delta_manifest"
            ),
            "schema_version": (
                "signalforge_daily_backtest_export.v3_eod_snapshot"
            ),
            "is_ready": not blockers,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "warning_count": 0,
            "warnings": [],
            "export_date": RUN_DATE,
            "object_store_base_key": base_key,
            "symbol_count": len(SYMBOLS),
            "symbols": list(SYMBOLS),
            "symbol_reports": [
                {"symbol": symbol}
                for symbol in SYMBOLS
            ],
            "equity_subscription_count": len(
                self._equities
            ),
            "option_subscription_count": len(
                self._option_roots
            ),
            "equity_subscription_errors": dict(
                sorted(
                    self._equity_subscription_errors.items()
                )
            ),
            "option_subscription_errors": dict(
                sorted(
                    self._option_subscription_errors.items()
                )
            ),
            "underlying_eod_price_row_count": len(
                market_rows
            ),
            "option_universe_row_count": len(
                universe_rows
            ),
            "option_quote_row_count": len(
                quote_rows
            ),
            "exact_contract_request_count": len(
                shortlisted_rows
            ),
            "exact_contract_candidate_output_count": len(
                resolved_candidate_rows
            ),
            "exact_contract_output_count": len(
                quote_rows
            ),
            "exact_contract_unique_key_count": len(
                set(exact_keys)
            ),
            "duplicate_exact_key_count": duplicate_count,
            "quote_shortlist_resolution_state_counts": dict(
                sorted(
                    shortlist_state_counts.items()
                )
            ),
            "quote_resolution_state_counts": dict(
                sorted(final_state_counts.items())
            ),
            "invalid_quote_state_counts": {},
            "retained_incomplete_quote_count": (
                final_incomplete_count
            ),
            "exact_key_sha256": hashlib.sha256(
                (
                    "\n".join(exact_keys)
                    + "\n"
                ).encode("utf-8")
            ).hexdigest(),
            "selection_policy": {
                "policy_version": POLICY_VERSION,
                "minimum_dte": SOURCE_DTE_MIN,
                "maximum_dte": SOURCE_DTE_MAX,
                "minimum_moneyness": (
                    SOURCE_MONEYNESS_MIN
                ),
                "maximum_moneyness": (
                    SOURCE_MONEYNESS_MAX
                ),
                "maximum_spread_pct": (
                    QUALITY_MAX_SPREAD_PCT
                ),
                "minimum_open_interest": (
                    QUALITY_MIN_OPEN_INTEREST
                ),
                "minimum_volume": QUALITY_MIN_VOLUME,
                "source_hard_filter_fields": [
                    "valid_contract_identity",
                    "complete_non_crossed_exact_quote",
                    "dte_7_90",
                    "moneyness_080_120",
                    "delta_available",
                    "recognized_option_right",
                ],
                "quality_annotation_fields": [
                    "open_interest_at_least_100",
                    "volume_at_least_1",
                    "spread_at_most_15_pct",
                ],
                "open_interest_is_source_hard_filter": False,
                "volume_is_source_hard_filter": False,
                "spread_is_source_hard_filter": False,
                "general_retention_limit": (
                    GENERAL_RETENTION_LIMIT
                ),
                "requirement_retention_limit": (
                    REQUIREMENT_RETENTION_LIMIT
                ),
                "total_retention_limit": (
                    TOTAL_RETENTION_LIMIT
                ),
                "quote_shortlist_multiplier": (
                    QUOTE_SHORTLIST_MULTIPLIER
                ),
                "expiration_policy": (
                    "retain_requirement_aware_bounded_surface"
                ),
            },
            "per_symbol_retained_counts": dict(
                sorted(
                    per_symbol_output_counts.items()
                )
            ),
            "quote_shortlist_manifests": (
                shortlist_manifests
            ),
            "retention_manifests": (
                retention_manifests
            ),
            "chain_observation_counts": dict(
                sorted(
                    self._chain_observation_counts.items()
                )
            ),
            "payload_reports": payload_reports,
            "acquisition_profile": {
                "profile_version": (
                    "eod_hourly_chain_close_window_quotes_v2_structural_surface"
                ),
                "underlying_resolution": "daily",
                "option_chain_resolution": "hour",
                "option_chain_capture_not_before": (
                    str(OPTION_CHAIN_CAPTURE_HOUR).zfill(2)
                    + ":"
                    + str(OPTION_CHAIN_CAPTURE_MINUTE).zfill(2)
                ),
                "exact_quote_resolution": "minute",
                "exact_quote_window_start": (
                    str(EXACT_QUOTE_WINDOW_START_HOUR).zfill(2)
                    + ":"
                    + str(EXACT_QUOTE_WINDOW_START_MINUTE).zfill(2)
                ),
                "exact_quote_window_end": (
                    str(EXACT_QUOTE_WINDOW_END_HOUR).zfill(2)
                    + ":"
                    + str(EXACT_QUOTE_WINDOW_END_MINUTE).zfill(2)
                ),
                "exact_quote_lookback_minutes": (
                    EXACT_QUOTE_LOOKBACK_MINUTES
                ),
            },
            "chain_snapshot_times": {
                ticker: value.isoformat()
                for ticker, value in sorted(
                    self._chain_snapshot_times.items()
                )
            },
            "chain_snapshot_counts": dict(
                sorted(self._chain_snapshot_counts.items())
            ),
            "preclose_chain_event_counts": dict(
                sorted(self._preclose_chain_event_counts.items())
            ),
            "quote_source": (
                "typed_per_contract_quote_bar_history_close_window"
            ),
            "market_price_source": (
                "backtest_daily_tradebar"
            ),
            "explicit_exclusions": [
                "broker_api_calls",
                "order_routing",
                "order_submission",
                "fills",
                "live_execution",
                "automatic_strategy_changes",
                "automatic_portfolio_actions",
            ],
        }

        payload_texts["manifest.json"] = json.dumps(
            manifest,
            separators=(",", ":"),
            sort_keys=True,
        )

        for file_name in REQUIRED_FILES:
            key = base_key + "/" + file_name
            text = payload_texts[file_name]
            self._store_save_text(key, text)
            readback = self._store_read_text(key)

            if readback != text:
                raise RuntimeError(
                    "Object Store readback mismatch: "
                    + key
                )

        self.Debug(
            "SIGNALFORGE_DAILY_BACKTEST_EXPORT "
            + json.dumps(
                manifest,
                separators=(",", ":"),
                sort_keys=True,
            )
        )

        if blockers:
            raise RuntimeError(
                "Daily pilot export blocked: "
                + ", ".join(blockers)
            )

    def _market_rows(self):
        rows = []

        for ticker in SYMBOLS:
            row = self._market.get(
                ticker
            )

            if row is not None:
                rows.append(
                    dict(row)
                )
                continue

            symbol = self._equities.get(
                ticker
            )

            if symbol is None:
                continue

            start = datetime.strptime(
                RUN_DATE,
                "%Y-%m-%d",
            )
            end = (
                start
                + timedelta(days=1)
            )
            bars = []

            try:
                history = self.History[
                    TradeBar
                ](
                    symbol,
                    start,
                    end,
                    Resolution.Daily,
                )
                bars = list(history)
            except Exception:
                bars = []

            if not bars:
                continue

            bar = bars[-1]

            rows.append({
                "date": RUN_DATE,
                "symbol": ticker,
                "open": self._safe_float(
                    bar.Open
                ),
                "high": self._safe_float(
                    bar.High
                ),
                "low": self._safe_float(
                    bar.Low
                ),
                "close": self._safe_float(
                    bar.Close
                ),
                "volume": self._safe_float(
                    getattr(bar, "Volume", None)
                ),
                "source": (
                    "quantconnect_backtest_daily_tradebar_history_fallback"
                ),
            })

        return rows

    def _bundle_for_symbol(self, ticker):
        return {
            "contract": (
                "dated_symbol_contract_requirement_bundle"
            ),
            "symbol": ticker,
            "decision_date": RUN_DATE,
            "source_boundary": (
                "production_original_exporter_retention_policy"
            ),
            "strategies": [],
            "strategy_contracts": [],
            "retention_requirements": [],
        }

    def _quote_history_shortlist_rows(self):
        grouped = defaultdict(list)

        for row in self._chain_rows.values():
            ticker = str(
                row.get("underlying_symbol")
                or ""
            ).strip().upper()

            if ticker:
                grouped[ticker].append(row)

        shortlisted = []
        manifests = {}

        for ticker in SYMBOLS:
            rows, manifest = (
                build_quote_history_shortlist(
                    grouped.get(ticker, []),
                    bundle=self._bundle_for_symbol(
                        ticker
                    ),
                    general_limit=(
                        GENERAL_RETENTION_LIMIT
                    ),
                    requirement_limit=(
                        REQUIREMENT_RETENTION_LIMIT
                    ),
                    total_limit=(
                        TOTAL_RETENTION_LIMIT
                    ),
                    multiplier=(
                        QUOTE_SHORTLIST_MULTIPLIER
                    ),
                )
            )
            shortlisted.extend(rows)
            manifests[ticker] = manifest

        return shortlisted, manifests

    def _exact_quote(
        self,
        contract_symbol,
    ):
        end = datetime(
            int(RUN_DATE[0:4]),
            int(RUN_DATE[5:7]),
            int(RUN_DATE[8:10]),
            EXACT_QUOTE_WINDOW_END_HOUR,
            EXACT_QUOTE_WINDOW_END_MINUTE,
        )
        start = end - timedelta(
            minutes=EXACT_QUOTE_LOOKBACK_MINUTES
        )

        added_contract = False

        try:
            try:
                self.AddOptionContract(
                    contract_symbol,
                    Resolution.Minute,
                )
                added_contract = True
            except Exception:
                pass

            bars = []

            try:
                history = self.History[
                    QuoteBar
                ](
                    contract_symbol,
                    start,
                    end,
                    Resolution.Minute,
                )

                for bar in history:
                    bars.append(bar)

            except Exception:
                bars = []

            best = None
            best_score = None

            for bar in bars:
                quote = (
                    self._quote_from_bar(
                        bar
                    )
                )
                score = (
                    self._quote_score(
                        quote,
                        bar,
                    )
                )

                if (
                    best is None
                    or score > best_score
                ):
                    best = quote
                    best_score = score

            return best

        finally:
            if added_contract:
                try:
                    self.RemoveSecurity(
                        contract_symbol
                    )
                except Exception:
                    pass

    def _quote_from_bar(self, bar):
        bid = self._component_price(
            getattr(
                bar,
                "Bid",
                None,
            )
        )
        ask = self._component_price(
            getattr(
                bar,
                "Ask",
                None,
            )
        )
        bid_size = self._safe_float(
            getattr(
                bar,
                "LastBidSize",
                None,
            )
        )
        ask_size = self._safe_float(
            getattr(
                bar,
                "LastAskSize",
                None,
            )
        )

        state = (
            "quote_missing"
        )
        reject_reasons = []

        if (
            bid is not None
            and bid < 0
        ):
            reject_reasons.append(
                "negative_bid"
            )

        if (
            ask is not None
            and ask <= 0
        ):
            reject_reasons.append(
                "nonpositive_ask"
            )

        if (
            bid is not None
            and ask is not None
            and ask < bid
        ):
            reject_reasons.append(
                "crossed_quote"
            )

        if (
            bid is not None
            and ask is not None
            and bid == ask
            and (
                bid_size is None
                or bid_size <= 0
            )
            and (
                ask_size is None
                or ask_size <= 0
            )
        ):
            reject_reasons.append(
                "zero_size_locked_quote"
            )

        if reject_reasons:
            state = "invalid_quote_values"
        elif (
            bid is not None
            and ask is not None
        ):
            state = "quote_found"
        elif ask is not None:
            state = "ask_only"
        elif bid is not None:
            state = "bid_only"

        return {
            "bid": bid,
            "ask": ask,
            "bid_size": bid_size,
            "ask_size": ask_size,
            "state": state,
            "reject_reasons": (
                reject_reasons
            ),
        }

    def _quote_score(
        self,
        quote,
        bar,
    ):
        quality = {
            "quote_found": 4,
            "ask_only": 3,
            "bid_only": 2,
            "quote_missing": 1,
            "invalid_quote_values": 0,
        }.get(
            quote["state"],
            0,
        )

        timestamp = getattr(
            bar,
            "EndTime",
            getattr(
                bar,
                "Time",
                datetime.min,
            ),
        )

        return (
            quality,
            timestamp,
        )

    def _quote_update(self, quote):
        if quote is None:
            return {
                "bid": None,
                "ask": None,
                "bid_size": None,
                "ask_size": None,
                "mid": None,
                "mid_price": None,
                "spread": None,
                "spread_pct": None,
                "quote_complete": False,
                "quote_resolution_state": (
                    "quote_history_empty"
                ),
                "execution_reject_reasons": [
                    "quote_history_empty"
                ],
                "quote_source": (
                    "typed_quote_bar_history"
                ),
            }

        bid = quote["bid"]
        ask = quote["ask"]
        state = quote["state"]
        mid = None
        spread = None
        spread_pct = None

        if state == "quote_found":
            mid = (bid + ask) / 2.0
            spread = ask - bid

            if mid > 0:
                spread_pct = (
                    spread / mid
                )

        return {
            "bid": bid,
            "ask": ask,
            "bid_size": (
                quote["bid_size"]
            ),
            "ask_size": (
                quote["ask_size"]
            ),
            "mid": mid,
            "mid_price": mid,
            "spread": spread,
            "spread_pct": spread_pct,
            "quote_complete": (
                state == "quote_found"
            ),
            "quote_resolution_state": (
                state
            ),
            "execution_reject_reasons": (
                quote[
                    "reject_reasons"
                ]
            ),
            "quote_source": (
                "typed_quote_bar_history"
            ),
        }

    def _component_price(
        self,
        component,
    ):
        if component is None:
            return None

        for attribute in (
            "Close",
            "Value",
            "Price",
            "Open",
            "High",
            "Low",
        ):
            value = self._safe_float(
                getattr(
                    component,
                    attribute,
                    None,
                )
            )

            if value is not None:
                return value

        return None

    def _encode_payload_wrapper(
        self,
        *,
        key,
        name,
        rows,
    ):
        raw_text = "".join(
            json.dumps(
                row,
                separators=(",", ":"),
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in rows
        )
        raw_bytes = raw_text.encode(
            "utf-8"
        )
        compressed = gzip.compress(
            raw_bytes
        )
        payload_b64 = (
            base64.b64encode(
                compressed
            ).decode("ascii")
        )

        wrapper = {
            "artifact_type": (
                "signalforge_daily_eod_delta_payload"
            ),
            "encoding": (
                "jsonl+gzip+base64"
            ),
            "name": name,
            "key": key,
            "row_count": len(rows),
            "raw_bytes": len(
                raw_bytes
            ),
            "gzip_bytes": len(
                compressed
            ),
            "payload_b64": (
                payload_b64
            ),
        }

        encoded = json.dumps(
            wrapper,
            separators=(",", ":"),
            sort_keys=True,
        )

        return encoded, {
            "name": name,
            "key": key,
            "row_count": len(rows),
            "raw_bytes": len(
                raw_bytes
            ),
            "gzip_bytes": len(
                compressed
            ),
            "wrapper_bytes": len(
                encoded.encode("utf-8")
            ),
            "wrapper_sha256": (
                hashlib.sha256(
                    encoded.encode(
                        "utf-8"
                    )
                ).hexdigest()
            ),
        }

    def _store_save_text(
        self,
        key,
        value,
    ):
        errors = []

        for method_name in (
            "Save",
            "save",
            "SaveString",
            "save_string",
        ):
            method = getattr(
                self.ObjectStore,
                method_name,
                None,
            )

            if method is None:
                continue

            try:
                result = method(
                    key,
                    value,
                )

                if result is False:
                    raise RuntimeError(
                        "Object Store save returned false."
                    )

                return
            except Exception as exc:
                errors.append(
                    method_name
                    + ":"
                    + repr(exc)
                )

        raise RuntimeError(
            "Unable to save "
            + key
            + ": "
            + " | ".join(errors)
        )

    def _store_read_text(
        self,
        key,
    ):
        errors = []

        for method_name in (
            "Read",
            "read",
            "ReadString",
            "read_string",
        ):
            method = getattr(
                self.ObjectStore,
                method_name,
                None,
            )

            if method is None:
                continue

            try:
                value = method(key)

                if isinstance(
                    value,
                    bytes,
                ):
                    return value.decode(
                        "utf-8"
                    )

                return str(value)
            except Exception as exc:
                errors.append(
                    method_name
                    + ":"
                    + repr(exc)
                )

        raise RuntimeError(
            "Unable to read "
            + key
            + ": "
            + " | ".join(errors)
        )

    def _iter_values(
        self,
        value,
    ):
        if value is None:
            return []

        values = getattr(
            value,
            "Values",
            None,
        )

        if values is not None:
            try:
                return list(values)
            except Exception:
                pass

        try:
            return list(
                value.values()
            )
        except Exception:
            pass

        try:
            return list(value)
        except Exception:
            return []

    def _right_text(
        self,
        value,
    ):
        text = str(
            value or ""
        ).strip().lower()

        if (
            text in (
                "call",
                "c",
                "0",
            )
            or text.endswith(
                ".call"
            )
        ):
            return "call"

        if (
            text in (
                "put",
                "p",
                "1",
            )
            or text.endswith(
                ".put"
            )
        ):
            return "put"

        return None

    def _date_text(
        self,
        value,
    ):
        if value is None:
            return None

        try:
            return value.date().isoformat()
        except Exception:
            pass

        text = str(value)[:10]

        try:
            datetime.strptime(
                text,
                "%Y-%m-%d",
            )
            return text
        except Exception:
            return None

    def _strike_text(
        self,
        value,
    ):
        text = (
            ("%.8f" % float(value))
            .rstrip("0")
            .rstrip(".")
        )

        return text or "0"

    def _safe_float(
        self,
        value,
    ):
        if value is None:
            return None

        try:
            number = float(value)
        except Exception:
            return None

        if not math.isfinite(number):
            return None

        return number
"""


RESEARCH_TEMPLATE = r"""
from AlgorithmImports import *
from QuantConnect.Research import QuantBook
from IPython.display import HTML, display

import base64
import gzip
import hashlib
import html
import json
from datetime import datetime, timezone


RUN_DATES = __RUN_DATES__
OBJECT_STORE_ROOT = __OBJECT_STORE_ROOT__
TRANSPORT_CHUNK_SIZE = 50000

REQUIRED_FILES = [
    "underlying_eod_prices.json",
    "option_universe_eod.json",
    "option_quote_eod.json",
    "manifest.json",
]


def store_read_text(store, key):
    errors = []

    for method_name in (
        "read",
        "Read",
        "read_string",
        "ReadString",
    ):
        method = getattr(
            store,
            method_name,
            None,
        )

        if method is None:
            continue

        try:
            value = method(key)

            if isinstance(value, bytes):
                value = value.decode("utf-8")

            return str(value)
        except Exception as exc:
            errors.append(
                method_name
                + ":"
                + repr(exc)
            )

    raise RuntimeError(
        "Unable to read "
        + key
        + ": "
        + " | ".join(errors)
    )


def build_transport_lines(*, base_key, records):
    raw_text = (
        "\n".join(
            json.dumps(
                row,
                separators=(",", ":"),
                sort_keys=True,
            )
            for row in records
        )
        + "\n"
    )
    raw_bytes = raw_text.encode("utf-8")
    compressed = gzip.compress(raw_bytes)
    encoded = base64.b64encode(
        compressed
    ).decode("ascii")
    raw_sha = hashlib.sha256(
        raw_bytes
    ).hexdigest()
    compressed_sha = hashlib.sha256(
        compressed
    ).hexdigest()
    chunks = [
        encoded[
            offset:
            offset + TRANSPORT_CHUNK_SIZE
        ]
        for offset in range(
            0,
            len(encoded),
            TRANSPORT_CHUNK_SIZE,
        )
    ]
    export_id = (
        "signalforge_daily_backtest_transport_"
        + datetime.now(
            timezone.utc
        ).strftime("%Y%m%d_%H%M%S")
    )
    lines = ["SF_CHUNK_JSONL_BEGIN"]

    for index, chunk in enumerate(chunks):
        lines.append(json.dumps(
            {
                "adapter_type": (
                    "qc_research_export_copy_chunk"
                ),
                "artifact_type": (
                    "signalforge_qc_research_export_copy_chunk"
                ),
                "chunk_count": len(chunks),
                "chunk_index": index,
                "chunk_size": TRANSPORT_CHUNK_SIZE,
                "compressed_sha256": compressed_sha,
                "encoding": "gzip+base64",
                "export_filename": (
                    "latest_chunk_export.txt"
                ),
                "export_id": export_id,
                "export_sha256": raw_sha,
                "payload_b64_chunk": chunk,
                "source_base_key": base_key,
                "source_files": REQUIRED_FILES,
            },
            separators=(",", ":"),
            sort_keys=True,
        ))

    lines.append("SF_CHUNK_JSONL_END")

    return lines, {
        "base_key": base_key,
        "chunk_count": len(chunks),
        "raw_bytes": len(raw_bytes),
        "gzip_bytes": len(compressed),
        "export_sha256": raw_sha,
        "compressed_sha256": compressed_sha,
    }


qb = QuantBook()
store = qb.object_store

output_lines = [
    "SF_BATCH_JSONL_BEGIN",
    (
        "SF_BATCH_MANIFEST "
        + json.dumps(
            {
                "artifact_type": (
                    "signalforge_qc_research_daily_eod_batch"
                ),
                "batch_size": len(RUN_DATES),
                "run_dates": RUN_DATES,
                "source_phase": (
                    "quantconnect_backtest_object_store"
                ),
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    ),
]

transport_reports = []

for run_date in RUN_DATES:
    base_key = (
        OBJECT_STORE_ROOT
        + "/"
        + run_date.replace("-", "")
    )
    output_lines.append(
        "SF_BATCH_DATE_BEGIN "
        + run_date
    )
    records = []

    for file_name in REQUIRED_FILES:
        key = base_key + "/" + file_name
        raw_text = store_read_text(
            store,
            key,
        )
        records.append({
            "adapter_type": (
                "qc_objectstore_raw_file_copy"
            ),
            "artifact_type": (
                "signalforge_qc_objectstore_raw_file_copy"
            ),
            "base_key": base_key,
            "file_name": file_name,
            "key": key,
            "exists": True,
            "raw_text": raw_text,
            "raw_text_sha256": hashlib.sha256(
                raw_text.encode("utf-8")
            ).hexdigest(),
            "error": None,
        })

    transport_lines, transport_report = (
        build_transport_lines(
            base_key=base_key,
            records=records,
        )
    )
    output_lines.extend(transport_lines)
    output_lines.append(
        "SF_BATCH_DATE_END "
        + run_date
    )
    transport_reports.append(
        transport_report
    )

output_lines.append("SF_BATCH_JSONL_END")
export_text = "\n".join(output_lines)

display(
    HTML(
        "<div>"
        "<p><strong>SignalForge Research transport</strong></p>"
        "<p>Click inside the box, press Ctrl+A, then Ctrl+C.</p>"
        "<textarea style=\"width:100%;height:520px;"
        "font-family:monospace;white-space:pre;\">"
        + html.escape(export_text)
        + "</textarea></div>"
    )
)

{
    "is_ready": True,
    "run_dates": RUN_DATES,
    "source_file_count": (
        len(RUN_DATES)
        * len(REQUIRED_FILES)
    ),
    "transport_reports": transport_reports,
}
"""


def normalize_date(value: str) -> str:
    text = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as error:
        raise RuntimeError(
            f"Invalid date {value!r}; expected YYYY-MM-DD."
        ) from error


def normalize_symbols(values: list[str] | None) -> list[str]:
    raw = list(values or DEFAULT_SYMBOLS)
    result: list[str] = []
    seen: set[str] = set()

    for value in raw:
        symbol = str(value or "").strip().upper()
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        result.append(symbol)

    if not result:
        raise RuntimeError("At least one symbol is required.")

    return result


def render(
    template: str,
    *,
    replacements: dict[str, Any],
) -> str:
    source = template

    for token, value in replacements.items():
        count = source.count(token)
        if count != 1:
            raise RuntimeError(
                f"Expected exactly one {token}; found {count}."
            )
        source = source.replace(
            token,
            repr(value),
        )

    ast.parse(source)
    return source.lstrip()



QC_CLOUD_MAIN_PY_MAX_BYTES = 40000


def build_quantconnect_clipboard_bootstrap(
    source: str,
) -> str:
    """Return a single-file QC bootstrap below the cloud editor limit."""
    ast.parse(source)

    compressed = gzip.compress(
        source.encode("utf-8"),
        compresslevel=9,
        mtime=0,
    )
    payload = base64.b64encode(
        compressed
    ).decode("ascii")

    bootstrap = (
        "import base64,gzip\n"
        "exec(gzip.decompress(base64.b64decode("
        + repr(payload)
        + ")).decode('utf-8'),globals())\n"
    )

    ast.parse(bootstrap)

    if len(bootstrap.encode("utf-8")) > QC_CLOUD_MAIN_PY_MAX_BYTES:
        raise RuntimeError(
            "Generated QuantConnect clipboard script exceeds "
            f"{QC_CLOUD_MAIN_PY_MAX_BYTES} bytes."
        )

    decoded = gzip.decompress(
        base64.b64decode(payload)
    ).decode("utf-8")

    if decoded != source:
        raise RuntimeError(
            "QuantConnect clipboard bootstrap round-trip mismatch."
        )

    return bootstrap


def sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_exact_quote_template(
    path: Path,
) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(path)

    if (
        path.name
        != "signalforge_option_quote_backfill_algorithm_template.py"
    ):
        raise RuntimeError(
            "Unexpected exact quote template filename: "
            + path.name
        )

    source = path.read_text(
        encoding="utf-8-sig"
    )

    try:
        ast.parse(
            source,
            filename=str(path),
        )
    except SyntaxError as exc:
        raise RuntimeError(
            "Exact quote template is not valid Python."
        ) from exc

    if "QuoteBar" not in source:
        raise RuntimeError(
            "Exact quote template does not contain "
            "typed QuoteBar acquisition logic."
        )

    return {
        "is_ready": True,
        "path": str(path),
        "sha256": sha256_path(path),
        "option_quote_export_mode": (
            "exact_contract_quote_bar_history_v2"
        ),
        "validation_basis": [
            "canonical_template_filename",
            "python_syntax",
            "typed_QuoteBar_marker",
            "sha256_pin",
        ],
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Generate the production QuantConnect "
            "backtest-to-Research daily EOD export package."
        )
    )
    parser.add_argument("--run-date", required=True)
    parser.add_argument(
        "--universe-yaml",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--exact-quote-template",
        type=Path,
        default=(
            Path(__file__).resolve().parent
            / "signalforge_option_quote_backfill_algorithm_template.py"
        ),
    )
    parser.add_argument(
        "--symbol",
        action="append",
        dest="symbols",
    )
    parser.add_argument(
        "--object-store-root",
        default=DEFAULT_OBJECT_STORE_ROOT,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()

    run_date = normalize_date(args.run_date)
    universe_path = args.universe_yaml.resolve()
    exact_quote_template_path = (
        args.exact_quote_template.resolve()
    )

    if not universe_path.exists():
        raise FileNotFoundError(universe_path)

    if not exact_quote_template_path.exists():
        raise FileNotFoundError(
            exact_quote_template_path
        )

    exact_quote_template = (
        validate_exact_quote_template(
            exact_quote_template_path
        )
    )

    universe_report = load_ingestion_universe(universe_path)
    symbols = (
        normalize_symbols(args.symbols)
        if args.symbols
        else normalize_symbols(universe_report.get("symbols"))
    )
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    backtest_path = (
        output_dir
        / "latest_backtest_export.py"
    )
    expanded_backtest_path = (
        output_dir
        / "latest_backtest_export.expanded.py"
    )
    research_path = (
        output_dir
        / "latest_research_transport.py"
    )
    manifest_path = (
        output_dir
        / "latest_backtest_research_generation_manifest.json"
    )

    expanded_backtest_source = render(
        BACKTEST_TEMPLATE,
        replacements={
            "__RUN_DATE__": run_date,
            "__SYMBOLS__": symbols,
            "__OBJECT_STORE_ROOT__": (
                args.object_store_root
            ),
        },
    )
    backtest_source = build_quantconnect_clipboard_bootstrap(
        expanded_backtest_source
    )
    research_source = render(
        RESEARCH_TEMPLATE,
        replacements={
            "__RUN_DATES__": [run_date],
            "__OBJECT_STORE_ROOT__": (
                args.object_store_root
            ),
        },
    )

    backtest_path.write_text(
        backtest_source,
        encoding="utf-8",
    )
    expanded_backtest_path.write_text(
        expanded_backtest_source,
        encoding="utf-8",
    )
    research_path.write_text(
        research_source,
        encoding="utf-8",
    )

    manifest = {
        "adapter_type": (
            "signalforge_daily_backtest_research_generator"
        ),
        "artifact_type": (
            "signalforge_daily_backtest_research_package"
        ),
        "is_ready": True,
        "run_date": run_date,
        "symbols": symbols,
        "symbol_count": len(symbols),
        "universe_yaml": str(universe_path),
        "universe_yaml_sha256": sha256_path(universe_path),
        "option_quote_export_mode": (
            exact_quote_template[
                "option_quote_export_mode"
            ]
        ),
        "exact_quote_template": (
            exact_quote_template["path"]
        ),
        "exact_quote_template_sha256": (
            exact_quote_template["sha256"]
        ),
        "exact_quote_template_validation": (
            exact_quote_template
        ),
        "ingestion_groups": universe_report.get("ingestion_groups", []),
        "ingestion_group_count": universe_report.get("ingestion_group_count"),
        "raw_symbol_membership_count": universe_report.get("raw_symbol_membership_count"),
        "duplicate_membership_symbol_count": universe_report.get("duplicate_membership_symbol_count"),
        "contract_requirement_mode": (
            "broad_surface_pre_strategy_decision_empty_requirements"
        ),
        "contract_requirement_reason": (
            "daily_market_and_option_acquisition_precedes_same-day_strategy_selection"
        ),
        "source_coverage_policy": (
            "retain_structural_surface_and_annotate_trade_quality"
        ),
        "source_hard_filters": [
            "valid_contract_identity",
            "complete_non_crossed_exact_quote",
            "dte_7_90",
            "moneyness_080_120",
            "delta_available",
            "recognized_option_right",
        ],
        "downstream_quality_annotations": [
            "open_interest_at_least_100",
            "volume_at_least_1",
            "spread_at_most_15_pct",
        ],
        "acquisition_profile": {
            "profile_version": (
                "eod_hourly_chain_close_window_quotes_v2_structural_surface"
            ),
            "underlying_resolution": "daily",
            "option_chain_resolution": "hour",
            "option_chain_capture_not_before": "15:30",
            "exact_quote_resolution": "minute",
            "exact_quote_window": "15:00-16:01",
            "exact_quote_lookback_minutes": 61,
            "expected_runtime_target_minutes": "15-30",
            "hard_runtime_ceiling_minutes": 60,
        },
        "object_store_root": (
            args.object_store_root
        ),
        "backtest_script": str(
            backtest_path
        ),
        "backtest_sha256": (
            sha256_path(backtest_path)
        ),
        "backtest_bytes": (
            backtest_path.stat().st_size
        ),
        "backtest_cloud_editor_limit_bytes": (
            QC_CLOUD_MAIN_PY_MAX_BYTES
        ),
        "backtest_cloud_editor_headroom_bytes": (
            QC_CLOUD_MAIN_PY_MAX_BYTES
            - backtest_path.stat().st_size
        ),
        "backtest_transport_mode": (
            "gzip_base64_self_extracting_single_file"
        ),
        "expanded_backtest_script": str(
            expanded_backtest_path
        ),
        "expanded_backtest_sha256": (
            sha256_path(expanded_backtest_path)
        ),
        "expanded_backtest_bytes": (
            expanded_backtest_path.stat().st_size
        ),
        "research_script": str(
            research_path
        ),
        "research_sha256": (
            sha256_path(research_path)
        ),
        "research_bytes": (
            research_path.stat().st_size
        ),
        "expected_object_store_base_key": (
            args.object_store_root
            + "/"
            + run_date.replace("-", "")
        ),
        "required_files": [
            "underlying_eod_prices.json",
            "option_universe_eod.json",
            "option_quote_eod.json",
            "manifest.json",
        ],
        "operator_sequence": [
            "paste_and_run_backtest",
            "paste_and_run_research_transport",
            "copy_full_research_output",
            "run_signalforge_daily_refresh_finish",
        ],
        "production_daily_workflow_mutated": True,
        "retention_policy_source": str(
            Path(__file__).resolve().parents[2]
            / "tools"
            / "quantconnect"
            / "signalforge_daily_eod_research_export_combined.py"
        ),
        "retention_policy_version": "contract_requirement_retention_v2_structural_surface",
        "retention_limits": {
            "general_limit": 100,
            "requirement_limit": 100,
            "total_limit": 200,
        },
    }

    write_json(
        manifest_path,
        manifest,
    )

    print(
        "SF_DAILY_BACKTEST_RESEARCH_GENERATION_BEGIN"
    )
    print(json.dumps(
        manifest,
        indent=2,
        sort_keys=True,
    ))
    print(
        "SF_DAILY_BACKTEST_RESEARCH_GENERATION_END"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
