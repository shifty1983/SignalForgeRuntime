from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path


def extract_chunk_records(text: str) -> list[dict]:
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunk-file", default="data/incoming/quantconnect/latest/latest_chunk_export.txt")
    parser.add_argument("--output-dir", default="data/incoming/quantconnect/latest/raw_objectstore")
    parser.add_argument("--summary-path", default="artifacts/daily_qc_latest_decode/chunk_decode_summary.json")
    args = parser.parse_args()

    chunk_file = Path(args.chunk_file)
    output_dir = Path(args.output_dir)
    summary_path = Path(args.summary_path)

    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    text = chunk_file.read_text(encoding="utf-8")
    chunks = extract_chunk_records(text)

    blockers = []

    if not chunks:
        blockers.append("no_chunk_records_found")

    if not blockers:
        chunks = sorted(chunks, key=lambda row: int(row["chunk_index"]))

        expected_count = int(chunks[0]["chunk_count"])
        actual_indexes = [int(row["chunk_index"]) for row in chunks]

        if actual_indexes != list(range(expected_count)):
            blockers.append(f"missing_or_out_of_order_chunks:{actual_indexes}")

    extracted_files = []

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

        for line in raw_text.splitlines():
            if not line.strip():
                continue

            record = json.loads(line)
            file_name = record.get("file_name")
            raw_file_text = record.get("raw_text")

            if not file_name or raw_file_text is None:
                continue

            out_path = output_dir / file_name
            out_path.write_text(raw_file_text, encoding="utf-8")

            extracted_files.append({
                "file_name": file_name,
                "path": str(out_path),
                "chars": len(raw_file_text),
            })

    summary = {
        "adapter_type": "signalforge_latest_qc_chunk_decoder",
        "artifact_type": "signalforge_latest_qc_chunk_decode",
        "is_ready": len(blockers) == 0,
        "closure_state": "latest_chunk_decoded_to_raw_objectstore_payloads" if len(blockers) == 0 else "latest_chunk_decode_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "chunk_file": str(chunk_file),
        "output_dir": str(output_dir),
        "extracted_file_count": len(extracted_files),
        "extracted_files": extracted_files,
    }

    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
