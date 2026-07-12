from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Iterator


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


def sha256_path(
    path: Path,
) -> str:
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


def write_json(
    path: Path,
    value: Any,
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
        json.dump(
            value,
            handle,
            indent=2,
            ensure_ascii=False,
            default=str,
        )

        handle.write("\n")


def normalize_delta_row(
    *,
    row: dict[str, Any],
    canonical_field_order: list[str],
    expected_date: str,
    source_request_id: str,
    source_result_dir: str,
) -> dict[str, Any]:
    symbol = symbol_of(row)
    row_date = date_of(row)

    if not symbol:
        raise RuntimeError(
            "symbol_missing"
        )

    if row_date != expected_date:
        raise RuntimeError(
            "unexpected_date:"
            f"{row_date!r}"
        )

    required_source_fields = (
        "open",
        "high",
        "low",
        "close",
        "volume",
    )

    missing_source_fields = [
        field
        for field in required_source_fields
        if row.get(field) is None
    ]

    if missing_source_fields:
        raise RuntimeError(
            "missing_ohlcv_fields:"
            + ",".join(
                missing_source_fields
            )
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
        for field in canonical_field_order
    }

    if set(normalized) != EXPECTED_PRICE_FIELDS:
        raise RuntimeError(
            "normalized_field_contract_mismatch"
        )

    return normalized


def preflight(
    *,
    canonical_json: Path,
    append_delta_jsonl: Path,
    decoded_manifest: Path,
    expected_date: str,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    canonical_value = json.loads(
        canonical_json.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(
        canonical_value,
        dict,
    ):
        raise RuntimeError(
            "Canonical market-price artifact "
            "must be a JSON object."
        )

    price_rows = canonical_value.get(
        "price_rows"
    )

    if not isinstance(
        price_rows,
        list,
    ):
        raise RuntimeError(
            "Canonical artifact does not "
            "contain a price_rows list."
        )

    if not price_rows:
        raise RuntimeError(
            "Canonical price_rows is empty."
        )

    first_canonical_row = price_rows[0]

    if not isinstance(
        first_canonical_row,
        dict,
    ):
        raise RuntimeError(
            "First canonical price row "
            "is not an object."
        )

    canonical_field_order = list(
        first_canonical_row.keys()
    )

    canonical_field_set = set(
        canonical_field_order
    )

    manifest = json.loads(
        decoded_manifest.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(manifest, dict):
        raise RuntimeError(
            "Decoded manifest must be "
            "a JSON object."
        )

    source_request_id = str(
        manifest.get(
            "object_store_base_key",
            "",
        )
    ).strip()

    source_result_dir = str(
        decoded_manifest.parent
    )

    blockers = []
    warnings = []
    failures = []

    if canonical_field_set != EXPECTED_PRICE_FIELDS:
        blockers.append(
            "canonical_price_field_contract_unexpected"
        )

    declared_row_count = canonical_value.get(
        "row_count"
    )

    if declared_row_count != len(
        price_rows
    ):
        blockers.append(
            "canonical_declared_row_count_mismatch"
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
            "manifest_export_date_mismatch"
        )

    if not source_request_id:
        blockers.append(
            "manifest_object_store_base_key_missing"
        )

    canonical_key_counts: Counter[str] = Counter()
    canonical_date_counts: Counter[str] = Counter()

    for row in price_rows:
        if not isinstance(row, dict):
            blockers.append(
                "canonical_price_row_not_object"
            )
            continue

        key = price_key(row)

        canonical_key_counts[key] += 1
        canonical_date_counts[
            date_of(row)
        ] += 1

    delta_rows = []
    delta_key_counts: Counter[str] = Counter()

    for line_number, row in iter_jsonl(
        append_delta_jsonl
    ):
        try:
            normalized = normalize_delta_row(
                row=row,
                canonical_field_order=(
                    canonical_field_order
                ),
                expected_date=expected_date,
                source_request_id=(
                    source_request_id
                ),
                source_result_dir=(
                    source_result_dir
                ),
            )

            delta_rows.append(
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
        for key, count in sorted(
            delta_key_counts.items()
        )
        if count > 1
    }

    collision_keys = sorted(
        key
        for key in delta_key_counts
        if canonical_key_counts.get(
            key,
            0,
        ) > 0
    )

    duplicate_collision_keys = {
        key: canonical_key_counts[key]
        for key in collision_keys
        if canonical_key_counts[key] > 1
    }

    if failures:
        blockers.append(
            "delta_normalization_failures"
        )

    if not delta_rows:
        blockers.append(
            "delta_contains_no_rows"
        )

    if duplicate_delta_keys:
        blockers.append(
            "delta_duplicate_symbol_date_keys"
        )

    if collision_keys:
        blockers.append(
            "delta_keys_already_present"
        )

    if duplicate_collision_keys:
        blockers.append(
            "canonical_collision_keys_not_unique"
        )

    delta_symbols = sorted({
        symbol_of(row)
        for row in delta_rows
    })

    expected_symbol_count = int(
        manifest.get(
            "symbol_count",
            len(delta_symbols),
        )
    )

    if len(delta_symbols) < expected_symbol_count:
        warnings.append(
            "delta_symbol_count_less_than_manifest_symbol_count"
        )

    if "GLDM" not in delta_symbols:
        warnings.append(
            "gldm_underlying_row_unavailable"
        )

    later_date_row_counts = {
        row_date: count
        for row_date, count in sorted(
            canonical_date_counts.items()
        )
        if row_date > expected_date
    }

    if later_date_row_counts:
        warnings.append(
            "canonical_contains_later_test_rows"
        )

    candidate_path = (
        output_dir
        / "signalforge_qc_replay_market_price_behavior_input.candidate.json"
    )

    candidate_sha256 = None
    candidate_size_bytes = None
    candidate_row_count = None

    if not blockers:
        candidate_rows = (
            list(price_rows)
            + delta_rows
        )

        candidate_rows.sort(
            key=lambda row: (
                date_of(row),
                symbol_of(row),
            )
        )

        candidate_value = dict(
            canonical_value
        )

        candidate_value[
            "price_rows"
        ] = candidate_rows

        candidate_value[
            "row_count"
        ] = len(candidate_rows)

        write_json(
            candidate_path,
            candidate_value,
        )

        candidate_sha256 = sha256_path(
            candidate_path
        )

        candidate_size_bytes = (
            candidate_path.stat().st_size
        )

        candidate_row_count = len(
            candidate_rows
        )

    reject_path = (
        output_dir
        / "signalforge_market_price_append_rejects.jsonl"
    )

    with reject_path.open(
        "w",
        encoding="utf-8",
        newline="\n",
    ) as handle:
        for failure in failures:
            handle.write(
                json.dumps(
                    failure,
                    separators=(",", ":"),
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )

    canonical_sha256 = sha256_path(
        canonical_json
    )

    delta_sha256 = sha256_path(
        append_delta_jsonl
    )

    promotion_id = (
        "market-price-json-append-"
        + canonical_sha256[:12]
        + "-"
        + delta_sha256[:12]
    )

    report_path = (
        output_dir
        / "signalforge_canonical_market_price_json_append_preflight.json"
    )

    report = {
        "adapter_type": (
            "canonical_market_price_json_append_preflight"
        ),
        "artifact_type": (
            "signalforge_canonical_market_price_json_append_preflight"
        ),
        "is_ready": len(blockers) == 0,
        "readiness_state": (
            "ready_to_promote"
            if not blockers
            else "market_price_json_append_preflight_failed"
        ),
        "promotion_id": promotion_id,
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
                canonical_json
            ),
            "sha256": canonical_sha256,
            "size_bytes": (
                canonical_json.stat().st_size
            ),
            "declared_row_count": (
                declared_row_count
            ),
            "actual_row_count": len(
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
            "field_order": (
                canonical_field_order
            ),
        },
        "append_delta": {
            "path": str(
                append_delta_jsonl
            ),
            "sha256": delta_sha256,
            "input_row_count": sum(
                1
                for _line_number, _row
                in iter_jsonl(
                    append_delta_jsonl
                )
            ),
            "normalized_row_count": len(
                delta_rows
            ),
            "symbol_count": len(
                delta_symbols
            ),
            "symbols": delta_symbols,
            "unique_key_count": len(
                delta_key_counts
            ),
            "duplicate_key_count": len(
                duplicate_delta_keys
            ),
            "collision_key_count": len(
                collision_keys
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
        "candidate": {
            "path": (
                str(candidate_path)
                if candidate_path.exists()
                else None
            ),
            "sha256": candidate_sha256,
            "size_bytes": (
                candidate_size_bytes
            ),
            "row_count": (
                candidate_row_count
            ),
        },
        "predicted_post_promotion": {
            "row_count": (
                len(price_rows)
                + len(delta_rows)
            ),
            "target_date_row_count": len(
                delta_rows
            ),
            "target_date_symbol_count": len(
                delta_symbols
            ),
        },
        "reject_path": str(
            reject_path
        ),
        "policy_guards": {
            "canonical_mutation": False,
            "canonical_opened_read_only": True,
            "candidate_created_separately": (
                not blockers
            ),
            "later_test_rows_preserved": True,
            "gldm_row_fabricated": False,
        },
    }

    write_json(
        report_path,
        report,
    )

    compact = {
        "is_ready": report["is_ready"],
        "readiness_state": report[
            "readiness_state"
        ],
        "promotion_id": promotion_id,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "warning_count": len(
            warnings
        ),
        "warnings": warnings,
        "canonical_row_count": len(
            price_rows
        ),
        "canonical_target_date_row_count": (
            canonical_date_counts.get(
                expected_date,
                0,
            )
        ),
        "later_date_row_counts": (
            later_date_row_counts
        ),
        "delta_row_count": len(
            delta_rows
        ),
        "delta_symbol_count": len(
            delta_symbols
        ),
        "delta_unique_key_count": len(
            delta_key_counts
        ),
        "collision_key_count": len(
            collision_keys
        ),
        "failure_count": len(
            failures
        ),
        "predicted_row_count": (
            len(price_rows)
            + len(delta_rows)
        ),
        "candidate_sha256": (
            candidate_sha256
        ),
        "candidate": (
            str(candidate_path)
            if candidate_path.exists()
            else None
        ),
        "report": str(
            report_path
        ),
    }

    print(
        "\n--- canonical market-price "
        "JSON append preflight ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
        )
    )

    return report


def promote(
    *,
    preflight_report: Path,
    output_dir: Path,
) -> dict[str, Any]:
    report = json.loads(
        preflight_report.read_text(
            encoding="utf-8-sig"
        )
    )

    if not isinstance(report, dict):
        raise RuntimeError(
            "Preflight report must be "
            "a JSON object."
        )

    if report.get("is_ready") is not True:
        raise RuntimeError(
            "Preflight report is not ready."
        )

    canonical_path = Path(
        report["canonical"]["path"]
    )

    candidate_path = Path(
        report["candidate"]["path"]
    )

    expected_pre_sha256 = str(
        report["canonical"]["sha256"]
    )

    expected_candidate_sha256 = str(
        report["candidate"]["sha256"]
    )

    current_pre_sha256 = sha256_path(
        canonical_path
    )

    if (
        current_pre_sha256
        != expected_pre_sha256
    ):
        raise RuntimeError(
            "Canonical market-price artifact "
            "changed after preflight."
        )

    current_candidate_sha256 = sha256_path(
        candidate_path
    )

    if (
        current_candidate_sha256
        != expected_candidate_sha256
    ):
        raise RuntimeError(
            "Candidate SHA-256 changed "
            "after preflight."
        )

    promotion_id = str(
        report["promotion_id"]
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
        sha256_path(backup_path)
        != expected_pre_sha256
    ):
        raise RuntimeError(
            "Existing rollback hardlink "
            "does not match the prestate."
        )

    temporary_path = (
        canonical_path.parent
        / (
            canonical_path.name
            + "."
            + promotion_id
            + ".tmp"
        )
    )

    if temporary_path.exists():
        temporary_path.unlink()

    shutil.copyfile(
        candidate_path,
        temporary_path,
    )

    with temporary_path.open(
        "rb"
    ) as handle:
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
            "Post-promotion SHA-256 "
            "does not match candidate."
        )

    post_value = json.loads(
        canonical_path.read_text(
            encoding="utf-8-sig"
        )
    )

    post_rows = post_value.get(
        "price_rows"
    )

    expected_post_row_count = int(
        report[
            "predicted_post_promotion"
        ][
            "row_count"
        ]
    )

    if (
        not isinstance(post_rows, list)
        or len(post_rows)
        != expected_post_row_count
    ):
        raise RuntimeError(
            "Post-promotion row count "
            "does not match preflight."
        )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    promotion_report_path = (
        output_dir
        / "signalforge_canonical_market_price_json_append_promotion.json"
    )

    promotion_report = {
        "adapter_type": (
            "canonical_market_price_json_append_promotion"
        ),
        "artifact_type": (
            "signalforge_canonical_market_price_json_append_promotion"
        ),
        "is_ready": True,
        "readiness_state": (
            "canonical_market_price_json_atomically_appended"
        ),
        "promotion_id": (
            promotion_id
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
        "post_row_count": len(
            post_rows
        ),
        "rollback_hardlink": str(
            backup_path
        ),
        "promotion_action": (
            "atomic_replace"
        ),
    }

    write_json(
        promotion_report_path,
        promotion_report,
    )

    print(
        "\n--- canonical market-price "
        "JSON append promotion ---"
    )

    print(
        json.dumps(
            promotion_report,
            indent=2,
            sort_keys=True,
        )
    )

    return promotion_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()

    subparsers = parser.add_subparsers(
        dest="command",
        required=True,
    )

    preflight_parser = subparsers.add_parser(
        "preflight"
    )

    preflight_parser.add_argument(
        "--canonical-json",
        required=True,
        type=Path,
    )

    preflight_parser.add_argument(
        "--append-delta-jsonl",
        required=True,
        type=Path,
    )

    preflight_parser.add_argument(
        "--decoded-manifest",
        required=True,
        type=Path,
    )

    preflight_parser.add_argument(
        "--expected-date",
        required=True,
    )

    preflight_parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )

    promote_parser = subparsers.add_parser(
        "promote"
    )

    promote_parser.add_argument(
        "--preflight-report",
        required=True,
        type=Path,
    )

    promote_parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    if args.command == "preflight":
        report = preflight(
            canonical_json=(
                args.canonical_json.resolve()
            ),
            append_delta_jsonl=(
                args.append_delta_jsonl.resolve()
            ),
            decoded_manifest=(
                args.decoded_manifest.resolve()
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
            if report["is_ready"]
            else 1
        )

    promotion = promote(
        preflight_report=(
            args.preflight_report.resolve()
        ),
        output_dir=(
            args.output_dir.resolve()
        ),
    )

    return (
        0
        if promotion["is_ready"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
