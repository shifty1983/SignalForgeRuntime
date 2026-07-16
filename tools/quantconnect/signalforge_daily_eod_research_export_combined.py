from AlgorithmImports import *
from QuantConnect.Research import QuantBook

import base64
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, Mapping


"""
SignalForge combined QuantConnect Research daily EOD exporter.

One Research run produces all four standard raw outputs for one trading date:

- underlying_eod_prices.json
- option_universe_eod.json
- option_quote_eod.json
- manifest.json

It then reads the saved Object Store values back and emits one copy/paste
transport block containing all four files.

Boundary: data export only. No broker calls, orders, fills, live execution,
automatic strategy changes, or portfolio actions.
"""


EXPORTER_VERSION = "combined_research_daily_eod_v11_exact_contract_quote_history_20260715"
OPTION_QUOTE_EXPORT_MODE = "exact_contract_quote_bar_history_v2"

# SIGNALFORGE_GENERATED_CONFIG_BEGIN
RUN_DATE = "2026-07-10"

# One bundle per symbol for RUN_DATE. A local generator should replace this
# list with all dated symbol-contract requirement bundles for the day.
# An empty requirement list still applies the broad hard filters and bounded
# general retention.
CONTRACT_REQUIREMENT_BUNDLES = [
    {
        "contract": "dated_symbol_contract_requirement_bundle",
        "symbol": "SPY",
        "decision_date": RUN_DATE,
        "source_boundary": "manual_combined_research_smoke",
        "strategies": [],
        "strategy_contracts": [],
        "retention_requirements": [],
    }
]
# SIGNALFORGE_GENERATED_CONFIG_END


MIN_DTE = 7
MAX_DTE = 90
MIN_MONEYNESS = 0.80
MAX_MONEYNESS = 1.20
MAX_SPREAD_PCT = 0.15
MIN_OPEN_INTEREST = 100
MIN_VOLUME = 1

GENERAL_RETENTION_LIMIT = 100
REQUIREMENT_RETENTION_LIMIT = 100
TOTAL_RETENTION_LIMIT = 200

OBJECT_STORE_ROOT = "signalforge/daily"
DELETE_EXISTING_DATE_EXPORT = True
SAVE_TO_OBJECT_STORE = True
EMIT_TRANSPORT_BLOCK = True
TRANSPORT_CHUNK_SIZE = 50000

REQUIRED_FILES = [
    "underlying_eod_prices.json",
    "option_universe_eod.json",
    "option_quote_eod.json",
    "manifest.json",
]


"""Bounded option-chain retention using core strategy contract requirements."""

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




def number_or_none(value: Any) -> float | None:
    if value is None:
        return None

    try:
        number = float(value)
    except BaseException:
        return None

    if not math.isfinite(number):
        return None

    return number


def _first_scalar_value(
    value: Any,
) -> Any:
    """
    Collapse duplicate-column pandas Series values to the first
    usable scalar without importing pandas.
    """

    if value is None:
        return None

    if isinstance(
        value,
        (
            str,
            bytes,
            int,
            float,
            bool,
            datetime,
            date,
        ),
    ):
        return value

    try:
        candidate_values = value.tolist()

    except BaseException:
        return value

    if not isinstance(
        candidate_values,
        list,
    ):
        return value

    for candidate in candidate_values:
        if candidate is None:
            continue

        try:
            if candidate != candidate:
                continue

        except BaseException:
            pass

        return candidate

    return None


def value_or_none(
    row: Any,
    names: Iterable[str],
) -> Any:
    """
    Read a QuantConnect/pandas chain value safely.

    pandas Series columns are resolved through their index instead of
    Series attribute lookup. Column matching is case-insensitive.
    """

    normalized_names = [
        str(name).strip().lower()
        for name in names
    ]

    labels = []

    try:
        labels = list(
            row.index
        )

    except BaseException:
        labels = []

    if labels:
        label_lookup = {}

        for label in labels:
            normalized_label = str(
                label
            ).strip().lower()

            if (
                normalized_label
                and normalized_label
                not in label_lookup
            ):
                label_lookup[
                    normalized_label
                ] = label

        for normalized_name in normalized_names:
            label = label_lookup.get(
                normalized_name
            )

            if label is None:
                continue

            try:
                return _first_scalar_value(
                    row[label]
                )

            except BaseException:
                continue

        return None

    if isinstance(
        row,
        Mapping,
    ):
        key_lookup = {
            str(key).strip().lower(): key
            for key in row
        }

        for normalized_name in normalized_names:
            key = key_lookup.get(
                normalized_name
            )

            if key is None:
                continue

            try:
                return _first_scalar_value(
                    row[key]
                )

            except BaseException:
                continue

        return None

    for name in names:
        try:
            return _first_scalar_value(
                getattr(
                    row,
                    name,
                )
            )

        except BaseException:
            continue

    return None


def text_or_none(value: Any) -> str | None:
    if value is None:
        return None

    text = str(value).strip()
    return text if text else None


def date_text(value: Any) -> str | None:
    if value is None:
        return None

    try:
        return value.strftime("%Y-%m-%d")
    except Exception:
        text = str(value).strip()
        return text.split(" ")[0][:10] if text else None


def right_text(value: Any) -> str | None:
    text = str(value).strip().lower()

    if "call" in text or text in {"0", "c"}:
        return "call"

    if "put" in text or text in {"1", "p"}:
        return "put"

    return text_or_none(value)


def store_contains(store: Any, key: str) -> bool:
    for method_name in ("contains_key", "ContainsKey"):
        method = getattr(store, method_name, None)

        if method is not None:
            return bool(method(key))

    raise AttributeError("Object Store contains-key method not found")


def store_delete(store: Any, key: str) -> None:
    for method_name in ("delete", "Delete"):
        method = getattr(store, method_name, None)

        if method is not None:
            method(key)
            return

    raise AttributeError("Object Store delete method not found")


def store_save_text(store: Any, key: str, value: str) -> None:
    errors = []

    for method_name in (
        "save",
        "Save",
        "save_string",
        "SaveString",
    ):
        method = getattr(store, method_name, None)

        if method is None:
            continue

        try:
            result = method(key, value)

            if result is False:
                raise RuntimeError(
                    f"Object Store save returned False for {key}"
                )

            return

        except Exception as exc:
            errors.append(f"{method_name}:{repr(exc)}")

    raise RuntimeError(
        f"Unable to save {key}: " + " | ".join(errors)
    )


def store_read_text(store: Any, key: str) -> str:
    errors = []

    for method_name in (
        "read",
        "Read",
        "read_string",
        "ReadString",
    ):
        method = getattr(store, method_name, None)

        if method is None:
            continue

        try:
            value = method(key)

            if isinstance(value, bytes):
                return value.decode("utf-8")

            return str(value)

        except Exception as exc:
            errors.append(f"{method_name}:{repr(exc)}")

    raise RuntimeError(
        f"Unable to read {key}: " + " | ".join(errors)
    )


def make_quantbook_for_date(run_date: date) -> QuantBook:
    qb = QuantBook()

    for start_name, end_name in (
        ("set_start_date", "set_end_date"),
        ("SetStartDate", "SetEndDate"),
    ):
        start_method = getattr(qb, start_name, None)
        end_method = getattr(qb, end_name, None)

        if start_method is None or end_method is None:
            continue

        try:
            start_method(
                run_date.year,
                run_date.month,
                run_date.day,
            )
            end_method(
                run_date.year,
                run_date.month,
                run_date.day,
            )
            break
        except Exception:
            continue

    return qb


