from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path
from typing import Any


DEFAULT_SOURCE = Path(
    "data/incoming/quantconnect/latest/decoded_jsonl/"
    "underlying_eod_prices.jsonl"
)

DEFAULT_TARGET = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "market_price/signalforge_qc_replay_market_price_behavior_input.json"
)

DEFAULT_SUMMARY = Path(
    "artifacts/daily_qc_latest_append/"
    "market_price_upsert_summary.json"
)

DEFAULT_BACKUP = Path(
    "artifacts/daily_qc_latest_append/"
    "market_price_before_latest_update.json"
)

REQUIRED_FIELDS = {
    "date",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "volume",
}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []

    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()

            if not line:
                continue

            value = json.loads(line)

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected JSON object on line {line_number}"
                )

            rows.append(value)

    return rows


def row_key(row: dict[str, Any]) -> tuple[str, str]:
    return str(row.get("date")), str(row.get("symbol"))


def main() -> int:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--source",
        default=str(DEFAULT_SOURCE),
    )
    parser.add_argument(
        "--target",
        default=str(DEFAULT_TARGET),
    )
    parser.add_argument(
        "--summary",
        default=str(DEFAULT_SUMMARY),
    )
    parser.add_argument(
        "--backup",
        default=str(DEFAULT_BACKUP),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually modify the canonical target. Default is dry-run.",
    )

    args = parser.parse_args()

    source = Path(args.source)
    target = Path(args.target)
    summary_path = Path(args.summary)
    backup_path = Path(args.backup)

    summary_path.parent.mkdir(parents=True, exist_ok=True)

    blockers = []
    warnings = []

    if not source.exists():
        blockers.append(f"source_missing:{source}")

    if not target.exists():
        blockers.append(f"target_missing:{target}")

    if blockers:
        summary = {
            "is_ready": False,
            "blockers": blockers,
        }
        print(json.dumps(summary, indent=2))
        return 1

    incoming_rows = read_jsonl(source)

    incoming_keys = [row_key(row) for row in incoming_rows]

    if len(set(incoming_keys)) != len(incoming_keys):
        blockers.append("duplicate_incoming_date_symbol_keys")

    normalized_rows = []

    for row in incoming_rows:
        missing = sorted(
            field for field in REQUIRED_FIELDS
            if row.get(field) is None
        )

        if missing:
            blockers.append(
                f"missing_required_fields:"
                f"{row_key(row)}:{missing}"
            )
            continue

        date = str(row["date"])
        symbol = str(row["symbol"])

        normalized_rows.append({
            "close": row["close"],
            "date": date,
            "high": row["high"],
            "low": row["low"],
            "open": row["open"],
            "source_request_id": (
                f"signalforge_daily_quantconnect_{date.replace('-', '')}"
            ),
            "source_result_dir": (
                "data/incoming/quantconnect/latest"
            ),
            "symbol": symbol,
            "volume": row["volume"],
        })

    canonical = json.loads(
        target.read_text(encoding="utf-8-sig")
    )

    price_rows = canonical.get("price_rows")

    if not isinstance(price_rows, list):
        blockers.append(
            "canonical_price_rows_missing_or_not_list"
        )
        price_rows = []

    existing_index = {}

    for index, row in enumerate(price_rows):
        if isinstance(row, dict):
            existing_index[row_key(row)] = index

    added = 0
    replaced = 0
    unchanged = 0

    proposed_rows = list(price_rows)

    for row in normalized_rows:
        key = row_key(row)
        existing_position = existing_index.get(key)

        if existing_position is None:
            existing_index[key] = len(proposed_rows)
            proposed_rows.append(row)
            added += 1
        elif proposed_rows[existing_position] == row:
            unchanged += 1
        else:
            proposed_rows[existing_position] = row
            replaced += 1

    original_count = len(price_rows)
    proposed_count = len(proposed_rows)

    if proposed_count != original_count + added:
        blockers.append("proposed_row_count_validation_failed")

    summary = {
        "adapter_type": (
            "signalforge_daily_market_price_canonical_upserter"
        ),
        "artifact_type": (
            "signalforge_daily_market_price_canonical_upsert"
        ),
        "contract": (
            "signalforge_daily_market_price_canonical_upsert"
        ),
        "is_ready": len(blockers) == 0,
        "closure_state": (
            "daily_market_price_upsert_ready"
            if len(blockers) == 0 and not args.apply
            else
            "daily_market_price_upsert_applied"
            if len(blockers) == 0
            else
            "daily_market_price_upsert_blocked"
        ),
        "apply_requested": args.apply,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "source": str(source),
        "target": str(target),
        "incoming_row_count": len(incoming_rows),
        "original_canonical_row_count": original_count,
        "proposed_canonical_row_count": proposed_count,
        "added_count": added,
        "replaced_count": replaced,
        "unchanged_count": unchanged,
        "incoming_keys": [
            {
                "date": key[0],
                "symbol": key[1],
            }
            for key in incoming_keys
        ],
        "mutation_state": (
            "applied"
            if args.apply and len(blockers) == 0
            else "dry_run"
        ),
    }

    if args.apply and not blockers:
        backup_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        shutil.copy2(target, backup_path)

        canonical["price_rows"] = proposed_rows
        canonical["row_count"] = proposed_count

        temp_path = target.with_suffix(
            target.suffix + ".tmp"
        )

        temp_path.write_text(
            json.dumps(
                canonical,
                indent=2,
                sort_keys=True,
            ),
            encoding="utf-8",
        )

        written = json.loads(
            temp_path.read_text(encoding="utf-8")
        )

        written_rows = written.get("price_rows")

        if (
            not isinstance(written_rows, list)
            or len(written_rows) != proposed_count
        ):
            temp_path.unlink(missing_ok=True)
            raise RuntimeError(
                "Temporary canonical output failed validation"
            )

        os.replace(temp_path, target)

        summary["backup_path"] = str(backup_path)
        summary["written_target_size_bytes"] = (
            target.stat().st_size
        )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
