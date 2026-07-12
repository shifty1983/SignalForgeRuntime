from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any


BEGIN_MARKER = "SF_CHUNK_JSONL_BEGIN"
END_MARKER = "SF_CHUNK_JSONL_END"

REQUIRED_FILES = {
    "underlying_eod_prices.json",
    "option_universe_eod.json",
    "option_quote_eod.json",
    "manifest.json",
}


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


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


def parse_json_object(
    text: str,
    *,
    label: str,
) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"{label} is not valid JSON: {error}"
        ) from error

    if not isinstance(value, dict):
        raise RuntimeError(
            f"{label} is not a JSON object."
        )

    return value


def parse_transport_rows(
    path: Path,
) -> list[dict[str, Any]]:
    text = path.read_text(
        encoding="utf-8-sig",
        errors="replace",
    )

    lines = [
        line.strip()
        for line in text.splitlines()
    ]

    try:
        begin_index = lines.index(
            BEGIN_MARKER
        )
    except ValueError as error:
        raise RuntimeError(
            f"{BEGIN_MARKER} was not found."
        ) from error

    try:
        end_index = lines.index(
            END_MARKER,
            begin_index + 1,
        )
    except ValueError as error:
        raise RuntimeError(
            f"{END_MARKER} was not found."
        ) from error

    if end_index <= begin_index + 1:
        raise RuntimeError(
            "Transport block contains no chunk rows."
        )

    rows = []

    for relative_number, line in enumerate(
        lines[
            begin_index + 1:
            end_index
        ],
        start=1,
    ):
        if not line:
            continue

        row = parse_json_object(
            line,
            label=(
                "transport chunk row "
                f"{relative_number}"
            ),
        )

        rows.append(row)

    if not rows:
        raise RuntimeError(
            "No transport chunk rows were decoded."
        )

    return rows


def validate_and_decode_transport(
    rows: list[dict[str, Any]],
) -> tuple[
    bytes,
    dict[str, Any],
]:
    required_chunk_fields = {
        "chunk_count",
        "chunk_index",
        "compressed_sha256",
        "encoding",
        "export_id",
        "export_sha256",
        "payload_b64_chunk",
        "source_base_key",
        "source_files",
    }

    for row_number, row in enumerate(
        rows,
        start=1,
    ):
        missing_fields = sorted(
            required_chunk_fields
            - set(row)
        )

        if missing_fields:
            raise RuntimeError(
                "Transport row "
                f"{row_number} is missing fields: "
                + ", ".join(missing_fields)
            )

        if row.get("encoding") != "gzip+base64":
            raise RuntimeError(
                "Unsupported transport encoding: "
                f"{row.get('encoding')!r}"
            )

    identities = {
        (
            str(row["export_id"]),
            int(row["chunk_count"]),
            str(row["compressed_sha256"]),
            str(row["export_sha256"]),
            str(row["source_base_key"]),
            json.dumps(
                row["source_files"],
                sort_keys=True,
            ),
        )
        for row in rows
    }

    if len(identities) != 1:
        raise RuntimeError(
            "Transport chunk metadata is inconsistent."
        )

    (
        export_id,
        chunk_count,
        compressed_sha256,
        export_sha256,
        source_base_key,
        source_files_json,
    ) = next(iter(identities))

    if len(rows) != chunk_count:
        raise RuntimeError(
            "Chunk count mismatch: "
            f"metadata={chunk_count}, "
            f"observed={len(rows)}"
        )

    indexed_rows = {}

    for row in rows:
        chunk_index = int(
            row["chunk_index"]
        )

        if chunk_index in indexed_rows:
            raise RuntimeError(
                "Duplicate chunk index: "
                f"{chunk_index}"
            )

        indexed_rows[
            chunk_index
        ] = row

    expected_indexes = list(
        range(chunk_count)
    )

    observed_indexes = sorted(
        indexed_rows
    )

    if observed_indexes != expected_indexes:
        raise RuntimeError(
            "Chunk indexes are incomplete or out of range. "
            f"Expected {expected_indexes}; "
            f"observed {observed_indexes}."
        )

    encoded_payload = "".join(
        str(
            indexed_rows[index][
                "payload_b64_chunk"
            ]
        )
        for index in expected_indexes
    )

    try:
        compressed_bytes = (
            base64.b64decode(
                encoded_payload,
                validate=True,
            )
        )
    except Exception as error:
        raise RuntimeError(
            "Transport payload is not valid base64."
        ) from error

    actual_compressed_sha256 = (
        sha256_bytes(
            compressed_bytes
        )
    )

    if (
        actual_compressed_sha256
        != compressed_sha256
    ):
        raise RuntimeError(
            "Compressed SHA-256 mismatch: "
            f"expected={compressed_sha256}, "
            f"actual={actual_compressed_sha256}"
        )

    try:
        raw_bytes = gzip.decompress(
            compressed_bytes
        )
    except Exception as error:
        raise RuntimeError(
            "Transport gzip decompression failed."
        ) from error

    actual_export_sha256 = sha256_bytes(
        raw_bytes
    )

    if actual_export_sha256 != export_sha256:
        raise RuntimeError(
            "Export SHA-256 mismatch: "
            f"expected={export_sha256}, "
            f"actual={actual_export_sha256}"
        )

    metadata = {
        "export_id": export_id,
        "chunk_count": chunk_count,
        "compressed_sha256": (
            compressed_sha256
        ),
        "export_sha256": export_sha256,
        "source_base_key": (
            source_base_key
        ),
        "source_files": json.loads(
            source_files_json
        ),
        "compressed_bytes": len(
            compressed_bytes
        ),
        "raw_export_bytes": len(
            raw_bytes
        ),
    }

    return raw_bytes, metadata


