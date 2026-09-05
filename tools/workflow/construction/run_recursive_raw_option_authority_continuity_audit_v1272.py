
from __future__ import annotations

import argparse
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
from typing import Any

VERSION = "1.0.272"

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
    "04_recursive_raw_option_authority_continuity_audit_v1272"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

DATE_TOKEN_RE = re.compile(
    r"(?<!\d)(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)(?!\d)"
)

DATE_KEY_HINTS = (
    "date",
    "day",
    "quote_date",
    "trade_date",
    "as_of",
    "timestamp",
    "datetime",
    "quote_datetime",
)

SYMBOL_KEY_HINTS = (
    "symbol",
    "underlying",
    "underlier",
    "ticker",
    "root",
)

MAX_SAMPLE_PATHS = 30
MAX_SAMPLE_SCHEMA_PATHS = 60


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


def weekday_dates(start: date, end: date) -> list[str]:
    out = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def read_symbols(path: Path) -> list[str]:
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
            symbol = str(obj.get("symbol", "")).strip().upper()
            if symbol:
                symbols.add(symbol)

    return sorted(symbols)


def normalize_date_scalar(value: Any) -> str | None:
    if value in (None, ""):
        return None

    if isinstance(value, datetime):
        return value.date().isoformat()

    if isinstance(value, date):
        return value.isoformat()

    # Avoid interpreting ordinary numeric prices/greeks as epoch timestamps.
    if isinstance(value, (int, float)):
        return None

    s = str(value).strip()
    if not s:
        return None

    if len(s) >= 10:
        candidate = s[:10]
        try:
            return date.fromisoformat(candidate).isoformat()
        except Exception:
            pass

    m = re.match(r"^(20\d{2})([01]\d)([0-3]\d)(?:\D|$)", s)
    if m:
        try:
            return date(
                int(m.group(1)),
                int(m.group(2)),
                int(m.group(3)),
            ).isoformat()
        except Exception:
            pass

    return None


def date_tokens_from_text(text: str) -> set[str]:
    out = set()

    for match in DATE_TOKEN_RE.finditer(text):
        try:
            d = date(
                int(match.group(1)),
                int(match.group(2)),
                int(match.group(3)),
            )
        except Exception:
            continue
        out.add(d.isoformat())

    return out


def symbol_tokens_from_path(
    path: Path,
    expected_symbols: set[str],
) -> set[str]:
    out = set()
    raw = str(path).upper()

    # Fast tokenization around common separators first.
    tokens = re.split(r"[^A-Z0-9.\-]+", raw)
    for token in tokens:
        if token in expected_symbols:
            out.add(token)

    # Also inspect each path component as-is.
    for part in path.parts:
        up = part.upper()
        if up in expected_symbols:
            out.add(up)

    return out


def load_json(path: Path) -> Any:
    if path.suffix.lower() == ".gz":
        with gzip.open(
            path,
            "rt",
            encoding="utf-8-sig",
            errors="ignore",
        ) as fh:
            return json.load(fh)

    return json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
    )


def key_suggests_date(key: str) -> bool:
    k = key.lower()
    return any(hint in k for hint in DATE_KEY_HINTS)


def key_suggests_symbol(key: str) -> bool:
    k = key.lower()
    return any(hint in k for hint in SYMBOL_KEY_HINTS)


