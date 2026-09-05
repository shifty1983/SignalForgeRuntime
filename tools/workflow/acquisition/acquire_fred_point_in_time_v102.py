from __future__ import annotations

import argparse
import json
import os
import sqlite3
import urllib.parse
from pathlib import Path

import zstandard as zstd

from acquisition_common_v102 import (
    atomic_json, http_json, load_dotenv, resolve_trading_sessions,
    utc_now, validate_range
)

VERSION="1.0.2"
SERIES=(
    "ANFCI","BAMLH0A0HYM2","CPIAUCSL","CPILFESL","DGS10","DGS2",
    "FEDFUNDS","GDPC1","INDPRO","M2SL","NFCI","PAYEMS","PCEPI","PCEPILFE",
    "RESBALNS","T10Y2Y","USREC","VIXCLS","W875RX1","WALCL"
)

def args():
    p=argparse.ArgumentParser()
    p.add_argument("--repository-root",required=True)
    p.add_argument("--start-date",required=True)
    p.add_argument("--end-date",required=True)
    p.add_argument("--force",action="store_true")
    p.add_argument("--dry-run",action="store_true")
    p.add_argument("--lookback-years",type=int,default=5)
    return p.parse_args()

def init_db(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(str(path))
    c.execute("""create table if not exists requests(
        decision_date text not null,
        series_id text not null,
        status text not null,
        observation_count integer,
        snapshot_path text,
        error text,
        completed_utc text,
        primary key(decision_date,series_id)
    )""")
    c.commit(); return c

def write_snapshot(path, payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".partial")
    cctx=zstd.ZstdCompressor(level=6)
    raw=json.dumps(payload,sort_keys=True,separators=(",",":")).encode("utf-8")
    with tmp.open("wb") as f:
        f.write(cctx.compress(raw))
    os.replace(tmp,path)

def main():
    a=args()
    repo=Path(a.repository_root).resolve()
    start,end=validate_range(a.start_date,a.end_date)
    sessions=resolve_trading_sessions(repo,start,end)
    load_dotenv(repo)
    api_key=os.environ.get("FRED_API_KEY","").strip()

    authority=repo/"data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/fred_data/fred_point_in_time_authority_v100"
    out=repo/"artifacts/current_run/00_sources/fred"
    out.mkdir(parents=True,exist_ok=True)
    summary_path=out/"fred_acquisition_v102_summary.json"

    print("\n--- FRED point-in-time acquisition v1.0.2 ---")
    print(f"range:                    {a.start_date} -> {a.end_date}")
    print(f"trading sessions:         {len(sessions):,}")
    print(f"series:                   {len(SERIES):,}")
    print(f"authority:                {authority}")
    print("point-in-time rule:       realtime_start = realtime_end = decision date")
    print(f"dry run:                  {a.dry_run}")

    blockers=[]
    if not api_key:
        blockers.append("FRED_API_KEY_missing")
    if not sessions:
        blockers.append("no_trading_sessions")

    if a.dry_run:
        payload={
            "artifact_type":"signalforge_fred_acquisition_preflight",
            "version":VERSION,
            "range":[a.start_date,a.end_date],
            "session_count":len(sessions),
            "series_count":len(SERIES),
            "fred_api_key_present":bool(api_key),
            "blocker_count":len(blockers),
            "blockers":blockers,
            "decision":"FRED_ACQUISITION_PREFLIGHT_READY" if not blockers else "FRED_ACQUISITION_PREFLIGHT_BLOCKED"
        }
        atomic_json(summary_path,payload)
        print(f"decision:                 {payload['decision']}")
        print(f"summary:                  {summary_path}")
        return 0 if not blockers else 2

    if blockers:
        raise RuntimeError(";".join(blockers))

    conn=init_db(authority/"state/fred_acquisition_state_v100.sqlite")
    total_obs=0
    failures=[]
    completed=0

    for session in sessions:
        d=session["date"]
        snapshot_path=authority/f"snapshots/year={d[:4]}/month={d[5:7]}/{d}.json.zst"

        existing={
            r[0]:r for r in conn.execute(
                "select series_id,status,observation_count,snapshot_path,error from requests where decision_date=?",
                (d,)
            )
        }
        if (
            not a.force
            and len(existing)==len(SERIES)
            and all(existing.get(s) and existing[s][1]=="complete" for s in SERIES)
            and snapshot_path.exists()
        ):
            print(f"[FRED] {d} already complete")
            completed += len(SERIES)
            continue

        day_payload={
            "artifact_type":"signalforge_fred_point_in_time_snapshot",
            "version":"1.0.0",
            "decision_date":d,
            "calendar_session":session,
            "series":{},
            "acquired_utc":utc_now(),
        }

        from datetime import date
        obs_start=date(max(1776,int(d[:4])-a.lookback_years),1,1).isoformat()

        day_ok=True
        for idx,series_id in enumerate(SERIES,1):
            qs=urllib.parse.urlencode({
                "series_id":series_id,
                "api_key":api_key,
                "file_type":"json",
                "realtime_start":d,
                "realtime_end":d,
                "observation_start":obs_start,
                "observation_end":d,
                "sort_order":"asc",
                "limit":100000,
            })
            url="https://api.stlouisfed.org/fred/series/observations?"+qs
            try:
                response=http_json(url,timeout=60,attempts=4)
                observations=response.get("observations") or []
                bad_future=[
                    x for x in observations
                    if str(x.get("date") or "")[:10] > d
                ]
                if bad_future:
                    raise RuntimeError(f"{len(bad_future)} future observation rows")
                day_payload["series"][series_id]={
                    "response_meta":{
                        k:v for k,v in response.items() if k!="observations"
                    },
                    "observations":observations,
                }
                conn.execute(
                    """insert into requests(decision_date,series_id,status,observation_count,snapshot_path,error,completed_utc)
                       values(?,?,?,?,?,?,?)
                       on conflict(decision_date,series_id) do update set
                         status=excluded.status,observation_count=excluded.observation_count,
                         snapshot_path=excluded.snapshot_path,error=excluded.error,
                         completed_utc=excluded.completed_utc""",
                    (d,series_id,"complete",len(observations),str(snapshot_path),None,utc_now())
                )
                conn.commit()
                total_obs += len(observations)
                completed += 1
            except Exception as exc:
                day_ok=False
                failures.append({"decision_date":d,"series_id":series_id,"error":f"{type(exc).__name__}: {exc}"})
                conn.execute(
                    """insert into requests(decision_date,series_id,status,observation_count,snapshot_path,error,completed_utc)
                       values(?,?,?,?,?,?,?)
                       on conflict(decision_date,series_id) do update set
                         status=excluded.status,observation_count=excluded.observation_count,
                         snapshot_path=excluded.snapshot_path,error=excluded.error,
                         completed_utc=excluded.completed_utc""",
                    (d,series_id,"failed",0,str(snapshot_path),str(exc),utc_now())
                )
                conn.commit()

        if day_ok:
            write_snapshot(snapshot_path,day_payload)
            print(f"[FRED] {d} complete series={len(SERIES)}")
        else:
            print(f"[FRED] {d} BLOCKED")

    expected=len(sessions)*len(SERIES)
    state_rows=conn.execute(
        "select decision_date,series_id,status from requests where decision_date>=? and decision_date<=?",
        (a.start_date,a.end_date)
    ).fetchall()
    state={(r[0],r[1]):r[2] for r in state_rows}
    missing=[]
    for session in sessions:
        for s in SERIES:
            if state.get((session["date"],s))!="complete":
                missing.append((session["date"],s))

    blockers=[]
    if missing: blockers.append(f"incomplete_series_states:{len(missing)}")
    decision="FRED_ACQUISITION_READY" if not blockers else "FRED_ACQUISITION_BLOCKED"
    payload={
        "artifact_type":"signalforge_fred_point_in_time_acquisition",
        "version":VERSION,
        "range":[a.start_date,a.end_date],
        "session_count":len(sessions),
        "series_count":len(SERIES),
        "expected_request_states":expected,
        "complete_request_states":expected-len(missing),
        "observation_rows_fetched_this_run":total_obs,
        "failure_count":len(failures),
        "failures":failures[:100],
        "blocker_count":len(blockers),
        "blockers":blockers,
        "authority_root":str(authority),
        "decision":decision
    }
    atomic_json(summary_path,payload)
    print("\n--- FRED compact ---")
    print(f"complete states:          {expected-len(missing):,} / {expected:,}")
    print(f"failures:                 {len(failures):,}")
    print(f"blocker count:            {len(blockers):,}")
    print(f"decision:                 {decision}")
    print(f"summary:                  {summary_path}")
    conn.close()
    return 0 if not blockers else 2

if __name__=="__main__":
    raise SystemExit(main())
