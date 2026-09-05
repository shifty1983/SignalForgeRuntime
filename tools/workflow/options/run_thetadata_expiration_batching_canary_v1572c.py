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

VERSION = "1.5.72c"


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
        raise RuntimeError("No installed v1.5.71c runner found.")

    spec = importlib.util.spec_from_file_location("signalforge_v1571_runner", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {source}")

    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, source


def load_sessions(authority: Path, start: dt.date, end: dt.date):
    p = authority / "manifests" / "trading_calendar_v1571.json"
    payload = json.loads(p.read_text(encoding="utf-8"))
    sessions = [
        s for s in payload["sessions"]
        if start <= dt.date.fromisoformat(s["date"]) <= end
    ]
    if not sessions:
        raise RuntimeError("No frozen sessions in requested range.")
    return sessions, p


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


def compare_rows(a, b):
    ca = collections.Counter(row_key(r) for r in a)
    cb = collections.Counter(row_key(r) for r in b)
    only_a = ca - cb
    only_b = cb - ca
    return {
        "left_rows": len(a),
        "right_rows": len(b),
        "exact_multiset_match": ca == cb,
        "only_left_instances": int(sum(only_a.values())),
        "only_right_instances": int(sum(only_b.values())),
        "only_left_sample": [json.loads(k) for k in list(only_a.keys())[:3]],
        "only_right_sample": [json.loads(k) for k in list(only_b.keys())[:3]],
    }


def daily_stream(mod, client, stream, symbol, sessions):
    rows = []
    nodata = 0
    started = time.perf_counter()
    for s in sessions:
        try:
            rows.extend(mod.direct_request_sync(client, stream, symbol, s))
        except Exception as exc:
            if mod.provider_no_data_exception(exc):
                nodata += 1
                continue
            raise
    return {
        "rows": rows,
        "calls": len(sessions),
        "provider_no_data_calls": nodata,
        "seconds": time.perf_counter() - started,
    }


def expiration_from_row(row: Any):
    if not isinstance(row, dict):
        return None
    for k, v in row.items():
        if str(k).lower() == "expiration":
            return v
    return None


def as_date(v: Any) -> dt.date:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v)
    if "T" in s:
        s = s.split("T", 1)[0]
    if len(s) == 8 and s.isdigit():
        return dt.datetime.strptime(s, "%Y%m%d").date()
    return dt.date.fromisoformat(s)


def expirations_in_rows(rows):
    out = set()
    for row in rows:
        v = expiration_from_row(row)
        if v is not None:
            out.add(as_date(v))
    return sorted(out)


def method_signature(method):
    try:
        return str(inspect.signature(method))
    except Exception:
        return "<unavailable>"


def specific_expiration_range(mod, client, stream, symbol, expiration, sessions):
    start = dt.date.fromisoformat(sessions[0]["date"])
    end = dt.date.fromisoformat(sessions[-1]["date"])
    method_name = mod.direct_method_name(stream)
    method = getattr(client, method_name)

    common = {
        "symbol": symbol,
        "expiration": expiration,
        "strike": "*",
        "right": "both",
    }

    if stream == "at_time_quote":
        times = sorted({s["observation_time_et"] for s in sessions})
        if len(times) != 1:
            return {
                "supported": False,
                "reason": f"multiple_observation_times:{times}",
                "rows": [],
                "seconds": 0.0,
            }
        kwargs = {
            **common,
            "start_date": start,
            "end_date": end,
            "time_of_day": times[0],
        }
    elif stream == "greeks_eod":
        kwargs = {
            **common,
            "start_date": start,
            "end_date": end,
        }
    else:
        raise ValueError(stream)

    started = time.perf_counter()
    try:
        frame = method(**kwargs)
        rows = mod.dataframe_rows(frame)
        return {
            "supported": True,
            "reason": None,
            "rows": rows,
            "seconds": time.perf_counter() - started,
            "kwargs": {
                k: (v.isoformat() if isinstance(v, dt.date) else v)
                for k, v in kwargs.items()
            },
            "signature": method_signature(method),
        }
    except Exception as exc:
        return {
            "supported": False,
            "reason": f"{type(exc).__name__}: {exc}",
            "rows": [],
            "seconds": time.perf_counter() - started,
            "kwargs": {
                k: (v.isoformat() if isinstance(v, dt.date) else v)
                for k, v in kwargs.items()
            },
            "signature": method_signature(method),
        }


