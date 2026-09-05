#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import importlib.util
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.5.72g"
STREAM = "open_interest"
FULL_YEARS = (2022, 2023, 2024, 2025)
SHARD_RE = re.compile(r"^(?P<symbol>.+)_(?P<year>\d{4})Q(?P<quarter>[1-4])$")


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--concurrency", type=int, default=4)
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
        raise RuntimeError("No installed v1.5.71c runner found.")

    spec = importlib.util.spec_from_file_location("sf_v1571", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {source}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    required = (
        "bootstrap_direct_clients",
        "dataframe_rows",
        "direct_method_name",
        "provider_no_data_exception",
        "fatal_direct_exception",
        "transient_backend_exception",
        "write_rows_zstd",
        "temp_data_path",
        "init_db",
        "db_upsert_request",
    )
    missing = [x for x in required if not hasattr(mod, x)]
    if missing:
        raise RuntimeError(f"v1.5.71c runner missing helpers: {missing}")
    return mod, source


def require_proofs(repo: Path):
    base = repo / "artifacts" / "current_run" / "00_sources" / "options"

    quarter = base / "thetadata_decision_time_consolidation_canary_v1572d_summary.json"
    annual = base / "thetadata_oi_annual_batching_canary_v1572f_summary.json"

    if not quarter.exists():
        raise RuntimeError(f"Missing v1.5.72d proof: {quarter}")
    if not annual.exists():
        raise RuntimeError(f"Missing v1.5.72f proof: {annual}")

    q = json.loads(quarter.read_text(encoding="utf-8"))
    qoi = q.get("full_quarter_open_interest_range") or {}
    if qoi.get("exact_multiset_match") is not True:
        raise RuntimeError("v1.5.72d full-quarter OI parity is not exact.")

    a = json.loads(annual.read_text(encoding="utf-8"))
    if (
        a.get("decision") != "ANNUAL_WILDCARD_OI_BATCHING_PARITY_PROVEN"
        or a.get("is_ready") is not True
    ):
        raise RuntimeError("v1.5.72f annual OI batching parity is not proven.")

    return quarter, annual


def load_manifest(authority: Path):
    shard_path = authority / "manifests" / "shard_manifest_v1571.json"
    cal_path = authority / "manifests" / "trading_calendar_v1571.json"

    shard_payload = json.loads(shard_path.read_text(encoding="utf-8"))
    cal_payload = json.loads(cal_path.read_text(encoding="utf-8"))

    shards = shard_payload.get("shards")
    sessions = cal_payload.get("sessions")
    if not isinstance(shards, list) or not shards:
        raise RuntimeError("No shards in v1.5.71 manifest.")
    if not isinstance(sessions, list) or not sessions:
        raise RuntimeError("No sessions in v1.5.71 calendar.")

    return shards, sessions, shard_path, cal_path


def shard_parts(shard):
    sid = str(shard.get("shard_id") or "")
    m = SHARD_RE.match(sid)
    if not m:
        raise RuntimeError(f"Unrecognized shard id: {sid}")
    symbol = str(shard.get("symbol") or m.group("symbol")).upper()
    year = int(shard.get("year") or m.group("year"))
    quarter = int(shard.get("quarter") or m.group("quarter"))
    return symbol, year, quarter, sid


def q_for_date(d: dt.date):
    return ((d.month - 1) // 3) + 1


def year_sessions(sessions, year):
    out = []
    for s in sessions:
        d = dt.date.fromisoformat(str(s["date"])[:10])
        if d.year == year:
            out.append(s)
    return out


async def shard_complete(conn, lock, authority: Path, shard_id: str):
    async with lock:
        row = conn.execute(
            "select status,receipt_path from shards where shard_id=?",
            (shard_id,),
        ).fetchone()
    if not row or row[0] != "complete":
        return False
    p = Path(row[1]) if row[1] else None
    if p is None:
        return False
    if not p.is_absolute():
        p = authority / p
    return p.exists()


async def request_states(conn, lock, symbol, dates):
    if not dates:
        return {}
    placeholders = ",".join("?" for _ in dates)
    async with lock:
        rows = conn.execute(
            f"""
            select quote_date,status,row_count,raw_sha256,compressed_bytes,
                   http_status,attempts,error
            from requests
            where stream=? and symbol=? and quote_date in ({placeholders})
            """,
            [STREAM, symbol, *dates],
        ).fetchall()
    return {str(r[0]): tuple(r[1:]) for r in rows}


def row_date(row):
    if not isinstance(row, dict):
        return None
    for key in ("timestamp", "date", "quote_date", "trade_date", "as_of_date", "datetime", "time"):
        if key not in row or row[key] is None:
            continue
        v = row[key]
        if isinstance(v, dt.datetime):
            return v.date().isoformat()
        if isinstance(v, dt.date):
            return v.isoformat()
        iso = getattr(v, "isoformat", None)
        if callable(iso):
            try:
                s = str(iso())
                if len(s) >= 10:
                    return s[:10]
            except Exception:
                pass
        s = str(v).strip()
        if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
            return s[:10]
        if len(s) >= 8 and s[:8].isdigit():
            try:
                return dt.datetime.strptime(s[:8], "%Y%m%d").date().isoformat()
            except Exception:
                pass
    return None


async def build_jobs(mod, authority, conn, lock, shards, sessions):
    # Map symbol/year/quarter -> shard_id and completion state.
    shard_map = {}
    completed = set()
    for shard in shards:
        symbol, year, quarter, sid = shard_parts(shard)
        shard_map[(symbol, year, quarter)] = sid
        if await shard_complete(conn, lock, authority, sid):
            completed.add(sid)

    symbols = sorted({k[0] for k in shard_map})
    jobs = []
    stats = collections.Counter()

    for symbol in symbols:
        for year in FULL_YEARS:
            ys = year_sessions(sessions, year)
            if not ys:
                continue

            target_dates = []
            date_to_shard = {}
            for s in ys:
                d = str(s["date"])[:10]
                dd = dt.date.fromisoformat(d)
                sid = shard_map.get((symbol, year, q_for_date(dd)))
                if sid is None:
                    continue
                if sid in completed:
                    stats["dates_in_completed_shards_skipped"] += 1
                    continue
                target_dates.append(d)
                date_to_shard[d] = sid

            if not target_dates:
                stats["symbol_years_no_incomplete_shards"] += 1
                continue

            states = await request_states(conn, lock, symbol, target_dates)
            missing = []
            for d in target_dates:
                state = states.get(d)
                valid = False
                if state:
                    status = state[0]
                    if status == "provider_no_data":
                        valid = True
                    elif status == "complete":
                        p = mod.temp_data_path(authority, STREAM, symbol, d)
                        valid = p.exists()
                if valid:
                    stats["oi_dates_already_valid"] += 1
                else:
                    missing.append(d)
                    stats["oi_dates_missing"] += 1

            if not missing:
                stats["symbol_years_oi_already_complete"] += 1
                continue

            jobs.append({
                "symbol": symbol,
                "year": year,
                "start_date": ys[0]["date"],
                "end_date": ys[-1]["date"],
                "target_dates": target_dates,
                "missing_dates": missing,
                "date_to_shard": date_to_shard,
            })

    stats["annual_jobs"] = len(jobs)
    return jobs, stats


def range_request_sync(mod, client, symbol, start_date, end_date):
    method = getattr(client, mod.direct_method_name(STREAM))
    frame = method(
        symbol=symbol,
        expiration="*",
        strike="*",
        right="both",
        start_date=start_date,
        end_date=end_date,
    )
    return mod.dataframe_rows(frame)


async def fetch_with_retry(mod, client, symbol, start_date, end_date, max_attempts):
    last = None
    for attempt in range(1, max_attempts + 1):
        try:
            rows = await asyncio.to_thread(
                range_request_sync,
                mod,
                client,
                symbol,
                start_date,
                end_date,
            )
            return rows, attempt, None
        except Exception as exc:
            last = exc
            if mod.provider_no_data_exception(exc):
                return [], attempt, f"{type(exc).__name__}: {exc}"
            if mod.fatal_direct_exception(exc):
                raise
            if attempt >= max_attempts:
                break
            if mod.transient_backend_exception(exc):
                delay = min(180, 15 * attempt)
            else:
                delay = min(90, 2 ** attempt)
            await asyncio.sleep(delay)

    raise RuntimeError(
        f"{symbol} {start_date}..{end_date} failed after {max_attempts} attempts: "
        f"{type(last).__name__}: {last}"
    )


async def upsert_complete(mod, conn, lock, symbol, d, shard_id, row_count, sha, nbytes, attempts):
    await mod.db_upsert_request(conn, lock, {
        "stream": STREAM,
        "symbol": symbol,
        "quote_date": d,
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


async def upsert_nodata(mod, conn, lock, symbol, d, shard_id, attempts, error):
    await mod.db_upsert_request(conn, lock, {
        "stream": STREAM,
        "symbol": symbol,
        "quote_date": d,
        "shard_id": shard_id,
        "status": "provider_no_data",
        "row_count": 0,
        "raw_sha256": None,
        "compressed_bytes": 0,
        "http_status": None,
        "attempts": attempts,
        "error": error,
        "completed_utc": utc_now(),
    })


async def process_job(worker_id, job, *, mod, client, authority, conn, db_lock,
                      print_lock, counters, failures, max_attempts, total_jobs):
    import time

    symbol = job["symbol"]
    year = job["year"]
    start = dt.date.fromisoformat(str(job["start_date"])[:10])
    end = dt.date.fromisoformat(str(job["end_date"])[:10])
    missing = set(job["missing_dates"])
    known = set(job["target_dates"])

    t0 = time.perf_counter()
    rows, attempts, provider_nodata_error = await fetch_with_retry(
        mod, client, symbol, start, end, max_attempts
    )

    by_date = collections.defaultdict(list)
    bad_rows = 0
    for row in rows:
        d = row_date(row)
        if d is None:
            bad_rows += 1
            continue
        # Annual call legitimately includes dates from completed quarters.
        # We only need dates mapped to currently incomplete shards.
        if d in known:
            by_date[d].append(row)

    if bad_rows:
        raise RuntimeError(
            f"{symbol} {year}: {bad_rows} OI rows had no resolvable session date."
        )

    written_dates = 0
    nodata_dates = 0
    written_rows = 0

    for d in job["target_dates"]:
        if d not in missing:
            continue
        shard_id = job["date_to_shard"][d]
        day_rows = by_date.get(d) or []

        if day_rows:
            path = mod.temp_data_path(authority, STREAM, symbol, d)
            row_count, sha, nbytes = await asyncio.to_thread(
                mod.write_rows_zstd, day_rows, path
            )
            await upsert_complete(
                mod, conn, db_lock, symbol, d, shard_id,
                row_count, sha, nbytes, attempts
            )
            written_dates += 1
            written_rows += row_count
        else:
            await upsert_nodata(
                mod, conn, db_lock, symbol, d, shard_id, attempts,
                provider_nodata_error or "annual_range_returned_no_rows_for_session"
            )
            nodata_dates += 1

    elapsed = time.perf_counter() - t0

    async with print_lock:
        counters["annual_jobs_complete"] += 1
        counters["dates_written"] += written_dates
        counters["provider_no_data_dates"] += nodata_dates
        counters["rows_written"] += written_rows
        counters["provider_attempts"] += attempts
        counters["provider_retries"] += max(0, attempts - 1)

        n = counters["annual_jobs_complete"]
        if n <= 10 or n % 25 == 0 or n == total_jobs:
            print(
                f"[OI-YEAR {n:>4}/{total_jobs}] worker={worker_id} "
                f"{symbol}_{year} missing={len(missing):>3} "
                f"written={written_dates:>3} nodata={nodata_dates:>3} "
                f"rows={written_rows:,} attempts={attempts} elapsed={elapsed:.1f}s",
                flush=True,
            )


async def worker_loop(worker_id, queue, **kwargs):
    failures = kwargs["failures"]
    counters = kwargs["counters"]
    print_lock = kwargs["print_lock"]

    while True:
        try:
            job = queue.get_nowait()
        except asyncio.QueueEmpty:
            return

        try:
            await process_job(worker_id, job, **kwargs)
        except Exception as exc:
            async with print_lock:
                counters["annual_jobs_deferred"] += 1
                failures.append({
                    "worker": worker_id,
                    "symbol": job.get("symbol"),
                    "year": job.get("year"),
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })
                print(
                    f"OI YEAR DEFERRED worker={worker_id} "
                    f"{job.get('symbol')}_{job.get('year')}: "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )
        finally:
            queue.task_done()


async def run(a):
    import time

    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    if not 1 <= a.concurrency <= 6:
        raise RuntimeError("Annual OI concurrency must be 1..6.")
    if a.max_attempts < 1:
        raise RuntimeError("max-attempts must be >= 1.")

    quarter_proof, annual_proof = require_proofs(repo)
    mod, runner = load_runner(repo)
    shards, sessions, shard_manifest, calendar_manifest = load_manifest(authority)

    db_path = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = mod.init_db(db_path)
    db_lock = asyncio.Lock()
    print_lock = asyncio.Lock()

    jobs, before = await build_jobs(
        mod, authority, conn, db_lock, shards, sessions
    )

    print("\n--- ThetaData annual OI batch prefill v1.5.72g ---")
    print(f"authority:                       {authority}")
    print(f"v1.5.71 runner imported:         {runner}")
    print(f"quarter parity proof:            {quarter_proof}")
    print(f"annual parity proof:             {annual_proof}")
    print(f"full calendar years batched:     {', '.join(map(str, FULL_YEARS))}")
    print(f"annual concurrency:              {a.concurrency}")
    print(f"annual jobs queued:              {len(jobs):,}")
    print(f"OI dates already valid:          {before['oi_dates_already_valid']:,}")
    print(f"OI dates missing in full years:  {before['oi_dates_missing']:,}")
    print("completed raw shards mutated:    NONE")
    print("shard completion state mutated:  NONE")
    print("quote/greeks state mutated:      NONE")

    counters = collections.Counter()
    failures = []
    started = time.perf_counter()

    if jobs:
        clients = mod.bootstrap_direct_clients(repo, a.concurrency)
        queue = asyncio.Queue()
        for job in jobs:
            queue.put_nowait(job)

        workers = [
            asyncio.create_task(worker_loop(
                i + 1,
                queue,
                mod=mod,
                client=clients[i],
                authority=authority,
                conn=conn,
                db_lock=db_lock,
                print_lock=print_lock,
                counters=counters,
                failures=failures,
                max_attempts=a.max_attempts,
                total_jobs=len(jobs),
            ))
            for i in range(a.concurrency)
        ]
        await asyncio.gather(*workers)

    elapsed = time.perf_counter() - started

    jobs_after, after = await build_jobs(
        mod, authority, conn, db_lock, shards, sessions
    )

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_oi_annual_batch_prefill_v1572g_summary.json"

    decision = (
        "ANNUAL_OI_PREFILL_COMPLETE_FULL_YEARS_READY_FOR_RESIDUAL_QUARTER_PREFILL"
        if not jobs_after
        else "ANNUAL_OI_PREFILL_PARTIAL_RESUMABLE"
    )

    summary = {
        "artifact_type": "signalforge_thetadata_oi_annual_batch_prefill",
        "version": VERSION,
        "decision": decision,
        "is_resume_safe": True,
        "repository_root": str(repo),
        "authority_root": str(authority),
        "full_years": list(FULL_YEARS),
        "concurrency": a.concurrency,
        "elapsed_seconds": round(elapsed, 3),
        "v1571_runner_imported": str(runner),
        "quarter_parity_proof": str(quarter_proof),
        "annual_parity_proof": str(annual_proof),
        "shard_manifest": str(shard_manifest),
        "calendar_manifest": str(calendar_manifest),
        "before": dict(before),
        "run": dict(counters),
        "failure_count": len(failures),
        "failures": failures[:100],
        "after": dict(after),
        "remaining_annual_jobs": len(jobs_after),
        "mutation_contract": {
            "completed_raw_quarter_partitions": "not_modified",
            "shards_table_completion_state": "not_modified",
            "at_time_quote_request_state": "not_modified",
            "greeks_eod_request_state": "not_modified",
            "open_interest_daily_temp_ledgers": "prefilled_only_for_missing_dates",
            "open_interest_request_state": "updated_only_for_missing_or_invalid_dates",
        },
        "next_gate": "RUN_RESIDUAL_QUARTER_OI_PREFILL_V1572E_THEN_RESUME_V1571_C4",
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- annual OI prefill compact ---")
    print(f"annual jobs attempted:           {len(jobs):,}")
    print(f"annual jobs complete:            {counters['annual_jobs_complete']:,}")
    print(f"annual jobs deferred:            {counters['annual_jobs_deferred']:,}")
    print(f"OI dates written:                {counters['dates_written']:,}")
    print(f"OI provider-no-data dates:       {counters['provider_no_data_dates']:,}")
    print(f"OI rows written:                 {counters['rows_written']:,}")
    print(f"provider attempts:               {counters['provider_attempts']:,}")
    print(f"provider retries:                {counters['provider_retries']:,}")
    print(f"remaining annual jobs:           {len(jobs_after):,}")
    print(f"decision:                        {decision}")
    print(f"summary:                         {summary_path}")
    print("next gate:                       residual quarterly OI prefill")

    conn.close()
    return 0


def main():
    return asyncio.run(run(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
