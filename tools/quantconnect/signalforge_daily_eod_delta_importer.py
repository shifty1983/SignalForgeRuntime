# Stage 41C generated local SignalForge daily EOD delta importer.
#
# Input:
#   data/incoming/quantconnect/daily/YYYYMMDD/
#     underlying_eod_prices.jsonl.gz
#     option_universe_eod.jsonl.gz
#     option_quote_eod.jsonl.gz
#     manifest.json
#
# Output:
#   data/runtime/market_prices/signalforge_market_price_history.jsonl
#   data/runtime/options/option_universe_eod.jsonl
#   data/runtime/option_quotes/option_quote_snapshot.jsonl

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
from typing import Any


def read_jsonl_gz(path: Path) -> list[dict[str, Any]]:
    rows = []

    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()

            if not line:
                continue

            value = json.loads(line)

            if isinstance(value, dict):
                rows.append(value)

    return rows


def read_existing_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []

    rows = []

    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()

            if not line:
                continue

            value = json.loads(line)

            if isinstance(value, dict):
                rows.append(value)

    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")


def dedupe_key(row: dict[str, Any], keys: list[str]) -> tuple[Any, ...]:
    return tuple(row.get(key) for key in keys)


def append_dedupe(target: Path, new_rows: list[dict[str, Any]], keys: list[str]) -> dict[str, Any]:
    existing = read_existing_jsonl(target)

    merged: dict[tuple[Any, ...], dict[str, Any]] = {}

    for row in existing:
        merged[dedupe_key(row, keys)] = row

    before_count = len(merged)

    for row in new_rows:
        merged[dedupe_key(row, keys)] = row

    rows = sorted(
        merged.values(),
        key=lambda row: tuple(str(row.get(key, "")) for key in keys),
    )

    write_jsonl(target, rows)

    return {
        "target": str(target),
        "existing_unique_count": before_count,
        "new_row_count": len(new_rows),
        "final_unique_count": len(rows),
        "added_or_replaced_count": len(rows) - before_count,
        "dedupe_keys": keys,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--output-root", default="data/runtime")
    parser.add_argument("--summary-path", default=None)

    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    output_root = Path(args.output_root)

    underlying_path = input_dir / "underlying_eod_prices.jsonl.gz"
    universe_path = input_dir / "option_universe_eod.jsonl.gz"
    quote_path = input_dir / "option_quote_eod.jsonl.gz"
    manifest_path = input_dir / "manifest.json"

    missing = [
        str(path)
        for path in [underlying_path, universe_path, quote_path, manifest_path]
        if not path.exists()
    ]

    if missing:
        raise FileNotFoundError({"missing_daily_delta_files": missing})

    underlying_rows = read_jsonl_gz(underlying_path)
    universe_rows = read_jsonl_gz(universe_path)
    quote_rows = read_jsonl_gz(quote_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    market_target = output_root / "market_prices/signalforge_market_price_history.jsonl"
    universe_target = output_root / "options/option_universe_eod.jsonl"
    quote_target = output_root / "option_quotes/option_quote_snapshot.jsonl"

    reports = [
        append_dedupe(market_target, underlying_rows, ["date", "symbol"]),
        append_dedupe(universe_target, universe_rows, ["date", "underlying_symbol", "contract_symbol"]),
        append_dedupe(quote_target, quote_rows, ["date", "underlying_symbol", "contract_symbol"]),
    ]

    summary = {
        "adapter_type": "signalforge_daily_eod_delta_importer",
        "artifact_type": "signalforge_daily_eod_delta_import",
        "contract": "signalforge_daily_eod_delta_import",
        "is_ready": True,
        "input_dir": str(input_dir),
        "output_root": str(output_root),
        "source_manifest": manifest,
        "input_row_counts": {
            "underlying_eod_prices": len(underlying_rows),
            "option_universe_eod": len(universe_rows),
            "option_quote_eod": len(quote_rows),
        },
        "merge_reports": reports,
    }

    if args.summary_path:
        summary_path = Path(args.summary_path)
    else:
        summary_path = output_root / "quantconnect_daily_delta/import_summary.json"

    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
