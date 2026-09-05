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

VERSION = "1.5.72d"


def args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--symbol", default="AMLP")
    p.add_argument("--date", default="2022-03-08")
    p.add_argument("--oi-year", type=int, default=2022)
    p.add_argument("--oi-quarter", type=int, default=1)
    return p.parse_args()


def load_runner(repo: Path):
    candidates = [
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c4.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c6.py",
        repo / "tools" / "workflow" / "options" / "run_full_thetadata_greenfield_authority_v1571c_c8.py",
    ]
    p = next((x for x in candidates if x.exists()), None)
    if p is None:
        raise RuntimeError("No installed v1.5.71c runner found.")
    spec = importlib.util.spec_from_file_location("sf_v1571", p)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {p}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, p


def norm(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): norm(v[k]) for k in sorted(v, key=lambda x: str(x))}
    if isinstance(v, (list, tuple)):
        return [norm(x) for x in v]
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
            return norm(item())
        except Exception:
            pass
    iso = getattr(v, "isoformat", None)
    if callable(iso):
        try:
            return iso()
        except Exception:
            pass
    return v


def jkey(row: Any) -> str:
    return json.dumps(norm(row), sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)


def row_counter(rows):
    return collections.Counter(jkey(r) for r in rows)


def contract_key(row):
    if not isinstance(row, dict):
        return None
    lower = {str(k).lower(): v for k, v in row.items()}
    need = ("symbol", "expiration", "strike", "right")
    if not all(k in lower for k in need):
        return None
    return (
        str(lower["symbol"]),
        str(norm(lower["expiration"])),
        str(norm(lower["strike"])),
        str(lower["right"]),
    )


def index_by_contract(rows):
    out = {}
    duplicates = 0
    for r in rows:
        k = contract_key(r)
        if k is None:
            continue
        if k in out:
            duplicates += 1
        out[k] = r
    return out, duplicates


QUOTE_FIELDS = (
    "bid_size", "bid_exchange", "bid", "bid_condition",
    "ask_size", "ask_exchange", "ask", "ask_condition",
)


def compare_quote_fields(quote_rows, greeks_rows):
    qi, qdup = index_by_contract(quote_rows)
    gi, gdup = index_by_contract(greeks_rows)
    common = sorted(set(qi) & set(gi))
    only_q = sorted(set(qi) - set(gi))
    only_g = sorted(set(gi) - set(qi))
    mismatches = []
    field_mismatch_counts = collections.Counter()

    for k in common:
        q = {str(a).lower(): norm(b) for a, b in qi[k].items()}
        g = {str(a).lower(): norm(b) for a, b in gi[k].items()}
        for f in QUOTE_FIELDS:
            if q.get(f) != g.get(f):
                field_mismatch_counts[f] += 1
                if len(mismatches) < 10:
                    mismatches.append({
                        "contract": k,
                        "field": f,
                        "at_time_quote": q.get(f),
                        "greeks_all": g.get(f),
                    })

    exact = (
        not only_q
        and not only_g
        and not field_mismatch_counts
        and qdup == 0
        and gdup == 0
    )
    return {
        "exact_contract_and_quote_field_parity": exact,
        "quote_contracts": len(qi),
        "greeks_all_contracts": len(gi),
        "common_contracts": len(common),
        "only_quote_contracts": len(only_q),
        "only_greeks_all_contracts": len(only_g),
        "quote_duplicate_contract_keys": qdup,
        "greeks_all_duplicate_contract_keys": gdup,
        "field_mismatch_counts": dict(field_mismatch_counts),
        "mismatch_sample": mismatches,
        "only_quote_sample": only_q[:5],
        "only_greeks_all_sample": only_g[:5],
    }


def signature(method):
    try:
        return str(inspect.signature(method))
    except Exception:
        return "<unavailable>"


def greeks_all_canary(mod, client, symbol, session):
    method = getattr(client, "option_history_greeks_all", None)
    if method is None:
        rel = sorted(n for n in dir(client) if "greeks" in n.lower())
        return {
            "supported": False,
            "reason": f"method_missing; relevant={rel[:80]}",
            "rows": [],
            "seconds": 0.0,
            "signature": None,
        }

    d = dt.date.fromisoformat(session["date"])
    tod = session["observation_time_et"]
    kwargs = {
        "symbol": symbol,
        "expiration": "*",
        "strike": "*",
        "right": "both",
        "date": d,
        "interval": "1m",
        "start_time": tod,
        "end_time": tod,
    }
    started = time.perf_counter()
    try:
        rows = mod.dataframe_rows(method(**kwargs))
        return {
            "supported": True,
            "reason": None,
            "rows": rows,
            "seconds": time.perf_counter() - started,
            "signature": signature(method),
            "kwargs": {
                k: (v.isoformat() if isinstance(v, dt.date) else v)
                for k, v in kwargs.items()
            },
        }
    except Exception as exc:
        return {
            "supported": False,
            "reason": f"{type(exc).__name__}: {exc}",
            "rows": [],
            "seconds": time.perf_counter() - started,
            "signature": signature(method),
            "kwargs": {
                k: (v.isoformat() if isinstance(v, dt.date) else v)
                for k, v in kwargs.items()
            },
        }


