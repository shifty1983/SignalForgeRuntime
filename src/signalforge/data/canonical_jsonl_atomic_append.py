"""Exact-prestate atomic append support for canonical JSONL files."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from signalforge.data.canonical_option_quote_identity import (
    option_quote_key,
    option_quote_key_is_complete,
)


COPY_CHUNK_SIZE = 8 * 1024 * 1024


def _load_json_object(
    path: Path,
) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(value, dict):
        raise RuntimeError(
            f"{path} is not a JSON object."
        )

    return value


def _write_json_object(
    path: Path,
    value: dict[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )


def _first_value(
    row: dict[str, Any],
    fields: Iterable[str],
) -> Any:
    for field in fields:
        value = row.get(field)

        if value is None:
            continue

        if isinstance(value, str):
            value = value.strip()

            if not value:
                continue

        return value

    return ""


def _symbol_of(
    row: dict[str, Any],
) -> str:
    return str(
        _first_value(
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


def _date_of(
    row: dict[str, Any],
) -> str:
    return str(
        _first_value(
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


def _read_append_delta(
    path: Path,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    key_counts: Counter[str] = Counter()
    symbols: set[str] = set()
    dates: set[str] = set()

    rows_with_merge_metadata = 0

    hasher = hashlib.sha256()
    raw_bytes = path.read_bytes()
    hasher.update(
        raw_bytes
    )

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
                row = json.loads(
                    line
                )
            except json.JSONDecodeError as error:
                failures.append({
                    "line_number": line_number,
                    "error_type": type(error).__name__,
                    "error": str(error),
                })
                continue

            if not isinstance(row, dict):
                failures.append({
                    "line_number": line_number,
                    "error": "row_is_not_an_object",
                })
                continue

            if "source_merge_tag" in row:
                rows_with_merge_metadata += 1

            key = option_quote_key(
                row
            )

            key_counts[
                key
            ] += 1

            symbols.add(
                _symbol_of(row)
            )

            dates.add(
                _date_of(row)
            )

            rows.append(
                row
            )

    duplicate_keys = {
        key: count
        for key, count
        in key_counts.items()
        if count > 1
    }

    incomplete_keys = sorted(
        key
        for key in key_counts
        if not option_quote_key_is_complete(
            key
        )
    )

    return {
        "path": str(path),
        "raw_bytes": raw_bytes,
        "sha256": hasher.hexdigest(),
        "size_bytes": len(raw_bytes),
        "row_count": len(rows),
        "rows": rows,
        "keys": set(key_counts),
        "unique_key_count": len(key_counts),
        "duplicate_keys": duplicate_keys,
        "duplicate_key_count": len(
            duplicate_keys
        ),
        "incomplete_keys": incomplete_keys,
        "incomplete_key_count": len(
            incomplete_keys
        ),
        "parse_failures": failures,
        "parse_failure_count": len(
            failures
        ),
        "symbols": sorted(
            value
            for value in symbols
            if value
        ),
        "dates": sorted(
            value
            for value in dates
            if value
        ),
        "rows_with_merge_metadata": (
            rows_with_merge_metadata
        ),
        "ends_with_newline": raw_bytes.endswith(
            (
                b"\n",
                b"\r",
            )
        ),
    }


def _inspect_canonical(
    path: Path,
    *,
    required_keys: set[str],
    target_symbols: set[str],
    target_dates: set[str],
    append_bytes: bytes | None = None,
) -> dict[str, Any]:
    hasher = hashlib.sha256()

    row_count = 0
    target_row_count = 0
    target_parse_failures = []

    collision_key_counts: Counter[str] = Counter()

    symbol_tokens = [
        value.encode(
            "utf-8"
        )
        for value in target_symbols
        if value
    ]

    date_tokens = [
        value.encode(
            "utf-8"
        )
        for value in target_dates
        if value
    ]

    with path.open(
        "rb"
    ) as handle:
        for physical_line_number, raw_line in enumerate(
            handle,
            start=1,
        ):
            hasher.update(
                raw_line
            )

            if not raw_line.strip():
                continue

            row_count += 1

            if symbol_tokens and not any(
                token in raw_line
                for token in symbol_tokens
            ):
                continue

            if date_tokens and not any(
                token in raw_line
                for token in date_tokens
            ):
                continue

            try:
                row = json.loads(
                    raw_line.decode(
                        "utf-8-sig"
                    )
                )
            except (
                UnicodeDecodeError,
                json.JSONDecodeError,
            ) as error:
                target_parse_failures.append({
                    "line_number": physical_line_number,
                    "error_type": type(error).__name__,
                    "error": str(error),
                })
                continue

            if not isinstance(row, dict):
                target_parse_failures.append({
                    "line_number": physical_line_number,
                    "error": "row_is_not_an_object",
                })
                continue

            if (
                target_symbols
                and _symbol_of(row)
                not in target_symbols
            ):
                continue

            if (
                target_dates
                and _date_of(row)
                not in target_dates
            ):
                continue

            target_row_count += 1

            key = option_quote_key(
                row
            )

            if key in required_keys:
                collision_key_counts[
                    key
                ] += 1

    stat = path.stat()

    ends_with_newline = False

    if stat.st_size:
        with path.open(
            "rb"
        ) as handle:
            handle.seek(
                -1,
                os.SEEK_END,
            )

            ends_with_newline = (
                handle.read(1)
                in {
                    b"\n",
                    b"\r",
                }
            )

    base_hasher = hasher.copy()

    separator = (
        b""
        if ends_with_newline
        else b"\n"
    )

    predicted_sha256 = None
    predicted_size_bytes = None

    if append_bytes is not None:
        predicted_hasher = (
            base_hasher.copy()
        )

        predicted_hasher.update(
            separator
        )

        predicted_hasher.update(
            append_bytes
        )

        predicted_sha256 = (
            predicted_hasher.hexdigest()
        )

        predicted_size_bytes = (
            stat.st_size
            + len(separator)
            + len(append_bytes)
        )

    return {
        "path": str(path),
        "sha256": (
            base_hasher.hexdigest()
        ),
        "size_bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "row_count": row_count,
        "ends_with_newline": (
            ends_with_newline
        ),
        "separator_bytes": (
            separator
        ),
        "separator_byte_count": len(
            separator
        ),
        "target_row_count": (
            target_row_count
        ),
        "target_parse_failures": (
            target_parse_failures
        ),
        "target_parse_failure_count": len(
            target_parse_failures
        ),
        "collision_key_counts": dict(
            sorted(
                collision_key_counts.items()
            )
        ),
        "collision_key_count": len(
            collision_key_counts
        ),
        "collision_row_count": sum(
            collision_key_counts.values()
        ),
        "missing_required_keys": sorted(
            required_keys
            - set(
                collision_key_counts
            )
        ),
        "predicted_sha256": (
            predicted_sha256
        ),
        "predicted_size_bytes": (
            predicted_size_bytes
        ),
    }


def build_atomic_append_preflight(
    *,
    canonical_jsonl: str | Path,
    append_delta_jsonl: str | Path,
    output_dir: str | Path,
    allow_already_applied: bool = False,
) -> dict[str, Any]:
    canonical_path = Path(
        canonical_jsonl
    ).resolve()

    delta_path = Path(
        append_delta_jsonl
    ).resolve()

    output_path = Path(
        output_dir
    ).resolve()

    output_path.mkdir(
        parents=True,
        exist_ok=True,
    )

    if not canonical_path.exists():
        raise FileNotFoundError(
            canonical_path
        )

    if not delta_path.exists():
        raise FileNotFoundError(
            delta_path
        )

    delta = _read_append_delta(
        delta_path
    )

    required_keys = set(
        delta["keys"]
    )

    target_symbols = set(
        delta["symbols"]
    )

    target_dates = set(
        delta["dates"]
    )

    canonical = _inspect_canonical(
        canonical_path,
        required_keys=required_keys,
        target_symbols=target_symbols,
        target_dates=target_dates,
        append_bytes=delta["raw_bytes"],
    )

    collision_counts = (
        canonical[
            "collision_key_counts"
        ]
    )

    all_delta_keys_absent = (
        not collision_counts
    )

    all_delta_keys_present_once = (
        len(collision_counts)
        == delta["unique_key_count"]
        and all(
            count == 1
            for count in collision_counts.values()
        )
    )

    partial_or_duplicate_collision = (
        not all_delta_keys_absent
        and not all_delta_keys_present_once
    )

    checks = {
        "delta_row_count_positive": (
            delta["row_count"] > 0
        ),
        "delta_parse_failure_count_is_zero": (
            delta[
                "parse_failure_count"
            ]
            == 0
        ),
        "delta_unique_key_count_matches_rows": (
            delta[
                "unique_key_count"
            ]
            == delta[
                "row_count"
            ]
        ),
        "delta_duplicate_key_count_is_zero": (
            delta[
                "duplicate_key_count"
            ]
            == 0
        ),
        "delta_incomplete_key_count_is_zero": (
            delta[
                "incomplete_key_count"
            ]
            == 0
        ),
        "delta_has_no_merge_metadata": (
            delta[
                "rows_with_merge_metadata"
            ]
            == 0
        ),
        "delta_ends_with_newline": (
            delta[
                "ends_with_newline"
            ]
        ),
        "canonical_target_parse_failure_count_is_zero": (
            canonical[
                "target_parse_failure_count"
            ]
            == 0
        ),
        "collision_state_is_not_partial": (
            not partial_or_duplicate_collision
        ),
        "existing_state_allowed": (
            all_delta_keys_absent
            or (
                allow_already_applied
                and all_delta_keys_present_once
            )
        ),
    }

    if all_delta_keys_absent:
        operation_state = (
            "ready_to_promote"
        )

        predicted_post = {
            "sha256": canonical[
                "predicted_sha256"
            ],
            "size_bytes": canonical[
                "predicted_size_bytes"
            ],
            "row_count": (
                canonical[
                    "row_count"
                ]
                + delta[
                    "row_count"
                ]
            ),
            "separator_byte_count": (
                canonical[
                    "separator_byte_count"
                ]
            ),
        }

    elif (
        allow_already_applied
        and all_delta_keys_present_once
    ):
        operation_state = (
            "already_applied_ready"
        )

        predicted_post = {
            "sha256": canonical[
                "sha256"
            ],
            "size_bytes": canonical[
                "size_bytes"
            ],
            "row_count": canonical[
                "row_count"
            ],
            "separator_byte_count": 0,
        }

    else:
        operation_state = (
            "not_ready_collision_state"
        )

        predicted_post = None

    is_ready = all(
        checks.values()
    )

    promotion_id = (
        "atomic-append-"
        + canonical[
            "sha256"
        ][:12]
        + "-"
        + delta[
            "sha256"
        ][:12]
    )

    report = {
        "adapter_type": (
            "canonical_jsonl_atomic_append_preflight"
        ),
        "artifact_type": (
            "signalforge_canonical_jsonl_atomic_"
            "append_preflight"
        ),
        "is_ready": is_ready,
        "readiness_state": (
            operation_state
            if is_ready
            else
            "atomic_append_preflight_failed"
        ),
        "promotion_id": (
            promotion_id
        ),
        "allow_already_applied": (
            allow_already_applied
        ),
        "checks": checks,
        "canonical": {
            key: value
            for key, value
            in canonical.items()
            if key not in {
                "separator_bytes",
            }
        },
        "append_delta": {
            key: value
            for key, value
            in delta.items()
            if key not in {
                "raw_bytes",
                "rows",
                "keys",
            }
        },
        "collision_state": {
            "all_delta_keys_absent": (
                all_delta_keys_absent
            ),
            "all_delta_keys_present_once": (
                all_delta_keys_present_once
            ),
            "partial_or_duplicate_collision": (
                partial_or_duplicate_collision
            ),
            "collision_key_count": (
                canonical[
                    "collision_key_count"
                ]
            ),
            "collision_row_count": (
                canonical[
                    "collision_row_count"
                ]
            ),
            "missing_delta_key_count": len(
                canonical[
                    "missing_required_keys"
                ]
            ),
        },
        "predicted_post_promotion": (
            predicted_post
        ),
        "policy_guards": {
            "canonical_opened_read_only": True,
            "exact_prestate_recorded": True,
            "exact_delta_sha256_recorded": True,
            "canonical_mutation": False,
            "promotion_candidate_created": False,
        },
    }

    report_path = (
        output_path
        / (
            "signalforge_canonical_jsonl_"
            "atomic_append_preflight.json"
        )
    )

    report[
        "report_path"
    ] = str(
        report_path
    )

    _write_json_object(
        report_path,
        report,
    )

    return report


def promote_from_preflight(
    *,
    preflight_report: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    preflight_path = Path(
        preflight_report
    ).resolve()

    output_path = Path(
        output_dir
    ).resolve()

    output_path.mkdir(
        parents=True,
        exist_ok=True,
    )

    preflight = _load_json_object(
        preflight_path
    )

    if preflight.get(
        "is_ready"
    ) is not True:
        raise RuntimeError(
            "Atomic append preflight is not ready."
        )

    canonical_path = Path(
        preflight[
            "canonical"
        ][
            "path"
        ]
    )

    delta_path = Path(
        preflight[
            "append_delta"
        ][
            "path"
        ]
    )

    promotion_id = str(
        preflight[
            "promotion_id"
        ]
    )

    expected_pre_sha256 = str(
        preflight[
            "canonical"
        ][
            "sha256"
        ]
    )

    expected_pre_size = int(
        preflight[
            "canonical"
        ][
            "size_bytes"
        ]
    )

    expected_pre_rows = int(
        preflight[
            "canonical"
        ][
            "row_count"
        ]
    )

    expected_post = (
        preflight.get(
            "predicted_post_promotion"
        )
        or {}
    )

    delta = _read_append_delta(
        delta_path
    )

    if (
        delta[
            "sha256"
        ]
        != preflight[
            "append_delta"
        ][
            "sha256"
        ]
    ):
        raise RuntimeError(
            "Append delta SHA-256 changed "
            "after preflight."
        )

    required_keys = set(
        delta[
            "keys"
        ]
    )

    target_symbols = set(
        delta[
            "symbols"
        ]
    )

    target_dates = set(
        delta[
            "dates"
        ]
    )

    current = _inspect_canonical(
        canonical_path,
        required_keys=required_keys,
        target_symbols=target_symbols,
        target_dates=target_dates,
        append_bytes=delta[
            "raw_bytes"
        ],
    )

    preflight_state = str(
        preflight.get(
            "readiness_state"
        )
        or ""
    )

    if (
        preflight_state
        == "already_applied_ready"
    ):
        checks = {
            "canonical_sha256_matches_preflight": (
                current[
                    "sha256"
                ]
                == expected_pre_sha256
            ),
            "canonical_size_matches_preflight": (
                current[
                    "size_bytes"
                ]
                == expected_pre_size
            ),
            "canonical_row_count_matches_preflight": (
                current[
                    "row_count"
                ]
                == expected_pre_rows
            ),
            "all_delta_keys_present_once": (
                current[
                    "collision_key_count"
                ]
                == delta[
                    "unique_key_count"
                ]
                and all(
                    count == 1
                    for count
                    in current[
                        "collision_key_counts"
                    ].values()
                )
            ),
            "target_parse_failure_count_is_zero": (
                current[
                    "target_parse_failure_count"
                ]
                == 0
            ),
        }

        report = {
            "adapter_type": (
                "canonical_jsonl_atomic_append_promoter"
            ),
            "artifact_type": (
                "signalforge_canonical_jsonl_atomic_"
                "append_promotion"
            ),
            "is_ready": all(
                checks.values()
            ),
            "readiness_state": (
                "already_applied_verified"
                if all(
                    checks.values()
                )
                else
                "already_applied_verification_failed"
            ),
            "promotion_id": promotion_id,
            "promotion_action": (
                "no_op_already_applied"
            ),
            "checks": checks,
            "canonical": current,
            "append_delta": {
                "row_count": (
                    delta[
                        "row_count"
                    ]
                ),
                "unique_key_count": (
                    delta[
                        "unique_key_count"
                    ]
                ),
                "sha256": (
                    delta[
                        "sha256"
                    ]
                ),
            },
            "backup": {
                "created": False,
            },
            "rollback": {
                "required": False,
                "performed": False,
            },
            "policy_guards": {
                "canonical_mutation": False,
                "atomic_replacement_performed": False,
                "idempotent_no_op": True,
            },
        }

        report_path = (
            output_path
            / (
                "signalforge_canonical_jsonl_"
                "atomic_append_promotion.json"
            )
        )

        report[
            "report_path"
        ] = str(
            report_path
        )

        _write_json_object(
            report_path,
            report,
        )

        return report

    if (
        current[
            "sha256"
        ]
        != expected_pre_sha256
        or current[
            "size_bytes"
        ]
        != expected_pre_size
        or current[
            "row_count"
        ]
        != expected_pre_rows
    ):
        raise RuntimeError(
            "Canonical prestate changed "
            "after preflight."
        )

    if current[
        "collision_key_count"
    ]:
        raise RuntimeError(
            "Delta collisions appeared "
            "after preflight."
        )

    candidate_path = (
        canonical_path.parent
        / (
            "."
            + canonical_path.name
            + "."
            + promotion_id
            + ".candidate.tmp"
        )
    )

    backup_path = (
        canonical_path.parent
        / (
            canonical_path.name
            + "."
            + promotion_id
            + ".prepromotion.hardlink"
        )
    )

    failed_path = (
        canonical_path.parent
        / (
            "."
            + canonical_path.name
            + "."
            + promotion_id
            + ".failed-postcheck"
        )
    )

    candidate_path.unlink(
        missing_ok=True
    )

    failed_path.unlink(
        missing_ok=True
    )

    source_hasher = hashlib.sha256()
    candidate_hasher = hashlib.sha256()

    copied_bytes = 0
    copied_rows = 0

    separator = (
        b""
        if current[
            "ends_with_newline"
        ]
        else b"\n"
    )

    canonical_stat_before = {
        "size_bytes": (
            canonical_path.stat().st_size
        ),
        "mtime_ns": (
            canonical_path.stat().st_mtime_ns
        ),
    }

    with canonical_path.open(
        "rb"
    ) as source_handle:
        with candidate_path.open(
            "wb"
        ) as candidate_handle:
            while True:
                chunk = source_handle.read(
                    COPY_CHUNK_SIZE
                )

                if not chunk:
                    break

                source_hasher.update(
                    chunk
                )

                candidate_hasher.update(
                    chunk
                )

                candidate_handle.write(
                    chunk
                )

                copied_bytes += len(
                    chunk
                )

                copied_rows += chunk.count(
                    b"\n"
                )

            candidate_handle.write(
                separator
            )

            candidate_hasher.update(
                separator
            )

            candidate_handle.write(
                delta[
                    "raw_bytes"
                ]
            )

            candidate_hasher.update(
                delta[
                    "raw_bytes"
                ]
            )

            candidate_handle.flush()

            os.fsync(
                candidate_handle.fileno()
            )

    try:
        shutil.copymode(
            canonical_path,
            candidate_path,
        )
    except OSError:
        pass

    expected_post_sha256 = str(
        expected_post.get(
            "sha256"
        )
        or ""
    )

    expected_post_size = int(
        expected_post.get(
            "size_bytes"
        )
        or 0
    )

    expected_post_rows = int(
        expected_post.get(
            "row_count"
        )
        or 0
    )

    candidate_checks = {
        "copied_pre_sha256_matches": (
            source_hasher.hexdigest()
            == expected_pre_sha256
        ),
        "copied_pre_size_matches": (
            copied_bytes
            == expected_pre_size
        ),
        "copied_pre_row_count_matches": (
            copied_rows
            == expected_pre_rows
        ),
        "candidate_sha256_matches": (
            candidate_hasher.hexdigest()
            == expected_post_sha256
        ),
        "candidate_size_matches": (
            candidate_path.stat().st_size
            == expected_post_size
        ),
        "candidate_row_count_matches": (
            copied_rows
            + delta[
                "row_count"
            ]
            == expected_post_rows
        ),
        "canonical_stat_unchanged_during_copy": (
            canonical_stat_before
            == {
                "size_bytes": (
                    canonical_path.stat().st_size
                ),
                "mtime_ns": (
                    canonical_path.stat().st_mtime_ns
                ),
            }
        ),
    }

    if not all(
        candidate_checks.values()
    ):
        candidate_path.unlink(
            missing_ok=True
        )

        raise RuntimeError(
            "Atomic append candidate validation failed."
        )

    if backup_path.exists():
        if not os.path.samefile(
            backup_path,
            canonical_path,
        ):
            raise RuntimeError(
                "Existing backup path is not "
                "the canonical prestate inode."
            )

        backup_created = False

    else:
        os.link(
            canonical_path,
            backup_path,
        )

        if not os.path.samefile(
            backup_path,
            canonical_path,
        ):
            raise RuntimeError(
                "Hardlink backup verification failed."
            )

        backup_created = True

    replacement_performed = False
    rollback_performed = False

    try:
        os.replace(
            candidate_path,
            canonical_path,
        )

        replacement_performed = True

        post = _inspect_canonical(
            canonical_path,
            required_keys=required_keys,
            target_symbols=target_symbols,
            target_dates=target_dates,
        )

        post_checks = {
            "post_sha256_matches": (
                post[
                    "sha256"
                ]
                == expected_post_sha256
            ),
            "post_size_matches": (
                post[
                    "size_bytes"
                ]
                == expected_post_size
            ),
            "post_row_count_matches": (
                post[
                    "row_count"
                ]
                == expected_post_rows
            ),
            "all_delta_keys_present_once": (
                post[
                    "collision_key_count"
                ]
                == delta[
                    "unique_key_count"
                ]
                and all(
                    count == 1
                    for count
                    in post[
                        "collision_key_counts"
                    ].values()
                )
            ),
            "post_target_parse_failure_count_is_zero": (
                post[
                    "target_parse_failure_count"
                ]
                == 0
            ),
            "candidate_path_consumed": (
                not candidate_path.exists()
            ),
            "canonical_separated_from_backup_inode": (
                not os.path.samefile(
                    canonical_path,
                    backup_path,
                )
            ),
        }

        if not all(
            post_checks.values()
        ):
            raise RuntimeError(
                "Atomic append postcheck failed."
            )

    except Exception:
        if replacement_performed:
            os.replace(
                canonical_path,
                failed_path,
            )

            os.replace(
                backup_path,
                canonical_path,
            )

            rollback_performed = True

        else:
            candidate_path.unlink(
                missing_ok=True
            )

        raise

    report = {
        "adapter_type": (
            "canonical_jsonl_atomic_append_promoter"
        ),
        "artifact_type": (
            "signalforge_canonical_jsonl_atomic_"
            "append_promotion"
        ),
        "is_ready": True,
        "readiness_state": (
            "canonical_jsonl_atomically_appended"
        ),
        "promotion_id": promotion_id,
        "promotion_action": (
            "atomic_replace"
        ),
        "pre_promotion": {
            "sha256": (
                expected_pre_sha256
            ),
            "size_bytes": (
                expected_pre_size
            ),
            "row_count": (
                expected_pre_rows
            ),
        },
        "append_delta": {
            "path": str(
                delta_path
            ),
            "sha256": (
                delta[
                    "sha256"
                ]
            ),
            "row_count": (
                delta[
                    "row_count"
                ]
            ),
            "unique_key_count": (
                delta[
                    "unique_key_count"
                ]
            ),
        },
        "candidate": {
            "sha256": (
                candidate_hasher.hexdigest()
            ),
            "size_bytes": (
                expected_post_size
            ),
            "checks": (
                candidate_checks
            ),
            "replacement_performed": True,
        },
        "post_promotion": post,
        "post_checks": post_checks,
        "backup": {
            "path": str(
                backup_path
            ),
            "created": (
                backup_created
            ),
            "exists": (
                backup_path.exists()
            ),
        },
        "rollback": {
            "required": False,
            "performed": (
                rollback_performed
            ),
        },
        "policy_guards": {
            "exact_prestate_required": True,
            "exact_delta_sha256_required": True,
            "candidate_verified_before_replace": True,
            "hardlink_rollback_checkpoint_created": True,
            "canonical_replaced_atomically": True,
            "complete_post_hash_verified": True,
            "all_delta_keys_verified": True,
            "automatic_rollback_enabled": True,
        },
    }

    report_path = (
        output_path
        / (
            "signalforge_canonical_jsonl_"
            "atomic_append_promotion.json"
        )
    )

    report[
        "report_path"
    ] = str(
        report_path
    )

    _write_json_object(
        report_path,
        report,
    )

    return report


__all__ = [
    "build_atomic_append_preflight",
    "promote_from_preflight",
]