def add_equity_and_option(
    qb: QuantBook,
    ticker: str,
):
    """
    Add the underlying equity and attempt to add its option chain.

    Equity availability is required for the daily raw-price export.
    Option availability may be optional when the generated requirement
    bundle contains no strategy-specific retention requirements.
    """

    try:
        equity = qb.add_equity(
            ticker,
            Resolution.MINUTE,
            data_normalization_mode=(
                DataNormalizationMode.RAW
            ),
        )

    except TypeError:
        try:
            equity = qb.add_equity(
                ticker,
                data_normalization_mode=(
                    DataNormalizationMode.RAW
                ),
            )

        except TypeError:
            equity = qb.add_equity(
                ticker
            )

    equity_symbol = equity.symbol

    option = None
    option_errors = []

    try:
        option = qb.add_option(
            equity_symbol
        )

    except Exception as first_error:
        option_errors.append(
            "add_option_equity_symbol:"
            f"{type(first_error).__name__}:"
            f"{first_error}"
        )

        try:
            option = qb.add_option(
                ticker
            )

        except Exception as second_error:
            option_errors.append(
                "add_option_ticker:"
                f"{type(second_error).__name__}:"
                f"{second_error}"
            )

    return (
        equity_symbol,
        option,
        option_errors,
    )


def get_chain_dataframe(
    qb: QuantBook,
    option: Any,
):
    underlying_symbol = getattr(
        option.symbol,
        "underlying",
        option.symbol,
    )

    chain = qb.option_chain(
        underlying_symbol,
        flatten=True,
    )

    try:
        return chain.data_frame
    except Exception:
        return chain


def history_dataframe(
    qb: QuantBook,
    symbol: Any,
    run_date: date,
):
    start = datetime.combine(
        run_date,
        time.min,
    )

    end = start + timedelta(days=1)

    errors = []

    for method_name in ("history", "History"):
        method = getattr(qb, method_name, None)

        if method is None:
            continue

        attempts = [
            (
                symbol,
                start,
                end,
                Resolution.DAILY,
            ),
            (
                [symbol],
                start,
                end,
                Resolution.DAILY,
            ),
        ]

        for arguments in attempts:
            try:
                result = method(*arguments)

                if result is not None:
                    return result, errors

            except Exception as exc:
                errors.append(
                    f"{method_name}{arguments!r}:{type(exc).__name__}:{exc}"
                )

    return None, errors


def _signalforge_fetch_daily_underlying_history(
    *,
    qb,
    ticker,
    export_date,
):
    from datetime import datetime, timedelta

    errors = []

    ticker_text = str(
        ticker
    ).strip().upper()

    target_text = str(
        export_date
    )[:10]

    if not ticker_text:
        return None, [
            "underlying_daily_history_symbol_missing"
        ]

    try:
        target_datetime = datetime.strptime(
            target_text,
            "%Y-%m-%d",
        )

    except Exception as error:
        return None, [
            "underlying_daily_history_date_invalid:"
            + type(error).__name__
        ]

    # QuantBook limits history to its configured start
    # date. Daily US-equity bars use their EndTime, so
    # the target session can be timestamped on the next
    # calendar day.
    history_available_through = (
        target_datetime
        + timedelta(days=1)
    )

    history_notebook_end = (
        history_available_through
        + timedelta(days=1)
    )

    try:
        qb.set_start_date(
            history_available_through.year,
            history_available_through.month,
            history_available_through.day,
        )

        qb.set_end_date(
            history_notebook_end.year,
            history_notebook_end.month,
            history_notebook_end.day,
        )

    except Exception as error:
        return None, [
            "underlying_daily_history_quantbook_date_anchor_failed:"
            + type(error).__name__
        ]

    history_start = (
        target_datetime
        - timedelta(days=5)
    )

    # Include a bar whose EndTime is midnight immediately
    # after the target session, but not the following session.
    history_end = (
        target_datetime
        + timedelta(
            days=1,
            minutes=1,
        )
    )

    history_targets = []

    try:
        security = qb.add_equity(
            ticker_text,
            Resolution.DAILY,
            data_normalization_mode=(
                DataNormalizationMode.RAW
            ),
        )

        history_targets.append(
            security.symbol
        )

    except Exception:
        # The security can already exist because AddOption
        # creates or reuses its underlying subscription.
        pass

    history_targets.append(
        ticker_text
    )

    history = None
    last_error = None

    for history_target in history_targets:
        request_targets = (
            history_target,
            [history_target],
        )

        for request_target in request_targets:
            for method_name in (
                "history",
                "History",
            ):
                method = getattr(
                    qb,
                    method_name,
                    None,
                )

                if method is None:
                    continue

                try:
                    candidate = method(
                        request_target,
                        history_start,
                        history_end,
                        Resolution.DAILY,
                    )

                except Exception as error:
                    last_error = error
                    continue

                if candidate is None:
                    continue

                if bool(
                    getattr(
                        candidate,
                        "empty",
                        True,
                    )
                ):
                    continue

                history = candidate
                break

            if history is not None:
                break

        if history is not None:
            break

    if history is None:
        if last_error is not None:
            errors.append(
                "underlying_daily_history_request_failed:"
                + type(last_error).__name__
            )

        errors.append(
            "underlying_daily_history_empty"
        )

        return None, errors

    try:
        frame = history.reset_index()

    except Exception as error:
        return None, [
            "underlying_daily_history_reset_index_failed:"
            + type(error).__name__
        ]

    renamed_columns = {}

    for column in frame.columns:
        if isinstance(
            column,
            tuple,
        ):
            column_name = column[-1]

        else:
            column_name = column

        renamed_columns[column] = str(
            column_name
        ).strip().lower()

    frame = frame.rename(
        columns=renamed_columns
    )

    date_column = next(
        (
            name
            for name in (
                "time",
                "endtime",
                "date",
                "index",
                "level_1",
            )
            if name in frame.columns
        ),
        None,
    )

    if date_column is None:
        return None, [
            "underlying_daily_history_date_column_missing"
        ]

    target_next_text = (
        target_datetime
        + timedelta(days=1)
    ).strftime(
        "%Y-%m-%d"
    )

    selected_row = None

    # QuantConnect daily history can be indexed either by
    # session date or by the next-midnight EndTime.
    for accepted_date in (
        target_text,
        target_next_text,
    ):
        try:
            matching = frame[
                frame[date_column]
                .astype(str)
                .str[:10]
                == accepted_date
            ]

        except Exception as error:
            return None, [
                "underlying_daily_history_date_filter_failed:"
                + type(error).__name__
            ]

        if not bool(
            getattr(
                matching,
                "empty",
                True,
            )
        ):
            selected_row = matching.iloc[-1]
            break

    if selected_row is None:
        available_dates = []

        try:
            available_dates = sorted({
                str(value)[:10]
                for value
                in frame[date_column].tolist()
            })[-5:]

        except Exception:
            pass

        return None, [
            "underlying_daily_history_target_date_missing:"
            + ",".join(
                available_dates
            )
        ]

    values = {}

    for field in (
        "open",
        "high",
        "low",
        "close",
        "volume",
    ):
        if field not in frame.columns:
            return None, [
                "underlying_daily_history_field_missing:"
                + field
            ]

        value = selected_row[field]

        # Protect against duplicate pandas column names.
        if hasattr(
            value,
            "iloc",
        ):
            value = value.iloc[-1]

        try:
            numeric_value = float(
                value
            )

        except Exception as error:
            return None, [
                "underlying_daily_history_field_invalid:"
                + field
                + ":"
                + type(error).__name__
            ]

        if numeric_value != numeric_value:
            return None, [
                "underlying_daily_history_field_null:"
                + field
            ]

        values[field] = numeric_value

    if values["volume"] < 0:
        return None, [
            "underlying_daily_history_volume_negative"
        ]

    return {
        "close": values["close"],
        "date": target_text,
        "high": values["high"],
        "low": values["low"],
        "open": values["open"],
        "source": (
            "quantconnect_daily_history"
        ),
        "symbol": ticker_text,
        "volume": values["volume"],
    }, []


