
from __future__ import annotations

import argparse
import csv
import gzip
import json
import os
import re
import shutil
import statistics
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.271"

START_DATE = date(2026, 7, 16)
END_DATE = date(2026, 8, 27)

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/"
    "thetadata_option_normalized_authority_v1576"
)

CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/"
    "04_single_pass_raw_option_authority_continuity_audit_v1271"
)

SUPPORTED_SUFFIXES = {
    ".jsonl",
    ".ndjson",
    ".json",
    ".csv",
    ".parquet",
    ".gz",
}

DATE_FIELDS = (
    "quote_date",
    "trade_date",
    "date",
    "day",
    "as_of_date",
    "decision_date",
    "quote_datetime",
    "datetime",
    "timestamp",
)

SYMBOL_FIELDS = (
    "symbol",
    "underlying_symbol",
    "underlying",
    "root",
    "ticker",
    "underlier",
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DATE_TOKEN_RE = re.compile(
    r"(?<!\d)(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)(?!\d)"
)


def read_jsonl_symbols(path: Path) -> list[str]:
    symbols = set()

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            obj = json.loads(s)
            if not isinstance(obj, dict):
                continue

            symbol = str(
                obj.get("symbol", "")
            ).strip().upper()

            if symbol:
                symbols.add(symbol)

    return sorted(symbols)


def weekday_dates(
    start: date,
    end: date,
) -> list[str]:
    out = []
    d = start

    while d <= end:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)

    return out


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


def normalize_day(value: Any) -> str | None:
    if value in (None, ""):
        return None

    if isinstance(value, datetime):
        return value.date().isoformat()

    if isinstance(value, date):
        return value.isoformat()

    s = str(value).strip()
    if not s:
        return None

    # ISO-like date at beginning.
    if len(s) >= 10:
        candidate = s[:10]
        try:
            return date.fromisoformat(candidate).isoformat()
        except Exception:
            pass

    # Compact YYYYMMDD.
    compact = re.match(r"^(20\d{6})", s)
    if compact:
        token = compact.group(1)
        try:
            return date(
                int(token[0:4]),
                int(token[4:6]),
                int(token[6:8]),
            ).isoformat()
        except Exception:
            pass

    return None


def get_row_day(row: dict[str, Any]) -> str | None:
    for field in DATE_FIELDS:
        if field in row:
            day = normalize_day(row.get(field))
            if day is not None:
                return day

    # A small number of normalized authorities preserve source values under
    # a nested raw/payload mapping. Inspect those without flattening all rows.
    for nested_name in ("raw", "payload", "source"):
        nested = row.get(nested_name)
        if isinstance(nested, dict):
            for field in DATE_FIELDS:
                if field in nested:
                    day = normalize_day(nested.get(field))
                    if day is not None:
                        return day

    return None


def normalize_symbol(value: Any) -> str | None:
    if value in (None, ""):
        return None

    s = str(value).strip().upper()
    return s or None


def get_row_symbol(
    row: dict[str, Any],
    expected_symbols: set[str],
) -> str | None:
    for field in SYMBOL_FIELDS:
        if field in row:
            symbol = normalize_symbol(row.get(field))
            if symbol in expected_symbols:
                return symbol

    for nested_name in ("raw", "payload", "source"):
        nested = row.get(nested_name)
        if isinstance(nested, dict):
            for field in SYMBOL_FIELDS:
                if field in nested:
                    symbol = normalize_symbol(
                        nested.get(field)
                    )
                    if symbol in expected_symbols:
                        return symbol

    return None


def path_date_tokens(path: Path) -> list[str]:
    out = []

    for match in DATE_TOKEN_RE.finditer(
        str(path)
    ):
        try:
            d = date(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
            )
        except Exception:
            continue

        out.append(d.isoformat())

    return sorted(set(out))


def should_scan_path(
    path: Path,
    start_day: str,
    end_day: str,
) -> tuple[bool, str]:
    tokens = path_date_tokens(path)

    if not tokens:
        return True, "no_path_date_token"

    # If every explicit path date token is outside the audit interval, this
    # partition cannot contribute. If at least one is inside, scan it.
    if any(
        start_day <= token <= end_day
        for token in tokens
    ):
        return True, "path_date_token_in_range"

    return False, "path_date_token_outside_range"


