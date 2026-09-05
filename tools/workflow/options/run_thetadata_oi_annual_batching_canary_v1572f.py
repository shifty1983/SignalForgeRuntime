#!/usr/bin/env python3
from __future__ import annotations

import argparse
import collections
import datetime as dt
import importlib.util
import json
import math
import time
from pathlib import Path
from typing import Any

VERSION = "1.5.72f"
STREAM = "open_interest"
MAX_CASE_COMPRESSED_BYTES = 128 * 1024 * 1024


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--case-count", type=int, default=2)
    return p.parse_args()


def load_v1571_runner(repo: Path):
    candidates = [
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c4.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c6.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c8.py",
    ]
    source = next((p for p in candidates if p.exists()), None)
    if source is None:
        raise RuntimeError("No installed v1.5.71c direct ThetaData runner found.")

    spec = importlib.util.spec_from_file_location("sf_v1571_runner", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {source}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, source


def normalize(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): normalize(v[k]) for k in sorted(v, key=lambda x: str(x))}
    if isinstance(v, (list, tuple)):
        return [normalize(x) for x in v]
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float):
        if math.isnan(v):
            return "__NaN__"
        if math.isinf(v):
            return "__INF__" if v > 0 else "__-INF__"
        return float(format(v, ".15g"))
    item = getattr(v, "item", None)
    if callable(item):
        try:
            return normalize(item())
        except Exception:
            pass
    iso = getattr(v, "isoformat", None)
    if callable(iso):
        try:
            return iso()
        except Exception:
            pass
    return v


def row_key(row: Any) -> str:
    return json.dumps(
        normalize(row),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )


def counter(rows):
    return collections.Counter(row_key(r) for r in rows)


def read_zstd_ndjson(path: Path):
    import io
    import zstandard as zstd

    rows = []
    with path.open("rb") as fh:
        with zstd.ZstdDecompressor().stream_reader(fh) as reader:
            with io.TextIOWrapper(reader, encoding="utf-8") as txt:
                for line in txt:
                    line = line.strip()
                    if line:
                        rows.append(json.loads(line))
    return rows


def load_calendar(authority: Path):
    path = authority / "manifests" / "trading_calendar_v1571.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload["sessions"], path


def discover_complete_full_years(authority: Path):
    root = authority / "raw" / STREAM
    cases = []

    for symbol_dir in sorted(root.glob("symbol=*")):
        if not symbol_dir.is_dir():
            continue
        symbol = symbol_dir.name.split("=", 1)[1]

        for year_dir in sorted(symbol_dir.glob("year=*")):
            if not year_dir.is_dir():
                continue
            try:
                year = int(year_dir.name.split("=", 1)[1])
            except Exception:
                continue

            # Only test full calendar years inside the authority's complete range.
            if year < 2022 or year > 2025:
                continue

            parts = [year_dir / f"q={q}.ndjson.zst" for q in range(1, 5)]
            if not all(p.exists() for p in parts):
                continue

            total_bytes = sum(p.stat().st_size for p in parts)
            cases.append({
                "symbol": symbol,
                "year": year,
                "parts": parts,
                "compressed_bytes": total_bytes,
            })

    return cases


