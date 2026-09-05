#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import importlib.util
import json
import time
from pathlib import Path

VERSION = "1.5.73c"
PROGRESS_EVERY = 500


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--quote-concurrency", type=int, default=5)
    p.add_argument("--greeks-concurrency", type=int, default=4)
    p.add_argument("--main-attempts", type=int, default=2)
    p.add_argument("--repair-concurrency", type=int, default=2)
    p.add_argument("--repair-attempts", type=int, default=10)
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

    required = (
        "bootstrap_direct_clients",
        "direct_request_sync",
        "provider_no_data_exception",
        "fatal_direct_exception",
        "transient_backend_exception",
        "write_rows_zstd",
        "temp_data_path",
        "init_db",
        "db_upsert_request",
    )
    missing = [name for name in required if not hasattr(mod, name)]
    if missing:
        raise RuntimeError(f"v1.5.71c runner missing helpers: {missing}")

    return mod, source


def load_calendar(authority: Path):
    path = authority / "manifests" / "trading_calendar_v1571.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    sessions = payload.get("sessions")
    if not isinstance(sessions, list) or not sessions:
        raise RuntimeError(f"Invalid trading calendar: {path}")
    by_date = {str(s["date"])[:10]: s for s in sessions}
    return sessions, by_date, path


def load_shards(authority: Path):
    path = authority / "manifests" / "shard_manifest_v1571.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    shards = payload.get("shards")
    if not isinstance(shards, list) or not shards:
        raise RuntimeError(f"Invalid shard manifest: {path}")
    return shards, path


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
        from requests
        where stream=?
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

    for session in sessions:
        d = dt.date.fromisoformat(str(session["date"])[:10])
        sessions_by_yq[(d.year, quarter(d))].append(session)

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
                        valid = mod.temp_data_path(
                            authority, stream, symbol, d
                        ).exists()

                if valid:
                    stats["dates_already_valid"] += 1
                else:
                    jobs.append((symbol, d, sid))
                    stats["dates_missing"] += 1

    stats["jobs"] = len(jobs)
    return jobs, stats


