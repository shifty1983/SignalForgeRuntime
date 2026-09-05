#!/usr/bin/env python3
from __future__ import annotations

import argparse
import collections
import datetime as dt
import importlib.util
import inspect
import json
import math
import time
from pathlib import Path
from typing import Any

VERSION = "1.5.72b"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--symbol", default="AMLP")
    p.add_argument("--start-date", default="2022-03-01")
    p.add_argument("--end-date", default="2022-03-11")
    return p.parse_args()


def load_v1571_runner(repo: Path):
    candidates = [
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c4.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c6.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c8.py",
    ]
    source = next((p for p in candidates if p.exists()), None)
    if source is None:
        raise RuntimeError(
            "No installed v1.5.71c direct-Python runner was found under "
            "tools/workflow/options."
        )

    spec = importlib.util.spec_from_file_location("signalforge_v1571_runner", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import v1.5.71c runner: {source}")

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
    # numpy / pandas scalar support without importing either explicitly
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


def compare_rows(daily_rows, range_rows):
    daily = collections.Counter(row_key(r) for r in daily_rows)
    batched = collections.Counter(row_key(r) for r in range_rows)

    only_daily = daily - batched
    only_batched = batched - daily

    return {
        "daily_row_count": len(daily_rows),
        "range_row_count": len(range_rows),
        "daily_unique_row_count": len(daily),
        "range_unique_row_count": len(batched),
        "exact_multiset_match": daily == batched,
        "only_daily_row_instances": int(sum(only_daily.values())),
        "only_range_row_instances": int(sum(only_batched.values())),
        "only_daily_sample": [json.loads(k) for k in list(only_daily.keys())[:3]],
        "only_range_sample": [json.loads(k) for k in list(only_batched.keys())[:3]],
    }


def load_sessions(authority: Path, start: dt.date, end: dt.date):
    calendar_path = authority / "manifests" / "trading_calendar_v1571.json"
    if not calendar_path.exists():
        raise RuntimeError(f"Trading calendar manifest not found: {calendar_path}")

    payload = json.loads(calendar_path.read_text(encoding="utf-8"))
    sessions = []
    for s in payload["sessions"]:
        d = dt.date.fromisoformat(s["date"])
        if start <= d <= end:
            sessions.append(s)

    if not sessions:
        raise RuntimeError("No frozen trading sessions fall inside the requested canary range.")
    return sessions, calendar_path


def call_daily(mod, client, stream, symbol, sessions):
    rows = []
    provider_no_data = 0
    started = time.perf_counter()

    for s in sessions:
        try:
            rows.extend(mod.direct_request_sync(client, stream, symbol, s))
        except Exception as exc:
            if mod.provider_no_data_exception(exc):
                provider_no_data += 1
                continue
            raise

    return {
        "rows": rows,
        "seconds": time.perf_counter() - started,
        "calls": len(sessions),
        "provider_no_data_calls": provider_no_data,
    }


def safe_signature(method):
    try:
        return str(inspect.signature(method))
    except Exception:
        return "<signature unavailable>"


def call_quote_range(mod, client, symbol, sessions):
    times = sorted({s["observation_time_et"] for s in sessions})
    if len(times) != 1:
        raise RuntimeError(
            "Quote batching canary requires a range with one observation time. "
            f"Observed times={times}. Choose a range without an early-close session."
        )

    start = dt.date.fromisoformat(sessions[0]["date"])
    end = dt.date.fromisoformat(sessions[-1]["date"])

    method_name = mod.direct_method_name("at_time_quote")
    method = getattr(client, method_name)

    kwargs = {
        "symbol": symbol,
        "expiration": "*",
        "strike": "*",
        "right": "both",
        "start_date": start,
        "end_date": end,
        "time_of_day": times[0],
    }

    started = time.perf_counter()
    frame = method(**kwargs)
    rows = mod.dataframe_rows(frame)

    return {
        "rows": rows,
        "seconds": time.perf_counter() - started,
        "calls": 1,
        "method": method_name,
        "signature": safe_signature(method),
        "kwargs": {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in kwargs.items()},
    }


def call_oi_range(mod, client, symbol, sessions):
    start = dt.date.fromisoformat(sessions[0]["date"])
    end = dt.date.fromisoformat(sessions[-1]["date"])

    method_name = mod.direct_method_name("open_interest")
    method = getattr(client, method_name)

    kwargs = {
        "symbol": symbol,
        "expiration": "*",
        "strike": "*",
        "right": "both",
        "start_date": start,
        "end_date": end,
    }

    started = time.perf_counter()
    try:
        frame = method(**kwargs)
        rows = mod.dataframe_rows(frame)
        return {
            "supported": True,
            "rows": rows,
            "seconds": time.perf_counter() - started,
            "calls": 1,
            "method": method_name,
            "signature": safe_signature(method),
            "kwargs": {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in kwargs.items()},
            "error": None,
        }
    except TypeError as exc:
        return {
            "supported": False,
            "rows": [],
            "seconds": time.perf_counter() - started,
            "calls": 1,
            "method": method_name,
            "signature": safe_signature(method),
            "kwargs": {k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in kwargs.items()},
            "error": f"{type(exc).__name__}: {exc}",
        }


def perf(daily, batched):
    return {
        "daily_calls": daily["calls"],
        "range_calls": batched["calls"],
        "daily_seconds": round(daily["seconds"], 3),
        "range_seconds": round(batched["seconds"], 3),
        "elapsed_speedup_multiple": (
            round(daily["seconds"] / batched["seconds"], 3)
            if batched["seconds"] > 0 else None
        ),
        "call_reduction_fraction": (
            round(1.0 - batched["calls"] / daily["calls"], 6)
            if daily["calls"] else None
        ),
    }


def main():
    args = parse_args()
    repo = Path(args.repository_root).resolve()
    authority = Path(args.authority_root).resolve()
    start = dt.date.fromisoformat(args.start_date)
    end = dt.date.fromisoformat(args.end_date)

    mod, imported_runner = load_v1571_runner(repo)
    sessions, calendar_path = load_sessions(authority, start, end)

    print("\n--- ThetaData direct batching parity canary v1.5.72b ---")
    print(f"v1.5.71 runner:  {imported_runner}")
    print("transport:        exact v1.5.71c ThetaData Python-library client")
    print(f"symbol:           {args.symbol}")
    print(f"range:            {sessions[0]['date']} -> {sessions[-1]['date']}")
    print(f"trading sessions: {len(sessions)}")
    print("authority write:  NONE")
    print("state DB write:   NONE")

    clients = mod.bootstrap_direct_clients(repo, 1)
    client = clients[0]

    print("\n--- at_time_quote daily baseline ---")
    q_daily = call_daily(mod, client, "at_time_quote", args.symbol, sessions)
    print(
        f"calls={q_daily['calls']:,} rows={len(q_daily['rows']):,} "
        f"elapsed={q_daily['seconds']:.2f}s nodata={q_daily['provider_no_data_calls']}"
    )

    print("\n--- at_time_quote one range call ---")
    q_range = call_quote_range(mod, client, args.symbol, sessions)
    print(
        f"calls=1 rows={len(q_range['rows']):,} "
        f"elapsed={q_range['seconds']:.2f}s"
    )
    q_cmp = compare_rows(q_daily["rows"], q_range["rows"])
    q_perf = perf(q_daily, q_range)
    print("parity:", "EXACT" if q_cmp["exact_multiset_match"] else "MISMATCH")
    print(f"speedup: {q_perf['elapsed_speedup_multiple']}x")

    print("\n--- open_interest daily baseline ---")
    oi_daily = call_daily(mod, client, "open_interest", args.symbol, sessions)
    print(
        f"calls={oi_daily['calls']:,} rows={len(oi_daily['rows']):,} "
        f"elapsed={oi_daily['seconds']:.2f}s nodata={oi_daily['provider_no_data_calls']}"
    )

    print("\n--- open_interest one range call ---")
    oi_range = call_oi_range(mod, client, args.symbol, sessions)
    if oi_range["supported"]:
        print(
            f"calls=1 rows={len(oi_range['rows']):,} "
            f"elapsed={oi_range['seconds']:.2f}s"
        )
        oi_cmp = compare_rows(oi_daily["rows"], oi_range["rows"])
        oi_perf = perf(oi_daily, oi_range)
        print("parity:", "EXACT" if oi_cmp["exact_multiset_match"] else "MISMATCH")
        print(f"speedup: {oi_perf['elapsed_speedup_multiple']}x")
    else:
        oi_cmp = None
        oi_perf = None
        print("range support: UNSUPPORTED BY INSTALLED DIRECT CLIENT")
        print("method signature:", oi_range["signature"])
        print("error:", oi_range["error"])

    quote_ready = bool(q_cmp["exact_multiset_match"])
    oi_ready = bool(
        oi_range["supported"]
        and oi_cmp is not None
        and oi_cmp["exact_multiset_match"]
    )

    if quote_ready and oi_ready:
        decision = "READY_TO_BUILD_BATCHED_QUOTE_AND_OPEN_INTEREST_ACQUISITION"
        next_gate = "RUN_EXPIRATION_RANGE_GREEKS_CANARY"
    elif quote_ready and not oi_range["supported"]:
        decision = "QUOTE_BATCHING_PROVEN_OPEN_INTEREST_RANGE_UNSUPPORTED_BY_DIRECT_CLIENT"
        next_gate = "DESIGN_QUOTE_BATCHING_PLUS_SEPARATE_OPEN_INTEREST_OPTIMIZATION"
    else:
        decision = "BATCHING_PARITY_NOT_PROVEN"
        next_gate = "INSPECT_CANARY_PARITY_DIFFERENCES"

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_direct_batching_parity_canary_v1572b_summary.json"

    summary = {
        "artifact_type": "signalforge_thetadata_direct_batching_parity_canary",
        "version": VERSION,
        "is_ready": quote_ready and oi_ready,
        "decision": decision,
        "next_gate": next_gate,
        "transport": "thetadata_python_library_direct_grpc_no_terminal",
        "v1571_runner_imported": str(imported_runner),
        "calendar_manifest": str(calendar_path),
        "symbol": args.symbol,
        "start_date": sessions[0]["date"],
        "end_date": sessions[-1]["date"],
        "session_count": len(sessions),
        "at_time_quote": {
            "daily": {
                "calls": q_daily["calls"],
                "seconds": round(q_daily["seconds"], 3),
                "row_count": len(q_daily["rows"]),
                "provider_no_data_calls": q_daily["provider_no_data_calls"],
            },
            "range": {
                "calls": q_range["calls"],
                "seconds": round(q_range["seconds"], 3),
                "row_count": len(q_range["rows"]),
                "method": q_range["method"],
                "signature": q_range["signature"],
                "kwargs": q_range["kwargs"],
            },
            "comparison": q_cmp,
            "performance": q_perf,
        },
        "open_interest": {
            "daily": {
                "calls": oi_daily["calls"],
                "seconds": round(oi_daily["seconds"], 3),
                "row_count": len(oi_daily["rows"]),
                "provider_no_data_calls": oi_daily["provider_no_data_calls"],
            },
            "range": {
                "supported": oi_range["supported"],
                "calls": oi_range["calls"],
                "seconds": round(oi_range["seconds"], 3),
                "row_count": len(oi_range["rows"]),
                "method": oi_range["method"],
                "signature": oi_range["signature"],
                "kwargs": oi_range["kwargs"],
                "error": oi_range["error"],
            },
            "comparison": oi_cmp,
            "performance": oi_perf,
        },
        "mutations": {
            "canonical_authority": "none",
            "acquisition_state_sqlite": "none",
            "raw_authority": "none",
            "summary_only": str(summary_path),
        },
    }

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- direct batching canary compact ---")
    print(f"quote parity:     {'EXACT' if quote_ready else 'MISMATCH'}")
    print(
        "OI parity:        "
        + (
            "EXACT" if oi_ready
            else "UNSUPPORTED" if not oi_range["supported"]
            else "MISMATCH"
        )
    )
    print(f"decision:         {decision}")
    print(f"summary:          {summary_path}")
    print(f"next gate:        {next_gate}")

    # A partially useful result (quote batching proven but OI range unsupported)
    # is a successful canary execution, not an execution failure.
    if quote_ready and (oi_ready or not oi_range["supported"]):
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