def parse_raw_file_records(
    raw_bytes: bytes,
) -> list[dict[str, Any]]:
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RuntimeError(
            "Decoded transport payload is not UTF-8."
        ) from error

    records = []

    for line_number, line in enumerate(
        text.splitlines(),
        start=1,
    ):
        line = line.strip()

        if not line:
            continue

        record = parse_json_object(
            line,
            label=(
                "raw file record "
                f"{line_number}"
            ),
        )

        records.append(record)

    if not records:
        raise RuntimeError(
            "Transport contained no raw file records."
        )

    return records


def decode_payload_wrapper(
    *,
    raw_text: str,
    file_name: str,
) -> tuple[
    list[dict[str, Any]],
    dict[str, Any],
]:
    wrapper = parse_json_object(
        raw_text,
        label=f"{file_name} wrapper",
    )

    if (
        wrapper.get("artifact_type")
        != "signalforge_daily_eod_delta_payload"
    ):
        raise RuntimeError(
            f"{file_name} has an unexpected "
            "artifact_type."
        )

    if (
        wrapper.get("encoding")
        != "jsonl+gzip+base64"
    ):
        raise RuntimeError(
            f"{file_name} has unsupported encoding "
            f"{wrapper.get('encoding')!r}."
        )

    encoded_payload = wrapper.get(
        "payload_b64"
    )

    if not isinstance(
        encoded_payload,
        str,
    ):
        raise RuntimeError(
            f"{file_name} payload_b64 is missing."
        )

    try:
        compressed_bytes = (
            base64.b64decode(
                encoded_payload,
                validate=True,
            )
        )

        raw_bytes = gzip.decompress(
            compressed_bytes
        )

        jsonl_text = raw_bytes.decode(
            "utf-8"
        )

    except Exception as error:
        raise RuntimeError(
            f"{file_name} payload decode failed."
        ) from error

    rows = []

    for line_number, line in enumerate(
        jsonl_text.splitlines(),
        start=1,
    ):
        line = line.strip()

        if not line:
            continue

        row = parse_json_object(
            line,
            label=(
                f"{file_name} decoded row "
                f"{line_number}"
            ),
        )

        rows.append(row)

    expected_row_count = int(
        wrapper.get(
            "row_count",
            -1,
        )
    )

    if len(rows) != expected_row_count:
        raise RuntimeError(
            f"{file_name} row-count mismatch: "
            f"wrapper={expected_row_count}, "
            f"decoded={len(rows)}"
        )

    expected_raw_bytes = int(
        wrapper.get(
            "raw_bytes",
            -1,
        )
    )

    if len(raw_bytes) != expected_raw_bytes:
        raise RuntimeError(
            f"{file_name} raw-byte mismatch: "
            f"wrapper={expected_raw_bytes}, "
            f"decoded={len(raw_bytes)}"
        )

    expected_gzip_bytes = int(
        wrapper.get(
            "gzip_bytes",
            -1,
        )
    )

    if (
        len(compressed_bytes)
        != expected_gzip_bytes
    ):
        raise RuntimeError(
            f"{file_name} gzip-byte mismatch: "
            f"wrapper={expected_gzip_bytes}, "
            f"decoded={len(compressed_bytes)}"
        )

    return rows, {
        "name": wrapper.get("name"),
        "key": wrapper.get("key"),
        "row_count": len(rows),
        "raw_bytes": len(raw_bytes),
        "gzip_bytes": len(
            compressed_bytes
        ),
    }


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