def walk_object(
    obj: Any,
    *,
    expected_symbols: set[str],
    start_day: str,
    end_day: str,
    inherited_dates: set[str],
    inherited_symbols: set[str],
    schema_path: str,
    pair_counts: dict[tuple[str, str], int],
    schema_counts: Counter,
    date_binding_counts: Counter,
    symbol_binding_counts: Counter,
    stats: dict[str, int],
) -> None:
    stats["nodes"] += 1

    if isinstance(obj, dict):
        stats["dict_nodes"] += 1

        local_dates = set(inherited_dates)
        local_symbols = set(inherited_symbols)

        # First pass: learn context from this mapping before descending.
        for raw_key, value in obj.items():
            key = str(raw_key)
            child_path = (
                f"{schema_path}.{key}"
                if schema_path
                else key
            )
            schema_counts[child_path] += 1

            if isinstance(value, (str, int, float)) or value is None:
                if key_suggests_date(key):
                    day = normalize_date_scalar(value)
                    if (
                        day is not None
                        and start_day <= day <= end_day
                    ):
                        local_dates.add(day)
                        date_binding_counts[child_path] += 1

                # Generic scalar date recognition only for string-like values,
                # to catch unexpected names without interpreting numeric prices.
                if isinstance(value, str):
                    day = normalize_date_scalar(value)
                    if (
                        day is not None
                        and start_day <= day <= end_day
                    ):
                        local_dates.add(day)
                        date_binding_counts[
                            child_path + " [generic]"
                        ] += 1

                if key_suggests_symbol(key):
                    symbol = str(value).strip().upper() if value is not None else ""
                    if symbol in expected_symbols:
                        local_symbols.add(symbol)
                        symbol_binding_counts[child_path] += 1

                if isinstance(value, str):
                    symbol = value.strip().upper()
                    if symbol in expected_symbols:
                        local_symbols.add(symbol)
                        symbol_binding_counts[
                            child_path + " [generic]"
                        ] += 1

            # Dict keys themselves can encode dates or symbols.
            key_day = normalize_date_scalar(key)
            if (
                key_day is not None
                and start_day <= key_day <= end_day
            ):
                local_dates.add(key_day)
                date_binding_counts[
                    child_path + " [key]"
                ] += 1

            key_symbol = key.strip().upper()
            if key_symbol in expected_symbols:
                local_symbols.add(key_symbol)
                symbol_binding_counts[
                    child_path + " [key]"
                ] += 1

        if local_dates and local_symbols:
            # Count this contextual node once per resolved pair. This is a
            # coverage audit; counts are evidence intensity, not canonical rows.
            for day in local_dates:
                for symbol in local_symbols:
                    pair_counts[(day, symbol)] += 1
                    stats["resolved_pair_nodes"] += 1

        for raw_key, value in obj.items():
            key = str(raw_key)
            child_path = (
                f"{schema_path}.{key}"
                if schema_path
                else key
            )

            child_dates = set(local_dates)
            child_symbols = set(local_symbols)

            # A child key can add more specific context.
            key_day = normalize_date_scalar(key)
            if (
                key_day is not None
                and start_day <= key_day <= end_day
            ):
                child_dates.add(key_day)

            key_symbol = key.strip().upper()
            if key_symbol in expected_symbols:
                child_symbols.add(key_symbol)

            walk_object(
                value,
                expected_symbols=expected_symbols,
                start_day=start_day,
                end_day=end_day,
                inherited_dates=child_dates,
                inherited_symbols=child_symbols,
                schema_path=child_path,
                pair_counts=pair_counts,
                schema_counts=schema_counts,
                date_binding_counts=date_binding_counts,
                symbol_binding_counts=symbol_binding_counts,
                stats=stats,
            )

    elif isinstance(obj, list):
        stats["list_nodes"] += 1

        for idx, value in enumerate(obj):
            child_path = (
                f"{schema_path}[]"
                if schema_path
                else "[]"
            )

            walk_object(
                value,
                expected_symbols=expected_symbols,
                start_day=start_day,
                end_day=end_day,
                inherited_dates=set(inherited_dates),
                inherited_symbols=set(inherited_symbols),
                schema_path=child_path,
                pair_counts=pair_counts,
                schema_counts=schema_counts,
                date_binding_counts=date_binding_counts,
                symbol_binding_counts=symbol_binding_counts,
                stats=stats,
            )

    else:
        stats["scalar_nodes"] += 1


