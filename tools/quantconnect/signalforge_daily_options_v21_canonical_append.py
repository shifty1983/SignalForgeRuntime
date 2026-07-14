from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


EXPECTED_FIELDS = {
    "abs_delta",
    "adapter_type",
    "artifact_type",
    "ask",
    "bid",
    "contract",
    "delta",
    "dte",
    "expiration",
    "gamma",
    "greeks_complete",
    "implied_volatility",
    "is_call",
    "is_put",
    "liquidity_tier",
    "log_moneyness",
    "mid_price",
    "moneyness",
    "open_interest",
    "open_interest_available",
    "option_symbol",
    "quote_complete",
    "quote_date",
    "right",
    "spread",
    "spread_pct",
    "strike",
    "theta",
    "underlying_price",
    "underlying_symbol",
    "vega",
    "volume",
    "volume_available",
}

REQUIRED_NON_NULL_FIELDS = {
    "adapter_type",
    "artifact_type",
    "contract",
    "option_symbol",
    "quote_date",
    "underlying_symbol",
    "expiration",
    "dte",
    "right",
    "strike",
    "underlying_price",
    "bid",
    "ask",
    "mid_price",
    "spread",
    "spread_pct",
    "implied_volatility",
    "delta",
    "abs_delta",
    "gamma",
    "theta",
    "vega",
    "open_interest",
    "liquidity_tier",
}

FINITE_NUMBER_FIELDS = {
    "bid",
    "ask",
    "mid_price",
    "spread",
    "spread_pct",
    "implied_volatility",
    "delta",
    "abs_delta",
    "gamma",
    "theta",
    "vega",
    "strike",
    "underlying_price",
    "moneyness",
    "log_moneyness",
}

BOOLEAN_FIELDS = {
    "greeks_complete",
    "is_call",
    "is_put",
    "open_interest_available",
    "quote_complete",
    "volume_available",
}

ALLOWED_LIQUIDITY_TIERS = {
    "A",
    "B",
    "C",
    "D",
    "quote_incomplete",
}

EXPECTED_ADAPTER_TYPE = (
    "option_contract_execution_features_v21_builder"
)

EXPECTED_ARTIFACT_TYPE = (
    "signalforge_option_contract_execution_features_v21"
)

EXPECTED_CONTRACT = (
    "option_contract_execution_features_v21"
)