def discover_files(
    root: Path,
    start_day: str,
    end_day: str,
) -> dict[str, Any]:
    supported = []
    skipped_by_date = []
    unsupported = []

    for path in root.rglob("*"):
        if not path.is_file():
            continue

        suffix = path.suffix.lower()

        if suffix not in SUPPORTED_SUFFIXES:
            unsupported.append(path)
            continue

        # gzip files are supported only when their inner name is JSONL/NDJSON/CSV.
        if suffix == ".gz":
            inner = Path(path.stem).suffix.lower()
            if inner not in {".jsonl", ".ndjson", ".csv"}:
                unsupported.append(path)
                continue

        include, reason = should_scan_path(
            path,
            start_day,
            end_day,
        )

        if include:
            supported.append(
                {
                    "path": str(path),
                    "reason": reason,
                    "size_bytes": path.stat().st_size,
                }
            )
        else:
            skipped_by_date.append(
                {
                    "path": str(path),
                    "reason": reason,
                    "size_bytes": path.stat().st_size,
                }
            )

    return {
        "scan_files": supported,
        "skipped_by_path_date": skipped_by_date,
        "unsupported_files": [
            str(p) for p in unsupported
        ],
    }


def iter_jsonl(
    path: Path,
    gz: bool = False,
) -> Iterable[dict[str, Any]]:
    opener = gzip.open if gz else open
    mode = "rt"

    with opener(
        path,
        mode,
        encoding="utf-8-sig",
        errors="ignore",
    ) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue

            try:
                obj = json.loads(s)
            except Exception:
                continue

            if isinstance(obj, dict):
                yield obj


def iter_csv(
    path: Path,
    gz: bool = False,
) -> Iterable[dict[str, Any]]:
    opener = gzip.open if gz else open

    with opener(
        path,
        "rt",
        encoding="utf-8-sig",
        errors="ignore",
        newline="",
    ) as fh:
        reader = csv.DictReader(fh)

        for row in reader:
            if isinstance(row, dict):
                yield row


def iter_json_document(
    path: Path,
) -> Iterable[dict[str, Any]]:
    # Only for reasonably small conventional JSON documents. Large authority
    # files should be JSONL/NDJSON/CSV/Parquet.
    obj = json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
    )

    if isinstance(obj, list):
        for row in obj:
            if isinstance(row, dict):
                yield row
        return

    if isinstance(obj, dict):
        for key in (
            "rows",
            "data",
            "records",
            "contracts",
        ):
            value = obj.get(key)
            if isinstance(value, list):
                for row in value:
                    if isinstance(row, dict):
                        yield row
                return

        yield obj


def scan_parquet(
    path: Path,
    expected_symbols: set[str],
    start_day: str,
    end_day: str,
) -> dict[str, Any]:
    try:
        import pyarrow.parquet as pq
    except Exception as exc:
        return {
            "error": (
                "pyarrow_required_for_parquet:"
                f"{type(exc).__name__}:{exc}"
            )
        }

    pf = pq.ParquetFile(path)
    available = set(pf.schema.names)

    date_field = next(
        (f for f in DATE_FIELDS if f in available),
        None,
    )
    symbol_field = next(
        (f for f in SYMBOL_FIELDS if f in available),
        None,
    )

    if date_field is None or symbol_field is None:
        return {
            "error": (
                "parquet_missing_direct_date_or_symbol_field:"
                f"date={date_field},symbol={symbol_field}"
            )
        }

    counts: dict[tuple[str, str], int] = defaultdict(int)
    rows_seen = 0
    rows_in_range = 0
    rows_expected_symbol = 0
    null_or_unparsed_date = 0
    unknown_symbol_rows = 0

    for batch in pf.iter_batches(
        columns=[
            date_field,
            symbol_field,
        ],
        batch_size=65536,
    ):
        data = batch.to_pydict()
        dates = data[date_field]
        symbols = data[symbol_field]

        for raw_day, raw_symbol in zip(
            dates,
            symbols,
        ):
            rows_seen += 1

            day = normalize_day(raw_day)
            if day is None:
                null_or_unparsed_date += 1
                continue

            if not (
                start_day <= day <= end_day
            ):
                continue

            rows_in_range += 1

            symbol = normalize_symbol(
                raw_symbol
            )

            if symbol not in expected_symbols:
                unknown_symbol_rows += 1
                continue

            rows_expected_symbol += 1
            counts[(day, symbol)] += 1

    return {
        "counts": counts,
        "rows_seen": rows_seen,
        "rows_in_range": rows_in_range,
        "rows_expected_symbol": rows_expected_symbol,
        "null_or_unparsed_date": null_or_unparsed_date,
        "unknown_symbol_rows": unknown_symbol_rows,
        "detected_date_field": date_field,
        "detected_symbol_field": symbol_field,
        "error": None,
    }


