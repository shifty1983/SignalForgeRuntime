from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Iterator

from signalforge.data.canonical_options_data_backfill_merge_cli import (
    normalize_row,
    quote_key,
)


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


def iter_jsonl(
    path: Path,
) -> Iterator[tuple[int, dict[str, Any]]]:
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

            value = json.loads(line)

            if not isinstance(value, dict):
                raise RuntimeError(
                    f"{path}:{line_number} is not a JSON object."
                )

            yield line_number, value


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


def row_date(
    row: dict[str, Any],
) -> str:
    for field in (
        "quote_date",
        "date",
        "trade_date",
        "as_of_date",
    ):
        value = row.get(field)

        if value is not None:
            text = str(value).strip()

            if text:
                return text[:10]

    return ""


def row_symbol(
    row: dict[str, Any],
) -> str:
    for field in (
        "underlying_symbol",
        "symbol",
        "ticker",
        "asset_symbol",
    ):
        value = row.get(field)

        if value is not None:
            text = str(value).strip().upper()

            if text:
                return text

    return ""


def scan_canonical(
    *,
    path: Path,
    expected_date: str,
) -> dict[str, Any]:
    latest_date = ""
    total_row_count = 0
    same_date_row_count = 0
    same_date_keys: set[str] = set()
    parse_failure_count = 0
    key_failure_count = 0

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

            total_row_count += 1

            try:
                row = json.loads(line)

            except json.JSONDecodeError:
                parse_failure_count += 1
                continue

            if not isinstance(row, dict):
                parse_failure_count += 1
                continue

            current_date = row_date(row)

            if current_date > latest_date:
                latest_date = current_date

            if current_date != expected_date:
                continue

            same_date_row_count += 1

            try:
                same_date_keys.add(
                    quote_key(row)
                )

            except Exception:
                key_failure_count += 1

    return {
        "total_row_count": total_row_count,
        "latest_date": latest_date,
        "same_date_row_count": same_date_row_count,
        "same_date_unique_key_count": len(
            same_date_keys
        ),
        "same_date_keys": same_date_keys,
        "parse_failure_count": parse_failure_count,
        "key_failure_count": key_failure_count,
    }