async def fetch(mod, client, stream, symbol, session, max_attempts):
    last = None
    started = time.perf_counter()

    for attempt in range(1, max_attempts + 1):
        try:
            rows = await asyncio.to_thread(
                mod.direct_request_sync,
                client,
                stream,
                symbol,
                session,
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

            if mod.transient_backend_exception(exc):
                delay = min(45, 5 * attempt)
            else:
                delay = min(20, 2 ** attempt)

            await asyncio.sleep(delay)

    raise RuntimeError(
        f"{stream} {symbol} {session['date']} failed after "
        f"{max_attempts} attempts: {type(last).__name__}: {last}"
    )


async def persist_result(
    mod, authority, conn, db_lock,
    *, stream, symbol, quote_date, shard_id, result
):
    attempts = int(result["attempts"])

    if result["status"] == "provider_no_data":
        await mod.db_upsert_request(conn, db_lock, {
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
            "error": result["error"],
            "completed_utc": utc_now(),
        })
        return 0

    path = mod.temp_data_path(authority, stream, symbol, quote_date)
    row_count, sha, nbytes = await asyncio.to_thread(
        mod.write_rows_zstd,
        result["rows"],
        path,
    )

    await mod.db_upsert_request(conn, db_lock, {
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

    return row_count


async def run_pass(
    *,
    repo, mod, authority, conn, db_lock, calendar_by_date,
    stream, jobs, concurrency, max_attempts, label
):
    if not jobs:
        return {
            "job_count": 0,
            "complete_count": 0,
            "deferred_count": 0,
            "retry_case_count": 0,
            "attempt_count": 0,
            "row_count": 0,
            "elapsed_seconds": 0.0,
            "deferred_jobs": [],
        }

    clients = mod.bootstrap_direct_clients(repo, concurrency)
    queue = asyncio.Queue()
    for job in jobs:
        queue.put_nowait(job)

    counters = collections.Counter()
    deferred = []
    print_lock = asyncio.Lock()
    started = time.perf_counter()

    async def worker(worker_id, client):
        while True:
            try:
                symbol, quote_date, shard_id = queue.get_nowait()
            except asyncio.QueueEmpty:
                return

            try:
                result = await fetch(
                    mod,
                    client,
                    stream,
                    symbol,
                    calendar_by_date[quote_date],
                    max_attempts,
                )

                attempts = int(result["attempts"])
                counters["attempts"] += attempts
                counters["retries"] += max(0, attempts - 1)
                if attempts > 1:
                    counters["retry_cases"] += 1

                row_count = await persist_result(
                    mod,
                    authority,
                    conn,
                    db_lock,
                    stream=stream,
                    symbol=symbol,
                    quote_date=quote_date,
                    shard_id=shard_id,
                    result=result,
                )

                counters["complete"] += 1
                counters["rows"] += row_count

            except Exception as exc:
                counters["deferred"] += 1
                deferred.append((symbol, quote_date, shard_id))
                async with print_lock:
                    print(
                        f"{label} FAST-DEFER worker={worker_id} "
                        f"{symbol} {quote_date}: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )
            finally:
                async with print_lock:
                    n = (
                        counters["complete"]
                        + counters["deferred"]
                    )
                    if (
                        n <= 10
                        or n % PROGRESS_EVERY == 0
                        or n == len(jobs)
                    ):
                        elapsed = time.perf_counter() - started
                        rate = (
                            n / elapsed * 3600
                            if elapsed > 0 else 0.0
                        )
                        print(
                            f"[{label} {n:,}/{len(jobs):,}] "
                            f"complete={counters['complete']:,} "
                            f"deferred={counters['deferred']:,} "
                            f"retry_cases={counters['retry_cases']:,} "
                            f"rate={rate:,.0f}/hour",
                            flush=True,
                        )
                queue.task_done()

    await asyncio.gather(*[
        asyncio.create_task(worker(i + 1, clients[i]))
        for i in range(concurrency)
    ])

    elapsed = time.perf_counter() - started

    return {
        "job_count": len(jobs),
        "complete_count": counters["complete"],
        "deferred_count": counters["deferred"],
        "retry_case_count": counters["retry_cases"],
        "retry_attempt_count": counters["retries"],
        "attempt_count": counters["attempts"],
        "row_count": counters["rows"],
        "elapsed_seconds": round(elapsed, 3),
        "deferred_jobs": deferred,
    }


async def run_stream(
    *,
    repo, mod, authority, conn, db_lock,
    calendar_by_date, stream, jobs,
    main_concurrency, main_attempts,
    repair_concurrency, repair_attempts
):
    label = "QUOTE" if stream == "at_time_quote" else "GREEKS"

    print(
        f"\n--- {label} fast path: "
        f"{len(jobs):,} observations @ c{main_concurrency}, "
        f"max_attempts={main_attempts} ---"
    )

    fast = await run_pass(
        repo=repo,
        mod=mod,
        authority=authority,
        conn=conn,
        db_lock=db_lock,
        calendar_by_date=calendar_by_date,
        stream=stream,
        jobs=jobs,
        concurrency=main_concurrency,
        max_attempts=main_attempts,
        label=label,
    )

    deferred = fast["deferred_jobs"]

    repair = None
    if deferred:
        print(
            f"\n--- {label} repair queue: "
            f"{len(deferred):,} observations @ c{repair_concurrency}, "
            f"max_attempts={repair_attempts} ---"
        )

        repair = await run_pass(
            repo=repo,
            mod=mod,
            authority=authority,
            conn=conn,
            db_lock=db_lock,
            calendar_by_date=calendar_by_date,
            stream=stream,
            jobs=deferred,
            concurrency=repair_concurrency,
            max_attempts=repair_attempts,
            label=f"{label}-REPAIR",
        )

    return {
        "main_concurrency": main_concurrency,
        "main_attempts": main_attempts,
        "repair_concurrency": repair_concurrency,
        "repair_attempts": repair_attempts,
        "fast_path": {
            k: v for k, v in fast.items()
            if k != "deferred_jobs"
        },
        "repair": (
            {
                k: v for k, v in repair.items()
                if k != "deferred_jobs"
            }
            if repair else None
        ),
        "repair_remaining_jobs": (
            len(repair["deferred_jobs"])
            if repair else 0
        ),
    }


async def main_async():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    if a.quote_concurrency != 5:
        raise RuntimeError("v1.5.73c quote fast path is fixed at c5.")
    if a.greeks_concurrency != 4:
        raise RuntimeError(
            "v1.5.73c Greeks fast path is fixed at c4 because "
            "higher-concurrency repeatability was not proven."
        )
    if not 1 <= a.main_attempts <= 3:
        raise RuntimeError("main-attempts must be 1..3.")
    if not 1 <= a.repair_concurrency <= 2:
        raise RuntimeError("repair-concurrency must be 1 or 2.")
    if not 4 <= a.repair_attempts <= 12:
        raise RuntimeError("repair-attempts must be 4..12.")

    mod, runner = load_runner(repo)
    sessions, calendar_by_date, calendar_path = load_calendar(authority)
    shards, shard_manifest_path = load_shards(authority)

    state_db = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = mod.init_db(state_db)
    db_lock = asyncio.Lock()

    quote_jobs, quote_before = build_jobs(
        mod,
        authority,
        conn,
        "at_time_quote",
        shards,
        sessions,
    )
    greeks_jobs, greeks_before = build_jobs(
        mod,
        authority,
        conn,
        "greeks_eod",
        shards,
        sessions,
    )

    print("\n--- ThetaData quote + Greeks fast-path/repair v1.5.73c ---")
    print(f"authority:                  {authority}")
    print(f"v1.5.71 runner imported:    {runner}")
    print(f"quote missing observations: {len(quote_jobs):,}")
    print(f"Greeks missing observations:{len(greeks_jobs):,}")
    print("quote fast path:            c5")
    print("Greeks fast path:           c4")
    print(f"main attempts:              {a.main_attempts}")
    print(
        f"repair queue:               c{a.repair_concurrency}, "
        f"max_attempts={a.repair_attempts}"
    )
    print("final raw mutation:         NONE")
    print("shard completion write:     NONE")
    print("OI state mutation:          NONE")

    # Quotes first: c5 is exact and materially faster. Hard provider dates are
    # moved out of the main queue after only a small retry budget.
    quote_run = await run_stream(
        repo=repo,
        mod=mod,
        authority=authority,
        conn=conn,
        db_lock=db_lock,
        calendar_by_date=calendar_by_date,
        stream="at_time_quote",
        jobs=quote_jobs,
        main_concurrency=a.quote_concurrency,
        main_attempts=a.main_attempts,
        repair_concurrency=a.repair_concurrency,
        repair_attempts=a.repair_attempts,
    )

    # Greeks higher-concurrency results were not repeatable, so production is
    # deliberately fixed at the previously clean c4 baseline.
    greeks_run = await run_stream(
        repo=repo,
        mod=mod,
        authority=authority,
        conn=conn,
        db_lock=db_lock,
        calendar_by_date=calendar_by_date,
        stream="greeks_eod",
        jobs=greeks_jobs,
        main_concurrency=a.greeks_concurrency,
        main_attempts=a.main_attempts,
        repair_concurrency=a.repair_concurrency,
        repair_attempts=a.repair_attempts,
    )

    quote_after_jobs, quote_after = build_jobs(
        mod,
        authority,
        conn,
        "at_time_quote",
        shards,
        sessions,
    )
    greeks_after_jobs, greeks_after = build_jobs(
        mod,
        authority,
        conn,
        "greeks_eod",
        shards,
        sessions,
    )

    out_dir = (
        repo
        / "artifacts"
        / "current_run"
        / "00_sources"
        / "options"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    summary_path = (
        out_dir
        / "thetadata_quote_greeks_fastpath_repair_v1573c_summary.json"
    )

    decision = (
        "QUOTE_GREEKS_PREFILL_COMPLETE_READY_FOR_OI_AND_FINALIZATION"
        if not quote_after_jobs and not greeks_after_jobs
        else "QUOTE_GREEKS_PREFILL_PARTIAL_RESUMABLE"
    )

    summary = {
        "artifact_type": "signalforge_thetadata_quote_greeks_fastpath_repair",
        "version": VERSION,
        "decision": decision,
        "is_resume_safe": True,
        "authority_root": str(authority),
        "state_db": str(state_db),
        "v1571_runner_imported": str(runner),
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
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.73c compact ---")
    print(f"remaining quote observations:  {len(quote_after_jobs):,}")
    print(f"remaining Greeks observations: {len(greeks_after_jobs):,}")
    print(f"decision:                      {decision}")
    print(f"summary:                       {summary_path}")
    print("next gate:                     continue OI prefill")

    conn.close()
    return 0


def main():
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