def read_zstd_ndjson(path: Path):
    import zstandard as zstd
    rows = []
    with path.open("rb") as fh:
        with zstd.ZstdDecompressor().stream_reader(fh) as reader:
            import io
            with io.TextIOWrapper(reader, encoding="utf-8") as txt:
                for line in txt:
                    line = line.strip()
                    if line:
                        rows.append(json.loads(line))
    return rows


def quarter_bounds(year, q):
    sm = (q - 1) * 3 + 1
    em = sm + 2
    start = dt.date(year, sm, 1)
    if em == 12:
        end = dt.date(year, 12, 31)
    else:
        end = dt.date(year, em + 1, 1) - dt.timedelta(days=1)
    return start, end


def calendar_sessions(authority: Path):
    p = authority / "manifests" / "trading_calendar_v1571.json"
    return json.loads(p.read_text(encoding="utf-8"))["sessions"], p


def oi_quarter_canary(mod, client, authority, symbol, year, quarter, sessions):
    raw = (
        authority / "raw" / "open_interest"
        / f"symbol={symbol}" / f"year={year}" / f"q={quarter}.ndjson.zst"
    )
    if not raw.exists():
        return {
            "available": False,
            "reason": f"existing finalized OI partition missing: {raw}",
        }

    qstart, qend = quarter_bounds(year, quarter)
    q_sessions = [
        s for s in sessions
        if qstart <= dt.date.fromisoformat(s["date"]) <= qend
    ]
    if not q_sessions:
        return {"available": False, "reason": "no frozen sessions in quarter"}

    expected = read_zstd_ndjson(raw)

    method = getattr(client, mod.direct_method_name("open_interest"))
    kwargs = {
        "symbol": symbol,
        "expiration": "*",
        "strike": "*",
        "right": "both",
        "start_date": dt.date.fromisoformat(q_sessions[0]["date"]),
        "end_date": dt.date.fromisoformat(q_sessions[-1]["date"]),
    }

    started = time.perf_counter()
    got = mod.dataframe_rows(method(**kwargs))
    seconds = time.perf_counter() - started

    a = row_counter(expected)
    b = row_counter(got)
    only_a = a - b
    only_b = b - a

    return {
        "available": True,
        "raw_partition": str(raw),
        "session_count": len(q_sessions),
        "start_date": q_sessions[0]["date"],
        "end_date": q_sessions[-1]["date"],
        "existing_raw_rows": len(expected),
        "range_rows": len(got),
        "exact_multiset_match": a == b,
        "only_existing_instances": int(sum(only_a.values())),
        "only_range_instances": int(sum(only_b.values())),
        "range_seconds": round(seconds, 3),
        "calls_current_daily": len(q_sessions),
        "calls_batched": 1,
        "call_reduction_fraction": round(1 - 1 / len(q_sessions), 6),
        "kwargs": {
            k: (v.isoformat() if isinstance(v, dt.date) else v)
            for k, v in kwargs.items()
        },
    }


