#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import importlib.util
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

VERSION = "1.5.72e"
STREAM = "open_interest"
DEFAULT_CONCURRENCY = 4
SHARD_RE = re.compile(r"^(?P<symbol>.+)_(?P<year>\d{4})Q(?P<quarter>[1-4])$")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Prefill missing ThetaData open-interest daily temp ledgers by issuing "
            "one wildcard range request per incomplete quarterly shard."
        )
    )
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY)
    p.add_argument("--max-attempts", type=int, default=8)
    return p.parse_args()


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def load_v1571_runner(repo: Path):
    candidates = [
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c4.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c6.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c8.py",
    ]
    source = next((p for p in candidates if p.exists()), None)
    if source is None:
        raise RuntimeError("No installed v1.5.71c direct ThetaData runner found.")

    spec = importlib.util.spec_from_file_location("signalforge_v1571_runner", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import v1.5.71c runner: {source}")

    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    required = [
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
    ]
    missing = [name for name in required if not hasattr(mod, name)]
    if missing:
        raise RuntimeError(
            "Installed v1.5.71c runner does not expose required helpers: "
            + ", ".join(missing)
        )

    return mod, source


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected JSON object: {path}")
    return value


def require_v1572d_proof(repo: Path) -> Path:
    path = (
        repo
        / "artifacts"
        / "current_run"
        / "00_sources"
        / "options"
        / "thetadata_decision_time_consolidation_canary_v1572d_summary.json"
    )
    if not path.exists():
        raise RuntimeError(
            "v1.5.72d full-quarter OI parity proof is missing: " + str(path)
        )
    payload = load_json(path)
    oi = payload.get("full_quarter_open_interest_range") or {}
    if (
        oi.get("available") is not True
        or oi.get("exact_multiset_match") is not True
        or int(oi.get("calls_batched") or 0) != 1
    ):
        raise RuntimeError(
            "v1.5.72d full-quarter wildcard OI range parity is not proven."
        )
    return path


def load_authority_plan(authority: Path):
    shard_manifest_path = authority / "manifests" / "shard_manifest_v1571.json"
    calendar_path = authority / "manifests" / "trading_calendar_v1571.json"

    if not shard_manifest_path.exists():
        raise RuntimeError(f"Shard manifest missing: {shard_manifest_path}")
    if not calendar_path.exists():
        raise RuntimeError(f"Trading calendar missing: {calendar_path}")

    shard_manifest = load_json(shard_manifest_path)
    calendar = load_json(calendar_path)

    shards = shard_manifest.get("shards")
    sessions = calendar.get("sessions")
    if not isinstance(shards, list) or not shards:
        raise RuntimeError("Shard manifest contains no shards.")
    if not isinstance(sessions, list) or not sessions:
        raise RuntimeError("Trading calendar contains no sessions.")

    return shards, sessions, shard_manifest_path, calendar_path


def shard_parts(shard: dict[str, Any]) -> tuple[str, int, int, str]:
    shard_id = str(shard.get("shard_id") or "")
    m = SHARD_RE.match(shard_id)
    if not m:
        raise RuntimeError(f"Unrecognized shard_id: {shard_id!r}")
    symbol = str(shard.get("symbol") or m.group("symbol")).upper()
    year = int(shard.get("year") or m.group("year"))
    quarter = int(shard.get("quarter") or m.group("quarter"))
    return symbol, year, quarter, shard_id


def quarter_months(quarter: int) -> set[int]:
    first = (quarter - 1) * 3 + 1
    return {first, first + 1, first + 2}


def sessions_for_shard(
    sessions: list[dict[str, Any]], year: int, quarter: int
) -> list[dict[str, Any]]:
    months = quarter_months(quarter)
    out = []
    for session in sessions:
        text = str(session.get("date") or "")[:10]
        if not text:
            continue
        d = dt.date.fromisoformat(text)
        if d.year == year and d.month in months:
            out.append(session)
    return out


def row_date(row: dict[str, Any]) -> str | None:
    for key in (
        "timestamp",
        "date",
        "quote_date",
        "trade_date",
        "as_of_date",
        "datetime",
        "time",
    ):
        if key not in row:
            continue
        value = row.get(key)
        if value is None:
            continue

        if isinstance(value, dt.datetime):
            return value.date().isoformat()
        if isinstance(value, dt.date):
            return value.isoformat()

        iso = getattr(value, "isoformat", None)
        if callable(iso):
            try:
                text = str(iso())
                if len(text) >= 10:
                    return text[:10]
            except Exception:
                pass

        text = str(value).strip()
        if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-":
            return text[:10]
        if len(text) >= 8 and text[:8].isdigit():
            try:
                return dt.datetime.strptime(text[:8], "%Y%m%d").date().isoformat()
            except Exception:
                pass
    return None


async def get_existing_request_states(
    conn, db_lock: asyncio.Lock, symbol: str, dates: list[str]
) -> dict[str, tuple[Any, ...]]:
    if not dates:
        return {}
    placeholders = ",".join("?" for _ in dates)
    async with db_lock:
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


async def shard_is_complete(conn, db_lock: asyncio.Lock, shard_id: str, authority: Path) -> bool:
    async with db_lock:
        row = conn.execute(
            "select status,receipt_path from shards where shard_id=?",
            (shard_id,),
        ).fetchone()
    if not row or row[0] != "complete":
        return False
    receipt = Path(row[1]) if row[1] else None
    if receipt is None:
        return False
    if not receipt.is_absolute():
        receipt = authority / receipt
    return receipt.exists()


def request_range_sync(mod, client, symbol: str, start: dt.date, end: dt.date):
    method = getattr(client, mod.direct_method_name(STREAM))
    frame = method(
        symbol=symbol,
        expiration="*",
        strike="*",
        right="both",
        start_date=start,
        end_date=end,
    )
    return mod.dataframe_rows(frame)


async def fetch_range_with_retry(
    mod,
    client,
    symbol: str,
    start: dt.date,
    end: dt.date,
    *,
    max_attempts: int,
):
    last_exc = None
    for attempt in range(1, max_attempts + 1):
        try:
            rows = await asyncio.to_thread(
                request_range_sync, mod, client, symbol, start, end
            )
            return {
                "status": "complete",
                "rows": rows,
                "attempts": attempt,
                "error": None,
            }
        except Exception as exc:
            last_exc = exc
            if mod.provider_no_data_exception(exc):
                return {
                    "status": "provider_no_data",
                    "rows": [],
                    "attempts": attempt,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            if mod.fatal_direct_exception(exc):
                raise
            if attempt >= max_attempts:
                break
            if mod.transient_backend_exception(exc):
                delay = min(120, 10 * attempt)
            else:
                delay = min(60, 2 ** attempt)
            await asyncio.sleep(delay)

    raise RuntimeError(
        f"OI range request failed after {max_attempts} attempts for "
        f"{symbol} {start}..{end}: {type(last_exc).__name__}: {last_exc}"
    )


async def upsert_complete(
    mod,
    conn,
    db_lock: asyncio.Lock,
    *,
    symbol: str,
    quote_date: str,
    shard_id: str,
    row_count: int,
    raw_sha: str,
    compressed_bytes: int,
    attempts: int,
):
    payload = {
        "stream": STREAM,
        "symbol": symbol,
        "quote_date": quote_date,
        "shard_id": shard_id,
        "status": "complete",
        "row_count": row_count,
        "raw_sha256": raw_sha,
        "compressed_bytes": compressed_bytes,
        "http_status": None,
        "attempts": attempts,
        "error": None,
        "completed_utc": utc_now(),
    }
    await mod.db_upsert_request(conn, db_lock, payload)


async def upsert_no_data(
    mod,
    conn,
    db_lock: asyncio.Lock,
    *,
    symbol: str,
    quote_date: str,
    shard_id: str,
    attempts: int,
    error: str | None,
):
    payload = {
        "stream": STREAM,
        "symbol": symbol,
        "quote_date": quote_date,
        "shard_id": shard_id,
        "status": "provider_no_data",
        "row_count": 0,
        "raw_sha256": None,
        "compressed_bytes": 0,
        "http_status": None,
        "attempts": attempts,
        "error": error,
        "completed_utc": utc_now(),
    }
    await mod.db_upsert_request(conn, db_lock, payload)


async def build_jobs(
    mod,
    authority: Path,
    conn,
    db_lock: asyncio.Lock,
    shards,
    sessions,
):
    jobs = []
    stats = collections.Counter()

    for shard in shards:
        symbol, year, quarter, shard_id = shard_parts(shard)
        q_sessions = sessions_for_shard(sessions, year, quarter)
        if not q_sessions:
            raise RuntimeError(f"No sessions resolved for {shard_id}")

        if await shard_is_complete(conn, db_lock, shard_id, authority):
            stats["completed_shards_skipped"] += 1
            continue

        dates = [str(s["date"])[:10] for s in q_sessions]
        states = await get_existing_request_states(conn, db_lock, symbol, dates)

        missing = []
        for d in dates:
            state = states.get(d)
            valid = False
            if state:
                status = state[0]
                if status == "provider_no_data":
                    valid = True
                elif status == "complete":
                    path = mod.temp_data_path(authority, STREAM, symbol, d)
                    if path.exists():
                        valid = True

            if valid:
                stats["oi_dates_already_valid"] += 1
            else:
                missing.append(d)
                stats["oi_dates_missing"] += 1

        if not missing:
            stats["incomplete_shards_oi_already_complete"] += 1
            continue

        jobs.append(
            {
                "symbol": symbol,
                "year": year,
                "quarter": quarter,
                "shard_id": shard_id,
                "sessions": q_sessions,
                "dates": dates,
                "missing_dates": missing,
            }
        )

    stats["range_jobs"] = len(jobs)
    return jobs, stats


async def process_job(
    worker_id: int,
    job: dict[str, Any],
    *,
    mod,
    client,
    authority: Path,
    conn,
    db_lock: asyncio.Lock,
    print_lock: asyncio.Lock,
    counters: collections.Counter,
    max_attempts: int,
    total_jobs: int,
):
    symbol = job["symbol"]
    shard_id = job["shard_id"]
    dates = job["dates"]
    missing_dates = set(job["missing_dates"])
    start = dt.date.fromisoformat(dates[0])
    end = dt.date.fromisoformat(dates[-1])

    started = time.perf_counter()
    result = await fetch_range_with_retry(
        mod, client, symbol, start, end, max_attempts=max_attempts
    )
    rows = result["rows"]
    attempts = int(result["attempts"])

    rows_by_date: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    unknown_date_rows = 0
    known_dates = set(dates)

    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError(
                f"{shard_id}: range response produced non-object row {type(row).__name__}"
            )
        d = row_date(row)
        if d is None or d not in known_dates:
            unknown_date_rows += 1
            continue
        rows_by_date[d].append(row)

    if unknown_date_rows:
        raise RuntimeError(
            f"{shard_id}: {unknown_date_rows} range rows could not be assigned "
            "to a frozen trading session; refusing state mutation for this shard."
        )

    written_rows = 0
    written_dates = 0
    no_data_dates = 0

    # Only mutate dates that were not already valid before the range request.
    for d in dates:
        if d not in missing_dates:
            continue

        day_rows = rows_by_date.get(d) or []
        if day_rows:
            path = mod.temp_data_path(authority, STREAM, symbol, d)
            row_count, raw_sha, compressed_bytes = await asyncio.to_thread(
                mod.write_rows_zstd, day_rows, path
            )
            await upsert_complete(
                mod,
                conn,
                db_lock,
                symbol=symbol,
                quote_date=d,
                shard_id=shard_id,
                row_count=row_count,
                raw_sha=raw_sha,
                compressed_bytes=compressed_bytes,
                attempts=attempts,
            )
            written_rows += row_count
            written_dates += 1
        else:
            await upsert_no_data(
                mod,
                conn,
                db_lock,
                symbol=symbol,
                quote_date=d,
                shard_id=shard_id,
                attempts=attempts,
                error=(
                    result["error"]
                    if result["status"] == "provider_no_data"
                    else "range_request_returned_no_rows_for_session"
                ),
            )
            no_data_dates += 1

    elapsed = time.perf_counter() - started

    async with print_lock:
        counters["completed_range_jobs"] += 1
        counters["prefilled_dates"] += written_dates
        counters["provider_no_data_dates"] += no_data_dates
        counters["prefilled_rows"] += written_rows
        counters["provider_calls"] += attempts
        counters["provider_retry_calls"] += max(0, attempts - 1)

        n = counters["completed_range_jobs"]
        if n <= 10 or n % 25 == 0 or n == total_jobs:
            print(
                f"[OI {n:>4}/{total_jobs}] worker={worker_id} "
                f"{shard_id:<18} missing={len(missing_dates):>2} "
                f"written={written_dates:>2} nodata={no_data_dates:>2} "
                f"rows={written_rows:,} attempts={attempts} elapsed={elapsed:.1f}s",
                flush=True,
            )


async def worker_loop(
    worker_id: int,
    queue: asyncio.Queue,
    *,
    mod,
    client,
    authority: Path,
    conn,
    db_lock: asyncio.Lock,
    print_lock: asyncio.Lock,
    counters: collections.Counter,
    max_attempts: int,
    total_jobs: int,
    failures: list[dict[str, Any]],
):
    while True:
        try:
            job = queue.get_nowait()
        except asyncio.QueueEmpty:
            return

        try:
            await process_job(
                worker_id,
                job,
                mod=mod,
                client=client,
                authority=authority,
                conn=conn,
                db_lock=db_lock,
                print_lock=print_lock,
                counters=counters,
                max_attempts=max_attempts,
                total_jobs=total_jobs,
            )
        except Exception as exc:
            async with print_lock:
                failures.append(
                    {
                        "worker": worker_id,
                        "shard_id": job.get("shard_id"),
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    }
                )
                counters["deferred_range_jobs"] += 1
                print(
                    f"OI RANGE DEFERRED worker={worker_id} "
                    f"shard={job.get('shard_id')}: {type(exc).__name__}: {exc}",
                    flush=True,
                )
        finally:
            queue.task_done()


async def run(args: argparse.Namespace) -> int:
    repo = Path(args.repository_root).resolve()
    authority = Path(args.authority_root).resolve()

    if args.concurrency < 1 or args.concurrency > 6:
        raise RuntimeError("OI batch concurrency must be between 1 and 6.")
    if args.max_attempts < 1:
        raise RuntimeError("--max-attempts must be >= 1")

    parity_proof = require_v1572d_proof(repo)
    mod, imported_runner = load_v1571_runner(repo)
    shards, sessions, shard_manifest_path, calendar_path = load_authority_plan(authority)

    state_db = authority / "state" / "acquisition_state_v1571.sqlite"
    if not state_db.exists():
        raise RuntimeError(f"Acquisition state DB missing: {state_db}")

    conn = mod.init_db(state_db)
    db_lock = asyncio.Lock()
    print_lock = asyncio.Lock()

    jobs, preflight = await build_jobs(
        mod, authority, conn, db_lock, shards, sessions
    )

    print("\n--- ThetaData OI quarterly batch prefill v1.5.72e ---")
    print(f"authority:                         {authority}")
    print(f"v1.5.71 runner imported:           {imported_runner}")
    print(f"full-quarter parity proof:         {parity_proof}")
    print(f"batch concurrency:                 {args.concurrency}")
    print(f"total manifest shards:             {len(shards):,}")
    print(
        f"completed shards skipped:          "
        f"{preflight['completed_shards_skipped']:,}"
    )
    print(
        f"incomplete shards OI already done: "
        f"{preflight['incomplete_shards_oi_already_complete']:,}"
    )
    print(f"OI dates already valid:            {preflight['oi_dates_already_valid']:,}")
    print(f"OI dates missing:                  {preflight['oi_dates_missing']:,}")
    print(f"quarter range jobs queued:         {len(jobs):,}")
    print("canonical raw partitions mutated:  NONE")
    print("shard completion state mutated:    NONE")
    print("OI daily temp/state prefill:        ENABLED")

    counters = collections.Counter()
    failures: list[dict[str, Any]] = []
    started = time.perf_counter()

    if jobs:
        clients = mod.bootstrap_direct_clients(repo, args.concurrency)
        queue: asyncio.Queue = asyncio.Queue()
        for job in jobs:
            queue.put_nowait(job)

        workers = [
            asyncio.create_task(
                worker_loop(
                    i + 1,
                    queue,
                    mod=mod,
                    client=clients[i],
                    authority=authority,
                    conn=conn,
                    db_lock=db_lock,
                    print_lock=print_lock,
                    counters=counters,
                    max_attempts=args.max_attempts,
                    total_jobs=len(jobs),
                    failures=failures,
                )
            )
            for i in range(args.concurrency)
        ]
        await asyncio.gather(*workers)

    elapsed = time.perf_counter() - started

    # Physical acceptance: every request now labelled complete must have its
    # exact temp file, and every still-incomplete shard may safely be resumed
    # by the original v1.5.71 runner.
    jobs_after, after = await build_jobs(
        mod, authority, conn, db_lock, shards, sessions
    )

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_oi_quarter_batch_prefill_v1572e_summary.json"

    decision = (
        "OI_QUARTER_BATCH_PREFILL_READY_FOR_V1571_RESUME"
        if not jobs_after
        else "OI_QUARTER_BATCH_PREFILL_PARTIAL_RESUMABLE"
    )

    summary = {
        "artifact_type": "signalforge_thetadata_oi_quarter_batch_prefill",
        "version": VERSION,
        "decision": decision,
        "is_ready_for_v1571_resume": True,
        "batch_prefill_complete": not bool(jobs_after),
        "repository_root": str(repo),
        "authority_root": str(authority),
        "v1571_runner_imported": str(imported_runner),
        "parity_proof": str(parity_proof),
        "shard_manifest": str(shard_manifest_path),
        "trading_calendar": str(calendar_path),
        "concurrency": args.concurrency,
        "elapsed_seconds": round(elapsed, 3),
        "before": dict(preflight),
        "run": dict(counters),
        "range_failure_count": len(failures),
        "range_failures": failures[:100],
        "after": dict(after),
        "remaining_oi_range_jobs": len(jobs_after),
        "mutation_contract": {
            "existing_final_raw_quarter_partitions": "not_modified",
            "shards_table_completion_state": "not_modified",
            "at_time_quote_request_state": "not_modified",
            "greeks_eod_request_state": "not_modified",
            "open_interest_missing_daily_temp_ledgers": "prefilled_from_proven_quarter_range",
            "open_interest_request_state": "updated_only_for_previously_missing_or_invalid_dates",
        },
        "resume_contract": {
            "runner": str(imported_runner),
            "behavior": (
                "original v1.5.71 process_shard skips provider_no_data OI dates "
                "and complete OI dates with an existing temp_data_path; shard "
                "finalization remains owned by the original v1.5.71 runner"
            ),
        },
        "next_gate": "RESUME_V1571_C4_ACQUISITION",
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- OI batch prefill compact ---")
    print(f"range jobs attempted:              {len(jobs):,}")
    print(f"range jobs completed:              {counters['completed_range_jobs']:,}")
    print(f"range jobs deferred:               {counters['deferred_range_jobs']:,}")
    print(f"OI dates prefilled:                {counters['prefilled_dates']:,}")
    print(f"OI provider-no-data dates:         {counters['provider_no_data_dates']:,}")
    print(f"OI rows prefilled:                 {counters['prefilled_rows']:,}")
    print(f"provider calls incl retries:       {counters['provider_calls']:,}")
    print(f"provider retry calls:              {counters['provider_retry_calls']:,}")
    print(f"remaining OI range jobs:           {len(jobs_after):,}")
    print(f"decision:                          {decision}")
    print(f"summary:                           {summary_path}")
    print("next gate:                         RESUME_V1571_C4_ACQUISITION")

    conn.close()

    # Partial prefill is still safe to resume: v1.5.71 will fill any remaining
    # OI dates normally. Return success so the wrapper can resume acquisition.
    return 0


def main() -> int:
    return asyncio.run(run(parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
