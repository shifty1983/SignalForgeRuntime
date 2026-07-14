from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterator

from signalforge.data.canonical_option_quote_identity import (
    option_quote_key,
)
from signalforge.options_execution.option_contract_execution_features_v21 import (
    build_feature_row,
)


REPO_ROOT = Path(__file__).resolve().parents[3]

DEFAULT_OUTPUT_ROOT = (
    REPO_ROOT
    / "artifacts"
    / "daily_eod_refresh"
)

DEFAULT_CANONICAL_OPTIONS = (
    REPO_ROOT
    / "data"
    / "canonical"
    / "signalforge_pipeline"
    / "00_qc_source_root"
    / "source_raw"
    / "options_data"
    / "signalforge_option_contract_execution_features_v21.jsonl"
)

DEFAULT_CANONICAL_MARKET_PRICE = (
    REPO_ROOT
    / "data"
    / "canonical"
    / "signalforge_pipeline"
    / "00_qc_source_root"
    / "source_raw"
    / "market_price"
    / "signalforge_qc_replay_market_price_behavior_input.json"
)

DECODER_PATH = (
    REPO_ROOT
    / "tools"
    / "quantconnect"
    / "decode_signalforge_daily_eod_chunk_export.py"
)

EXPECTED_PRICE_FIELDS = {
    "close",
    "date",
    "high",
    "low",
    "open",
    "source_request_id",
    "source_result_dir",
    "symbol",
    "volume",
}


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        while True:
            chunk = handle.read(
                8 * 1024 * 1024
            )

            if not chunk:
                break

            digest.update(chunk)

    return digest.hexdigest()