def stage(
    *,
    decoded_dir: Path,
    canonical_options: Path,
    expected_date: str,
    output_dir: Path,
) -> dict[str, Any]:
    option_input = (
        decoded_dir
        / "option_quote_eod.jsonl"
    )

    underlying_input = (
        decoded_dir
        / "underlying_eod_prices.jsonl"
    )

    manifest_input = (
        decoded_dir
        / "manifest.json"
    )

    for path in (
        option_input,
        underlying_input,
        manifest_input,
        canonical_options,
    ):
        if not path.exists():
            raise FileNotFoundError(path)

    manifest = json.loads(
        manifest_input.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(manifest, dict):
        raise RuntimeError(
            "Decoded manifest must be a JSON object."
        )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    canonical_scan = scan_canonical(
        path=canonical_options,
        expected_date=expected_date,
    )

    canonical_same_date_keys = (
        canonical_scan.pop(
            "same_date_keys"
        )
    )

    option_rows: list[dict[str, Any]] = []
    option_rejects: list[dict[str, Any]] = []
    option_seen_keys: set[str] = set()
    option_duplicate_key_count = 0
    option_already_applied_count = 0

    option_input_count = 0

    for line_number, row in iter_jsonl(
        option_input
    ):
        option_input_count += 1

        try:
            normalized = normalize_row(
                row,
                "quantconnect_daily_eod",
            )

            normalized_date = row_date(
                normalized
            )

            if normalized_date != expected_date:
                raise RuntimeError(
                    "unexpected_quote_date:"
                    f"{normalized_date!r}"
                )

            key = quote_key(
                normalized
            )

            if key in option_seen_keys:
                option_duplicate_key_count += 1
                continue

            option_seen_keys.add(key)

            if key in canonical_same_date_keys:
                option_already_applied_count += 1
                continue

            option_rows.append(
                normalized
            )

        except Exception as error:
            option_rejects.append({
                "source_file": str(
                    option_input
                ),
                "source_line_number": (
                    line_number
                ),
                "error": (
                    f"{type(error).__name__}: "
                    f"{error}"
                ),
                "row": row,
            })

    underlying_rows: list[dict[str, Any]] = []
    underlying_rejects: list[
        dict[str, Any]
    ] = []
    underlying_seen: set[str] = set()
    underlying_duplicate_count = 0

    underlying_input_count = 0

    for line_number, row in iter_jsonl(
        underlying_input
    ):
        underlying_input_count += 1

        current_date = row_date(row)
        symbol = row_symbol(row)

        if current_date != expected_date:
            underlying_rejects.append({
                "source_file": str(
                    underlying_input
                ),
                "source_line_number": (
                    line_number
                ),
                "error": (
                    "unexpected_underlying_date:"
                    f"{current_date!r}"
                ),
                "row": row,
            })
            continue

        if not symbol:
            underlying_rejects.append({
                "source_file": str(
                    underlying_input
                ),
                "source_line_number": (
                    line_number
                ),
                "error": (
                    "underlying_symbol_missing"
                ),
                "row": row,
            })
            continue

        key = (
            current_date
            + "|"
            + symbol
        )

        if key in underlying_seen:
            underlying_duplicate_count += 1
            continue

        underlying_seen.add(key)
        underlying_rows.append(row)

    option_delta_path = (
        output_dir
        / (
            "signalforge_option_contract_"
            "execution_features_v21_delta.jsonl"
        )
    )

    underlying_delta_path = (
        output_dir
        / (
            "signalforge_underlying_eod_"
            "prices_delta.jsonl"
        )
    )

    reject_path = (
        output_dir
        / "signalforge_daily_eod_stage_rejects.jsonl"
    )

    summary_path = (
        output_dir
        / "signalforge_daily_eod_stage_summary.json"
    )

    write_jsonl(
        option_delta_path,
        option_rows,
    )

    write_jsonl(
        underlying_delta_path,
        underlying_rows,
    )

    write_jsonl(
        reject_path,
        option_rejects
        + underlying_rejects,
    )

    blockers = []
    warnings = []

    if manifest.get("is_ready") is not True:
        blockers.append(
            "decoded_manifest_not_ready"
        )

    if (
        str(
            manifest.get(
                "export_date",
                "",
            )
        )[:10]
        != expected_date
    ):
        blockers.append(
            "manifest_export_date_mismatch"
        )

    if option_input_count <= 0:
        blockers.append(
            "option_input_empty"
        )

    if option_rejects:
        blockers.append(
            "option_normalization_rejects"
        )

    if option_duplicate_key_count:
        blockers.append(
            "duplicate_option_keys_in_input"
        )

    if underlying_rejects:
        blockers.append(
            "underlying_stage_rejects"
        )

    if underlying_duplicate_count:
        blockers.append(
            "duplicate_underlying_keys_in_input"
        )

    if (
        canonical_scan["latest_date"]
        > expected_date
        and option_rows
    ):
        blockers.append(
            "canonical_contains_later_dates"
        )

    if (
        option_already_applied_count > 0
        and option_rows
    ):
        blockers.append(
            "partial_option_date_already_applied"
        )

    if (
        not option_rows
        and option_already_applied_count
        == option_input_count
    ):
        warnings.append(
            "option_delta_already_fully_applied"
        )

    if underlying_input_count < int(
        manifest.get(
            "symbol_count",
            underlying_input_count,
        )
    ):
        warnings.append(
            "underlying_rows_less_than_configured_symbols"
        )

    summary = {
        "adapter_type": (
            "signalforge_daily_eod_local_stage"
        ),
        "artifact_type": (
            "signalforge_daily_eod_local_stage_summary"
        ),
        "is_ready": len(blockers) == 0,
        "expected_date": expected_date,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "decoded_manifest": {
            "is_ready": manifest.get(
                "is_ready"
            ),
            "export_date": manifest.get(
                "export_date"
            ),
            "symbol_count": manifest.get(
                "symbol_count"
            ),
            "blocker_count": manifest.get(
                "blocker_count"
            ),
            "warning_count": manifest.get(
                "warning_count"
            ),
        },
        "canonical_options": {
            "path": str(
                canonical_options
            ),
            "sha256_before": sha256_path(
                canonical_options
            ),
            **canonical_scan,
        },
        "options": {
            "input_path": str(
                option_input
            ),
            "input_row_count": option_input_count,
            "unique_input_key_count": len(
                option_seen_keys
            ),
            "duplicate_input_key_count": (
                option_duplicate_key_count
            ),
            "already_applied_count": (
                option_already_applied_count
            ),
            "append_delta_row_count": len(
                option_rows
            ),
            "reject_count": len(
                option_rejects
            ),
            "delta_path": str(
                option_delta_path
            ),
            "delta_sha256": sha256_path(
                option_delta_path
            ),
        },
        "underlying": {
            "input_path": str(
                underlying_input
            ),
            "input_row_count": (
                underlying_input_count
            ),
            "staged_row_count": len(
                underlying_rows
            ),
            "duplicate_input_key_count": (
                underlying_duplicate_count
            ),
            "reject_count": len(
                underlying_rejects
            ),
            "delta_path": str(
                underlying_delta_path
            ),
            "delta_sha256": sha256_path(
                underlying_delta_path
            ),
            "canonical_destination": None,
            "promotion_state": (
                "staged_pending_canonical_owner"
            ),
        },
        "reject_path": str(
            reject_path
        ),
        "policy_guards": {
            "canonical_mutation": False,
            "underlying_canonical_mutation": False,
            "options_canonical_mutation": False,
            "staging_only": True,
        },
    }

    write_json(
        summary_path,
        summary,
    )

    compact = {
        "is_ready": summary["is_ready"],
        "expected_date": expected_date,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "canonical_latest_date": (
            canonical_scan[
                "latest_date"
            ]
        ),
        "canonical_same_date_row_count": (
            canonical_scan[
                "same_date_row_count"
            ]
        ),
        "option_input_row_count": (
            option_input_count
        ),
        "option_append_delta_row_count": len(
            option_rows
        ),
        "option_already_applied_count": (
            option_already_applied_count
        ),
        "option_duplicate_key_count": (
            option_duplicate_key_count
        ),
        "option_reject_count": len(
            option_rejects
        ),
        "underlying_staged_row_count": len(
            underlying_rows
        ),
        "underlying_reject_count": len(
            underlying_rejects
        ),
        "option_delta": str(
            option_delta_path
        ),
        "underlying_delta": str(
            underlying_delta_path
        ),
        "summary": str(
            summary_path
        ),
    }

    print(
        "\n--- SignalForge June 1 local stage ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--decoded-dir",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--canonical-options",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--expected-date",
        required=True,
    )

    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    summary = stage(
        decoded_dir=(
            args.decoded_dir.resolve()
        ),
        canonical_options=(
            args.canonical_options.resolve()
        ),
        expected_date=str(
            args.expected_date
        )[:10],
        output_dir=(
            args.output_dir.resolve()
        ),
    )

    return (
        0
        if summary["is_ready"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
