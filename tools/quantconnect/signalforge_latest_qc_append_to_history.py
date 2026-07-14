from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


APPEND_TARGETS = {
    "underlying_eod_prices.jsonl": {
        "target": "data/runtime/market_prices/signalforge_market_price_history.jsonl",
        "dedupe_keys": ["date", "symbol"],
    },
    "option_universe_eod.jsonl": {
        "target": "data/runtime/options/option_universe_eod.jsonl",
        "dedupe_keys": ["date", "underlying_symbol", "contract_symbol"],
    },
    "option_quote_eod.jsonl": {
        "target": "data/runtime/option_quotes/option_quote_snapshot.jsonl",
        "dedupe_keys": ["date", "underlying_symbol", "contract_symbol"],
    },
}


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


def row_key(row: dict[str, Any], keys: list[str]) -> tuple:
    return tuple(row.get(key) for key in keys)


def append_dedupe(source: Path, target: Path, keys: list[str]) -> dict[str, Any]:
    source_rows = read_jsonl(source)
    target_rows = read_jsonl(target)

    merged = {}

    for row in target_rows:
        merged[row_key(row, keys)] = row

    before = len(merged)

    added_or_replaced = 0
    for row in source_rows:
        key = row_key(row, keys)
        if merged.get(key) != row:
            added_or_replaced += 1
        merged[key] = row

    final_rows = sorted(
        merged.values(),
        key=lambda row: tuple("" if row.get(key) is None else str(row.get(key)) for key in keys),
    )

    write_jsonl(target, final_rows)

    return {
        "source": str(source),
        "target": str(target),
        "dedupe_keys": keys,
        "source_row_count": len(source_rows),
        "existing_unique_count": before,
        "final_unique_count": len(final_rows),
        "net_new_unique_count": len(final_rows) - before,
        "added_or_replaced_count": added_or_replaced,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default="data/incoming/quantconnect/latest/decoded_jsonl")
    parser.add_argument("--summary-path", default="artifacts/daily_qc_latest_append/append_summary.json")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    summary_path = Path(args.summary_path)
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    blockers = []
    reports = []

    for file_name, config in APPEND_TARGETS.items():
        source = input_dir / file_name

        if not source.exists():
            blockers.append(f"missing_decoded_file:{file_name}")
            continue

        try:
            reports.append(
                append_dedupe(
                    source=source,
                    target=Path(config["target"]),
                    keys=config["dedupe_keys"],
                )
            )
        except Exception as exc:
            blockers.append(f"append_failed:{file_name}:{repr(exc)}")

    summary = {
        "adapter_type": "signalforge_latest_qc_append_to_history",
        "artifact_type": "signalforge_latest_qc_append_to_history",
        "is_ready": len(blockers) == 0,
        "closure_state": "latest_daily_rows_appended_to_existing_history" if len(blockers) == 0 else "latest_daily_append_blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_dir": str(input_dir),
        "append_reports": reports,
        "storage_policy": "fixed_latest_staging_folder_then_append_dedupe_to_existing_history",
    }

    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
