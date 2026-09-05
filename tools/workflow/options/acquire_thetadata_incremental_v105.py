from __future__ import annotations

import datetime as dt
import importlib.util
import inspect
import json
import sys
import threading
import time
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "1.0.5"
NY = ZoneInfo("America/New_York")
CURRENT_DAY_CONSTRAINT = "cannot fetch current-day data without specifying an expiration"

def arg_value(name, default=None):
    try:
        i = sys.argv.index(name)
    except ValueError:
        return default
    return sys.argv[i + 1] if i + 1 < len(sys.argv) else default

def load_v102(repo: Path):
    path = repo / "tools/workflow/options/acquire_thetadata_incremental_v102.py"
    if not path.exists():
        raise RuntimeError(f"Permanent v1.0.2 Options runner missing: {path}")
    spec = importlib.util.spec_from_file_location("sf_acquire_thetadata_v102_runtime", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod, path

def dataframe_rows(mod, obj):
    helper = getattr(mod, "dataframe_rows", None)
    if callable(helper):
        return helper(obj)
    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict):
        try:
            return obj.to_dict(orient="records")
        except TypeError:
            pass
    to_dicts = getattr(obj, "to_dicts", None)
    if callable(to_dicts):
        return obj.to_dicts()
    if isinstance(obj, list):
        return obj
    raise RuntimeError(f"Cannot convert ThetaData response to rows: {type(obj)!r}")

def as_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    if "T" in s:
        s = s.split("T", 1)[0]
    s = s.replace("/", "-")
    if len(s) == 8 and s.isdigit():
        return dt.datetime.strptime(s, "%Y%m%d").date()
    return dt.date.fromisoformat(s[:10])

def expiration_from_row(row):
    for key in ("expiration", "expiration_date", "expiry", "expiry_date"):
        if key in row and row[key] not in (None, ""):
            return as_date(row[key])
    return None

def expiration_list_method(client):
    candidates = (
        "option_list_expirations",
        "option_expirations",
        "list_option_expirations",
    )
    for name in candidates:
        method = getattr(client, name, None)
        if callable(method):
            return name, method
    relevant = sorted(
        n for n in dir(client)
        if "expir" in n.lower() and ("option" in n.lower() or "list" in n.lower())
    )
    raise RuntimeError(
        "THETACLIENT_EXPIRATION_LIST_METHOD_NOT_AVAILABLE: "
        f"known candidates absent; relevant={relevant[:50]}"
    )

_expiration_cache = {}
_expiration_lock = threading.Lock()

def list_active_expirations(client, mod, symbol, requested_date):
    key = (symbol.upper(), requested_date.isoformat())
    with _expiration_lock:
        cached = _expiration_cache.get(key)
    if cached is not None:
        return cached

    method_name, method = expiration_list_method(client)
    started = time.perf_counter()
    response = method(symbol=symbol)
    rows = dataframe_rows(mod, response)
    expirations = sorted({
        exp for exp in (expiration_from_row(row) for row in rows)
        if exp is not None and exp >= requested_date
    })
    elapsed = time.perf_counter() - started

    if not expirations:
        raise RuntimeError(
            f"THETACLIENT_EXPIRATION_LIST_EMPTY: {symbol} {requested_date} "
            f"method={method_name} rows={len(rows)}"
        )

    with _expiration_lock:
        _expiration_cache[key] = expirations

    print(
        f"[THETACLIENT EXPIRATIONS] {symbol:<6} {requested_date} "
        f"method={method_name} active={len(expirations)} "
        f"first={expirations[0]} last={expirations[-1]} "
        f"elapsed={elapsed:.2f}s",
        flush=True,
    )
    return expirations

def stream_method(client, mod, stream):
    direct_name = getattr(mod, "direct_method_name", None)
    if callable(direct_name):
        try:
            name = direct_name(stream)
            method = getattr(client, name, None)
            if callable(method):
                return name, method
        except Exception:
            pass
    fallback = {
        "greeks_eod": "option_history_greeks_eod",
        "open_interest": "option_history_open_interest",
        "at_time_quote": "option_at_time_quote",
    }[stream]
    method = getattr(client, fallback, None)
    if not callable(method):
        raise RuntimeError(f"ThetaClient missing required method: {fallback}")
    return fallback, method