def _signalforge_fetch_minute_underlying_history(
    *,
    qb,
    ticker,
    export_date,
):
    from datetime import datetime, timedelta

    errors = []

    ticker_text = str(
        ticker
    ).strip().upper()

    target_text = str(
        export_date
    )[:10]

    if not ticker_text:
        return None, [
            "underlying_minute_history_symbol_missing"
        ]

    try:
        target_datetime = datetime.strptime(
            target_text,
            "%Y-%m-%d",
        )

    except Exception as error:
        return None, [
            "underlying_minute_history_date_invalid:"
            + type(error).__name__
        ]

    notebook_end = (
        target_datetime
        + timedelta(days=2)
    )

    try:
        qb.set_start_date(
            target_datetime.year,
            target_datetime.month,
            target_datetime.day,
        )

        qb.set_end_date(
            notebook_end.year,
            notebook_end.month,
            notebook_end.day,
        )

    except Exception as error:
        return None, [
            "underlying_minute_history_quantbook_date_anchor_failed:"
            + type(error).__name__
        ]

    history_start = target_datetime

    history_end = (
        target_datetime
        + timedelta(days=1)
    )

    history_targets = []

    try:
        security = qb.add_equity(
            ticker_text,
            Resolution.MINUTE,
            data_normalization_mode=(
                DataNormalizationMode.RAW
            ),
        )

        history_targets.append(
            security.symbol
        )

    except Exception:
        pass

    history_targets.append(
        ticker_text
    )

    history = None
    last_error = None

    for history_target in history_targets:
        request_targets = (
            history_target,
            [history_target],
        )

        for request_target in request_targets:
            for method_name in (
                "history",
                "History",
            ):
                method = getattr(
                    qb,
                    method_name,
                    None,
                )

                if method is None:
                    continue

                try:
                    candidate = method(
                        request_target,
                        history_start,
                        history_end,
                        Resolution.MINUTE,
                    )

                except Exception as error:
                    last_error = error
                    continue

                if candidate is None:
                    continue

                if bool(
                    getattr(
                        candidate,
                        "empty",
                        True,
                    )
                ):
                    continue

                history = candidate
                break

            if history is not None:
                break

        if history is not None:
            break

    if history is None:
        if last_error is not None:
            errors.append(
                "underlying_minute_history_request_failed:"
                + type(last_error).__name__
            )

        errors.append(
            "underlying_minute_history_empty"
        )

        return None, errors

    try:
        frame = history.reset_index()

    except Exception as error:
        return None, [
            "underlying_minute_history_reset_index_failed:"
            + type(error).__name__
        ]

    renamed_columns = {}

    for column in frame.columns:
        if isinstance(
            column,
            tuple,
        ):
            column_name = column[-1]

        else:
            column_name = column

        renamed_columns[column] = str(
            column_name
        ).strip().lower()

    frame = frame.rename(
        columns=renamed_columns
    )

    date_column = next(
        (
            name
            for name in (
                "time",
                "endtime",
                "date",
                "index",
                "level_1",
            )
            if name in frame.columns
        ),
        None,
    )

    if date_column is None:
        return None, [
            "underlying_minute_history_date_column_missing"
        ]

    try:
        matching = frame[
            frame[date_column]
            .astype(str)
            .str[:10]
            == target_text
        ].copy()

    except Exception as error:
        return None, [
            "underlying_minute_history_date_filter_failed:"
            + type(error).__name__
        ]

    if bool(
        getattr(
            matching,
            "empty",
            True,
        )
    ):
        available_dates = []

        try:
            available_dates = sorted({
                str(value)[:10]
                for value
                in frame[date_column].tolist()
            })[-5:]

        except Exception:
            pass

        return None, [
            "underlying_minute_history_target_date_missing:"
            + ",".join(
                available_dates
            )
        ]

    try:
        matching = matching.sort_values(
            date_column
        )

    except Exception:
        pass

    numeric_columns = {}

    for field in (
        "open",
        "high",
        "low",
        "close",
        "volume",
    ):
        if field not in matching.columns:
            return None, [
                "underlying_minute_history_field_missing:"
                + field
            ]

        field_values = matching[field]

        # Protect against duplicate pandas column names.
        if hasattr(
            field_values,
            "columns",
        ):
            field_values = field_values.iloc[
                :,
                -1,
            ]

        try:
            numeric_columns[field] = (
                field_values.astype(float)
            )

        except Exception as error:
            return None, [
                "underlying_minute_history_field_invalid:"
                + field
                + ":"
                + type(error).__name__
            ]

    try:
        open_value = float(
            numeric_columns["open"].iloc[0]
        )

        high_value = float(
            numeric_columns["high"].max()
        )

        low_value = float(
            numeric_columns["low"].min()
        )

        close_value = float(
            numeric_columns["close"].iloc[-1]
        )

        volume_value = float(
            numeric_columns["volume"].sum()
        )

    except Exception as error:
        return None, [
            "underlying_minute_history_aggregation_failed:"
            + type(error).__name__
        ]

    values = (
        open_value,
        high_value,
        low_value,
        close_value,
        volume_value,
    )

    if any(
        value != value
        for value in values
    ):
        return None, [
            "underlying_minute_history_aggregation_null"
        ]

    if volume_value < 0:
        return None, [
            "underlying_minute_history_volume_negative"
        ]

    if high_value < max(
        open_value,
        low_value,
        close_value,
    ):
        return None, [
            "underlying_minute_history_high_invalid"
        ]

    if low_value > min(
        open_value,
        high_value,
        close_value,
    ):
        return None, [
            "underlying_minute_history_low_invalid"
        ]

    return {
        "close": close_value,
        "date": target_text,
        "high": high_value,
        "low": low_value,
        "open": open_value,
        "source": (
            "quantconnect_targeted_minute_aggregation"
        ),
        "symbol": ticker_text,
        "volume": int(
            round(
                volume_value
            )
        ),
    }, []


def extract_underlying_row(
    qb: QuantBook,
    history_qb: QuantBook,
    equity_symbol: Any,
    ticker: str,
    run_date: date,
    fallback_close: float | None,
) -> tuple[dict[str, Any] | None, list[str]]:
    frame, errors = history_dataframe(
        qb,
        equity_symbol,
        run_date,
    )

    if frame is not None:
        try:
            working = frame.reset_index()
        except Exception:
            working = frame

        try:
            if len(working) > 0:
                row = working.iloc[-1]

                open_value = number_or_none(
                    value_or_none(
                        row,
                        ("open", "Open"),
                    )
                )
                high_value = number_or_none(
                    value_or_none(
                        row,
                        ("high", "High"),
                    )
                )
                low_value = number_or_none(
                    value_or_none(
                        row,
                        ("low", "Low"),
                    )
                )
                close_value = number_or_none(
                    value_or_none(
                        row,
                        ("close", "Close", "value"),
                    )
                )
                volume_value = number_or_none(
                    value_or_none(
                        row,
                        ("volume", "Volume"),
                    )
                )

                if close_value is not None:
                    return {
                        "date": run_date.isoformat(),
                        "symbol": ticker,
                        "open": (
                            open_value
                            if open_value is not None
                            else close_value
                        ),
                        "high": (
                            high_value
                            if high_value is not None
                            else close_value
                        ),
                        "low": (
                            low_value
                            if low_value is not None
                            else close_value
                        ),
                        "close": close_value,
                        "volume": volume_value,
                        "source": "quantconnect_research_daily_history",
                    }, errors

        except Exception as exc:
            errors.append(
                f"history_parse:{type(exc).__name__}:{exc}"
            )

    errors.append(
        "underlying_daily_history_primary_lookup_required"
    )

    _signalforge_history_row, _signalforge_history_errors = _signalforge_fetch_daily_underlying_history(
        qb=history_qb,
        ticker=ticker,
        export_date=run_date.isoformat(),
    )

    errors.extend(
        _signalforge_history_errors
    )

    if _signalforge_history_row is not None:
        return _signalforge_history_row, errors

    errors.append(
        "underlying_daily_history_not_available"
    )

    _signalforge_minute_row, _signalforge_minute_errors = _signalforge_fetch_minute_underlying_history(
        qb=history_qb,
        ticker=ticker,
        export_date=run_date.isoformat(),
    )

    errors.extend(
        _signalforge_minute_errors
    )

    if _signalforge_minute_row is not None:
        return _signalforge_minute_row, errors

    errors.append(
        "underlying_minute_history_not_available"
    )

    return None, errors