def wildcard_oi_range(mod, client, symbol, sessions):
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
        rows = mod.dataframe_rows(method(**kwargs))
        return {
            "supported": True,
            "rows": rows,
            "seconds": time.perf_counter() - started,
            "reason": None,
            "kwargs": {
                k: (v.isoformat() if isinstance(v, dt.date) else v)
                for k, v in kwargs.items()
            },
            "signature": method_signature(method),
        }
    except Exception as exc:
        return {
            "supported": False,
            "rows": [],
            "seconds": time.perf_counter() - started,
            "reason": f"{type(exc).__name__}: {exc}",
            "kwargs": {
                k: (v.isoformat() if isinstance(v, dt.date) else v)
                for k, v in kwargs.items()
            },
            "signature": method_signature(method),
        }


def pick_representative_expiration(rows, sessions):
    session_dates = {dt.date.fromisoformat(s["date"]) for s in sessions}
    counts = collections.Counter()
    for row in rows:
        exp = expiration_from_row(row)
        if exp is None:
            continue
        counts[as_date(exp)] += 1

    if not counts:
        raise RuntimeError("No expiration field found in daily baseline rows.")

    # Prefer an expiration after the canary end, because it is active through
    # the full range and avoids expiration-day edge effects.
    end = max(session_dates)
    future = [(n, exp) for exp, n in counts.items() if exp > end]
    if future:
        future.sort(reverse=True)
        return future[0][1]

    return counts.most_common(1)[0][0]


def filter_expiration(rows, expiration):
    out = []
    for row in rows:
        v = expiration_from_row(row)
        if v is None:
            continue
        if as_date(v) == expiration:
            out.append(row)
    return out


def test_expiration_list_method(mod, client, symbol):
    candidates = [
        "option_list_expirations",
        "option_expirations",
        "list_option_expirations",
    ]
    for name in candidates:
        method = getattr(client, name, None)
        if method is None:
            continue
        started = time.perf_counter()
        try:
            rows = mod.dataframe_rows(method(symbol=symbol))
            exps = expirations_in_rows(rows)
            return {
                "supported": True,
                "method": name,
                "signature": method_signature(method),
                "row_count": len(rows),
                "expiration_count": len(exps),
                "min_expiration": exps[0].isoformat() if exps else None,
                "max_expiration": exps[-1].isoformat() if exps else None,
                "seconds": time.perf_counter() - started,
                "reason": None,
            }
        except Exception as exc:
            return {
                "supported": False,
                "method": name,
                "signature": method_signature(method),
                "row_count": 0,
                "expiration_count": 0,
                "seconds": time.perf_counter() - started,
                "reason": f"{type(exc).__name__}: {exc}",
            }

    relevant = sorted(
        n for n in dir(client)
        if "expir" in n.lower() and ("option" in n.lower() or "list" in n.lower())
    )
    return {
        "supported": False,
        "method": None,
        "signature": None,
        "row_count": 0,
        "expiration_count": 0,
        "seconds": 0.0,
        "reason": f"no_known_expiration_list_method; relevant={relevant[:50]}",
    }