def scan_file_worker(
    file_path: str,
    expected_symbols_sorted: list[str],
    start_day: str,
    end_day: str,
) -> dict[str, Any]:
    path = Path(file_path)
    expected_symbols = set(
        expected_symbols_sorted
    )

    started = time.perf_counter()

    counts: dict[tuple[str, str], int] = defaultdict(int)
    rows_seen = 0
    rows_in_range = 0
    rows_expected_symbol = 0
    null_or_unparsed_date = 0
    unknown_symbol_rows = 0
    detected_date_fields = Counter()
    detected_symbol_fields = Counter()

    try:
        suffix = path.suffix.lower()

        if suffix == ".parquet":
            rec = scan_parquet(
                path,
                expected_symbols,
                start_day,
                end_day,
            )

            if rec.get("error"):
                return {
                    "path": file_path,
                    "size_bytes": path.stat().st_size,
                    "elapsed_seconds": (
                        time.perf_counter() - started
                    ),
                    "error": rec["error"],
                }

            serial_counts = {
                f"{day}|{symbol}": count
                for (day, symbol), count
                in rec["counts"].items()
            }

            return {
                "path": file_path,
                "size_bytes": path.stat().st_size,
                "elapsed_seconds": (
                    time.perf_counter() - started
                ),
                "rows_seen": rec["rows_seen"],
                "rows_in_range": rec["rows_in_range"],
                "rows_expected_symbol": rec[
                    "rows_expected_symbol"
                ],
                "null_or_unparsed_date": rec[
                    "null_or_unparsed_date"
                ],
                "unknown_symbol_rows": rec[
                    "unknown_symbol_rows"
                ],
                "detected_date_fields": {
                    rec["detected_date_field"]: rec[
                        "rows_seen"
                    ]
                },
                "detected_symbol_fields": {
                    rec["detected_symbol_field"]: rec[
                        "rows_seen"
                    ]
                },
                "counts": serial_counts,
                "error": None,
            }

        gz = suffix == ".gz"
        inner_suffix = (
            Path(path.stem).suffix.lower()
            if gz
            else suffix
        )

        if inner_suffix in {
            ".jsonl",
            ".ndjson",
        }:
            iterator = iter_jsonl(
                path,
                gz=gz,
            )
        elif inner_suffix == ".csv":
            iterator = iter_csv(
                path,
                gz=gz,
            )
        elif inner_suffix == ".json":
            iterator = iter_json_document(
                path
            )
        else:
            return {
                "path": file_path,
                "size_bytes": path.stat().st_size,
                "elapsed_seconds": (
                    time.perf_counter() - started
                ),
                "error": (
                    f"unsupported_scan_suffix:{suffix}"
                ),
            }

        for row in iterator:
            rows_seen += 1

            day = None
            day_field = None

            for field in DATE_FIELDS:
                if field in row:
                    candidate = normalize_day(
                        row.get(field)
                    )
                    if candidate is not None:
                        day = candidate
                        day_field = field
                        break

            if day is None:
                for nested_name in (
                    "raw",
                    "payload",
                    "source",
                ):
                    nested = row.get(
                        nested_name
                    )
                    if not isinstance(
                        nested,
                        dict,
                    ):
                        continue

                    for field in DATE_FIELDS:
                        if field in nested:
                            candidate = normalize_day(
                                nested.get(field)
                            )
                            if candidate is not None:
                                day = candidate
                                day_field = (
                                    f"{nested_name}.{field}"
                                )
                                break

                    if day is not None:
                        break

            if day is None:
                null_or_unparsed_date += 1
                continue

            if day_field is not None:
                detected_date_fields[
                    day_field
                ] += 1

            if not (
                start_day <= day <= end_day
            ):
                continue

            rows_in_range += 1

            symbol = None
            symbol_field = None

            for field in SYMBOL_FIELDS:
                if field in row:
                    candidate = normalize_symbol(
                        row.get(field)
                    )
                    if candidate in expected_symbols:
                        symbol = candidate
                        symbol_field = field
                        break

            if symbol is None:
                for nested_name in (
                    "raw",
                    "payload",
                    "source",
                ):
                    nested = row.get(
                        nested_name
                    )
                    if not isinstance(
                        nested,
                        dict,
                    ):
                        continue

                    for field in SYMBOL_FIELDS:
                        if field in nested:
                            candidate = normalize_symbol(
                                nested.get(field)
                            )
                            if candidate in expected_symbols:
                                symbol = candidate
                                symbol_field = (
                                    f"{nested_name}.{field}"
                                )
                                break

                    if symbol is not None:
                        break

            if symbol is None:
                unknown_symbol_rows += 1
                continue

            if symbol_field is not None:
                detected_symbol_fields[
                    symbol_field
                ] += 1

            rows_expected_symbol += 1
            counts[(day, symbol)] += 1

        return {
            "path": file_path,
            "size_bytes": path.stat().st_size,
            "elapsed_seconds": (
                time.perf_counter() - started
            ),
            "rows_seen": rows_seen,
            "rows_in_range": rows_in_range,
            "rows_expected_symbol": (
                rows_expected_symbol
            ),
            "null_or_unparsed_date": (
                null_or_unparsed_date
            ),
            "unknown_symbol_rows": (
                unknown_symbol_rows
            ),
            "detected_date_fields": dict(
                detected_date_fields
            ),
            "detected_symbol_fields": dict(
                detected_symbol_fields
            ),
            "counts": {
                f"{day}|{symbol}": count
                for (day, symbol), count
                in counts.items()
            },
            "error": None,
        }

    except Exception as exc:
        return {
            "path": file_path,
            "size_bytes": (
                path.stat().st_size
                if path.exists()
                else None
            ),
            "elapsed_seconds": (
                time.perf_counter() - started
            ),
            "error": (
                f"{type(exc).__name__}:{exc}"
            ),
        }