def decode_export(
    *,
    chunk_export: Path,
    output_dir: Path,
) -> dict[str, Any]:
    transport_rows = parse_transport_rows(
        chunk_export
    )

    raw_bytes, transport_metadata = (
        validate_and_decode_transport(
            transport_rows
        )
    )

    raw_file_records = (
        parse_raw_file_records(
            raw_bytes
        )
    )

    records_by_name = {}

    for record_number, record in enumerate(
        raw_file_records,
        start=1,
    ):
        file_name = str(
            record.get(
                "file_name",
                "",
            )
        ).strip()

        if not file_name:
            raise RuntimeError(
                "Raw file record "
                f"{record_number} has no file_name."
            )

        if file_name in records_by_name:
            raise RuntimeError(
                "Duplicate raw file record: "
                f"{file_name}"
            )

        raw_text = record.get(
            "raw_text"
        )

        if not isinstance(
            raw_text,
            str,
        ):
            raise RuntimeError(
                f"{file_name} raw_text is missing."
            )

        expected_sha256 = record.get(
            "raw_text_sha256"
        )

        actual_sha256 = sha256_bytes(
            raw_text.encode("utf-8")
        )

        if (
            expected_sha256 is not None
            and str(expected_sha256)
            != actual_sha256
        ):
            raise RuntimeError(
                f"{file_name} raw-text SHA-256 "
                "mismatch."
            )

        records_by_name[
            file_name
        ] = record

    observed_files = set(
        records_by_name
    )

    missing_files = sorted(
        REQUIRED_FILES
        - observed_files
    )

    extra_files = sorted(
        observed_files
        - REQUIRED_FILES
    )

    if missing_files or extra_files:
        raise RuntimeError(
            "Unexpected transported file set. "
            f"missing={missing_files}, "
            f"extra={extra_files}"
        )

    exact_dir = (
        output_dir
        / "objectstore_raw"
    )

    decoded_dir = (
        output_dir
        / "decoded"
    )

    exact_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    decoded_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    payload_reports = {}

    for file_name in sorted(
        REQUIRED_FILES
    ):
        record = records_by_name[
            file_name
        ]

        raw_text = str(
            record["raw_text"]
        )

        exact_path = (
            exact_dir
            / file_name
        )

        exact_path.write_text(
            raw_text,
            encoding="utf-8",
        )

        if file_name == "manifest.json":
            manifest = parse_json_object(
                raw_text,
                label="manifest.json",
            )

            decoded_path = (
                decoded_dir
                / "manifest.json"
            )

            write_json(
                decoded_path,
                manifest,
            )

            payload_reports[
                file_name
            ] = {
                "transport_key": (
                    record.get("key")
                ),
                "raw_text_sha256": (
                    sha256_bytes(
                        raw_text.encode(
                            "utf-8"
                        )
                    )
                ),
                "decoded_path": str(
                    decoded_path
                ),
                "is_ready": (
                    manifest.get(
                        "is_ready"
                    )
                ),
                "blocker_count": (
                    manifest.get(
                        "blocker_count"
                    )
                ),
                "warning_count": (
                    manifest.get(
                        "warning_count"
                    )
                ),
                "export_date": (
                    manifest.get(
                        "export_date"
                    )
                ),
            }

            continue

        rows, wrapper_report = (
            decode_payload_wrapper(
                raw_text=raw_text,
                file_name=file_name,
            )
        )

        decoded_name = (
            Path(file_name).stem
            + ".jsonl"
        )

        decoded_path = (
            decoded_dir
            / decoded_name
        )

        write_jsonl(
            decoded_path,
            rows,
        )

        payload_reports[
            file_name
        ] = {
            "transport_key": (
                record.get("key")
            ),
            "raw_text_sha256": (
                sha256_bytes(
                    raw_text.encode(
                        "utf-8"
                    )
                )
            ),
            "decoded_path": str(
                decoded_path
            ),
            **wrapper_report,
        }

    manifest = json.loads(
        (
            decoded_dir
            / "manifest.json"
        ).read_text(
            encoding="utf-8"
        )
    )

    option_quote_count = int(
        payload_reports[
            "option_quote_eod.json"
        ][
            "row_count"
        ]
    )

    option_universe_count = int(
        payload_reports[
            "option_universe_eod.json"
        ][
            "row_count"
        ]
    )

    underlying_count = int(
        payload_reports[
            "underlying_eod_prices.json"
        ][
            "row_count"
        ]
    )

    checks = {
        "required_file_set_exact": True,
        "manifest_is_ready": (
            manifest.get("is_ready")
            is True
        ),
        "manifest_blocker_count_is_zero": (
            int(
                manifest.get(
                    "blocker_count",
                    -1,
                )
            )
            == 0
        ),
        "underlying_rows_nonempty": (
            underlying_count > 0
        ),
        "option_universe_rows_nonempty": (
            option_universe_count > 0
        ),
        "option_quote_rows_nonempty": (
            option_quote_count > 0
        ),
        "option_universe_quote_counts_equal": (
            option_universe_count
            == option_quote_count
        ),
        "manifest_underlying_count_matches": (
            int(
                manifest.get(
                    "underlying_eod_price_row_count",
                    -1,
                )
            )
            == underlying_count
        ),
        "manifest_option_universe_count_matches": (
            int(
                manifest.get(
                    "option_universe_row_count",
                    -1,
                )
            )
            == option_universe_count
        ),
        "manifest_option_quote_count_matches": (
            int(
                manifest.get(
                    "option_quote_row_count",
                    -1,
                )
            )
            == option_quote_count
        ),
    }

    is_ready = all(
        checks.values()
    )

    summary = {
        "adapter_type": (
            "signalforge_daily_eod_chunk_export_decoder"
        ),
        "artifact_type": (
            "signalforge_daily_eod_chunk_decode_summary"
        ),
        "is_ready": is_ready,
        "readiness_state": (
            "daily_eod_chunk_decoded_and_validated"
            if is_ready
            else
            "daily_eod_chunk_decode_validation_failed"
        ),
        "chunk_export": str(
            chunk_export
        ),
        "output_dir": str(
            output_dir
        ),
        "transport": transport_metadata,
        "export_date": (
            manifest.get("export_date")
        ),
        "object_store_base_key": (
            manifest.get(
                "object_store_base_key"
            )
        ),
        "manifest_status": (
            manifest.get("status")
        ),
        "underlying_row_count": (
            underlying_count
        ),
        "option_universe_row_count": (
            option_universe_count
        ),
        "option_quote_row_count": (
            option_quote_count
        ),
        "payloads": payload_reports,
        "checks": checks,
        "policy_guards": {
            "canonical_mutation": False,
            "source_raw_mutation": False,
            "decoded_output_only": True,
        },
    }

    summary_path = (
        output_dir
        / (
            "signalforge_daily_eod_"
            "chunk_decode_summary.json"
        )
    )

    write_json(
        summary_path,
        summary,
    )

    compact = {
        "is_ready": (
            summary["is_ready"]
        ),
        "readiness_state": (
            summary[
                "readiness_state"
            ]
        ),
        "export_date": (
            summary["export_date"]
        ),
        "object_store_base_key": (
            summary[
                "object_store_base_key"
            ]
        ),
        "transport_chunk_count": (
            transport_metadata[
                "chunk_count"
            ]
        ),
        "underlying_row_count": (
            underlying_count
        ),
        "option_universe_row_count": (
            option_universe_count
        ),
        "option_quote_row_count": (
            option_quote_count
        ),
        "checks": checks,
        "decoded_directory": str(
            decoded_dir
        ),
        "summary": str(
            summary_path
        ),
    }

    print(
        "\n--- SignalForge daily EOD "
        "chunk decode compact ---"
    )

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )

    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Decode and validate a SignalForge "
            "QuantConnect daily EOD transport block."
        )
    )

    parser.add_argument(
        "--chunk-export",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )

    return parser


def main() -> int:
    args = build_parser().parse_args()

    summary = decode_export(
        chunk_export=(
            args.chunk_export.resolve()
        ),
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
