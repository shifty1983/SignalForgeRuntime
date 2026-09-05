
from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
import json
import shutil
import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

VERSION = "1.0.270a"

START_DATE = date(2026, 7, 16)
END_DATE = date(2026, 8, 27)

CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
PRODUCER_REL = Path(
    "tools/workflow/construction/"
    "run_exact_current_option_chain_materialization_v1120.py"
)
OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_raw_option_chain_continuity_reconciliation_v1270a"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_symbols(path: Path) -> list[str]:
    symbols = set()
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue
            symbol = str(obj.get("symbol", "")).strip().upper()
            if symbol:
                symbols.add(symbol)
    return sorted(symbols)


def weekday_dates(start: date, end: date) -> list[str]:
    out = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def load_producer(path: Path) -> Any:
    name = "_signalforge_v1120_exact_loader_v1270a"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"unable to import accepted producer: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)

    if not callable(getattr(module, "merge_symbol", None)):
        raise RuntimeError("accepted v1.0.120 producer has no merge_symbol")
    if not hasattr(module, "DAY"):
        raise RuntimeError("accepted v1.0.120 producer has no DAY binding")
    return module


def disk_guard(repo: Path) -> dict[str, Any]:
    free = shutil.disk_usage(repo).free / (1024 ** 3)
    post = free - DISK_RESERVE_GIB
    rec = {
        "disk_free_gib": round(free, 3),
        "reserve_gib": DISK_RESERVE_GIB,
        "post_reserve_free_gib": round(post, 3),
        "hard_floor_gib": DISK_FLOOR_GIB,
    }
    if post < DISK_FLOOR_GIB:
        raise RuntimeError(
            f"disk safety floor failed: {post:.3f} GiB after reserve"
        )
    return rec


def row_date(row: dict[str, Any]) -> str | None:
    for key in ("quote_date", "trade_date", "date", "day", "decision_date"):
        value = row.get(key)
        if value not in (None, ""):
            return str(value)[:10]
    return None


