"""Validate corrected canonical option quote identity without mutation."""

from __future__ import annotations

import inspect
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from signalforge.data.canonical_options_data_backfill_merge_cli import (
    normalize_row,
    quote_key,
    quote_quality,
)


staging_path = Path(
    os.environ["SF_STAGE41E35B_STAGING"]
)

canonical_path = Path(
    os.environ["SF_STAGE41E35B_CANONICAL"]
)

output_dir = Path(
    os.environ["SF_STAGE41E35B_OUTPUT"]
)

output_dir.mkdir(
    parents=True,
    exist_ok=True,
)


def read_jsonl(
    path: Path,
) -> list[dict[str, Any]]:
    rows = []

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(
            handle,
            start=1,
        ):
            line = line.strip()

            if not line:
                continue

            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"{path}:{line_number}: {error}"
                ) from error

            if not isinstance(row, dict):
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    "row is not an object"
                )

            rows.append(row)

    return rows


def first_value(
    row: dict[str, Any],
    fields: tuple[str, ...],
) -> Any:
    for field in fields:
        value = row.get(field)

        if value is not None:
            return value

    return None


def symbol_of(
    row: dict[str, Any],
) -> str:
    return str(
        first_value(
            row,
            (
                "underlying_symbol",
                "underlying",
                "symbol",
                "asset_symbol",
                "ticker",
            ),
        )
        or ""
    ).strip().upper()


def date_of(
    row: dict[str, Any],
) -> str:
    return str(
        first_value(
            row,
            (
                "quote_date",
                "date",
                "decision_date",
                "as_of_date",
                "asof_date",
                "trade_date",
            ),
        )
        or ""
    ).strip()[:10]


def json_safe_quality(
    value: Any,
) -> Any:
    if isinstance(value, tuple):
        return list(value)

    return value


staging_rows = read_jsonl(
    staging_path
)

canonical_stat_before = {
    "size": canonical_path.stat().st_size,
    "mtime_ns": canonical_path.stat().st_mtime_ns,
}


staging_by_key = {}
staging_key_counts = Counter()
right_counts = Counter()
staging_symbols = set()
staging_dates = set()
normalization_failures = []


for row_number, row in enumerate(
    staging_rows,
    start=1,
):
    try:
        normalized = normalize_row(
            row,
            "backfill",
        )

        key = quote_key(
            normalized
        )

        quality = quote_quality(
            normalized
        )

    except Exception as error:
        normalization_failures.append({
            "row_number": row_number,
            "error_type": type(error).__name__,
            "error": str(error),
        })
        continue

    staging_key_counts[key] += 1

    staging_by_key[key] = {
        "normalized": normalized,
        "quality": quality,
    }

    key_right = key.rsplit(
        "|",
        1,
    )[-1]

    right_counts[
        key_right
    ] += 1

    staging_symbols.add(
        symbol_of(
            normalized
        )
    )

    staging_dates.add(
        date_of(
            normalized
        )
    )


duplicate_staging_keys = {
    key: count
    for key, count
    in staging_key_counts.items()
    if count > 1
}


target_symbols = {
    value
    for value in staging_symbols
    if value
}

target_dates = {
    value
    for value in staging_dates
    if value
}


canonical_line_count = 0
canonical_parse_failure_count = 0
canonical_target_row_count = 0

canonical_match_counts = Counter()
canonical_matches = {}


with canonical_path.open(
    "r",
    encoding="utf-8-sig",
    errors="replace",
) as handle:
    for line_number, line in enumerate(
        handle,
        start=1,
    ):
        line = line.strip()

        if not line:
            continue

        canonical_line_count += 1

        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            canonical_parse_failure_count += 1
            continue

        if not isinstance(row, dict):
            canonical_parse_failure_count += 1
            continue

        if (
            symbol_of(row) not in target_symbols
            or date_of(row) not in target_dates
        ):
            continue

        canonical_target_row_count += 1

        try:
            normalized = normalize_row(
                row,
                "base",
            )

            key = quote_key(
                normalized
            )

            if key not in staging_by_key:
                continue

            quality = quote_quality(
                normalized
            )

        except Exception:
            continue

        canonical_match_counts[
            key
        ] += 1

        current = canonical_matches.get(
            key
        )

        if (
            current is None
            or quality > current["quality"]
        ):
            canonical_matches[key] = {
                "line_number": line_number,
                "quality": quality,
            }


action_counts = Counter()
collision_details = []


for key, staging_item in staging_by_key.items():
    canonical_item = canonical_matches.get(
        key
    )

    if canonical_item is None:
        action_counts[
            "backfill_added"
        ] += 1
        continue

    if (
        staging_item["quality"]
        > canonical_item["quality"]
    ):
        action = "backfill_replaced"

    else:
        action = (
            "backfill_duplicate_not_better"
        )

    action_counts[
        action
    ] += 1

    collision_details.append({
        "quote_key": key,
        "action": action,
        "canonical_match_count": (
            canonical_match_counts[key]
        ),
        "canonical_line_number": (
            canonical_item[
                "line_number"
            ]
        ),
        "canonical_quality": (
            json_safe_quality(
                canonical_item[
                    "quality"
                ]
            )
        ),
        "staging_quality": (
            json_safe_quality(
                staging_item[
                    "quality"
                ]
            )
        ),
    })


duplicate_canonical_keys = {
    key: count
    for key, count
    in canonical_match_counts.items()
    if count > 1
}


