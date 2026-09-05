from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import shutil
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

VERSION = "1.5.71c"
START_DATE = date(2021, 6, 1)
END_DATE = date(2026, 8, 24)
CONCURRENCY = 6
HARD_FREE_GIB = 70.0
RESERVE_GIB = 20.0

# Provider-faithful raw ledgers. This constant was accidentally omitted from
# v1.5.71a when the localhost REST transport was replaced with the direct
# ThetaData Python-library transport.
STREAMS = (
    "at_time_quote",
    "greeks_eod",
    "open_interest",
)



def load_env_key(repo: Path) -> None:
    if os.environ.get("THETADATA_API_KEY"):
        return
    env_path = repo / ".env"
    if not env_path.exists():
        raise RuntimeError("THETADATA_API_KEY missing and repository .env does not exist.")
    for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() != "THETADATA_API_KEY":
            continue
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in {"'", '"'}:
            v = v[1:-1]
        if not v:
            raise RuntimeError("THETADATA_API_KEY is empty in .env.")
        os.environ["THETADATA_API_KEY"] = v
        return
    raise RuntimeError("THETADATA_API_KEY not found in repository .env.")


def sha_text(values: Iterable[str]) -> str:
    h = hashlib.sha256()
    for v in values:
        h.update(v.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def find_old_symbol_index(repo: Path) -> Path:
    candidates = sorted(
        repo.glob(
            "artifacts/expectancy_quote_history_index_v1534*/"
            "signalforge_option_history_index_v1534.sqlite"
        ),
        key=lambda p: p.stat().st_mtime if p.exists() else 0,
        reverse=True,
    )
    exact = (
        repo / "artifacts" / "expectancy_quote_history_index_v1534"
        / "signalforge_option_history_index_v1534.sqlite"
    )
    if exact.exists() and exact not in candidates:
        candidates.append(exact)
    if not candidates:
        raise RuntimeError(
            "Old v1.5.34 index is no longer present. It is needed ONCE only to "
            "freeze the independent 193-symbol name manifest."
        )
    return candidates[0]


def freeze_symbols(repo: Path, authority: Path) -> list[str]:
    manifest = authority / "manifests" / "symbol_universe_v1571.json"
    if manifest.exists():
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        symbols = list(payload["symbols"])
        if payload.get("symbol_count") != len(symbols):
            raise RuntimeError("Frozen symbol manifest count mismatch.")
        return symbols

    db = find_old_symbol_index(repo)
    conn = sqlite3.connect(str(db))
    try:
        symbols = [
            str(r[0]).upper()
            for r in conn.execute("select distinct symbol from quotes order by symbol")
            if r and r[0]
        ]
    finally:
        conn.close()

    symbols = sorted(set(symbols))
    if len(symbols) != 193:
        raise RuntimeError(
            f"Expected exactly 193 historical option-underlying names, found {len(symbols)}."
        )

    manifest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "artifact_type": "signalforge_thetadata_greenfield_symbol_universe",
        "version": VERSION,
        "symbol_count": len(symbols),
        "symbols_sha256": sha_text(symbols),
        "symbols": symbols,
        "source": str(db),
        "source_role": "SYMBOL_NAMES_ONLY_NO_QUOTE_OR_OUTCOME_EVIDENCE",
        "old_quote_authority_dependency_after_freeze": False,
    }
    manifest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return symbols


def freeze_calendar(authority: Path):
    manifest = authority / "manifests" / "trading_calendar_v1571.json"
    if manifest.exists():
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        return payload["sessions"]

    try:
        import exchange_calendars as xcals
    except Exception as exc:
        raise RuntimeError("exchange_calendars is required.") from exc

    cal = xcals.get_calendar("XNYS")
    sessions = cal.sessions_in_range(START_DATE.isoformat(), END_DATE.isoformat())

    frozen = []
    for s in sessions:
        # exchange_calendars session labels are tz-naive/UTC-like date labels.
        session_label = str(s.date())
        close_ts = cal.session_close(s)
        try:
            close_ny = close_ts.tz_convert("America/New_York")
        except Exception:
            close_ny = close_ts
        obs = close_ny - timedelta(minutes=15)
        frozen.append({
            "date": session_label,
            "session_close_et": close_ny.strftime("%H:%M:%S"),
            "observation_time_et": obs.strftime("%H:%M:%S.000"),
            "observation_policy": "SESSION_CLOSE_MINUS_15_MINUTES",
        })

    manifest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "artifact_type": "signalforge_thetadata_greenfield_trading_calendar",
        "version": VERSION,
        "calendar": "XNYS",
        "start_date": START_DATE.isoformat(),
        "end_date": END_DATE.isoformat(),
        "session_count": len(frozen),
        "normal_observation_time_et": "15:45:00.000",
        "early_close_behavior": "15_minutes_before_actual_session_close",
        "sessions_sha256": sha_text(
            f"{x['date']}|{x['session_close_et']}|{x['observation_time_et']}"
            for x in frozen
        ),
        "sessions": frozen,
    }
    manifest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return frozen