def choose_cases(cases, count: int):
    if not cases:
        raise RuntimeError("No complete 2022-2025 OI symbol-year partitions were found.")

    bounded = [c for c in cases if c["compressed_bytes"] <= MAX_CASE_COMPRESSED_BYTES]
    pool = bounded or sorted(cases, key=lambda c: c["compressed_bytes"])[:20]
    pool = sorted(pool, key=lambda c: c["compressed_bytes"])

    count = max(1, min(count, len(pool)))
    if count == 1:
        idxs = [len(pool) // 2]
    else:
        # Representative median and upper-mid workloads, avoiding extreme chains.
        fractions = [0.50, 0.80][:count]
        if count > 2:
            fractions.extend(
                0.20 + (0.60 * i / max(1, count - 1))
                for i in range(2, count)
            )
        idxs = [
            min(len(pool) - 1, max(0, int(round((len(pool) - 1) * f))))
            for f in fractions[:count]
        ]

    selected = []
    seen = set()
    for idx in idxs:
        c = pool[idx]
        key = (c["symbol"], c["year"])
        if key not in seen:
            selected.append(c)
            seen.add(key)

    for c in pool:
        if len(selected) >= count:
            break
        key = (c["symbol"], c["year"])
        if key not in seen:
            selected.append(c)
            seen.add(key)

    return selected


def sessions_for_year(sessions, year: int):
    out = []
    for s in sessions:
        d = dt.date.fromisoformat(str(s["date"])[:10])
        if d.year == year:
            out.append(s)
    if not out:
        raise RuntimeError(f"No frozen sessions found for {year}")
    return out


def quarter_sessions(year_sessions, quarter: int):
    first = (quarter - 1) * 3 + 1
    months = {first, first + 1, first + 2}
    return [
        s for s in year_sessions
        if dt.date.fromisoformat(str(s["date"])[:10]).month in months
    ]


def request_oi_range(mod, client, symbol: str, start: dt.date, end: dt.date):
    method = getattr(client, mod.direct_method_name(STREAM))
    started = time.perf_counter()
    frame = method(
        symbol=symbol,
        expiration="*",
        strike="*",
        right="both",
        start_date=start,
        end_date=end,
    )
    rows = mod.dataframe_rows(frame)
    return rows, time.perf_counter() - started


def compare(left_rows, right_rows):
    a = counter(left_rows)
    b = counter(right_rows)
    only_a = a - b
    only_b = b - a
    return {
        "left_rows": len(left_rows),
        "right_rows": len(right_rows),
        "exact_multiset_match": a == b,
        "only_left_instances": int(sum(only_a.values())),
        "only_right_instances": int(sum(only_b.values())),
        "only_left_sample": [json.loads(k) for k in list(only_a.keys())[:3]],
        "only_right_sample": [json.loads(k) for k in list(only_b.keys())[:3]],
    }


def run_case(mod, client, case, sessions):
    symbol = case["symbol"]
    year = case["year"]
    y_sessions = sessions_for_year(sessions, year)

    print(f"\n--- {symbol} {year}: load existing 4-quarter authority ---")
    authority_rows = []
    quarter_authority_rows = {}
    for q, part in enumerate(case["parts"], 1):
        rows = read_zstd_ndjson(part)
        quarter_authority_rows[q] = rows
        authority_rows.extend(rows)
        print(
            f"Q{q}: {len(rows):,} rows "
            f"{part.stat().st_size / (1024**2):.2f} MiB compressed"
        )

    print(f"authority union: {len(authority_rows):,} rows")

    quarter_range_rows = []
    quarter_seconds = 0.0
    quarter_parity = {}

    print(f"\n--- {symbol} {year}: four quarterly provider range calls ---")
    for q in range(1, 5):
        qs = quarter_sessions(y_sessions, q)
        start = dt.date.fromisoformat(str(qs[0]["date"])[:10])
        end = dt.date.fromisoformat(str(qs[-1]["date"])[:10])
        got, sec = request_oi_range(mod, client, symbol, start, end)
        cmp = compare(quarter_authority_rows[q], got)
        quarter_parity[str(q)] = {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "seconds": round(sec, 3),
            "comparison": cmp,
        }
        quarter_range_rows.extend(got)
        quarter_seconds += sec
        print(
            f"Q{q}: authority={len(quarter_authority_rows[q]):,} "
            f"range={len(got):,} "
            f"parity={'EXACT' if cmp['exact_multiset_match'] else 'MISMATCH'} "
            f"elapsed={sec:.2f}s"
        )

    annual_start = dt.date.fromisoformat(str(y_sessions[0]["date"])[:10])
    annual_end = dt.date.fromisoformat(str(y_sessions[-1]["date"])[:10])

    print(f"\n--- {symbol} {year}: one annual provider range call ---")
    annual_rows, annual_seconds = request_oi_range(
        mod, client, symbol, annual_start, annual_end
    )
    annual_vs_authority = compare(authority_rows, annual_rows)
    annual_vs_quarter_ranges = compare(quarter_range_rows, annual_rows)

    print(
        f"authority={len(authority_rows):,} annual={len(annual_rows):,} "
        f"parity={'EXACT' if annual_vs_authority['exact_multiset_match'] else 'MISMATCH'}"
    )
    print(
        f"quarter-range union vs annual: "
        f"{'EXACT' if annual_vs_quarter_ranges['exact_multiset_match'] else 'MISMATCH'}"
    )
    print(
        f"provider calls: 4 -> 1 | "
        f"quarter-range elapsed={quarter_seconds:.2f}s | "
        f"annual elapsed={annual_seconds:.2f}s"
    )

    return {
        "symbol": symbol,
        "year": year,
        "compressed_authority_bytes": case["compressed_bytes"],
        "authority_rows": len(authority_rows),
        "quarter_range_calls": 4,
        "quarter_range_seconds": round(quarter_seconds, 3),
        "annual_range_calls": 1,
        "annual_range_seconds": round(annual_seconds, 3),
        "annual_vs_authority": annual_vs_authority,
        "annual_vs_quarter_ranges": annual_vs_quarter_ranges,
        "quarter_parity": quarter_parity,
        "call_reduction_fraction_vs_quarter_batching": 0.75,
        "elapsed_speedup_vs_quarter_batching": (
            round(quarter_seconds / annual_seconds, 3)
            if annual_seconds > 0 else None
        ),
    }


def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    mod, runner = load_v1571_runner(repo)
    sessions, calendar_path = load_calendar(authority)
    discovered = discover_complete_full_years(authority)
    selected = choose_cases(discovered, a.case_count)

    print("\n--- ThetaData annual OI batching canary v1.5.72f ---")
    print(f"authority:                    {authority}")
    print(f"v1.5.71 runner:               {runner}")
    print(f"complete full-year candidates:{len(discovered):,}")
    print(f"representative cases:         {len(selected)}")
    print("authority mutation:           NONE")
    print("state DB mutation:            NONE")
    print("provider test:                4 quarterly ranges vs 1 annual range")

    for c in selected:
        print(
            f"  selected {c['symbol']} {c['year']} "
            f"compressed={c['compressed_bytes']/(1024**2):.2f} MiB"
        )

    client = mod.bootstrap_direct_clients(repo, 1)[0]
    results = []
    for case in selected:
        results.append(run_case(mod, client, case, sessions))

    all_quarters_exact = all(
        all(
            q["comparison"]["exact_multiset_match"]
            for q in r["quarter_parity"].values()
        )
        for r in results
    )
    all_annual_exact = all(
        r["annual_vs_authority"]["exact_multiset_match"]
        and r["annual_vs_quarter_ranges"]["exact_multiset_match"]
        for r in results
    )

    if all_quarters_exact and all_annual_exact:
        decision = "ANNUAL_WILDCARD_OI_BATCHING_PARITY_PROVEN"
        next_gate = "BUILD_ANNUAL_OI_BATCH_PREFILL_V1572G"
    else:
        decision = "ANNUAL_OI_BATCHING_PARITY_NOT_PROVEN"
        next_gate = "KEEP_QUARTERLY_OI_PREFILL_V1572E"

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_oi_annual_batching_canary_v1572f_summary.json"

    payload = {
        "artifact_type": "signalforge_thetadata_oi_annual_batching_canary",
        "version": VERSION,
        "decision": decision,
        "is_ready": bool(all_quarters_exact and all_annual_exact),
        "next_gate": next_gate,
        "authority_root": str(authority),
        "v1571_runner_imported": str(runner),
        "calendar_manifest": str(calendar_path),
        "complete_full_year_candidate_count": len(discovered),
        "selected_case_count": len(selected),
        "cases": results,
        "mutation_contract": {
            "canonical_authority": "none",
            "acquisition_state_sqlite": "none",
            "raw_authority": "none",
            "summary_only": str(summary_path),
        },
    }
    summary_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- annual OI canary compact ---")
    for r in results:
        print(
            f"{r['symbol']} {r['year']}: "
            f"annual_parity={'EXACT' if r['annual_vs_authority']['exact_multiset_match'] else 'MISMATCH'} "
            f"quarter_seconds={r['quarter_range_seconds']:.2f} "
            f"annual_seconds={r['annual_range_seconds']:.2f} "
            f"speedup={r['elapsed_speedup_vs_quarter_batching']}x"
        )
    print(f"decision:   {decision}")
    print(f"summary:    {summary_path}")
    print(f"next gate:  {next_gate}")

    return 0 if payload["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