canonical_stat_after = {
    "size": canonical_path.stat().st_size,
    "mtime_ns": canonical_path.stat().st_mtime_ns,
}

canonical_unchanged = (
    canonical_stat_before
    == canonical_stat_after
)


quote_key_source = inspect.getsource(
    quote_key
)


blockers = []

if normalization_failures:
    blockers.append(
        "staging_normalization_failures"
    )

if len(staging_rows) != 40:
    blockers.append(
        "unexpected_staging_row_count"
    )

if len(staging_by_key) != 40:
    blockers.append(
        "corrected_quote_key_not_unique"
    )

if duplicate_staging_keys:
    blockers.append(
        "duplicate_corrected_staging_keys"
    )

if staging_symbols != {"XRT"}:
    blockers.append(
        "unexpected_staging_symbols"
    )

if staging_dates != {"2026-04-30"}:
    blockers.append(
        "unexpected_staging_dates"
    )

if right_counts.get(
    "call",
    0,
) != 22:
    blockers.append(
        "corrected_call_count_mismatch"
    )

if right_counts.get(
    "put",
    0,
) != 18:
    blockers.append(
        "corrected_put_count_mismatch"
    )

if set(
    right_counts
) != {
    "call",
    "put",
}:
    blockers.append(
        "unexpected_corrected_right_values"
    )

if sum(
    action_counts.values()
) != len(
    staging_rows
):
    blockers.append(
        "prospective_action_count_mismatch"
    )

if duplicate_canonical_keys:
    blockers.append(
        "duplicate_corrected_keys_in_canonical"
    )

if canonical_parse_failure_count:
    blockers.append(
        "canonical_jsonl_parse_failures"
    )

if not canonical_unchanged:
    blockers.append(
        "canonical_changed_during_audit"
    )

if 'row.get("right")' not in quote_key_source:
    blockers.append(
        "quote_key_right_fallback_missing"
    )


report = {
    "adapter_type": (
        "stage41e35b_corrected_merge_key_auditor"
    ),
    "artifact_type": (
        "signalforge_corrected_option_quote_identity_audit"
    ),
    "is_ready": not blockers,
    "readiness_state": (
        "corrected_merge_key_ready"
        if not blockers
        else "corrected_merge_key_failed"
    ),
    "blocker_count": len(
        blockers
    ),
    "blockers": blockers,
    "staging_row_count": len(
        staging_rows
    ),
    "corrected_unique_quote_key_count": len(
        staging_by_key
    ),
    "duplicate_corrected_staging_key_count": len(
        duplicate_staging_keys
    ),
    "right_counts": dict(
        sorted(
            right_counts.items()
        )
    ),
    "staging_symbols": sorted(
        staging_symbols
    ),
    "staging_dates": sorted(
        staging_dates
    ),
    "canonical_line_count": (
        canonical_line_count
    ),
    "canonical_target_symbol_date_row_count": (
        canonical_target_row_count
    ),
    "canonical_collision_count": len(
        canonical_matches
    ),
    "duplicate_corrected_canonical_key_count": len(
        duplicate_canonical_keys
    ),
    "prospective_merge_action_counts": dict(
        sorted(
            action_counts.items()
        )
    ),
    "canonical_unchanged": (
        canonical_unchanged
    ),
    "quote_key_source": (
        quote_key_source
    ),
    "collision_details": (
        collision_details
    ),
    "normalization_failure_count": len(
        normalization_failures
    ),
    "normalization_failures": (
        normalization_failures
    ),
    "policy_guards": {
        "merge_owner_patched": True,
        "uses_underlying_date_expiration_strike_right": True,
        "right_falls_back_to_v21_right_field": True,
        "uses_option_symbol_as_identity": False,
        "canonical_opened_read_only": True,
        "merge_cli_executed": False,
        "canonical_mutation": False,
    },
}


report_path = (
    output_dir
    / (
        "signalforge_corrected_merge_key_audit.json"
    )
)

report_path.write_text(
    json.dumps(
        report,
        indent=2,
        sort_keys=True,
        default=str,
    )
    + "\n",
    encoding="utf-8",
)


compact = {
    "is_ready": report[
        "is_ready"
    ],
    "readiness_state": report[
        "readiness_state"
    ],
    "blocker_count": report[
        "blocker_count"
    ],
    "blockers": report[
        "blockers"
    ],
    "staging_row_count": report[
        "staging_row_count"
    ],
    "corrected_unique_quote_key_count": (
        report[
            "corrected_unique_quote_key_count"
        ]
    ),
    "duplicate_corrected_staging_key_count": (
        report[
            "duplicate_corrected_staging_key_count"
        ]
    ),
    "right_counts": report[
        "right_counts"
    ],
    "canonical_target_symbol_date_row_count": (
        report[
            "canonical_target_symbol_date_row_count"
        ]
    ),
    "canonical_collision_count": report[
        "canonical_collision_count"
    ],
    "duplicate_corrected_canonical_key_count": (
        report[
            "duplicate_corrected_canonical_key_count"
        ]
    ),
    "prospective_merge_action_counts": (
        report[
            "prospective_merge_action_counts"
        ]
    ),
    "canonical_unchanged": report[
        "canonical_unchanged"
    ],
    "policy_guards": report[
        "policy_guards"
    ],
}


print(
    "\n--- Stage 41E35B corrected "
    "merge-key audit compact ---"
)

print(
    json.dumps(
        compact,
        indent=2,
        sort_keys=True,
    )
)

print(
    "\nReport:",
    report_path,
)

if blockers:
    raise SystemExit(1)
