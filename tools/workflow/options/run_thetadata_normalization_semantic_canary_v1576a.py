#!/usr/bin/env python3
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import sqlite3
import statistics
import time
from collections import Counter
from pathlib import Path

from thetadata_normalization_v1576_common import process_file

VERSION = "1.5.76a"
SAMPLE_SHARDS = (
    "AAXJ_2021Q2",
    "ACWX_2022Q4",
    "DHS_2021Q2",
    "FDLO_2025Q3",
    "LQD_2022Q3",
)
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--authority-root", required=True)
    p.add_argument("--workers", type=int, default=4)
    return p.parse_args()


def read_csv(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    authority = Path(a.authority_root).resolve()
    workers = max(1, min(int(a.workers), 4))

    closure = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_certification_closure_v1575d"
        / "signalforge_thetadata_raw_authority_certification_closure_v1575d_summary.json"
    )
    physical = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_completeness_certification_v1575c"
        / "physical_integrity_manifest.csv"
    )
    db_path = authority / "state" / "acquisition_state_v1571.sqlite"

    for p in (closure, physical, db_path):
        if not p.exists():
            raise RuntimeError(f"Required evidence missing: {p}")

    closure_payload = json.loads(closure.read_text(encoding="utf-8-sig"))
    if closure_payload.get("decision") != (
        "RAW_AUTHORITY_READY_FOR_NORMALIZATION_WITH_PROVIDER_EXCEPTIONS_INVENTORIED"
    ):
        raise RuntimeError(
            "RAW authority is not certified ready for normalization: "
            + str(closure_payload.get("decision"))
        )

    physical_rows = read_csv(physical)
    lookup = {
        (r["shard_id"], r["stream"]): r
        for r in physical_rows
    }

    out_dir = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_normalization_semantic_canary_v1576a"
    )
    data_root = out_dir / "normalized_canary"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\n--- ThetaData normalization semantic canary v1.5.76a ---")
    print(f"authority:                  {authority}")
    print(f"sample shards:              {', '.join(SAMPLE_SHARDS)}")
    print(f"streams:                    {', '.join(STREAMS)}")
    print(f"workers:                    {workers}")
    print("canonical mutation:         NONE")
    print("raw authority mutation:     NONE")
    print("purpose:                    prove normalization semantics before 545M-row production run")

    tasks = []
    missing = []
    for shard_id in SAMPLE_SHARDS:
        for stream in STREAMS:
            rec = lookup.get((shard_id, stream))
            if rec is None:
                missing.append((shard_id, stream))
                continue
            tasks.append({
                "input_path": rec["path"],
                "stream": stream,
                "shard_id": shard_id,
                "output_root": str(data_root),
                "input_expected_sha256": rec["compressed_sha256"],
            })

    if missing:
        raise RuntimeError(f"Missing sample physical ledgers: {missing}")

    started = time.time()
    results = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(process_file, **t): (t["shard_id"], t["stream"]) for t in tasks}
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            sid, stream = futs[fut]
            r = fut.result()
            results.append(r)
            print(
                f"[CANARY {done:>2}/{len(tasks)}] "
                f"{sid} {stream} "
                f"rows={r.get('raw_rows', 0):,} "
                f"retained={r.get('retained_normalized_rows', 0):,} "
                f"dupe={r.get('exact_duplicate_rows_excluded', 0):,} "
                f"conflicts={r.get('conflicting_rows_excluded', 0):,} "
                f"expired={r.get('expired_rows_excluded', 0):,} "
                f"status={r.get('status')}",
                flush=True,
            )

    elapsed = max(time.time() - started, 0.001)

    total_raw = sum(int(r.get("raw_rows", 0)) for r in results)
    total_retained = sum(int(r.get("retained_normalized_rows", 0)) for r in results)
    total_exact_dupes = sum(int(r.get("exact_duplicate_rows_excluded", 0)) for r in results)
    total_conflicts = sum(int(r.get("conflicting_rows_excluded", 0)) for r in results)
    total_conflict_keys = sum(int(r.get("conflicting_key_count", 0)) for r in results)
    total_expired = sum(int(r.get("expired_rows_excluded", 0)) for r in results)
    total_malformed = sum(int(r.get("malformed_rows_excluded", 0)) for r in results)
    total_delta = sum(int(r.get("accounting_delta", 0)) for r in results)
    normalized_dupes = sum(int(r.get("normalized_duplicate_keys", 0)) for r in results)

    # Sum full raw row count cheaply from the already-certified 12,738-entry
    # physical integrity manifest.
    full_raw_rows = sum(int(r["row_count"]) for r in physical_rows)
    effective_rate = total_raw / elapsed if elapsed else 0
    projected_hours = (
        full_raw_rows / effective_rate / 3600
        if effective_rate > 0
        else None
    )

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    sample_nodata = [
        dict(r) for r in conn.execute(
            """
            select stream,symbol,quote_date,status,row_count
            from requests
            where symbol in ('DHS','FDLO','LQD')
              and status='provider_no_data'
            order by symbol,quote_date,stream
            """
        )
    ]
    conn.close()

    blockers = []
    if any(r.get("status") != "complete" for r in results):
        blockers.append("one_or_more_canary_ledgers_blocked")
    if total_delta:
        blockers.append(f"raw_to_normalized_accounting_delta:{total_delta}")
    if normalized_dupes:
        blockers.append(f"normalized_duplicate_keys:{normalized_dupes}")
    if total_malformed:
        blockers.append(f"malformed_rows:{total_malformed}")

    # Conflicting duplicate groups are intentionally a canary hard gate because
    # production must choose a documented resolution rule only after examples
    # are observed.
    if total_conflict_keys:
        blockers.append(
            f"conflicting_duplicate_keys_require_resolution_policy:{total_conflict_keys}"
        )

    decision = (
        "NORMALIZATION_CANARY_PROVEN_READY_FOR_FULL_PRODUCTION"
        if not blockers
        else "NORMALIZATION_CANARY_REQUIRES_POLICY_RESOLUTION"
    )

    summary = {
        "artifact_type": "signalforge_thetadata_normalization_semantic_canary",
        "version": VERSION,
        "raw_authority": str(authority),
        "canonical_mutation": "none",
        "sample_shards": list(SAMPLE_SHARDS),
        "stream_count": len(STREAMS),
        "ledger_count": len(results),
        "raw_rows": total_raw,
        "retained_normalized_rows": total_retained,
        "exact_duplicate_rows_excluded": total_exact_dupes,
        "conflicting_key_count": total_conflict_keys,
        "conflicting_rows_excluded": total_conflicts,
        "expired_rows_excluded": total_expired,
        "malformed_rows_excluded": total_malformed,
        "raw_to_normalized_accounting_delta": total_delta,
        "normalized_duplicate_keys": normalized_dupes,
        "sample_provider_no_data_state_count": len(sample_nodata),
        "full_authority_raw_rows": full_raw_rows,
        "canary_elapsed_seconds": elapsed,
        "effective_rows_per_second": effective_rate,
        "projected_full_normalization_hours_at_canary_rate": projected_hours,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "decision": decision,
        "next_gate": (
            "BUILD_FULL_NORMALIZED_AUTHORITY_V1576B"
            if not blockers
            else "DEFINE_CONFLICTING_DUPLICATE_RESOLUTION_FROM_CANARY_EVIDENCE"
        ),
        "results": sorted(results, key=lambda x: (x["shard_id"], x["stream"])),
    }

    summary_path = (
        out_dir
        / "signalforge_thetadata_normalization_semantic_canary_v1576a_summary.json"
    )
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    nodata_path = out_dir / "sample_provider_no_data_states.json"
    nodata_path.write_text(
        json.dumps(sample_nodata, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.76a compact ---")
    print(f"canary raw rows:                      {total_raw:,}")
    print(f"retained normalized rows:             {total_retained:,}")
    print(f"exact duplicate rows excluded:        {total_exact_dupes:,}")
    print(f"conflicting duplicate keys:           {total_conflict_keys:,}")
    print(f"conflicting rows excluded:             {total_conflicts:,}")
    print(f"expired rows excluded:                {total_expired:,}")
    print(f"malformed rows:                       {total_malformed:,}")
    print(f"accounting delta:                     {total_delta:,}")
    print(f"normalized duplicate keys:            {normalized_dupes:,}")
    print(f"sample provider-no-data states:       {len(sample_nodata):,}")
    print(f"full authority raw rows:              {full_raw_rows:,}")
    print(f"effective rows/sec:                   {effective_rate:,.0f}")
    if projected_hours is not None:
        print(f"projected full normalization:         {projected_hours:,.2f} hours")
    print(f"blocker count:                        {len(blockers):,}")
    print(f"decision:                             {decision}")
    print(f"summary:                              {summary_path}")
    print(f"next gate:                            {summary['next_gate']}")

    if blockers:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
