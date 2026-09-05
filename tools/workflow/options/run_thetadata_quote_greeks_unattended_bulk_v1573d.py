#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import csv
import importlib.util
import json
from pathlib import Path

VERSION = "1.5.73d"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--quote-concurrency", type=int, default=5)
    p.add_argument("--greeks-concurrency", type=int, default=4)
    p.add_argument("--main-attempts", type=int, default=2)
    return p.parse_args()


def load_v1573c(repo: Path):
    source = (
        repo
        / "tools"
        / "workflow"
        / "options"
        / "prefill_thetadata_quote_greeks_fastpath_repair_v1573c.py"
    )
    if not source.exists():
        raise RuntimeError(f"Required v1.5.73c implementation missing: {source}")

    spec = importlib.util.spec_from_file_location("sf_v1573c", source)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not import {source}")

    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, source


def write_inventory(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["stream", "symbol", "quote_date", "shard_id"],
        )
        w.writeheader()
        for row in rows:
            w.writerow(row)


async def main_async():
    a = parse_args()

    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()

    if a.quote_concurrency != 5:
        raise RuntimeError("v1.5.73d quote bulk is fixed at proven c5.")
    if a.greeks_concurrency != 4:
        raise RuntimeError("v1.5.73d Greeks bulk is fixed at proven-safe c4.")
    if a.main_attempts != 2:
        raise RuntimeError("v1.5.73d main retry budget is fixed at 2 attempts.")

    c, c_source = load_v1573c(repo)
    mod, runner = c.load_runner(repo)
    sessions, calendar_by_date, calendar_path = c.load_calendar(authority)
    shards, shard_manifest_path = c.load_shards(authority)

    state_db = authority / "state" / "acquisition_state_v1571.sqlite"
    conn = mod.init_db(state_db)
    db_lock = asyncio.Lock()

    quote_jobs, quote_before = c.build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_jobs, greeks_before = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    print("\n--- ThetaData quote + Greeks unattended bulk v1.5.73d ---")
    print(f"authority:                    {authority}")
    print(f"v1.5.73c imported:            {c_source}")
    print(f"v1.5.71 runner imported:      {runner}")
    print(f"quote missing observations:   {len(quote_jobs):,}")
    print(f"Greeks missing observations:  {len(greeks_jobs):,}")
    print("quote bulk:                   c5 / 2 attempts")
    print("Greeks bulk:                  c4 / 2 attempts")
    print("repair phase:                 SKIPPED AUTOMATICALLY")
    print("manual intervention required: NONE during bulk")
    print("final raw mutation:           NONE")
    print("shard completion write:       NONE")
    print("OI state mutation:            NONE")

    print(
        f"\n--- QUOTE unattended bulk: {len(quote_jobs):,} "
        f"observations @ c5 / 2 attempts ---"
    )
    quote_run = await c.run_pass(
        repo=repo,
        mod=mod,
        authority=authority,
        conn=conn,
        db_lock=db_lock,
        calendar_by_date=calendar_by_date,
        stream="at_time_quote",
        jobs=quote_jobs,
        concurrency=5,
        max_attempts=2,
        label="QUOTE",
    )

    print("\nQUOTE bulk finished.")
    print(
        f"complete={quote_run['complete_count']:,} "
        f"deferred={quote_run['deferred_count']:,}"
    )
    print("Quote repair is intentionally NOT started.")

    # Re-scan before Greeks so a restart is always state-driven.
    greeks_jobs, _ = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    print(
        f"\n--- GREEKS unattended bulk: {len(greeks_jobs):,} "
        f"observations @ c4 / 2 attempts ---"
    )
    greeks_run = await c.run_pass(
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
        label="GREEKS",
    )

    print("\nGREEKS bulk finished.")
    print(
        f"complete={greeks_run['complete_count']:,} "
        f"deferred={greeks_run['deferred_count']:,}"
    )
    print("Greeks repair is intentionally NOT started.")

    quote_after_jobs, quote_after = c.build_jobs(
        mod, authority, conn, "at_time_quote", shards, sessions
    )
    greeks_after_jobs, greeks_after = c.build_jobs(
        mod, authority, conn, "greeks_eod", shards, sessions
    )

    unresolved = []
    for symbol, quote_date, shard_id in quote_after_jobs:
        unresolved.append({
            "stream": "at_time_quote",
            "symbol": symbol,
            "quote_date": quote_date,
            "shard_id": shard_id,
        })
    for symbol, quote_date, shard_id in greeks_after_jobs:
        unresolved.append({
            "stream": "greeks_eod",
            "symbol": symbol,
            "quote_date": quote_date,
            "shard_id": shard_id,
        })

    out_dir = (
        repo
        / "artifacts"
        / "current_run"
        / "00_sources"
        / "options"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    summary_path = (
        out_dir
        / "thetadata_quote_greeks_unattended_bulk_v1573d_summary.json"
    )
    inventory_path = (
        out_dir
        / "thetadata_quote_greeks_unresolved_v1573d.csv"
    )

    write_inventory(inventory_path, unresolved)

    decision = (
        "QUOTE_GREEKS_BULK_COMPLETE_NO_UNRESOLVED"
        if not unresolved
        else "QUOTE_GREEKS_BULK_COMPLETE_RESIDUAL_REPAIR_REQUIRED"
    )

    summary = {
        "artifact_type": "signalforge_thetadata_quote_greeks_unattended_bulk",
        "version": VERSION,
        "decision": decision,
        "is_resume_safe": True,
        "authority_root": str(authority),
        "state_db": str(state_db),
        "calendar_manifest": str(calendar_path),
        "shard_manifest": str(shard_manifest_path),
        "v1573c_imported": str(c_source),
        "v1571_runner_imported": str(runner),
        "quote_before": dict(quote_before),
        "greeks_before": dict(greeks_before),
        "quote_run": {
            k: v for k, v in quote_run.items()
            if k != "deferred_jobs"
        },
        "greeks_run": {
            k: v for k, v in greeks_run.items()
            if k != "deferred_jobs"
        },
        "quote_after": dict(quote_after),
        "greeks_after": dict(greeks_after),
        "remaining_quote_jobs": len(quote_after_jobs),
        "remaining_greeks_jobs": len(greeks_after_jobs),
        "remaining_total_jobs": len(unresolved),
        "unresolved_inventory_csv": str(inventory_path),
        "repair_policy": "not_run_in_v1573d",
        "mutation_contract": {
            "completed_raw_quarter_partitions": "not_modified",
            "shards_table_completion_state": "not_modified",
            "open_interest_request_state": "not_modified",
            "quote_missing_temp_and_request_state": "bulk_prefilled",
            "greeks_missing_temp_and_request_state": "bulk_prefilled",
        },
        "next_gate": "BOUNDED_RESIDUAL_CLASSIFICATION_AND_REPAIR",
    }

    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.73d compact ---")
    print(f"remaining quote observations:  {len(quote_after_jobs):,}")
    print(f"remaining Greeks observations: {len(greeks_after_jobs):,}")
    print(f"remaining total observations:  {len(unresolved):,}")
    print(f"decision:                      {decision}")
    print(f"inventory:                     {inventory_path}")
    print(f"summary:                       {summary_path}")
    print("next gate:                     bounded residual repair")
    print("\nUNATTENDED BULK COMPLETE.")

    conn.close()
    return 0


def main():
    return asyncio.run(main_async())


if __name__ == "__main__":
    raise SystemExit(main())
