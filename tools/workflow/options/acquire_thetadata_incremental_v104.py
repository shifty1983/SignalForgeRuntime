from __future__ import annotations

import datetime as dt
import importlib.util
import inspect
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "1.0.4"
NY = ZoneInfo("America/New_York")
EXPIRATION_URL = "http://127.0.0.1:25503/v3/option/list/expirations"

def arg_value(name, default=None):
    try:
        i = sys.argv.index(name)
    except ValueError:
        return default
    return sys.argv[i + 1] if i + 1 < len(sys.argv) else default

def load_v102(repo: Path):
    path = repo / "tools/workflow/options/acquire_thetadata_incremental_v102.py"
    if not path.exists():
        raise RuntimeError(f"Permanent v1.0.2 runner missing: {path}")
    spec = importlib.util.spec_from_file_location("sf_thetadata_v102_runtime", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod, path

def rows_from_frame(mod, frame):
    helper = getattr(mod, "dataframe_rows", None)
    if helper:
        return helper(frame)
    if hasattr(frame, "to_dict"):
        return frame.to_dict(orient="records")
    if isinstance(frame, list):
        return frame
    raise RuntimeError(f"Unsupported ThetaData response type: {type(frame).__name__}")

def parse_expiration(value):
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    s = str(value).strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return dt.date.fromisoformat(s[:10])
    if len(s) >= 8 and s[:8].isdigit():
        return dt.datetime.strptime(s[:8], "%Y%m%d").date()
    raise ValueError(f"Unparseable expiration: {value!r}")

def expiration_values_from_json(payload):
    out = []
    def visit(x):
        if isinstance(x, dict):
            if "expiration" in x:
                try:
                    out.append(parse_expiration(x["expiration"]))
                except Exception:
                    pass
            for key in ("response","data","rows","result","results"):
                if key in x:
                    visit(x[key])
        elif isinstance(x, list):
            for y in x:
                visit(y)
        elif isinstance(x, str):
            try:
                out.append(parse_expiration(x))
            except Exception:
                pass
    visit(payload)
    return sorted(set(out))

def list_expirations_http(symbol, requested_date):
    qs = urllib.parse.urlencode({"symbol": symbol, "format": "json"})
    req = urllib.request.Request(
        EXPIRATION_URL + "?" + qs,
        headers={"Accept": "application/json", "User-Agent": "SignalForgeCurrentDayAcquisition/1.0.4"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        payload = json.loads(r.read().decode("utf-8"))
    expirations = expiration_values_from_json(payload)
    active = [x for x in expirations if x >= requested_date]
    if not active:
        raise RuntimeError(
            f"ThetaData expiration list returned no active expirations for "
            f"{symbol} on {requested_date}"
        )
    return active

_exp_cache = {}
_exp_lock = threading.Lock()

def get_expirations(symbol, requested_date):
    key = (symbol.upper(), requested_date.isoformat())
    with _exp_lock:
        cached = _exp_cache.get(key)
    if cached is not None:
        return cached
    values = list_expirations_http(symbol, requested_date)
    with _exp_lock:
        _exp_cache[key] = values
    print(
        f"[CURRENT-DAY EXPIRATIONS] {symbol:<6} {requested_date} "
        f"active={len(values)} first={values[0]} last={values[-1]}",
        flush=True,
    )
    return values

def call_filtered(method, kwargs):
    sig = inspect.signature(method)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        return method(**kwargs)
    return method(**{k:v for k,v in kwargs.items() if k in sig.parameters})

def explicit_greeks(client, mod, symbol, requested_date, expiration):
    frame = call_filtered(client.option_history_greeks_eod, {
        "symbol": symbol,
        "expiration": expiration,
        "strike": "*",
        "right": "both",
        "start_date": requested_date,
        "end_date": requested_date,
    })
    return rows_from_frame(mod, frame)

def explicit_oi(client, mod, symbol, requested_date, expiration):
    frame = call_filtered(client.option_history_open_interest, {
        "symbol": symbol,
        "expiration": expiration,
        "strike": "*",
        "right": "both",
        "start_date": requested_date,
        "end_date": requested_date,
    })
    return rows_from_frame(mod, frame)

def explicit_quote(client, v102, mod, symbol, requested_date, expiration, obs_time):
    return v102.quote_specific(
        client, mod, symbol, requested_date, expiration, obs_time, 1
    )

def current_day_fetch(
    v102, mod, client, authority, stream, symbol, session,
    max_attempts, expiration_attempts
):
    requested_date = dt.date.fromisoformat(str(session["date"])[:10])

    if stream == "greeks_eod":
        now_et = dt.datetime.now(NY)
        ready_at = dt.datetime.combine(requested_date, dt.time(17,20), NY)
        if now_et < ready_at:
            raise RuntimeError(
                "CURRENT_DAY_GREEKS_NOT_YET_AVAILABLE: "
                f"gated until {ready_at.isoformat()}"
            )

    expirations = get_expirations(symbol, requested_date)
    rows = []
    provider_no_data_expirations = []
    started = time.perf_counter()

    for idx, expiration in enumerate(expirations, 1):
        last = None
        exp_rows = None
        for attempt in range(1, expiration_attempts + 1):
            try:
                if stream == "greeks_eod":
                    exp_rows = explicit_greeks(client, mod, symbol, requested_date, expiration)
                elif stream == "open_interest":
                    exp_rows = explicit_oi(client, mod, symbol, requested_date, expiration)
                elif stream == "at_time_quote":
                    exp_rows = explicit_quote(
                        client, v102, mod, symbol, requested_date, expiration,
                        session["observation_time_et"]
                    )
                else:
                    raise RuntimeError(f"Unsupported stream: {stream}")
                break
            except Exception as exc:
                last = exc
                if mod.provider_no_data_exception(exc):
                    provider_no_data_expirations.append(expiration.isoformat())
                    exp_rows = []
                    break
                if mod.fatal_direct_exception(exc):
                    raise
                if attempt < expiration_attempts:
                    time.sleep(min(5, 1.5 ** attempt))

        if exp_rows is None:
            raise RuntimeError(
                f"{stream} {symbol} {requested_date} expiration {expiration} "
                f"failed after {expiration_attempts}: {type(last).__name__}: {last}"
            )
        rows.extend(exp_rows)

        if idx <= 3 or idx % 10 == 0 or idx == len(expirations):
            print(
                f"[CURRENT-DAY {stream} {symbol}] expiration "
                f"{idx:>3}/{len(expirations)} {expiration} "
                f"rows_total={len(rows):,}",
                flush=True,
            )

    elapsed = time.perf_counter() - started
    note = (
        f"current_day_explicit_expiration_count={len(expirations)};"
        f"provider_no_data_expirations={len(provider_no_data_expirations)};"
        f"elapsed_seconds={elapsed:.3f}"
    )
    print(
        f"[CURRENT-DAY {stream:<15}] {symbol:<6} "
        f"expirations={len(expirations)} rows={len(rows):,} "
        f"elapsed={elapsed:.1f}s "
        f"provider_no_data_exp={len(provider_no_data_expirations)}",
        flush=True,
    )
    if not rows:
        return "provider_no_data", [], 1, note
    return "complete", rows, 1, note

def main():
    repo_arg = arg_value("--repository-root")
    if not repo_arg:
        raise RuntimeError("--repository-root is required")
    repo = Path(repo_arg).resolve()
    v102, v102_path = load_v102(repo)
    original_fetch = v102.fetch_one

    telemetry = []
    telemetry_lock = threading.Lock()

    def fetch_current_aware(
        mod, client, authority, stream, symbol, session,
        max_attempts, expiration_attempts
    ):
        requested_date = dt.date.fromisoformat(str(session["date"])[:10])
        is_current = requested_date == dt.datetime.now(NY).date()
        mode = "current_day_explicit_expirations" if is_current else "historical_v102"
        t0 = time.perf_counter()
        result = None
        error = None
        try:
            if is_current:
                result = current_day_fetch(
                    v102, mod, client, authority, stream, symbol, session,
                    max_attempts, expiration_attempts
                )
            else:
                result = original_fetch(
                    mod, client, authority, stream, symbol, session,
                    max_attempts, expiration_attempts
                )
            return result
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            elapsed = time.perf_counter() - t0
            status = result[0] if result else "failed"
            rows = result[1] if result else []
            note = result[3] if result else None
            event = {
                "stream": stream,
                "symbol": symbol,
                "quote_date": str(session.get("date")),
                "mode": mode,
                "status": status,
                "row_count": len(rows) if isinstance(rows, (list,tuple)) else 0,
                "elapsed_seconds": round(elapsed, 6),
                "note": note,
                "error": error,
            }
            with telemetry_lock:
                telemetry.append(event)

    v102.fetch_one = fetch_current_aware

    wall0 = time.perf_counter()
    rc = 0
    fatal = None
    try:
        rc = int(v102.main() or 0)
    except SystemExit as exc:
        rc = int(exc.code or 0)
    except Exception as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        rc = 1
    wall = time.perf_counter() - wall0

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "thetadata_current_day_acquisition_v104"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    telemetry_path = out_dir / "current_day_request_telemetry_v104.json"
    telemetry_path.write_text(
        json.dumps(telemetry, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    by_stream = {}
    current_events = [e for e in telemetry if e["mode"] == "current_day_explicit_expirations"]
    for stream in ("greeks_eod","open_interest","at_time_quote"):
        xs = [e for e in current_events if e["stream"] == stream]
        by_stream[stream] = {
            "request_count": len(xs),
            "complete_count": sum(e["status"] == "complete" for e in xs),
            "provider_no_data_count": sum(e["status"] == "provider_no_data" for e in xs),
            "failed_count": sum(e["status"] == "failed" for e in xs),
            "row_count": sum(int(e["row_count"]) for e in xs),
            "request_seconds": round(sum(float(e["elapsed_seconds"]) for e in xs), 6),
        }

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
        "artifact_type": "signalforge_thetadata_current_day_expiration_aware_acquisition",
        "version": VERSION,
        "wrapped_runner": str(v102_path),
        "current_day_mode": "explicit_expiration_decomposition",
        "historical_mode": "unchanged_v102",
        "wall_elapsed_seconds": round(wall, 6),
        "current_day_event_count": len(current_events),
        "by_stream": by_stream,
        "base_v102_decision": base_decision,
        "base_returncode": rc,
        "fatal_error": fatal,
        "decision": (
            "CURRENT_DAY_EXPIRATION_AWARE_ACQUISITION_READY"
            if rc == 0 and base_decision == "THETADATA_RAW_ACQUISITION_READY"
            else "CURRENT_DAY_EXPIRATION_AWARE_ACQUISITION_BLOCKED"
        ),
        "telemetry": str(telemetry_path),
        "next_gate": (
            "FULL_CURRENT_DAY_OPTIONS_ACQUISITION"
            if rc == 0 and base_decision == "THETADATA_RAW_ACQUISITION_READY"
            else "REPAIR_ONLY_CURRENT_DAY_ACQUISITION_BLOCKER"
        )
    }
    summary_path = out_dir / "thetadata_current_day_acquisition_v104_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    print("\n--- v1.0.4 current-day compact ---")
    for stream in ("greeks_eod","open_interest","at_time_quote"):
        x = by_stream[stream]
        print(
            f"{stream:<16} requests={x['request_count']:<3} "
            f"complete={x['complete_count']:<3} "
            f"provider_no_data={x['provider_no_data_count']:<3} "
            f"failed={x['failed_count']:<3} rows={x['row_count']:,} "
            f"request_s={x['request_seconds']}"
        )
    print(f"whole options wall:                      {wall/60.0:.2f} min")
    print(f"base acquisition decision:               {base_decision}")
    print(f"decision:                                {summary['decision']}")
    print(f"summary:                                 {summary_path}")
    print(f"next gate:                               {summary['next_gate']}")
    if fatal:
        print(f"fatal:                                    {fatal}")
    return rc

if __name__ == "__main__":
    raise SystemExit(main())