def main():
    args = parse_args()
    repo = Path(args.repository_root).resolve()
    authority = Path(args.authority_root).resolve()
    start = dt.date.fromisoformat(args.start_date)
    end = dt.date.fromisoformat(args.end_date)

    mod, runner = load_v1571_runner(repo)
    sessions, calendar_path = load_sessions(authority, start, end)
    client = mod.bootstrap_direct_clients(repo, 1)[0]

    print("\n--- ThetaData expiration batching canary v1.5.72c ---")
    print(f"v1.5.71 runner:   {runner}")
    print(f"symbol:            {args.symbol}")
    print(f"range:             {sessions[0]['date']} -> {sessions[-1]['date']}")
    print(f"trading sessions:  {len(sessions)}")
    print("authority mutation: NONE")
    print("state DB mutation:  NONE")

    print("\n--- daily baselines using exact v1.5.71 semantics ---")
    quote_daily = daily_stream(mod, client, "at_time_quote", args.symbol, sessions)
    print(
        f"at_time_quote: calls={quote_daily['calls']} rows={len(quote_daily['rows']):,} "
        f"elapsed={quote_daily['seconds']:.2f}s"
    )

    greeks_daily = daily_stream(mod, client, "greeks_eod", args.symbol, sessions)
    print(
        f"greeks_eod:    calls={greeks_daily['calls']} rows={len(greeks_daily['rows']):,} "
        f"elapsed={greeks_daily['seconds']:.2f}s"
    )

    oi_daily = daily_stream(mod, client, "open_interest", args.symbol, sessions)
    print(
        f"open_interest: calls={oi_daily['calls']} rows={len(oi_daily['rows']):,} "
        f"elapsed={oi_daily['seconds']:.2f}s"
    )

    quote_exp = pick_representative_expiration(quote_daily["rows"], sessions)
    greeks_exp = pick_representative_expiration(greeks_daily["rows"], sessions)

    print("\n--- specific-expiration range parity ---")
    print(f"quote representative expiration:  {quote_exp}")
    quote_left = filter_expiration(quote_daily["rows"], quote_exp)
    quote_range = specific_expiration_range(
        mod, client, "at_time_quote", args.symbol, quote_exp, sessions
    )
    if quote_range["supported"]:
        quote_cmp = compare_rows(quote_left, quote_range["rows"])
        print(
            f"quote: daily-filtered={len(quote_left):,} range={len(quote_range['rows']):,} "
            f"parity={'EXACT' if quote_cmp['exact_multiset_match'] else 'MISMATCH'} "
            f"range_elapsed={quote_range['seconds']:.2f}s"
        )
    else:
        quote_cmp = None
        print("quote range: UNSUPPORTED")
        print("  ", quote_range["reason"])

    print(f"greeks representative expiration: {greeks_exp}")
    greeks_left = filter_expiration(greeks_daily["rows"], greeks_exp)
    greeks_range = specific_expiration_range(
        mod, client, "greeks_eod", args.symbol, greeks_exp, sessions
    )
    if greeks_range["supported"]:
        greeks_cmp = compare_rows(greeks_left, greeks_range["rows"])
        print(
            f"greeks: daily-filtered={len(greeks_left):,} range={len(greeks_range['rows']):,} "
            f"parity={'EXACT' if greeks_cmp['exact_multiset_match'] else 'MISMATCH'} "
            f"range_elapsed={greeks_range['seconds']:.2f}s"
        )
    else:
        greeks_cmp = None
        print("greeks range: UNSUPPORTED")
        print("  ", greeks_range["reason"])

    print("\n--- wildcard open-interest range parity ---")
    oi_range = wildcard_oi_range(mod, client, args.symbol, sessions)
    if oi_range["supported"]:
        oi_cmp = compare_rows(oi_daily["rows"], oi_range["rows"])
        print(
            f"OI: daily={len(oi_daily['rows']):,} range={len(oi_range['rows']):,} "
            f"parity={'EXACT' if oi_cmp['exact_multiset_match'] else 'MISMATCH'} "
            f"range_elapsed={oi_range['seconds']:.2f}s"
        )
    else:
        oi_cmp = None
        print("OI wildcard range: UNSUPPORTED")
        print("  ", oi_range["reason"])

    print("\n--- expiration-list capability ---")
    exp_list = test_expiration_list_method(mod, client, args.symbol)
    if exp_list["supported"]:
        print(
            f"method={exp_list['method']} expirations={exp_list['expiration_count']:,} "
            f"range={exp_list['min_expiration']} -> {exp_list['max_expiration']} "
            f"elapsed={exp_list['seconds']:.2f}s"
        )
    else:
        print("expiration-list direct method: NOT PROVEN")
        print("  ", exp_list["reason"])

    quote_exact = bool(
        quote_range["supported"]
        and quote_cmp is not None
        and quote_cmp["exact_multiset_match"]
    )
    greeks_exact = bool(
        greeks_range["supported"]
        and greeks_cmp is not None
        and greeks_cmp["exact_multiset_match"]
    )
    oi_exact = bool(
        oi_range["supported"]
        and oi_cmp is not None
        and oi_cmp["exact_multiset_match"]
    )

    if quote_exact and greeks_exact and oi_exact:
        decision = "EXPIRATION_BATCHING_AND_WILDCARD_OI_RANGE_PARITY_PROVEN"
        next_gate = "BUILD_REQUEST_COUNT_PROJECTION_FROM_EXISTING_AUTHORITY"
    elif quote_exact and greeks_exact:
        decision = "EXPIRATION_BATCHING_PROVEN_OI_REQUIRES_SEPARATE_PATH"
        next_gate = "BUILD_QUOTE_GREEKS_BATCHING_PROJECTION_AND_OI_OPTIMIZATION"
    else:
        decision = "BATCHING_ACCELERATION_NOT_YET_PROVEN"
        next_gate = "INSPECT_PARITY_OR_PROVIDER_LIMITS"

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_expiration_batching_canary_v1572c_summary.json"

    summary = {
        "artifact_type": "signalforge_thetadata_expiration_batching_canary",
        "version": VERSION,
        "decision": decision,
        "next_gate": next_gate,
        "repository_root": str(repo),
        "authority_root": str(authority),
        "v1571_runner_imported": str(runner),
        "calendar_manifest": str(calendar_path),
        "symbol": args.symbol,
        "start_date": sessions[0]["date"],
        "end_date": sessions[-1]["date"],
        "session_count": len(sessions),
        "daily_baselines": {
            "at_time_quote": {
                "calls": quote_daily["calls"],
                "rows": len(quote_daily["rows"]),
                "seconds": round(quote_daily["seconds"], 3),
                "distinct_expirations": len(expirations_in_rows(quote_daily["rows"])),
            },
            "greeks_eod": {
                "calls": greeks_daily["calls"],
                "rows": len(greeks_daily["rows"]),
                "seconds": round(greeks_daily["seconds"], 3),
                "distinct_expirations": len(expirations_in_rows(greeks_daily["rows"])),
            },
            "open_interest": {
                "calls": oi_daily["calls"],
                "rows": len(oi_daily["rows"]),
                "seconds": round(oi_daily["seconds"], 3),
                "distinct_expirations": len(expirations_in_rows(oi_daily["rows"])),
            },
        },
        "specific_expiration_quote": {
            "expiration": quote_exp.isoformat(),
            "supported": quote_range["supported"],
            "reason": quote_range.get("reason"),
            "daily_filtered_rows": len(quote_left),
            "range_rows": len(quote_range["rows"]),
            "range_seconds": round(quote_range["seconds"], 3),
            "comparison": quote_cmp,
        },
        "specific_expiration_greeks": {
            "expiration": greeks_exp.isoformat(),
            "supported": greeks_range["supported"],
            "reason": greeks_range.get("reason"),
            "daily_filtered_rows": len(greeks_left),
            "range_rows": len(greeks_range["rows"]),
            "range_seconds": round(greeks_range["seconds"], 3),
            "comparison": greeks_cmp,
        },
        "wildcard_open_interest_range": {
            "supported": oi_range["supported"],
            "reason": oi_range.get("reason"),
            "daily_rows": len(oi_daily["rows"]),
            "range_rows": len(oi_range["rows"]),
            "range_seconds": round(oi_range["seconds"], 3),
            "comparison": oi_cmp,
        },
        "expiration_list_capability": exp_list,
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

    print("\n--- canary compact ---")
    print(f"quote expiration-range parity:  {'EXACT' if quote_exact else 'NOT PROVEN'}")
    print(f"greeks expiration-range parity: {'EXACT' if greeks_exact else 'NOT PROVEN'}")
    print(f"OI wildcard-range parity:       {'EXACT' if oi_exact else 'NOT PROVEN'}")
    print(f"decision:                       {decision}")
    print(f"summary:                        {summary_path}")
    print(f"next gate:                      {next_gate}")

    # Successful execution is useful even if one optimization path is unsupported.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
