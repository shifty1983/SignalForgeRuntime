from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import sqlite3
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

import zstandard as zstd

from acquisition_common_v102 import (
    atomic_json, http_json, load_research_symbols, resolve_trading_sessions,
    sha256_file, utc_now, validate_range
)

VERSION="1.0.2"
NY=ZoneInfo("America/New_York")

def args():
    p=argparse.ArgumentParser()
    p.add_argument("--repository-root",required=True)
    p.add_argument("--start-date",required=True)
    p.add_argument("--end-date",required=True)
    p.add_argument("--symbols",default="")
    p.add_argument("--force",action="store_true")
    p.add_argument("--dry-run",action="store_true")
    return p.parse_args()

def init_db(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(str(path))
    c.execute("""create table if not exists requests(
        symbol text not null,
        quote_date text not null,
        status text not null,
        row_count integer,
        provider text,
        error text,
        completed_utc text,
        primary key(symbol,quote_date)
    )""")
    c.commit(); return c

def row_date(row):
    return str(row["date"])[:10]

def iter_zst(path):
    if not path.exists():
        return
    d=zstd.ZstdDecompressor()
    with path.open("rb") as f, d.stream_reader(f) as r:
        b=io.BufferedReader(r,1024*1024)
        while True:
            line=b.readline()
            if not line: break
            if line.strip(): yield json.loads(line)

def write_shard(path, rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".partial")
    cctx=zstd.ZstdCompressor(level=6)
    count=0
    with tmp.open("wb") as f:
        with cctx.stream_writer(f,closefd=False) as w:
            for row in sorted(rows,key=lambda x:x["date"]):
                w.write((json.dumps(row,sort_keys=True,separators=(",",":"))+"\n").encode("utf-8"))
                count+=1
    os.replace(tmp,path)
    return count,sha256_file(path),path.stat().st_size

def physical_dates_for_symbol(authority, symbol, requested_dates):
    wanted=set(requested_dates)
    found=set()
    seen=set()
    for d in wanted:
        dd=dt.date.fromisoformat(d)
        q=((dd.month-1)//3)+1
        path=authority/f"raw/symbol={symbol}/year={dd.year}/q={q}.ndjson.zst"
        if str(path) in seen or not path.exists():
            continue
        seen.add(str(path))
        for row in iter_zst(path):
            rd=str(row.get("date") or "")[:10]
            if rd in wanted:
                found.add(rd)
    return found

def fetch_symbol(symbol,start,end):
    # Yahoo period2 is exclusive.
    p1=int(dt.datetime.combine(start-dt.timedelta(days=5),dt.time(),tzinfo=dt.timezone.utc).timestamp())
    p2=int(dt.datetime.combine(end+dt.timedelta(days=3),dt.time(),tzinfo=dt.timezone.utc).timestamp())
    url=(
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        +urllib.parse.quote(symbol,safe="")
        +"?"+urllib.parse.urlencode({
            "period1":p1,"period2":p2,"interval":"1d",
            "includeAdjustedClose":"true","events":"div,splits","includePrePost":"false"
        })
    )
    payload=http_json(url,timeout=45,attempts=4)
    chart=payload.get("chart") or {}
    if chart.get("error"):
        raise RuntimeError(str(chart["error"]))
    result=(chart.get("result") or [None])[0]
    if not result:
        raise RuntimeError("Yahoo chart returned no result")
    timestamps=result.get("timestamp") or []
    indicators=result.get("indicators") or {}
    quote=(indicators.get("quote") or [{}])[0]
    adj=(indicators.get("adjclose") or [{}])[0].get("adjclose") or [None]*len(timestamps)
    meta=result.get("meta") or {}
    rows={}
    for i,ts in enumerate(timestamps):
        d=dt.datetime.fromtimestamp(int(ts),tz=dt.timezone.utc).astimezone(NY).date().isoformat()
        def get(name):
            vals=quote.get(name) or []
            return vals[i] if i<len(vals) else None
        row={
            "symbol":symbol,
            "date":d,
            "open":get("open"),
            "high":get("high"),
            "low":get("low"),
            "close":get("close"),
            "adj_close":adj[i] if i<len(adj) else None,
            "volume":get("volume"),
            "provider":"yahoo_chart_v8",
            "currency":meta.get("currency"),
            "exchange_name":meta.get("exchangeName"),
            "exchange_timezone":meta.get("exchangeTimezoneName"),
        }
        if row["close"] is not None:
            rows[d]=row
    return rows

def main():
    a=args()
    repo=Path(a.repository_root).resolve()
    start,end=validate_range(a.start_date,a.end_date)
    sessions=resolve_trading_sessions(repo,start,end)
    expected_dates=[x["date"] for x in sessions]
    universe,universe_manifest=load_research_symbols(repo)
    if a.symbols:
        requested=sorted({x.strip().upper() for x in a.symbols.split(",") if x.strip()})
        unknown=sorted(set(requested)-set(universe))
        if unknown: raise RuntimeError(f"Symbols outside research universe: {unknown}")
        symbols=requested
    else:
        symbols=universe

    authority=repo/"data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/market_price/market_price_incremental_authority_v100"
    out=repo/"artifacts/current_run/00_sources/market_price"
    out.mkdir(parents=True,exist_ok=True)
    summary_path=out/"market_price_acquisition_v102_summary.json"

    print("\n--- Market Price acquisition v1.0.2 ---")
    print("provider:                 Yahoo Finance chart transport")
    print(f"range:                    {a.start_date} -> {a.end_date}")
    print(f"trading sessions:         {len(sessions):,}")
    print(f"symbols:                  {len(symbols):,}")
    print(f"authority:                {authority}")
    print(f"dry run:                  {a.dry_run}")

    if a.dry_run:
        payload={
            "artifact_type":"signalforge_market_price_acquisition_preflight",
            "version":VERSION,"range":[a.start_date,a.end_date],
            "session_count":len(sessions),"symbol_count":len(symbols),
            "universe_manifest":str(universe_manifest),
            "decision":"MARKET_PRICE_ACQUISITION_PREFLIGHT_READY" if sessions else "MARKET_PRICE_ACQUISITION_PREFLIGHT_BLOCKED"
        }
        atomic_json(summary_path,payload)
        print(f"decision:                 {payload['decision']}")
        print(f"summary:                  {summary_path}")
        return 0 if sessions else 2

    conn=init_db(authority/"state/market_price_acquisition_state_v100.sqlite")
    failures=[]
    fetched=0
    affected_shards={}

    for n,symbol in enumerate(symbols,1):
        physical_dates=physical_dates_for_symbol(authority,symbol,expected_dates)
        needed=[]
        for d in expected_dates:
            r=conn.execute(
                "select status from requests where symbol=? and quote_date=?",(symbol,d)
            ).fetchone()
            if a.force or not r or r[0]!="complete" or d not in physical_dates:
                needed.append(d)
        if not needed:
            if n<=10 or n%25==0: print(f"[MARKET {n:>3}/{len(symbols)}] {symbol} already complete")
            continue

        try:
            rows=fetch_symbol(symbol,start,end)
            for d in needed:
                row=rows.get(d)
                if row is None:
                    failures.append({"symbol":symbol,"quote_date":d,"error":"missing_completed_daily_bar"})
                    conn.execute(
                        """insert into requests(symbol,quote_date,status,row_count,provider,error,completed_utc)
                           values(?,?,?,?,?,?,?)
                           on conflict(symbol,quote_date) do update set
                             status=excluded.status,row_count=excluded.row_count,provider=excluded.provider,
                             error=excluded.error,completed_utc=excluded.completed_utc""",
                        (symbol,d,"failed",0,"yahoo_chart_v8","missing_completed_daily_bar",utc_now())
                    )
                    continue
                y=int(d[:4]); q=((int(d[5:7])-1)//3)+1
                affected_shards.setdefault((symbol,y,q),{})[d]=row
                conn.execute(
                    """insert into requests(symbol,quote_date,status,row_count,provider,error,completed_utc)
                       values(?,?,?,?,?,?,?)
                       on conflict(symbol,quote_date) do update set
                         status=excluded.status,row_count=excluded.row_count,provider=excluded.provider,
                         error=excluded.error,completed_utc=excluded.completed_utc""",
                    (symbol,d,"complete",1,"yahoo_chart_v8",None,utc_now())
                )
                fetched+=1
            conn.commit()
            if n<=10 or n%25==0 or n==len(symbols):
                print(f"[MARKET {n:>3}/{len(symbols)}] {symbol} fetched={len(needed):,}")
        except Exception as exc:
            for d in needed:
                failures.append({"symbol":symbol,"quote_date":d,"error":f"{type(exc).__name__}: {exc}"})
                conn.execute(
                    """insert into requests(symbol,quote_date,status,row_count,provider,error,completed_utc)
                       values(?,?,?,?,?,?,?)
                       on conflict(symbol,quote_date) do update set
                         status=excluded.status,row_count=excluded.row_count,provider=excluded.provider,
                         error=excluded.error,completed_utc=excluded.completed_utc""",
                    (symbol,d,"failed",0,"yahoo_chart_v8",str(exc),utc_now())
                )
            conn.commit()

    # Rebuild only affected quarterly shards, replacing requested dates.
    shard_receipts=[]
    for (symbol,year,q),new_rows in sorted(affected_shards.items()):
        path=authority/f"raw/symbol={symbol}/year={year}/q={q}.ndjson.zst"
        keep=[]
        if path.exists():
            for row in iter_zst(path):
                if row_date(row) not in new_rows:
                    keep.append(row)
        merged=keep+list(new_rows.values())
        count,sha,nbytes=write_shard(path,merged)
        receipt={
            "symbol":symbol,"year":year,"quarter":q,"path":str(path),
            "row_count":count,"compressed_sha256":sha,"compressed_bytes":nbytes,
            "updated_utc":utc_now()
        }
        rp=authority/f"receipts/symbol={symbol}/year={year}/q={q}.json"
        atomic_json(rp,receipt)
        shard_receipts.append(receipt)

    missing=[]
    for symbol in symbols:
        for d in expected_dates:
            r=conn.execute(
                "select status from requests where symbol=? and quote_date=?",(symbol,d)
            ).fetchone()
            if not r or r[0]!="complete":
                missing.append((symbol,d))

    blockers=[]
    if missing: blockers.append(f"incomplete_symbol_date_states:{len(missing)}")
    expected=len(symbols)*len(expected_dates)
    decision="MARKET_PRICE_ACQUISITION_READY" if not blockers else "MARKET_PRICE_ACQUISITION_BLOCKED"
    payload={
        "artifact_type":"signalforge_market_price_incremental_acquisition",
        "version":VERSION,
        "provider":"yahoo_chart_v8",
        "range":[a.start_date,a.end_date],
        "session_count":len(expected_dates),
        "symbol_count":len(symbols),
        "expected_symbol_date_states":expected,
        "complete_symbol_date_states":expected-len(missing),
        "rows_fetched_this_run":fetched,
        "affected_shard_count":len(affected_shards),
        "failure_count":len(failures),"failures":failures[:100],
        "blocker_count":len(blockers),"blockers":blockers,
        "authority_root":str(authority),
        "historical_parent":str(repo/"data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/market_price/signalforge_qc_replay_market_price_behavior_input.json"),
        "decision":decision
    }
    atomic_json(summary_path,payload)
    print("\n--- Market Price compact ---")
    print(f"complete states:          {expected-len(missing):,} / {expected:,}")
    print(f"affected shards:         {len(affected_shards):,}")
    print(f"failures:                 {len(failures):,}")
    print(f"blocker count:            {len(blockers):,}")
    print(f"decision:                 {decision}")
    print(f"summary:                  {summary_path}")
    conn.close()
    return 0 if not blockers else 2

if __name__=="__main__":
    raise SystemExit(main())
