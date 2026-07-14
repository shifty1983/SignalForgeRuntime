from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path
from typing import Any


EXPECTED_FILES = [
    "underlying_eod_prices.json",
    "option_universe_eod.json",
    "option_quote_eod.json",
    "manifest.json",
]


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

        if in_block and line:
            rows.append(json.loads(line))

    return rows


def decode_payload_row_count(raw_text: str) -> dict[str, Any]:
    payload = json.loads(raw_text)

    encoding = payload.get("encoding")

    report = {
        "artifact_type": payload.get("artifact_type"),
        "encoding": encoding,
        "payload_row_count": payload.get("row_count"),
        "payload_raw_bytes": payload.get("raw_bytes"),
        "payload_gzip_bytes": payload.get("gzip_bytes"),
        "decoded_row_count": None,
        "decode_ok": False,
    }

    if encoding != "jsonl+gzip+base64":
        report["error"] = f"unexpected_payload_encoding:{encoding}"
        return report

    compressed = base64.b64decode(payload["payload_b64"].encode("ascii"))
    raw_jsonl = gzip.decompress(compressed).decode("utf-8")

    rows = [json.loads(line) for line in raw_jsonl.splitlines() if line.strip()]

    report["decoded_row_count"] = len(rows)
    report["decode_ok"] = True

    if payload.get("row_count") is not None and int(payload["row_count"]) != len(rows):
        report["decode_ok"] = False
        report["error"] = "payload_row_count_mismatch"

    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--chunk-file",
        default="data/incoming/quantconnect/latest/latest_chunk_export.txt",
    )
    parser.add_argument(
        "--summary-path",
        default="artifacts/daily_qc_latest_smoke/smoke_summary.json",
    )

    args = parser.parse_args()

    chunk_file = Path(args.chunk_file)
    summary_path = Path(args.summary_path)
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    blockers = []
    warnings = []

    if not chunk_file.exists():
        blockers.append(f"chunk_file_missing:{chunk_file}")
        summary = {
            "adapter_type": "signalforge_latest_qc_chunk_smoke_check",
            "artifact_type": "signalforge_latest_qc_chunk_smoke_check",
            "is_ready": False,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "chunk_file": str(chunk_file),
        }
        summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 1

    text = chunk_file.read_text(encoding="utf-8", errors="replace")
    chunks = extract_chunk_records(text)

    if not chunks:
        blockers.append("no_chunk_records_found_between_SF_CHUNK_JSONL_markers")

    chunk_meta = {}
    raw_file_reports = []
    payload_reports = []
    manifest_report = None

    if not blockers:
        chunk_count_values = sorted(set(row.get("chunk_count") for row in chunks))
        export_ids = sorted(set(row.get("export_id") for row in chunks))
        encodings = sorted(set(row.get("encoding") for row in chunks))

        if len(chunk_count_values) != 1:
            blockers.append(f"inconsistent_chunk_count_values:{chunk_count_values}")

        if len(export_ids) != 1:
            blockers.append(f"inconsistent_export_ids:{export_ids}")

        if encodings != ["gzip+base64"]:
            blockers.append(f"unexpected_chunk_encodings:{encodings}")

        chunks = sorted(chunks, key=lambda row: int(row["chunk_index"]))

        expected_count = int(chunks[0]["chunk_count"])
        actual_indexes = [int(row["chunk_index"]) for row in chunks]

        if actual_indexes != list(range(expected_count)):
            blockers.append(f"chunk_indexes_not_contiguous:{actual_indexes}")

        if len(chunks) != expected_count:
            blockers.append(f"chunk_count_mismatch:expected_{expected_count}_found_{len(chunks)}")

        chunk_meta = {
            "export_id": chunks[0].get("export_id"),
            "export_filename": chunks[0].get("export_filename"),
            "chunk_count": expected_count,
            "chunk_size": chunks[0].get("chunk_size"),
            "encoding": chunks[0].get("encoding"),
            "source_base_key": chunks[0].get("source_base_key"),
            "source_files": chunks[0].get("source_files"),
        }

    raw_records = []

    if not blockers:
        encoded = "".join(row["payload_b64_chunk"] for row in chunks)
        compressed = base64.b64decode(encoded.encode("ascii"))

        compressed_sha256 = hashlib.sha256(compressed).hexdigest()
        expected_compressed_sha256 = chunks[0].get("compressed_sha256")

        if expected_compressed_sha256 and compressed_sha256 != expected_compressed_sha256:
            blockers.append("compressed_sha256_mismatch")

        raw_bytes = gzip.decompress(compressed)

        export_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        expected_export_sha256 = chunks[0].get("export_sha256")

        if expected_export_sha256 and export_sha256 != expected_export_sha256:
            blockers.append("export_sha256_mismatch")

        raw_text = raw_bytes.decode("utf-8")
        raw_records = [json.loads(line) for line in raw_text.splitlines() if line.strip()]

        chunk_meta.update({
            "compressed_sha256": compressed_sha256,
            "expected_compressed_sha256": expected_compressed_sha256,
            "export_sha256": export_sha256,
            "expected_export_sha256": expected_export_sha256,
            "raw_record_count": len(raw_records),
            "raw_bytes": len(raw_bytes),
            "compressed_bytes": len(compressed),
            "base64_chars": len(encoded),
        })

    raw_by_file = {}

    if not blockers:
        for record in raw_records:
            file_name = record.get("file_name")
            exists = bool(record.get("exists"))
            raw_text = record.get("raw_text")
            error = record.get("error")

            raw_file_reports.append({
                "file_name": file_name,
                "key": record.get("key"),
                "exists": exists,
                "has_raw_text": raw_text is not None,
                "raw_text_chars": len(raw_text) if isinstance(raw_text, str) else 0,
                "error": error,
            })

            if file_name and raw_text is not None:
                raw_by_file[file_name] = raw_text

        missing_expected = [name for name in EXPECTED_FILES if name not in raw_by_file]
        if missing_expected:
            blockers.append(f"missing_expected_raw_files:{missing_expected}")

    if not blockers:
        for file_name in [
            "underlying_eod_prices.json",
            "option_universe_eod.json",
            "option_quote_eod.json",
        ]:
            try:
                report = decode_payload_row_count(raw_by_file[file_name])
                report["file_name"] = file_name
                payload_reports.append(report)

                if not report.get("decode_ok"):
                    blockers.append(f"payload_decode_not_ok:{file_name}:{report.get('error')}")

            except Exception as exc:
                blockers.append(f"payload_decode_failed:{file_name}:{repr(exc)}")

        try:
            manifest = json.loads(raw_by_file["manifest.json"])
            manifest_report = {
                "parse_ok": True,
                "artifact_type": manifest.get("artifact_type"),
                "export_date": manifest.get("export_date"),
                "underlying_eod_price_row_count": manifest.get("underlying_eod_price_row_count"),
                "option_universe_row_count": manifest.get("option_universe_row_count"),
                "option_quote_row_count": manifest.get("option_quote_row_count"),
                "object_store_base_key": manifest.get("object_store_base_key"),
            }
        except Exception as exc:
            blockers.append(f"manifest_parse_failed:{repr(exc)}")
            manifest_report = {"parse_ok": False, "error": repr(exc)}

    summary = {
        "adapter_type": "signalforge_latest_qc_chunk_smoke_check",
        "artifact_type": "signalforge_latest_qc_chunk_smoke_check",
        "contract": "signalforge_latest_qc_chunk_smoke_check",
        "is_ready": len(blockers) == 0,
        "closure_state": "latest_chunk_export_smoke_passed" if len(blockers) == 0 else "latest_chunk_export_smoke_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "chunk_file": str(chunk_file),
        "chunk_file_size_bytes": chunk_file.stat().st_size,
        "chunk_meta": chunk_meta,
        "raw_file_reports": raw_file_reports,
        "payload_reports": payload_reports,
        "manifest_report": manifest_report,
        "data_mutation_policy": "read_only_no_runtime_append_no_decoded_file_writes",
    }

    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