def inspect_symbol(
    producer: Any,
    repo_text: str,
    symbol: str,
    target_day: str,
) -> dict[str, Any]:
    try:
        rows = producer.merge_symbol(repo_text, symbol)
        if rows is None:
            rows = []

        date_mismatch_rows = 0
        parsed_dates = set()

        for row in rows:
            if not isinstance(row, dict):
                continue
            day = row_date(row)
            if day is not None:
                parsed_dates.add(day)
                if day != target_day:
                    date_mismatch_rows += 1

        return {
            "symbol": symbol,
            "row_count": len(rows),
            "parsed_dates": sorted(parsed_dates),
            "date_mismatch_rows": date_mismatch_rows,
            "error": None,
        }

    except Exception as exc:
        return {
            "symbol": symbol,
            "row_count": 0,
            "parsed_dates": [],
            "date_mismatch_rows": 0,
            "error": f"{type(exc).__name__}: {exc}",
        }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    current_chain = repo / CURRENT_CHAIN_REL
    producer_path = repo / PRODUCER_REL

    for label, path in {
        "accepted Aug27 chain": current_chain,
        "accepted v1.0.120 producer": producer_path,
    }.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    disk_start = disk_guard(repo)

    symbols = read_symbols(current_chain)
    if len(symbols) != 193:
        raise RuntimeError(
            f"accepted Aug27 chain symbol count is not 193: {len(symbols)}"
        )

    dates = weekday_dates(START_DATE, END_DATE)
    producer = load_producer(producer_path)
    repo_text = str(repo)

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    print("--- raw option-chain continuity reconciliation v1.0.270a ---")
    print(f"repository root:              {repo}")
    print(f"accepted producer:            {producer_path}")
    print(f"accepted Aug27 chain:         {current_chain}")
    print(f"reference symbol universe:    {len(symbols)}")
    print(f"requested raw date range:     {START_DATE} -> {END_DATE}")
    print(f"weekday date count:           {len(dates)}")
    print(f"workers:                      {args.workers}")
    print("source mutation:              NO")
    print("historical index mutation:    NO")
    print()

    date_records = []
    all_start = time.perf_counter()

    for idx, target_day in enumerate(dates, start=1):
        producer.DAY = target_day
        t0 = time.perf_counter()

        if args.workers <= 1:
            symbol_records = [
                inspect_symbol(producer, repo_text, symbol, target_day)
                for symbol in symbols
            ]
        else:
            with concurrent.futures.ThreadPoolExecutor(
                max_workers=args.workers
            ) as ex:
                symbol_records = list(
                    ex.map(
                        lambda sym: inspect_symbol(
                            producer, repo_text, sym, target_day
                        ),
                        symbols,
                    )
                )

        elapsed = time.perf_counter() - t0

        loaded = [r for r in symbol_records if r["row_count"] > 0]
        missing = [
            r["symbol"]
            for r in symbol_records
            if r["row_count"] <= 0 and r["error"] is None
        ]
        errors = [r for r in symbol_records if r["error"] is not None]

        total_rows = sum(int(r["row_count"]) for r in symbol_records)
        mismatch_rows = sum(
            int(r["date_mismatch_rows"]) for r in symbol_records
        )
        counts = [int(r["row_count"]) for r in loaded]

        rec = {
            "quote_date": target_day,
            "row_count": total_rows,
            "symbol_count": len(loaded),
            "missing_symbol_count": len(missing),
            "missing_symbols": missing,
            "error_symbol_count": len(errors),
            "errors": errors,
            "date_mismatch_row_count": mismatch_rows,
            "minimum_contract_rows_per_present_symbol": (
                min(counts) if counts else 0
            ),
            "median_contract_rows_per_present_symbol": (
                statistics.median(counts) if counts else 0
            ),
            "maximum_contract_rows_per_present_symbol": (
                max(counts) if counts else 0
            ),
            "is_full_193_symbol_date": (
                len(loaded) == 193
                and not errors
                and mismatch_rows == 0
            ),
            "elapsed_seconds": elapsed,
        }
        date_records.append(rec)

        print(
            f"[{idx:02d}/{len(dates)}] {target_day} "
            f"rows={total_rows} "
            f"symbols={len(loaded)}/193 "
            f"missing={len(missing)} "
            f"errors={len(errors)} "
            f"date_mismatch_rows={mismatch_rows} "
            f"elapsed={elapsed:.2f}s",
            flush=True,
        )

    full_dates = [r for r in date_records if r["is_full_193_symbol_date"]]
    gap_dates = [r for r in date_records if not r["is_full_193_symbol_date"]]
    all_rows = [r["row_count"] for r in date_records]

    disk_end = disk_guard(repo)

    if not gap_dates:
        ready = True
        decision = (
            "RAW_OPTION_CHAIN_CONTINUITY_2026_07_16_THROUGH_2026_08_27_PROVEN"
        )
        conclusion = (
            "The normalized raw option authority contains complete "
            "193-symbol chains for every weekday from 2026-07-16 through "
            "2026-08-27. The prior 2026-07-15 endpoint was therefore an "
            "index/materialization boundary, not a raw-data cutoff."
        )
        next_gate = (
            "EXTEND_PHYSICAL_SURFACE_PANEL_AND_FORWARD_TARGET_CALENDAR_FROM_RAW_AUTHORITY"
        )
    else:
        ready = False
        decision = (
            "RAW_OPTION_CHAIN_CONTINUITY_2026_07_16_THROUGH_2026_08_27_HAS_GAPS"
        )
        conclusion = (
            "Later raw option data exists, but complete 193-symbol continuity "
            "was not proven for every weekday. Use the reported dates/symbols "
            "to distinguish genuine source gaps from loader/index gaps."
        )
        next_gate = "RECONCILE_ONLY_REPORTED_RAW_CHAIN_GAP_DATES"

    summary = {
        "artifact_type": (
            "signalforge_raw_option_chain_continuity_reconciliation_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "start_date": START_DATE.isoformat(),
        "end_date": END_DATE.isoformat(),
        "weekday_date_count": len(dates),
        "full_193_symbol_date_count": len(full_dates),
        "gap_date_count": len(gap_dates),
        "gap_dates": [r["quote_date"] for r in gap_dates],
        "reference_symbol_count": len(symbols),
        "minimum_rows_per_date": min(all_rows) if all_rows else 0,
        "median_rows_per_date": (
            statistics.median(all_rows) if all_rows else 0
        ),
        "maximum_rows_per_date": max(all_rows) if all_rows else 0,
        "total_elapsed_seconds": time.perf_counter() - all_start,
        "accepted_current_aug27_chain_path": str(current_chain),
        "accepted_loader_path": str(producer_path),
        "source_mutation": False,
        "historical_index_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
        "disk_start": disk_start,
        "disk_end": disk_end,
    }

    evidence = {
        **summary,
        "date_records": date_records,
        "reference_symbols": symbols,
    }

    summary_path = (
        out_dir
        / "raw_option_chain_continuity_reconciliation_summary_v1270a.json"
    )
    evidence_path = (
        out_dir
        / "raw_option_chain_continuity_reconciliation_evidence_v1270a.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"weekday_date_count:           {len(dates)}")
    print(f"full_193_symbol_date_count:   {len(full_dates)}")
    print(f"gap_date_count:               {len(gap_dates)}")
    print(
        f"gap_dates:                    "
        f"{[r['quote_date'] for r in gap_dates]}"
    )
    print(
        f"minimum_rows_per_date:        "
        f"{summary['minimum_rows_per_date']}"
    )
    print(
        f"median_rows_per_date:         "
        f"{summary['median_rows_per_date']}"
    )
    print(
        f"maximum_rows_per_date:        "
        f"{summary['maximum_rows_per_date']}"
    )
    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