def main():
    a = args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()
    mod, runner = load_runner(repo)
    sessions, calendar_path = calendar_sessions(authority)

    target = next((s for s in sessions if s["date"] == a.date), None)
    if target is None:
        raise RuntimeError(f"{a.date} is not in frozen trading calendar.")

    client = mod.bootstrap_direct_clients(repo, 1)[0]

    print("\n--- ThetaData decision-time consolidation canary v1.5.72d ---")
    print(f"runner:             {runner}")
    print(f"symbol/date:        {a.symbol} / {a.date}")
    print(f"observation time:   {target['observation_time_et']} ET")
    print("authority mutation: NONE")
    print("state DB mutation:  NONE")

    print("\n--- existing v1.5.71 single-day baselines ---")
    q0 = time.perf_counter()
    quote_rows = mod.direct_request_sync(client, "at_time_quote", a.symbol, target)
    qsec = time.perf_counter() - q0
    g0 = time.perf_counter()
    eod_greeks_rows = mod.direct_request_sync(client, "greeks_eod", a.symbol, target)
    gsec = time.perf_counter() - g0
    print(f"at_time_quote: rows={len(quote_rows):,} elapsed={qsec:.2f}s")
    print(f"greeks_eod:    rows={len(eod_greeks_rows):,} elapsed={gsec:.2f}s")

    print("\n--- decision-time all-greeks candidate ---")
    ga = greeks_all_canary(mod, client, a.symbol, target)
    if ga["supported"]:
        parity = compare_quote_fields(quote_rows, ga["rows"])
        print(f"option_history_greeks_all: rows={len(ga['rows']):,} elapsed={ga['seconds']:.2f}s")
        print(
            "15:45 quote-field parity: "
            + ("EXACT" if parity["exact_contract_and_quote_field_parity"] else "MISMATCH")
        )
        greeks_fields = sorted({
            k.lower()
            for r in ga["rows"][:100]
            if isinstance(r, dict)
            for k in r.keys()
            if k.lower() in {
                "delta","theta","vega","rho","epsilon","lambda","gamma","vanna",
                "charm","vomma","veta","vera","speed","zomma","color","ultima",
                "d1","d2","dual_delta","dual_gamma","implied_vol","iv_error",
                "underlying_timestamp","underlying_price"
            }
        })
        print(f"greeks fields present: {len(greeks_fields)}")
    else:
        parity = None
        greeks_fields = []
        print("option_history_greeks_all: NOT AVAILABLE / NOT ENTITLED")
        print("reason:", ga["reason"])

    print("\n--- full-quarter OI range parity against finalized authority ---")
    oi = oi_quarter_canary(
        mod, client, authority, a.symbol, a.oi_year, a.oi_quarter, sessions
    )
    if oi["available"]:
        print(
            f"{a.symbol} {a.oi_year}Q{a.oi_quarter}: "
            f"existing={oi['existing_raw_rows']:,} range={oi['range_rows']:,} "
            f"parity={'EXACT' if oi['exact_multiset_match'] else 'MISMATCH'}"
        )
        print(
            f"provider calls: {oi['calls_current_daily']} -> 1 "
            f"({oi['call_reduction_fraction']*100:.2f}% reduction)"
        )
        print(f"range elapsed: {oi['range_seconds']:.2f}s")
    else:
        print("OI quarter check unavailable:", oi["reason"])

    ga_quote_exact = bool(
        ga["supported"]
        and parity
        and parity["exact_contract_and_quote_field_parity"]
    )
    oi_exact = bool(oi.get("available") and oi.get("exact_multiset_match"))

    if ga_quote_exact and oi_exact:
        decision = "OI_BATCHING_PROVEN_AND_DECISION_TIME_GREEKS_ALL_CAN_SUBSUME_QUOTE_FIELDS"
        next_gate = "DECIDE_GREEKS_TIMING_SEMANTICS_THEN_BUILD_V1572_ACQUISITION"
    elif oi_exact:
        decision = "FULL_QUARTER_OI_BATCHING_PROVEN"
        next_gate = "BUILD_OI_BATCHED_V1572_ACQUISITION_AND_RETAIN_DAILY_QUOTE_GREEKS"
    else:
        decision = "NO_PRODUCTION_ACCELERATION_PROMOTION_YET"
        next_gate = "INSPECT_CANARY_DIFFERENCES"

    out_dir = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "thetadata_decision_time_consolidation_canary_v1572d_summary.json"

    summary = {
        "artifact_type": "signalforge_thetadata_decision_time_consolidation_canary",
        "version": VERSION,
        "decision": decision,
        "next_gate": next_gate,
        "runner": str(runner),
        "calendar_manifest": str(calendar_path),
        "symbol": a.symbol,
        "date": a.date,
        "observation_time_et": target["observation_time_et"],
        "existing_baselines": {
            "at_time_quote_rows": len(quote_rows),
            "at_time_quote_seconds": round(qsec, 3),
            "greeks_eod_rows": len(eod_greeks_rows),
            "greeks_eod_seconds": round(gsec, 3),
            "note": (
                "greeks_eod is a different-time semantic from the decision-time "
                "all-greeks candidate and is not expected to numerically match it"
            ),
        },
        "decision_time_greeks_all": {
            "supported": ga["supported"],
            "reason": ga["reason"],
            "seconds": round(ga["seconds"], 3),
            "row_count": len(ga["rows"]),
            "signature": ga.get("signature"),
            "kwargs": ga.get("kwargs"),
            "quote_field_parity": parity,
            "greeks_fields_present": greeks_fields,
        },
        "full_quarter_open_interest_range": oi,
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

    print("\n--- v1.5.72d compact ---")
    print(
        "decision-time greeks-all quote parity: "
        + ("EXACT" if ga_quote_exact else "NOT PROVEN")
    )
    print(
        "full-quarter OI range parity:          "
        + ("EXACT" if oi_exact else "NOT PROVEN")
    )
    print(f"decision:                               {decision}")
    print(f"summary:                                {summary_path}")
    print(f"next gate:                              {next_gate}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