def scan_chunk(
    files: list[str],
    expected_symbols_sorted: list[str],
    start_day: str,
    end_day: str,
) -> dict[str, Any]:
    expected_symbols = set(expected_symbols_sorted)

    aggregate_pairs: dict[tuple[str, str], int] = defaultdict(int)
    schema_counts = Counter()
    date_binding_counts = Counter()
    symbol_binding_counts = Counter()
    file_class_counts = Counter()
    errors = []
    sample_paths = []
    stats = Counter()

    started = time.perf_counter()

    for file_path in files:
        path = Path(file_path)
        stats["files_seen"] += 1
        stats["bytes_seen"] += path.stat().st_size

        path_dates = {
            day
            for day in date_tokens_from_text(str(path))
            if start_day <= day <= end_day
        }
        path_symbols = symbol_tokens_from_path(
            path,
            expected_symbols,
        )

        if path_dates:
            file_class_counts["path_date_bound"] += 1
        if path_symbols:
            file_class_counts["path_symbol_bound"] += 1

        try:
            obj = load_json(path)
        except Exception as exc:
            errors.append(
                {
                    "path": file_path,
                    "error": f"{type(exc).__name__}:{exc}",
                }
            )
            continue

        before_pairs = len(aggregate_pairs)

        local_stats = {
            "nodes": 0,
            "dict_nodes": 0,
            "list_nodes": 0,
            "scalar_nodes": 0,
            "resolved_pair_nodes": 0,
        }

        walk_object(
            obj,
            expected_symbols=expected_symbols,
            start_day=start_day,
            end_day=end_day,
            inherited_dates=set(path_dates),
            inherited_symbols=set(path_symbols),
            schema_path="$",
            pair_counts=aggregate_pairs,
            schema_counts=schema_counts,
            date_binding_counts=date_binding_counts,
            symbol_binding_counts=symbol_binding_counts,
            stats=local_stats,
        )

        stats.update(local_stats)

        if len(aggregate_pairs) > before_pairs:
            file_class_counts["contributed_pair"] += 1

        if len(sample_paths) < MAX_SAMPLE_PATHS:
            sample_paths.append(
                {
                    "path": file_path,
                    "size_bytes": path.stat().st_size,
                    "path_dates": sorted(path_dates),
                    "path_symbols": sorted(path_symbols),
                    "top_level_type": type(obj).__name__,
                    "top_level_keys": (
                        sorted(str(k) for k in obj.keys())[:40]
                        if isinstance(obj, dict)
                        else None
                    ),
                    "local_stats": local_stats,
                }
            )

    return {
        "pair_counts": {
            f"{day}|{symbol}": count
            for (day, symbol), count in aggregate_pairs.items()
        },
        "schema_counts": dict(schema_counts),
        "date_binding_counts": dict(date_binding_counts),
        "symbol_binding_counts": dict(symbol_binding_counts),
        "file_class_counts": dict(file_class_counts),
        "errors": errors,
        "sample_paths": sample_paths,
        "stats": dict(stats),
        "elapsed_seconds": time.perf_counter() - started,
    }