def main() -> int:
    ap = argparse.ArgumentParser()

    ap.add_argument(
        "--repo",
        required=True,
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=4,
        help=(
            "File-level workers. Each physical authority file is opened "
            "at most once by this audit."
        ),
    )

    args = ap.parse_args()

    repo = Path(
        args.repo
    ).resolve()

    authority = (
        repo
        / AUTHORITY_REL
    )
    current_chain = (
        repo
        / CURRENT_CHAIN_REL
    )

    if not authority.is_dir():
        raise RuntimeError(
            f"normalized authority root missing: {authority}"
        )

    if not current_chain.is_file():
        raise RuntimeError(
            f"accepted Aug27 chain missing: {current_chain}"
        )

    disk_start = disk_guard(
        repo
    )

    symbols = read_jsonl_symbols(
        current_chain
    )

    if len(symbols) != 193:
        raise RuntimeError(
            "accepted Aug27 chain does not contain exactly "
            f"193 symbols: {len(symbols)}"
        )

    expected_symbols = set(
        symbols
    )
    dates = weekday_dates(
        START_DATE,
        END_DATE,
    )
    date_set = set(
        dates
    )

    out_dir = (
        repo
        / OUT_DIR_REL
    )
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        "--- single-pass raw option authority continuity audit v1.0.271 ---"
    )
    print(
        f"repository root:              {repo}"
    )
    print(
        f"normalized authority:         {authority}"
    )
    print(
        f"accepted Aug27 chain:         {current_chain}"
    )
    print(
        f"expected symbol universe:     {len(symbols)}"
    )
    print(
        f"audit range:                  {START_DATE} -> {END_DATE}"
    )
    print(
        f"weekday dates:                {len(dates)}"
    )
    print(
        f"file workers:                 {args.workers}"
    )
    print(
        "chain reconstruction:         NO"
    )
    print(
        "merge_symbol calls:           0"
    )
    print(
        "source mutation:              NO"
    )
    print(
        "index mutation:               NO"
    )
    print()

    discover_start = time.perf_counter()

    discovered = discover_files(
        authority,
        START_DATE.isoformat(),
        END_DATE.isoformat(),
    )

    scan_files = discovered[
        "scan_files"
    ]

    discover_seconds = (
        time.perf_counter()
        - discover_start
    )

    total_candidate_bytes = sum(
        int(rec["size_bytes"])
        for rec in scan_files
    )

    print(
        "--- authority file discovery ---"
    )
    print(
        f"files selected for one-pass scan: "
        f"{len(scan_files)}"
    )
    print(
        f"selected bytes:               "
        f"{total_candidate_bytes}"
    )
    print(
        f"files skipped by path date:   "
        f"{len(discovered['skipped_by_path_date'])}"
    )
    print(
        f"unsupported files:            "
        f"{len(discovered['unsupported_files'])}"
    )
    print(
        f"discovery seconds:            "
        f"{discover_seconds:.3f}"
    )
    print()

    if not scan_files:
        raise RuntimeError(
            "no supported normalized authority files selected for scan"
        )

    scan_start = time.perf_counter()

    file_results = []

    max_workers = max(
        1,
        min(
            args.workers,
            len(scan_files),
        ),
    )

    if max_workers == 1:
        for idx, file_rec in enumerate(
            scan_files,
            start=1,
        ):
            result = scan_file_worker(
                file_rec["path"],
                symbols,
                START_DATE.isoformat(),
                END_DATE.isoformat(),
            )
            file_results.append(result)

            print(
                f"[file {idx:04d}/{len(scan_files):04d}] "
                f"{Path(file_rec['path']).name} "
                f"rows_seen={result.get('rows_seen')} "
                f"rows_in_range={result.get('rows_in_range')} "
                f"error={result.get('error')}",
                flush=True,
            )
    else:
        with ProcessPoolExecutor(
            max_workers=max_workers
        ) as ex:
            future_map = {
                ex.submit(
                    scan_file_worker,
                    file_rec["path"],
                    symbols,
                    START_DATE.isoformat(),
                    END_DATE.isoformat(),
                ): file_rec
                for file_rec in scan_files
            }

            completed = 0

            for future in as_completed(
                future_map
            ):
                completed += 1
                result = future.result()
                file_results.append(
                    result
                )

                print(
                    f"[file {completed:04d}/{len(scan_files):04d}] "
                    f"{Path(result['path']).name} "
                    f"rows_seen={result.get('rows_seen')} "
                    f"rows_in_range={result.get('rows_in_range')} "
                    f"error={result.get('error')}",
                    flush=True,
                )

    scan_seconds = (
        time.perf_counter()
        - scan_start
    )

    file_errors = [
        rec
        for rec in file_results
        if rec.get("error")
    ]

    aggregate_counts: dict[
        tuple[str, str],
        int,
    ] = defaultdict(int)

    rows_seen = 0
    rows_in_range = 0
    rows_expected_symbol = 0
    unparsed_date_rows = 0
    unknown_symbol_rows = 0
    date_field_counts = Counter()
    symbol_field_counts = Counter()

    for rec in file_results:
        if rec.get("error"):
            continue

        rows_seen += int(
            rec.get(
                "rows_seen",
                0,
            )
        )
        rows_in_range += int(
            rec.get(
                "rows_in_range",
                0,
            )
        )
        rows_expected_symbol += int(
            rec.get(
                "rows_expected_symbol",
                0,
            )
        )
        unparsed_date_rows += int(
            rec.get(
                "null_or_unparsed_date",
                0,
            )
        )
        unknown_symbol_rows += int(
            rec.get(
                "unknown_symbol_rows",
                0,
            )
        )

        date_field_counts.update(
            rec.get(
                "detected_date_fields",
                {},
            )
        )
        symbol_field_counts.update(
            rec.get(
                "detected_symbol_fields",
                {},
            )
        )

        for key, count in rec.get(
            "counts",
            {},
        ).items():
            day, symbol = key.split(
                "|",
                1,
            )
            aggregate_counts[
                (
                    day,
                    symbol,
                )
            ] += int(
                count
            )

    date_records = []

    for day in dates:
        present = sorted(
            symbol
            for symbol in symbols
            if aggregate_counts.get(
                (
                    day,
                    symbol,
                ),
                0,
            )
            > 0
        )

        missing = sorted(
            expected_symbols
            - set(
                present
            )
        )

        symbol_row_counts = [
            aggregate_counts[
                (
                    day,
                    symbol,
                )
            ]
            for symbol in present
        ]

        total_rows = sum(
            symbol_row_counts
        )

        date_records.append(
            {
                "quote_date": day,
                "row_count": (
                    total_rows
                ),
                "symbol_count": len(
                    present
                ),
                "present_symbols": (
                    present
                ),
                "missing_symbol_count": len(
                    missing
                ),
                "missing_symbols": (
                    missing
                ),
                "minimum_rows_per_present_symbol": (
                    min(
                        symbol_row_counts
                    )
                    if symbol_row_counts
                    else 0
                ),
                "median_rows_per_present_symbol": (
                    statistics.median(
                        symbol_row_counts
                    )
                    if symbol_row_counts
                    else 0
                ),
                "maximum_rows_per_present_symbol": (
                    max(
                        symbol_row_counts
                    )
                    if symbol_row_counts
                    else 0
                ),
                "is_full_193_symbol_date": (
                    len(
                        present
                    )
                    == 193
                ),
            }
        )

    full_dates = [
        rec
        for rec in date_records
        if rec[
            "is_full_193_symbol_date"
        ]
    ]

    gap_dates = [
        rec
        for rec in date_records
        if not rec[
            "is_full_193_symbol_date"
        ]
    ]

    any_data_dates = [
        rec
        for rec in date_records
        if rec[
            "symbol_count"
        ]
        > 0
    ]

    row_counts = [
        rec[
            "row_count"
        ]
        for rec in any_data_dates
    ]

    disk_end = disk_guard(
        repo
    )

    blockers = []

    if file_errors:
        blockers.append(
            f"authority_file_scan_errors:{len(file_errors)}"
        )

    if not any_data_dates:
        blockers.append(
            "no_authority_rows_found_in_requested_range"
        )

    if gap_dates:
        blockers.append(
            f"not_all_weekdays_have_193_symbols:{len(gap_dates)}"
        )

    if not blockers:
        ready = True
        decision = (
            "SINGLE_PASS_RAW_OPTION_AUTHORITY_CONTINUITY_THROUGH_2026_08_27_PROVEN"
        )
        conclusion = (
            "The normalized physical option authority contains rows for all "
            "193 accepted symbols on every weekday from 2026-07-16 through "
            "2026-08-27. The earlier 2026-07-15 historical endpoint is an "
            "index/materialization cutoff rather than a raw-data cutoff."
        )
        next_gate = (
            "EXTEND_PHYSICAL_SURFACE_PANEL_AND_FORWARD_TARGET_CALENDAR_THROUGH_AVAILABLE_RAW_AUTHORITY"
        )
    else:
        ready = False
        decision = (
            "SINGLE_PASS_RAW_OPTION_AUTHORITY_CONTINUITY_HAS_REPORTED_GAPS"
        )
        conclusion = (
            "The single-pass physical-authority scan completed, but complete "
            "193-symbol weekday continuity was not proven. Reconcile only the "
            "reported file errors and/or date-symbol gaps."
        )
        next_gate = (
            "RECONCILE_ONLY_SINGLE_PASS_AUTHORITY_GAPS"
        )

    summary = {
        "artifact_type": (
            "signalforge_single_pass_raw_option_authority_continuity_audit_summary"
        ),
        "runtime_version": (
            VERSION
        ),
        "is_ready": (
            ready
        ),
        "decision": (
            decision
        ),
        "authority_root": str(
            authority
        ),
        "accepted_aug27_chain": str(
            current_chain
        ),
        "start_date": (
            START_DATE.isoformat()
        ),
        "end_date": (
            END_DATE.isoformat()
        ),
        "weekday_date_count": len(
            dates
        ),
        "expected_symbol_count": len(
            symbols
        ),
        "file_discovery": {
            "selected_file_count": len(
                scan_files
            ),
            "selected_bytes": (
                total_candidate_bytes
            ),
            "skipped_by_path_date_count": len(
                discovered[
                    "skipped_by_path_date"
                ]
            ),
            "unsupported_file_count": len(
                discovered[
                    "unsupported_files"
                ]
            ),
            "discovery_seconds": (
                discover_seconds
            ),
        },
        "scan": {
            "workers": (
                max_workers
            ),
            "scan_seconds": (
                scan_seconds
            ),
            "rows_seen": (
                rows_seen
            ),
            "rows_in_range": (
                rows_in_range
            ),
            "rows_matching_expected_symbols": (
                rows_expected_symbol
            ),
            "null_or_unparsed_date_rows": (
                unparsed_date_rows
            ),
            "unknown_symbol_rows_in_range": (
                unknown_symbol_rows
            ),
            "file_error_count": len(
                file_errors
            ),
            "detected_date_field_counts": dict(
                date_field_counts
            ),
            "detected_symbol_field_counts": dict(
                symbol_field_counts
            ),
        },
        "coverage": {
            "dates_with_any_data": len(
                any_data_dates
            ),
            "full_193_symbol_date_count": len(
                full_dates
            ),
            "gap_date_count": len(
                gap_dates
            ),
            "gap_dates": [
                rec[
                    "quote_date"
                ]
                for rec in gap_dates
            ],
            "minimum_rows_per_data_date": (
                min(
                    row_counts
                )
                if row_counts
                else 0
            ),
            "median_rows_per_data_date": (
                statistics.median(
                    row_counts
                )
                if row_counts
                else 0
            ),
            "maximum_rows_per_data_date": (
                max(
                    row_counts
                )
                if row_counts
                else 0
            ),
        },
        "chain_reconstruction_used": False,
        "merge_symbol_call_count": 0,
        "source_mutation": False,
        "historical_index_mutation": False,
        "blocker_count": len(
            blockers
        ),
        "blockers": (
            blockers
        ),
        "conclusion": (
            conclusion
        ),
        "next_gate": (
            next_gate
        ),
        "disk_start": (
            disk_start
        ),
        "disk_end": (
            disk_end
        ),
    }

    evidence = {
        **summary,
        "expected_symbols": (
            symbols
        ),
        "date_records": (
            date_records
        ),
        "file_results": (
            file_results
        ),
        "skipped_by_path_date": (
            discovered[
                "skipped_by_path_date"
            ]
        ),
        "unsupported_files": (
            discovered[
                "unsupported_files"
            ]
        ),
    }

    summary_path = (
        out_dir
        / "single_pass_raw_option_authority_continuity_audit_summary_v1271.json"
    )
    evidence_path = (
        out_dir
        / "single_pass_raw_option_authority_continuity_audit_evidence_v1271.json"
    )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    evidence_path.write_text(
        json.dumps(
            evidence,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    print()
    print(
        "--- compact result ---"
    )
    print(
        f"is_ready:                     {ready}"
    )
    print(
        f"decision:                     {decision}"
    )
    print(
        f"selected_file_count:          {len(scan_files)}"
    )
    print(
        f"selected_bytes:               {total_candidate_bytes}"
    )
    print(
        f"scan_seconds:                 {scan_seconds:.3f}"
    )
    print(
        f"rows_seen:                    {rows_seen}"
    )
    print(
        f"rows_in_range:                {rows_in_range}"
    )
    print(
        f"rows_matching_193_symbols:    {rows_expected_symbol}"
    )
    print(
        f"dates_with_any_data:          {len(any_data_dates)}"
    )
    print(
        f"full_193_symbol_date_count:   {len(full_dates)}"
    )
    print(
        f"gap_date_count:               {len(gap_dates)}"
    )
    print(
        f"gap_dates:                    "
        f"{[rec['quote_date'] for rec in gap_dates]}"
    )
    print(
        f"file_error_count:             {len(file_errors)}"
    )
    print(
        f"merge_symbol_call_count:      0"
    )
    print(
        f"conclusion:                   {conclusion}"
    )
    print(
        f"next_gate:                    {next_gate}"
    )
    print(
        f"evidence:                     {evidence_path}"
    )
    print(
        f"summary:                      {summary_path}"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
