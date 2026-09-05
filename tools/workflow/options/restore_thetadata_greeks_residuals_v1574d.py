#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path

VERSION = "1.5.74d"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    return p.parse_args()


def load_v1573c(repo: Path):
    src = (
        repo / "tools" / "workflow" / "options"
        / "prefill_thetadata_quote_greeks_fastpath_repair_v1573c.py"
    )
    if not src.exists():
        raise RuntimeError(f"Required v1.5.73c implementation missing: {src}")
    spec = importlib.util.spec_from_file_location("sf_v1573c", src)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {src}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, src


async def main_async():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    c, c_source = load_v1573c(repo)
    mod, runner = c.load_runner(repo)
    sessions, calendar_by_date, calendar_path = c.load_calendar(authority)
    shards, shard_manifest_path = c.load_shards(authority)

    db_path = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = mod.init_db(db_path)
    db_lock = asyncio.Lock()

    quote_jobs, quote_before = c.build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_jobs, greeks_before = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    print("\n--- ThetaData last-shard Greeks input restore v1.5.74d ---")
    print(f"authority:                   {authority}")
    print(f"quote residual observations: {len(quote_jobs):,}")
    print(f"Greeks residual observations:{len(greeks_jobs):,}")
    print("repair scope:                Greeks residuals only")
    print("concurrency:                 c4")
    print("max attempts:                2")
    print("quote mutation:              NONE")
    print("OI mutation:                 NONE")
    print("final shard mutation:        NONE")

    result = None
    if greeks_jobs:
        result = await c.run_pass(
            repo=repo,
            mod=mod,
            authority=authority,
            conn=conn,
            db_lock=db_lock,
            calendar_by_date=calendar_by_date,
            stream="greeks_eod",
            jobs=greeks_jobs,
            concurrency=4,
            max_attempts=2,
            label="GREEKS-RESTORE",
        )

    quote_after_jobs, quote_after = c.build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_after_jobs, greeks_after = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    out = repo / "artifacts" / "current_run" / "00_sources" / "options"
    out.mkdir(parents=True, exist_ok=True)
    summary = out / "thetadata_last_shard_greeks_restore_v1574d_summary.json"

    decision = (
        "GREEKS_RESIDUAL_RESTORE_COMPLETE_READY_FOR_QUOTE_DECOMPOSITION"
        if not greeks_after_jobs
        else "GREEKS_RESIDUAL_RESTORE_INCOMPLETE"
    )

    payload = {
        "artifact_type": "signalforge_thetadata_last_shard_greeks_restore",
        "version": VERSION,
        "decision": decision,
        "authority_root": str(authority),
        "state_db": str(db_path),
        "calendar_manifest": str(calendar_path),
        "shard_manifest": str(shard_manifest_path),
        "v1573c_imported": str(c_source),
        "v1571_runner_imported": str(runner),
        "quote_before": dict(quote_before),
        "greeks_before": dict(greeks_before),
        "run_result": (
            {k: v for k, v in result.items() if k != "deferred_jobs"}
            if result else None
        ),
        "quote_after": dict(quote_after),
        "greeks_after": dict(greeks_after),
        "remaining_quote_jobs": len(quote_after_jobs),
        "remaining_greeks_jobs": len(greeks_after_jobs),
        "next_gate": (
            "RUN_V1574C_QUOTE_EXPIRATION_DECOMPOSITION"
            if not greeks_after_jobs
            else "STOP_AND_INSPECT_GREEKS_RESIDUALS"
        ),
    }

    summary.write_text(
        json.dumps(payload, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.74d compact ---")
    print(f"Greeks before:               {len(greeks_jobs):,}")
    print(f"Greeks remaining:            {len(greeks_after_jobs):,}")
    print(f"quote residuals preserved:   {len(quote_after_jobs):,}")
    print(f"decision:                    {decision}")
    print(f"summary:                     {summary}")

    conn.close()

    if greeks_after_jobs:
        raise RuntimeError(
            f"Greeks residual restore incomplete: {len(greeks_after_jobs)} remain"
        )


def main():
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
