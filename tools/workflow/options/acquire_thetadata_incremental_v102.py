from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import importlib.util
import inspect
import io
import json
import os
import queue
import shutil
import sqlite3
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import zstandard as zstd

# Import permanent acquisition common from sibling tools directory.
import sys
HERE=Path(__file__).resolve()
REPO_GUESS=HERE.parents[3]
sys.path.insert(0,str(REPO_GUESS/"tools/workflow/acquisition"))
from acquisition_common_v102 import (
    atomic_json, load_research_symbols, resolve_trading_sessions,
    sha256_file, utc_now, validate_range
)

VERSION="1.0.2"
STREAMS=("greeks_eod","open_interest","at_time_quote")

def args():
    p=argparse.ArgumentParser()
    p.add_argument("--repository-root",required=True)
    p.add_argument("--start-date",required=True)
    p.add_argument("--end-date",required=True)
    p.add_argument("--symbols",default="")
    p.add_argument("--workers",type=int,default=4)
    p.add_argument("--force",action="store_true")
    p.add_argument("--dry-run",action="store_true")
    p.add_argument("--max-attempts",type=int,default=4)
    p.add_argument("--expiration-attempts",type=int,default=3)
    return p.parse_args()

def load_v1571(repo):
    p=repo/"tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
    if not p.exists(): raise RuntimeError(f"Required certified ThetaData transport missing: {p}")
    spec=importlib.util.spec_from_file_location("sf_v1571c_c4",p)
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    required=(
        "bootstrap_direct_clients","direct_request_sync","provider_no_data_exception",
        "fatal_direct_exception","transient_backend_exception","write_rows_zstd",
        "temp_data_path","init_db"
    )
    missing=[x for x in required if not hasattr(mod,x)]
    if missing: raise RuntimeError(f"v1.5.71c transport contract missing: {missing}")
    return mod,p

