#!/usr/bin/env python3
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import datetime as dt
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import sqlite3
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import zstandard as zstd

VERSION = "1.5.75c"
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")
EXPECTED_SYMBOLS = 193
EXPECTED_SESSIONS = 1314
EXPECTED_UNITS = 253602
EXPECTED_STREAM_STATES = 760806
EXPECTED_SHARDS = 4246

FINAL_DECISION_READY = "RAW_AUTHORITY_READY_FOR_NORMALIZATION"
FINAL_DECISION_BLOCKED = "RAW_AUTHORITY_COMPLETENESS_BLOCKED"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--skip-raw-scan", action="store_true")
    return p.parse_args()


def load_runner(repo: Path):
    src = (
        repo / "tools" / "workflow" / "options"
        / "run_full_thetadata_greenfield_authority_v1571c_c4.py"
    )
    if not src.exists():
        raise RuntimeError(f"Required v1.5.71c runner missing: {src}")
    spec = importlib.util.spec_from_file_location("sf_v1571", src)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {src}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, src


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def norm_date(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        s = str(int(v))
        if len(s) == 8:
            try:
                return dt.datetime.strptime(s, "%Y%m%d").date().isoformat()
            except Exception:
                pass
    s = str(v).strip()
    if not s:
        return None
    if "T" in s:
        s = s.split("T", 1)[0]
    s = s.replace("/", "-")
    if len(s) >= 10:
        try:
            return dt.date.fromisoformat(s[:10]).isoformat()
        except Exception:
            pass
    if len(s) == 8 and s.isdigit():
        try:
            return dt.datetime.strptime(s, "%Y%m%d").date().isoformat()
        except Exception:
            pass
    return None


def row_date(row: dict[str, Any]) -> str | None:
    # v1.5.71 final ledgers are provider-faithful. Their observation date is
    # encoded in `timestamp`; it is not injected as a normalized `date` field.
    for k in (
        "date", "quote_date", "trade_date", "observation_date",
        "report_date", "as_of_date", "timestamp_date", "timestamp"
    ):
        if k in row:
            d = norm_date(row.get(k))
            if d:
                return d
    return None


def parse_timestamp(row: dict[str, Any]) -> dt.datetime | None:
    value = row.get("timestamp")
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value
    s = str(value).strip()
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def timestamp_ms_of_day(ts: dt.datetime) -> int:
    return int(
        (
            ts.hour * 3600
            + ts.minute * 60
            + ts.second
        ) * 1000
        + ts.microsecond / 1000
    )


def expiration(row: dict[str, Any]) -> str | None:
    for k in ("expiration", "expiration_date", "expiry", "expiry_date"):
        if k in row:
            d = norm_date(row.get(k))
            if d:
                return d
    return None


def strike(row: dict[str, Any]) -> str | None:
    for k in ("strike", "strike_price"):
        if k in row and row.get(k) not in (None, ""):
            try:
                f = float(row[k])
                if not math.isfinite(f) or f <= 0:
                    return None
                return format(f, ".8f").rstrip("0").rstrip(".")
            except Exception:
                return None
    return None


def right(row: dict[str, Any]) -> str | None:
    for k in ("right", "option_right", "type"):
        if k in row and row.get(k) not in (None, ""):
            s = str(row[k]).strip().lower()
            if s in ("c", "call"):
                return "call"
            if s in ("p", "put"):
                return "put"
            return None
    return None


def row_symbol(row: dict[str, Any], fallback: str | None = None) -> str | None:
    for k in ("symbol", "underlying", "root", "underlying_symbol"):
        if k in row and row.get(k):
            return str(row[k]).strip().upper()
    return fallback


def contract_key(row: dict[str, Any], fallback_symbol: str | None = None):
    s = row_symbol(row, fallback_symbol)
    d = row_date(row)
    e = expiration(row)
    k = strike(row)
    r = right(row)
    if not all((s, d, e, k, r)):
        return None
    return (s, d, e, k, r)


def quarter_of_date(d: str) -> str:
    x = dt.date.fromisoformat(d)
    return f"{x.year}Q{((x.month - 1) // 3) + 1}"


def expected_quote_ms(observation_time: str) -> int | None:
    try:
        s = observation_time.strip()
        hh, mm, ss = s.split(":")
        sec = float(ss)
        return int((int(hh) * 3600 + int(mm) * 60 + sec) * 1000)
    except Exception:
        return None


def extract_ms_of_day(row: dict[str, Any]) -> int | None:
    for k in ("ms_of_day", "millis_of_day", "milliseconds_of_day"):
        if k in row and row[k] not in (None, ""):
            try:
                return int(row[k])
            except Exception:
                return None
    for k in ("time", "quote_time", "time_of_day"):
        if k in row and row[k]:
            v = str(row[k]).strip()
            try:
                hh, mm, ss = v.split(":")
                return int((int(hh) * 3600 + int(mm) * 60 + float(ss)) * 1000)
            except Exception:
                pass
    return None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(8 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def recursively_find(obj: Any, predicate, path=()):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = path + (str(k),)
            if predicate(k, v, p):
                out.append((p, v))
            out.extend(recursively_find(v, predicate, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.extend(recursively_find(v, predicate, path + (str(i),)))
    return out


def receipt_stream_meta(receipt: dict[str, Any], stream: str):
    # Prefer a direct stream object.
    candidates = []
    for p, v in recursively_find(
        receipt,
        lambda k, v, p: str(k) == stream and isinstance(v, dict)
    ):
        candidates.append(v)

    # Also accept dicts whose path value contains the stream name.
    for p, v in recursively_find(
        receipt,
        lambda k, v, p: isinstance(v, dict)
    ):
        if isinstance(v, dict):
            vals = " ".join(str(x) for x in v.values() if isinstance(x, (str, Path)))
            if stream in vals:
                candidates.append(v)

    def score(d):
        keys = set(d)
        return (
            4 * any("path" in k.lower() for k in keys)
            + 4 * any("sha" in k.lower() for k in keys)
            + 3 * any("row" in k.lower() and "count" in k.lower() for k in keys)
            + 2 * any("byte" in k.lower() for k in keys)
        )

    if not candidates:
        return None
    return max(candidates, key=score)


def meta_path(meta: dict[str, Any] | None, authority: Path) -> Path | None:
    if not meta:
        return None
    for k, v in meta.items():
        if "path" in str(k).lower() and isinstance(v, str) and v:
            p = Path(v)
            if not p.is_absolute():
                p = authority / p
            return p
    return None


def meta_row_count(meta: dict[str, Any] | None) -> int | None:
    if not meta:
        return None
    for k, v in meta.items():
        kl = str(k).lower()
        if "row" in kl and "count" in kl:
            try:
                return int(v)
            except Exception:
                pass
    return None


def meta_compressed_sha(meta: dict[str, Any] | None) -> str | None:
    if not meta:
        return None
    for k, v in meta.items():
        if (
            str(k).lower() == "compressed_sha256"
            and isinstance(v, str)
            and re.fullmatch(r"[0-9a-fA-F]{64}", v)
        ):
            return v.lower()
    return None


def meta_compressed_bytes(meta: dict[str, Any] | None) -> int | None:
    if not meta:
        return None
    for k, v in meta.items():
        if str(k).lower() == "compressed_bytes":
            try:
                return int(v)
            except Exception:
                return None
    return None


def discover_final_stream_files(authority: Path, expected_shard_ids: set[str]):
    found: dict[str, dict[str, Path]] = {sid: {} for sid in expected_shard_ids}
    orphan = []
    all_zst = []

    raw_root = authority / "raw"
    if not raw_root.exists():
        return found, orphan, all_zst

    expected_lookup = {sid.upper(): sid for sid in expected_shard_ids}

    for p in raw_root.rglob("*.zst"):
        all_zst.append(p)

        stream = next((s for s in STREAMS if s in p.parts), None)
        if not stream:
            orphan.append(str(p))
            continue

        symbol = None
        year = None
        quarter = None

        for part in p.parts:
            if part.startswith("symbol="):
                symbol = part.split("=", 1)[1]
            elif part.startswith("year="):
                year = part.split("=", 1)[1]

        m = re.search(r"q=([1-4])", p.name)
        if m:
            quarter = m.group(1)

        if not (symbol and year and quarter):
            orphan.append(str(p))
            continue

        candidate = f"{symbol}_{year}Q{quarter}".upper()
        sid = expected_lookup.get(candidate)
        if not sid:
            orphan.append(str(p))
            continue

        if stream in found[sid]:
            orphan.append(str(p))
        else:
            found[sid][stream] = p

    return found, orphan, all_zst


def open_ndjson_zst(path: Path):
    raw = path.open("rb")
    dctx = zstd.ZstdDecompressor()
    reader = dctx.stream_reader(raw)
    text = io.TextIOWrapper(reader, encoding="utf-8")
    return raw, reader, text


def scan_stream_file(
    path: Path,
    stream: str,
    symbol: str,
    expected_dates: set[str],
    expected_quote_ms_by_date: dict[str, int],
    expected_request_counts: dict[str, int],
):
    compressed_sha256 = sha256_file(path)
    compressed_bytes = path.stat().st_size

    row_count = 0
    invalid_json = 0
    malformed_contract = 0
    duplicate_contract = 0
    expiration_before_date = 0
    date_outside_expected = 0
    symbol_mismatch = 0
    timestamp_violations = 0
    timestamp_observed = 0
    quote_after_cutoff = 0
    right_counts = collections.Counter()
    date_counts = collections.Counter()
    keys_by_date: dict[str, set[tuple]] = collections.defaultdict(set)

    raw = path.open("rb")
    try:
        dctx = zstd.ZstdDecompressor()
        with dctx.stream_reader(raw) as reader:
            buf = io.BufferedReader(reader, buffer_size=1024 * 1024)
            while True:
                b = buf.readline()
                if not b:
                    break
                if not b.strip():
                    continue
                row_count += 1
                try:
                    row = json.loads(b)
                except Exception:
                    invalid_json += 1
                    continue

                ts = parse_timestamp(row)
                d = row_date(row)
                e = expiration(row)
                k = contract_key(row, symbol)
                rr = right(row)

                if ts is None:
                    timestamp_violations += 1

                if rr:
                    right_counts[rr] += 1

                if d:
                    date_counts[d] += 1
                    if d not in expected_dates:
                        date_outside_expected += 1
                else:
                    malformed_contract += 1

                rs = row_symbol(row, symbol)
                if rs and rs != symbol:
                    symbol_mismatch += 1

                if not k:
                    malformed_contract += 1
                elif d:
                    if k in keys_by_date[d]:
                        duplicate_contract += 1
                    else:
                        keys_by_date[d].add(k)

                if d and e:
                    try:
                        if dt.date.fromisoformat(e) < dt.date.fromisoformat(d):
                            expiration_before_date += 1
                    except Exception:
                        malformed_contract += 1

                # At-time quote returns the latest quote AT OR BEFORE the
                # requested observation checkpoint. Exact 15:45 timestamps are
                # neither required nor expected.
                if stream == "at_time_quote" and d and ts is not None:
                    timestamp_observed += 1
                    cutoff = expected_quote_ms_by_date.get(d)
                    if cutoff is not None and timestamp_ms_of_day(ts) > cutoff:
                        quote_after_cutoff += 1
                        timestamp_violations += 1
    finally:
        raw.close()

    request_row_count_mismatches = []
    for d, expected in expected_request_counts.items():
        observed = int(date_counts.get(d, 0))
        if observed != int(expected):
            request_row_count_mismatches.append({
                "quote_date": d,
                "expected_request_row_count": int(expected),
                "observed_final_row_count": observed,
            })

    unexpected_raw_dates = sorted(
        d for d in date_counts if d not in expected_request_counts
    )
    for d in unexpected_raw_dates:
        request_row_count_mismatches.append({
            "quote_date": d,
            "expected_request_row_count": None,
            "observed_final_row_count": int(date_counts[d]),
        })

    return {
        "path": str(path),
        "stream": stream,
        "row_count": row_count,
        "compressed_sha256": compressed_sha256,
        "compressed_bytes": compressed_bytes,
        "invalid_json": invalid_json,
        "malformed_contract": malformed_contract,
        "duplicate_contract": duplicate_contract,
        "expiration_before_date": expiration_before_date,
        "date_outside_expected": date_outside_expected,
        "symbol_mismatch": symbol_mismatch,
        "timestamp_violations": timestamp_violations,
        "timestamp_observed": timestamp_observed,
        "quote_after_cutoff": quote_after_cutoff,
        "right_counts": dict(right_counts),
        "date_counts": dict(date_counts),
        "request_row_count_mismatches": request_row_count_mismatches,
        "keys_by_date": {d: list(v) for d, v in keys_by_date.items()},
    }


def scan_shard_task(task):
    (
        shard_id, symbol, files, receipt_path, expected_dates,
        expected_quote_ms_by_date, receipt_meta_by_stream,
        request_counts_by_stream_date,
    ) = task

    out = {
        "shard_id": shard_id,
        "symbol": symbol,
        "receipt_path": str(receipt_path),
        "streams": {},
        "topology": collections.Counter(),
        "date_stream_counts": {},
        "errors": [],
    }

    sets_by_stream_date = {}
    for stream in STREAMS:
        p = files.get(stream)
        if not p:
            out["errors"].append(f"missing_final_stream_file:{stream}")
            continue
        try:
            s = scan_stream_file(
                p,
                stream,
                symbol,
                expected_dates,
                expected_quote_ms_by_date,
                request_counts_by_stream_date.get(stream, {}),
            )
            meta = receipt_meta_by_stream.get(stream)
            s["receipt_expected_row_count"] = meta_row_count(meta)
            s["receipt_expected_compressed_sha256"] = meta_compressed_sha(meta)
            s["receipt_expected_compressed_bytes"] = meta_compressed_bytes(meta)
            s["receipt_row_count_match"] = (
                s["receipt_expected_row_count"] is not None
                and s["receipt_expected_row_count"] == s["row_count"]
            )
            s["receipt_compressed_sha_match"] = (
                s["receipt_expected_compressed_sha256"] is not None
                and s["receipt_expected_compressed_sha256"] == s["compressed_sha256"]
            )
            s["receipt_compressed_bytes_match"] = (
                s["receipt_expected_compressed_bytes"] is not None
                and s["receipt_expected_compressed_bytes"] == s["compressed_bytes"]
            )

            out["streams"][stream] = {
                k: v for k, v in s.items() if k != "keys_by_date"
            }
            sets_by_stream_date[stream] = {
                d: set(tuple(x) for x in vals)
                for d, vals in s["keys_by_date"].items()
            }
            for d, n in s["date_counts"].items():
                out["date_stream_counts"].setdefault(d, {})[stream] = n
        except Exception as exc:
            out["errors"].append(
                f"scan_failed:{stream}:{type(exc).__name__}:{exc}"
            )

    all_dates = set()
    for m in sets_by_stream_date.values():
        all_dates.update(m)

    for d in all_dates:
        q = sets_by_stream_date.get("at_time_quote", {}).get(d, set())
        g = sets_by_stream_date.get("greeks_eod", {}).get(d, set())
        oi = sets_by_stream_date.get("open_interest", {}).get(d, set())
        universe = q | g | oi
        for key in universe:
            mask = (
                ("Q" if key in q else "")
                + ("G" if key in g else "")
                + ("O" if key in oi else "")
            )
            out["topology"][mask] += 1

    out["topology"] = dict(out["topology"])
    return out


def detect_chain_collapses(date_counts_by_symbol_stream, calendar_dates):
    idx = {d: i for i, d in enumerate(calendar_dates)}
    anomalies = []
    for (symbol, stream), counts in date_counts_by_symbol_stream.items():
        seq = [(idx[d], d, n) for d, n in counts.items() if d in idx and n > 0]
        seq.sort()
        if len(seq) < 8:
            continue
        count_by_idx = {i: n for i, _, n in seq}
        date_by_idx = {i: d for i, d, _ in seq}
        for i, d, n in seq:
            neighbors = []
            for j in range(max(0, i - 5), min(len(calendar_dates), i + 6)):
                if j == i:
                    continue
                if j in count_by_idx:
                    neighbors.append(count_by_idx[j])
            if len(neighbors) < 4:
                continue
            med = statistics.median(neighbors)
            if med >= 40 and n <= max(5, med * 0.20):
                prev_n = count_by_idx.get(i - 1)
                next_n = count_by_idx.get(i + 1)
                # Require local confirmation on at least one side; this avoids
                # treating gradual listing/delisting transitions as collapses.
                side_confirm = (
                    (prev_n is not None and prev_n >= max(20, n * 3))
                    or (next_n is not None and next_n >= max(20, n * 3))
                )
                if side_confirm:
                    anomalies.append({
                        "symbol": symbol,
                        "stream": stream,
                        "date": d,
                        "row_count": n,
                        "local_median": med,
                        "fraction_of_local_median": n / med if med else None,
                        "previous_count": prev_n,
                        "next_count": next_n,
                    })
    return anomalies


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        keys = []
        seen = set()
        for r in rows:
            for k in r:
                if k not in seen:
                    seen.add(k)
                    keys.append(k)
        fieldnames = keys or ["empty"]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        if rows:
            w.writerows(rows)


def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()
    workers = max(1, min(int(a.workers), 8))

    mod, runner_path = load_runner(repo)

    symbol_manifest = authority / "manifests" / "symbol_universe_v1571.json"
    calendar_manifest = authority / "manifests" / "trading_calendar_v1571.json"
    shard_manifest = authority / "manifests" / "shard_manifest_v1571.json"
    acquisition_summary = authority / "manifests" / "full_acquisition_summary_v1571.json"
    state_db = authority / "state" / "acquisition_state_v1571.sqlite"

    for p in (
        symbol_manifest, calendar_manifest, shard_manifest,
        acquisition_summary, state_db
    ):
        if not p.exists():
            raise RuntimeError(f"Required authority component missing: {p}")

    symbols_payload = load_json(symbol_manifest)
    calendar_payload = load_json(calendar_manifest)
    shard_payload = load_json(shard_manifest)
    acquired = load_json(acquisition_summary)

    symbols = [str(x).upper() for x in symbols_payload["symbols"]]
    sessions = list(calendar_payload["sessions"])
    calendar_dates = [str(x["date"]) for x in sessions]
    expected_date_set = set(calendar_dates)
    expected_quote_ms_by_date = {
        str(x["date"]): expected_quote_ms(str(x["observation_time_et"]))
        for x in sessions
    }

    shards = shard_payload["shards"] if isinstance(shard_payload, dict) else shard_payload
    expected_shard_ids = {str(x["shard_id"]) for x in shards}
    shard_by_id = {str(x["shard_id"]): x for x in shards}

    out_dir = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_completeness_certification_v1575c"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\n--- ThetaData RAW authority completeness certification v1.5.75c ---")
    print(f"authority:                    {authority}")
    print(f"symbols:                      {len(symbols):,}")
    print(f"sessions:                     {len(sessions):,}")
    print(f"expected symbol/date units:   {len(symbols) * len(sessions):,}")
    print(f"expected stream states:       {len(symbols) * len(sessions) * 3:,}")
    print(f"manifest shards:              {len(shards):,}")
    print(f"raw scan workers:             {workers}")
    print(f"authority mutation:           NONE")
    print(f"normalization:                NOT STARTED")

    blockers = []
    warnings = []

    # Freeze/manifest checks.
    if len(symbols) != EXPECTED_SYMBOLS:
        blockers.append(f"symbol_count:{len(symbols)}!=193")
    if len(set(symbols)) != len(symbols):
        blockers.append("duplicate_symbols_in_manifest")
    if "GLDM" in set(symbols):
        blockers.append("GLDM_present_in_accepted_research_universe")
    if len(sessions) != EXPECTED_SESSIONS:
        blockers.append(f"session_count:{len(sessions)}!=1314")
    if len(set(calendar_dates)) != len(calendar_dates):
        blockers.append("duplicate_calendar_dates")
    if calendar_dates != sorted(calendar_dates):
        blockers.append("calendar_not_strictly_sorted")
    if len(shards) != EXPECTED_SHARDS:
        blockers.append(f"shard_count:{len(shards)}!=4246")
    if len(expected_shard_ids) != len(shards):
        blockers.append("duplicate_shard_ids")

    # Validate shard manifest references.
    expected_units_from_shards = 0
    shard_calendar_violations = 0
    shard_symbol_violations = 0
    for s in shards:
        sym = str(s.get("symbol", "")).upper()
        if sym not in set(symbols):
            shard_symbol_violations += 1
        dates = list(s.get("dates") or [])
        expected_units_from_shards += len(dates)
        for d in dates:
            if d not in expected_date_set:
                shard_calendar_violations += 1
    if shard_symbol_violations:
        blockers.append(f"shard_symbol_violations:{shard_symbol_violations}")
    if shard_calendar_violations:
        blockers.append(f"shard_calendar_violations:{shard_calendar_violations}")

    # SQLite state classification.
    conn = sqlite3.connect(str(state_db))
    conn.row_factory = sqlite3.Row

    request_rows = conn.execute(
        "select stream,symbol,quote_date,shard_id,status,row_count,raw_sha256,"
        "compressed_bytes,http_status,attempts,error,completed_utc from requests"
    ).fetchall()
    shard_state_rows = conn.execute(
        "select shard_id,status,completed_utc,receipt_path from shards"
    ).fetchall()

    request_counts_by_shard_stream = collections.defaultdict(dict)
    for r in request_rows:
        request_counts_by_shard_stream[
            (str(r["shard_id"]), str(r["stream"]))
        ][str(r["quote_date"])] = int(r["row_count"] or 0)

    request_status = collections.Counter(str(r["status"]) for r in request_rows)
    request_stream_status = collections.Counter(
        (str(r["stream"]), str(r["status"])) for r in request_rows
    )
    request_key_count = len({
        (str(r["stream"]), str(r["symbol"]).upper(), str(r["quote_date"]))
        for r in request_rows
    })

    expected_request_keys = {
        (stream, symbol, date_)
        for stream in STREAMS
        for symbol in symbols
        for date_ in calendar_dates
    }
    observed_request_keys = {
        (str(r["stream"]), str(r["symbol"]).upper(), str(r["quote_date"]))
        for r in request_rows
    }
    missing_request_keys = expected_request_keys - observed_request_keys
    extra_request_keys = observed_request_keys - expected_request_keys

    terminal_statuses = {"complete", "provider_no_data"}
    unresolved_states = [
        dict(r) for r in request_rows if str(r["status"]) not in terminal_statuses
    ]

    if missing_request_keys:
        blockers.append(f"missing_stream_states:{len(missing_request_keys)}")
    if extra_request_keys:
        blockers.append(f"extra_stream_states:{len(extra_request_keys)}")
    if unresolved_states:
        blockers.append(f"unresolved_request_states:{len(unresolved_states)}")

    # Provider-no-data topology.
    provider_no_data_rows = [
        dict(r) for r in request_rows if str(r["status"]) == "provider_no_data"
    ]
    nodata_by_symbol_stream = collections.Counter(
        (str(r["symbol"]).upper(), str(r["stream"])) for r in provider_no_data_rows
    )
    nodata_by_date_stream = collections.Counter(
        (str(r["quote_date"]), str(r["stream"])) for r in provider_no_data_rows
    )

    # Shard state + receipts.
    shard_state = {str(r["shard_id"]): r for r in shard_state_rows}
    incomplete_shards = []
    missing_receipts = []
    invalid_receipts = []
    receipt_payloads = {}

    for sid in sorted(expected_shard_ids):
        r = shard_state.get(sid)
        if not r or str(r["status"]) != "complete":
            incomplete_shards.append(sid)
            continue
        rp = Path(str(r["receipt_path"])) if r["receipt_path"] else None
        if rp and not rp.is_absolute():
            rp = authority / rp
        if not rp or not rp.exists():
            missing_receipts.append(sid)
            continue
        try:
            receipt_payloads[sid] = (rp, load_json(rp))
        except Exception as exc:
            invalid_receipts.append({
                "shard_id": sid,
                "receipt_path": str(rp),
                "error": f"{type(exc).__name__}: {exc}",
            })

    if incomplete_shards:
        blockers.append(f"incomplete_shards:{len(incomplete_shards)}")
    if missing_receipts:
        blockers.append(f"missing_receipts:{len(missing_receipts)}")
    if invalid_receipts:
        blockers.append(f"invalid_receipts:{len(invalid_receipts)}")

    # Discover finalized ledgers physically.
    discovered, orphan_zst, all_final_zst = discover_final_stream_files(
        authority, expected_shard_ids
    )
    missing_final_files = []
    duplicate_or_orphan_final_files = list(orphan_zst)
    for sid in sorted(expected_shard_ids):
        for stream in STREAMS:
            if stream not in discovered.get(sid, {}):
                # Fallback: receipt may carry a path that our directory heuristic
                # could not infer.
                rp_rec = receipt_payloads.get(sid)
                if rp_rec:
                    meta = receipt_stream_meta(rp_rec[1], stream)
                    mp = meta_path(meta, authority)
                    if mp and mp.exists():
                        discovered[sid][stream] = mp
                        continue
                missing_final_files.append({
                    "shard_id": sid, "stream": stream
                })

    if missing_final_files:
        blockers.append(f"missing_physical_stream_files:{len(missing_final_files)}")
    if duplicate_or_orphan_final_files:
        warnings.append(
            f"orphan_or_duplicate_final_zst:{len(duplicate_or_orphan_final_files)}"
        )

    physical_expected_file_count = EXPECTED_SHARDS * 3
    physical_observed_stream_file_count = sum(
        len(v) for v in discovered.values()
    )

    # Acquisition summary must already be acquired.
    if acquired.get("decision") != "THETADATA_FULL_GREENFIELD_RAW_AUTHORITY_ACQUIRED":
        blockers.append(
            "full_acquisition_summary_not_acquired:"
            + str(acquired.get("decision"))
        )

    raw_scan_summary = {
        "performed": not a.skip_raw_scan,
        "shards_scanned": 0,
        "stream_files_scanned": 0,
    }
    shard_scan_results = []
    topology = collections.Counter()
    date_counts_by_symbol_stream: dict[tuple[str, str], dict[str, int]] = collections.defaultdict(dict)
    scan_errors = []
    receipt_row_mismatches = []
    receipt_hash_mismatches = []
    receipt_byte_mismatches = []
    request_row_count_mismatches = []
    physical_integrity_rows = []
    receipt_metadata_missing = []
    duplicate_contract_keys = 0
    malformed_contract_rows = 0
    expiration_before_date = 0
    date_outside_expected = 0
    symbol_mismatches = 0
    invalid_json_rows = 0
    timestamp_violations = 0
    quote_timestamp_rows_observed = 0

    if not a.skip_raw_scan and not missing_final_files:
        tasks = []
        for sid in sorted(expected_shard_ids):
            shard = shard_by_id[sid]
            symbol = str(shard["symbol"]).upper()
            rp, receipt = receipt_payloads[sid]
            meta_by_stream = {
                stream: receipt_stream_meta(receipt, stream)
                for stream in STREAMS
            }
            tasks.append((
                sid,
                symbol,
                discovered[sid],
                rp,
                expected_date_set,
                expected_quote_ms_by_date,
                meta_by_stream,
                {
                    stream: request_counts_by_shard_stream.get((sid, stream), {})
                    for stream in STREAMS
                },
            ))

        started = time.time()
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            futures = {
                ex.submit(scan_shard_task, task): task[0]
                for task in tasks
            }
            done = 0
            for fut in concurrent.futures.as_completed(futures):
                sid = futures[fut]
                done += 1
                try:
                    r = fut.result()
                    shard_scan_results.append(r)
                    for k, v in r["topology"].items():
                        topology[k] += int(v)
                    if r["errors"]:
                        scan_errors.extend({
                            "shard_id": sid, "error": e
                        } for e in r["errors"])

                    for stream, s in r["streams"].items():
                        raw_scan_summary["stream_files_scanned"] += 1
                        duplicate_contract_keys += int(s["duplicate_contract"])
                        malformed_contract_rows += int(s["malformed_contract"])
                        expiration_before_date += int(s["expiration_before_date"])
                        date_outside_expected += int(s["date_outside_expected"])
                        symbol_mismatches += int(s["symbol_mismatch"])
                        invalid_json_rows += int(s["invalid_json"])
                        timestamp_violations += int(s["timestamp_violations"])
                        quote_timestamp_rows_observed += int(s["timestamp_observed"])

                        if s["receipt_expected_row_count"] is None:
                            receipt_metadata_missing.append({
                                "shard_id": sid, "stream": stream,
                                "field": "row_count"
                            })
                        elif not s["receipt_row_count_match"]:
                            receipt_row_mismatches.append({
                                "shard_id": sid, "stream": stream,
                                "expected": s["receipt_expected_row_count"],
                                "observed": s["row_count"],
                            })

                        if s["receipt_expected_compressed_sha256"] is None:
                            receipt_metadata_missing.append({
                                "shard_id": sid, "stream": stream,
                                "field": "compressed_sha256"
                            })
                        elif not s["receipt_compressed_sha_match"]:
                            receipt_hash_mismatches.append({
                                "shard_id": sid, "stream": stream,
                                "expected": s["receipt_expected_compressed_sha256"],
                                "observed": s["compressed_sha256"],
                            })

                        if s["receipt_expected_compressed_bytes"] is None:
                            receipt_metadata_missing.append({
                                "shard_id": sid, "stream": stream,
                                "field": "compressed_bytes"
                            })
                        elif not s["receipt_compressed_bytes_match"]:
                            receipt_byte_mismatches.append({
                                "shard_id": sid, "stream": stream,
                                "expected": s["receipt_expected_compressed_bytes"],
                                "observed": s["compressed_bytes"],
                            })

                        for mm in s["request_row_count_mismatches"]:
                            request_row_count_mismatches.append({
                                "shard_id": sid,
                                "symbol": r["symbol"],
                                "stream": stream,
                                **mm,
                            })

                        physical_integrity_rows.append({
                            "shard_id": sid,
                            "symbol": r["symbol"],
                            "stream": stream,
                            "path": s["path"],
                            "row_count": s["row_count"],
                            "compressed_bytes": s["compressed_bytes"],
                            "compressed_sha256": s["compressed_sha256"],
                            "receipt_row_count": s["receipt_expected_row_count"],
                            "receipt_compressed_bytes": s["receipt_expected_compressed_bytes"],
                            "receipt_compressed_sha256": s["receipt_expected_compressed_sha256"],
                            "row_count_match": s["receipt_row_count_match"],
                            "compressed_bytes_match": s["receipt_compressed_bytes_match"],
                            "compressed_sha_match": s["receipt_compressed_sha_match"],
                        })

                    for d, m in r["date_stream_counts"].items():
                        for stream, n in m.items():
                            date_counts_by_symbol_stream[(r["symbol"], stream)][d] = int(n)

                    raw_scan_summary["shards_scanned"] += 1
                except Exception as exc:
                    scan_errors.append({
                        "shard_id": sid,
                        "error": f"{type(exc).__name__}: {exc}",
                    })

                if done <= 10 or done % 100 == 0:
                    elapsed = max(time.time() - started, 0.001)
                    rate = done / elapsed * 3600
                    print(
                        f"[RAW CERT {done:>4}/{len(tasks)}] "
                        f"rate={rate:,.0f} shards/hour "
                        f"errors={len(scan_errors)}",
                        flush=True,
                    )

        if scan_errors:
            blockers.append(f"raw_scan_errors:{len(scan_errors)}")
        if receipt_row_mismatches:
            blockers.append(f"receipt_row_count_mismatches:{len(receipt_row_mismatches)}")
        if receipt_hash_mismatches:
            blockers.append(f"checksum_failures:{len(receipt_hash_mismatches)}")
        if receipt_byte_mismatches:
            blockers.append(f"compressed_byte_mismatches:{len(receipt_byte_mismatches)}")
        if request_row_count_mismatches:
            blockers.append(
                f"request_to_final_row_count_mismatches:{len(request_row_count_mismatches)}"
            )
        if receipt_metadata_missing:
            blockers.append(
                f"receipt_integrity_metadata_missing:{len(receipt_metadata_missing)}"
            )
        if duplicate_contract_keys:
            blockers.append(f"duplicate_contract_keys:{duplicate_contract_keys}")
        if malformed_contract_rows:
            blockers.append(f"malformed_contract_rows:{malformed_contract_rows}")
        if expiration_before_date:
            blockers.append(f"expiration_before_observation_date:{expiration_before_date}")
        if date_outside_expected:
            blockers.append(f"raw_calendar_violations:{date_outside_expected}")
        if symbol_mismatches:
            blockers.append(f"raw_symbol_mismatches:{symbol_mismatches}")
        if invalid_json_rows:
            blockers.append(f"invalid_json_rows:{invalid_json_rows}")
        if timestamp_violations:
            blockers.append(f"quote_timestamp_violations:{timestamp_violations}")

    # Chain collapse detection requires raw scan.
    chain_anomalies = []
    if date_counts_by_symbol_stream:
        chain_anomalies = detect_chain_collapses(
            date_counts_by_symbol_stream, calendar_dates
        )
        if chain_anomalies:
            blockers.append(
                f"unexplained_chain_collapses:{len(chain_anomalies)}"
            )

    # Provider-no-data clusters: a terminal classification, but long runs are
    # not silently accepted.
    nodata_clusters = []
    by_symbol_stream_dates = collections.defaultdict(list)
    for r in provider_no_data_rows:
        by_symbol_stream_dates[
            (str(r["symbol"]).upper(), str(r["stream"]))
        ].append(str(r["quote_date"]))
    calendar_idx = {d: i for i, d in enumerate(calendar_dates)}
    for (symbol, stream), dates in by_symbol_stream_dates.items():
        ii = sorted(calendar_idx[d] for d in dates if d in calendar_idx)
        run = []
        last = None
        for x in ii:
            if last is None or x == last + 1:
                run.append(x)
            else:
                if len(run) >= 3:
                    nodata_clusters.append({
                        "symbol": symbol, "stream": stream,
                        "start_date": calendar_dates[run[0]],
                        "end_date": calendar_dates[run[-1]],
                        "consecutive_sessions": len(run),
                    })
                run = [x]
            last = x
        if len(run) >= 3:
            nodata_clusters.append({
                "symbol": symbol, "stream": stream,
                "start_date": calendar_dates[run[0]],
                "end_date": calendar_dates[run[-1]],
                "consecutive_sessions": len(run),
            })
    # Classify cluster topology. Long history-boundary gaps can be explicit
    # structural exceptions when they are corroborated across at least two
    # streams for the same symbol. Interior gaps remain hard blockers.
    for c in nodata_clusters:
        if c["start_date"] == calendar_dates[0]:
            c["topology_class"] = "history_prefix"
        elif c["end_date"] == calendar_dates[-1]:
            c["topology_class"] = "history_suffix"
        else:
            c["topology_class"] = "interior_gap"

    boundary_groups = collections.Counter(
        (c["symbol"], c["topology_class"])
        for c in nodata_clusters
        if c["topology_class"] in {"history_prefix", "history_suffix"}
    )
    accepted_boundary_clusters = []
    unexplained_boundary_clusters = []
    interior_nodata_clusters = []

    for c in nodata_clusters:
        if c["topology_class"] == "interior_gap":
            c["accepted_structural_exception"] = False
            interior_nodata_clusters.append(c)
        else:
            accepted = boundary_groups[(c["symbol"], c["topology_class"])] >= 2
            c["accepted_structural_exception"] = accepted
            if accepted:
                accepted_boundary_clusters.append(c)
            else:
                unexplained_boundary_clusters.append(c)

    if interior_nodata_clusters:
        blockers.append(
            f"interior_provider_no_data_clusters_require_repair:"
            f"{len(interior_nodata_clusters)}"
        )
    if unexplained_boundary_clusters:
        blockers.append(
            f"unexplained_boundary_provider_no_data_clusters:"
            f"{len(unexplained_boundary_clusters)}"
        )
    if accepted_boundary_clusters:
        warnings.append(
            f"accepted_structural_boundary_provider_no_data_clusters:"
            f"{len(accepted_boundary_clusters)}"
        )

    # Date/symbol coverage from DB terminal states.
    classified_units = len({
        (str(r["symbol"]).upper(), str(r["quote_date"]))
        for r in request_rows
        if str(r["status"]) in terminal_statuses
    })
    classified_stream_states = sum(
        1 for r in request_rows if str(r["status"]) in terminal_statuses
    )

    status_by_unit = collections.defaultdict(dict)
    for r in request_rows:
        status_by_unit[
            (str(r["symbol"]).upper(), str(r["quote_date"]))
        ][str(r["stream"])] = str(r["status"])
    provider_no_data_status_vectors = collections.Counter()
    for _, statuses in status_by_unit.items():
        if "provider_no_data" in statuses.values():
            provider_no_data_status_vectors[
                "|".join(
                    f"{stream}:{statuses.get(stream, 'missing')}"
                    for stream in STREAMS
                )
            ] += 1

    # Save inventories.
    write_csv(out_dir / "missing_stream_states.csv", [
        {"stream": s, "symbol": sym, "quote_date": d}
        for s, sym, d in sorted(missing_request_keys)
    ], ["stream", "symbol", "quote_date"])
    write_csv(out_dir / "provider_no_data.csv", provider_no_data_rows)
    write_csv(out_dir / "provider_no_data_clusters.csv", nodata_clusters)
    write_csv(out_dir / "missing_physical_stream_files.csv", missing_final_files)
    write_csv(out_dir / "raw_scan_errors.csv", scan_errors)
    write_csv(out_dir / "receipt_row_count_mismatches.csv", receipt_row_mismatches)
    write_csv(out_dir / "receipt_hash_mismatches.csv", receipt_hash_mismatches)
    write_csv(out_dir / "receipt_byte_mismatches.csv", receipt_byte_mismatches)
    write_csv(
        out_dir / "request_to_final_row_count_mismatches.csv",
        request_row_count_mismatches,
    )
    write_csv(out_dir / "physical_integrity_manifest.csv", physical_integrity_rows)
    write_csv(out_dir / "receipt_metadata_missing.csv", receipt_metadata_missing)
    write_csv(out_dir / "chain_collapse_candidates.csv", chain_anomalies)

    topology_payload = {
        "artifact_type": "signalforge_thetadata_contract_stream_overlap_topology",
        "version": VERSION,
        "counts": dict(sorted(topology.items())),
        "legend": {
            "Q": "at_time_quote only",
            "G": "greeks_eod only",
            "O": "open_interest only",
            "QG": "quote+greeks",
            "QO": "quote+open_interest",
            "GO": "greeks+open_interest",
            "QGO": "quote+greeks+open_interest",
        },
    }
    (out_dir / "contract_stream_overlap_topology.json").write_text(
        json.dumps(topology_payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    # Deduplicate blocker strings, preserving order.
    blockers = list(dict.fromkeys(blockers))
    warnings = list(dict.fromkeys(warnings))

    summary = {
        "artifact_type": "signalforge_thetadata_raw_authority_completeness_certification",
        "version": VERSION,
        "authority_root": str(authority),
        "runner_source": str(runner_path),
        "authority_mutation": "none",
        "normalization_started": False,
        "expected_symbols": EXPECTED_SYMBOLS,
        "observed_symbols": len(symbols),
        "GLDM_excluded": "GLDM" not in set(symbols),
        "expected_sessions": EXPECTED_SESSIONS,
        "observed_sessions": len(sessions),
        "expected_symbol_date_units": EXPECTED_UNITS,
        "classified_symbol_date_units": classified_units,
        "expected_stream_states": EXPECTED_STREAM_STATES,
        "classified_stream_states": classified_stream_states,
        "missing_stream_states": len(missing_request_keys),
        "extra_stream_states": len(extra_request_keys),
        "request_status_counts": dict(request_status),
        "request_stream_status_counts": {
            f"{k[0]}::{k[1]}": v
            for k, v in sorted(request_stream_status.items())
        },
        "provider_no_data_count": len(provider_no_data_rows),
        "provider_no_data_cluster_count": len(nodata_clusters),
        "accepted_structural_boundary_provider_no_data_clusters": len(accepted_boundary_clusters),
        "interior_provider_no_data_clusters": len(interior_nodata_clusters),
        "unexplained_boundary_provider_no_data_clusters": len(unexplained_boundary_clusters),
        "provider_no_data_status_vector_counts": dict(provider_no_data_status_vectors),
        "expected_shards": EXPECTED_SHARDS,
        "valid_complete_shard_states": len(expected_shard_ids) - len(incomplete_shards),
        "missing_receipts": len(missing_receipts),
        "invalid_receipts": len(invalid_receipts),
        "expected_final_stream_files": physical_expected_file_count,
        "observed_final_stream_files": physical_observed_stream_file_count,
        "missing_physical_stream_files": len(missing_final_files),
        "orphan_or_duplicate_final_zst": len(duplicate_or_orphan_final_files),
        "raw_scan": raw_scan_summary,
        "raw_scan_error_count": len(scan_errors),
        "receipt_row_count_mismatch_count": len(receipt_row_mismatches),
        "checksum_failures": len(receipt_hash_mismatches),
        "compressed_byte_mismatch_count": len(receipt_byte_mismatches),
        "request_to_final_row_count_mismatch_count": len(request_row_count_mismatches),
        "receipt_integrity_metadata_missing_count": len(receipt_metadata_missing),
        "duplicate_contract_keys": duplicate_contract_keys,
        "malformed_contract_rows": malformed_contract_rows,
        "expiration_before_observation_date": expiration_before_date,
        "calendar_violations": shard_calendar_violations + date_outside_expected,
        "symbol_violations": shard_symbol_violations + symbol_mismatches,
        "invalid_json_rows": invalid_json_rows,
        "quote_timestamp_rows_physically_observed": quote_timestamp_rows_observed,
        "timestamp_violations": timestamp_violations,
        "contract_stream_overlap_topology": dict(sorted(topology.items())),
        "unexplained_chain_collapses": len(chain_anomalies),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "decision": FINAL_DECISION_READY if not blockers else FINAL_DECISION_BLOCKED,
        "next_gate": (
            "NORMALIZE_LONG_TERM_LOCAL_OPTION_AUTHORITY"
            if not blockers
            else "REPAIR_ONLY_CERTIFICATION_BLOCKERS_AND_RERUN_CERTIFICATION"
        ),
        "paths": {
            "output_dir": str(out_dir),
            "summary": str(out_dir / "signalforge_thetadata_raw_authority_completeness_certification_v1575c_summary.json"),
            "provider_no_data": str(out_dir / "provider_no_data.csv"),
            "provider_no_data_clusters": str(out_dir / "provider_no_data_clusters.csv"),
            "physical_integrity_manifest": str(out_dir / "physical_integrity_manifest.csv"),
            "request_to_final_row_count_mismatches": str(out_dir / "request_to_final_row_count_mismatches.csv"),
            "missing_stream_states": str(out_dir / "missing_stream_states.csv"),
            "chain_collapse_candidates": str(out_dir / "chain_collapse_candidates.csv"),
            "contract_stream_overlap_topology": str(out_dir / "contract_stream_overlap_topology.json"),
        },
    }

    summary_path = Path(summary["paths"]["summary"])
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.75c compact ---")
    print(f"expected symbols:                 {EXPECTED_SYMBOLS:,}")
    print(f"observed symbols:                 {len(symbols):,}")
    print(f"expected sessions:                {EXPECTED_SESSIONS:,}")
    print(f"observed sessions:                {len(sessions):,}")
    print(f"expected symbol/date units:       {EXPECTED_UNITS:,}")
    print(f"classified symbol/date units:     {classified_units:,}")
    print(f"expected stream states:           {EXPECTED_STREAM_STATES:,}")
    print(f"classified stream states:         {classified_stream_states:,}")
    print(f"expected shards:                  {EXPECTED_SHARDS:,}")
    print(f"complete shard states:            {len(expected_shard_ids)-len(incomplete_shards):,}")
    print(f"missing receipts:                 {len(missing_receipts):,}")
    print(f"missing physical stream files:    {len(missing_final_files):,}")
    print(f"checksum failures:                {len(receipt_hash_mismatches):,}")
    print(f"compressed byte mismatches:       {len(receipt_byte_mismatches):,}")
    print(f"request->final row mismatches:    {len(request_row_count_mismatches):,}")
    print(f"duplicate contract keys:          {duplicate_contract_keys:,}")
    print(f"unexplained chain collapses:      {len(chain_anomalies):,}")
    print(f"calendar violations:              {summary['calendar_violations']:,}")
    print(f"timestamp violations:             {timestamp_violations:,}")
    print(f"provider-no-data states:          {len(provider_no_data_rows):,}")
    print(f"provider-no-data clusters:        {len(nodata_clusters):,}")
    print(f"  accepted boundary clusters:     {len(accepted_boundary_clusters):,}")
    print(f"  interior clusters:              {len(interior_nodata_clusters):,}")
    print(f"blocker count:                    {len(blockers):,}")
    print(f"decision:                         {summary['decision']}")
    print(f"summary:                          {summary_path}")
    print(f"next gate:                        {summary['next_gate']}")

    conn.close()

    if blockers:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