def _quote_history_eod_by_contract(
    *,
    qb: QuantBook,
    ticker: str,
    contract_symbols: dict[str, Any],
    run_date: date,
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, Any],
]:
    """
    Resolve one exact contract at a time with typed minute QuoteBar history.

    Quote sides are read only from side-specific bid/ask fields. A generic
    bar Close is never substituted for either side. Two-sided quotes are
    preferred, while genuine ask-only and bid-only observations are retained
    as incomplete source evidence.
    """

    start_time = datetime.combine(
        run_date,
        time.min,
    )
    end_time = start_time + timedelta(days=1)

    history_qb = QuantBook()

    diagnostics = {
        "requested_contract_count": len(contract_symbols),
        "usable_symbol_count": 0,
        "non_symbol_contract_count": 0,
        "subscription_attempt_count": 0,
        "subscription_success_count": 0,
        "subscription_failure_count": 0,
        "subscription_error_samples": [],
        "request_count": 0,
        "request_failure_count": 0,
        "request_error_samples": [],
        "history_row_count": 0,
        "matched_contract_count": 0,
        "missing_contract_count": 0,
        "full_valid_quote_count": 0,
        "ask_only_count": 0,
        "bid_only_count": 0,
        "crossed_quote_count": 0,
        "degenerate_zero_size_locked_count": 0,
        "cleanup_attempt_count": 0,
        "cleanup_success_count": 0,
        "cleanup_failure_count": 0,
        "available_columns": [],
        "source": (
            "quantconnect_individual_contract_"
            "quote_bar_minute_history"
        ),
        "request_mode": (
            "sequential_subscribe_typed_history_cleanup"
        ),
        "option_quote_export_mode": OPTION_QUOTE_EXPORT_MODE,
        "history_range_state": (
            "dedicated_quantbook_explicit_history_range"
        ),
        "history_range_start_date": run_date.isoformat(),
        "history_range_end_date": (
            run_date + timedelta(days=1)
        ).isoformat(),
        "history_quantbook_mode": "dedicated_quantbook",
        "history_underlying_subscription_state": "not_attempted",
        "history_underlying_subscription_errors": [],
    }

    snapshots: dict[str, dict[str, Any]] = {}
    available_columns = set()

    try:
        history_qb.add_equity(
            ticker,
            Resolution.MINUTE,
        )
        diagnostics[
            "history_underlying_subscription_state"
        ] = "equity_subscribed"
    except Exception as exc:
        diagnostics[
            "history_underlying_subscription_errors"
        ].append(
            f"add_equity:{type(exc).__name__}:{exc}"
        )

    try:
        history_qb.add_option(
            ticker,
            Resolution.MINUTE,
        )
        diagnostics[
            "history_underlying_subscription_state"
        ] = "equity_and_option_subscribed"
    except Exception as exc:
        diagnostics[
            "history_underlying_subscription_errors"
        ].append(
            f"add_option:{type(exc).__name__}:{exc}"
        )

    add_contract = (
        getattr(history_qb, "add_option_contract", None)
        or getattr(history_qb, "AddOptionContract", None)
    )
    history_method = (
        getattr(history_qb, "history", None)
        or getattr(history_qb, "History", None)
    )
    remove_security = (
        getattr(history_qb, "remove_security", None)
        or getattr(history_qb, "RemoveSecurity", None)
    )

    if add_contract is None:
        diagnostics["subscription_failure_count"] = len(
            contract_symbols
        )
        diagnostics["subscription_error_samples"].append(
            "QuantBook option-contract subscription method is unavailable."
        )
        diagnostics["missing_contract_count"] = len(
            contract_symbols
        )
        return snapshots, diagnostics

    if history_method is None:
        diagnostics["request_failure_count"] = len(
            contract_symbols
        )
        diagnostics["request_error_samples"].append(
            "QuantBook history method is unavailable."
        )
        diagnostics["missing_contract_count"] = len(
            contract_symbols
        )
        return snapshots, diagnostics

    for output_key, symbol in contract_symbols.items():
        if symbol is None or isinstance(symbol, (str, bytes)):
            diagnostics["non_symbol_contract_count"] += 1
            continue

        diagnostics["usable_symbol_count"] += 1
        diagnostics["subscription_attempt_count"] += 1
        added_contract = False

        try:
            add_contract(
                symbol,
                Resolution.MINUTE,
            )
            added_contract = True
            diagnostics["subscription_success_count"] += 1
        except Exception as exc:
            diagnostics["subscription_failure_count"] += 1
            if len(diagnostics["subscription_error_samples"]) < 20:
                diagnostics["subscription_error_samples"].append(
                    f"{type(exc).__name__}: {exc}"
                )
            continue

        history_result = None

        try:
            diagnostics["request_count"] += 1
            history_result = history_method(
                QuoteBar,
                symbol,
                start_time,
                end_time,
                Resolution.MINUTE,
            )
        except Exception as exc:
            diagnostics["request_failure_count"] += 1
            if len(diagnostics["request_error_samples"]) < 20:
                diagnostics["request_error_samples"].append(
                    f"{type(exc).__name__}: {exc}"
                )
        finally:
            if added_contract and remove_security is not None:
                diagnostics["cleanup_attempt_count"] += 1
                try:
                    remove_security(symbol)
                    diagnostics["cleanup_success_count"] += 1
                except Exception:
                    diagnostics["cleanup_failure_count"] += 1

        if history_result is None:
            continue

        try:
            working = history_result.reset_index()
        except Exception:
            working = history_result

        try:
            row_count = int(len(working))
        except Exception:
            row_count = 0

        diagnostics["history_row_count"] += row_count

        try:
            available_columns.update(
                str(column)
                for column in list(working.columns)
            )
        except Exception:
            pass

        if row_count <= 0:
            continue

        try:
            iterator = working.iterrows()
        except Exception:
            continue

        best_snapshot = None
        best_rank = None

        for _index, row in iterator:
            bid = number_or_none(
                value_or_none(
                    row,
                    (
                        "bidclose",
                        "bid_close",
                        "BidClose",
                        "bidprice",
                        "bid_price",
                        "bid",
                    ),
                )
            )
            ask = number_or_none(
                value_or_none(
                    row,
                    (
                        "askclose",
                        "ask_close",
                        "AskClose",
                        "askprice",
                        "ask_price",
                        "ask",
                    ),
                )
            )
            bid_size = number_or_none(
                value_or_none(
                    row,
                    (
                        "bidsize",
                        "bid_size",
                        "BidSize",
                    ),
                )
            )
            ask_size = number_or_none(
                value_or_none(
                    row,
                    (
                        "asksize",
                        "ask_size",
                        "AskSize",
                    ),
                )
            )

            if bid is not None and bid <= 0:
                bid = None
            if ask is not None and ask <= 0:
                ask = None

            has_bid = bid is not None
            has_ask = ask is not None

            if not has_bid and not has_ask:
                continue

            if has_bid and has_ask and ask < bid:
                diagnostics["crossed_quote_count"] += 1
                continue

            degenerate_quote = (
                has_bid
                and has_ask
                and bid == ask
                and (bid_size is None or bid_size <= 0)
                and (ask_size is None or ask_size <= 0)
            )

            if degenerate_quote:
                diagnostics[
                    "degenerate_zero_size_locked_count"
                ] += 1
                continue

            timestamp = value_or_none(
                row,
                (
                    "time",
                    "Time",
                    "endtime",
                    "EndTime",
                    "index",
                    "level_0",
                    "level_1",
                ),
            )
            timestamp_text = str(timestamp or "")

            if has_bid and has_ask:
                state = "quote_found"
                quality_rank = 3
                midpoint = (bid + ask) / 2.0
                spread = ask - bid
                spread_pct = (
                    spread / midpoint
                    if midpoint > 0
                    else None
                )
                quote_complete = True
            elif has_ask:
                state = "ask_only"
                quality_rank = 2
                midpoint = None
                spread = None
                spread_pct = None
                quote_complete = False
            else:
                state = "bid_only"
                quality_rank = 1
                midpoint = None
                spread = None
                spread_pct = None
                quote_complete = False

            rank = (
                quality_rank,
                timestamp_text,
            )

            if best_rank is not None and rank <= best_rank:
                continue

            best_snapshot = {
                "bid": bid,
                "ask": ask,
                "bid_size": bid_size,
                "ask_size": ask_size,
                "mid": midpoint,
                "mid_price": midpoint,
                "spread": spread,
                "spread_pct": spread_pct,
                "quote_complete": quote_complete,
                "quote_resolution_state": state,
            }
            best_rank = rank

        if best_snapshot is not None:
            snapshots[output_key] = best_snapshot
            state = best_snapshot[
                "quote_resolution_state"
            ]
            if state == "quote_found":
                diagnostics["full_valid_quote_count"] += 1
            elif state == "ask_only":
                diagnostics["ask_only_count"] += 1
            elif state == "bid_only":
                diagnostics["bid_only_count"] += 1

    diagnostics["matched_contract_count"] = len(snapshots)
    diagnostics["missing_contract_count"] = max(
        0,
        len(contract_symbols) - len(snapshots),
    )
    diagnostics["available_columns"] = sorted(
        available_columns
    )
    diagnostics["state"] = (
        "ready"
        if snapshots
        else "no_exact_quote_history_matches"
    )

    return snapshots, diagnostics