def write_json(
    path: Path,
    value: Any,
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


def write_jsonl(
    path: Path,
    rows: list[dict[str, Any]],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    row,
                    separators=(",", ":"),
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(value, dict):
        raise RuntimeError(
            f"Expected JSON object: {path}"
        )

    return value


def iter_jsonl(
    path: Path,
) -> Iterator[
    tuple[int, dict[str, Any]]
]:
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
                value = json.loads(line)

            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    f"invalid JSON: {error}"
                ) from error

            if not isinstance(value, dict):
                raise RuntimeError(
                    f"{path}:{line_number}: "
                    "row is not a JSON object."
                )

            yield line_number, value


def run_command(
    arguments: list[str],
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        arguments,
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    if result.stdout:
        print(
            result.stdout,
            end="",
        )

    if result.stderr:
        print(
            result.stderr,
            file=sys.stderr,
            end="",
        )

    return result


def symbol_of(
    row: dict[str, Any],
) -> str:
    return str(
        row.get("symbol")
        or row.get("underlying_symbol")
        or ""
    ).strip().upper()


def date_of(
    row: dict[str, Any],
) -> str:
    return str(
        row.get("date")
        or row.get("quote_date")
        or ""
    ).strip()[:10]


def price_key(
    row: dict[str, Any],
) -> str:
    return (
        symbol_of(row)
        + "|"
        + date_of(row)
    )


def values_equal(
    left: Any,
    right: Any,
) -> bool:
    if left is None and right is None:
        return True

    if left is None or right is None:
        return False

    try:
        return (
            Decimal(str(left))
            == Decimal(str(right))
        )

    except (
        InvalidOperation,
        TypeError,
        ValueError,
    ):
        return str(left) == str(right)


def warning_text(
    value: Any,
) -> str:
    if isinstance(value, str):
        return value

    return json.dumps(
        value,
        separators=(",", ":"),
        sort_keys=True,
        default=str,
    )



def reset_directory(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)

    path.mkdir(
        parents=True,
        exist_ok=True,
    )


def decode_export(
    *,
    chunk_export: Path,
    decode_dir: Path,
    expected_date: str,
) -> dict[str, Any]:
    reset_directory(
        decode_dir
    )

    result = run_command([
        sys.executable,
        str(DECODER_PATH),
        "--chunk-export",
        str(chunk_export),
        "--output-dir",
        str(decode_dir),
    ])

    summary_path = (
        decode_dir
        / "signalforge_daily_eod_chunk_decode_summary.json"
    )

    manifest_path = (
        decode_dir
        / "decoded"
        / "manifest.json"
    )

    if not summary_path.exists():
        raise RuntimeError(
            "Decoder did not create its summary."
        )

    if not manifest_path.exists():
        raise RuntimeError(
            "Decoder did not create the manifest."
        )

    summary = load_json(
        summary_path
    )

    manifest = load_json(
        manifest_path
    )

    blockers = []

    if result.returncode != 0:
        blockers.append(
            "decoder_exit_code_nonzero"
        )

    if summary.get("is_ready") is not True:
        blockers.append(
            "decode_summary_not_ready"
        )

    if manifest.get("is_ready") is not True:
        blockers.append(
            "decoded_manifest_not_ready"
        )

    manifest_date = str(
        manifest.get(
            "export_date",
            "",
        )
    )[:10]

    if manifest_date != expected_date:
        blockers.append(
            "decoded_manifest_date_mismatch"
        )

    decoded_data_dir = (
        decode_dir
        / "decoded"
    )

    required_files = {
        "manifest": manifest_path,
        "underlying": (
            decoded_data_dir
            / "underlying_eod_prices.jsonl"
        ),
        "option_universe": (
            decoded_data_dir
            / "option_universe_eod.jsonl"
        ),
        "option_quotes": (
            decoded_data_dir
            / "option_quote_eod.jsonl"
        ),
    }

    missing_files = [
        str(path)
        for path in required_files.values()
        if not path.exists()
    ]

    if missing_files:
        blockers.append(
            "decoded_required_files_missing"
        )

    return {
        "is_ready": len(blockers) == 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "exit_code": result.returncode,
        "summary_path": str(
            summary_path.resolve()
        ),
        "manifest_path": str(
            manifest_path.resolve()
        ),
        "decoded_data_dir": str(
            decoded_data_dir.resolve()
        ),
        "manifest": manifest,
        "summary": summary,
        "required_files": {
            key: str(path.resolve())
            for key, path
            in required_files.items()
        },
        "missing_files": missing_files,
    }


def first_jsonl_row(
    path: Path,
) -> dict[str, Any]:
    for _line_number, row in iter_jsonl(
        path
    ):
        return row

    raise RuntimeError(
        f"JSONL file is empty: {path}"
    )


def build_option_delta(
    *,
    source_jsonl: Path,
    canonical_jsonl: Path,
    expected_date: str,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_jsonl = (
        output_dir
        / "signalforge_option_contract_execution_features_v21_delta.jsonl"
    )

    summary_path = (
        output_dir
        / "signalforge_option_contract_execution_features_v21_delta_summary.json"
    )

    reject_path = (
        output_dir
        / "signalforge_option_contract_execution_features_v21_delta_rejects.jsonl"
    )

    canonical_sample = first_jsonl_row(
        canonical_jsonl
    )

    canonical_fields = set(
        canonical_sample
    )

    output_rows = []
    failures = []
    key_counts: Counter[str] = Counter()
    symbol_counts: Counter[str] = Counter()
    liquidity_counts: Counter[str] = Counter()

    input_row_count = 0
    field_contract_mismatch_count = 0
    date_mismatch_count = 0

    for line_number, source_row in iter_jsonl(
        source_jsonl
    ):
        input_row_count += 1

        try:
            source_bid = source_row.get("bid")
            source_ask = source_row.get("ask")
            source_bid_size = source_row.get(
                "bid_size"
            )
            source_ask_size = source_row.get(
                "ask_size"
            )

            degenerate_zero_size_locked_quote = (
                source_bid is not None
                and source_ask is not None
                and float(source_bid)
                == float(source_ask)
                and (
                    source_bid_size is None
                    or float(source_bid_size) <= 0
                )
                and (
                    source_ask_size is None
                    or float(source_ask_size) <= 0
                )
            )

            if degenerate_zero_size_locked_quote:
                raise RuntimeError(
                    "degenerate_zero_size_locked_quote"
                )

            feature = build_feature_row(
                source_row
            )

            if not isinstance(
                feature,
                dict,
            ):
                raise RuntimeError(
                    "build_feature_row returned "
                    "a non-object."
                )

            feature_date = date_of(
                feature
            )

            if feature_date != expected_date:
                date_mismatch_count += 1

                raise RuntimeError(
                    "unexpected_quote_date:"
                    f"{feature_date!r}"
                )

            if set(feature) != canonical_fields:
                field_contract_mismatch_count += 1

                raise RuntimeError(
                    "canonical_field_contract_mismatch"
                )

            if "source_merge_tag" in feature:
                raise RuntimeError(
                    "source_merge_tag_present"
                )

            key = option_quote_key(
                feature
            )

            key_counts[key] += 1

            symbol_counts[
                str(
                    feature.get(
                        "underlying_symbol",
                        "",
                    )
                )
            ] += 1

            liquidity_counts[
                str(
                    feature.get(
                        "liquidity_tier",
                        "",
                    )
                )
            ] += 1

            output_rows.append(
                feature
            )

        except Exception as error:
            failures.append({
                "source_line_number": (
                    line_number
                ),
                "error_type": (
                    type(error).__name__
                ),
                "error": str(error),
                "row": source_row,
            })

    duplicate_keys = {
        key: count
        for key, count
        in sorted(
            key_counts.items()
        )
        if count > 1
    }

    blockers = []

    if input_row_count <= 0:
        blockers.append(
            "option_input_empty"
        )

    if failures:
        blockers.append(
            "option_feature_build_failures"
        )

    if len(output_rows) != input_row_count:
        blockers.append(
            "option_output_row_count_mismatch"
        )

    if duplicate_keys:
        blockers.append(
            "option_duplicate_keys"
        )

    if field_contract_mismatch_count:
        blockers.append(
            "option_field_contract_mismatch"
        )

    if date_mismatch_count:
        blockers.append(
            "option_date_mismatch"
        )

    write_jsonl(
        output_jsonl,
        output_rows,
    )

    write_jsonl(
        reject_path,
        failures,
    )

    summary = {
        "is_ready": len(blockers) == 0,
        "readiness_state": (
            "v21_option_delta_ready"
            if not blockers
            else "v21_option_delta_blocked"
        ),
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "expected_date": expected_date,
        "input_path": str(
            source_jsonl.resolve()
        ),
        "input_row_count": (
            input_row_count
        ),
        "output_path": str(
            output_jsonl.resolve()
        ),
        "output_row_count": len(
            output_rows
        ),
        "output_unique_key_count": len(
            key_counts
        ),
        "output_sha256": sha256_path(
            output_jsonl
        ),
        "duplicate_key_count": len(
            duplicate_keys
        ),
        "failure_count": len(
            failures
        ),
        "field_contract_mismatch_count": (
            field_contract_mismatch_count
        ),
        "date_mismatch_count": (
            date_mismatch_count
        ),
        "symbol_count": len(
            symbol_counts
        ),
        "liquidity_tier_counts": dict(
            sorted(
                liquidity_counts.items()
            )
        ),
        "reject_path": str(
            reject_path.resolve()
        ),
    }

    write_json(
        summary_path,
        summary,
    )

    summary[
        "summary_path"
    ] = str(
        summary_path.resolve()
    )

    return summary


def run_option_preflight(
    *,
    canonical_jsonl: Path,
    delta_jsonl: Path,
    output_dir: Path,
) -> dict[str, Any]:
    reset_directory(
        output_dir
    )

    result = run_command([
        sys.executable,
        "-m",
        "signalforge.data.canonical_jsonl_atomic_append_cli",
        "preflight",
        "--canonical-jsonl",
        str(canonical_jsonl),
        "--append-delta-jsonl",
        str(delta_jsonl),
        "--output-dir",
        str(output_dir),
        "--allow-already-applied",
    ])

    report_path = (
        output_dir
        / "signalforge_canonical_jsonl_atomic_append_preflight.json"
    )

    if not report_path.exists():
        raise RuntimeError(
            "Option preflight report was not created."
        )

    report = load_json(
        report_path
    )

    report[
        "cli_exit_code"
    ] = result.returncode

    report[
        "report_path"
    ] = str(
        report_path.resolve()
    )

    return report


def normalize_price_row(
    *,
    row: dict[str, Any],
    field_order: list[str],
    expected_date: str,
    source_request_id: str,
    source_result_dir: str,
) -> dict[str, Any]:
    symbol = symbol_of(row)
    row_date = date_of(row)

    if not symbol:
        raise RuntimeError(
            "underlying_symbol_missing"
        )

    if row_date != expected_date:
        raise RuntimeError(
            "underlying_date_mismatch:"
            f"{row_date!r}"
        )

    for field in (
        "open",
        "high",
        "low",
        "close",
        "volume",
    ):
        if row.get(field) is None:
            raise RuntimeError(
                "underlying_field_missing:"
                + field
            )

    values = {
        "close": row.get("close"),
        "date": row_date,
        "high": row.get("high"),
        "low": row.get("low"),
        "open": row.get("open"),
        "source_request_id": (
            source_request_id
        ),
        "source_result_dir": (
            source_result_dir
        ),
        "symbol": symbol,
        "volume": row.get("volume"),
    }

    normalized = {
        field: values[field]
        for field in field_order
    }

    if set(normalized) != EXPECTED_PRICE_FIELDS:
        raise RuntimeError(
            "underlying_field_contract_mismatch"
        )

    return normalized


def market_price_preflight(
    *,
    canonical_json: Path,
    delta_jsonl: Path,
    manifest_path: Path,
    expected_date: str,
    output_dir: Path,
) -> dict[str, Any]:
    reset_directory(
        output_dir
    )

    canonical = load_json(
        canonical_json
    )

    manifest = load_json(
        manifest_path
    )

    price_rows = canonical.get(
        "price_rows"
    )

    if not isinstance(
        price_rows,
        list,
    ):
        raise RuntimeError(
            "Canonical market-price artifact "
            "does not contain price_rows."
        )

    if not price_rows:
        raise RuntimeError(
            "Canonical market-price rows are empty."
        )

    first_row = price_rows[0]

    if not isinstance(first_row, dict):
        raise RuntimeError(
            "Canonical market-price row "
            "is not an object."
        )

    field_order = list(
        first_row.keys()
    )

    blockers = []
    warnings = []
    failures = []

    if set(field_order) != EXPECTED_PRICE_FIELDS:
        blockers.append(
            "canonical_market_price_field_contract_unexpected"
        )

    if canonical.get(
        "row_count"
    ) != len(price_rows):
        blockers.append(
            "canonical_market_price_row_count_mismatch"
        )

    if manifest.get("is_ready") is not True:
        blockers.append(
            "decoded_manifest_not_ready"
        )

    manifest_date = str(
        manifest.get(
            "export_date",
            "",
        )
    )[:10]

    if manifest_date != expected_date:
        blockers.append(
            "decoded_manifest_date_mismatch"
        )

    source_request_id = str(
        manifest.get(
            "object_store_base_key",
            "",
        )
    ).strip()

    if not source_request_id:
        blockers.append(
            "object_store_base_key_missing"
        )

    source_result_dir = str(
        manifest_path.parent.resolve()
    )

    canonical_key_counts: Counter[str] = Counter()
    canonical_rows_by_key = {}
    canonical_date_counts: Counter[str] = Counter()

    for row in price_rows:
        if not isinstance(row, dict):
            blockers.append(
                "canonical_market_price_row_not_object"
            )
            continue

        key = price_key(row)

        canonical_key_counts[
            key
        ] += 1

        canonical_rows_by_key.setdefault(
            key,
            row,
        )

        canonical_date_counts[
            date_of(row)
        ] += 1

    normalized_rows = []
    delta_key_counts: Counter[str] = Counter()

    for line_number, row in iter_jsonl(
        delta_jsonl
    ):
        try:
            normalized = normalize_price_row(
                row=row,
                field_order=field_order,
                expected_date=expected_date,
                source_request_id=(
                    source_request_id
                ),
                source_result_dir=(
                    source_result_dir
                ),
            )

            normalized_rows.append(
                normalized
            )

            delta_key_counts[
                price_key(normalized)
            ] += 1

        except Exception as error:
            failures.append({
                "source_line_number": (
                    line_number
                ),
                "error_type": (
                    type(error).__name__
                ),
                "error": str(error),
                "row": row,
            })

    duplicate_delta_keys = {
        key: count
        for key, count
        in sorted(
            delta_key_counts.items()
        )
        if count > 1
    }

    absent_keys = []
    present_once_keys = []
    duplicate_collision_keys = []
    value_mismatches = []

    for row in normalized_rows:
        key = price_key(row)
        canonical_count = (
            canonical_key_counts.get(
                key,
                0,
            )
        )

        if canonical_count == 0:
            absent_keys.append(
                key
            )
            continue

        if canonical_count > 1:
            duplicate_collision_keys.append(
                key
            )
            continue

        existing = canonical_rows_by_key[
            key
        ]

        mismatches = {}

        for field in (
            "open",
            "high",
            "low",
            "close",
            "volume",
        ):
            if not values_equal(
                row.get(field),
                existing.get(field),
            ):
                mismatches[field] = {
                    "delta": row.get(field),
                    "canonical": (
                        existing.get(field)
                    ),
                }

        if mismatches:
            value_mismatches.append({
                "key": key,
                "fields": mismatches,
            })

        else:
            present_once_keys.append(
                key
            )

    if failures:
        blockers.append(
            "underlying_normalization_failures"
        )

    if not normalized_rows:
        blockers.append(
            "underlying_delta_empty"
        )

    if duplicate_delta_keys:
        blockers.append(
            "underlying_duplicate_keys"
        )

    if duplicate_collision_keys:
        blockers.append(
            "underlying_canonical_duplicate_collisions"
        )

    if value_mismatches:
        blockers.append(
            "underlying_ohlcv_mismatches"
        )

    if (
        absent_keys
        and present_once_keys
    ):
        blockers.append(
            "underlying_partial_existing_state"
        )

    delta_symbols = sorted({
        symbol_of(row)
        for row in normalized_rows
    })

    manifest_symbol_reports = (
        manifest.get(
            "symbol_reports",
            [],
        )
    )

    manifest_symbols = sorted({
        str(
            row.get(
                "symbol",
                "",
            )
        ).strip().upper()
        for row in manifest_symbol_reports
        if (
            isinstance(
                row,
                dict,
            )
            and str(
                row.get(
                    "symbol",
                    "",
                )
            ).strip()
        )
    })

    manifest_symbol_count = int(
        manifest.get(
            "symbol_count",
            (
                len(manifest_symbols)
                if manifest_symbols
                else len(delta_symbols)
            ),
        )
    )

    delta_symbol_set = set(
        delta_symbols
    )

    manifest_symbol_set = set(
        manifest_symbols
    )

    missing_manifest_symbols = sorted(
        manifest_symbol_set
        - delta_symbol_set
    )

    unexpected_delta_symbols = sorted(
        delta_symbol_set
        - manifest_symbol_set
    )

    if not manifest_symbols:
        blockers.append(
            "manifest_symbol_inventory_missing"
        )

    elif (
        len(manifest_symbols)
        != manifest_symbol_count
    ):
        blockers.append(
            "manifest_symbol_inventory_count_mismatch"
        )

    if (
        len(delta_symbols)
        < manifest_symbol_count
    ):
        blockers.append(
            "underlying_symbol_count_less_than_manifest"
        )

    elif (
        len(delta_symbols)
        > manifest_symbol_count
    ):
        blockers.append(
            "underlying_symbol_count_greater_than_manifest"
        )

    if missing_manifest_symbols:
        blockers.append(
            "underlying_symbols_missing_from_delta"
        )

    if unexpected_delta_symbols:
        blockers.append(
            "underlying_symbols_not_in_manifest"
        )

    if "GLDM" not in delta_symbols:
        warnings.append(
            "gldm_underlying_row_unavailable"
        )

    later_date_row_counts = {
        row_date: count
        for row_date, count
        in sorted(
            canonical_date_counts.items()
        )
        if row_date > expected_date
    }

    if later_date_row_counts:
        warnings.append(
            "canonical_contains_later_rows"
        )

    collision_state = None

    if not blockers:
        if (
            len(absent_keys)
            == len(normalized_rows)
        ):
            collision_state = (
                "all_delta_keys_absent"
            )

        elif (
            len(present_once_keys)
            == len(normalized_rows)
        ):
            collision_state = (
                "all_delta_keys_present_once"
            )

        else:
            blockers.append(
                "underlying_collision_state_unresolved"
            )

    candidate_path = (
        output_dir
        / "signalforge_market_price_candidate.json"
    )

    candidate_sha256 = None
    candidate_row_count = None
    candidate_size_bytes = None

    if (
        not blockers
        and collision_state
        == "all_delta_keys_absent"
    ):
        candidate_rows = (
            list(price_rows)
            + normalized_rows
        )

        candidate_rows.sort(
            key=lambda row: (
                date_of(row),
                symbol_of(row),
            )
        )

        candidate = dict(
            canonical
        )

        candidate[
            "price_rows"
        ] = candidate_rows

        candidate[
            "row_count"
        ] = len(
            candidate_rows
        )

        write_json(
            candidate_path,
            candidate,
        )

        candidate_sha256 = sha256_path(
            candidate_path
        )

        candidate_row_count = len(
            candidate_rows
        )

        candidate_size_bytes = (
            candidate_path.stat().st_size
        )

    reject_path = (
        output_dir
        / "signalforge_market_price_rejects.jsonl"
    )

    write_jsonl(
        reject_path,
        failures,
    )

    if blockers:
        readiness_state = (
            "market_price_preflight_failed"
        )

    elif (
        collision_state
        == "all_delta_keys_present_once"
    ):
        readiness_state = (
            "already_applied_ready"
        )

    else:
        readiness_state = (
            "ready_to_promote"
        )

    canonical_sha256 = sha256_path(
        canonical_json
    )

    delta_sha256 = sha256_path(
        delta_jsonl
    )

    promotion_id = (
        "market-price-"
        + canonical_sha256[:12]
        + "-"
        + delta_sha256[:12]
    )

    report_path = (
        output_dir
        / "signalforge_market_price_preflight.json"
    )

    report = {
        "is_ready": len(blockers) == 0,
        "readiness_state": (
            readiness_state
        ),
        "promotion_id": (
            promotion_id
        ),
        "expected_date": expected_date,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "canonical": {
            "path": str(
                canonical_json.resolve()
            ),
            "sha256": (
                canonical_sha256
            ),
            "size_bytes": (
                canonical_json.stat().st_size
            ),
            "row_count": len(
                price_rows
            ),
            "target_date_row_count": (
                canonical_date_counts.get(
                    expected_date,
                    0,
                )
            ),
            "later_date_row_counts": (
                later_date_row_counts
            ),
        },
        "append_delta": {
            "path": str(
                delta_jsonl.resolve()
            ),
            "sha256": (
                delta_sha256
            ),
            "normalized_row_count": len(
                normalized_rows
            ),
            "symbol_count": len(
                delta_symbols
            ),
            "manifest_symbol_count": (
                manifest_symbol_count
            ),
            "manifest_inventory_symbol_count": len(
                manifest_symbols
            ),
            "missing_manifest_symbol_count": len(
                missing_manifest_symbols
            ),
            "missing_manifest_symbols": (
                missing_manifest_symbols
            ),
            "unexpected_delta_symbol_count": len(
                unexpected_delta_symbols
            ),
            "unexpected_delta_symbols": (
                unexpected_delta_symbols
            ),
            "unique_key_count": len(
                delta_key_counts
            ),
            "duplicate_key_count": len(
                duplicate_delta_keys
            ),
            "absent_key_count": len(
                absent_keys
            ),
            "present_once_key_count": len(
                present_once_keys
            ),
            "failure_count": len(
                failures
            ),
            "source_request_id": (
                source_request_id
            ),
            "source_result_dir": (
                source_result_dir
            ),
        },
        "collision_state": {
            "state": (
                collision_state
            ),
            "duplicate_collision_count": len(
                duplicate_collision_keys
            ),
            "ohlcv_mismatch_count": len(
                value_mismatches
            ),
        },
        "candidate": {
            "path": (
                str(
                    candidate_path.resolve()
                )
                if candidate_path.exists()
                else None
            ),
            "sha256": (
                candidate_sha256
            ),
            "row_count": (
                candidate_row_count
            ),
            "size_bytes": (
                candidate_size_bytes
            ),
        },
        "predicted_post_promotion": {
            "row_count": (
                candidate_row_count
                if candidate_row_count
                is not None
                else len(price_rows)
            ),
            "target_date_row_count": len(
                normalized_rows
            ),
        },
        "reject_path": str(
            reject_path.resolve()
        ),
        "report_path": str(
            report_path.resolve()
        ),
        "policy_guards": {
            "canonical_mutation": False,
            "candidate_created_separately": (
                candidate_path.exists()
            ),
            "later_rows_preserved": True,
            "missing_rows_fabricated": False,
        },
    }

    write_json(
        report_path,
        report,
    )

    return report


def prepare(
    *,
    run_date: str,
    chunk_export: Path,
    output_root: Path,
    canonical_options: Path,
    canonical_market_price: Path,
) -> dict[str, Any]:
    run_date = str(
        run_date
    )[:10]

    date_key = run_date.replace(
        "-",
        "",
    )

    run_dir = (
        output_root
        / date_key
    )

    run_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    decode_dir = (
        run_dir
        / "decoded"
    )

    staging_dir = (
        run_dir
        / "staging"
    )

    preflight_dir = (
        run_dir
        / "preflight"
    )

    reset_directory(
        staging_dir
    )

    reset_directory(
        preflight_dir
    )

    decoded = decode_export(
        chunk_export=(
            chunk_export.resolve()
        ),
        decode_dir=(
            decode_dir
        ),
        expected_date=(
            run_date
        ),
    )

    blockers = []
    warnings = []

    if not decoded["is_ready"]:
        blockers.extend(
            "decode:"
            + value
            for value
            in decoded["blockers"]
        )

    manifest_path = Path(
        decoded["manifest_path"]
    )

    option_source = Path(
        decoded[
            "required_files"
        ][
            "option_quotes"
        ]
    )

    underlying_source = Path(
        decoded[
            "required_files"
        ][
            "underlying"
        ]
    )

    option_stage = build_option_delta(
        source_jsonl=(
            option_source
        ),
        canonical_jsonl=(
            canonical_options
        ),
        expected_date=(
            run_date
        ),
        output_dir=(
            staging_dir
            / "options"
        ),
    )

    if not option_stage["is_ready"]:
        blockers.extend(
            "options:"
            + value
            for value
            in option_stage["blockers"]
        )

        option_preflight = {
            "is_ready": False,
            "readiness_state": (
                "skipped_option_delta_blocked"
            ),
            "blockers": list(
                option_stage["blockers"]
            ),
        }

    else:
        option_preflight = (
            run_option_preflight(
                canonical_jsonl=(
                    canonical_options
                ),
                delta_jsonl=Path(
                    option_stage[
                        "output_path"
                    ]
                ),
                output_dir=(
                    preflight_dir
                    / "options"
                ),
            )
        )

        if (
            option_preflight.get(
                "is_ready"
            )
            is not True
        ):
            blockers.append(
                "options:preflight_not_ready"
            )

    market_preflight = (
        market_price_preflight(
            canonical_json=(
                canonical_market_price
            ),
            delta_jsonl=(
                underlying_source
            ),
            manifest_path=(
                manifest_path
            ),
            expected_date=(
                run_date
            ),
            output_dir=(
                preflight_dir
                / "market_price"
            ),
        )
    )

    if not market_preflight[
        "is_ready"
    ]:
        blockers.extend(
            "market_price:"
            + value
            for value
            in market_preflight[
                "blockers"
            ]
        )

    for value in decoded[
        "manifest"
    ].get(
        "warnings",
        [],
    ):
        warnings.append(
            "decode:"
            + warning_text(value)
        )

    for value in market_preflight[
        "warnings"
    ]:
        warnings.append(
            "market_price:"
            + warning_text(value)
        )

    report_path = (
        run_dir
        / "signalforge_daily_eod_refresh_report.json"
    )

    report = {
        "adapter_type": (
            "signalforge_daily_eod_refresh_prepare"
        ),
        "artifact_type": (
            "signalforge_daily_eod_refresh_report"
        ),
        "is_ready": len(
            blockers
        ) == 0,
        "readiness_state": (
            "daily_eod_refresh_ready_to_promote"
            if not blockers
            else "daily_eod_refresh_prepare_failed"
        ),
        "run_date": run_date,
        "date_key": date_key,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "paths": {
            "run_dir": str(
                run_dir.resolve()
            ),
            "chunk_export": str(
                chunk_export.resolve()
            ),
            "report": str(
                report_path.resolve()
            ),
        },
        "source": {
            "chunk_export_sha256": (
                sha256_path(
                    chunk_export
                )
            ),
        },
        "decode": decoded,
        "options": {
            "stage": option_stage,
            "preflight": (
                option_preflight
            ),
        },
        "market_price": {
            "preflight": (
                market_preflight
            ),
        },
        "component_states": {
            "options": (
                option_preflight.get(
                    "readiness_state"
                )
            ),
            "market_price": (
                market_preflight[
                    "readiness_state"
                ]
            ),
        },
        "policy_guards": {
            "canonical_mutation": False,
            "prepare_only": True,
            "atomic_promotion_required": True,
        },
    }

    write_json(
        report_path,
        report,
    )

    compact = {
        "is_ready": (
            report["is_ready"]
        ),
        "readiness_state": (
            report[
                "readiness_state"
            ]
        ),
        "run_date": run_date,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "warning_count": len(
            warnings
        ),
        "decoded_underlying_rows": (
            decoded[
                "summary"
            ].get(
                "underlying_row_count"
            )
        ),
        "decoded_option_rows": (
            decoded[
                "summary"
            ].get(
                "option_quote_row_count"
            )
        ),
        "option_delta_rows": (
            option_stage[
                "output_row_count"
            ]
        ),
        "option_state": (
            option_preflight.get(
                "readiness_state"
            )
        ),
        "market_price_delta_rows": (
            market_preflight[
                "append_delta"
            ][
                "normalized_row_count"
            ]
        ),
        "market_price_state": (
            market_preflight[
                "readiness_state"
            ]
        ),
        "report": str(
            report_path.resolve()
        ),
    }

    print(
        "\n--- SignalForge daily EOD refresh prepare ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return report


def promote_market_price(
    *,
    preflight: dict[str, Any],
    output_dir: Path,
) -> dict[str, Any]:
    state = str(
        preflight.get(
            "readiness_state",
            "",
        )
    )

    if state == "already_applied_ready":
        return {
            "is_ready": True,
            "readiness_state": (
                "already_applied_ready"
            ),
            "promotion_action": (
                "skipped_already_applied"
            ),
        }

    if state != "ready_to_promote":
        raise RuntimeError(
            "Market-price preflight is "
            f"not promotable: {state}"
        )

    canonical_path = Path(
        preflight[
            "canonical"
        ][
            "path"
        ]
    )

    candidate_path = Path(
        preflight[
            "candidate"
        ][
            "path"
        ]
    )

    expected_pre_sha256 = str(
        preflight[
            "canonical"
        ][
            "sha256"
        ]
    )

    expected_candidate_sha256 = str(
        preflight[
            "candidate"
        ][
            "sha256"
        ]
    )

    if (
        sha256_path(
            canonical_path
        )
        != expected_pre_sha256
    ):
        raise RuntimeError(
            "Canonical market-price artifact "
            "changed after preflight."
        )

    if (
        sha256_path(
            candidate_path
        )
        != expected_candidate_sha256
    ):
        raise RuntimeError(
            "Market-price candidate changed "
            "after preflight."
        )

    promotion_id = str(
        preflight[
            "promotion_id"
        ]
    )

    backup_path = canonical_path.with_name(
        canonical_path.name
        + "."
        + promotion_id
        + ".prepromotion.hardlink"
    )

    if not backup_path.exists():
        os.link(
            canonical_path,
            backup_path,
        )

    elif (
        sha256_path(
            backup_path
        )
        != expected_pre_sha256
    ):
        raise RuntimeError(
            "Existing market-price rollback "
            "hardlink does not match prestate."
        )

    temporary_path = canonical_path.with_name(
        canonical_path.name
        + "."
        + promotion_id
        + ".tmp"
    )

    if temporary_path.exists():
        temporary_path.unlink()

    with (
        candidate_path.open(
            "rb"
        ) as source_handle,
        temporary_path.open(
            "wb"
        ) as handle,
    ):
        shutil.copyfileobj(
            source_handle,
            handle,
            length=8 * 1024 * 1024,
        )

        handle.flush()

        os.fsync(
            handle.fileno()
        )

    os.replace(
        temporary_path,
        canonical_path,
    )

    post_sha256 = sha256_path(
        canonical_path
    )

    if (
        post_sha256
        != expected_candidate_sha256
    ):
        raise RuntimeError(
            "Market-price post-promotion "
            "SHA-256 mismatch."
        )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    report_path = (
        output_dir
        / "signalforge_market_price_promotion.json"
    )

    report = {
        "is_ready": True,
        "readiness_state": (
            "canonical_market_price_atomically_promoted"
        ),
        "promotion_id": (
            promotion_id
        ),
        "promotion_action": (
            "atomic_replace"
        ),
        "canonical_path": str(
            canonical_path
        ),
        "pre_sha256": (
            expected_pre_sha256
        ),
        "post_sha256": (
            post_sha256
        ),
        "rollback_hardlink": str(
            backup_path
        ),
        "report_path": str(
            report_path.resolve()
        ),
    }

    write_json(
        report_path,
        report,
    )

    return report


def promote(
    *,
    run_report_path: Path,
) -> dict[str, Any]:
    run_report = load_json(
        run_report_path
    )

    if run_report.get(
        "is_ready"
    ) is not True:
        raise RuntimeError(
            "Daily refresh run report "
            "is not ready."
        )

    run_dir = Path(
        run_report[
            "paths"
        ][
            "run_dir"
        ]
    )

    promotion_dir = (
        run_dir
        / "promotion"
    )

    reset_directory(
        promotion_dir
    )

    option_preflight = (
        run_report[
            "options"
        ][
            "preflight"
        ]
    )

    option_state = str(
        option_preflight.get(
            "readiness_state",
            "",
        )
    )

    option_promotion = {
        "promotion_action": (
            "skipped_already_applied"
        )
    }

    if option_state == "ready_to_promote":
        option_result = run_command([
            sys.executable,
            "-m",
            "signalforge.data.canonical_jsonl_atomic_append_cli",
            "promote",
            "--preflight-report",
            str(
                option_preflight[
                    "report_path"
                ]
            ),
            "--output-dir",
            str(
                promotion_dir
                / "options"
            ),
        ])

        if option_result.returncode != 0:
            raise RuntimeError(
                "Option promotion failed."
            )

        option_promotion = {
            "promotion_action": (
                "atomic_append"
            ),
            "exit_code": (
                option_result.returncode
            ),
        }

    elif option_state != "already_applied_ready":
        raise RuntimeError(
            "Option preflight is not "
            f"promotable: {option_state}"
        )

    option_stage = (
        run_report[
            "options"
        ][
            "stage"
        ]
    )

    option_postverify = (
        run_option_preflight(
            canonical_jsonl=Path(
                option_preflight[
                    "canonical"
                ][
                    "path"
                ]
            ),
            delta_jsonl=Path(
                option_stage[
                    "output_path"
                ]
            ),
            output_dir=(
                promotion_dir
                / "options_postverify"
            ),
        )
    )

    if (
        option_postverify.get(
            "is_ready"
        )
        is not True
        or option_postverify.get(
            "readiness_state"
        )
        != "already_applied_ready"
    ):
        raise RuntimeError(
            "Option post-promotion "
            "verification failed."
        )

    market_preflight = (
        run_report[
            "market_price"
        ][
            "preflight"
        ]
    )

    market_promotion = (
        promote_market_price(
            preflight=(
                market_preflight
            ),
            output_dir=(
                promotion_dir
                / "market_price"
            ),
        )
    )

    manifest_path = Path(
        run_report[
            "decode"
        ][
            "manifest_path"
        ]
    )

    underlying_path = Path(
        run_report[
            "decode"
        ][
            "required_files"
        ][
            "underlying"
        ]
    )

    market_postverify = (
        market_price_preflight(
            canonical_json=Path(
                market_preflight[
                    "canonical"
                ][
                    "path"
                ]
            ),
            delta_jsonl=(
                underlying_path
            ),
            manifest_path=(
                manifest_path
            ),
            expected_date=(
                run_report[
                    "run_date"
                ]
            ),
            output_dir=(
                promotion_dir
                / "market_price_postverify"
            ),
        )
    )

    if (
        market_postverify.get(
            "is_ready"
        )
        is not True
        or market_postverify.get(
            "readiness_state"
        )
        != "already_applied_ready"
    ):
        raise RuntimeError(
            "Market-price post-promotion "
            "verification failed."
        )

    closure_path = (
        run_dir
        / "signalforge_daily_eod_refresh_closure.json"
    )

    closure = {
        "adapter_type": (
            "signalforge_daily_eod_refresh_promotion"
        ),
        "artifact_type": (
            "signalforge_daily_eod_refresh_closure"
        ),
        "is_ready": True,
        "readiness_state": (
            "daily_eod_refresh_promoted_and_verified"
        ),
        "run_date": (
            run_report[
                "run_date"
            ]
        ),
        "option_promotion": (
            option_promotion
        ),
        "option_postverify": (
            option_postverify
        ),
        "market_price_promotion": (
            market_promotion
        ),
        "market_price_postverify": (
            market_postverify
        ),
        "closure_path": str(
            closure_path.resolve()
        ),
        "policy_guards": {
            "option_delta_present_once": True,
            "market_price_delta_present_once": True,
            "atomic_promotion_used": True,
        },
    }

    write_json(
        closure_path,
        closure,
    )

    compact = {
        "is_ready": True,
        "readiness_state": (
            closure[
                "readiness_state"
            ]
        ),
        "run_date": (
            closure[
                "run_date"
            ]
        ),
        "option_promotion_action": (
            option_promotion[
                "promotion_action"
            ]
        ),
        "option_postverify_state": (
            option_postverify[
                "readiness_state"
            ]
        ),
        "market_price_promotion_action": (
            market_promotion[
                "promotion_action"
            ]
        ),
        "market_price_postverify_state": (
            market_postverify[
                "readiness_state"
            ]
        ),
        "closure": str(
            closure_path.resolve()
        ),
    }

    print(
        "\n--- SignalForge daily EOD refresh promotion ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return closure


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Prepare and promote one SignalForge "
            "daily EOD QuantConnect export."
        )
    )

    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    prepare_parser = subparsers.add_parser(
        "prepare"
    )

    prepare_parser.add_argument(
        "--run-date",
        required=True,
    )

    prepare_parser.add_argument(
        "--chunk-export",
        required=True,
        type=Path,
    )

    prepare_parser.add_argument(
        "--output-root",
        type=Path,
        default=(
            DEFAULT_OUTPUT_ROOT
        ),
    )

    prepare_parser.add_argument(
        "--canonical-options",
        type=Path,
        default=(
            DEFAULT_CANONICAL_OPTIONS
        ),
    )

    prepare_parser.add_argument(
        "--canonical-market-price",
        type=Path,
        default=(
            DEFAULT_CANONICAL_MARKET_PRICE
        ),
    )

    promote_parser = subparsers.add_parser(
        "promote"
    )

    promote_parser.add_argument(
        "--run-report",
        required=True,
        type=Path,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    if args.command == "prepare":
        required_paths = (
            args.chunk_export,
            args.canonical_options,
            args.canonical_market_price,
            DECODER_PATH,
        )

        for path in required_paths:
            if not path.exists():
                raise FileNotFoundError(
                    path
                )

        report = prepare(
            run_date=(
                args.run_date
            ),
            chunk_export=(
                args.chunk_export
            ),
            output_root=(
                args.output_root.resolve()
            ),
            canonical_options=(
                args.canonical_options.resolve()
            ),
            canonical_market_price=(
                args.canonical_market_price.resolve()
            ),
        )

        return (
            0
            if report["is_ready"]
            else 1
        )

    if not args.run_report.exists():
        raise FileNotFoundError(
            args.run_report
        )

    closure = promote(
        run_report_path=(
            args.run_report.resolve()
        ),
    )

    return (
        0
        if closure["is_ready"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
