from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any


PAYLOAD_FILES = {
    "underlying_eod_prices.json": {
        "target": "data/runtime/market_prices/signalforge_market_price_history.jsonl",
        "dedupe_keys": ["date", "symbol"],
    },
    "option_universe_eod.json": {
        "target": "data/runtime/options/option_universe_eod.jsonl",
        "dedupe_keys": ["date", "underlying_symbol", "contract_symbol"],
    },
    "option_quote_eod.json": {
        "target": "data/runtime/option_quotes/option_quote_snapshot.jsonl",
        "dedupe_keys": ["date", "underlying_symbol", "contract_symbol"],
    },
}


def extract_chunk_records(text: str) -> list[dict[str, Any]]:
    rows = []
    in_block = False

    for line in text.splitlines():
        line = line.strip()

        if line == "SF_CHUNK_JSONL_BEGIN":
            in_block = True
            continue

        if line == "SF_CHUNK_JSONL_END":
            break

        if not in_block or not line:
            continue

        rows.append(json.loads(line))

    return rows


def reconstruct_raw_file_records(chunk_text: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    chunks = extract_chunk_records(chunk_text)

    if not chunks:
        raise ValueError("No SF_CHUNK_JSONL records found")

    chunk_count_values = sorted(set(row.get("chunk_count") for row in chunks))
    export_ids = sorted(set(row.get("export_id") for row in chunks))

    if len(chunk_count_values) != 1:
        raise ValueError(f"Inconsistent chunk_count values: {chunk_count_values}")

    if len(export_ids) != 1:
        raise ValueError(f"Inconsistent export_id values: {export_ids}")

    expected_count = int(chunk_count_values[0])
    chunks = sorted(chunks, key=lambda row: int(row["chunk_index"]))

    actual_indexes = [int(row["chunk_index"]) for row in chunks]
    expected_indexes = list(range(expected_count))

    if actual_indexes != expected_indexes:
        raise ValueError(f"Chunk indexes not contiguous. expected={expected_indexes} actual={actual_indexes}")

    encoded = "".join(row["payload_b64_chunk"] for row in chunks)
    compressed = base64.b64decode(encoded.encode("ascii"))

    compressed_sha256 = hashlib.sha256(compressed).hexdigest()
    expected_compressed_sha256 = chunks[0].get("compressed_sha256")

    if expected_compressed_sha256 and compressed_sha256 != expected_compressed_sha256:
        raise ValueError("compressed_sha256 mismatch")

    raw_bytes = gzip.decompress(compressed)

    export_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    expected_export_sha256 = chunks[0].get("export_sha256")

    if expected_export_sha256 and export_sha256 != expected_export_sha256:
        raise ValueError("export_sha256 mismatch")

    raw_text = raw_bytes.decode("utf-8")
    records = [json.loads(line) for line in raw_text.splitlines() if line.strip()]

    meta = {
        "export_id": chunks[0].get("export_id"),
        "export_filename": chunks[0].get("export_filename"),
        "chunk_count": expected_count,
        "compressed_sha256": compressed_sha256,
        "export_sha256": export_sha256,
        "source_base_key": chunks[0].get("source_base_key"),
        "source_files": chunks[0].get("source_files"),
        "raw_record_count": len(records),
    }

    return records, meta


def decode_payload_wrapper(raw_text: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    payload = json.loads(raw_text)

    if payload.get("encoding") != "jsonl+gzip+base64":
        raise ValueError(f"Unexpected payload encoding: {payload.get('encoding')}")

    compressed = base64.b64decode(payload["payload_b64"].encode("ascii"))
    raw_jsonl = gzip.decompress(compressed).decode("utf-8")

    rows = [json.loads(line) for line in raw_jsonl.splitlines() if line.strip()]
    metadata = {key: value for key, value in payload.items() if key != "payload_b64"}

    return metadata, rows


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []

    rows = []

    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")


def key_for(row: dict[str, Any], keys: list[str]) -> tuple[Any, ...]:
    return tuple(row.get(key) for key in keys)


def append_dedupe(target: Path, new_rows: list[dict[str, Any]], dedupe_keys: list[str]) -> dict[str, Any]:
    existing_rows = read_jsonl(target)

    merged: dict[tuple[Any, ...], dict[str, Any]] = {}

    for row in existing_rows:
        merged[key_for(row, dedupe_keys)] = row

    before_unique = len(merged)

    replaced_or_added = 0
    for row in new_rows:
        k = key_for(row, dedupe_keys)
        if merged.get(k) != row:
            replaced_or_added += 1
        merged[k] = row

    final_rows = sorted(
        merged.values(),
        key=lambda row: tuple("" if row.get(key) is None else str(row.get(key)) for key in dedupe_keys),
    )

    write_jsonl(target, final_rows)

    return {
        "target": str(target),
        "dedupe_keys": dedupe_keys,
        "existing_unique_count": before_unique,
        "new_row_count": len(new_rows),
        "final_unique_count": len(final_rows),
        "net_new_unique_count": len(final_rows) - before_unique,
        "added_or_replaced_count": replaced_or_added,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--chunk-file",
        default="data/incoming/quantconnect/latest_signalforge_daily_eod_objectstore_export_chunks.txt",
    )
    parser.add_argument(
        "--summary-dir",
        default="artifacts/daily_qc_append_latest",
    )

    args = parser.parse_args()

    chunk_file = Path(args.chunk_file)
    summary_dir = Path(args.summary_dir)
    summary_dir.mkdir(parents=True, exist_ok=True)

    blockers = []
    append_reports = []
    decode_reports = []

    if not chunk_file.exists():
        raise FileNotFoundError(chunk_file)

    chunk_text = chunk_file.read_text(encoding="utf-8")
    records, export_meta = reconstruct_raw_file_records(chunk_text)

    raw_by_file = {}

    for record in records:
        file_name = record.get("file_name")
        raw_text = record.get("raw_text")

        if file_name and raw_text is not None:
            raw_by_file[file_name] = raw_text

    manifest = None

    if "manifest.json" in raw_by_file:
        try:
            manifest = json.loads(raw_by_file["manifest.json"])
            (summary_dir / "latest_manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True),
                encoding="utf-8",
            )
        except Exception as exc:
            blockers.append(f"manifest_parse_failed:{repr(exc)}")

    for file_name, config in PAYLOAD_FILES.items():
        raw_text = raw_by_file.get(file_name)

        if raw_text is None:
            blockers.append(f"missing_payload_file:{file_name}")
            continue

        try:
            metadata, rows = decode_payload_wrapper(raw_text)

            decode_reports.append({
                "file_name": file_name,
                "metadata": metadata,
                "decoded_row_count": len(rows),
            })

            target = Path(config["target"])
            report = append_dedupe(target, rows, config["dedupe_keys"])
            report["source_file"] = file_name
            append_reports.append(report)

        except Exception as exc:
            blockers.append(f"decode_or_append_failed:{file_name}:{repr(exc)}")

    summary = {
        "adapter_type": "signalforge_daily_qc_chunk_append_to_history",
        "artifact_type": "signalforge_daily_qc_chunk_append_to_history",
        "contract": "signalforge_daily_qc_chunk_append_to_history",
        "is_ready": len(blockers) == 0,
        "closure_state": "daily_qc_payload_appended_to_history" if len(blockers) == 0 else "daily_qc_payload_append_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "chunk_file": str(chunk_file),
        "export_meta": export_meta,
        "manifest": manifest,
        "decode_reports": decode_reports,
        "append_reports": append_reports,
        "permanent_data_policy": "append_dedupe_to_existing_history_files_no_daily_data_folders",
    }

    summary_path = summary_dir / "signalforge_daily_qc_chunk_append_to_history_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    # Keep a small append log, not full data.
    log_path = Path("data/runtime/quantconnect_daily_append_log.jsonl")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "artifact_type": summary["artifact_type"],
            "is_ready": summary["is_ready"],
            "closure_state": summary["closure_state"],
            "export_meta": export_meta,
            "append_reports": append_reports,
            "blockers": blockers,
        }, separators=(",", ":"), sort_keys=True) + "\n")

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