def request_expiration_rows(client, mod, stream, symbol, requested_date, expiration):
    method_name, method = stream_method(client, mod, stream)
    sig = inspect.signature(method)
    kwargs = {
        "symbol": symbol,
        "expiration": expiration,
        "strike": "*",
        "right": "both",
        "start_date": requested_date,
        "end_date": requested_date,
    }
    # EOD Greeks and OI should not require a time parameter.
    allowed = set(sig.parameters)
    if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        kwargs = {k: v for k, v in kwargs.items() if k in allowed}

    response = method(**kwargs)
    return dataframe_rows(mod, response), method_name

def explicit_expiration_stream(
    client, mod, stream, symbol, session, expiration_attempts
):
    requested_date = dt.date.fromisoformat(str(session["date"])[:10])
    expirations = list_active_expirations(client, mod, symbol, requested_date)

    all_rows = []
    provider_no_data = []
    attempts_used = []
    started = time.perf_counter()
    method_name = None

    for idx, expiration in enumerate(expirations, 1):
        last = None
        rows = None
        used = 0
        for attempt in range(1, expiration_attempts + 1):
            used = attempt
            try:
                rows, method_name = request_expiration_rows(
                    client, mod, stream, symbol, requested_date, expiration
                )
                break
            except Exception as exc:
                last = exc
                if mod.provider_no_data_exception(exc):
                    provider_no_data.append(expiration.isoformat())
                    rows = []
                    break
                if mod.fatal_direct_exception(exc):
                    raise
                if attempt < expiration_attempts:
                    if mod.transient_backend_exception(exc):
                        time.sleep(min(10, 2 * attempt))
                    else:
                        time.sleep(min(5, 1.5 ** attempt))

        if rows is None:
            raise RuntimeError(
                f"{stream} {symbol} {requested_date} expiration={expiration} "
                f"failed after {expiration_attempts}: "
                f"{type(last).__name__}: {last}"
            )

        attempts_used.append(used)
        all_rows.extend(rows)

        if idx <= 3 or idx % 10 == 0 or idx == len(expirations):
            print(
                f"[CURRENT-DAY {stream} {symbol}] "
                f"expiration {idx:>3}/{len(expirations)} "
                f"{expiration} rows_total={len(all_rows):,}",
                flush=True,
            )

    elapsed = time.perf_counter() - started
    note = (
        f"current_day_thetaclient_expiration_decomposition;"
        f"method={method_name};"
        f"expiration_count={len(expirations)};"
        f"provider_no_data_expirations={len(provider_no_data)};"
        f"max_attempts_used={max(attempts_used) if attempts_used else 0};"
        f"elapsed_seconds={elapsed:.3f}"
    )

    print(
        f"[CURRENT-DAY {stream:<15}] {symbol:<6} "
        f"expirations={len(expirations)} rows={len(all_rows):,} "
        f"provider_no_data_exp={len(provider_no_data)} "
        f"elapsed={elapsed:.1f}s",
        flush=True,
    )

    if not all_rows:
        return "provider_no_data", [], max(attempts_used or [1]), note
    return "complete", all_rows, max(attempts_used or [1]), note

def provider_current_day_constraint(exc):
    return CURRENT_DAY_CONSTRAINT in str(exc).lower()

def current_day_fetch(
    v102, mod, client, authority, stream, symbol, session,
    max_attempts, expiration_attempts
):
    requested_date = dt.date.fromisoformat(str(session["date"])[:10])

    # The observed provider restriction is specific and deterministic for
    # current-day wildcard EOD Greeks. Do not burn the v1.0.2 retry budget.
    if stream == "greeks_eod":
        return explicit_expiration_stream(
            client, mod, stream, symbol, session, expiration_attempts
        )

    # OI and at-time quote retain their proven wildcard path. We make exactly
    # one probe so an identical current-day provider restriction can be routed
    # immediately rather than consuming four retries.
    try:
        rows = mod.direct_request_sync(client, stream, symbol, session)
        return "complete", rows, 1, None
    except Exception as first:
        if mod.provider_no_data_exception(first):
            return "provider_no_data", [], 1, f"{type(first).__name__}: {first}"

        if provider_current_day_constraint(first):
            if stream == "open_interest":
                return explicit_expiration_stream(
                    client, mod, stream, symbol, session, expiration_attempts
                )
            if stream == "at_time_quote":
                rows = v102.quote_fallback(
                    client, mod, authority, symbol, session, expiration_attempts
                )
                return (
                    "complete", rows, 1,
                    "current_day_wildcard_constraint_existing_greeks_quote_decomposition_used"
                )

        if mod.fatal_direct_exception(first):
            raise

        # Any other condition follows the existing permanent v1.0.2 retry and
        # quote-fallback policy unchanged.
        return v102_fetch_original(
            mod, client, authority, stream, symbol, session,
            max_attempts, expiration_attempts
        )

