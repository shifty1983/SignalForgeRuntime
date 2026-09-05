#!/usr/bin/env python3
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path

import zstandard as zstd

from thetadata_normalization_v1576b_common import process_ledger, sha256_file

VERSION = "1.5.76b"
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")
EXPECTED_LEDGER_COUNT = 4246 * 3
HARD_FREE_GIB = 70.0
RESERVE_GIB = 10.0


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--raw-authority-root", required=True)
    p.add_argument("--normalized-authority-root", required=True)
    p.add_argument("--workers", type=int, default=4)
    return p.parse_args()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_csv(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def init_state(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("pragma journal_mode=WAL")
    conn.execute("pragma synchronous=NORMAL")
    conn.execute(
        """
        create table if not exists ledgers(
            shard_id text not null,
            stream text not null,
            input_sha256 text not null,
            status text not null,
            raw_rows integer,
            retained_rows integer,
            expired_rows integer,
            exact_duplicate_rows integer,
            conflicting_key_count integer,
            conflicting_rows integer,
            malformed_rows integer,
            accounting_delta integer,
            receipt_path text,
            completed_utc text,
            primary key(shard_id,stream)
        )
        """
    )
    conn.commit()
    return conn


def receipt_path(root: Path, stream: str, shard_id: str):
    return root / "receipts" / stream / f"{shard_id}.json"


def receipt_valid(path: Path, input_sha: str):
    if not path.exists():
        return False
    try:
        r = load_json(path)
    except Exception:
        return False
    if r.get("status") != "complete":
        return False
    if str(r.get("input_compressed_sha256", "")).lower() != input_sha.lower():
        return False
    for _, meta in (r.get("outputs") or {}).items():
        p = Path(meta["path"])
        if not p.exists():
            return False
        if p.stat().st_size != int(meta["compressed_bytes"]):
            return False
        # Resume path does not rehash every completed ledger: receipt SHA was
        # created after atomic promotion. Full output integrity is re-proven in
        # the next raw->normalized parity gate.
    return True


def write_receipt(path: Path, result: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.partial")
    temp.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temp, path)


def write_provider_state_matrix(raw_db: Path, output_path: Path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp = output_path.with_suffix(output_path.suffix + ".partial")
    conn = sqlite3.connect(str(raw_db))
    conn.row_factory = sqlite3.Row
    cctx = zstd.ZstdCompressor(level=6)
    count = 0
    nodata = 0
    with temp.open("wb") as raw:
        with cctx.stream_writer(raw, closefd=False) as zw:
            for r in conn.execute(
                """
                select stream,symbol,quote_date,status,row_count
                from requests
                order by symbol,quote_date,stream
                """
            ):
                obj = dict(r)
                zw.write(
                    (
                        json.dumps(obj, separators=(",", ":"), sort_keys=True)
                        + "\n"
                    ).encode("utf-8")
                )
                count += 1
                if obj["status"] == "provider_no_data":
                    nodata += 1
    conn.close()
    os.replace(temp, output_path)
    return {
        "path": str(output_path),
        "row_count": count,
        "provider_no_data_count": nodata,
        "compressed_bytes": output_path.stat().st_size,
        "compressed_sha256": sha256_file(output_path),
    }


def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    raw_root = Path(a.raw_authority_root).resolve()
    out_root = Path(a.normalized_authority_root).resolve()
    workers = max(1, min(int(a.workers), 4))

    closure_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_certification_closure_v1575d"
        / "signalforge_thetadata_raw_authority_certification_closure_v1575d_summary.json"
    )
    canary_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_normalization_semantic_canary_v1576a"
        / "signalforge_thetadata_normalization_semantic_canary_v1576a_summary.json"
    )
    physical_manifest = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_completeness_certification_v1575c"
        / "physical_integrity_manifest.csv"
    )

    for p in (closure_path, canary_path, physical_manifest):
        if not p.exists():
            raise RuntimeError(f"Required upstream evidence missing: {p}")

    closure = load_json(closure_path)
    canary = load_json(canary_path)

    if closure.get("decision") != (
        "RAW_AUTHORITY_READY_FOR_NORMALIZATION_WITH_PROVIDER_EXCEPTIONS_INVENTORIED"
    ):
        raise RuntimeError("RAW authority closure is not green.")
    if canary.get("decision") != "NORMALIZATION_CANARY_PROVEN_READY_FOR_FULL_PRODUCTION":
        raise RuntimeError("Normalization semantic canary is not green.")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - RESERVE_GIB < HARD_FREE_GIB:
        raise RuntimeError(
            f"Insufficient free disk: {free_gib:.2f} GiB free, "
            f"{HARD_FREE_GIB:.2f} GiB hard floor after {RESERVE_GIB:.2f} GiB reserve."
        )

    physical = load_csv(physical_manifest)
    if len(physical) != EXPECTED_LEDGER_COUNT:
        raise RuntimeError(
            f"Expected {EXPECTED_LEDGER_COUNT} physical raw ledgers; found {len(physical)}"
        )

    out_root.mkdir(parents=True, exist_ok=True)
    state_db = out_root / "state" / "normalization_state_v1576.sqlite"
    conn = init_state(state_db)

    print("\n--- full ThetaData normalized authority build v1.5.76b ---")
    print(f"raw authority:               {raw_root}")
    print(f"normalized authority:        {out_root}")
    print(f"raw ledgers:                 {len(physical):,}")
    print(f"workers:                     {workers}")
    print(f"free disk:                   {free_gib:.2f} GiB")
    print(f"hard free-space floor:       {HARD_FREE_GIB:.2f} GiB")
    print(f"reserve:                     {RESERVE_GIB:.2f} GiB")
    print("RAW mutation:                NONE")
    print("resume:                      ENABLED")
    print("conflicting duplicates:      HARD GATE, preserved in conflict ledgers")

    tasks = []
    skipped = 0

    for r in physical:
        shard_id = r["shard_id"]
        stream = r["stream"]
        symbol, yq = shard_id.rsplit("_", 1)
        year = yq[:4]
        quarter = yq[-1]
        input_sha = r["compressed_sha256"]
        rp = receipt_path(out_root, stream, shard_id)

        dbrow = conn.execute(
            "select status,input_sha256,receipt_path from ledgers where shard_id=? and stream=?",
            (shard_id, stream),
        ).fetchone()

        if (
            dbrow
            and dbrow[0] == "complete"
            and str(dbrow[1]).lower() == input_sha.lower()
            and receipt_valid(rp, input_sha)
        ):
            skipped += 1
            continue

        tasks.append({
            "input_path": r["path"],
            "stream": stream,
            "shard_id": shard_id,
            "symbol": symbol,
            "year": year,
            "quarter": quarter,
            "output_root": str(out_root),
            "expected_input_sha256": input_sha,
        })

    print(f"resume-complete ledgers:     {skipped:,}")
    print(f"ledgers queued:              {len(tasks):,}")

    totals = {
        "raw_rows": 0,
        "retained_normalized_rows": 0,
        "expired_rows_excluded": 0,
        "exact_duplicate_rows_excluded": 0,
        "conflicting_key_count": 0,
        "conflicting_rows_excluded": 0,
        "malformed_rows_excluded": 0,
        "raw_to_normalized_accounting_delta": 0,
    }

    started = time.time()
    failures = []

    if tasks:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            futs = {
                ex.submit(process_ledger, **t): (t["shard_id"], t["stream"])
                for t in tasks
            }
            done = 0
            for fut in concurrent.futures.as_completed(futs):
                done += 1
                sid, stream = futs[fut]
                try:
                    result = fut.result()
                except Exception as exc:
                    failures.append({
                        "shard_id": sid,
                        "stream": stream,
                        "error": f"{type(exc).__name__}: {exc}",
                    })
                    print(
                        f"[NORMALIZE {done:>5}/{len(tasks)}] "
                        f"{sid} {stream} FAILED {type(exc).__name__}: {exc}",
                        flush=True,
                    )
                    continue

                if result.get("status") != "complete":
                    failures.append({
                        "shard_id": sid,
                        "stream": stream,
                        "error": result.get("status"),
                    })
                    print(
                        f"[NORMALIZE {done:>5}/{len(tasks)}] "
                        f"{sid} {stream} BLOCKED {result.get('status')}",
                        flush=True,
                    )
                    continue

                rp = receipt_path(out_root, stream, sid)
                write_receipt(rp, result)

                conn.execute(
                    """
                    insert into ledgers(
                        shard_id,stream,input_sha256,status,raw_rows,retained_rows,
                        expired_rows,exact_duplicate_rows,conflicting_key_count,
                        conflicting_rows,malformed_rows,accounting_delta,
                        receipt_path,completed_utc
                    ) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    on conflict(shard_id,stream) do update set
                        input_sha256=excluded.input_sha256,
                        status=excluded.status,
                        raw_rows=excluded.raw_rows,
                        retained_rows=excluded.retained_rows,
                        expired_rows=excluded.expired_rows,
                        exact_duplicate_rows=excluded.exact_duplicate_rows,
                        conflicting_key_count=excluded.conflicting_key_count,
                        conflicting_rows=excluded.conflicting_rows,
                        malformed_rows=excluded.malformed_rows,
                        accounting_delta=excluded.accounting_delta,
                        receipt_path=excluded.receipt_path,
                        completed_utc=excluded.completed_utc
                    """,
                    (
                        sid,
                        stream,
                        result["input_compressed_sha256"],
                        "complete",
                        result["raw_rows"],
                        result["retained_normalized_rows"],
                        result["expired_rows_excluded"],
                        result["exact_duplicate_rows_excluded"],
                        result["conflicting_key_count"],
                        result["conflicting_rows_excluded"],
                        result["malformed_rows_excluded"],
                        result["raw_to_normalized_accounting_delta"],
                        str(rp),
                        dt.datetime.now(dt.timezone.utc).isoformat(),
                    ),
                )
                conn.commit()

                for k in totals:
                    totals[k] += int(result.get(k, 0))

                elapsed = max(time.time() - started, 0.001)
                rate = done / elapsed * 3600
                rows_rate = totals["raw_rows"] / elapsed
                if done <= 10 or done % 50 == 0 or result["conflicting_key_count"]:
                    print(
                        f"[NORMALIZE {done:>5}/{len(tasks)}] "
                        f"{sid} {stream} "
                        f"raw={result['raw_rows']:,} "
                        f"keep={result['retained_normalized_rows']:,} "
                        f"dupe={result['exact_duplicate_rows_excluded']:,} "
                        f"conflict_keys={result['conflicting_key_count']:,} "
                        f"expired={result['expired_rows_excluded']:,} "
                        f"rate={rate:,.0f} ledgers/h "
                        f"rows={rows_rate:,.0f}/s",
                        flush=True,
                    )

    # Recompute totals from persistent state so resume runs report the complete
    # authority, not just rows handled in this invocation.
    state_rows = conn.execute(
        """
        select status,raw_rows,retained_rows,expired_rows,exact_duplicate_rows,
               conflicting_key_count,conflicting_rows,malformed_rows,accounting_delta
        from ledgers
        """
    ).fetchall()

    complete_count = sum(r[0] == "complete" for r in state_rows)
    all_totals = {
        "raw_rows": sum(int(r[1] or 0) for r in state_rows if r[0] == "complete"),
        "retained_normalized_rows": sum(int(r[2] or 0) for r in state_rows if r[0] == "complete"),
        "expired_rows_excluded": sum(int(r[3] or 0) for r in state_rows if r[0] == "complete"),
        "exact_duplicate_rows_excluded": sum(int(r[4] or 0) for r in state_rows if r[0] == "complete"),
        "conflicting_key_count": sum(int(r[5] or 0) for r in state_rows if r[0] == "complete"),
        "conflicting_rows_excluded": sum(int(r[6] or 0) for r in state_rows if r[0] == "complete"),
        "malformed_rows_excluded": sum(int(r[7] or 0) for r in state_rows if r[0] == "complete"),
        "raw_to_normalized_accounting_delta": sum(int(r[8] or 0) for r in state_rows if r[0] == "complete"),
    }

    # Provider coverage matrix is durable normalized-authority provenance.
    coverage_path = out_root / "coverage" / "provider_request_state_matrix_v1576.ndjson.zst"
    coverage = write_provider_state_matrix(
        raw_root / "state" / "acquisition_state_v1571.sqlite",
        coverage_path,
    )

    blockers = []
    if complete_count != EXPECTED_LEDGER_COUNT:
        blockers.append(
            f"normalized_ledger_count:{complete_count}!={EXPECTED_LEDGER_COUNT}"
        )
    if failures:
        blockers.append(f"normalization_failures_this_run:{len(failures)}")
    if all_totals["raw_to_normalized_accounting_delta"]:
        blockers.append(
            "raw_to_normalized_accounting_delta:"
            + str(all_totals["raw_to_normalized_accounting_delta"])
        )
    if all_totals["malformed_rows_excluded"]:
        blockers.append(
            "malformed_rows_excluded:"
            + str(all_totals["malformed_rows_excluded"])
        )
    if all_totals["conflicting_key_count"]:
        blockers.append(
            "conflicting_duplicate_keys_require_resolution_policy:"
            + str(all_totals["conflicting_key_count"])
        )

    if coverage["row_count"] != 760806:
        blockers.append(
            f"provider_state_matrix_rows:{coverage['row_count']}!=760806"
        )
    if coverage["provider_no_data_count"] != 11830:
        blockers.append(
            f"provider_no_data_count:{coverage['provider_no_data_count']}!=11830"
        )

    elapsed_total = max(time.time() - started, 0.001)
    free_after = shutil.disk_usage(repo).free / (1024 ** 3)

    decision = (
        "NORMALIZED_AUTHORITY_BUILT_READY_FOR_RAW_TO_NORMALIZED_PARITY_CERTIFICATION"
        if not blockers
        else "NORMALIZED_AUTHORITY_BUILT_WITH_BLOCKERS"
    )

    summary = {
        "artifact_type": "signalforge_thetadata_full_normalized_authority",
        "version": VERSION,
        "raw_authority_root": str(raw_root),
        "normalized_authority_root": str(out_root),
        "raw_authority_mutation": "none",
        "workers": workers,
        "expected_raw_ledgers": EXPECTED_LEDGER_COUNT,
        "complete_normalized_ledgers": complete_count,
        **all_totals,
        "provider_state_matrix": coverage,
        "failure_count_this_run": len(failures),
        "failures_this_run": failures,
        "elapsed_seconds_this_run": elapsed_total,
        "free_disk_gib_after": free_after,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "decision": decision,
        "next_gate": (
            "EXHAUSTIVE_RAW_TO_NORMALIZED_PARITY_CERTIFICATION"
            if not blockers
            else "RESOLVE_ONLY_NORMALIZATION_BLOCKERS_AND_RESUME"
        ),
    }

    manifests = out_root / "manifests"
    manifests.mkdir(parents=True, exist_ok=True)
    summary_path = manifests / "full_normalization_summary_v1576b.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.76b compact ---")
    print(f"normalized ledgers complete:             {complete_count:,} / {EXPECTED_LEDGER_COUNT:,}")
    print(f"raw rows accounted:                      {all_totals['raw_rows']:,}")
    print(f"retained normalized rows:                {all_totals['retained_normalized_rows']:,}")
    print(f"exact duplicate rows excluded:           {all_totals['exact_duplicate_rows_excluded']:,}")
    print(f"conflicting duplicate keys:              {all_totals['conflicting_key_count']:,}")
    print(f"conflicting rows excluded:                {all_totals['conflicting_rows_excluded']:,}")
    print(f"expired rows excluded:                   {all_totals['expired_rows_excluded']:,}")
    print(f"malformed rows excluded:                 {all_totals['malformed_rows_excluded']:,}")
    print(f"accounting delta:                         {all_totals['raw_to_normalized_accounting_delta']:,}")
    print(f"provider state matrix rows:               {coverage['row_count']:,}")
    print(f"provider-no-data states preserved:        {coverage['provider_no_data_count']:,}")
    print(f"failures this run:                        {len(failures):,}")
    print(f"free disk after:                          {free_after:.2f} GiB")
    print(f"blocker count:                            {len(blockers):,}")
    print(f"decision:                                 {decision}")
    print(f"summary:                                  {summary_path}")
    print(f"next gate:                                {summary['next_gate']}")

    conn.close()

    if blockers:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
