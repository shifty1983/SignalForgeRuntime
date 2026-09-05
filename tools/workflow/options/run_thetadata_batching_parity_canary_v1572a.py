#!/usr/bin/env python3
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.5.72a"
BASE_URL = "http://127.0.0.1:25503/v3"
ENDPOINTS = {
    "at_time_quote": "/option/at_time/quote",
    "open_interest": "/option/history/open_interest",
}


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--symbol", default="AMLP")
    p.add_argument("--start-date", default="2022-03-01")
    p.add_argument("--end-date", default="2022-03-11")
    p.add_argument("--time-of-day", default="15:45:00.000")
    p.add_argument("--timeout-seconds", type=int, default=300)
    return p.parse_args()


def daterange_weekdays(start: dt.date, end: dt.date) -> list[dt.date]:
    out = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def compact_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def normalize_value(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): normalize_value(v[k]) for k in sorted(v)}
    if isinstance(v, list):
        return [normalize_value(x) for x in v]
    if isinstance(v, float):
        if v == 0:
            return 0.0
        return float(format(v, ".15g"))
    return v


def row_counter(rows: Iterable[Any]) -> collections.Counter[str]:
    return collections.Counter(compact_json(normalize_value(row)) for row in rows)


def parse_ndjson_body(body: bytes, url: str) -> list[Any]:
    text = body.decode("utf-8-sig", errors="strict")
    rows = []
    for line_no, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Non-NDJSON response from {url} at line {line_no}: {line[:500]}") from exc
    return rows


def request_ndjson(path: str, params: dict[str, Any], timeout: int) -> tuple[list[Any], float, int]:
    q = {}
    for k, v in params.items():
        if v is None:
            continue
        if isinstance(v, dt.date):
            q[k] = v.strftime("%Y%m%d")
        else:
            q[k] = str(v)
    q["format"] = "ndjson"
    url = BASE_URL + path + "?" + urllib.parse.urlencode(q)
    started = time.perf_counter()
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/x-ndjson, application/json, text/plain", "User-Agent": f"SignalForge-ThetaData-Batching-Canary/{VERSION}"}, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()
        preview = body.decode("utf-8", errors="replace")[:1500]
        raise RuntimeError(f"ThetaData HTTP {exc.code} for {url}: {preview}") from exc
    except Exception as exc:
        raise RuntimeError(f"ThetaData request failed for {url}: {type(exc).__name__}: {exc}") from exc
    return parse_ndjson_body(body, url), time.perf_counter() - started, len(body)


def compare(name: str, daily_rows: list[Any], range_rows: list[Any]) -> dict[str, Any]:
    dc = row_counter(daily_rows)
    rc = row_counter(range_rows)
    only_daily = dc - rc
    only_range = rc - dc
    return {
        "stream": name,
        "daily_row_count": len(daily_rows),
        "range_row_count": len(range_rows),
        "daily_unique_row_count": len(dc),
        "range_unique_row_count": len(rc),
        "exact_multiset_match": dc == rc,
        "only_daily_row_instances": sum(only_daily.values()),
        "only_range_row_instances": sum(only_range.values()),
        "only_daily_sample": [json.loads(x) for x in list(only_daily.keys())[:5]],
        "only_range_sample": [json.loads(x) for x in list(only_range.keys())[:5]],
    }


def run_daily_quote(symbol, dates, tod, timeout):
    rows, elapsed, total_bytes, calls = [], 0.0, 0, 0
    for d in dates:
        got, seconds, nbytes = request_ndjson(ENDPOINTS["at_time_quote"], {"symbol": symbol, "start_date": d, "end_date": d, "time_of_day": tod, "expiration": "*", "strike": "*", "right": "both"}, timeout)
        rows.extend(got); elapsed += seconds; total_bytes += nbytes; calls += 1
    return rows, elapsed, total_bytes, calls


def run_range_quote(symbol, start, end, tod, timeout):
    rows, elapsed, nbytes = request_ndjson(ENDPOINTS["at_time_quote"], {"symbol": symbol, "start_date": start, "end_date": end, "time_of_day": tod, "expiration": "*", "strike": "*", "right": "both"}, timeout)
    return rows, elapsed, nbytes, 1


def run_daily_oi(symbol, dates, timeout):
    rows, elapsed, total_bytes, calls = [], 0.0, 0, 0
    for d in dates:
        got, seconds, nbytes = request_ndjson(ENDPOINTS["open_interest"], {"symbol": symbol, "date": d, "expiration": "*", "strike": "*", "right": "both"}, timeout)
        rows.extend(got); elapsed += seconds; total_bytes += nbytes; calls += 1
    return rows, elapsed, total_bytes, calls


def run_range_oi(symbol, start, end, timeout):
    rows, elapsed, nbytes = request_ndjson(ENDPOINTS["open_interest"], {"symbol": symbol, "start_date": start, "end_date": end, "expiration": "*", "strike": "*", "right": "both"}, timeout)
    return rows, elapsed, nbytes, 1


