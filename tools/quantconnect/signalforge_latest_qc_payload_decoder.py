from __future__ import annotations

import argparse
import base64
import gzip
import json
from pathlib import Path


PAYLOADS = [
    "underlying_eod_prices.json",
    "option_universe_eod.json",
    "option_quote_eod.json",
]


def decode_payload(path: Path) -> tuple[dict, list[dict]]:
    payload = json.loads(path.read_text(encoding="utf-8"))

    if payload.get("encoding") != "jsonl+gzip+base64":
        raise ValueError(f"{path} unexpected encoding: {payload.get('encoding')}")

    compressed = base64.b64decode(payload["payload_b64"].encode("ascii"))
    raw_jsonl = gzip.decompress(compressed).decode("utf-8")
    rows = [json.loads(line) for line in raw_jsonl.splitlines() if line.strip()]

    metadata = {key: value for key, value in payload.items() if key != "payload_b64"}
    return metadata, rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default="data/incoming/quantconnect/latest/raw_objectstore")
    parser.add_argument("--output-dir", default="data/incoming/quantconnect/latest/decoded_jsonl")
    parser.add_argument("--summary-path", default="artifacts/daily_qc_latest_decode/payload_decode_summary.json")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)
    summary_path = Path(args.summary_path)

    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    blockers = []
    reports = []

    for file_name in PAYLOADS:
        input_path = input_dir / file_name

        if not input_path.exists():
            blockers.append(f"missing_payload:{file_name}")
            continue

        try:
            metadata, rows = decode_payload(input_path)
            output_path = output_dir / file_name.replace(".json", ".jsonl")
            write_jsonl(output_path, rows)

            reports.append({
                "source_file": file_name,
                "output_path": str(output_path),
                "row_count": len(rows),
                "metadata": metadata,
            })

        except Exception as exc:
            blockers.append(f"decode_failed:{file_name}:{repr(exc)}")

    manifest_path = input_dir / "manifest.json"
    if manifest_path.exists():
        (output_dir / "manifest.json").write_text(
            manifest_path.read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    summary = {
        "adapter_type": "signalforge_latest_qc_payload_decoder",
        "artifact_type": "signalforge_latest_qc_payload_decode",
        "is_ready": len(blockers) == 0,
        "closure_state": "latest_payloads_decoded_to_jsonl" if len(blockers) == 0 else "latest_payload_decode_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "decode_reports": reports,
    }

    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