def q_for(d): return ((d.month-1)//3)+1
def shard_id(symbol,d): return f"{symbol}_{d.year}Q{q_for(d)}"

def ensure_db_columns(conn):
    # Existing v1.5.71 request/shard schema remains authoritative. The
    # permanent runner adds only a pending-finalization side table so a crash
    # between provider persistence and quarterly commit is safely resumable.
    conn.execute("""create table if not exists requests(
        stream text,symbol text,quote_date text,shard_id text,status text,row_count integer,
        raw_sha256 text,compressed_bytes integer,http_status text,attempts integer,error text,
        completed_utc text,primary key(stream,symbol,quote_date)
    )""")
    conn.execute("""create table if not exists shards(
        shard_id text primary key,status text,completed_utc text,receipt_path text
    )""")
    conn.execute("""create table if not exists incremental_pending_finalize(
        stream text not null,
        symbol text not null,
        quote_date text not null,
        shard_id text not null,
        marked_utc text not null,
        primary key(stream,symbol,quote_date)
    )""")
    conn.commit()

def upsert_request(conn,p):
    conn.execute(
        """insert into requests(stream,symbol,quote_date,shard_id,status,row_count,raw_sha256,
             compressed_bytes,http_status,attempts,error,completed_utc)
           values(?,?,?,?,?,?,?,?,?,?,?,?)
           on conflict(stream,symbol,quote_date) do update set
             shard_id=excluded.shard_id,status=excluded.status,row_count=excluded.row_count,
             raw_sha256=excluded.raw_sha256,compressed_bytes=excluded.compressed_bytes,
             http_status=excluded.http_status,attempts=excluded.attempts,error=excluded.error,
             completed_utc=excluded.completed_utc""",
        (p["stream"],p["symbol"],p["quote_date"],p["shard_id"],p["status"],p["row_count"],
         p.get("raw_sha256"),p.get("compressed_bytes",0),p.get("http_status"),
         p.get("attempts",1),p.get("error"),p.get("completed_utc",utc_now()))
    )
    conn.commit()

def mark_pending(conn, stream, symbol, quote_date, sid):
    conn.execute(
        """insert into incremental_pending_finalize(stream,symbol,quote_date,shard_id,marked_utc)
           values(?,?,?,?,?)
           on conflict(stream,symbol,quote_date) do update set
             shard_id=excluded.shard_id,marked_utc=excluded.marked_utc""",
        (stream,symbol,quote_date,sid,utc_now())
    )
    conn.commit()

def pending_by_shard(conn, allowed_symbols, allowed_dates):
    allowed_symbols={str(x).upper() for x in allowed_symbols}
    allowed_dates={str(x) for x in allowed_dates}
    out=defaultdict(lambda: defaultdict(set))
    for stream,symbol,quote_date,sid in conn.execute(
        "select stream,symbol,quote_date,shard_id from incremental_pending_finalize"
    ):
        symbol=str(symbol).upper()
        quote_date=str(quote_date)
        if symbol not in allowed_symbols or quote_date not in allowed_dates:
            continue
        out[(symbol,str(sid))][str(stream)].add(quote_date)
    return out

def read_temp_rows(path):
    if not path.exists(): return []
    dctx=zstd.ZstdDecompressor()
    rows=[]
    with path.open("rb") as raw, dctx.stream_reader(raw) as r:
        b=io.BufferedReader(r,1024*1024)
        while True:
            line=b.readline()
            if not line: break
            if line.strip(): rows.append(json.loads(line))
    return rows

def expiration_value(row):
    v=row.get("expiration") or row.get("expiration_date") or row.get("expiry") or row.get("expiry_date")
    if v is None: raise RuntimeError("No expiration field")
    if isinstance(v,dt.datetime): return v.date()
    if isinstance(v,dt.date): return v
    s=str(v).split("T",1)[0].replace("/","-")
    if len(s)==8 and s.isdigit(): return dt.datetime.strptime(s,"%Y%m%d").date()
    return dt.date.fromisoformat(s[:10])

def quote_specific(client,mod,symbol,d,exp,obs_time,attempts):
    method=client.option_at_time_quote
    sig=inspect.signature(method)
    kwargs={"symbol":symbol,"expiration":exp,"strike":"*","right":"both","start_date":d,"end_date":d}
    if "time_of_day" in sig.parameters: kwargs["time_of_day"]=obs_time
    elif "time" in sig.parameters: kwargs["time"]=obs_time
    else: raise RuntimeError("ThetaData option_at_time_quote signature lacks time parameter")
    last=None
    for n in range(1,attempts+1):
        try:
            frame=method(**kwargs)
            helper=getattr(mod,"dataframe_rows",None)
            if helper: return helper(frame)
            return frame.to_dict(orient="records")
        except Exception as exc:
            last=exc
            if n<attempts: time.sleep(min(10,2**n))
    raise RuntimeError(f"expiration-specific quote failed: {type(last).__name__}: {last}")

def quote_fallback(client,mod,authority,symbol,session,expiration_attempts):
    d=str(session["date"])[:10]
    greek_path=mod.temp_data_path(authority,"greeks_eod",symbol,d)
    greeks=read_temp_rows(greek_path)
    exps=sorted({expiration_value(r) for r in greeks})
    if not exps:
        raise RuntimeError(f"No same-day Greeks expirations available for quote fallback {symbol} {d}")
    rows=[]
    for exp in exps:
        rows.extend(quote_specific(
            client,mod,symbol,dt.date.fromisoformat(d),exp,
            session["observation_time_et"],expiration_attempts
        ))
    # Dedupe by economic contract key.
    out={}
    for r in rows:
        exp=expiration_value(r).isoformat()
        strike=float(r.get("strike") if r.get("strike") is not None else r.get("strike_price"))
        right=str(r.get("right") or r.get("option_right") or r.get("type") or "").lower()
        if right=="c": right="call"
        if right=="p": right="put"
        out[(exp,round(strike,8),right)]=r
    if not out: raise RuntimeError(f"Quote decomposition returned zero rows {symbol} {d}")
    return list(out.values())

def fetch_one(mod,client,authority,stream,symbol,session,max_attempts,expiration_attempts):
    last=None
    for attempt in range(1,max_attempts+1):
        try:
            rows=mod.direct_request_sync(client,stream,symbol,session)
            return "complete",rows,attempt,None
        except Exception as exc:
            last=exc
            if mod.provider_no_data_exception(exc):
                return "provider_no_data",[],attempt,f"{type(exc).__name__}: {exc}"
            if mod.fatal_direct_exception(exc):
                raise
            if attempt<max_attempts:
                time.sleep(min(30,5*attempt) if mod.transient_backend_exception(exc) else min(10,2**attempt))
    if stream=="at_time_quote":
        rows=quote_fallback(client,mod,authority,symbol,session,expiration_attempts)
        return "complete",rows,max_attempts,"wildcard_failed_expiration_decomposition_used"
    raise RuntimeError(f"{stream} {symbol} {session['date']} failed after {max_attempts}: {type(last).__name__}: {last}")

def raw_row_date(row):
    for k in ("timestamp","date","quote_date","trade_date","observation_date","datetime","time"):
        v=row.get(k) if isinstance(row,dict) else None
        if v is None: continue
        if isinstance(v,dt.datetime): return v.date().isoformat()
        if isinstance(v,dt.date): return v.isoformat()
        s=str(v)
        if len(s)>=10 and s[4:5]=="-" and s[7:8]=="-": return s[:10]
        if len(s)>=8 and s[:8].isdigit():
            try: return dt.datetime.strptime(s[:8],"%Y%m%d").date().isoformat()
            except: pass
    return None

def copy_zst_filtered(existing,writer,replace_dates):
    count=0
    if not existing.exists(): return count
    dctx=zstd.ZstdDecompressor()
    with existing.open("rb") as raw, dctx.stream_reader(raw) as r:
        b=io.BufferedReader(r,1024*1024)
        while True:
            line=b.readline()
            if not line: break
            if not line.strip(): continue
            try:
                row=json.loads(line)
                d=raw_row_date(row)
            except Exception:
                d=None
            if d in replace_dates: continue
            writer.write(line if line.endswith(b"\n") else line+b"\n")
            count+=1
    return count

def append_temp(temp,writer):
    count=0
    if not temp.exists(): return count
    dctx=zstd.ZstdDecompressor()
    with temp.open("rb") as raw, dctx.stream_reader(raw) as r:
        b=io.BufferedReader(r,1024*1024)
        while True:
            line=b.readline()
            if not line: break
            if line.strip():
                writer.write(line if line.endswith(b"\n") else line+b"\n")
                count+=1
    return count

def raw_path(authority,stream,symbol,d):
    return authority/f"raw/{stream}/symbol={symbol}/year={d.year}/q={q_for(d)}.ndjson.zst"

def current_stream_meta(authority,stream,symbol,quarter_date):
    final=raw_path(authority,stream,symbol,quarter_date)
    if not final.exists():
        return {
            "stream":stream,"final":final,"row_count":0,
            "compressed_sha256":None,"compressed_bytes":0
        }
    # Count rows while preserving provider-faithful raw content.
    count=0
    dctx=zstd.ZstdDecompressor()
    with final.open("rb") as raw, dctx.stream_reader(raw) as r:
        b=io.BufferedReader(r,1024*1024)
        while True:
            line=b.readline()
            if not line:break
            if line.strip():count+=1
    return {
        "stream":stream,"final":final,"row_count":count,
        "compressed_sha256":sha256_file(final),
        "compressed_bytes":final.stat().st_size
    }

def rebuild_stream(authority,mod,conn,stream,symbol,quarter_date,replace_dates):
    final=raw_path(authority,stream,symbol,quarter_date)
    final.parent.mkdir(parents=True,exist_ok=True)
    nextp=final.with_suffix(final.suffix+".next")
    if nextp.exists(): nextp.unlink()
    cctx=zstd.ZstdCompressor(level=6)
    count=0
    with nextp.open("wb") as raw:
        with cctx.stream_writer(raw,closefd=False) as w:
            count+=copy_zst_filtered(final,w,replace_dates)
            for d in sorted(replace_dates):
                state=conn.execute(
                    "select status from requests where stream=? and symbol=? and quote_date=?",
                    (stream,symbol,d)
                ).fetchone()
                if not state: raise RuntimeError(f"Missing request state {stream} {symbol} {d}")
                if state[0]=="complete":
                    temp=mod.temp_data_path(authority,stream,symbol,d)
                    if not temp.exists():
                        raise RuntimeError(
                            f"Pending complete request has no temp ledger {stream} {symbol} {d}"
                        )
                    count+=append_temp(temp,w)
                elif state[0]=="provider_no_data":
                    pass
                else:
                    raise RuntimeError(f"Nonterminal request state {stream} {symbol} {d}: {state[0]}")
    return {
        "stream":stream,"final":final,"next":nextp,"row_count":count,
        "compressed_sha256":sha256_file(nextp),"compressed_bytes":nextp.stat().st_size
    }

def safe_commit_shard(authority,mod,conn,symbol,d,replace_by_stream):
    sid=shard_id(symbol,d)
    changed={stream:set(replace_by_stream.get(stream) or set()) for stream in STREAMS}
    changed={k:v for k,v in changed.items() if v}
    if not changed:
        return None

    rebuilt=[]
    unchanged=[]
    for stream in STREAMS:
        if stream in changed:
            rebuilt.append(
                rebuild_stream(authority,mod,conn,stream,symbol,d,changed[stream])
            )
        else:
            unchanged.append(current_stream_meta(authority,stream,symbol,d))

    backups=[]
    old=conn.execute("select receipt_path from shards where shard_id=?",(sid,)).fetchone()
    old_receipt_path=None
    old_receipt_sha=None
    if old and old[0]:
        old_receipt_path=Path(old[0])
        if not old_receipt_path.is_absolute(): old_receipt_path=authority/old_receipt_path
        if old_receipt_path.exists():
            old_receipt_sha=sha256_file(old_receipt_path)

    try:
        # Promote only changed streams. Every .next is complete and hashed
        # before the first live file is touched.
        for r in rebuilt:
            final=r["final"]; backup=final.with_suffix(final.suffix+".previous")
            if backup.exists(): backup.unlink()
            if final.exists():
                os.replace(final,backup); backups.append((final,backup))
            os.replace(r["next"],final)

        for r in rebuilt:
            if sha256_file(r["final"])!=r["compressed_sha256"]:
                raise RuntimeError(f"Post-commit SHA mismatch {sid} {r['stream']}")

        all_meta={r["stream"]:r for r in rebuilt+unchanged}
        qstart=dt.date(d.year,3*(q_for(d)-1)+1,1)
        qend=(dt.date(d.year+1,1,1)-dt.timedelta(days=1)) if q_for(d)==4 else (dt.date(d.year,3*q_for(d)+1,1)-dt.timedelta(days=1))
        receipt={
            "artifact_type":"signalforge_thetadata_raw_shard_receipt",
            "version":"1.0.2-incremental",
            "shard_id":sid,"symbol":symbol,"year":d.year,"quarter":q_for(d),
            "parent_receipt_sha256":old_receipt_sha,
            "streams":{},"completed_utc":utc_now()
        }
        for stream in STREAMS:
            r=all_meta[stream]
            final=r["final"]
            if not final.exists():
                # New quarter with an unchanged stream is impossible when the
                # requested date is pending in another stream only. Block
                # rather than manufacture a partial shard.
                raise RuntimeError(f"Missing unchanged stream ledger {sid} {stream}")
            nodata=conn.execute(
                """select count(*) from requests where stream=? and symbol=? and quote_date>=? and quote_date<=? and status='provider_no_data'""",
                (stream,symbol,qstart.isoformat(),qend.isoformat())
            ).fetchone()[0]
            receipt["streams"][stream]={
                "path":str(final),
                "row_count":int(r["row_count"]),
                "compressed_bytes":int(final.stat().st_size),
                "compressed_sha256":sha256_file(final),
                "provider_no_data_session_count":int(nodata)
            }

        rp=old_receipt_path or authority/f"receipts/{sid}.json"
        atomic_json(rp,receipt)
        conn.execute(
            """insert into shards(shard_id,status,completed_utc,receipt_path) values(?,?,?,?)
               on conflict(shard_id) do update set status=excluded.status,completed_utc=excluded.completed_utc,receipt_path=excluded.receipt_path""",
            (sid,"complete",utc_now(),str(rp))
        )

        # Pending markers are deleted only after all physical files + receipt
        # + shard state are safely committed.
        for stream,dates in changed.items():
            for ds in dates:
                conn.execute(
                    "delete from incremental_pending_finalize where stream=? and symbol=? and quote_date=?",
                    (stream,symbol,ds)
                )
        conn.commit()

        for stream,dates in changed.items():
            for ds in dates:
                p=mod.temp_data_path(authority,stream,symbol,ds)
                try:
                    if p.exists(): p.unlink()
                except Exception: pass
        for final,backup in backups:
            try:
                if backup.exists(): backup.unlink()
            except Exception: pass
        return receipt
    except Exception:
        for r in rebuilt:
            try:
                if r["next"].exists(): r["next"].unlink()
            except: pass
        for final,backup in backups:
            try:
                if final.exists(): final.unlink()
                if backup.exists(): os.replace(backup,final)
            except: pass
        raise

def extend_manifests(authority,sessions,symbols):
    cal=authority/"manifests/trading_calendar_v1571.json"
    shard=authority/"manifests/shard_manifest_v1571.json"
    cp=json.loads(cal.read_text(encoding="utf-8-sig"))
    existing={str(x.get("date"))[:10]:x for x in cp.get("sessions",[])}
    for s in sessions:
        existing[s["date"]]=s
    cp["sessions"]=[existing[k] for k in sorted(existing)]
    atomic_json(cal,cp)

    sp=json.loads(shard.read_text(encoding="utf-8-sig"))
    shards=sp.get("shards",[])
    ids={str(x.get("shard_id")) for x in shards}
    for symbol in symbols:
        for s in sessions:
            d=dt.date.fromisoformat(s["date"])
            sid=shard_id(symbol,d)
            if sid not in ids:
                shards.append({"shard_id":sid,"symbol":symbol,"year":d.year,"quarter":q_for(d)})
                ids.add(sid)
    sp["shards"]=sorted(shards,key=lambda x:str(x.get("shard_id")))
    atomic_json(shard,sp)

def run_phase(mod,repo,authority,conn,stream,jobs,sessions_by_date,workers,max_attempts,expiration_attempts):
    if not jobs: return [],0
    clients=mod.bootstrap_direct_clients(repo,workers)
    q=queue.Queue()
    for x in jobs:q.put(x)
    failures=[]; lock=threading.Lock(); completed=0
    def worker(worker_id,client):
        nonlocal completed
        while True:
            try: symbol,d=q.get_nowait()
            except queue.Empty:return
            try:
                status,rows,attempts,note=fetch_one(
                    mod,client,authority,stream,symbol,sessions_by_date[d],
                    max_attempts,expiration_attempts
                )
                if status=="complete":
                    p=mod.temp_data_path(authority,stream,symbol,d)
                    row_count,sha,nbytes=mod.write_rows_zstd(rows,p)
                    payload={"stream":stream,"symbol":symbol,"quote_date":d,"shard_id":shard_id(symbol,dt.date.fromisoformat(d)),
                             "status":"complete","row_count":row_count,"raw_sha256":sha,"compressed_bytes":nbytes,
                             "http_status":None,"attempts":attempts,"error":note,"completed_utc":utc_now()}
                else:
                    payload={"stream":stream,"symbol":symbol,"quote_date":d,"shard_id":shard_id(symbol,dt.date.fromisoformat(d)),
                             "status":"provider_no_data","row_count":0,"raw_sha256":None,"compressed_bytes":0,
                             "http_status":None,"attempts":attempts,"error":note,"completed_utc":utc_now()}
                with lock:
                    upsert_request(conn,payload)
                    mark_pending(conn,stream,symbol,d,payload["shard_id"])
                    completed+=1
                    if completed<=10 or completed%100==0 or completed==len(jobs):
                        print(f"[OPTIONS {stream} {completed:>4}/{len(jobs)}] {symbol} {d} rows={len(rows):,} status={status}",flush=True)
            except Exception as exc:
                with lock:
                    failures.append({"stream":stream,"symbol":symbol,"quote_date":d,"error":f"{type(exc).__name__}: {exc}"})
                    upsert_request(conn,{"stream":stream,"symbol":symbol,"quote_date":d,"shard_id":shard_id(symbol,dt.date.fromisoformat(d)),
                                        "status":"failed","row_count":0,"raw_sha256":None,"compressed_bytes":0,
                                        "http_status":None,"attempts":max_attempts,"error":str(exc),"completed_utc":utc_now()})
            finally:q.task_done()
    threads=[threading.Thread(target=worker,args=(i+1,clients[i]),daemon=False) for i in range(workers)]
    for t in threads:t.start()
    for t in threads:t.join()
    return failures,completed

def main():
    a=args()
    repo=Path(a.repository_root).resolve()
    start,end=validate_range(a.start_date,a.end_date)
    sessions=resolve_trading_sessions(repo,start,end)
    by_date={x["date"]:x for x in sessions}
    universe,_=load_research_symbols(repo)
    if a.symbols:
        symbols=sorted({x.strip().upper() for x in a.symbols.split(",") if x.strip()})
        unknown=sorted(set(symbols)-set(universe))
        if unknown: raise RuntimeError(f"Symbols outside research universe: {unknown}")
    else:symbols=universe
    workers=max(1,min(int(a.workers),4))

    authority=repo/"data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/options_data/thetadata_option_observation_authority_v1571"
    out=repo/"artifacts/current_run/00_sources/options"
    out.mkdir(parents=True,exist_ok=True)
    summary_path=out/"thetadata_incremental_acquisition_v102_summary.json"

    mod,transport=load_v1571(repo)
    print("\n--- ThetaData permanent incremental acquisition v1.0.2 ---")
    print(f"range:                    {a.start_date} -> {a.end_date}")
    print(f"sessions:                 {len(sessions):,}")
    print(f"symbols:                  {len(symbols):,}")
    print(f"workers:                  {workers}")
    print(f"authority:                {authority}")
    print(f"transport:                {transport}")
    print("stream order:             Greeks -> OI -> quote")
    print("quote fallback:           expiration decomposition")
    print(f"dry run:                  {a.dry_run}")

    if a.dry_run:
        payload={"artifact_type":"signalforge_thetadata_incremental_acquisition_preflight","version":VERSION,
                 "range":[a.start_date,a.end_date],"session_count":len(sessions),"symbol_count":len(symbols),
                 "worker_count":workers,"transport":str(transport),
                 "decision":"THETADATA_ACQUISITION_PREFLIGHT_READY" if sessions else "THETADATA_ACQUISITION_PREFLIGHT_BLOCKED"}
        atomic_json(summary_path,payload)
        print(f"decision:                 {payload['decision']}")
        print(f"summary:                  {summary_path}")
        return 0 if sessions else 2

    db_path=authority/"state/acquisition_state_v1571.sqlite"
    bootstrap_conn=mod.init_db(db_path)
    bootstrap_conn.close()
    conn=sqlite3.connect(str(db_path),timeout=60,check_same_thread=False)
    conn.execute("pragma journal_mode=WAL")
    conn.execute("pragma synchronous=NORMAL")
    ensure_db_columns(conn)

    all_failures=[]

    for stream in STREAMS:
        jobs=[]
        for symbol in symbols:
            for d in by_date:
                state=conn.execute(
                    "select status from requests where stream=? and symbol=? and quote_date=?",
                    (stream,symbol,d)
                ).fetchone()
                pending=conn.execute(
                    "select 1 from incremental_pending_finalize where stream=? and symbol=? and quote_date=?",
                    (stream,symbol,d)
                ).fetchone()

                if a.force:
                    jobs.append((symbol,d))
                elif pending:
                    # Provider persistence already succeeded in a previous run.
                    # A complete request must still have its temp file until
                    # finalization; provider_no_data legitimately has none.
                    if state and state[0]=="complete":
                        temp=mod.temp_data_path(authority,stream,symbol,d)
                        if not temp.exists():
                            # Pending + no temp cannot be safely finalized;
                            # reacquire exactly this state.
                            jobs.append((symbol,d))
                    elif not state or state[0] not in ("provider_no_data","complete"):
                        jobs.append((symbol,d))
                elif not state or state[0] not in ("complete","provider_no_data"):
                    jobs.append((symbol,d))

        failures,_=run_phase(
            mod,repo,authority,conn,stream,jobs,by_date,workers,
            a.max_attempts,a.expiration_attempts
        )
        all_failures.extend(failures)
        if failures:
            print(f"{stream} failures={len(failures)}; stopping before shard finalization")
            break

    # Require every requested state terminal before mutating final raw shards.
    incomplete=[]
    for stream in STREAMS:
        for symbol in symbols:
            for d in by_date:
                r=conn.execute(
                    "select status from requests where stream=? and symbol=? and quote_date=?",
                    (stream,symbol,d)
                ).fetchone()
                if not r or r[0] not in ("complete","provider_no_data"):
                    incomplete.append((stream,symbol,d,r[0] if r else "missing"))

    receipts=[]
    finalization_failures=[]
    if not incomplete:
        pending=pending_by_shard(conn,symbols,by_date.keys())
        for n,((symbol,sid),replace_by_stream) in enumerate(sorted(pending.items()),1):
            # Limit finalization to shards containing the requested range or
            # pending work left by an interrupted prior invocation.
            try:
                year=int(sid.rsplit("_",1)[1][:4])
                q=int(sid.rsplit("Q",1)[1])
                receipt=safe_commit_shard(
                    authority,mod,conn,symbol,
                    dt.date(year,3*(q-1)+1,1),
                    replace_by_stream
                )
                if receipt:
                    receipts.append(receipt)
                    if n<=10 or n%25==0 or n==len(pending):
                        print(f"[FINALIZE {n:>3}/{len(pending)}] {receipt['shard_id']}",flush=True)
            except Exception as exc:
                finalization_failures.append({
                    "symbol":symbol,"shard_id":sid,
                    "error":f"{type(exc).__name__}: {exc}"
                })
                break

    # Calendar/shard manifests are extended only after physical shard commits
    # succeed. A failed acquisition therefore cannot make the authority appear
    # to cover dates that are not yet durable.
    if not incomplete and not finalization_failures:
        extend_manifests(authority,sessions,symbols)

    # Incremental certification: terminal states + request row-count exactly
    # reproduced in final quarterly files for requested dates + receipt hashes.
    cert_mismatches=[]
    if not incomplete and not finalization_failures:
        # Count physical rows by requested date for each affected final file.
        for symbol in symbols:
            for stream in STREAMS:
                groups=defaultdict(int)
                seen_files=set()
                for d in by_date:
                    dd=dt.date.fromisoformat(d)
                    p=raw_path(authority,stream,symbol,dd)
                    if str(p) in seen_files: continue
                    seen_files.add(str(p))
                    if not p.exists():
                        cert_mismatches.append({"stream":stream,"symbol":symbol,"error":"missing_final_raw_file","path":str(p)})
                        continue
                    # Receipt physical SHA check through current shard receipt.
                    sid=shard_id(symbol,dd)
                    sr=conn.execute("select receipt_path from shards where shard_id=?",(sid,)).fetchone()
                    if not sr:
                        cert_mismatches.append({"stream":stream,"symbol":symbol,"error":"missing_shard_receipt","shard_id":sid})
                        continue
                    rp=Path(sr[0]); rp=rp if rp.is_absolute() else authority/rp
                    rec=json.loads(rp.read_text(encoding="utf-8-sig"))
                    meta=(rec.get("streams") or {}).get(stream) or {}
                    if meta.get("compressed_sha256")!=sha256_file(p):
                        cert_mismatches.append({"stream":stream,"symbol":symbol,"error":"receipt_sha_mismatch","shard_id":sid})
                    dctx=zstd.ZstdDecompressor()
                    with p.open("rb") as raw, dctx.stream_reader(raw) as r:
                        b=io.BufferedReader(r,1024*1024)
                        while True:
                            line=b.readline()
                            if not line:break
                            if not line.strip():continue
                            try: row=json.loads(line); rd=raw_row_date(row)
                            except Exception: rd=None
                            if rd in by_date: groups[rd]+=1
                for d in by_date:
                    req=conn.execute(
                        "select status,row_count from requests where stream=? and symbol=? and quote_date=?",
                        (stream,symbol,d)
                    ).fetchone()
                    expected=0 if req[0]=="provider_no_data" else int(req[1] or 0)
                    if groups.get(d,0)!=expected:
                        cert_mismatches.append({"stream":stream,"symbol":symbol,"quote_date":d,
                                                "expected_rows":expected,"physical_rows":groups.get(d,0)})

    blockers=[]
    if all_failures: blockers.append(f"provider_request_failures:{len(all_failures)}")
    if incomplete: blockers.append(f"nonterminal_request_states:{len(incomplete)}")
    if finalization_failures: blockers.append(f"shard_finalization_failures:{len(finalization_failures)}")
    if cert_mismatches: blockers.append(f"incremental_certification_mismatches:{len(cert_mismatches)}")

    expected=len(STREAMS)*len(symbols)*len(by_date)
    decision="THETADATA_RAW_ACQUISITION_READY" if not blockers else "THETADATA_RAW_ACQUISITION_BLOCKED"
    payload={
        "artifact_type":"signalforge_thetadata_incremental_raw_acquisition",
        "version":VERSION,"range":[a.start_date,a.end_date],
        "session_count":len(by_date),"symbol_count":len(symbols),
        "expected_stream_states":expected,
        "provider_failure_count":len(all_failures),"provider_failures":all_failures[:100],
        "nonterminal_state_count":len(incomplete),"nonterminal_states":incomplete[:100],
        "finalized_shard_count":len(receipts),
        "finalization_failure_count":len(finalization_failures),"finalization_failures":finalization_failures[:20],
        "incremental_certification_mismatch_count":len(cert_mismatches),"certification_mismatches":cert_mismatches[:100],
        "authority_root":str(authority),"raw_authority_mutation":"bounded_requested_dates_only",
        "blocker_count":len(blockers),"blockers":blockers,"decision":decision,
        "next_gate":"INCREMENTAL_OPTION_NORMALIZATION_THEN_STATE" if not blockers else "RESUME_ONLY_FAILED_ACQUISITION_STATES"
    }
    atomic_json(summary_path,payload)
    print("\n--- ThetaData incremental compact ---")
    print(f"expected stream states:    {expected:,}")
    print(f"provider failures:         {len(all_failures):,}")
    print(f"nonterminal states:        {len(incomplete):,}")
    print(f"finalized shards:          {len(receipts):,}")
    print(f"cert mismatches:           {len(cert_mismatches):,}")
    print(f"blocker count:             {len(blockers):,}")
    print(f"decision:                  {decision}")
    print(f"summary:                   {summary_path}")
    conn.close()
    return 0 if not blockers else 2

if __name__=="__main__":
    raise SystemExit(main())