def build_raw_option_rows(
    *,
    qb: QuantBook,
    option: Any,
    ticker: str,
    run_date: date,
) -> tuple[
    list[dict[str, Any]],
    dict[str, Any],
    dict[str, Any],
]:
    chain_df = get_chain_dataframe(
        qb,
        option,
    )

    diagnostics = {
        "symbol": ticker,
        "quote_date": run_date.isoformat(),
        "state": "not_started",
        "source_chain_row_count": 0,
        "raw_option_row_count": 0,
        "available_columns": [],
        "row_error_count": 0,
        "row_error_samples": [],
    }

    if chain_df is None:
        diagnostics["state"] = "no_option_chain"
        return [], diagnostics, {}

    try:
        if len(chain_df) == 0:
            diagnostics["state"] = "no_option_chain_rows"
            return [], diagnostics, {}
    except Exception:
        pass

    try:
        working_df = chain_df.reset_index()
    except Exception:
        working_df = chain_df

    try:
        diagnostics["source_chain_row_count"] = int(
            len(working_df)
        )
    except Exception:
        diagnostics["source_chain_row_count"] = 0

    try:
        diagnostics["available_columns"] = [
            str(column)
            for column in list(working_df.columns)
        ]
    except Exception:
        diagnostics["available_columns"] = []

    rows = []
    contract_symbol_objects = {}

    try:
        iterator = working_df.iterrows()
    except Exception as exc:
        diagnostics["state"] = "chain_dataframe_not_iterable"
        diagnostics["row_error_count"] = 1
        diagnostics["row_error_samples"] = [
            f"{type(exc).__name__}: {exc}"
        ]
        return [], diagnostics, {}

    for _, row in iterator:
        try:
            expiration_value = value_or_none(
                row,
                (
                    "expiry",
                    "expiration",
                    "expiration_date",
                ),
            )
            expiration_text = date_text(
                expiration_value
            )

            if expiration_text is None:
                continue

            expiration_date = datetime.strptime(
                expiration_text,
                "%Y-%m-%d",
            ).date()

            dte = (
                expiration_date
                - run_date
            ).days

            strike = number_or_none(
                value_or_none(
                    row,
                    (
                        "strike",
                        "scaledstrike",
                        "scaled_strike",
                    ),
                )
            )

            if strike is None or strike <= 0:
                continue

            underlying_price = number_or_none(
                value_or_none(
                    row,
                    (
                        "underlyinglastprice",
                        "underlying_last_price",
                        "underlyingprice",
                        "underlying_price",
                    ),
                )
            )

            contract_symbol = value_or_none(
                row,
                (
                    "symbol",
                    "contract_symbol",
                    "index",
                    "level_0",
                ),
            )

            bid = number_or_none(
                value_or_none(
                    row,
                    ("bidprice", "bid_price", "bid"),
                )
            )
            ask = number_or_none(
                value_or_none(
                    row,
                    ("askprice", "ask_price", "ask"),
                )
            )
            bid_size = number_or_none(
                value_or_none(
                    row,
                    ("bidsize", "bid_size"),
                )
            )
            ask_size = number_or_none(
                value_or_none(
                    row,
                    ("asksize", "ask_size"),
                )
            )

            mid_price = None
            spread = None
            spread_pct = None

            degenerate_zero_size_locked_quote = (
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
            )

            quote_complete = (
                bid is not None
                and ask is not None
                and bid >= 0
                and ask > 0
                and ask >= bid
                and not degenerate_zero_size_locked_quote
            )

            if quote_complete:
                mid_price = (
                    bid + ask
                ) / 2.0
                spread = ask - bid

                if mid_price > 0:
                    spread_pct = (
                        spread / mid_price
                    )

            implied_volatility = number_or_none(
                value_or_none(
                    row,
                    (
                        "impliedvolatility",
                        "implied_volatility",
                    ),
                )
            )
            delta = number_or_none(
                value_or_none(row, ("delta",))
            )
            gamma = number_or_none(
                value_or_none(row, ("gamma",))
            )
            theta = number_or_none(
                value_or_none(row, ("theta",))
            )
            vega = number_or_none(
                value_or_none(row, ("vega",))
            )
            rho = number_or_none(
                value_or_none(row, ("rho",))
            )
            volume = number_or_none(
                value_or_none(row, ("volume",))
            )
            open_interest = number_or_none(
                value_or_none(
                    row,
                    (
                        "openinterest",
                        "open_interest",
                    ),
                )
            )
            right = right_text(
                value_or_none(
                    row,
                    (
                        "right",
                        "optionright",
                        "option_right",
                    ),
                )
            )

            moneyness = None
            log_moneyness = None

            if (
                underlying_price is not None
                and underlying_price > 0
            ):
                moneyness = (
                    strike / underlying_price
                )

                if moneyness > 0:
                    log_moneyness = math.log(
                        moneyness
                    )

            option_symbol = text_or_none(
                contract_symbol
            )

            if (
                option_symbol is not None
                and contract_symbol is not None
            ):
                contract_symbol_objects[
                    option_symbol
                ] = contract_symbol

            rows.append({
                "date": run_date.isoformat(),
                "quote_date": run_date.isoformat(),
                "underlying_symbol": ticker,
                "contract_symbol": option_symbol,
                "option_symbol": option_symbol,
                "expiration": expiration_text,
                "dte": dte,
                "right": right,
                "strike": strike,
                "underlying_price": underlying_price,
                "bid": bid,
                "ask": ask,
                "bid_size": bid_size,
                "ask_size": ask_size,
                "last": number_or_none(
                    value_or_none(
                        row,
                        (
                            "lastprice",
                            "last_price",
                            "price",
                            "close",
                            "value",
                        ),
                    )
                ),
                "mid": mid_price,
                "mid_price": mid_price,
                "spread": spread,
                "spread_pct": spread_pct,
                "volume": volume,
                "open_interest": open_interest,
                "implied_volatility": implied_volatility,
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
                "log_moneyness": log_moneyness,
                "quote_complete": quote_complete,
                "greeks_complete": all(
                    value is not None
                    for value in (
                        implied_volatility,
                        delta,
                        gamma,
                        theta,
                        vega,
                    )
                ),
                "open_interest_available": (
                    open_interest is not None
                ),
                "volume_available": (
                    volume is not None
                ),
                "source": (
                    "quantconnect_research_option_chain_dataframe"
                ),
            })

        except Exception as exc:
            diagnostics["row_error_count"] += 1

            if len(
                diagnostics["row_error_samples"]
            ) < 10:
                diagnostics[
                    "row_error_samples"
                ].append(
                    f"{type(exc).__name__}: {exc}"
                )

    diagnostics["raw_option_row_count"] = len(
        rows
    )
    diagnostics["state"] = (
        "ok"
        if rows
        else "no_raw_option_rows"
    )

    return (
        rows,
        diagnostics,
        contract_symbol_objects,
    )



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