def quarter_of(d: str) -> int:
    m = int(d[5:7])
    return (m - 1) // 3 + 1


def build_shards(symbols: list[str], sessions: list[dict[str, str]], authority: Path):
    manifest = authority / "manifests" / "shard_manifest_v1571.json"
    if manifest.exists():
        return json.loads(manifest.read_text(encoding="utf-8"))["shards"]

    by_yq: dict[tuple[int, int], list[dict[str, str]]] = {}
    for s in sessions:
        y = int(s["date"][:4])
        q = quarter_of(s["date"])
        by_yq.setdefault((y, q), []).append(s)

    shards = []
    for symbol in symbols:
        for (year, q), dates in sorted(by_yq.items()):
            shard_id = f"{symbol}_{year}Q{q}"
            shards.append({
                "shard_id": shard_id,
                "symbol": symbol,
                "year": year,
                "quarter": q,
                "session_count": len(dates),
                "sessions": dates,
            })

    payload = {
        "artifact_type": "signalforge_thetadata_greenfield_shard_manifest",
        "version": VERSION,
        "symbol_count": len(symbols),
        "shard_count": len(shards),
        "streams": list(STREAMS),
        "concurrency": CONCURRENCY,
        "shards": shards,
    }
    manifest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return shards


def find_v1570b_response_root(repo: Path) -> Path | None:
    candidates = sorted(
        repo.glob(
            "artifacts/thetadata_standard_2021_2026_authority_canary_v1570b_*/responses"
        ),
        key=lambda p: p.stat().st_mtime if p.exists() else 0,
        reverse=True,
    )
    return candidates[0] if candidates else None