def utc_timestamp() -> str:
    return datetime.now(
        timezone.utc
    ).strftime("%Y%m%dT%H%M%SZ")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def atomic_write_json(
    path: Path,
    payload: dict[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_path = path.with_name(
        path.name + ".tmp"
    )

    with temp_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as handle:
        json.dump(
            payload,
            handle,
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(
        temp_path,
        path,
    )


def build_key(
    row: dict[str, Any],
) -> tuple[str, str, str]:
    return (
        str(row.get("quote_date") or ""),
        str(row.get("underlying_symbol") or ""),
        str(row.get("option_symbol") or ""),
    )


def validate_finite_number(
    row: dict[str, Any],
    field: str,
    line_number: int,
) -> None:
    value = row.get(field)

    if value is None:
        return

    if isinstance(value, bool):
        raise ValueError(
            f"Line {line_number}: "
            f"{field} is boolean, not numeric"
        )

    try:
        numeric_value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Line {line_number}: "
            f"{field} is not numeric: {value!r}"
        ) from exc

    if not math.isfinite(numeric_value):
        raise ValueError(
            f"Line {line_number}: "
            f"{field} is not finite"
        )


def normalize_row_bytes(
    row: dict[str, Any],
) -> bytes:
    return (
        json.dumps(
            row,
            separators=(",", ":"),
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def load_and_validate_incoming(
    path: Path,
    expected_row_count: int | None,
) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(
            f"Incoming v21 file not found: {path}"
        )

    rows: list[dict[str, Any]] = []
    normalized_lines: list[bytes] = []
    keys: set[tuple[str, str, str]] = set()

    duplicate_keys: list[
        tuple[str, str, str]
    ] = []

    tier_counts: Counter[str] = Counter()
    quote_date_counts: Counter[str] = Counter()
    symbol_counts: Counter[str] = Counter()

    with path.open(
        "r",
        encoding="utf-8-sig",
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
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Incoming JSON error at "
                    f"line {line_number}: {exc}"
                ) from exc

            if not isinstance(row, dict):
                raise ValueError(
                    f"Line {line_number}: "
                    "row is not a JSON object"
                )

            actual_fields = set(row)

            if actual_fields != EXPECTED_FIELDS:
                missing = sorted(
                    EXPECTED_FIELDS - actual_fields
                )
                extra = sorted(
                    actual_fields - EXPECTED_FIELDS
                )

                raise ValueError(
                    f"Line {line_number}: "
                    f"v21 field mismatch; "
                    f"missing={missing}; extra={extra}"
                )

            for field in REQUIRED_NON_NULL_FIELDS:
                if row.get(field) is None:
                    raise ValueError(
                        f"Line {line_number}: "
                        f"required field is null: {field}"
                    )

            for field in FINITE_NUMBER_FIELDS:
                validate_finite_number(
                    row=row,
                    field=field,
                    line_number=line_number,
                )

            for field in BOOLEAN_FIELDS:
                if not isinstance(
                    row.get(field),
                    bool,
                ):
                    raise ValueError(
                        f"Line {line_number}: "
                        f"{field} must be boolean"
                    )

            if (
                row.get("adapter_type")
                != EXPECTED_ADAPTER_TYPE
            ):
                raise ValueError(
                    f"Line {line_number}: "
                    "incorrect adapter_type"
                )

            if (
                row.get("artifact_type")
                != EXPECTED_ARTIFACT_TYPE
            ):
                raise ValueError(
                    f"Line {line_number}: "
                    "incorrect artifact_type"
                )

            if (
                row.get("contract")
                != EXPECTED_CONTRACT
            ):
                raise ValueError(
                    f"Line {line_number}: "
                    "incorrect contract identifier"
                )

            tier = str(
                row.get("liquidity_tier")
            )

            if tier not in ALLOWED_LIQUIDITY_TIERS:
                raise ValueError(
                    f"Line {line_number}: "
                    f"invalid liquidity tier: {tier}"
                )

            if (
                row.get("quote_complete") is True
                and tier == "quote_incomplete"
            ):
                raise ValueError(
                    f"Line {line_number}: "
                    "quote_complete row classified "
                    "as quote_incomplete"
                )

            key = build_key(row)

            if not all(key):
                raise ValueError(
                    f"Line {line_number}: "
                    f"incomplete canonical key: {key}"
                )

            if key in keys:
                duplicate_keys.append(key)
            else:
                keys.add(key)

            rows.append(row)
            normalized_lines.append(
                normalize_row_bytes(row)
            )

            tier_counts[tier] += 1
            quote_date_counts[key[0]] += 1
            symbol_counts[key[1]] += 1

    if not rows:
        raise ValueError(
            "Incoming v21 file contains no rows"
        )

    if duplicate_keys:
        raise ValueError(
            "Incoming v21 file contains duplicate "
            f"canonical keys: {duplicate_keys[:5]}"
        )

    if (
        expected_row_count is not None
        and len(rows) != expected_row_count
    ):
        raise ValueError(
            f"Expected {expected_row_count} rows, "
            f"found {len(rows)}"
        )

    payload_bytes = b"".join(
        normalized_lines
    )

    return {
        "rows": rows,
        "keys": keys,
        "payload_bytes": payload_bytes,
        "row_count": len(rows),
        "payload_sha256": sha256_bytes(
            payload_bytes
        ),
        "payload_size_bytes": len(
            payload_bytes
        ),
        "liquidity_tier_counts": dict(
            sorted(tier_counts.items())
        ),
        "quote_date_counts": dict(
            sorted(quote_date_counts.items())
        ),
        "underlying_symbol_counts": dict(
            sorted(symbol_counts.items())
        ),
    }


def scan_canonical(
    target_path: Path,
    incoming_keys: set[
        tuple[str, str, str]
    ],
) -> dict[str, Any]:
    if not target_path.exists():
        raise FileNotFoundError(
            f"Canonical v21 file not found: "
            f"{target_path}"
        )

    key_dates = {
        key[0].encode("utf-8")
        for key in incoming_keys
    }

    key_symbols = {
        key[1].encode("utf-8")
        for key in incoming_keys
    }

    digest = hashlib.sha256()
    row_count = 0
    matches: list[dict[str, Any]] = []

    with target_path.open("rb") as handle:
        for line_number, raw_line in enumerate(
            handle,
            start=1,
        ):
            digest.update(raw_line)

            stripped = raw_line.strip()

            if not stripped:
                continue

            row_count += 1

            if not any(
                value in raw_line
                for value in key_dates
            ):
                continue

            if not any(
                value in raw_line
                for value in key_symbols
            ):
                continue

            try:
                row = json.loads(
                    stripped.decode("utf-8")
                )
            except Exception as exc:
                raise ValueError(
                    "Canonical JSON parse failure at "
                    f"line {line_number}: {exc}"
                ) from exc

            key = build_key(row)

            if key in incoming_keys:
                matches.append({
                    "line_number": line_number,
                    "quote_date": key[0],
                    "underlying_symbol": key[1],
                    "option_symbol": key[2],
                })

    return {
        "row_count": row_count,
        "sha256": digest.hexdigest(),
        "digest_state": digest,
        "matches": matches,
    }


def target_needs_newline(
    target_path: Path,
) -> bool:
    size = target_path.stat().st_size

    if size == 0:
        return False

    with target_path.open("rb") as handle:
        handle.seek(-1, os.SEEK_END)
        return handle.read(1) != b"\n"


def verify_appended_region(
    target_path: Path,
    original_size: int,
    expected_bytes: bytes,
    expected_keys: set[
        tuple[str, str, str]
    ],
    prefix_size: int,
) -> dict[str, Any]:
    with target_path.open("rb") as handle:
        handle.seek(original_size)
        actual_bytes = handle.read()

    if actual_bytes != expected_bytes:
        raise RuntimeError(
            "Appended byte verification failed"
        )

    row_bytes = actual_bytes[prefix_size:]
    verified_keys: set[
        tuple[str, str, str]
    ] = set()

    verified_row_count = 0

    for line_number, raw_line in enumerate(
        row_bytes.splitlines(),
        start=1,
    ):
        if not raw_line.strip():
            continue

        row = json.loads(
            raw_line.decode("utf-8")
        )

        key = build_key(row)

        if key in verified_keys:
            raise RuntimeError(
                "Duplicate key detected in appended "
                f"region: {key}"
            )

        verified_keys.add(key)
        verified_row_count += 1

    if verified_keys != expected_keys:
        missing = sorted(
            expected_keys - verified_keys
        )[:10]

        unexpected = sorted(
            verified_keys - expected_keys
        )[:10]

        raise RuntimeError(
            "Appended key verification failed; "
            f"missing={missing}; "
            f"unexpected={unexpected}"
        )

    return {
        "verified_row_count": (
            verified_row_count
        ),
        "verified_key_count": len(
            verified_keys
        ),
        "verified_append_sha256": (
            sha256_bytes(actual_bytes)
        ),
    }


def acquire_lock(
    lock_path: Path,
) -> int:
    try:
        descriptor = os.open(
            lock_path,
            os.O_CREAT
            | os.O_EXCL
            | os.O_WRONLY,
        )
    except FileExistsError as exc:
        raise RuntimeError(
            f"Append lock already exists: "
            f"{lock_path}"
        ) from exc

    os.write(
        descriptor,
        (
            f"pid={os.getpid()}\n"
            f"created_utc={utc_timestamp()}\n"
        ).encode("utf-8"),
    )

    os.fsync(descriptor)

    return descriptor


def release_lock(
    descriptor: int | None,
    lock_path: Path,
) -> None:
    if descriptor is not None:
        try:
            os.close(descriptor)
        except OSError:
            pass

    try:
        lock_path.unlink(
            missing_ok=True
        )
    except OSError:
        pass


def main() -> int:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--incoming",
        required=True,
    )

    parser.add_argument(
        "--target",
        required=True,
    )

    parser.add_argument(
        "--journal-dir",
        required=True,
    )

    parser.add_argument(
        "--expected-row-count",
        type=int,
        default=None,
    )

    parser.add_argument(
        "--apply",
        action="store_true",
    )

    args = parser.parse_args()

    incoming_path = Path(
        args.incoming
    ).resolve()

    target_path = Path(
        args.target
    ).resolve()

    journal_dir = Path(
        args.journal_dir
    ).resolve()

    journal_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    run_id = (
        "signalforge_v21_append_"
        + utc_timestamp()
    )

    journal_path = (
        journal_dir
        / f"{run_id}.json"
    )

    incoming = load_and_validate_incoming(
        path=incoming_path,
        expected_row_count=(
            args.expected_row_count
        ),
    )

    stat_before_scan = target_path.stat()

    canonical_scan = scan_canonical(
        target_path=target_path,
        incoming_keys=incoming["keys"],
    )

    stat_after_scan = target_path.stat()

    if (
        stat_before_scan.st_size
        != stat_after_scan.st_size
        or stat_before_scan.st_mtime_ns
        != stat_after_scan.st_mtime_ns
    ):
        raise RuntimeError(
            "Canonical target changed during "
            "duplicate-key scan"
        )

    existing_matches = (
        canonical_scan["matches"]
    )

    blockers: list[str] = []

    if existing_matches:
        blockers.append(
            "incoming_keys_already_exist_in_canonical"
        )

    needs_newline = target_needs_newline(
        target_path
    )

    prefix = (
        b"\n"
        if needs_newline
        else b""
    )

    append_bytes = (
        prefix
        + incoming["payload_bytes"]
    )

    projected_size = (
        stat_after_scan.st_size
        + len(append_bytes)
    )

    preflight_report = {
        "adapter_type": (
            "signalforge_daily_options_v21_"
            "canonical_appender"
        ),
        "artifact_type": (
            "signalforge_daily_options_v21_"
            "canonical_append"
        ),
        "run_id": run_id,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "apply_requested": bool(args.apply),
        "mutation_state": (
            "pending_apply"
            if args.apply
            else "dry_run"
        ),
        "incoming_path": str(
            incoming_path
        ),
        "target_path": str(
            target_path
        ),
        "incoming_row_count": (
            incoming["row_count"]
        ),
        "incoming_unique_key_count": len(
            incoming["keys"]
        ),
        "incoming_payload_size_bytes": (
            incoming["payload_size_bytes"]
        ),
        "incoming_payload_sha256": (
            incoming["payload_sha256"]
        ),
        "liquidity_tier_counts": (
            incoming[
                "liquidity_tier_counts"
            ]
        ),
        "quote_date_counts": (
            incoming["quote_date_counts"]
        ),
        "underlying_symbol_counts": (
            incoming[
                "underlying_symbol_counts"
            ]
        ),
        "canonical_rows_scanned": (
            canonical_scan["row_count"]
        ),
        "canonical_pre_size_bytes": (
            stat_after_scan.st_size
        ),
        "canonical_pre_sha256": (
            canonical_scan["sha256"]
        ),
        "existing_canonical_match_count": len(
            existing_matches
        ),
        "existing_match_samples": (
            existing_matches[:10]
        ),
        "target_needed_leading_newline": (
            needs_newline
        ),
        "append_size_bytes": len(
            append_bytes
        ),
        "append_sha256": sha256_bytes(
            append_bytes
        ),
        "projected_post_size_bytes": (
            projected_size
        ),
        "recommended_write_action": (
            "stream_append"
            if not existing_matches
            else "stream_rewrite_with_replacements"
        ),
        "journal_path": str(
            journal_path
        ),
    }

    atomic_write_json(
        journal_path,
        preflight_report,
    )

    if blockers:
        print(
            json.dumps(
                preflight_report,
                indent=2,
                sort_keys=True,
            )
        )
        return 1

    if not args.apply:
        preflight_report[
            "closure_state"
        ] = (
            "daily_options_v21_"
            "canonical_append_ready"
        )

        atomic_write_json(
            journal_path,
            preflight_report,
        )

        print(
            json.dumps(
                preflight_report,
                indent=2,
                sort_keys=True,
            )
        )

        return 0

    lock_path = target_path.with_name(
        target_path.name
        + ".append.lock"
    )

    lock_descriptor: int | None = None
    write_started = False
    original_size = (
        stat_after_scan.st_size
    )

    try:
        lock_descriptor = acquire_lock(
            lock_path
        )

        stat_before_write = (
            target_path.stat()
        )

        if (
            stat_before_write.st_size
            != stat_after_scan.st_size
            or stat_before_write.st_mtime_ns
            != stat_after_scan.st_mtime_ns
        ):
            raise RuntimeError(
                "Canonical target changed after "
                "preflight and before append"
            )

        preflight_report[
            "mutation_state"
        ] = "append_in_progress"

        atomic_write_json(
            journal_path,
            preflight_report,
        )

        with target_path.open("ab") as handle:
            write_started = True

            handle.write(
                append_bytes
            )

            handle.flush()
            os.fsync(handle.fileno())

        post_stat = target_path.stat()

        if (
            post_stat.st_size
            != projected_size
        ):
            raise RuntimeError(
                "Canonical post-append size mismatch; "
                f"expected={projected_size}; "
                f"actual={post_stat.st_size}"
            )

        verification = verify_appended_region(
            target_path=target_path,
            original_size=original_size,
            expected_bytes=append_bytes,
            expected_keys=incoming["keys"],
            prefix_size=len(prefix),
        )

        post_digest = canonical_scan[
            "digest_state"
        ].copy()

        post_digest.update(
            append_bytes
        )

        preflight_report.update({
            "is_ready": True,
            "closure_state": (
                "daily_options_v21_"
                "canonical_append_applied"
            ),
            "mutation_state": "applied",
            "canonical_post_size_bytes": (
                post_stat.st_size
            ),
            "canonical_post_sha256": (
                post_digest.hexdigest()
            ),
            "appended_row_count": (
                verification[
                    "verified_row_count"
                ]
            ),
            "verified_key_count": (
                verification[
                    "verified_key_count"
                ]
            ),
            "verified_append_sha256": (
                verification[
                    "verified_append_sha256"
                ]
            ),
            "rollback_offset_bytes": (
                original_size
            ),
        })

        atomic_write_json(
            journal_path,
            preflight_report,
        )

        print(
            json.dumps(
                preflight_report,
                indent=2,
                sort_keys=True,
            )
        )

        return 0

    except Exception as exc:
        rollback_error = None

        if write_started:
            try:
                with target_path.open(
                    "r+b"
                ) as handle:
                    handle.truncate(
                        original_size
                    )
                    handle.flush()
                    os.fsync(
                        handle.fileno()
                    )
            except Exception as rollback_exc:
                rollback_error = repr(
                    rollback_exc
                )

        preflight_report.update({
            "is_ready": False,
            "closure_state": (
                "daily_options_v21_"
                "canonical_append_failed"
            ),
            "mutation_state": (
                "rolled_back"
                if (
                    write_started
                    and rollback_error is None
                )
                else "rollback_failed"
                if write_started
                else "not_mutated"
            ),
            "error": repr(exc),
            "rollback_attempted": (
                write_started
            ),
            "rollback_error": (
                rollback_error
            ),
            "rollback_offset_bytes": (
                original_size
            ),
        })

        atomic_write_json(
            journal_path,
            preflight_report,
        )

        print(
            json.dumps(
                preflight_report,
                indent=2,
                sort_keys=True,
            ),
            file=sys.stderr,
        )

        return 1

    finally:
        release_lock(
            descriptor=lock_descriptor,
            lock_path=lock_path,
        )


if __name__ == "__main__":
    raise SystemExit(main())