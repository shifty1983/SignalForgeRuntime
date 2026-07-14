from __future__ import annotations

import csv
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage41b_daily_data_freshness_gate"

TODAY = date.today()

SEARCH_ROOTS = [
    REPO / "data",
    REPO / "artifacts",
]

SURFACES = {
    "market_price_history": {
        "patterns": [
            "*market*price*.jsonl",
            "*prices*.jsonl",
            "*ohlc*.jsonl",
            "*ohlcv*.jsonl",
            "*bars*.jsonl",
            "*market*price*.csv",
            "*prices*.csv",
            "*ohlc*.csv",
            "*ohlcv*.csv",
            "*bars*.csv",
        ],
        "date_keys": ["date", "quote_date", "price_date", "source_price_date", "as_of_date"],
    },
    "asset_behavior": {
        "patterns": [
            "*asset_behavior*.jsonl",
            "*historical_asset_behavior_rows*.jsonl",
            "*market_price_behavior*.jsonl",
        ],
        "date_keys": ["date", "as_of_date", "source_price_date"],
    },
    "options_raw_or_quotes": {
        "patterns": [
            "*option*.jsonl",
            "*options*.jsonl",
            "*contract*.jsonl",
            "*quote*.jsonl",
            "*canonical_options*.jsonl",
        ],
        "date_keys": ["date", "quote_date", "as_of_date", "source_date"],
    },
    "option_behavior": {
        "patterns": [
            "*option_behavior*.jsonl",
            "*historical_option_behavior_rows*.jsonl",
            "*options_behavior*.jsonl",
        ],
        "date_keys": ["date", "as_of_date", "source_date", "quote_date"],
    },
    "regime": {
        "patterns": [
            "*regime*.jsonl",
            "*weekly_regime*.jsonl",
            "*market_regime*.jsonl",
        ],
        "date_keys": ["date", "as_of_date", "source_date"],
    },
    "daily_decision": {
        "patterns": [
            "*historical_decision_rows*.jsonl",
            "*decision*.jsonl",
            "*candidate*.jsonl",
        ],
        "date_keys": ["date", "decision_date", "as_of_date"],
    },
}


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None

    text = str(value)[:10]

    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except Exception:
            pass

    return None


def sample_jsonl(path: Path, limit: int = 5000) -> list[dict[str, Any]]:
    rows = []

    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()

                if not line:
                    continue

                try:
                    row = json.loads(line)
                except Exception:
                    continue

                if isinstance(row, dict):
                    rows.append(row)

                if len(rows) >= limit:
                    break
    except Exception:
        pass

    return rows


def sample_csv(path: Path, limit: int = 5000) -> list[dict[str, Any]]:
    rows = []

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)

            for row in reader:
                rows.append(dict(row))

                if len(rows) >= limit:
                    break
    except Exception:
        pass

    return rows


def first_present(row: dict[str, Any], keys: list[str]) -> Any:
    for key in keys:
        value = row.get(key)

        if value not in (None, ""):
            return value

    return None


def discover_files(patterns: list[str]) -> list[Path]:
    files = []

    for root in SEARCH_ROOTS:
        if not root.exists():
            continue

        for pattern in patterns:
            files.extend(root.rglob(pattern))

    return sorted(set([path for path in files if path.is_file()]), key=lambda p: (-p.stat().st_size, p.as_posix()))


def inspect_file(path: Path, date_keys: list[str]) -> dict[str, Any]:
    suffix = path.suffix.lower()

    if suffix == ".jsonl":
        rows = sample_jsonl(path)
    elif suffix == ".csv":
        rows = sample_csv(path)
    else:
        rows = []

    dates = []

    for row in rows:
        dt = parse_date(first_present(row, date_keys))

        if dt:
            dates.append(dt)

    latest = max(dates) if dates else None
    earliest = min(dates) if dates else None

    return {
        "path": rel(path),
        "size_bytes": path.stat().st_size,
        "sample_row_count": len(rows),
        "sample_date_count": len(dates),
        "earliest_sample_date": earliest.isoformat() if earliest else None,
        "latest_sample_date": latest.isoformat() if latest else None,
        "days_stale_from_today": (TODAY - latest).days if latest else None,
    }


def surface_report(surface: str, config: dict[str, Any]) -> dict[str, Any]:
    files = discover_files(config["patterns"])
    reports = [inspect_file(path, config["date_keys"]) for path in files[:80]]

    dated = [row for row in reports if row["latest_sample_date"]]

    dated = sorted(
        dated,
        key=lambda row: (
            row["days_stale_from_today"] if row["days_stale_from_today"] is not None else 999999,
            -row["size_bytes"],
            row["path"],
        ),
    )

    best = dated[0] if dated else None

    return {
        "surface": surface,
        "candidate_file_count": len(files),
        "inspected_file_count": len(reports),
        "dated_file_count": len(dated),
        "best_file": best,
        "top_dated_files": dated[:10],
        "is_present": best is not None,
        "is_current_to_today": best is not None and best["days_stale_from_today"] == 0,
        "is_current_to_previous_business_day": best is not None and best["days_stale_from_today"] <= 3,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    surface_reports = [
        surface_report(surface, config)
        for surface, config in SURFACES.items()
    ]

    missing_surfaces = [
        row["surface"] for row in surface_reports
        if not row["is_present"]
    ]

    stale_surfaces = [
        row["surface"] for row in surface_reports
        if row["is_present"] and not row["is_current_to_previous_business_day"]
    ]

    # Known updater gap from Stage 41A:
    # market_price_behavior_cli builds behavior from price input;
    # no downloader/updater was found for market price history.
    updater_gap_actions = [
        {
            "surface": "market_price_history",
            "gap": "price_history_updater_missing",
            "required_action": "create daily market price history updater before market_price_behavior_cli",
        },
        {
            "surface": "options_raw_or_quotes",
            "gap": "quantconnect_research_dependency_to_verify",
            "required_action": "confirm tools/quantconnect option scripts can run without research tier or replace with IBKR/ORATS export feed",
        },
    ]

    summary = {
        "adapter_type": "stage41b_daily_data_freshness_gate",
        "artifact_type": "signalforge_stage41b_daily_data_freshness_gate",
        "contract": "stage41b_daily_data_freshness_gate",
        "asof_date": TODAY.isoformat(),
        "is_ready": len(missing_surfaces) == 0 and len(stale_surfaces) == 0,
        "readiness_state": "daily_data_current" if len(missing_surfaces) == 0 and len(stale_surfaces) == 0 else "daily_data_not_current",
        "surface_count": len(surface_reports),
        "missing_surface_count": len(missing_surfaces),
        "missing_surfaces": missing_surfaces,
        "stale_surface_count": len(stale_surfaces),
        "stale_surfaces": stale_surfaces,
        "surface_reports": surface_reports,
        "updater_gap_actions": updater_gap_actions,
        "paths": {
            "summary_path": "artifacts/stage41b_daily_data_freshness_gate/signalforge_stage41b_daily_data_freshness_gate_summary.json",
            "detail_path": "artifacts/stage41b_daily_data_freshness_gate/signalforge_stage41b_daily_data_freshness_gate_detail.json",
        },
    }

    detail = dict(summary)

    (OUT / "signalforge_stage41b_daily_data_freshness_gate_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage41b_daily_data_freshness_gate_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
