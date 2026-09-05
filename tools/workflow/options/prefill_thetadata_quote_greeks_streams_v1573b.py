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

VERSION = "1.5.73b"
PROGRESS_EVERY = 250
LIVE_GATE_CASES = 200


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--quote-concurrency", type=int, default=5)
    p.add_argument("--greeks-concurrency", type=int, default=8)
    p.add_argument("--max-attempts", type=int, default=8)
    return p.parse_args()


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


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


def require_v1573a(repo: Path):
    path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_quote_greeks_concurrency_canary_v1573a_summary.json"
    )
    if not path.exists():
        raise RuntimeError(f"v1.5.73a proof missing: {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("decision") != "STREAM_SPECIFIC_CONCURRENCY_ACCELERATION_PROVEN":
        raise RuntimeError("v1.5.73a did not prove stream-specific acceleration.")
    return path, payload


def load_calendar(authority: Path):
    path = authority / "manifests" / "trading_calendar_v1571.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    sessions = payload["sessions"]
    by_date = {str(s["date"])[:10]: s for s in sessions}
    return sessions, by_date, path


def load_shards(authority: Path):
    path = authority / "manifests" / "shard_manifest_v1571.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload["shards"], path


def quarter(d: dt.date):
    return ((d.month - 1) // 3) + 1


def shard_key(shard):
    sid = str(shard.get("shard_id") or "")
    symbol = str(shard.get("symbol") or "").upper()
    year = shard.get("year")
    q = shard.get("quarter")
    if symbol and year is not None and q is not None:
        return symbol, int(year), int(q), sid
    head, sep, tail = sid.rpartition("_")
    if not sep or len(tail) != 6 or tail[4] != "Q":
        raise RuntimeError(f"Cannot parse shard metadata: {shard}")
    return head.upper(), int(tail[:4]), int(tail[5]), sid


def load_complete_shards(conn, authority: Path):
    out = set()
    for sid, status, receipt_path in conn.execute(
        "select shard_id,status,receipt_path from shards"
    ):
        if status != "complete" or not receipt_path:
            continue
        p = Path(receipt_path)
        if not p.is_absolute():
            p = authority / p
        if p.exists():
            out.add(str(sid))
    return out


def load_stream_states(conn, stream):
    rows = conn.execute(
        """
        select symbol,quote_date,status,row_count,raw_sha256,compressed_bytes,
               http_status,attempts,error
        from requests where stream=?
        """,
        (stream,),
    ).fetchall()
    return {(str(r[0]).upper(), str(r[1])): tuple(r[2:]) for r in rows}


def build_jobs(mod, authority, conn, stream, shards, sessions):
    complete_shards = load_complete_shards(conn, authority)
    states = load_stream_states(conn, stream)
    shard_map = {}
    for shard in shards:
        symbol, year, q, sid = shard_key(shard)
        shard_map[(symbol, year, q)] = sid

    symbols = sorted({k[0] for k in shard_map})
    sessions_by_yq = collections.defaultdict(list)
    for s in sessions:
        d = dt.date.fromisoformat(str(s["date"])[:10])
        sessions_by_yq[(d.year, quarter(d))].append(s)

    jobs = []
    stats = collections.Counter()
    for symbol in symbols:
        for (year, q), q_sessions in sessions_by_yq.items():
            sid = shard_map.get((symbol, year, q))
            if sid is None:
                continue
            if sid in complete_shards:
                stats["dates_in_completed_shards_skipped"] += len(q_sessions)
                continue
            for session in q_sessions:
                d = str(session["date"])[:10]
                state = states.get((symbol, d))
                valid = False
                if state:
                    status = state[0]
                    if status == "provider_no_data":
                        valid = True
                    elif status == "complete":
                        valid = mod.temp_data_path(authority, stream, symbol, d).exists()
                if valid:
                    stats["dates_already_valid"] += 1
                else:
                    jobs.append((symbol, d, sid))
                    stats["dates_missing"] += 1
    stats["jobs"] = len(jobs)
    return jobs, stats


def normalize(v: Any):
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


def digest_rows(rows):
    encoded = sorted(
        json.dumps(
            normalize(r),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            default=str,
        )
        for r in rows
    )
    h = hashlib.sha256()
    for s in encoded:
        h.update(s.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


async def fetch(mod, client, stream, symbol, session, max_attempts):
    last = None
    started = time.perf_counter()
    for attempt in range(1, max_attempts + 1):
        try:
            rows = await asyncio.to_thread(
                mod.direct_request_sync, client, stream, symbol, session
            )
            return {
                "status": "complete",
                "rows": rows,
                "attempts": attempt,
                "error": None,
                "elapsed_seconds": time.perf_counter() - started,
            }
        except Exception as exc:
            last = exc
            if mod.provider_no_data_exception(exc):
                return {
                    "status": "provider_no_data",
                    "rows": [],
                    "attempts": attempt,
                    "error": f"{type(exc).__name__}: {exc}",
                    "elapsed_seconds": time.perf_counter() - started,
                }
            if mod.fatal_direct_exception(exc):
                raise
            if attempt >= max_attempts:
                break
            delay = min(180, 15 * attempt) if mod.transient_backend_exception(exc) else min(90, 2 ** attempt)
            await asyncio.sleep(delay)

    raise RuntimeError(
        f"{stream} {symbol} {session['date']} failed after {max_attempts} attempts: "
        f"{type(last).__name__}: {last}"
    )


async def upsert(mod, conn, lock, payload):
    await mod.db_upsert_request(conn, lock, payload)


async def repeatability_gate(repo, mod, proof, calendar_by_date):
    cases = proof.get("cases") or []
    if not cases:
        return {"required": True, "passed": False, "reason": "no_cases"}

    async def run_round(level):
        clients = mod.bootstrap_direct_clients(repo, level)
        q = asyncio.Queue()
        for idx, case in enumerate(cases):
            q.put_nowait((idx, case))
        out = [None] * len(cases)

        async def worker(i, client):
            while True:
                try:
                    idx, case = q.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    r = await fetch(
                        mod, client, "greeks_eod", case["symbol"],
                        calendar_by_date[case["date"]], 4
                    )
                    out[idx] = {
                        "status": r["status"],
                        "attempts": r["attempts"],
                        "rows": len(r["rows"]),
                        "digest": digest_rows(r["rows"]),
                    }
                except Exception as exc:
                    out[idx] = {
                        "status": "failed",
                        "attempts": 4,
                        "rows": 0,
                        "digest": None,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                finally:
                    q.task_done()

        await asyncio.gather(*[
            asyncio.create_task(worker(i + 1, clients[i]))
            for i in range(level)
        ])
        return out

    print("\n--- Greeks c8 repeatability gate ---")
    print("v1.5.73a c6 had a row mismatch, so c8 must repeat cleanly twice.")

    base = await run_round(4)
    a = await run_round(8)
    b = await run_round(8)

    def mismatch(x, y):
        return sum(
            1 for p, q in zip(x, y)
            if p["status"] != q["status"]
            or p["rows"] != q["rows"]
            or p["digest"] != q["digest"]
        )

    ma = mismatch(base, a)
    mb = mismatch(base, b)
    ra = sum(max(0, x["attempts"] - 1) for x in a)
    rb = sum(max(0, x["attempts"] - 1) for x in b)
    fa = sum(1 for x in a if x["status"] == "failed")
    fb = sum(1 for x in b if x["status"] == "failed")

    passed = ma == 0 and mb == 0 and ra == 0 and rb == 0 and fa == 0 and fb == 0

    print(f"c8 round 1: mismatches={ma} retries={ra} failures={fa}")
    print(f"c8 round 2: mismatches={mb} retries={rb} failures={fb}")
    print("gate:", "PASS -> c8 eligible" if passed else "FAIL -> use c4")

    return {
        "required": True,
        "passed": passed,
        "c8_round1_mismatches": ma,
        "c8_round2_mismatches": mb,
        "c8_round1_retries": ra,
        "c8_round2_retries": rb,
        "c8_round1_failures": fa,
        "c8_round2_failures": fb,
    }


async def run_batch(
    *, repo, mod, authority, conn, db_lock, stream, jobs, calendar_by_date,
    concurrency, max_attempts, label, offset, total
):
    clients = mod.bootstrap_direct_clients(repo, concurrency)
    q = asyncio.Queue()
    for job in jobs:
        q.put_nowait(job)

    counters = collections.Counter()
    failures = []
    print_lock = asyncio.Lock()
    started = time.perf_counter()

    async def worker(worker_id, client):
        while True:
            try:
                symbol, quote_date, shard_id = q.get_nowait()
            except asyncio.QueueEmpty:
                return

            try:
                r = await fetch(
                    mod, client, stream, symbol,
                    calendar_by_date[quote_date], max_attempts
                )
                attempts = int(r["attempts"])
                counters["attempts"] += attempts
                counters["retries"] += max(0, attempts - 1)
                if attempts > 1:
                    counters["retry_cases"] += 1

                if r["status"] == "provider_no_data":
                    await upsert(mod, conn, db_lock, {
                        "stream": stream,
                        "symbol": symbol,
                        "quote_date": quote_date,
                        "shard_id": shard_id,
                        "status": "provider_no_data",
                        "row_count": 0,
                        "raw_sha256": None,
                        "compressed_bytes": 0,
                        "http_status": None,
                        "attempts": attempts,
                        "error": r["error"],
                        "completed_utc": utc_now(),
                    })
                    counters["provider_no_data"] += 1
                else:
                    path = mod.temp_data_path(authority, stream, symbol, quote_date)
                    row_count, sha, nbytes = await asyncio.to_thread(
                        mod.write_rows_zstd, r["rows"], path
                    )
                    await upsert(mod, conn, db_lock, {
                        "stream": stream,
                        "symbol": symbol,
                        "quote_date": quote_date,
                        "shard_id": shard_id,
                        "status": "complete",
                        "row_count": row_count,
                        "raw_sha256": sha,
                        "compressed_bytes": nbytes,
                        "http_status": None,
                        "attempts": attempts,
                        "error": None,
                        "completed_utc": utc_now(),
                    })
                    counters["rows"] += row_count

                counters["complete"] += 1

                async with print_lock:
                    n = counters["complete"] + counters["failed"]
                    if n <= 10 or n % PROGRESS_EVERY == 0 or n == len(jobs):
                        elapsed = time.perf_counter() - started
                        rate = n / elapsed * 3600 if elapsed > 0 else 0
                        print(
                            f"[{label} {offset+n:,}/{total:,}] worker={worker_id} "
                            f"{symbol} {quote_date} rows={len(r['rows']):,} "
                            f"attempts={attempts} retry_cases={counters['retry_cases']:,} "
                            f"rate={rate:,.0f}/hour",
                            flush=True,
                        )
            except Exception as exc:
                counters["failed"] += 1
                failures.append({
                    "stream": stream,
                    "symbol": symbol,
                    "quote_date": quote_date,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })
                async with print_lock:
                    print(
                        f"{label} DEFERRED worker={worker_id} {symbol} {quote_date}: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )
            finally:
                q.task_done()

    await asyncio.gather(*[
        asyncio.create_task(worker(i + 1, clients[i]))
        for i in range(concurrency)
    ])

    elapsed = time.perf_counter() - started
    return {
        "concurrency": concurrency,
        "job_count": len(jobs),
        "elapsed_seconds": round(elapsed, 3),
        "complete_count": counters["complete"],
        "failed_count": counters["failed"],
        "provider_no_data_count": counters["provider_no_data"],
        "attempt_count": counters["attempts"],
        "retry_attempt_count": counters["retries"],
        "retry_case_count": counters["retry_cases"],
        "row_count": counters["rows"],
        "failures": failures[:100],
    }


async def run_stream_phase(
    *, repo, mod, authority, conn, db_lock, stream, jobs,
    calendar_by_date, requested_concurrency, max_attempts, repeat_gate=None
):
    if not jobs:
        return {"job_count": 0, "decision": "NO_MISSING_JOBS"}

    effective = requested_concurrency
    if stream == "greeks_eod" and requested_concurrency == 8:
        if not repeat_gate or not repeat_gate.get("passed"):
            effective = 4

    label = "QUOTE" if stream == "at_time_quote" else "GREEKS"
    pilot_jobs = jobs[: min(LIVE_GATE_CASES, len(jobs))]
    remainder_jobs = jobs[len(pilot_jobs):]

    print(f"\n--- {label} production pilot @ c{effective} ---")
    pilot = await run_batch(
        repo=repo, mod=mod, authority=authority, conn=conn, db_lock=db_lock,
        stream=stream, jobs=pilot_jobs, calendar_by_date=calendar_by_date,
        concurrency=effective, max_attempts=max_attempts,
        label=label, offset=0, total=len(jobs),
    )

    retry_fraction = (
        pilot["retry_case_count"] / pilot["job_count"]
        if pilot["job_count"] else 0.0
    )
    pilot_safe = pilot["failed_count"] == 0 and retry_fraction <= 0.02
    remainder_c = effective if pilot_safe else 4

    if not pilot_safe and effective != 4:
        print(
            f"{label} accelerated pilot exceeded safety gate: "
            f"failures={pilot['failed_count']} "
            f"retry_case_fraction={retry_fraction:.4f}; remainder -> c4",
            flush=True,
        )

    remainder = None
    if remainder_jobs:
        print(f"\n--- {label} remainder {len(remainder_jobs):,} @ c{remainder_c} ---")
        remainder = await run_batch(
            repo=repo, mod=mod, authority=authority, conn=conn, db_lock=db_lock,
            stream=stream, jobs=remainder_jobs, calendar_by_date=calendar_by_date,
            concurrency=remainder_c, max_attempts=max_attempts,
            label=label, offset=len(pilot_jobs), total=len(jobs),
        )

    return {
        "requested_concurrency": requested_concurrency,
        "initial_effective_concurrency": effective,
        "pilot_safe": pilot_safe,
        "pilot_retry_case_fraction": retry_fraction,
        "remainder_concurrency": remainder_c,
        "job_count": len(jobs),
        "repeatability_gate": repeat_gate,
        "pilot": pilot,
        "remainder": remainder,
    }


async def main_async():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    if a.quote_concurrency not in (4, 5):
        raise RuntimeError("quote concurrency must be 4 or 5")
    if a.greeks_concurrency not in (4, 8):
        raise RuntimeError("Greeks concurrency must be 4 or 8")

    proof_path, proof = require_v1573a(repo)
    mod, runner = load_runner(repo)
    sessions, calendar_by_date, calendar_path = load_calendar(authority)
    shards, shard_manifest_path = load_shards(authority)

    db_path = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = mod.init_db(db_path)
    db_lock = asyncio.Lock()

    quote_jobs, quote_before = build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_jobs, greeks_before = build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    print("\n--- ThetaData quote + Greeks stream prefill v1.5.73b ---")
    print(f"authority:                    {authority}")
    print(f"v1.5.71 runner imported:      {runner}")
    print(f"v1.5.73a proof:               {proof_path}")
    print(f"quote missing observations:   {len(quote_jobs):,}")
    print(f"Greeks missing observations:  {len(greeks_jobs):,}")
    print(f"quote requested concurrency:  c{a.quote_concurrency}")
    print(f"Greeks requested concurrency: c{a.greeks_concurrency}")
    print("final raw mutation:           NONE")
    print("shard completion write:       NONE")
    print("OI state mutation:            NONE")

    repeat_gate = await repeatability_gate(
        repo, mod, proof, calendar_by_date
    ) if a.greeks_concurrency == 8 else {"required": False, "passed": True}

    quote_run = await run_stream_phase(
        repo=repo, mod=mod, authority=authority, conn=conn, db_lock=db_lock,
        stream="at_time_quote", jobs=quote_jobs,
        calendar_by_date=calendar_by_date,
        requested_concurrency=a.quote_concurrency,
        max_attempts=a.max_attempts,
    )

    greeks_run = await run_stream_phase(
        repo=repo, mod=mod, authority=authority, conn=conn, db_lock=db_lock,
        stream="greeks_eod", jobs=greeks_jobs,
        calendar_by_date=calendar_by_date,
        requested_concurrency=a.greeks_concurrency,
        max_attempts=a.max_attempts,
        repeat_gate=repeat_gate,
    )

    quote_after_jobs, quote_after = build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_after_jobs, greeks_after = build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_quote_greeks_stream_prefill_v1573b_summary.json"

    decision = (
        "QUOTE_GREEKS_PREFILL_COMPLETE_READY_FOR_OI_AND_FINALIZATION"
        if not quote_after_jobs and not greeks_after_jobs
        else "QUOTE_GREEKS_PREFILL_PARTIAL_RESUMABLE"
    )

    payload = {
        "artifact_type": "signalforge_thetadata_quote_greeks_stream_prefill",
        "version": VERSION,
        "decision": decision,
        "is_resume_safe": True,
        "authority_root": str(authority),
        "state_db": str(db_path),
        "v1571_runner_imported": str(runner),
        "v1573a_proof": str(proof_path),
        "calendar_manifest": str(calendar_path),
        "shard_manifest": str(shard_manifest_path),
        "quote_before": dict(quote_before),
        "greeks_before": dict(greeks_before),
        "quote_run": quote_run,
        "greeks_run": greeks_run,
        "quote_after": dict(quote_after),
        "greeks_after": dict(greeks_after),
        "remaining_quote_jobs": len(quote_after_jobs),
        "remaining_greeks_jobs": len(greeks_after_jobs),
        "mutation_contract": {
            "completed_raw_quarter_partitions": "not_modified",
            "shards_table_completion_state": "not_modified",
            "open_interest_request_state": "not_modified",
            "at_time_quote_missing_temp_and_request_state": "prefilled",
            "greeks_eod_missing_temp_and_request_state": "prefilled",
        },
        "next_gate": "CONTINUE_OI_PREFILL_THEN_RESUME_V1571_FINALIZATION",
    }
    summary_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- quote + Greeks prefill compact ---")
    print(f"remaining quote observations:   {len(quote_after_jobs):,}")
    print(f"remaining Greeks observations:  {len(greeks_after_jobs):,}")
    print(
        "Greeks c8 repeatability gate:   "
        + ("PASS" if repeat_gate.get("passed") else "FALLBACK_C4")
    )
    print(f"decision:                       {decision}")
    print(f"summary:                        {summary_path}")
    print("next gate:                      continue OI prefill")

    conn.close()
    return 0


def main():
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
