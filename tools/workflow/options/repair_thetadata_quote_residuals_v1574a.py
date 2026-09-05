#!/usr/bin/env python3
from __future__ import annotations
import argparse, asyncio, csv, importlib.util, json
from pathlib import Path

VERSION = "1.5.74a"

def args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    return p.parse_args()

def load_v1573c(repo: Path):
    src = repo / "tools/workflow/options/prefill_thetadata_quote_greeks_fastpath_repair_v1573c.py"
    if not src.exists():
        raise RuntimeError(f"Missing required v1.5.73c implementation: {src}")
    spec = importlib.util.spec_from_file_location("sf_v1573c", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, src

def write_inventory(path: Path, jobs):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["stream","symbol","quote_date","shard_id"])
        w.writeheader()
        for symbol, quote_date, shard_id in jobs:
            w.writerow({
                "stream":"at_time_quote",
                "symbol":symbol,
                "quote_date":quote_date,
                "shard_id":shard_id
            })

async def main_async():
    a = args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    c, csrc = load_v1573c(repo)
    mod, runner = c.load_runner(repo)
    sessions, cal_by_date, cal_path = c.load_calendar(authority)
    shards, shard_path = c.load_shards(authority)

    db_path = authority / "state/acquisition_state_v1571.sqlite"
    conn = mod.init_db(db_path)
    lock = asyncio.Lock()

    q0, qstats0 = c.build_jobs(mod, authority, conn, "at_time_quote", shards, sessions)
    g0, gstats0 = c.build_jobs(mod, authority, conn, "greeks_eod", shards, sessions)

    print("\n--- ThetaData quote residual repair v1.5.74a ---")
    print(f"quote residual observations: {len(q0):,}")
    print(f"Greeks residual observations:{len(g0):,}")
    print("pass 1:                     c4 / 3 attempts")
    print("pass 2:                     c1 / 4 attempts")
    print("final raw mutation:         NONE")
    print("shard completion write:     NONE")
    print("OI state mutation:          NONE")

    if g0:
        raise RuntimeError(f"Expected zero Greeks residuals; found {len(g0)}")

    p1 = None
    if q0:
        print(f"\n--- QUOTE residual pass 1: {len(q0):,} @ c4 / 3 attempts ---")
        p1 = await c.run_pass(
            repo=repo, mod=mod, authority=authority, conn=conn, db_lock=lock,
            calendar_by_date=cal_by_date, stream="at_time_quote", jobs=q0,
            concurrency=4, max_attempts=3, label="QUOTE-R1"
        )

    q1, _ = c.build_jobs(mod, authority, conn, "at_time_quote", shards, sessions)

    p2 = None
    if q1:
        print(f"\n--- QUOTE residual pass 2: {len(q1):,} @ c1 / 4 attempts ---")
        p2 = await c.run_pass(
            repo=repo, mod=mod, authority=authority, conn=conn, db_lock=lock,
            calendar_by_date=cal_by_date, stream="at_time_quote", jobs=q1,
            concurrency=1, max_attempts=4, label="QUOTE-R2"
        )

    q2, qstats2 = c.build_jobs(mod, authority, conn, "at_time_quote", shards, sessions)
    g2, gstats2 = c.build_jobs(mod, authority, conn, "greeks_eod", shards, sessions)

    out = repo / "artifacts/current_run/00_sources/options"
    out.mkdir(parents=True, exist_ok=True)
    inv = out / "thetadata_quote_residual_unresolved_v1574a.csv"
    summary = out / "thetadata_quote_residual_repair_v1574a_summary.json"
    write_inventory(inv, q2)

    decision = "QUOTE_RESIDUAL_REPAIR_COMPLETE" if not q2 else "QUOTE_RESIDUAL_PERSISTENT_PROVIDER_FAILURES_REMAIN"
    payload = {
        "artifact_type":"signalforge_thetadata_quote_residual_repair",
        "version":VERSION,
        "decision":decision,
        "authority_root":str(authority),
        "state_db":str(db_path),
        "calendar_manifest":str(cal_path),
        "shard_manifest":str(shard_path),
        "v1573c_imported":str(csrc),
        "v1571_runner_imported":str(runner),
        "quote_before":dict(qstats0),
        "greeks_before":dict(gstats0),
        "pass1":({k:v for k,v in p1.items() if k!="deferred_jobs"} if p1 else None),
        "pass2":({k:v for k,v in p2.items() if k!="deferred_jobs"} if p2 else None),
        "quote_after":dict(qstats2),
        "greeks_after":dict(gstats2),
        "remaining_quote_jobs":len(q2),
        "remaining_greeks_jobs":len(g2),
        "unresolved_inventory_csv":str(inv),
        "next_gate":"RESUME_OI_PREFILL" if not q2 else "CLASSIFY_PERSISTENT_QUOTE_PROVIDER_FAILURES"
    }
    summary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- v1.5.74a compact ---")
    print(f"quote before:               {len(q0):,}")
    print(f"remaining quote residuals:  {len(q2):,}")
    print(f"remaining Greeks residuals: {len(g2):,}")
    print(f"decision:                   {decision}")
    print(f"inventory:                  {inv}")
    print(f"summary:                    {summary}")
    conn.close()

def main():
    asyncio.run(main_async())

if __name__ == "__main__":
    main()