def speed_block(daily_elapsed, range_elapsed, daily_calls, range_calls):
    return {
        "daily_calls": daily_calls,
        "range_calls": range_calls,
        "call_reduction_fraction": 1.0 - (range_calls / daily_calls) if daily_calls else None,
        "daily_elapsed_seconds": round(daily_elapsed, 3),
        "range_elapsed_seconds": round(range_elapsed, 3),
        "elapsed_speedup_multiple": round(daily_elapsed / range_elapsed, 3) if range_elapsed > 0 else None,
    }


def main():
    args = parse_args()
    repo = Path(args.repository_root).resolve()
    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_batching_parity_canary_v1572a_summary.json"

    start = dt.date.fromisoformat(args.start_date)
    end = dt.date.fromisoformat(args.end_date)
    if end < start:
        raise SystemExit("end-date must be >= start-date")
    dates = daterange_weekdays(start, end)
    if not dates:
        raise SystemExit("No weekdays in requested canary range.")

    print("\n--- ThetaData batching parity canary v1.5.72a ---")
    print(f"symbol:          {args.symbol}")
    print(f"range:           {start} -> {end}")
    print(f"weekday dates:   {len(dates)}")
    print(f"quote time:      {args.time_of_day} ET")
    print("canonical write: none")
    print("authority write: none\n")

    print("--- at_time_quote: daily baseline ---")
    q_daily, qd_sec, qd_bytes, qd_calls = run_daily_quote(args.symbol, dates, args.time_of_day, args.timeout_seconds)
    print(f"calls: {qd_calls:,} rows: {len(q_daily):,} elapsed: {qd_sec:.2f}s")

    print("--- at_time_quote: range request ---")
    q_range, qr_sec, qr_bytes, qr_calls = run_range_quote(args.symbol, start, end, args.time_of_day, args.timeout_seconds)
    print(f"calls: {qr_calls:,} rows: {len(q_range):,} elapsed: {qr_sec:.2f}s")
    q_cmp = compare("at_time_quote", q_daily, q_range)
    q_speed = speed_block(qd_sec, qr_sec, qd_calls, qr_calls)
    print("quote parity:    " + ("EXACT" if q_cmp["exact_multiset_match"] else "MISMATCH"))
    print(f"quote speedup:   {q_speed['elapsed_speedup_multiple']}x ({qd_calls} calls -> {qr_calls})\n")

    print("--- open_interest: daily baseline ---")
    oi_daily, oid_sec, oid_bytes, oid_calls = run_daily_oi(args.symbol, dates, args.timeout_seconds)
    print(f"calls: {oid_calls:,} rows: {len(oi_daily):,} elapsed: {oid_sec:.2f}s")

    print("--- open_interest: range request ---")
    oi_range, oir_sec, oir_bytes, oir_calls = run_range_oi(args.symbol, start, end, args.timeout_seconds)
    print(f"calls: {oir_calls:,} rows: {len(oi_range):,} elapsed: {oir_sec:.2f}s")
    oi_cmp = compare("open_interest", oi_daily, oi_range)
    oi_speed = speed_block(oid_sec, oir_sec, oid_calls, oir_calls)
    print("OI parity:       " + ("EXACT" if oi_cmp["exact_multiset_match"] else "MISMATCH"))
    print(f"OI speedup:      {oi_speed['elapsed_speedup_multiple']}x ({oid_calls} calls -> {oir_calls})\n")

    is_ready = bool(q_cmp["exact_multiset_match"] and oi_cmp["exact_multiset_match"])
    summary = {
        "artifact_type": "signalforge_thetadata_batching_parity_canary",
        "version": VERSION,
        "is_ready": is_ready,
        "decision": "READY_TO_BUILD_BATCHED_QUOTE_AND_OPEN_INTEREST_ACQUISITION" if is_ready else "BATCHING_PARITY_NOT_PROVEN",
        "repository_root": str(repo),
        "provider_base_url": BASE_URL,
        "symbol": args.symbol,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "weekday_dates": [d.isoformat() for d in dates],
        "time_of_day_et": args.time_of_day,
        "at_time_quote": {"comparison": q_cmp, "performance": q_speed, "daily_response_bytes": qd_bytes, "range_response_bytes": qr_bytes},
        "open_interest": {"comparison": oi_cmp, "performance": oi_speed, "daily_response_bytes": oid_bytes, "range_response_bytes": oir_bytes},
        "mutations": {"canonical_authority": "none", "v1571_acquisition_sqlite": "none", "v1571_raw_authority": "none", "summary_only": str(summary_path)},
        "next_gate": "RUN_EXPIRATION_RANGE_GREEKS_CANARY" if is_ready else "INSPECT_PARITY_DIFFERENCES_BEFORE_ANY_ACQUISITION_REDESIGN",
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("--- canary compact ---")
    print(f"is_ready:         {summary['is_ready']}")
    print(f"decision:         {summary['decision']}")
    print(f"quote rows:       daily={q_cmp['daily_row_count']:,} range={q_cmp['range_row_count']:,}")
    print(f"OI rows:          daily={oi_cmp['daily_row_count']:,} range={oi_cmp['range_row_count']:,}")
    print(f"summary:          {summary_path}")
    print(f"next gate:        {summary['next_gate']}")
    return 0 if is_ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