def build_storage_projection(repo: Path, symbols: int, sessions: int, authority: Path):
    out = authority / "manifests" / "storage_projection_v1571.json"
    if out.exists():
        return json.loads(out.read_text(encoding="utf-8"))

    root = find_v1570b_response_root(repo)
    stream_bytes = {}
    sample_symbol_dates = 96
    if root:
        for stream in STREAMS:
            total = sum(p.stat().st_size for p in (root / stream).rglob("*.jsonl.gz"))
            stream_bytes[stream] = total

    target_symbol_dates = symbols * sessions
    if stream_bytes:
        # gzip JSONL sample is a conservative sizing proxy for future zstd NDJSON.
        projected = {
            stream: int(b * (target_symbol_dates / sample_symbol_dates))
            for stream, b in stream_bytes.items()
        }
        projected_total = sum(projected.values())
    else:
        # Fallback only if the canary files were manually deleted. The earlier
        # QC quote-only sizing was ~44 GiB; reserve a deliberately conservative
        # multi-stream estimate rather than assuming that exact number.
        projected = {
            "at_time_quote": int(55 * 1024**3),
            "greeks_eod": int(120 * 1024**3),
            "open_interest": int(30 * 1024**3),
        }
        projected_total = sum(projected.values())

    payload = {
        "artifact_type": "signalforge_thetadata_greenfield_storage_projection",
        "version": VERSION,
        "role": "SIZING_ONLY_NOT_ACCEPTANCE",
        "source_v1570b_response_root": str(root) if root else None,
        "target_symbol_dates": target_symbol_dates,
        "sample_symbol_dates": sample_symbol_dates if root else None,
        "sample_compressed_bytes_by_stream": stream_bytes,
        "projected_compressed_bytes_by_stream": projected,
        "projected_total_gib": projected_total / 1024**3,
        "format_note": (
            "projection uses v1.5.70b gzip JSONL as sizing proxy; v1.5.71 stores "
            "provider NDJSON in zstd frames, so actual size may differ"
        ),
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def ensure_disk(authority: Path, projection: dict[str, Any]):
    free = shutil.disk_usage(authority.parent if authority.parent.exists() else authority.parent.parent).free / 1024**3
    projected = float(projection["projected_total_gib"])
    post = free - projected - RESERVE_GIB
    if post < HARD_FREE_GIB:
        raise RuntimeError(
            f"Disk projection fails safety floor: free={free:.2f} GiB, "
            f"projected={projected:.2f} GiB, reserve={RESERVE_GIB:.2f} GiB, "
            f"post={post:.2f} GiB < hard floor {HARD_FREE_GIB:.2f} GiB."
        )
    return free, post


def init_db(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=60)
    conn.execute("pragma journal_mode=WAL")
    conn.execute("pragma synchronous=NORMAL")
    conn.execute("""
        create table if not exists requests (
            stream text not null,
            symbol text not null,
            quote_date text not null,
            shard_id text not null,
            status text not null,
            row_count integer not null default 0,
            raw_sha256 text,
            compressed_bytes integer not null default 0,
            http_status integer,
            attempts integer not null default 0,
            error text,
            completed_utc text,
            primary key(stream, symbol, quote_date)
        )
    """)
    conn.execute("""
        create table if not exists shards (
            shard_id text primary key,
            status text not null,
            completed_utc text,
            receipt_path text
        )
    """)
    conn.commit()
    return conn


def final_data_path(authority: Path, stream: str, symbol: str, year: int, q: int):
    return (
        authority / "raw" / stream / f"symbol={symbol}" / f"year={year}"
        / f"q={q}.ndjson.zst"
    )


def final_receipt_path(authority: Path, shard_id: str):
    return authority / "manifests" / "shard_receipts" / f"{shard_id}.json"


def temp_data_path(authority: Path, stream: str, symbol: str, d: str):
    return authority / "tmp" / stream / symbol / f"{d}.ndjson.zst"


def json_value(value):
    """Normalize pandas/numpy/date values into stable provider-row JSON."""
    try:
        import pandas as pd
        if pd.isna(value):
            return None
    except Exception:
        pass
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    try:
        if hasattr(value, "item"):
            value = value.item()
    except Exception:
        pass
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def dataframe_rows(df):
    if df is None:
        return []
    if not hasattr(df, "to_dict"):
        raise RuntimeError(
            f"ThetaData direct Python method returned unsupported type: {type(df)!r}"
        )
    records = df.to_dict(orient="records")
    out = []
    for record in records:
        out.append({str(k): json_value(v) for k, v in record.items()})
    return out


def direct_method_name(stream: str) -> str:
    return {
        "at_time_quote": "option_at_time_quote",
        "greeks_eod": "option_history_greeks_eod",
        "open_interest": "option_history_open_interest",
    }[stream]


def direct_request_sync(client, stream, symbol, session):
    method_name = direct_method_name(stream)
    method = getattr(client, method_name, None)
    if method is None:
        available = sorted(
            name for name in dir(client)
            if name.startswith("option_") and ("quote" in name or "greeks" in name or "open_interest" in name)
        )
        raise RuntimeError(
            f"Installed ThetaData Python library has no {method_name} method. "
            f"Relevant methods={available[:80]}"
        )

    d = datetime.strptime(session["date"], "%Y-%m-%d").date()
    common = {
        "symbol": symbol,
        "expiration": "*",
        "strike": "*",
        "right": "both",
    }
    if stream == "at_time_quote":
        kwargs = {
            **common,
            "start_date": d,
            "end_date": d,
            "time_of_day": session["observation_time_et"],
        }
    elif stream == "greeks_eod":
        kwargs = {
            **common,
            "start_date": d,
            "end_date": d,
        }
    elif stream == "open_interest":
        kwargs = {
            **common,
            "date": d,
        }
    else:
        raise ValueError(stream)

    return dataframe_rows(method(**kwargs))


def provider_no_data_exception(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return (
        "nodata" in name
        or "no_data" in name
        or "no data" in msg
        or "no data found" in msg
    )


def fatal_direct_exception(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    fatal_terms = (
        "authentication", "permission", "invalidparam", "invalid param",
        "unauthorized", "unauthenticated", "invalid session id",
        "forbidden", "subscription", "entitlement",
    )
    return any(term in name or term in msg for term in fatal_terms)


def transient_backend_exception(exc: Exception) -> bool:
    msg = str(exc).lower()
    terms = (
        "internal server error",
        "statuscode.internal",
        "statuscode.unavailable",
        "temporarily unavailable",
        "deadline exceeded",
        "resource exhausted",
        "connection reset",
        "connection aborted",
        "connection closed",
        "too many requests",
        "rate limit",
    )
    return any(term in msg for term in terms)


class ThetaGlobalSessionError(RuntimeError):
    pass


class ThetaShardTransientError(RuntimeError):
    pass


def write_rows_zstd(rows, path: Path):
    import zstandard as zstd
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".partial")
    if partial.exists():
        partial.unlink()
    h = hashlib.sha256()
    count = 0
    with partial.open("wb") as raw_fh:
        with zstd.ZstdCompressor(level=6).stream_writer(raw_fh, closefd=False) as zw:
            for obj in rows:
                line = json.dumps(obj, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
                b = (line + "\n").encode("utf-8")
                h.update(b)
                zw.write(b)
                count += 1
    partial.replace(path)
    return count, h.hexdigest(), path.stat().st_size


def bootstrap_direct_clients(repo: Path, count: int):
    load_env_key(repo)
    from thetadata import ThetaClient

    base = ThetaClient(dataframe_type="pandas")
    required = [direct_method_name(s) for s in STREAMS]
    missing = [name for name in required if not hasattr(base, name)]
    if missing:
        relevant = sorted(
            name for name in dir(base)
            if name.startswith("option_") and ("quote" in name or "greeks" in name or "open_interest" in name)
        )
        raise RuntimeError(
            "ThetaData Python library direct-interface preflight failed. "
            f"missing_methods={missing}; relevant_methods={relevant[:100]}"
        )

    clients = [base]
    for _ in range(1, count):
        clients.append(
            ThetaClient(
                existing_authorized_client=base,
                dataframe_type="pandas",
            )
        )
    return clients


async def direct_python_probe(client, authority: Path):
    probe_root = authority / "manifests" / "direct_python_transport_probe"
    probe_root.mkdir(parents=True, exist_ok=True)
    session = {
        "date": "2026-06-15",
        "session_close_et": "16:00:00",
        "observation_time_et": "15:45:00.000",
    }
    results = {}
    for stream in STREAMS:
        path = probe_root / f"{stream}.ndjson.zst"
        rows = await asyncio.to_thread(
            direct_request_sync, client, stream, "SPY", session
        )
        if not rows:
            raise RuntimeError(
                f"ThetaData direct Python probe {stream} returned zero SPY rows."
            )
        row_count, raw_sha, compressed_bytes = await asyncio.to_thread(
            write_rows_zstd, rows, path
        )
        results[stream] = {
            "rows": row_count,
            "sha256_uncompressed_ndjson": raw_sha,
            "compressed_bytes": compressed_bytes,
            "path": str(path),
            "method": direct_method_name(stream),
        }
    payload = {
        "artifact_type": "signalforge_thetadata_direct_python_transport_probe",
        "version": VERSION,
        "interface": "thetadata_python_library_direct_grpc_no_terminal",
        "decision": "THETADATA_DIRECT_PYTHON_LIBRARY_TRANSPORT_PROVEN",
        "results": results,
    }
    (probe_root / "probe_summary.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    return payload


async def db_get_shard(conn, db_lock, shard_id):
    async with db_lock:
        row = conn.execute(
            "select status, receipt_path from shards where shard_id=?", (shard_id,)
        ).fetchone()
    return row


async def db_get_requests(conn, db_lock, symbol, dates):
    if not dates:
        return {}
    placeholders = ",".join("?" for _ in dates)
    args = [symbol, *dates]
    async with db_lock:
        rows = conn.execute(
            f"""select stream, quote_date, status, row_count, raw_sha256,
                       compressed_bytes, http_status, attempts, error
                from requests
                where symbol=? and quote_date in ({placeholders})""",
            args,
        ).fetchall()
    return {(r[0], r[1]): r[2:] for r in rows}


async def db_upsert_request(conn, db_lock, payload):
    async with db_lock:
        conn.execute("""
            insert into requests (
                stream,symbol,quote_date,shard_id,status,row_count,raw_sha256,
                compressed_bytes,http_status,attempts,error,completed_utc
            ) values (?,?,?,?,?,?,?,?,?,?,?,?)
            on conflict(stream,symbol,quote_date) do update set
                shard_id=excluded.shard_id,
                status=excluded.status,
                row_count=excluded.row_count,
                raw_sha256=excluded.raw_sha256,
                compressed_bytes=excluded.compressed_bytes,
                http_status=excluded.http_status,
                attempts=excluded.attempts,
                error=excluded.error,
                completed_utc=excluded.completed_utc
        """, (
            payload["stream"], payload["symbol"], payload["quote_date"],
            payload["shard_id"], payload["status"], payload["row_count"],
            payload.get("raw_sha256"), payload.get("compressed_bytes", 0),
            payload.get("http_status"), payload.get("attempts", 0),
            payload.get("error"), payload.get("completed_utc"),
        ))
        conn.commit()


async def db_complete_shard(conn, db_lock, shard_id, receipt):
    async with db_lock:
        conn.execute("""
            insert into shards(shard_id,status,completed_utc,receipt_path)
            values (?,?,?,?)
            on conflict(shard_id) do update set
                status=excluded.status,
                completed_utc=excluded.completed_utc,
                receipt_path=excluded.receipt_path
        """, (
            shard_id, "complete", datetime.utcnow().isoformat() + "Z", str(receipt)
        ))
        conn.commit()


async def fetch_one(direct_client, authority, stream, symbol, session, shard_id):
    d = session["date"]
    tmp = temp_data_path(authority, stream, symbol, d)
    tmp.parent.mkdir(parents=True, exist_ok=True)

    last_error = None
    for attempt in range(1, 11):
        try:
            rows = await asyncio.to_thread(
                direct_request_sync,
                direct_client,
                stream,
                symbol,
                session,
            )
            if not rows:
                if tmp.exists():
                    tmp.unlink()
                return {
                    "stream": stream,
                    "symbol": symbol,
                    "quote_date": d,
                    "shard_id": shard_id,
                    "status": "provider_no_data",
                    "row_count": 0,
                    "raw_sha256": None,
                    "compressed_bytes": 0,
                    "http_status": None,
                    "attempts": attempt,
                    "error": "direct_python_library_empty_dataframe",
                    "completed_utc": datetime.utcnow().isoformat() + "Z",
                }

            row_count, raw_sha, compressed_bytes = await asyncio.to_thread(
                write_rows_zstd, rows, tmp
            )
            return {
                "stream": stream,
                "symbol": symbol,
                "quote_date": d,
                "shard_id": shard_id,
                "status": "complete",
                "row_count": row_count,
                "raw_sha256": raw_sha,
                "compressed_bytes": compressed_bytes,
                "http_status": None,
                "attempts": attempt,
                "error": None,
                "completed_utc": datetime.utcnow().isoformat() + "Z",
            }

        except Exception as exc:
            if provider_no_data_exception(exc):
                if tmp.exists():
                    tmp.unlink()
                return {
                    "stream": stream,
                    "symbol": symbol,
                    "quote_date": d,
                    "shard_id": shard_id,
                    "status": "provider_no_data",
                    "row_count": 0,
                    "raw_sha256": None,
                    "compressed_bytes": 0,
                    "http_status": None,
                    "attempts": attempt,
                    "error": f"{type(exc).__name__}: {exc}",
                    "completed_utc": datetime.utcnow().isoformat() + "Z",
                }
            if fatal_direct_exception(exc):
                raise ThetaGlobalSessionError(
                    f"{stream} {symbol} {d} fatal ThetaData session/auth error: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc

            last_error = f"{type(exc).__name__}: {exc}"
            if attempt >= 10:
                break

            # Backend INTERNAL/UNAVAILABLE faults get a materially longer,
            # deterministic cooldown. Ordinary transient transport faults keep
            # a shorter bounded exponential backoff.
            if transient_backend_exception(exc):
                await asyncio.sleep(min(180, 15 * attempt))
            else:
                await asyncio.sleep(min(90, 2 ** attempt))

    raise ThetaShardTransientError(
        f"{stream} {symbol} {d} failed after retries: {last_error}"
    )


def concatenate_frames(paths: list[Path], out: Path):
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_suffix(out.suffix + ".partial")
    if partial.exists():
        partial.unlink()

    h = hashlib.sha256()
    total = 0
    with partial.open("wb") as dst:
        for p in paths:
            with p.open("rb") as src:
                while True:
                    chunk = src.read(8 * 1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
                    h.update(chunk)
                    total += len(chunk)
    partial.replace(out)
    return total, h.hexdigest()


async def finalize_shard(authority, shard, request_state):
    symbol = shard["symbol"]
    year = shard["year"]
    q = shard["quarter"]
    shard_id = shard["shard_id"]
    dates = [x["date"] for x in shard["sessions"]]

    outputs = {}
    for stream in STREAMS:
        frames = []
        total_rows = 0
        no_data = 0
        for d in dates:
            state = request_state[(stream, d)]
            status = state[0]
            row_count = int(state[1])
            total_rows += row_count
            if status == "provider_no_data":
                no_data += 1
                continue
            if status != "complete":
                raise RuntimeError(
                    f"Cannot finalize {shard_id}: {stream} {d} status={status}"
                )
            p = temp_data_path(authority, stream, symbol, d)
            if not p.exists():
                raise RuntimeError(
                    f"Cannot finalize {shard_id}: missing temp frame {p}"
                )
            frames.append(p)

        out = final_data_path(authority, stream, symbol, year, q)
        compressed_bytes, compressed_sha = concatenate_frames(frames, out)
        outputs[stream] = {
            "path": str(out),
            "row_count": total_rows,
            "provider_no_data_session_count": no_data,
            "compressed_bytes": compressed_bytes,
            "compressed_sha256": compressed_sha,
        }

    receipt = final_receipt_path(authority, shard_id)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "artifact_type": "signalforge_thetadata_greenfield_shard_receipt",
        "version": VERSION,
        "shard_id": shard_id,
        "symbol": symbol,
        "year": year,
        "quarter": q,
        "session_count": len(dates),
        "first_session": dates[0],
        "last_session": dates[-1],
        "outputs": outputs,
        "completed_utc": datetime.utcnow().isoformat() + "Z",
    }
    receipt.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # The quarter files are now authoritative; request temp frames can be removed.
    for stream in STREAMS:
        for d in dates:
            p = temp_data_path(authority, stream, symbol, d)
            if p.exists():
                p.unlink()

    return receipt, payload


async def process_shard(
    worker_id, direct_client, authority, shard, conn, db_lock, print_lock, counters
):
    shard_id = shard["shard_id"]
    row = await db_get_shard(conn, db_lock, shard_id)
    receipt_path = final_receipt_path(authority, shard_id)
    if row and row[0] == "complete" and receipt_path.exists():
        async with print_lock:
            counters["skipped_shards"] += 1
        return

    free_gib = shutil.disk_usage(authority).free / 1024**3
    if free_gib < HARD_FREE_GIB + RESERVE_GIB:
        raise RuntimeError(
            f"Disk safety stop before {shard_id}: free={free_gib:.2f} GiB, "
            f"required>{HARD_FREE_GIB + RESERVE_GIB:.2f} GiB."
        )

    symbol = shard["symbol"]
    dates = [x["date"] for x in shard["sessions"]]
    existing = await db_get_requests(conn, db_lock, symbol, dates)

    # Recover DB entries only when their temp frame still exists, unless they are
    # explicit provider_no_data.
    for session in shard["sessions"]:
        d = session["date"]
        for stream in STREAMS:
            state = existing.get((stream, d))
            valid = False
            if state:
                status = state[0]
                if status == "provider_no_data":
                    valid = True
                elif status == "complete" and temp_data_path(authority, stream, symbol, d).exists():
                    valid = True
            if valid:
                continue

            result = await fetch_one(
                direct_client, authority, stream, symbol, session, shard_id
            )
            await db_upsert_request(conn, db_lock, result)

    state = await db_get_requests(conn, db_lock, symbol, dates)

    receipt, payload = await finalize_shard(authority, shard, state)
    await db_complete_shard(conn, db_lock, shard_id, receipt)

    rows = {s: payload["outputs"][s]["row_count"] for s in STREAMS}
    no_data = {
        s: payload["outputs"][s]["provider_no_data_session_count"]
        for s in STREAMS
    }
    async with print_lock:
        counters["completed_shards"] += 1
        counters["rows_at_time_quote"] += rows["at_time_quote"]
        counters["rows_greeks_eod"] += rows["greeks_eod"]
        counters["rows_open_interest"] += rows["open_interest"]
        n = counters["resume_complete_shards"] + counters["completed_shards"]
        if counters["completed_shards"] <= 10 or n % 25 == 0:
            free_now = shutil.disk_usage(authority).free / 1024**3
            print(
                f"[{n:>4}/{counters['total_shards']}] worker={worker_id} new={counters['completed_shards']:,} "
                f"{shard_id:<18} "
                f"q={rows['at_time_quote']:,} g={rows['greeks_eod']:,} "
                f"oi={rows['open_interest']:,} "
                f"nodata={sum(no_data.values())} free={free_now:.1f}GiB",
                flush=True,
            )


async def worker_loop(
    worker_id, queue, direct_client, authority, conn, db_lock, print_lock, counters, stop
):
    while not stop.is_set():
        try:
            shard = queue.get_nowait()
        except asyncio.QueueEmpty:
            return
        try:
            await process_shard(
                worker_id, direct_client, authority, shard, conn, db_lock, print_lock, counters
            )
            async with print_lock:
                counters["consecutive_shard_failures"] = 0

        except ThetaGlobalSessionError as exc:
            # Authentication/session invalidation is systemic. Continuing would
            # only manufacture thousands of failures, so stop immediately.
            stop.set()
            async with print_lock:
                counters["global_failures"].append({
                    "worker": worker_id,
                    "shard_id": shard["shard_id"],
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })
                print(
                    f"GLOBAL SESSION STOP worker={worker_id} shard={shard['shard_id']}: "
                    f"{type(exc).__name__}: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
            raise

        except ThetaShardTransientError as exc:
            # A persistent provider INTERNAL error for one symbol/date is
            # shard-local. Preserve completed request frames for this quarter,
            # record the shard, and continue the rest of the universe. A later
            # run retries only incomplete shards.
            async with print_lock:
                counters["failed_shards"].append({
                    "worker": worker_id,
                    "shard_id": shard["shard_id"],
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })
                counters["consecutive_shard_failures"] += 1
                print(
                    f"SHARD DEFERRED worker={worker_id} shard={shard['shard_id']}: "
                    f"{exc}",
                    file=sys.stderr,
                    flush=True,
                )
                if counters["consecutive_shard_failures"] >= 8:
                    stop.set()
                    raise RuntimeError(
                        "Eight consecutive shard failures indicate a systemic "
                        "ThetaData/backend problem; stopping fail-closed."
                    ) from exc

        except Exception as exc:
            stop.set()
            async with print_lock:
                counters["global_failures"].append({
                    "worker": worker_id,
                    "shard_id": shard["shard_id"],
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                })
                print(
                    f"FATAL worker={worker_id} shard={shard['shard_id']}: "
                    f"{type(exc).__name__}: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
            raise
        finally:
            queue.task_done()


def export_status(conn, authority: Path, total_shards: int):
    complete_shards = conn.execute(
        "select count(*) from shards where status='complete'"
    ).fetchone()[0]
    req = conn.execute(
        """select status, count(*), coalesce(sum(row_count),0),
                  coalesce(sum(compressed_bytes),0)
           from requests group by status"""
    ).fetchall()
    by_status = {
        r[0]: {
            "request_count": r[1],
            "row_count": r[2],
            "temporary_compressed_bytes": r[3],
        }
        for r in req
    }
    raw_bytes = sum(p.stat().st_size for p in (authority / "raw").rglob("*.zst"))
    free_gib = shutil.disk_usage(authority).free / 1024**3

    return {
        "artifact_type": "signalforge_thetadata_greenfield_acquisition_status",
        "version": VERSION,
        "total_shards": total_shards,
        "complete_shards": complete_shards,
        "remaining_shards": total_shards - complete_shards,
        "request_status": by_status,
        "final_raw_compressed_gib": raw_bytes / 1024**3,
        "free_disk_gib": free_gib,
    }


async def run_acquisition(repo: Path, authority: Path, plan_only: bool):
    authority.mkdir(parents=True, exist_ok=True)

    symbols = freeze_symbols(repo, authority)
    sessions = freeze_calendar(authority)
    shards = build_shards(symbols, sessions, authority)
    projection = build_storage_projection(repo, len(symbols), len(sessions), authority)
    free_before, post_projection = ensure_disk(authority, projection)

    print()
    print("--- full ThetaData greenfield authority rebuild v1.5.71c ---")
    print(f"authority root:                         {authority}")
    print(f"symbols frozen:                         {len(symbols)}")
    print(f"trading sessions:                       {len(sessions)}")
    print(f"date range:                             {sessions[0]['date']} -> {sessions[-1]['date']}")
    print(f"symbol/date units:                      {len(symbols)*len(sessions):,}")
    print(f"quarter shards:                         {len(shards):,}")
    print(f"raw streams:                            {', '.join(STREAMS)}")
    print(f"normal quote observation:               15:45 ET")
    early = sum(1 for s in sessions if s["observation_time_et"] != "15:45:00.000")
    print(f"early-close sessions adjusted:          {early}")
    print(f"concurrent requests:                    {CONCURRENCY} (stability mode)")
    print(f"projected compressed size:              {projection['projected_total_gib']:.2f} GiB")
    print(f"free disk before:                       {free_before:.2f} GiB")
    print(f"post-projection after reserve:           {post_projection:.2f} GiB")
    print(f"hard free-space floor:                  {HARD_FREE_GIB:.2f} GiB")
    print()

    if plan_only:
        print("PLAN ONLY: no ThetaData historical requests were made.")
        return

    # Freeze manifests before any acquisition. From this point forward the old
    # v1.5.34 index is no longer required even for symbol names.
    direct_clients = bootstrap_direct_clients(repo, CONCURRENCY)
    probe = await direct_python_probe(direct_clients[0], authority)
    print("Direct Python-library/zstd probe:         PROVEN")
    for s in STREAMS:
        print(f"  {s:<35} rows={probe['results'][s]['rows']:,}")

    state_db = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = init_db(state_db)

    resume_complete_shards = conn.execute(
        "select count(*) from shards where status='complete'"
    ).fetchone()[0]

    print(
        f"resume baseline:                       "
        f"{resume_complete_shards:,} / {len(shards):,} complete "
        f"({resume_complete_shards / len(shards) * 100:.2f}%)"
    )

    db_lock = asyncio.Lock()
    print_lock = asyncio.Lock()
    stop = asyncio.Event()

    queue = asyncio.Queue()
    for shard in shards:
        await queue.put(shard)

    counters = {
        "total_shards": len(shards),
        "resume_complete_shards": resume_complete_shards,
        "completed_shards": 0,
        "skipped_shards": 0,
        "rows_at_time_quote": 0,
        "rows_greeks_eod": 0,
        "rows_open_interest": 0,
        "failed_shards": [],
        "global_failures": [],
        "consecutive_shard_failures": 0,
    }

    started = time.time()

    workers = [
        asyncio.create_task(
            worker_loop(
                i + 1, queue, direct_clients[i], authority, conn, db_lock,
                print_lock, counters, stop
            )
        )
        for i in range(CONCURRENCY)
    ]
    results = await asyncio.gather(*workers, return_exceptions=True)

    worker_failures = [r for r in results if isinstance(r, Exception)]
    shard_failures = list(counters["failed_shards"])
    global_failures = list(counters["global_failures"])
    failures = worker_failures + shard_failures + global_failures
    status = export_status(conn, authority, len(shards))

    status_path = authority / "manifests" / "acquisition_status_v1571.json"
    status_path.write_text(json.dumps(status, indent=2), encoding="utf-8")

    elapsed = time.time() - started
    final_summary = {
        **status,
        "elapsed_seconds_this_run": elapsed,
        "authority_root": str(authority),
        "state_db": str(state_db),
        "symbol_manifest": str(authority / "manifests" / "symbol_universe_v1571.json"),
        "calendar_manifest": str(authority / "manifests" / "trading_calendar_v1571.json"),
        "shard_manifest": str(authority / "manifests" / "shard_manifest_v1571.json"),
        "storage_projection": str(authority / "manifests" / "storage_projection_v1571.json"),
        "old_v1534_quote_index_required_after_symbol_freeze": False,
        "failure_count": len(failures),
        "deferred_shard_failure_count": len(shard_failures),
        "deferred_shard_failures": shard_failures,
        "global_failure_count": len(global_failures),
        "global_failures": global_failures,
        "decision": (
            "THETADATA_FULL_GREENFIELD_RAW_AUTHORITY_ACQUIRED"
            if status["complete_shards"] == len(shards) and not failures
            else "THETADATA_FULL_GREENFIELD_RAW_AUTHORITY_PARTIAL_RESUMABLE"
        ),
        "next_gate": (
            "NORMALIZE_THETADATA_RAW_LEDGERS_AND_REBUILD_DERIVED_EXECUTION_FEATURES"
            if status["complete_shards"] == len(shards) and not failures
            else "RERUN_SAME_V1571_COMMAND_TO_RESUME"
        ),
    }
    summary_path = authority / "manifests" / "full_acquisition_summary_v1571.json"
    summary_path.write_text(json.dumps(final_summary, indent=2), encoding="utf-8")

    conn.close()
    _ = direct_clients  # keep authenticated direct sessions alive through acquisition

    print()
    print("--- full ThetaData authority run compact ---")
    print(f"complete shards:                         {status['complete_shards']:,} / {len(shards):,}")
    print(f"remaining shards:                        {status['remaining_shards']:,}")
    print(f"final raw compressed:                    {status['final_raw_compressed_gib']:.2f} GiB")
    print(f"free disk:                               {status['free_disk_gib']:.2f} GiB")
    print(f"failures this run:                       {len(failures)}")
    print(f"decision:                                {final_summary['decision']}")
    print(f"next gate:                               {final_summary['next_gate']}")
    print(f"summary:                                 {summary_path}")

    if worker_failures:
        raise worker_failures[0]

    # Shard-local provider INTERNAL errors are intentionally resumable and do
    # not make the process itself crash. The compact summary tells the operator
    # to rerun the same authority command to pick up only incomplete shards.


def show_status(authority: Path):
    db = authority / "state" / "acquisition_state_v1571.sqlite"
    shard_manifest = authority / "manifests" / "shard_manifest_v1571.json"
    if not db.exists() or not shard_manifest.exists():
        print("No v1.5.71 acquisition state exists yet.")
        return

    total = len(json.loads(shard_manifest.read_text(encoding="utf-8"))["shards"])
    conn = sqlite3.connect(str(db))
    status = export_status(conn, authority, total)
    conn.close()

    print()
    print("--- ThetaData v1.5.71 acquisition status ---")
    print(f"complete shards:              {status['complete_shards']:,} / {total:,}")
    print(f"remaining shards:             {status['remaining_shards']:,}")
    print(f"final raw compressed:         {status['final_raw_compressed_gib']:.2f} GiB")
    print(f"free disk:                    {status['free_disk_gib']:.2f} GiB")
    for k, v in sorted(status["request_status"].items()):
        print(
            f"{k:<24} requests={v['request_count']:,} rows={v['row_count']:,}"
        )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--authority-root", required=True)
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--status-only", action="store_true")
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    authority = Path(args.authority_root).resolve()

    if args.status_only:
        show_status(authority)
        return

    asyncio.run(run_acquisition(repo, authority, args.plan_only))


if __name__ == "__main__":
    main()