def main():
    repo_arg = arg_value("--repository-root")
    if not repo_arg:
        raise RuntimeError("--repository-root is required")
    repo = Path(repo_arg).resolve()
    v102, v102_path = load_v102(repo)

    global v102_fetch_original
    v102_fetch_original = v102.fetch_one

    telemetry = []
    telemetry_lock = threading.Lock()

    def fetch_thetaclient_current_aware(
        mod, client, authority, stream, symbol, session,
        max_attempts, expiration_attempts
    ):
        requested_date = dt.date.fromisoformat(str(session["date"])[:10])
        today_et = dt.datetime.now(NY).date()
        is_current = requested_date == today_et
        mode = "current_day_thetaclient_adapter" if is_current else "historical_v102"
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
                result = v102_fetch_original(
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
                "row_count": len(rows) if isinstance(rows, (list, tuple)) else 0,
                "elapsed_seconds": round(elapsed, 6),
                "note": note,
                "error": error,
            }
            with telemetry_lock:
                telemetry.append(event)

    v102.fetch_one = fetch_thetaclient_current_aware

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
        "thetadata_current_day_thetaclient_adapter_v105"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    telemetry_path = out_dir / "request_telemetry_v105.json"
    telemetry_path.write_text(
        json.dumps(telemetry, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    current_events = [e for e in telemetry if e["mode"] == "current_day_thetaclient_adapter"]
    by_stream = {}
    for stream in ("greeks_eod", "open_interest", "at_time_quote"):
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

    ready = rc == 0 and base_decision == "THETADATA_RAW_ACQUISITION_READY"
    summary = {
        "artifact_type": "signalforge_thetadata_current_day_thetaclient_adapter",
        "version": VERSION,
        "wrapped_permanent_runner": str(v102_path),
        "transport": "existing_certified_ThetaClient_only",
        "new_transport_dependencies": [],
        "historical_semantics": "unchanged_v102",
        "current_day_semantics": "explicit_expiration_greeks_with_bounded_constraint_fallbacks",
        "wall_elapsed_seconds": round(wall, 6),
        "current_day_event_count": len(current_events),
        "by_stream": by_stream,
        "base_v102_decision": base_decision,
        "base_returncode": rc,
        "fatal_error": fatal,
        "decision": (
            "CURRENT_DAY_THETACLIENT_ADAPTER_READY"
            if ready else
            "CURRENT_DAY_THETACLIENT_ADAPTER_BLOCKED"
        ),
        "telemetry": str(telemetry_path),
        "next_gate": (
            "ONE_SESSION_FULL_UNIVERSE_CURRENT_DAY_ACQUISITION"
            if ready else
            "REPAIR_ONLY_CURRENT_DAY_THETACLIENT_BLOCKER"
        ),
    }
    summary_path = out_dir / "thetadata_current_day_thetaclient_adapter_v105_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8"
    )

    print("\n--- v1.0.5 ThetaClient current-day compact ---")
    for stream in ("greeks_eod", "open_interest", "at_time_quote"):
        x = by_stream[stream]
        print(
            f"{stream:<16} requests={x['request_count']:<3} "
            f"complete={x['complete_count']:<3} "
            f"provider_no_data={x['provider_no_data_count']:<3} "
            f"failed={x['failed_count']:<3} "
            f"rows={x['row_count']:,} "
            f"request_s={x['request_seconds']}"
        )
    print(f"whole options wall:                      {wall/60.0:.2f} min")
    print(f"base acquisition decision:               {base_decision}")
    print(f"decision:                                {summary['decision']}")
    print(f"summary:                                 {summary_path}")
    print(f"next gate:                               {summary['next_gate']}")
    if fatal:
        print(f"fatal:                                   {fatal}")

    return rc

if __name__ == "__main__":
    raise SystemExit(main())
