from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc

def utc_now():
    return dt.datetime.now(UTC).isoformat().replace("+00:00", "Z")

def parse_date(v):
    return dt.date.fromisoformat(str(v)[:10])

def validate_range(start, end):
    a, b = parse_date(start), parse_date(end)
    if b < a:
        raise ValueError(f"EndDate {end} precedes StartDate {start}")
    return a, b

def atomic_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, path)

def sha256_file(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()

def load_dotenv(repo: Path):
    candidates = [repo / ".env", repo / "config/.env"]
    for p in candidates:
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v

def http_json(url, *, timeout=60, attempts=4, headers=None):
    headers = {
        "User-Agent": "SignalForgeDataAcquisition/1.0.2",
        "Accept": "application/json",
        **(headers or {}),
    }
    last = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as exc:
            last = exc
            if attempt >= attempts:
                break
            time.sleep(min(10, 1.5 ** attempt))
    raise RuntimeError(f"HTTP JSON request failed after {attempts} attempts: {type(last).__name__}: {last}")

def resolve_trading_sessions(repo: Path, start: dt.date, end: dt.date):
    """
    Prefer an exchange-calendar package. Fall back to a conservative NYSE
    holiday implementation. Every returned item has date + close/checkpoint.
    """
    sessions = []

    # Preferred: exchange_calendars.
    try:
        import exchange_calendars as xcals
        cal = xcals.get_calendar("XNYS")
        schedule = cal.schedule.loc[str(start):str(end)]
        for idx, row in schedule.iterrows():
            d = idx.date() if hasattr(idx, "date") else parse_date(idx)
            close = row["market_close"]
            if hasattr(close, "to_pydatetime"):
                close = close.to_pydatetime()
            close = close.astimezone(NY)
            normal_checkpoint = dt.datetime.combine(d, dt.time(15,45), NY)
            checkpoint = min(normal_checkpoint, close - dt.timedelta(minutes=15))
            sessions.append({
                "date": d.isoformat(),
                "market_close_et": close.isoformat(),
                "observation_time_et": checkpoint.strftime("%H:%M:%S"),
                "is_early_close": close.time() < dt.time(16,0),
                "calendar_source": "exchange_calendars:XNYS",
            })
        return sessions
    except Exception:
        pass

    # Secondary: pandas_market_calendars.
    try:
        import pandas_market_calendars as mcal
        cal = mcal.get_calendar("NYSE")
        schedule = cal.schedule(start_date=start.isoformat(), end_date=end.isoformat())
        for idx, row in schedule.iterrows():
            d = idx.date() if hasattr(idx, "date") else parse_date(idx)
            close = row["market_close"]
            if hasattr(close, "to_pydatetime"):
                close = close.to_pydatetime()
            close = close.astimezone(NY)
            normal_checkpoint = dt.datetime.combine(d, dt.time(15,45), NY)
            checkpoint = min(normal_checkpoint, close - dt.timedelta(minutes=15))
            sessions.append({
                "date": d.isoformat(),
                "market_close_et": close.isoformat(),
                "observation_time_et": checkpoint.strftime("%H:%M:%S"),
                "is_early_close": close.time() < dt.time(16,0),
                "calendar_source": "pandas_market_calendars:NYSE",
            })
        return sessions
    except Exception:
        pass

    # Conservative fallback for standard closures. It is intentionally
    # explicit in provenance; exceptional closures require a calendar package.
    from datetime import timedelta
    def nth_weekday(year, month, weekday, n):
        d = dt.date(year, month, 1)
        while d.weekday() != weekday:
            d += timedelta(days=1)
        return d + timedelta(days=7*(n-1))
    def last_weekday(year, month, weekday):
        if month == 12:
            d = dt.date(year+1,1,1)-timedelta(days=1)
        else:
            d = dt.date(year,month+1,1)-timedelta(days=1)
        while d.weekday()!=weekday:
            d -= timedelta(days=1)
        return d
    def observed_fixed(y,m,d):
        x=dt.date(y,m,d)
        if x.weekday()==5: return x-timedelta(days=1)
        if x.weekday()==6: return x+timedelta(days=1)
        return x
    def easter(year):
        a=year%19;b=year//100;c=year%100;d=b//4;e=b%4;f=(b+8)//25;g=(b-f+1)//3
        h=(19*a+b-d-g+15)%30;i=c//4;k=c%4;l=(32+2*e+2*i-h-k)%7
        m=(a+11*h+22*l)//451
        month=(h+l-7*m+114)//31
        day=((h+l-7*m+114)%31)+1
        return dt.date(year,month,day)
    def holidays(y):
        hs={
            observed_fixed(y,1,1),
            nth_weekday(y,1,0,3),  # MLK
            nth_weekday(y,2,0,3),  # Presidents
            easter(y)-timedelta(days=2),  # Good Friday
            last_weekday(y,5,0),  # Memorial
            observed_fixed(y,7,4),
            nth_weekday(y,9,0,1), # Labor
            nth_weekday(y,11,3,4),# Thanksgiving
            observed_fixed(y,12,25),
        }
        if y>=2022:
            hs.add(observed_fixed(y,6,19))
        return hs
    d=start
    while d<=end:
        if d.weekday()<5 and d not in holidays(d.year):
            early=False
            # Day after Thanksgiving.
            if d == nth_weekday(d.year,11,3,4)+timedelta(days=1):
                early=True
            # Standard July 3 early close when it is an exchange day.
            if d.month==7 and d.day==3 and d.weekday()<5 and d not in holidays(d.year):
                early=True
            # Christmas Eve when it is a weekday/session.
            if d.month==12 and d.day==24 and d.weekday()<5 and d not in holidays(d.year):
                early=True
            close_t=dt.time(13,0) if early else dt.time(16,0)
            checkpoint_t=dt.time(12,45) if early else dt.time(15,45)
            sessions.append({
                "date": d.isoformat(),
                "market_close_et": dt.datetime.combine(d,close_t,NY).isoformat(),
                "observation_time_et": checkpoint_t.strftime("%H:%M:%S"),
                "is_early_close": early,
                "calendar_source": "signalforge_conservative_nyse_fallback",
            })
        d += timedelta(days=1)
    return sessions

def load_research_symbols(repo: Path):
    manifest = (
        repo / "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
        "options_data/thetadata_option_observation_authority_v1571/manifests/"
        "shard_manifest_v1571.json"
    )
    payload = json.loads(manifest.read_text(encoding="utf-8-sig"))
    symbols = sorted({
        str(x.get("symbol") or str(x.get("shard_id","")).rsplit("_",1)[0]).upper()
        for x in payload.get("shards", [])
        if x.get("symbol") or x.get("shard_id")
    })
    symbols = [s for s in symbols if s and s != "GLDM"]
    if len(symbols) != 193:
        raise RuntimeError(f"Expected 193 research symbols from certified options manifest; found {len(symbols)}")
    return symbols, manifest
