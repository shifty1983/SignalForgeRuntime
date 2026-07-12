"""Build dated strategy contract requirements from upstream candidate rows."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from signalforge.engines.options.strategy_contract_requirements import (
    POLICY_VERSION as CONTRACT_POLICY_VERSION,
    ContractRequirementError,
    compile_strategy_contract_requirements,
    load_strategy_execution_rows,
)


POLICY_VERSION = "dated_strategy_contract_requirements_v1"

SYMBOL_FIELDS = (
    "symbol",
    "underlying_symbol",
    "asset_symbol",
    "ticker",
)

DATE_FIELDS = (
    "decision_date",
    "date",
    "quote_date",
    "as_of_date",
    "asof_date",
    "signal_date",
    "trade_date",
)

STRATEGY_FIELDS = (
    "strategy",
    "strategy_name",
)

RIGHT_FIELDS = (
    "right_hint",
    "option_right",
    "candidate_right",
    "contract_right",
    "right",
)

CANDIDATE_ID_FIELDS = (
    "candidate_id",
    "strategy_candidate_id",
    "row_id",
    "decision_id",
)


class DatedRequirementError(ValueError):
    """Raised when a dated candidate cannot be normalized or compiled."""


def _stable_json(
    value: Any,
) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _digest(
    value: Any,
) -> str:
    return hashlib.sha256(
        _stable_json(value).encode(
            "utf-8"
        )
    ).hexdigest()


def _first_value(
    row: dict[str, Any],
    fields: tuple[str, ...],
) -> Any:
    for field in fields:
        if field not in row:
            continue

        value = row.get(field)

        if value is None:
            continue

        if (
            isinstance(value, str)
            and not value.strip()
        ):
            continue

        return value

    return None


def _required_text(
    value: Any,
    *,
    field: str,
) -> str:
    if value is None:
        raise DatedRequirementError(
            f"Missing required field: {field}"
        )

    if isinstance(
        value,
        (
            dict,
            list,
            tuple,
            set,
        ),
    ):
        raise DatedRequirementError(
            f"{field} must be scalar."
        )

    text = str(
        value
    ).strip()

    if not text:
        raise DatedRequirementError(
            f"{field} cannot be empty."
        )

    return text


def _normalize_symbol(
    value: Any,
) -> str:
    return _required_text(
        value,
        field="symbol",
    ).upper()


def _normalize_date(
    value: Any,
) -> str:
    text = _required_text(
        value,
        field="decision_date",
    )

    if (
        len(text) == 8
        and text.isdigit()
    ):
        text = (
            text[:4]
            + "-"
            + text[4:6]
            + "-"
            + text[6:8]
        )

    try:
        normalized = date.fromisoformat(
            text[:10]
        )
    except ValueError as error:
        raise DatedRequirementError(
            f"Invalid decision date: {text!r}"
        ) from error

    return normalized.isoformat()


def _normalize_strategy(
    value: Any,
) -> str:
    return _required_text(
        value,
        field="strategy",
    ).lower()


def _normalize_right(
    value: Any,
) -> str | None:
    if value is None:
        return None

    text = _required_text(
        value,
        field="right_hint",
    ).lower()

    call_values = {
        "call",
        "c",
        "optionright.call",
    }

    put_values = {
        "put",
        "p",
        "optionright.put",
    }

    if text in call_values:
        return "call"

    if text in put_values:
        return "put"

    if text.endswith(
        ".call"
    ):
        return "call"

    if text.endswith(
        ".put"
    ):
        return "put"

    raise DatedRequirementError(
        f"Unsupported right hint: {value!r}"
    )


def _candidate_identity(
    row: dict[str, Any],
    *,
    symbol: str,
    decision_date: str,
    strategy: str,
    right_hint: str | None,
) -> tuple[str | None, str]:
    source_id = _first_value(
        row,
        CANDIDATE_ID_FIELDS,
    )

    normalized_source_id = (
        str(source_id).strip()
        if source_id is not None
        else None
    )

    identity_payload = {
        "symbol": symbol,
        "decision_date": (
            decision_date
        ),
        "strategy": strategy,
        "right_hint": right_hint,
        "source_candidate_id": (
            normalized_source_id
        ),
        "source_row": (
            row
            if normalized_source_id is None
            else None
        ),
    }

    return (
        normalized_source_id,
        _digest(
            identity_payload
        ),
    )


def normalize_candidate_row(
    row: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(
        row,
        dict,
    ):
        raise DatedRequirementError(
            "Candidate row must be an object."
        )

    symbol = _normalize_symbol(
        _first_value(
            row,
            SYMBOL_FIELDS,
        )
    )

    decision_date = _normalize_date(
        _first_value(
            row,
            DATE_FIELDS,
        )
    )

    strategy = _normalize_strategy(
        _first_value(
            row,
            STRATEGY_FIELDS,
        )
    )

    right_value = _first_value(
        row,
        RIGHT_FIELDS,
    )

    right_hint = _normalize_right(
        right_value
    )

    (
        source_candidate_id,
        source_candidate_key,
    ) = _candidate_identity(
        row,
        symbol=symbol,
        decision_date=decision_date,
        strategy=strategy,
        right_hint=right_hint,
    )

    return {
        "symbol": symbol,
        "decision_date": (
            decision_date
        ),
        "strategy": strategy,
        "right_hint": right_hint,
        "source_candidate_id": (
            source_candidate_id
        ),
        "source_candidate_key": (
            source_candidate_key
        ),
    }


def compile_dated_candidate_requirement(
    candidate_row: dict[str, Any],
    *,
    strategy_rows: dict[
        str,
        dict[str, Any],
    ],
    source_path: str,
    source_row_number: int,
    source_boundary: str,
) -> dict[str, Any]:
    candidate = normalize_candidate_row(
        candidate_row
    )

    strategy = candidate[
        "strategy"
    ]

    strategy_row = strategy_rows.get(
        strategy
    )

    if strategy_row is None:
        raise DatedRequirementError(
            f"Unsupported strategy: {strategy}"
        )

    if strategy_row.get(
        "enabled"
    ) is not True:
        raise DatedRequirementError(
            f"Strategy is not enabled: {strategy}"
        )

    try:
        compiled = (
            compile_strategy_contract_requirements(
                strategy_row,
                right_hint=candidate[
                    "right_hint"
                ],
            )
        )
    except ContractRequirementError as error:
        raise DatedRequirementError(
            f"{strategy}: {error}"
        ) from error

    return {
        "contract": (
            "dated_strategy_contract_requirements"
        ),
        "policy_version": (
            POLICY_VERSION
        ),
        "contract_policy_version": (
            CONTRACT_POLICY_VERSION
        ),
        "symbol": candidate[
            "symbol"
        ],
        "decision_date": candidate[
            "decision_date"
        ],
        "strategy": strategy,
        "right_hint": candidate[
            "right_hint"
        ],
        "right_resolution": compiled[
            "right_resolution"
        ],
        "position_type": compiled.get(
            "position_type"
        ),
        "directional_bias": compiled.get(
            "directional_bias"
        ),
        "structure": compiled[
            "structure"
        ],
        "requirement_count": compiled[
            "requirement_count"
        ],
        "requirements": compiled[
            "requirements"
        ],
        "source_contract": (
            "historical_strategy_candidate_rows"
        ),
        "source_boundary": (
            source_boundary
        ),
        "source_candidate_path": (
            source_path
        ),
        "source_row_number": (
            source_row_number
        ),
        "source_candidate_id": candidate[
            "source_candidate_id"
        ],
        "source_candidate_key": candidate[
            "source_candidate_key"
        ],
    }


def _contract_view(
    row: dict[str, Any],
) -> dict[str, Any]:
    return {
        "strategy": row[
            "strategy"
        ],
        "right_hint": row[
            "right_hint"
        ],
        "right_resolution": row[
            "right_resolution"
        ],
        "position_type": row.get(
            "position_type"
        ),
        "directional_bias": row.get(
            "directional_bias"
        ),
        "structure": row[
            "structure"
        ],
        "requirements": row[
            "requirements"
        ],
    }


def build_symbol_date_bundles(
    requirement_rows: list[
        dict[str, Any]
    ],
) -> list[dict[str, Any]]:
    groups: dict[
        tuple[str, str],
        dict[str, Any],
    ] = {}

    for row in requirement_rows:
        key = (
            row["decision_date"],
            row["symbol"],
        )

        group = groups.setdefault(
            key,
            {
                "candidate_count": 0,
                "candidate_strategy_counts": (
                    Counter()
                ),
                "contracts": {},
            },
        )

        group[
            "candidate_count"
        ] += 1

        group[
            "candidate_strategy_counts"
        ][
            row["strategy"]
        ] += 1

        contract = _contract_view(
            row
        )

        contract_key = _digest(
            contract
        )

        group["contracts"][
            contract_key
        ] = contract

    bundles = []

    for (
        decision_date,
        symbol,
    ), group in sorted(
        groups.items()
    ):
        contracts = sorted(
            group[
                "contracts"
            ].values(),
            key=lambda item: (
                item["strategy"],
                str(
                    item.get(
                        "right_hint"
                    )
                    or ""
                ),
                _stable_json(
                    item
                ),
            ),
        )

        retention_requirements = []

        for contract in contracts:
            for requirement in contract[
                "requirements"
            ]:
                retention_requirements.append({
                    "strategy": contract[
                        "strategy"
                    ],
                    "right_hint": contract[
                        "right_hint"
                    ],
                    "right_resolution": contract[
                        "right_resolution"
                    ],
                    **requirement,
                })

        retention_requirements.sort(
            key=lambda item: (
                item["strategy"],
                item.get(
                    "role",
                    "",
                ),
                item.get(
                    "right",
                    "",
                ),
                item.get(
                    "selector",
                    "",
                ),
                _stable_json(
                    item
                ),
            )
        )

        strategies = sorted({
            contract["strategy"]
            for contract in contracts
        })

        bundles.append({
            "contract": (
                "dated_symbol_contract_"
                "requirement_bundle"
            ),
            "policy_version": (
                POLICY_VERSION
            ),
            "contract_policy_version": (
                CONTRACT_POLICY_VERSION
            ),
            "symbol": symbol,
            "decision_date": (
                decision_date
            ),
            "candidate_count": group[
                "candidate_count"
            ],
            "strategy_count": len(
                strategies
            ),
            "strategies": strategies,
            "candidate_strategy_counts": dict(
                sorted(
                    group[
                        "candidate_strategy_counts"
                    ].items()
                )
            ),
            "strategy_contract_count": len(
                contracts
            ),
            "strategy_contracts": (
                contracts
            ),
            "retention_requirement_count": len(
                retention_requirements
            ),
            "retention_requirements": (
                retention_requirements
            ),
            "source_boundary": (
                "upstream_family_gated_"
                "strategy_candidates"
            ),
        })

    return bundles


def _contains_key(
    value: Any,
    prohibited_key: str,
) -> bool:
    if isinstance(value, dict):
        if prohibited_key in value:
            return True

        return any(
            _contains_key(
                child,
                prohibited_key,
            )
            for child in value.values()
        )

    if isinstance(value, list):
        return any(
            _contains_key(
                child,
                prohibited_key,
            )
            for child in value
        )

    return False


def build_dated_strategy_contract_requirements(
    candidate_rows: Iterable[
        tuple[int, dict[str, Any]]
    ],
    *,
    execution_map_path: str | Path,
    source_path: str,
    source_boundary: str,
) -> dict[str, Any]:
    strategy_rows = (
        load_strategy_execution_rows(
            execution_map_path
        )
    )

    input_count = 0
    normalized_count = 0
    duplicate_count = 0

    failures = []

    unique_rows: dict[
        tuple[
            str,
            str,
            str,
            str | None,
            str,
        ],
        dict[str, Any],
    ] = {}

    for (
        source_row_number,
        candidate_row,
    ) in candidate_rows:
        input_count += 1

        try:
            compiled = (
                compile_dated_candidate_requirement(
                    candidate_row,
                    strategy_rows=strategy_rows,
                    source_path=source_path,
                    source_row_number=(
                        source_row_number
                    ),
                    source_boundary=(
                        source_boundary
                    ),
                )
            )

            normalized_count += 1

            key = (
                compiled[
                    "decision_date"
                ],
                compiled[
                    "symbol"
                ],
                compiled[
                    "strategy"
                ],
                compiled[
                    "right_hint"
                ],
                compiled[
                    "source_candidate_key"
                ],
            )

            if key in unique_rows:
                duplicate_count += 1
                continue

            unique_rows[key] = compiled

        except Exception as error:
            if len(
                failures
            ) < 200:
                failures.append({
                    "source_row_number": (
                        source_row_number
                    ),
                    "error_type": (
                        type(error).__name__
                    ),
                    "error": str(error),
                    "symbol": (
                        candidate_row.get(
                            "symbol"
                        )
                        if isinstance(
                            candidate_row,
                            dict,
                        )
                        else None
                    ),
                    "date": (
                        candidate_row.get(
                            "decision_date",
                            candidate_row.get(
                                "date"
                            ),
                        )
                        if isinstance(
                            candidate_row,
                            dict,
                        )
                        else None
                    ),
                    "strategy": (
                        candidate_row.get(
                            "strategy",
                            candidate_row.get(
                                "strategy_name"
                            ),
                        )
                        if isinstance(
                            candidate_row,
                            dict,
                        )
                        else None
                    ),
                })

    requirement_rows = sorted(
        unique_rows.values(),
        key=lambda row: (
            row["decision_date"],
            row["symbol"],
            row["strategy"],
            str(
                row.get(
                    "right_hint"
                )
                or ""
            ),
            row[
                "source_candidate_key"
            ],
        ),
    )

    bundles = build_symbol_date_bundles(
        requirement_rows
    )

    strategy_counts = Counter(
        row["strategy"]
        for row in requirement_rows
    )

    right_resolution_counts = Counter(
        row[
            "right_resolution"
        ]
        for row in requirement_rows
    )

    selector_counts = Counter()

    for row in requirement_rows:
        for requirement in row[
            "requirements"
        ]:
            selector_counts[
                requirement[
                    "selector"
                ]
            ] += 1

    unique_symbols = sorted({
        row["symbol"]
        for row in requirement_rows
    })

    unique_dates = sorted({
        row["decision_date"]
        for row in requirement_rows
    })

    unique_strategies = sorted({
        row["strategy"]
        for row in requirement_rows
    })

    blockers = []

    if failures:
        blockers.append(
            "candidate_requirement_"
            "compilation_failures"
        )

    if not requirement_rows:
        blockers.append(
            "no_dated_requirement_rows"
        )

    if not bundles:
        blockers.append(
            "no_symbol_date_bundles"
        )

    if _contains_key(
        requirement_rows,
        "top_contract_delta",
    ):
        blockers.append(
            "circular_top_contract_delta_"
            "dependency"
        )

    summary = {
        "adapter_type": (
            "dated_strategy_contract_"
            "requirements_builder"
        ),
        "artifact_type": (
            "signalforge_dated_strategy_"
            "contract_requirements"
        ),
        "contract": (
            "dated_strategy_contract_"
            "requirements"
        ),
        "policy_version": (
            POLICY_VERSION
        ),
        "contract_policy_version": (
            CONTRACT_POLICY_VERSION
        ),
        "is_ready": not blockers,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "input_candidate_row_count": (
            input_count
        ),
        "normalized_candidate_row_count": (
            normalized_count
        ),
        "duplicate_candidate_row_count": (
            duplicate_count
        ),
        "output_requirement_row_count": len(
            requirement_rows
        ),
        "symbol_date_bundle_count": len(
            bundles
        ),
        "unique_symbol_count": len(
            unique_symbols
        ),
        "unique_date_count": len(
            unique_dates
        ),
        "unique_strategy_count": len(
            unique_strategies
        ),
        "symbols": unique_symbols,
        "date_min": (
            unique_dates[0]
            if unique_dates
            else None
        ),
        "date_max": (
            unique_dates[-1]
            if unique_dates
            else None
        ),
        "strategies": (
            unique_strategies
        ),
        "strategy_counts": dict(
            sorted(
                strategy_counts.items()
            )
        ),
        "right_resolution_counts": dict(
            sorted(
                right_resolution_counts.items()
            )
        ),
        "selector_counts": dict(
            sorted(
                selector_counts.items()
            )
        ),
        "failure_count": (
            input_count
            - normalized_count
        ),
        "failures": failures,
        "source_candidate_path": (
            source_path
        ),
        "source_boundary": (
            source_boundary
        ),
        "execution_map_path": str(
            execution_map_path
        ),
        "policy_guards": {
            "uses_stage41e25_core_engine": True,
            "uses_execution_map_ranges": True,
            "converts_ranges_to_midpoints": False,
            "uses_top_contract_delta": False,
            "accepts_symbol_date_strategy": True,
            "produces_symbol_date_bundles": True,
            "downstream_execution_source_allowed": False,
        },
        "canonical_mutation_policy": (
            "read_only_no_append"
        ),
    }

    return {
        "requirement_rows": (
            requirement_rows
        ),
        "bundle_rows": bundles,
        "summary": summary,
    }