def merge_quote_history_into_rows(
    option_rows: list[dict[str, Any]],
    quote_history_by_contract: dict[
        str,
        dict[str, Any],
    ],
) -> tuple[
    list[dict[str, Any]],
    int,
]:
    enriched_rows = []
    match_count = 0

    for source_row in option_rows:
        row = dict(
            source_row
        )

        option_symbol = str(
            row.get(
                "option_symbol"
            )
            or row.get(
                "contract_symbol"
            )
            or ""
        )

        # Universe dataframe prices are not execution quotes.
        row.update({
            "bid": None,
            "ask": None,
            "bid_size": None,
            "ask_size": None,
            "mid": None,
            "mid_price": None,
            "spread": None,
            "spread_pct": None,
            "quote_complete": False,
            "quote_resolution_state": "quote_missing",
            "source": (
                "quantconnect_option_universe_"
                "without_quote_history"
            ),
        })

        snapshot = (
            quote_history_by_contract.get(
                option_symbol
            )
        )

        if snapshot is not None:
            row.update(
                snapshot
            )

            row["source"] = (
                "quantconnect_option_universe_"
                "plus_quote_bar_history"
            )

            match_count += 1

        enriched_rows.append(
            row
        )

    return enriched_rows, match_count




def collect_partial_quote_rows(
    quote_candidate_rows: list[dict[str, Any]],
    retained_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Preserve genuine one-sided exact quotes without displacing tradable rows."""

    retained_symbols = {
        str(
            row.get("option_symbol")
            or row.get("contract_symbol")
            or ""
        )
        for row in retained_rows
    }

    partial_rows = []

    for row in quote_candidate_rows:
        option_symbol = str(
            row.get("option_symbol")
            or row.get("contract_symbol")
            or ""
        )

        if not option_symbol or option_symbol in retained_symbols:
            continue

        if row.get("quote_resolution_state") not in {
            "ask_only",
            "bid_only",
        }:
            continue

        partial_rows.append(row)
        retained_symbols.add(option_symbol)

    partial_rows.sort(
        key=lambda row: (
            row.get("expiration") or "",
            row.get("right") or "",
            number_or_none(row.get("strike")) or 0.0,
            row.get("option_symbol") or "",
        )
    )

    return partial_rows

def build_option_universe_rows(
    option_quote_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [
        {
            "date": row.get("date"),
            "quote_date": row.get("quote_date"),
            "underlying_symbol": row.get(
                "underlying_symbol"
            ),
            "contract_symbol": row.get(
                "contract_symbol"
            ),
            "option_symbol": row.get(
                "option_symbol"
            ),
            "expiration": row.get("expiration"),
            "dte": row.get("dte"),
            "right": row.get("right"),
            "strike": row.get("strike"),
            "underlying_price": row.get(
                "underlying_price"
            ),
            "source": row.get("source"),
        }
        for row in option_quote_rows
    ]


def encode_payload_wrapper(
    *,
    key: str,
    name: str,
    rows: list[dict[str, Any]],
) -> tuple[str, dict[str, Any]]:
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

    raw_bytes = raw_text.encode("utf-8")
    compressed = gzip.compress(raw_bytes)

    payload_b64 = base64.b64encode(
        compressed
    ).decode("ascii")

    wrapper = {
        "artifact_type": (
            "signalforge_daily_eod_delta_payload"
        ),
        "encoding": "jsonl+gzip+base64",
        "name": name,
        "key": key,
        "row_count": len(rows),
        "raw_bytes": len(raw_bytes),
        "gzip_bytes": len(compressed),
        "payload_b64": payload_b64,
    }

    encoded = json.dumps(
        wrapper,
        separators=(",", ":"),
        sort_keys=True,
    )

    report = {
        "name": name,
        "key": key,
        "row_count": len(rows),
        "raw_bytes": len(raw_bytes),
        "gzip_bytes": len(compressed),
        "wrapper_bytes": len(
            encoded.encode("utf-8")
        ),
        "wrapper_sha256": hashlib.sha256(
            encoded.encode("utf-8")
        ).hexdigest(),
    }

    return encoded, report


def validate_configuration() -> tuple[
    date,
    list[dict[str, Any]],
]:
    try:
        run_date = date.fromisoformat(
            str(RUN_DATE)[:10]
        )
    except ValueError as exc:
        raise RuntimeError(
            f"RUN_DATE must be YYYY-MM-DD: {RUN_DATE!r}"
        ) from exc

    if not isinstance(
        CONTRACT_REQUIREMENT_BUNDLES,
        list,
    ):
        raise RuntimeError(
            "CONTRACT_REQUIREMENT_BUNDLES must be a list."
        )

    bundles = []
    seen_symbols = set()

    for index, value in enumerate(
        CONTRACT_REQUIREMENT_BUNDLES,
        start=1,
    ):
        if not isinstance(value, dict):
            raise RuntimeError(
                f"Bundle {index} is not an object."
            )

        bundle = dict(value)
        symbol = str(
            bundle.get("symbol") or ""
        ).strip().upper()
        decision_date = str(
            bundle.get(
                "decision_date"
            )
            or bundle.get(
                "quote_date"
            )
            or RUN_DATE
        )[:10]

        if not symbol:
            raise RuntimeError(
                f"Bundle {index} has no symbol."
            )

        if decision_date != run_date.isoformat():
            raise RuntimeError(
                "Every bundle must match RUN_DATE. "
                f"Bundle {index}: {symbol} {decision_date}; "
                f"RUN_DATE={run_date.isoformat()}."
            )

        if symbol in seen_symbols:
            raise RuntimeError(
                f"Duplicate bundle symbol: {symbol}"
            )

        seen_symbols.add(symbol)
        bundle["symbol"] = symbol
        bundle["decision_date"] = (
            run_date.isoformat()
        )
        bundle.setdefault(
            "retention_requirements",
            [],
        )
        bundle.setdefault(
            "strategy_contracts",
            [],
        )
        bundle.setdefault(
            "strategies",
            [],
        )

        bundles.append(bundle)

    if not bundles:
        raise RuntimeError(
            "At least one contract-requirement bundle is required."
        )

    return run_date, bundles


def build_transport_block(
    *,
    base_key: str,
    raw_file_records: list[dict[str, Any]],
) -> tuple[str, dict[str, Any]]:
    raw_export_text = (
        "\n".join(
            json.dumps(
                row,
                separators=(",", ":"),
                sort_keys=True,
                default=str,
            )
            for row in raw_file_records
        )
        + "\n"
    )

    raw_bytes = raw_export_text.encode(
        "utf-8"
    )
    compressed_bytes = gzip.compress(
        raw_bytes
    )
    payload_b64 = base64.b64encode(
        compressed_bytes
    ).decode("ascii")

    export_sha256 = hashlib.sha256(
        raw_bytes
    ).hexdigest()
    compressed_sha256 = hashlib.sha256(
        compressed_bytes
    ).hexdigest()

    chunks = [
        payload_b64[
            offset:
            offset + TRANSPORT_CHUNK_SIZE
        ]
        for offset in range(
            0,
            len(payload_b64),
            TRANSPORT_CHUNK_SIZE,
        )
    ]

    export_id = (
        "signalforge_daily_eod_objectstore_export_"
        + datetime.now(
            timezone.utc
        ).strftime("%Y%m%d_%H%M%S")
    )

    output_lines = [
        "SF_CHUNK_JSONL_BEGIN"
    ]

    for chunk_index, chunk in enumerate(
        chunks
    ):
        row = {
            "adapter_type": (
                "qc_research_export_copy_chunk"
            ),
            "artifact_type": (
                "signalforge_qc_research_export_copy_chunk"
            ),
            "chunk_count": len(chunks),
            "chunk_index": chunk_index,
            "chunk_size": TRANSPORT_CHUNK_SIZE,
            "compressed_sha256": compressed_sha256,
            "encoding": "gzip+base64",
            "export_filename": (
                "latest_chunk_export.txt"
            ),
            "export_id": export_id,
            "export_sha256": export_sha256,
            "payload_b64_chunk": chunk,
            "source_base_key": base_key,
            "source_files": REQUIRED_FILES,
        }

        output_lines.append(
            json.dumps(
                row,
                separators=(",", ":"),
                sort_keys=True,
            )
        )

    output_lines.append(
        "SF_CHUNK_JSONL_END"
    )

    return "\n".join(output_lines), {
        "export_id": export_id,
        "source_base_key": base_key,
        "source_files": REQUIRED_FILES,
        "raw_export_bytes": len(raw_bytes),
        "gzip_bytes": len(compressed_bytes),
        "base64_bytes": len(payload_b64),
        "chunk_count": len(chunks),
        "export_sha256": export_sha256,
        "compressed_sha256": compressed_sha256,
    }


run_date, bundles = validate_configuration()
date_key = run_date.strftime("%Y%m%d")
base_key = f"{OBJECT_STORE_ROOT}/{date_key}"

qb = make_quantbook_for_date(
    run_date
)
underlying_history_qb = make_quantbook_for_date(
    run_date
)
store = qb.object_store

if DELETE_EXISTING_DATE_EXPORT:
    for file_name in REQUIRED_FILES:
        key = f"{base_key}/{file_name}"

        try:
            if store_contains(
                store,
                key,
            ):
                store_delete(
                    store,
                    key,
                )
        except Exception:
            pass


underlying_rows = []
option_quote_rows = []
option_universe_rows = []
symbol_reports = []
blockers = []
warnings = []


for bundle in bundles:
    ticker = bundle["symbol"]

    option_data_required = bool(
        bundle.get(
            "retention_requirements"
        )
    )

    symbol_report = {
        "symbol": ticker,
        "decision_date": run_date.isoformat(),
        "option_data_required": option_data_required,
        "option_subscription_errors": [],
        "raw_option_row_count": 0,
        "retained_option_row_count": 0,
        "option_universe_row_count": 0,
        "underlying_row_count": 0,
        "selected_expiration_count": 0,
        "selected_expirations": [],
        "retention_manifest": None,
        "chain_diagnostics": None,
        "underlying_diagnostics": [],
        "blockers": [],
        "warnings": [],
    }

    try:
        (
            equity_symbol,
            option,
            option_subscription_errors,
        ) = add_equity_and_option(
            qb,
            ticker,
        )

        symbol_report[
            "option_subscription_errors"
        ] = option_subscription_errors

        if option is None:
            raw_rows = []
            contract_symbol_objects = {}

            chain_diagnostics = {
                "symbol": ticker,
                "quote_date": (
                    run_date.isoformat()
                ),
                "state": (
                    "option_subscription_unavailable"
                ),
                "source_chain_row_count": 0,
                "selected_row_count": 0,
                "errors": (
                    option_subscription_errors
                ),
            }

        else:
            (
                raw_rows,
                chain_diagnostics,
                contract_symbol_objects,
            ) = build_raw_option_rows(
                    qb=qb,
                    option=option,
                    ticker=ticker,
                    run_date=run_date,
                )

        symbol_report[
            "chain_diagnostics"
        ] = chain_diagnostics
        symbol_report[
            "raw_option_row_count"
        ] = len(raw_rows)

        (
            quote_shortlist_rows,
            quote_shortlist_manifest,
        ) = build_quote_history_shortlist(
            raw_rows,
            bundle=bundle,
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

        shortlist_contract_symbols = {
            option_symbol: (
                contract_symbol_objects[
                    option_symbol
                ]
            )
            for option_symbol in {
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
                in quote_shortlist_rows
            }
            if (
                option_symbol
                and option_symbol
                in contract_symbol_objects
            )
        }

        (
            quote_history_by_contract,
            quote_history_diagnostics,
        ) = _quote_history_eod_by_contract(
            qb=qb,
        ticker=ticker,
            contract_symbols=(
                shortlist_contract_symbols
            ),
            run_date=run_date,
        )

        (
            quote_candidate_rows,
            quote_history_match_count,
        ) = merge_quote_history_into_rows(
            quote_shortlist_rows,
            quote_history_by_contract,
        )

        quote_history_missing_count = (
            len(
                quote_candidate_rows
            )
            - quote_history_match_count
        )

        chain_diagnostics[
            "quote_history_shortlist"
        ] = quote_shortlist_manifest

        chain_diagnostics[
            "quote_history"
        ] = quote_history_diagnostics

        chain_diagnostics[
            "quote_history_match_count"
        ] = quote_history_match_count

        chain_diagnostics[
            "quote_history_missing_count"
        ] = quote_history_missing_count

        symbol_report[
            "quote_history_shortlist_row_count"
        ] = len(
            quote_shortlist_rows
        )

        symbol_report[
            "quote_history_match_count"
        ] = quote_history_match_count

        symbol_report[
            "quote_history_missing_count"
        ] = quote_history_missing_count

        retention_result = retain_option_rows(
            quote_candidate_rows,
            bundle=bundle,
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

        retained_rows = retention_result[
            "retained_rows"
        ]
        partial_quote_rows = collect_partial_quote_rows(
            quote_candidate_rows,
            retained_rows,
        )
        export_rows = (
            retained_rows
            + partial_quote_rows
        )
        retention_manifest = retention_result[
            "manifest"
        ]

        symbol_report[
            "retention_manifest"
        ] = retention_manifest
        symbol_report[
            "retained_option_row_count"
        ] = len(retained_rows)
        symbol_report[
            "partial_option_quote_row_count"
        ] = len(partial_quote_rows)
        symbol_report[
            "exported_option_quote_row_count"
        ] = len(export_rows)

        fallback_close = next(
            (
                number_or_none(
                    row.get(
                        "underlying_price"
                    )
                )
                for row in raw_rows
                if number_or_none(
                    row.get(
                        "underlying_price"
                    )
                )
                is not None
            ),
            None,
        )

        underlying_row, underlying_diagnostics = (
            extract_underlying_row(
                qb,
                underlying_history_qb,
                equity_symbol,
                ticker,
                run_date,
                fallback_close,
            )
        )

        symbol_report[
            "underlying_diagnostics"
        ] = underlying_diagnostics

        if underlying_row is None:
            underlying_issue_target = (
                "blockers"
                if option_data_required
                else "warnings"
            )

            symbol_report[
                underlying_issue_target
            ].append(
                "underlying_eod_row_not_available"
            )
        else:
            underlying_rows.append(
                underlying_row
            )
            symbol_report[
                "underlying_row_count"
            ] = 1

        if not raw_rows:
            option_issue_target = (
                "blockers"
                if option_data_required
                else "warnings"
            )

            symbol_report[
                option_issue_target
            ].append(
                "option_chain_rows_not_available"
            )

        if not retained_rows:
            option_issue_target = (
                "blockers"
                if option_data_required
                else "warnings"
            )

            symbol_report[
                option_issue_target
            ].append(
                "no_option_rows_survived_retention"
            )

        retained_expirations = sorted({
            str(
                row.get("expiration") or ""
            )
            for row in retained_rows
            if row.get("expiration")
        })

        symbol_report[
            "selected_expirations"
        ] = retained_expirations
        symbol_report[
            "selected_expiration_count"
        ] = len(retained_expirations)

        if len(retained_expirations) < 2:
            option_issue_target = (
                "blockers"
                if option_data_required
                else "warnings"
            )

            symbol_report[
                option_issue_target
            ].append(
                "term_structure_requires_at_least_two_expirations"
            )

        quote_complete_count = sum(
            bool(
                row.get(
                    "quote_complete"
                )
            )
            for row in retained_rows
        )

        greeks_complete_count = sum(
            bool(
                row.get(
                    "greeks_complete"
                )
            )
            for row in retained_rows
        )

        if (
            retained_rows
            and quote_complete_count
            != len(retained_rows)
        ):
            symbol_report[
                "blockers"
            ].append(
                "retained_rows_have_incomplete_quotes"
            )

        if (
            retained_rows
            and greeks_complete_count
            != len(retained_rows)
        ):
            symbol_report[
                "warnings"
            ].append(
                "retained_rows_have_incomplete_greeks_or_iv"
            )

        symbol_universe_rows = (
            build_option_universe_rows(
                export_rows
            )
        )

        option_quote_rows.extend(
            export_rows
        )
        option_universe_rows.extend(
            symbol_universe_rows
        )

        symbol_report[
            "option_universe_row_count"
        ] = len(
            symbol_universe_rows
        )

    except Exception as exc:
        symbol_report[
            "blockers"
        ].append(
            "symbol_export_exception"
        )
        symbol_report[
            "exception"
        ] = (
            f"{type(exc).__name__}: {exc}"
        )

    if symbol_report["blockers"]:
        blockers.append({
            "symbol": ticker,
            "blockers": list(
                symbol_report[
                    "blockers"
                ]
            ),
        })

    if symbol_report["warnings"]:
        warnings.append({
            "symbol": ticker,
            "warnings": list(
                symbol_report[
                    "warnings"
                ]
            ),
        })

    symbol_reports.append(
        symbol_report
    )


underlying_rows.sort(
    key=lambda row: row["symbol"]
)

option_quote_rows.sort(
    key=lambda row: (
        row.get(
            "underlying_symbol"
        )
        or "",
        row.get(
            "expiration"
        )
        or "",
        row.get(
            "right"
        )
        or "",
        number_or_none(
            row.get("strike")
        )
        or 0.0,
        row.get(
            "option_symbol"
        )
        or "",
    )
)

option_universe_rows = (
    build_option_universe_rows(
        option_quote_rows
    )
)


payload_texts = {}
payload_reports = []

for file_name, payload_name, rows in (
    (
        "underlying_eod_prices.json",
        "underlying_eod_prices",
        underlying_rows,
    ),
    (
        "option_universe_eod.json",
        "option_universe_eod",
        option_universe_rows,
    ),
    (
        "option_quote_eod.json",
        "option_quote_eod",
        option_quote_rows,
    ),
):
    key = f"{base_key}/{file_name}"

    encoded, payload_report = (
        encode_payload_wrapper(
            key=key,
            name=payload_name,
            rows=rows,
        )
    )

    payload_texts[file_name] = encoded
    payload_reports.append(
        payload_report
    )

    if SAVE_TO_OBJECT_STORE:
        store_save_text(
            store,
            key,
            encoded,
        )


is_ready = len(blockers) == 0

manifest = {
    "adapter_type": (
        "signalforge_quantconnect_research_daily_eod_combined_exporter"
    ),
    "artifact_type": (
        "signalforge_quantconnect_daily_eod_delta_manifest"
    ),
    "exporter_version": EXPORTER_VERSION,
    "option_quote_export_mode": OPTION_QUOTE_EXPORT_MODE,
    "export_date": run_date.isoformat(),
    "object_store_base_key": base_key,
    "status": (
        "complete"
        if is_ready
        else "blocked"
    ),
    "is_ready": is_ready,
    "blocker_count": len(blockers),
    "blockers": blockers,
    "warning_count": len(warnings),
    "warnings": warnings,
    "symbol_count": len(bundles),
    "symbols": [
        bundle["symbol"]
        for bundle in bundles
    ],
    "underlying_eod_price_row_count": len(
        underlying_rows
    ),
    "option_universe_row_count": len(
        option_universe_rows
    ),
    "option_quote_row_count": len(
        option_quote_rows
    ),
    "requirement_bundle_count": len(
        bundles
    ),
    "selection_policy": {
        "minimum_dte": MIN_DTE,
        "maximum_dte": MAX_DTE,
        "minimum_moneyness": (
            MIN_MONEYNESS
        ),
        "maximum_moneyness": (
            MAX_MONEYNESS
        ),
        "maximum_spread_pct": (
            MAX_SPREAD_PCT
        ),
        "minimum_open_interest": (
            MIN_OPEN_INTEREST
        ),
        "minimum_volume": MIN_VOLUME,
        "general_retention_limit": (
            GENERAL_RETENTION_LIMIT
        ),
        "requirement_retention_limit": (
            REQUIREMENT_RETENTION_LIMIT
        ),
        "total_retention_limit": (
            TOTAL_RETENTION_LIMIT
        ),
        "expiration_policy": (
            "retain_requirement_aware_bounded_surface"
        ),
    },
    "symbol_reports": symbol_reports,
    "payload_reports": payload_reports,
    "explicit_exclusions": [
        "broker_api_calls",
        "order_routing",
        "order_submission",
        "fills",
        "live_execution",
        "slippage_modeling",
        "automatic_close_orders",
        "automatic_roll_orders",
        "automatic_defense_orders",
        "automatic_strategy_changes",
        "automatic_parameter_changes",
        "automatic_pause_actions",
    ],
}

manifest_text = json.dumps(
    manifest,
    separators=(",", ":"),
    sort_keys=True,
    default=str,
)

payload_texts[
    "manifest.json"
] = manifest_text

if SAVE_TO_OBJECT_STORE:
    store_save_text(
        store,
        f"{base_key}/manifest.json",
        manifest_text,
    )


raw_file_records = []

for file_name in REQUIRED_FILES:
    key = f"{base_key}/{file_name}"

    expected_text = payload_texts[
        file_name
    ]

    if SAVE_TO_OBJECT_STORE:
        readback_text = store_read_text(
            store,
            key,
        )
    else:
        readback_text = expected_text

    if readback_text != expected_text:
        raise RuntimeError(
            "Object Store readback mismatch "
            f"for {key}"
        )

    raw_file_records.append({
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
        "raw_text": readback_text,
        "raw_text_sha256": hashlib.sha256(
            readback_text.encode("utf-8")
        ).hexdigest(),
        "error": None,
    })


transport_text, transport_summary = (
    build_transport_block(
        base_key=base_key,
        raw_file_records=raw_file_records,
    )
)


print(
    "SIGNALFORGE_COMBINED_DAILY_EOD_SUMMARY "
    + json.dumps(
        {
            "export_date": run_date.isoformat(),
            "base_key": base_key,
            "is_ready": is_ready,
            "blocker_count": len(blockers),
            "warning_count": len(warnings),
            "symbol_count": len(bundles),
            "underlying_row_count": len(
                underlying_rows
            ),
            "option_universe_row_count": len(
                option_universe_rows
            ),
            "option_quote_row_count": len(
                option_quote_rows
            ),
            "transport_chunk_count": (
                transport_summary[
                    "chunk_count"
                ]
            ),
            "transport_export_sha256": (
                transport_summary[
                    "export_sha256"
                ]
            ),
        },
        separators=(",", ":"),
        sort_keys=True,
    )
)


if EMIT_TRANSPORT_BLOCK:
    print(
        "COPY FROM THE BEGIN MARKER THROUGH THE END MARKER"
    )
    print(
        transport_text
    )