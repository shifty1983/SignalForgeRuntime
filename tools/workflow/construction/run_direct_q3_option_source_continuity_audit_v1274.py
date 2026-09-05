from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import statistics
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.0.274"
START_DATE = date(2026, 7, 16)
END_DATE = date(2026, 8, 27)

AUTHORITY_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/"
    "source_normalized/options_data/thetadata_option_normalized_authority_v1576"
)
CURRENT_CHAIN_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
OUT_DIR_REL = Path(
    "artifacts/current_run/04_direct_q3_option_source_continuity_audit_v1274"
)
DATASETS = ("at_time_quote", "greeks_eod", "open_interest")
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0
SYMBOL_RE = re.compile(r"(?:^|[\\/])symbol=([^\\/]+)(?:[\\/]|$)", re.I)
DATE_HINTS = ("quote_date", "trade_date", "date", "day", "as_of", "timestamp", "datetime")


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
        raise RuntimeError(f"disk safety floor failed: {post:.3f} GiB after reserve")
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
    with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            if isinstance(obj, dict):
                sym = str(obj.get("symbol", "")).strip().upper()
                if sym:
                    symbols.add(sym)
    return sorted(symbols)


def normalize_day(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        iv = int(value)
        if 20000101 <= iv <= 20991231:
            s = str(iv)
            try:
                return date(int(s[:4]), int(s[4:6]), int(s[6:8])).isoformat()
            except Exception:
                return None
        return None
    s = str(value).strip()
    if len(s) >= 10:
        try:
            return date.fromisoformat(s[:10]).isoformat()
        except Exception:
            pass
    m = re.match(r"^(20\d{2})([01]\d)([0-3]\d)(?:\D|$)", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass
    return None


def open_zst_text(path: Path):
    try:
        import zstandard as zstd
    except ImportError as exc:
        raise RuntimeError(
            "Python package 'zstandard' is required by this direct physical-source audit"
        ) from exc
    raw = path.open("rb")
    reader = zstd.ZstdDecompressor().stream_reader(raw)
    text = io.TextIOWrapper(reader, encoding="utf-8-sig", errors="ignore")

    class Ctx:
        def __enter__(self):
            return text
        def __exit__(self, exc_type, exc, tb):
            try:
                text.close()
            finally:
                try:
                    reader.close()
                finally:
                    raw.close()
    return Ctx()


def scalar_paths(obj: Any, prefix: tuple[str, ...] = ()) -> Iterable[tuple[tuple[str, ...], Any]]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from scalar_paths(v, prefix + (str(k),))
    elif isinstance(obj, list):
        for v in obj:
            yield from scalar_paths(v, prefix + ("[]",))
    else:
        yield prefix, obj


def get_path(obj: Any, path: tuple[str, ...]) -> Any:
    cur = obj
    for part in path:
        if part == "[]" or not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def path_score(path: tuple[str, ...]) -> int:
    text = ".".join(path).lower()
    score = -len(path)
    for i, hint in enumerate(DATE_HINTS):
        if hint in text:
            score += 100 - i
    return score


def discover_date_path(path: Path) -> dict[str, Any]:
    candidates = Counter()
    samples = []
    parsed = 0
    with open_zst_text(path) as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            parsed += 1
            found = []
            for p, value in scalar_paths(obj):
                day = normalize_day(value)
                if day and "2026-07-01" <= day <= "2026-09-30":
                    candidates[p] += 1
                    found.append({"path": list(p), "day": day})
            if len(samples) < 10:
                samples.append({
                    "top_level_keys": sorted(str(k) for k in obj.keys())[:80],
                    "date_candidates": found[:30],
                })
            if parsed >= 100:
                break
    if not candidates:
        return {
            "is_ready": False,
            "sample_file": str(path),
            "parsed_sample_lines": parsed,
            "selected_path": None,
            "candidate_counts": {},
            "samples": samples,
            "blocker": "no_q3_2026_date_scalar_found",
        }
    ranked = sorted(candidates.items(), key=lambda x: (path_score(x[0]), x[1]), reverse=True)
    selected = ranked[0][0]
    return {
        "is_ready": True,
        "sample_file": str(path),
        "parsed_sample_lines": parsed,
        "selected_path": list(selected),
        "candidate_counts": {".".join(p): n for p, n in ranked[:30]},
        "samples": samples,
        "blocker": None,
    }


def symbol_from_path(path: Path) -> str | None:
    m = SYMBOL_RE.search(str(path))
    return m.group(1).strip().upper() if m else None


def scan_file(path_text: str, dataset: str, selected_path: list[str], requested_dates: list[str]) -> dict[str, Any]:
    path = Path(path_text)
    symbol = symbol_from_path(path)
    wanted = set(requested_dates)
    selected = tuple(selected_path)
    started = time.perf_counter()
    counts = Counter()
    total_lines = parsed_lines = bad_json = missing_date = bad_date = 0
    try:
        with open_zst_text(path) as fh:
            for line in fh:
                total_lines += 1
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except Exception:
                    bad_json += 1
                    continue
                if not isinstance(obj, dict):
                    continue
                parsed_lines += 1
                raw_day = get_path(obj, selected)
                if raw_day is None:
                    missing_date += 1
                    continue
                day = normalize_day(raw_day)
                if day is None:
                    bad_date += 1
                    continue
                if day in wanted:
                    counts[day] += 1
        return {
            "dataset": dataset,
            "symbol": symbol,
            "path": str(path),
            "size_bytes": path.stat().st_size,
            "elapsed_seconds": time.perf_counter() - started,
            "total_lines": total_lines,
            "parsed_lines": parsed_lines,
            "bad_json_lines": bad_json,
            "missing_date_path_rows": missing_date,
            "bad_date_rows": bad_date,
            "in_range_rows": sum(counts.values()),
            "date_counts": dict(counts),
            "error": None,
        }
    except Exception as exc:
        return {
            "dataset": dataset,
            "symbol": symbol,
            "path": str(path),
            "size_bytes": path.stat().st_size if path.exists() else None,
            "elapsed_seconds": time.perf_counter() - started,
            "total_lines": total_lines,
            "parsed_lines": parsed_lines,
            "bad_json_lines": bad_json,
            "missing_date_path_rows": missing_date,
            "bad_date_rows": bad_date,
            "in_range_rows": sum(counts.values()),
            "date_counts": dict(counts),
            "error": f"{type(exc).__name__}:{exc}",
        }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    authority = repo / AUTHORITY_REL
    current_chain = repo / CURRENT_CHAIN_REL
    if not authority.is_dir():
        raise RuntimeError(f"physical authority root missing: {authority}")
    if not current_chain.is_file():
        raise RuntimeError(f"accepted Aug27 chain missing: {current_chain}")

    disk_start = disk_guard(repo)
    symbols = read_symbols(current_chain)
    if len(symbols) != 193:
        raise RuntimeError(f"accepted Aug27 universe not 193 symbols: {len(symbols)}")
    requested_dates = weekday_dates(START_DATE, END_DATE)
    expected = set(symbols)

    files_by_dataset = {}
    for dataset in DATASETS:
        root = authority / "normalized" / dataset
        files_by_dataset[dataset] = sorted(root.glob("symbol=*/year=2026/q=3.ndjson.zst"))

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    print("--- direct Q3 physical option source continuity audit v1.0.274 ---")
    print(f"repository root:              {repo}")
    print(f"physical authority root:      {authority}")
    print(f"accepted Aug27 chain:         {current_chain}")
    print(f"accepted symbols:             {len(symbols)}")
    print(f"audit range:                  {START_DATE} -> {END_DATE}")
    print(f"weekday dates:                {len(requested_dates)}")
    print(f"workers:                      {args.workers}")
    print("manifest scan:                NO")
    print("merge_symbol calls:           0")
    print("source mutation:              NO")
    print()

    missing_files = {}
    for dataset in DATASETS:
        files = files_by_dataset[dataset]
        present = {symbol_from_path(p) for p in files}
        missing = sorted(expected - {s for s in present if s})
        missing_files[dataset] = missing
        print(
            f"{dataset}: files={len(files)} symbols={len(present - {None})}/193 "
            f"missing_symbol_files={len(missing)} bytes={sum(p.stat().st_size for p in files)}"
        )

    print()
    print("--- date schema binding ---")
    schema = {}
    schema_blockers = []
    for dataset in DATASETS:
        files = files_by_dataset[dataset]
        if not files:
            schema_blockers.append(f"{dataset}:no_q3_files")
            continue
        sample = None
        for preferred in ("SPY", "QQQ"):
            candidate = authority / "normalized" / dataset / f"symbol={preferred}" / "year=2026" / "q=3.ndjson.zst"
            if candidate.is_file():
                sample = candidate
                break
        if sample is None:
            sample = files[0]
        binding = discover_date_path(sample)
        schema[dataset] = binding
        print(
            f"{dataset}: ready={binding['is_ready']} "
            f"selected_date_path={binding['selected_path']} blocker={binding['blocker']}"
        )
        if not binding["is_ready"]:
            schema_blockers.append(f"{dataset}:{binding['blocker']}")

    if schema_blockers:
        evidence_path = out_dir / "direct_q3_option_source_continuity_audit_evidence_v1274.json"
        evidence_path.write_text(
            json.dumps({
                "artifact_type": "signalforge_direct_q3_option_source_continuity_audit_evidence",
                "runtime_version": VERSION,
                "is_ready": False,
                "decision": "DIRECT_Q3_PHYSICAL_OPTION_DATE_SCHEMA_BINDING_BLOCKED",
                "schema_bindings": schema,
                "blockers": schema_blockers,
                "next_gate": "RECONCILE_ONLY_REPORTED_Q3_DATE_SCHEMA_BINDING",
            }, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        raise RuntimeError(f"date schema binding blocked: {schema_blockers}")

    print()
    print("--- one-pass Q3 physical source scan ---")
    tasks = []
    for dataset in DATASETS:
        selected = schema[dataset]["selected_path"]
        for path in files_by_dataset[dataset]:
            tasks.append((str(path), dataset, selected, requested_dates))

    started = time.perf_counter()
    results = []
    workers = max(1, min(args.workers, len(tasks)))
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futures = {
            ex.submit(scan_file, path_text, dataset, selected, dates): (dataset, path_text)
            for path_text, dataset, selected, dates in tasks
        }
        for i, fut in enumerate(as_completed(futures), start=1):
            rec = fut.result()
            results.append(rec)
            if i % 25 == 0 or rec["error"] or i == len(tasks):
                print(
                    f"[{i:03d}/{len(tasks)}] dataset={rec['dataset']} symbol={rec['symbol']} "
                    f"in_range_rows={rec['in_range_rows']} error={rec['error']}",
                    flush=True,
                )
    scan_seconds = time.perf_counter() - started

    errors = [r for r in results if r["error"]]
    counts = {d: defaultdict(int) for d in DATASETS}
    dataset_stats = {}
    for dataset in DATASETS:
        rr = [r for r in results if r["dataset"] == dataset]
        for rec in rr:
            sym = rec["symbol"]
            if not sym:
                continue
            for day, n in rec["date_counts"].items():
                counts[dataset][(day, sym)] += int(n)
        dataset_stats[dataset] = {
            "file_count": len(rr),
            "compressed_bytes": sum(int(r["size_bytes"] or 0) for r in rr),
            "total_lines": sum(int(r["total_lines"]) for r in rr),
            "parsed_lines": sum(int(r["parsed_lines"]) for r in rr),
            "in_range_rows": sum(int(r["in_range_rows"]) for r in rr),
            "bad_json_lines": sum(int(r["bad_json_lines"]) for r in rr),
            "missing_date_path_rows": sum(int(r["missing_date_path_rows"]) for r in rr),
            "bad_date_rows": sum(int(r["bad_date_rows"]) for r in rr),
            "file_error_count": sum(1 for r in rr if r["error"]),
        }

    date_records = []
    for day in requested_dates:
        ds = {}
        for dataset in DATASETS:
            present = sorted(sym for sym in symbols if counts[dataset].get((day, sym), 0) > 0)
            missing = sorted(expected - set(present))
            vals = [counts[dataset][(day, sym)] for sym in present]
            ds[dataset] = {
                "symbol_count": len(present),
                "missing_symbol_count": len(missing),
                "missing_symbols": missing,
                "row_count": sum(vals),
                "minimum_rows_per_present_symbol": min(vals) if vals else 0,
                "median_rows_per_present_symbol": statistics.median(vals) if vals else 0,
                "maximum_rows_per_present_symbol": max(vals) if vals else 0,
            }
        core = sorted(
            sym for sym in symbols
            if counts["at_time_quote"].get((day, sym), 0) > 0
            and counts["greeks_eod"].get((day, sym), 0) > 0
        )
        all3 = sorted(
            sym for sym in core if counts["open_interest"].get((day, sym), 0) > 0
        )
        date_records.append({
            "quote_date": day,
            "datasets": ds,
            "core_quote_plus_greeks_symbol_count": len(core),
            "core_quote_plus_greeks_missing_symbols": sorted(expected - set(core)),
            "all_three_symbol_count": len(all3),
            "all_three_missing_symbols": sorted(expected - set(all3)),
            "core_193_ready": len(core) == 193,
            "all_three_193_ready": len(all3) == 193,
        })

    core_full = [r for r in date_records if r["core_193_ready"]]
    core_gaps = [r for r in date_records if not r["core_193_ready"]]
    all3_full = [r for r in date_records if r["all_three_193_ready"]]
    all3_gaps = [r for r in date_records if not r["all_three_193_ready"]]
    aug27 = next(r for r in date_records if r["quote_date"] == "2026-08-27")

    blockers = []
    if missing_files["at_time_quote"]:
        blockers.append(f"at_time_quote_missing_q3_symbol_files:{len(missing_files['at_time_quote'])}")
    if missing_files["greeks_eod"]:
        blockers.append(f"greeks_eod_missing_q3_symbol_files:{len(missing_files['greeks_eod'])}")
    if errors:
        blockers.append(f"physical_q3_file_scan_errors:{len(errors)}")
    if core_gaps:
        blockers.append(f"quote_plus_greeks_not_193_on_all_requested_dates:{len(core_gaps)}")

    ready = not blockers
    if ready:
        decision = "DIRECT_Q3_RAW_OPTION_CORE_CHAIN_CONTINUITY_THROUGH_2026_08_27_PROVEN"
        conclusion = (
            "The direct Q3 physical sources contain both at-time quotes and EOD Greeks for all "
            "193 accepted symbols on every weekday from 2026-07-16 through 2026-08-27. The prior "
            "2026-07-15 historical-surface endpoint is an index/materialization cutoff, not a raw "
            "option-chain cutoff. Open-interest continuity is reported separately."
        )
        next_gate = "EXTEND_PHYSICAL_SURFACE_PANEL_AND_FORWARD_TARGETS_USING_DIRECT_Q3_RAW_AUTHORITY"
    else:
        decision = "DIRECT_Q3_RAW_OPTION_CORE_CHAIN_CONTINUITY_HAS_REPORTED_GAPS"
        conclusion = (
            "The direct physical Q3 scan completed. Any remaining blocker is now a real physical "
            "file/date/symbol coverage finding rather than a manifest or schema assumption."
        )
        next_gate = "RECONCILE_ONLY_REPORTED_DIRECT_Q3_CORE_CHAIN_GAPS"

    disk_end = disk_guard(repo)
    summary = {
        "artifact_type": "signalforge_direct_q3_option_source_continuity_audit_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "start_date": START_DATE.isoformat(),
        "end_date": END_DATE.isoformat(),
        "weekday_date_count": len(requested_dates),
        "expected_symbol_count": len(symbols),
        "physical_q3_file_counts": {d: len(files_by_dataset[d]) for d in DATASETS},
        "missing_physical_symbol_files": missing_files,
        "schema_bindings": {
            d: {
                "selected_path": schema[d]["selected_path"],
                "candidate_counts": schema[d]["candidate_counts"],
            }
            for d in DATASETS
        },
        "dataset_scan_stats": dataset_stats,
        "coverage": {
            "core_quote_plus_greeks_full_193_date_count": len(core_full),
            "core_quote_plus_greeks_gap_date_count": len(core_gaps),
            "core_quote_plus_greeks_gap_dates": [r["quote_date"] for r in core_gaps],
            "all_three_full_193_date_count": len(all3_full),
            "all_three_gap_date_count": len(all3_gaps),
            "all_three_gap_dates": [r["quote_date"] for r in all3_gaps],
            "aug27": aug27,
        },
        "scan_seconds": scan_seconds,
        "file_error_count": len(errors),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "manifest_scan_used": False,
        "merge_symbol_call_count": 0,
        "source_mutation": False,
        "historical_index_mutation": False,
        "conclusion": conclusion,
        "next_gate": next_gate,
        "disk_start": disk_start,
        "disk_end": disk_end,
    }
    evidence = {
        **summary,
        "expected_symbols": symbols,
        "date_records": date_records,
        "file_results": results,
        "schema_binding_evidence": schema,
    }

    summary_path = out_dir / "direct_q3_option_source_continuity_audit_summary_v1274.json"
    evidence_path = out_dir / "direct_q3_option_source_continuity_audit_evidence_v1274.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    evidence_path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"physical_q3_file_counts:      {summary['physical_q3_file_counts']}")
    print(f"scan_seconds:                 {scan_seconds:.3f}")
    print(f"core_full_193_date_count:     {len(core_full)}/{len(requested_dates)}")
    print(f"core_gap_date_count:          {len(core_gaps)}")
    print(f"core_gap_dates:               {[r['quote_date'] for r in core_gaps]}")
    print(f"all_three_full_193_dates:     {len(all3_full)}/{len(requested_dates)}")
    print(f"all_three_gap_date_count:     {len(all3_gaps)}")
    print(f"Aug27 quote symbols:          {aug27['datasets']['at_time_quote']['symbol_count']}/193")
    print(f"Aug27 Greek symbols:          {aug27['datasets']['greeks_eod']['symbol_count']}/193")
    print(f"Aug27 OI symbols:             {aug27['datasets']['open_interest']['symbol_count']}/193")
    print(f"file_error_count:             {len(errors)}")
    print("merge_symbol_call_count:      0")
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
