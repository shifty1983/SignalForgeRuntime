#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import hashlib
import importlib.util
import json
import math
import sqlite3
import time
from pathlib import Path
from typing import Any

VERSION = "1.5.73a"
QUOTE_LEVELS = (4, 5, 6)
GREEKS_LEVELS = (4, 6, 8)


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--case-count", type=int, default=12)
    p.add_argument("--max-attempts", type=int, default=4)
    return p.parse_args()


def load_runner(repo: Path):
    candidates = [
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c4.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c6.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c8.py",
    ]
    source = next((p for p in candidates if p.exists()), None)
    if source is None:
        raise RuntimeError("No installed v1.5.71c direct ThetaData runner found.")

    spec = importlib.util.spec_from_file_location("sf_v1571", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {source}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, source


def load_calendar(authority: Path):
    path = authority / "manifests" / "trading_calendar_v1571.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    by_date = {str(s["date"])[:10]: s for s in payload["sessions"]}
    return by_date, path


def choose_cases(authority: Path, count: int):
    db = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = sqlite3.connect(str(db))
    try:
        rows = conn.execute(
            """
            select q.symbol, q.quote_date, q.row_count
            from requests q
            join requests g
              on g.symbol=q.symbol
             and g.quote_date=q.quote_date
             and g.stream='greeks_eod'
             and g.status='complete'
             and g.row_count > 0
            where q.stream='at_time_quote'
              and q.status='complete'
              and q.row_count > 0
            order by q.row_count, q.symbol, q.quote_date
            """
        ).fetchall()
    finally:
        conn.close()

    if len(rows) < count:
        raise RuntimeError(
            f"Need at least {count} already-proven quote+Greeks cases; found {len(rows)}."
        )

    # Deterministic spread across the observed row-count distribution while
    # preferring distinct symbols so the benchmark is not dominated by one name.
    target_idxs = [
        round(i * (len(rows) - 1) / max(1, count - 1))
        for i in range(count)
    ]
    selected = []
    used = set()

    for idx in target_idxs:
        best = None
        for radius in range(0, min(len(rows), 5000)):
            for j in (idx - radius, idx + radius):
                if not 0 <= j < len(rows):
                    continue
                symbol, quote_date, row_count = rows[j]
                key = (symbol, quote_date)
                if key in {(x["symbol"], x["date"]) for x in selected}:
                    continue
                # Prefer a new symbol, but allow reuse if needed later.
                score = 0 if symbol not in used else 1
                candidate = (score, radius, j, symbol, quote_date, row_count)
                if best is None or candidate < best:
                    best = candidate
            if best is not None and best[0] == 0:
                break

        if best is None:
            continue
        _, _, _, symbol, quote_date, row_count = best
        selected.append({
            "symbol": str(symbol),
            "date": str(quote_date),
            "baseline_quote_row_count": int(row_count),
        })
        used.add(str(symbol))

    if len(selected) < count:
        existing = {(x["symbol"], x["date"]) for x in selected}
        for symbol, quote_date, row_count in rows:
            key = (str(symbol), str(quote_date))
            if key in existing:
                continue
            selected.append({
                "symbol": str(symbol),
                "date": str(quote_date),
                "baseline_quote_row_count": int(row_count),
            })
            if len(selected) >= count:
                break

    return selected[:count], db


def normalized(v: Any):
    if isinstance(v, dict):
        return {str(k): normalized(v[k]) for k in sorted(v, key=lambda x: str(x))}
    if isinstance(v, (list, tuple)):
        return [normalized(x) for x in v]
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
            return normalized(item())
        except Exception:
            pass
    iso = getattr(v, "isoformat", None)
    if callable(iso):
        try:
            return iso()
        except Exception:
            pass
    return v


def result_digest(rows):
    h = hashlib.sha256()
    encoded = []
    for row in rows:
        s = json.dumps(
            normalized(row),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            default=str,
        )
        encoded.append(s)
    encoded.sort()
    for s in encoded:
        h.update(s.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


async def request_with_retry(mod, client, stream, symbol, session, max_attempts):
    last = None
    started = time.perf_counter()
    for attempt in range(1, max_attempts + 1):
        try:
            rows = await asyncio.to_thread(
                mod.direct_request_sync, client, stream, symbol, session
            )
            return {
                "ok": True,
                "rows": rows,
                "row_count": len(rows),
                "digest": result_digest(rows),
                "attempts": attempt,
                "elapsed_seconds": time.perf_counter() - started,
                "error": None,
            }
        except Exception as exc:
            last = exc
            if mod.provider_no_data_exception(exc):
                return {
                    "ok": True,
                    "rows": [],
                    "row_count": 0,
                    "digest": result_digest([]),
                    "attempts": attempt,
                    "elapsed_seconds": time.perf_counter() - started,
                    "error": f"{type(exc).__name__}: {exc}",
                    "provider_no_data": True,
                }
            if mod.fatal_direct_exception(exc):
                return {
                    "ok": False,
                    "rows": [],
                    "row_count": 0,
                    "digest": None,
                    "attempts": attempt,
                    "elapsed_seconds": time.perf_counter() - started,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            if attempt >= max_attempts:
                break
            if mod.transient_backend_exception(exc):
                await asyncio.sleep(min(180, 15 * attempt))
            else:
                await asyncio.sleep(min(90, 2 ** attempt))

    return {
        "ok": False,
        "rows": [],
        "row_count": 0,
        "digest": None,
        "attempts": max_attempts,
        "elapsed_seconds": time.perf_counter() - started,
        "error": f"{type(last).__name__}: {last}" if last else "unknown",
    }


async def run_level(repo, mod, stream, concurrency, cases, calendar, max_attempts):
    clients = mod.bootstrap_direct_clients(repo, concurrency)
    queue = asyncio.Queue()
    for idx, case in enumerate(cases):
        queue.put_nowait((idx, case))

    results = [None] * len(cases)
    started = time.perf_counter()

    async def worker(worker_id, client):
        while True:
            try:
                idx, case = queue.get_nowait()
            except asyncio.QueueEmpty:
                return

            session = calendar.get(case["date"])
            if session is None:
                results[idx] = {
                    "ok": False,
                    "attempts": 0,
                    "error": f"calendar session missing: {case['date']}",
                    "row_count": 0,
                    "digest": None,
                    "elapsed_seconds": 0.0,
                    "worker": worker_id,
                    "symbol": case["symbol"],
                    "date": case["date"],
                }
                queue.task_done()
                continue

            r = await request_with_retry(
                mod,
                client,
                stream,
                case["symbol"],
                session,
                max_attempts,
            )
            r.pop("rows", None)
            r["worker"] = worker_id
            r["symbol"] = case["symbol"]
            r["date"] = case["date"]
            results[idx] = r
            queue.task_done()

    await asyncio.gather(*[
        asyncio.create_task(worker(i + 1, clients[i]))
        for i in range(concurrency)
    ])

    wall = time.perf_counter() - started
    attempts = sum(int(r["attempts"]) for r in results if r)
    retries = sum(max(0, int(r["attempts"]) - 1) for r in results if r)
    retry_cases = sum(1 for r in results if r and int(r["attempts"]) > 1)
    failures = sum(1 for r in results if not r or not r["ok"])
    rows = sum(int(r["row_count"]) for r in results if r)

    return {
        "stream": stream,
        "concurrency": concurrency,
        "wall_seconds": wall,
        "case_count": len(cases),
        "success_count": len(cases) - failures,
        "failure_count": failures,
        "attempt_count": attempts,
        "retry_attempt_count": retries,
        "retry_case_count": retry_cases,
        "retry_case_fraction": retry_cases / len(cases),
        "total_rows": rows,
        "case_results": results,
    }


def parity_against_baseline(baseline, candidate):
    mismatches = []
    for b, c in zip(baseline["case_results"], candidate["case_results"]):
        if not b or not c:
            mismatches.append({"reason": "missing_result"})
            continue
        if not b["ok"] or not c["ok"]:
            mismatches.append({
                "symbol": c.get("symbol"),
                "date": c.get("date"),
                "reason": "failed_request",
                "baseline_error": b.get("error"),
                "candidate_error": c.get("error"),
            })
            continue
        if b["digest"] != c["digest"] or b["row_count"] != c["row_count"]:
            mismatches.append({
                "symbol": c["symbol"],
                "date": c["date"],
                "baseline_rows": b["row_count"],
                "candidate_rows": c["row_count"],
                "baseline_digest": b["digest"],
                "candidate_digest": c["digest"],
            })
    return {
        "exact": not mismatches,
        "mismatch_count": len(mismatches),
        "mismatch_sample": mismatches[:5],
    }


def select_recommended(levels):
    base = levels[0]
    base_wall = base["wall_seconds"]
    best = base["concurrency"]
    reason = "baseline"

    for level in levels[1:]:
        parity = level["parity_vs_c4"]
        safe = (
            parity["exact"]
            and level["failure_count"] == 0
            and level["retry_case_fraction"] <= 0.05
        )
        speedup = base_wall / level["wall_seconds"] if level["wall_seconds"] > 0 else 0
        level["speedup_vs_c4"] = speedup
        level["safe"] = safe
        if safe and speedup >= 1.05:
            best = level["concurrency"]
            reason = f"safe_and_{speedup:.3f}x_vs_c4"

    return best, reason


async def main_async():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    if a.case_count < 8:
        raise RuntimeError("Use at least 8 benchmark cases.")
    if a.max_attempts < 1 or a.max_attempts > 6:
        raise RuntimeError("max-attempts must be 1..6")

    mod, runner = load_runner(repo)
    calendar, calendar_path = load_calendar(authority)
    cases, state_db = choose_cases(authority, a.case_count)

    for c in cases:
        if c["date"] not in calendar:
            raise RuntimeError(f"Selected date missing from frozen calendar: {c}")

    print("\n--- ThetaData quote + Greeks concurrency canary v1.5.73a ---")
    print(f"authority:                {authority}")
    print(f"v1.5.71 runner:           {runner}")
    print(f"benchmark cases:          {len(cases)}")
    print(f"quote concurrency levels: {QUOTE_LEVELS}")
    print(f"Greek concurrency levels: {GREEKS_LEVELS}")
    print("authority mutation:       NONE")
    print("state DB mutation:        NONE")
    print()
    print("--- selected cases ---")
    for i, c in enumerate(cases, 1):
        print(
            f"{i:>2}. {c['symbol']:<6} {c['date']} "
            f"prior_quote_rows={c['baseline_quote_row_count']:,}"
        )

    all_results = {}

    for stream, levels in (
        ("at_time_quote", QUOTE_LEVELS),
        ("greeks_eod", GREEKS_LEVELS),
    ):
        print(f"\n=== {stream} ===")
        stream_results = []

        for concurrency in levels:
            print(f"\n--- {stream} c{concurrency} ---", flush=True)
            r = await run_level(
                repo, mod, stream, concurrency, cases, calendar, a.max_attempts
            )

            if stream_results:
                r["parity_vs_c4"] = parity_against_baseline(stream_results[0], r)
                speedup = (
                    stream_results[0]["wall_seconds"] / r["wall_seconds"]
                    if r["wall_seconds"] > 0 else None
                )
            else:
                r["parity_vs_c4"] = {"exact": True, "mismatch_count": 0, "mismatch_sample": []}
                speedup = 1.0
            r["speedup_vs_c4"] = speedup

            print(
                f"wall={r['wall_seconds']:.2f}s "
                f"success={r['success_count']}/{r['case_count']} "
                f"retries={r['retry_attempt_count']} "
                f"retry_cases={r['retry_case_count']} "
                f"parity={'EXACT' if r['parity_vs_c4']['exact'] else 'MISMATCH'} "
                f"speedup={speedup:.3f}x"
            )
            stream_results.append(r)

        recommended, reason = select_recommended(stream_results)
        print(
            f"\n{stream} recommended concurrency: c{recommended} ({reason})"
        )
        all_results[stream] = {
            "levels": stream_results,
            "recommended_concurrency": recommended,
            "recommendation_reason": reason,
        }

    quote_rec = all_results["at_time_quote"]["recommended_concurrency"]
    greeks_rec = all_results["greeks_eod"]["recommended_concurrency"]

    if quote_rec > 4 or greeks_rec > 4:
        decision = "STREAM_SPECIFIC_CONCURRENCY_ACCELERATION_PROVEN"
        next_gate = "BUILD_QUOTE_GREEKS_STREAM_PREFILL_V1573B"
    else:
        decision = "KEEP_QUOTE_GREEKS_AT_C4"
        next_gate = "RESUME_V1571_C4_AFTER_OI_PREFILL"

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_quote_greeks_concurrency_canary_v1573a_summary.json"

    payload = {
        "artifact_type": "signalforge_thetadata_quote_greeks_concurrency_canary",
        "version": VERSION,
        "decision": decision,
        "next_gate": next_gate,
        "authority_root": str(authority),
        "state_db": str(state_db),
        "calendar_manifest": str(calendar_path),
        "v1571_runner_imported": str(runner),
        "case_count": len(cases),
        "cases": cases,
        "at_time_quote": all_results["at_time_quote"],
        "greeks_eod": all_results["greeks_eod"],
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

    print("\n--- quote + Greeks concurrency compact ---")
    print(f"quote recommended:   c{quote_rec}")
    print(f"Greeks recommended:  c{greeks_rec}")
    print(f"decision:             {decision}")
    print(f"summary:              {summary_path}")
    print(f"next gate:            {next_gate}")

    return 0


def main():
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
