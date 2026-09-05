from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import json
import math
import statistics
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

VERSION = "1.0.3"

def arg_value(name: str, default=None):
    try:
        i = sys.argv.index(name)
    except ValueError:
        return default
    if i + 1 >= len(sys.argv):
        return default
    return sys.argv[i + 1]

def percentile(values, p):
    if not values:
        return None
    xs = sorted(float(x) for x in values)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * p
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)

def atomic_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)

def load_v102(repo: Path):
    path = repo / "tools/workflow/options/acquire_thetadata_incremental_v102.py"
    if not path.exists():
        raise RuntimeError(
            "v1.0.2 permanent ThetaData acquisition runner is required before "
            f"installing telemetry v1.0.3: {path}"
        )
    spec = importlib.util.spec_from_file_location("signalforge_acquire_thetadata_v102_runtime", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod, path

def write_csv(path: Path, events):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "stream","symbol","quote_date","status","row_count","elapsed_seconds",
        "rows_per_second","attempts","fallback_used","fallback_expiration_count",
        "fallback_elapsed_seconds","estimated_wildcard_elapsed_seconds",
        "note","error","started_utc","completed_utc"
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(events)

def main():
    repo_arg = arg_value("--repository-root")
    if not repo_arg:
        raise RuntimeError("--repository-root is required")
    repo = Path(repo_arg).resolve()
    workers = int(arg_value("--workers", "4") or 4)
    start_date = arg_value("--start-date")
    end_date = arg_value("--end-date")
    symbols_arg = arg_value("--symbols", "") or ""

    v102, v102_path = load_v102(repo)

    events = []
    events_lock = threading.Lock()
    local = threading.local()

    original_fallback = v102.quote_fallback
    original_fetch = v102.fetch_one

    def wrapped_fallback(client, mod, authority, symbol, session, expiration_attempts):
        fallback_started = time.perf_counter()
        expiration_count = None
        try:
            d = str(session["date"])[:10]
            greek_path = mod.temp_data_path(authority, "greeks_eod", symbol, d)
            greeks = v102.read_temp_rows(greek_path)
            expirations = sorted({v102.expiration_value(r) for r in greeks})
            expiration_count = len(expirations)
        except Exception:
            expiration_count = None

        try:
            return original_fallback(
                client, mod, authority, symbol, session, expiration_attempts
            )
        finally:
            local.fallback = {
                "expiration_count": expiration_count,
                "elapsed_seconds": time.perf_counter() - fallback_started,
            }

    def timed_fetch_one(
        mod, client, authority, stream, symbol, session,
        max_attempts, expiration_attempts
    ):
        local.fallback = None
        started_perf = time.perf_counter()
        started_utc = dt.datetime.now(dt.timezone.utc).isoformat()
        error = None
        result = None
        try:
            result = original_fetch(
                mod, client, authority, stream, symbol, session,
                max_attempts, expiration_attempts
            )
            return result
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            elapsed = time.perf_counter() - started_perf
            completed_utc = dt.datetime.now(dt.timezone.utc).isoformat()
            fallback = getattr(local, "fallback", None)

            status = None
            rows = []
            attempts = None
            note = None
            if result is not None:
                try:
                    status, rows, attempts, note = result
                except Exception:
                    pass

            row_count = len(rows) if isinstance(rows, (list, tuple)) else 0
            rps = (row_count / elapsed) if elapsed > 0 and row_count else 0.0
            fallback_used = bool(fallback) or (
                isinstance(note, str) and "decomposition" in note.lower()
            )
            fallback_elapsed = (
                float(fallback.get("elapsed_seconds"))
                if fallback and fallback.get("elapsed_seconds") is not None
                else 0.0
            )
            wildcard_est = max(0.0, elapsed - fallback_elapsed) if fallback_used else elapsed

            event = {
                "stream": stream,
                "symbol": symbol,
                "quote_date": str(session.get("date")),
                "status": status or ("failed" if error else "unknown"),
                "row_count": row_count,
                "elapsed_seconds": round(elapsed, 6),
                "rows_per_second": round(rps, 3),
                "attempts": attempts,
                "fallback_used": fallback_used,
                "fallback_expiration_count": (
                    fallback.get("expiration_count") if fallback else None
                ),
                "fallback_elapsed_seconds": round(fallback_elapsed, 6),
                "estimated_wildcard_elapsed_seconds": round(wildcard_est, 6),
                "note": note,
                "error": error,
                "started_utc": started_utc,
                "completed_utc": completed_utc,
            }
            with events_lock:
                events.append(event)

            fallback_text = ""
            if fallback_used:
                fallback_text = (
                    f" fallback=YES exp={event['fallback_expiration_count']} "
                    f"fallback_s={fallback_elapsed:.1f}"
                )
            print(
                f"[THROUGHPUT {stream:<15}] {symbol:<6} "
                f"{event['quote_date']} rows={row_count:,} "
                f"elapsed={elapsed:.1f}s rps={rps:,.0f} "
                f"attempts={attempts}{fallback_text}",
                flush=True,
            )

    # Monkey-patch only telemetry around the existing v1.0.2 semantics.
    v102.quote_fallback = wrapped_fallback
    v102.fetch_one = timed_fetch_one

    wall_started = time.perf_counter()
    rc = None
    fatal = None
    try:
        rc = int(v102.main() or 0)
    except SystemExit as exc:
        rc = int(exc.code or 0)
    except Exception as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        rc = 1
    wall_elapsed = time.perf_counter() - wall_started

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "thetadata_throughput_instrumentation_v103"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    events_path = out_dir / "thetadata_request_throughput_v103.csv"
    summary_path = out_dir / "thetadata_throughput_v103_summary.json"
    write_csv(events_path, events)

    by_stream = {}
    for stream in ("greeks_eod", "open_interest", "at_time_quote"):
        xs = [e for e in events if e["stream"] == stream]
        elapsed_values = [float(e["elapsed_seconds"]) for e in xs]
        total_rows = sum(int(e["row_count"]) for e in xs)
        total_request_seconds = sum(elapsed_values)
        fallback_count = sum(bool(e["fallback_used"]) for e in xs)
        fallback_expirations = sum(
            int(e["fallback_expiration_count"] or 0) for e in xs
        )
        n = len(xs)
        # Concurrency-adjusted projection is intentionally simple. It is for
        # sizing, not a performance guarantee.
        projected_193_seconds = (
            (total_request_seconds / max(1, workers)) * (193.0 / n)
            if n else None
        )
        by_stream[stream] = {
            "request_count": n,
            "total_rows": total_rows,
            "total_request_seconds": round(total_request_seconds, 6),
            "mean_request_seconds": (
                round(total_request_seconds / n, 6) if n else None
            ),
            "p50_request_seconds": (
                round(percentile(elapsed_values, 0.50), 6) if n else None
            ),
            "p90_request_seconds": (
                round(percentile(elapsed_values, 0.90), 6) if n else None
            ),
            "max_request_seconds": (
                round(max(elapsed_values), 6) if n else None
            ),
            "weighted_rows_per_second": (
                round(total_rows / total_request_seconds, 3)
                if total_request_seconds > 0 else None
            ),
            "fallback_request_count": fallback_count,
            "fallback_rate": round(fallback_count / n, 6) if n else None,
            "fallback_expiration_count": fallback_expirations,
            "projected_193_symbol_wall_minutes_at_current_workers": (
                round(projected_193_seconds / 60.0, 2)
                if projected_193_seconds is not None else None
            ),
        }

    quote = by_stream["at_time_quote"]
    projected_total_minutes = None
    if all(by_stream[s]["projected_193_symbol_wall_minutes_at_current_workers"] is not None
           for s in by_stream):
        projected_total_minutes = round(sum(
            by_stream[s]["projected_193_symbol_wall_minutes_at_current_workers"]
            for s in by_stream
        ), 2)

    base_summary_path = (
        repo / "artifacts/current_run/00_sources/options/"
        "thetadata_incremental_acquisition_v102_summary.json"
    )
    base_decision = None
    if base_summary_path.exists():
        try:
            base_decision = json.loads(
                base_summary_path.read_text(encoding="utf-8-sig")
            ).get("decision")
        except Exception:
            pass

    summary = {
        "artifact_type": "signalforge_thetadata_acquisition_throughput_instrumentation",
        "version": VERSION,
        "semantic_change_vs_v102": "none",
        "wrapped_runner": str(v102_path),
        "range": [start_date, end_date],
        "symbols_argument": symbols_arg or None,
        "workers": workers,
        "event_count": len(events),
        "wall_elapsed_seconds": round(wall_elapsed, 6),
        "by_stream": by_stream,
        "projected_193_symbol_one_session_total_minutes_at_current_workers": projected_total_minutes,
        "projection_warning": (
            "Simple concurrency-adjusted projection from sampled request-seconds; "
            "use for sizing only. Provider latency and chain-size distribution vary."
        ),
        "base_v102_decision": base_decision,
        "base_v102_returncode": rc,
        "fatal_error": fatal,
        "events_csv": str(events_path),
        "decision": (
            "THROUGHPUT_TELEMETRY_READY_FOR_SCALING_DECISION"
            if rc == 0 and events else
            "THROUGHPUT_TELEMETRY_BLOCKED"
        ),
        "next_gate": (
            "DECIDE_FULL_ACQUISITION_OR_TARGETED_QUOTE_OPTIMIZATION"
            if rc == 0 and events else
            "REPAIR_ONLY_TELEMETRY_OR_BASE_ACQUISITION_FAILURE"
        ),
    }
    atomic_json(summary_path, summary)

    print("\n--- v1.0.3 throughput compact ---")
    print(f"instrumented requests:                   {len(events):,}")
    print(f"whole options wall time:                 {wall_elapsed/60.0:.2f} min")
    for stream in ("greeks_eod", "open_interest", "at_time_quote"):
        x = by_stream[stream]
        print(
            f"{stream:<16} requests={x['request_count']:<3} "
            f"p50={x['p50_request_seconds']}s "
            f"p90={x['p90_request_seconds']}s "
            f"max={x['max_request_seconds']}s "
            f"proj193={x['projected_193_symbol_wall_minutes_at_current_workers']} min"
        )
    print(f"quote fallback requests:                 {quote['fallback_request_count']:,}")
    print(f"quote fallback rate:                     {quote['fallback_rate']}")
    print(f"quote fallback expirations:              {quote['fallback_expiration_count']:,}")
    print(f"projected 193-symbol total:               {projected_total_minutes} min")
    print(f"base acquisition decision:               {base_decision}")
    print(f"telemetry decision:                      {summary['decision']}")
    print(f"events:                                  {events_path}")
    print(f"summary:                                 {summary_path}")
    print(f"next gate:                               {summary['next_gate']}")

    if fatal:
        print(f"fatal:                                   {fatal}")

    return rc

if __name__ == "__main__":
    raise SystemExit(main())