def chunked(seq: list[str], n: int) -> list[list[str]]:
    n = max(1, n)
    size = max(1, (len(seq) + n - 1) // n)
    return [
        seq[i:i + size]
        for i in range(0, len(seq), size)
    ]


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
    )

    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    authority = repo / AUTHORITY_REL
    current_chain = repo / CURRENT_CHAIN_REL

    if not authority.is_dir():
        raise RuntimeError(
            f"normalized authority root missing: {authority}"
        )

    if not current_chain.is_file():
        raise RuntimeError(
            f"accepted Aug27 chain missing: {current_chain}"
        )

    disk_start = disk_guard(repo)

    symbols = read_symbols(current_chain)

    if len(symbols) != 193:
        raise RuntimeError(
            f"accepted Aug27 chain symbol count not 193: {len(symbols)}"
        )

    dates = weekday_dates(
        START_DATE,
        END_DATE,
    )

    all_files = sorted(
        str(path)
        for path in authority.rglob("*")
        if (
            path.is_file()
            and (
                path.suffix.lower() == ".json"
                or (
                    path.suffix.lower() == ".gz"
                    and Path(path.stem).suffix.lower() == ".json"
                )
            )
        )
    )

    if not all_files:
        raise RuntimeError(
            "no JSON authority files found"
        )

    total_bytes = sum(
        Path(p).stat().st_size
        for p in all_files
    )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print(
        "--- recursive raw option authority continuity audit v1.0.272 ---"
    )
    print(f"repository root:              {repo}")
    print(f"normalized authority:         {authority}")
    print(f"accepted Aug27 chain:         {current_chain}")
    print(f"expected symbols:             {len(symbols)}")
    print(f"audit date range:             {START_DATE} -> {END_DATE}")
    print(f"weekday date count:           {len(dates)}")
    print(f"authority JSON files:         {len(all_files)}")
    print(f"authority bytes:              {total_bytes}")
    print(f"chunk workers:                {args.workers}")
    print("flat-row assumption:          NO")
    print("recursive nested walk:        YES")
    print("merge_symbol calls:           0")
    print("source mutation:              NO")
    print("index mutation:               NO")
    print()

    chunks = chunked(
        all_files,
        min(
            max(1, args.workers),
            len(all_files),
        ),
    )

    started = time.perf_counter()
    results = []

    if len(chunks) == 1:
        results.append(
            scan_chunk(
                chunks[0],
                symbols,
                START_DATE.isoformat(),
                END_DATE.isoformat(),
            )
        )
    else:
        with ProcessPoolExecutor(
            max_workers=len(chunks)
        ) as ex:
            futures = [
                ex.submit(
                    scan_chunk,
                    chunk,
                    symbols,
                    START_DATE.isoformat(),
                    END_DATE.isoformat(),
                )
                for chunk in chunks
            ]

            for idx, future in enumerate(
                as_completed(futures),
                start=1,
            ):
                rec = future.result()
                results.append(rec)

                print(
                    f"[chunk {idx}/{len(chunks)}] "
                    f"files={rec['stats'].get('files_seen', 0)} "
                    f"nodes={rec['stats'].get('nodes', 0)} "
                    f"pairs={len(rec['pair_counts'])} "
                    f"errors={len(rec['errors'])} "
                    f"elapsed={rec['elapsed_seconds']:.2f}s",
                    flush=True,
                )

    scan_seconds = time.perf_counter() - started

    pair_counts: dict[tuple[str, str], int] = defaultdict(int)
    schema_counts = Counter()
    date_binding_counts = Counter()
    symbol_binding_counts = Counter()
    file_class_counts = Counter()
    errors = []
    sample_paths = []
    stats = Counter()

    for rec in results:
        for key, count in rec["pair_counts"].items():
            day, symbol = key.split("|", 1)
            pair_counts[(day, symbol)] += int(count)

        schema_counts.update(rec["schema_counts"])
        date_binding_counts.update(rec["date_binding_counts"])
        symbol_binding_counts.update(rec["symbol_binding_counts"])
        file_class_counts.update(rec["file_class_counts"])
        errors.extend(rec["errors"])

        for sample in rec["sample_paths"]:
            if len(sample_paths) < MAX_SAMPLE_PATHS:
                sample_paths.append(sample)

        stats.update(rec["stats"])

    date_records = []

    expected_symbols = set(symbols)

    for day in dates:
        present = sorted(
            symbol
            for symbol in symbols
            if pair_counts.get((day, symbol), 0) > 0
        )
        missing = sorted(
            expected_symbols - set(present)
        )
        evidence_counts = [
            pair_counts[(day, symbol)]
            for symbol in present
        ]

        date_records.append(
            {
                "quote_date": day,
                "symbol_count": len(present),
                "present_symbols": present,
                "missing_symbol_count": len(missing),
                "missing_symbols": missing,
                "minimum_pair_evidence_count": (
                    min(evidence_counts)
                    if evidence_counts
                    else 0
                ),
                "median_pair_evidence_count": (
                    statistics.median(evidence_counts)
                    if evidence_counts
                    else 0
                ),
                "maximum_pair_evidence_count": (
                    max(evidence_counts)
                    if evidence_counts
                    else 0
                ),
                "is_full_193_symbol_date": len(present) == 193,
            }
        )

    full_dates = [
        rec
        for rec in date_records
        if rec["is_full_193_symbol_date"]
    ]

    any_dates = [
        rec
        for rec in date_records
        if rec["symbol_count"] > 0
    ]

    gap_dates = [
        rec
        for rec in date_records
        if not rec["is_full_193_symbol_date"]
    ]

    disk_end = disk_guard(repo)

    blockers = []

    if errors:
        blockers.append(
            f"authority_json_read_errors:{len(errors)}"
        )

    if not date_binding_counts:
        blockers.append(
            "no_nested_or_path_date_binding_found_in_requested_range"
        )

    if not symbol_binding_counts and not file_class_counts.get(
        "path_symbol_bound", 0
    ):
        blockers.append(
            "no_nested_or_path_symbol_binding_found"
        )

    if not any_dates:
        blockers.append(
            "no_date_symbol_pairs_resolved_in_requested_range"
        )

    if gap_dates:
        blockers.append(
            f"not_all_weekdays_have_193_symbols:{len(gap_dates)}"
        )

    if not blockers:
        ready = True
        decision = (
            "RECURSIVE_RAW_OPTION_AUTHORITY_CONTINUITY_THROUGH_2026_08_27_PROVEN"
        )
        conclusion = (
            "Recursive producer-authority inspection resolves all 193 accepted "
            "symbols on every weekday from 2026-07-16 through 2026-08-27. "
            "The prior 2026-07-15 endpoint is an index/materialization cutoff, "
            "not a physical raw-data cutoff."
        )
        next_gate = (
            "EXTEND_PHYSICAL_SURFACE_PANEL_AND_FORWARD_TARGET_CALENDAR_THROUGH_RAW_AUTHORITY"
        )
    else:
        ready = False
        decision = (
            "RECURSIVE_RAW_OPTION_AUTHORITY_BINDING_OR_CONTINUITY_HAS_REPORTED_GAPS"
        )
        conclusion = (
            "The recursive authority walk completed. Any remaining blocker now "
            "distinguishes schema/path binding from true date-symbol coverage; "
            "use the binding evidence rather than treating absent flat rows as "
            "missing raw data."
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_AUTHORITY_BINDING_OR_COVERAGE_GAPS"
        )

    top_schema = schema_counts.most_common(
        MAX_SAMPLE_SCHEMA_PATHS
    )
    top_date_bindings = date_binding_counts.most_common(
        MAX_SAMPLE_SCHEMA_PATHS
    )
    top_symbol_bindings = symbol_binding_counts.most_common(
        MAX_SAMPLE_SCHEMA_PATHS
    )

    summary = {
        "artifact_type": (
            "signalforge_recursive_raw_option_authority_continuity_audit_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "authority_root": str(authority),
        "accepted_aug27_chain": str(current_chain),
        "start_date": START_DATE.isoformat(),
        "end_date": END_DATE.isoformat(),
        "weekday_date_count": len(dates),
        "expected_symbol_count": len(symbols),
        "authority_json_file_count": len(all_files),
        "authority_bytes": total_bytes,
        "scan_seconds": scan_seconds,
        "stats": dict(stats),
        "file_class_counts": dict(file_class_counts),
        "top_schema_paths": top_schema,
        "top_date_bindings": top_date_bindings,
        "top_symbol_bindings": top_symbol_bindings,
        "coverage": {
            "dates_with_any_resolved_pairs": len(any_dates),
            "full_193_symbol_date_count": len(full_dates),
            "gap_date_count": len(gap_dates),
            "gap_dates": [
                rec["quote_date"]
                for rec in gap_dates
            ],
        },
        "error_count": len(errors),
        "merge_symbol_call_count": 0,
        "source_mutation": False,
        "historical_index_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "conclusion": conclusion,
        "next_gate": next_gate,
        "disk_start": disk_start,
        "disk_end": disk_end,
    }

    evidence = {
        **summary,
        "expected_symbols": symbols,
        "date_records": date_records,
        "errors": errors,
        "sample_authority_objects": sample_paths,
        "all_top_schema_paths": top_schema,
        "all_top_date_bindings": top_date_bindings,
        "all_top_symbol_bindings": top_symbol_bindings,
    }

    summary_path = (
        out_dir
        / "recursive_raw_option_authority_continuity_audit_summary_v1272.json"
    )
    evidence_path = (
        out_dir
        / "recursive_raw_option_authority_continuity_audit_evidence_v1272.json"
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
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"authority_json_file_count:    {len(all_files)}")
    print(f"scan_seconds:                 {scan_seconds:.3f}")
    print(f"recursive_nodes_seen:         {stats.get('nodes', 0)}")
    print(f"resolved_pair_nodes:          {stats.get('resolved_pair_nodes', 0)}")
    print(f"dates_with_any_pairs:         {len(any_dates)}")
    print(f"full_193_symbol_date_count:   {len(full_dates)}")
    print(f"gap_date_count:               {len(gap_dates)}")
    print(
        f"gap_dates:                    "
        f"{[rec['quote_date'] for rec in gap_dates]}"
    )
    print(f"error_count:                  {len(errors)}")
    print("merge_symbol_call_count:      0")
    print(f"top_date_bindings:            {top_date_bindings[:10]}")
    print(f"top_symbol_bindings:          {top_symbol_bindings[:10]}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"conclusion:                   {conclusion}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
