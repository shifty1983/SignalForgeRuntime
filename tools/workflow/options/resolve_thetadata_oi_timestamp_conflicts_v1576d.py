#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import sqlite3
from collections import defaultdict
from pathlib import Path

import zstandard as zstd

from thetadata_normalization_v1576b_common import (
    canonical_identity,
    normalized_row,
    iter_raw_rows,
    dumps_canonical,
    sha256_file,
)

VERSION = "1.5.76d"
POLICY = "retain_latest_timestamp_when_open_interest_payload_is_identical"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--raw-authority-root", required=True)
    p.add_argument("--normalized-authority-root", required=True)
    return p.parse_args()


def parse_ts(v):
    return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def economic_payload(row):
    # Timestamp is deliberately excluded. v1.5.76c proved that timestamp is
    # the only differing field across all 40,282 conflict groups.
    return {
        k: v for k, v in row.items()
        if k != "timestamp"
    }


def key_tuple(row):
    k = canonical_identity(row)
    if k is None:
        raise RuntimeError("Conflict ledger row lacks canonical identity.")
    return k


def iter_zst(path: Path):
    dctx = zstd.ZstdDecompressor()
    with path.open("rb") as raw:
        with dctx.stream_reader(raw) as zr:
            buf = io.BufferedReader(zr, buffer_size=1024 * 1024)
            while True:
                line = buf.readline()
                if not line:
                    break
                if line.strip():
                    yield json.loads(line)


def load_selected_conflicts(conflict_path: Path):
    groups = defaultdict(list)
    for row in iter_zst(conflict_path):
        groups[key_tuple(row)].append(row)

    selected = {}
    rejected = {}
    for key, rows in groups.items():
        if len(rows) != 2:
            raise RuntimeError(
                f"{conflict_path}: expected exactly two rows for {key}; got {len(rows)}"
            )

        a, b = rows
        if economic_payload(a) != economic_payload(b):
            raise RuntimeError(
                f"{conflict_path}: non-timestamp payload conflict detected for {key}"
            )

        ta, tb = parse_ts(a["timestamp"]), parse_ts(b["timestamp"])
        if ta == tb:
            raise RuntimeError(
                f"{conflict_path}: timestamps unexpectedly equal for {key}"
            )

        if ta > tb:
            selected[key] = a
            rejected[key] = b
        else:
            selected[key] = b
            rejected[key] = a

    return selected, rejected


def rebuild_normalized_ledger(
    raw_path: Path,
    final_normalized_path: Path,
    selected: dict,
):
    temp = final_normalized_path.with_suffix(
        final_normalized_path.suffix + ".v1576d.partial"
    )
    if temp.exists():
        temp.unlink()
    temp.parent.mkdir(parents=True, exist_ok=True)

    cctx = zstd.ZstdCompressor(level=6)
    raw_rows = 0
    expired_rows = 0
    active_unique_rows = 0
    selected_rows_written = 0
    earlier_timestamp_rows_excluded = 0
    malformed_rows = 0
    seen_nonconflict = set()

    with temp.open("wb") as out:
        with cctx.stream_writer(out, closefd=False) as zw:
            for raw in iter_raw_rows(raw_path):
                raw_rows += 1
                key = canonical_identity(raw)
                if key is None:
                    malformed_rows += 1
                    continue

                if key[2] < key[1]:
                    expired_rows += 1
                    continue

                nr = normalized_row(raw, key)

                chosen = selected.get(key)
                if chosen is not None:
                    if str(nr.get("timestamp")) == str(chosen.get("timestamp")):
                        zw.write(dumps_canonical(nr))
                        selected_rows_written += 1
                    else:
                        earlier_timestamp_rows_excluded += 1
                    continue

                # v1.5.76b proved no active exact duplicates outside the
                # conflict population. Enforce uniqueness again here.
                if key in seen_nonconflict:
                    raise RuntimeError(
                        f"Unexpected duplicate outside proven conflict population: {key}"
                    )
                seen_nonconflict.add(key)
                zw.write(dumps_canonical(nr))
                active_unique_rows += 1

    if selected_rows_written != len(selected):
        raise RuntimeError(
            f"Selected-row write mismatch: wrote {selected_rows_written}, "
            f"expected {len(selected)}"
        )
    if earlier_timestamp_rows_excluded != len(selected):
        raise RuntimeError(
            f"Rejected-row count mismatch: excluded {earlier_timestamp_rows_excluded}, "
            f"expected {len(selected)}"
        )
    if malformed_rows:
        raise RuntimeError(f"Malformed rows encountered during targeted rebuild: {malformed_rows}")

    os.replace(temp, final_normalized_path)

    retained = active_unique_rows + selected_rows_written
    accounted = retained + expired_rows + earlier_timestamp_rows_excluded

    return {
        "raw_rows": raw_rows,
        "retained_normalized_rows": retained,
        "expired_rows_excluded": expired_rows,
        "timestamp_duplicate_rows_excluded": earlier_timestamp_rows_excluded,
        "selected_latest_timestamp_rows": selected_rows_written,
        "accounted_rows": accounted,
        "accounting_delta": raw_rows - accounted,
        "normalized_path": str(final_normalized_path),
        "normalized_compressed_bytes": final_normalized_path.stat().st_size,
        "normalized_compressed_sha256": sha256_file(final_normalized_path),
    }


def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    raw_root = Path(a.raw_authority_root).resolve()
    norm_root = Path(a.normalized_authority_root).resolve()

    reconciliation = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_conflicting_duplicate_reconciliation_v1576c"
        / "signalforge_thetadata_conflicting_duplicate_reconciliation_v1576c_summary.json"
    )
    full_summary = norm_root / "manifests" / "full_normalization_summary_v1576b.json"
    physical_manifest = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_completeness_certification_v1575c"
        / "physical_integrity_manifest.csv"
    )
    state_db = norm_root / "state" / "normalization_state_v1576.sqlite"

    for p in (reconciliation, full_summary, physical_manifest, state_db):
        if not p.exists():
            raise RuntimeError(f"Required evidence missing: {p}")

    rec = json.loads(reconciliation.read_text(encoding="utf-8-sig"))
    if rec.get("decision") != "CONFLICT_POPULATION_RECONCILED_READY_FOR_RESOLUTION_POLICY":
        raise RuntimeError("v1.5.76c reconciliation is not green.")
    if int(rec.get("observed_conflict_keys", 0)) != 40282:
        raise RuntimeError("Unexpected conflict-key population.")
    if int(rec.get("observed_conflict_rows", 0)) != 80564:
        raise RuntimeError("Unexpected conflict-row population.")
    if int(rec.get("same_timestamp_conflict_groups", 0)) != 0:
        raise RuntimeError("Same-timestamp conflict groups exist.")
    if int(rec.get("unresolvable_by_latest_timestamp", 0)) != 0:
        raise RuntimeError("Some conflict groups are not resolvable by latest timestamp.")

    print("\n--- ThetaData OI timestamp conflict resolution v1.5.76d ---")
    print(f"RAW authority:              {raw_root}")
    print(f"normalized authority:       {norm_root}")
    print("RAW mutation:               NONE")
    print("resolution population:      40,282 OI canonical keys")
    print("proven difference:          timestamp only")
    print("economic OI payload:        identical within every pair")
    print("resolution policy:          retain later provider timestamp")
    print("affected ledgers only:      YES")

    physical = {}
    with physical_manifest.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r["stream"] == "open_interest":
                physical[r["shard_id"]] = r

    conflict_root = norm_root / "conflicts" / "open_interest"
    conflict_files = [
        p for p in conflict_root.rglob("*.ndjson.zst")
        if p.stat().st_size > 0
    ]

    affected = []
    total_keys = 0
    total_conflict_rows = 0

    conn = sqlite3.connect(str(state_db))
    conn.row_factory = sqlite3.Row

    # Extend persistent state so future resume/inspection understands why these
    # rows are no longer hard conflicts.
    cols = {
        r[1] for r in conn.execute("pragma table_info(ledgers)").fetchall()
    }
    if "resolved_timestamp_duplicate_rows" not in cols:
        conn.execute(
            "alter table ledgers add column resolved_timestamp_duplicate_rows integer default 0"
        )
    if "resolution_version" not in cols:
        conn.execute(
            "alter table ledgers add column resolution_version text"
        )
    conn.commit()

    for conflict_path in sorted(conflict_files):
        # Expected path:
        # conflicts/open_interest/symbol=TUR/year=2023/q=4.ndjson.zst
        symbol = next(
            part.split("=", 1)[1]
            for part in conflict_path.parts
            if part.startswith("symbol=")
        )
        year = next(
            part.split("=", 1)[1]
            for part in conflict_path.parts
            if part.startswith("year=")
        )
        qpart = conflict_path.name
        quarter = qpart.split("=", 1)[1].split(".", 1)[0]
        shard_id = f"{symbol}_{year}Q{quarter}"

        selected, rejected = load_selected_conflicts(conflict_path)
        if not selected:
            continue

        raw_meta = physical.get(shard_id)
        if raw_meta is None:
            raise RuntimeError(f"No physical raw manifest row for {shard_id}/open_interest")

        raw_path = Path(raw_meta["path"])
        if sha256_file(raw_path).lower() != raw_meta["compressed_sha256"].lower():
            raise RuntimeError(f"RAW SHA mismatch before targeted rebuild: {shard_id}")

        normalized_path = (
            norm_root / "normalized" / "open_interest"
            / f"symbol={symbol}" / f"year={year}" / f"q={quarter}.ndjson.zst"
        )
        if not normalized_path.exists():
            raise RuntimeError(f"Normalized OI ledger missing: {normalized_path}")

        result = rebuild_normalized_ledger(
            raw_path=raw_path,
            final_normalized_path=normalized_path,
            selected=selected,
        )
        if result["accounting_delta"] != 0:
            raise RuntimeError(
                f"{shard_id}: targeted accounting delta {result['accounting_delta']}"
            )

        dbrow = conn.execute(
            """
            select raw_rows,retained_rows,expired_rows,exact_duplicate_rows,
                   conflicting_key_count,conflicting_rows,malformed_rows
            from ledgers
            where shard_id=? and stream='open_interest'
            """,
            (shard_id,),
        ).fetchone()
        if dbrow is None:
            raise RuntimeError(f"Normalization state row missing: {shard_id}/open_interest")

        conflict_keys = len(selected)
        if int(dbrow["conflicting_key_count"] or 0) != conflict_keys:
            raise RuntimeError(
                f"{shard_id}: state conflict-key count "
                f"{dbrow['conflicting_key_count']} != {conflict_keys}"
            )
        if int(dbrow["conflicting_rows"] or 0) != conflict_keys * 2:
            raise RuntimeError(
                f"{shard_id}: state conflict-row count "
                f"{dbrow['conflicting_rows']} != {conflict_keys*2}"
            )

        # Reclassify the rejected earlier-timestamp observation as a
        # deterministic normalized duplicate exclusion. This preserves global
        # accounting in the existing v1.5.76 state schema while the added
        # resolved_timestamp_duplicate_rows field records the exact semantics.
        new_retained = int(dbrow["retained_rows"] or 0) + conflict_keys
        new_exact_dupes = int(dbrow["exact_duplicate_rows"] or 0) + conflict_keys

        conn.execute(
            """
            update ledgers
            set retained_rows=?,
                exact_duplicate_rows=?,
                conflicting_key_count=0,
                conflicting_rows=0,
                resolved_timestamp_duplicate_rows=?,
                resolution_version=?,
                accounting_delta=0
            where shard_id=? and stream='open_interest'
            """,
            (
                new_retained,
                new_exact_dupes,
                conflict_keys,
                VERSION,
                shard_id,
            ),
        )
        conn.commit()

        # Update the v1.5.76b receipt so resumability will not overwrite the
        # resolved normalized file with the old conflict-excluding semantics.
        receipt = (
            norm_root / "receipts" / "open_interest" / f"{shard_id}.json"
        )
        if not receipt.exists():
            raise RuntimeError(f"Receipt missing: {receipt}")
        rj = json.loads(receipt.read_text(encoding="utf-8-sig"))
        rj["retained_normalized_rows"] = new_retained
        rj["exact_duplicate_rows_excluded"] = new_exact_dupes
        rj["conflicting_key_count"] = 0
        rj["conflicting_rows_excluded"] = 0
        rj["raw_to_normalized_accounting_delta"] = 0
        rj["resolution_v1576d"] = {
            "policy": POLICY,
            "proven_conflict_field_difference": ["timestamp"],
            "resolved_key_count": conflict_keys,
            "selected_latest_timestamp_rows": conflict_keys,
            "earlier_timestamp_rows_excluded": conflict_keys,
            "economic_payload_identical": True,
            "source_conflict_ledger": str(conflict_path),
        }
        rj["outputs"]["normalized"]["row_count"] = result["retained_normalized_rows"]
        rj["outputs"]["normalized"]["compressed_bytes"] = result["normalized_compressed_bytes"]
        rj["outputs"]["normalized"]["compressed_sha256"] = result["normalized_compressed_sha256"]

        temp_receipt = receipt.with_suffix(".json.v1576d.partial")
        temp_receipt.write_text(
            json.dumps(rj, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temp_receipt, receipt)

        affected.append({
            "shard_id": shard_id,
            "conflict_keys_resolved": conflict_keys,
            "conflict_rows_source": conflict_keys * 2,
            "latest_timestamp_rows_retained": conflict_keys,
            "earlier_timestamp_rows_excluded": conflict_keys,
            **result,
        })
        total_keys += conflict_keys
        total_conflict_rows += conflict_keys * 2

        print(
            f"[RESOLVE {len(affected):>3}] {shard_id} "
            f"keys={conflict_keys:,} "
            f"raw={result['raw_rows']:,} "
            f"retained={result['retained_normalized_rows']:,}",
            flush=True,
        )

    if total_keys != 40282:
        raise RuntimeError(
            f"Resolved key population {total_keys} != expected 40,282"
        )
    if total_conflict_rows != 80564:
        raise RuntimeError(
            f"Resolved conflict-row population {total_conflict_rows} != expected 80,564"
        )

    # Recompute complete normalized totals from persistent state.
    rows = conn.execute(
        """
        select status,raw_rows,retained_rows,expired_rows,exact_duplicate_rows,
               conflicting_key_count,conflicting_rows,malformed_rows,
               accounting_delta,resolved_timestamp_duplicate_rows
        from ledgers
        """
    ).fetchall()

    complete = sum(r["status"] == "complete" for r in rows)
    totals = {
        "raw_rows": sum(int(r["raw_rows"] or 0) for r in rows if r["status"] == "complete"),
        "retained_normalized_rows": sum(int(r["retained_rows"] or 0) for r in rows if r["status"] == "complete"),
        "expired_rows_excluded": sum(int(r["expired_rows"] or 0) for r in rows if r["status"] == "complete"),
        "normalized_duplicate_rows_excluded": sum(int(r["exact_duplicate_rows"] or 0) for r in rows if r["status"] == "complete"),
        "unresolved_conflicting_key_count": sum(int(r["conflicting_key_count"] or 0) for r in rows if r["status"] == "complete"),
        "unresolved_conflicting_rows": sum(int(r["conflicting_rows"] or 0) for r in rows if r["status"] == "complete"),
        "malformed_rows_excluded": sum(int(r["malformed_rows"] or 0) for r in rows if r["status"] == "complete"),
        "accounting_delta": sum(int(r["accounting_delta"] or 0) for r in rows if r["status"] == "complete"),
        "resolved_timestamp_duplicate_rows": sum(int(r["resolved_timestamp_duplicate_rows"] or 0) for r in rows if r["status"] == "complete"),
    }

    global_accounted = (
        totals["retained_normalized_rows"]
        + totals["expired_rows_excluded"]
        + totals["normalized_duplicate_rows_excluded"]
        + totals["unresolved_conflicting_rows"]
        + totals["malformed_rows_excluded"]
    )
    global_delta = totals["raw_rows"] - global_accounted

    blockers = []
    if complete != 12738:
        blockers.append(f"normalized_ledgers:{complete}!=12738")
    if totals["unresolved_conflicting_key_count"]:
        blockers.append(
            f"unresolved_conflicting_keys:{totals['unresolved_conflicting_key_count']}"
        )
    if totals["unresolved_conflicting_rows"]:
        blockers.append(
            f"unresolved_conflicting_rows:{totals['unresolved_conflicting_rows']}"
        )
    if totals["malformed_rows_excluded"]:
        blockers.append(
            f"malformed_rows:{totals['malformed_rows_excluded']}"
        )
    if totals["accounting_delta"]:
        blockers.append(
            f"ledger_accounting_delta:{totals['accounting_delta']}"
        )
    if global_delta:
        blockers.append(f"global_accounting_delta:{global_delta}")
    if totals["resolved_timestamp_duplicate_rows"] != 40282:
        blockers.append(
            "resolved_timestamp_duplicate_rows:"
            f"{totals['resolved_timestamp_duplicate_rows']}!=40282"
        )

    out_dir = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_oi_timestamp_conflict_resolution_v1576d"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    affected_path = out_dir / "affected_open_interest_ledgers_v1576d.json"
    affected_path.write_text(
        json.dumps(affected, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    policy_path = out_dir / "open_interest_timestamp_conflict_policy_v1576d.json"
    policy_path.write_text(
        json.dumps({
            "artifact_type": "signalforge_open_interest_timestamp_conflict_policy",
            "version": VERSION,
            "policy": POLICY,
            "evidence": {
                "conflict_key_count": 40282,
                "conflict_row_count": 80564,
                "stream": "open_interest",
                "group_size": 2,
                "differing_fields": ["timestamp"],
                "economic_payload_identical": True,
                "all_pairs_have_different_timestamps": True,
                "all_pairs_have_unique_latest_timestamp": True,
            },
            "rule": (
                "For a canonical open-interest key with two provider rows whose "
                "entire economic payload is identical and only timestamp differs, "
                "retain the later provider timestamp and classify the earlier row "
                "as a deterministic normalized duplicate exclusion."
            ),
            "raw_authority_mutation": "none",
        }, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    decision = (
        "NORMALIZED_AUTHORITY_CONFLICTS_RESOLVED_READY_FOR_PARITY_CERTIFICATION"
        if not blockers
        else "NORMALIZED_AUTHORITY_CONFLICT_RESOLUTION_BLOCKED"
    )
    summary = {
        "artifact_type": "signalforge_thetadata_oi_timestamp_conflict_resolution",
        "version": VERSION,
        "raw_authority_mutation": "none",
        "normalized_authority_root": str(norm_root),
        "resolution_policy": POLICY,
        "affected_ledger_count": len(affected),
        "resolved_conflict_keys": total_keys,
        "source_conflict_rows": total_conflict_rows,
        **totals,
        "global_accounted_rows": global_accounted,
        "global_accounting_delta": global_delta,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "decision": decision,
        "next_gate": (
            "EXHAUSTIVE_RAW_TO_NORMALIZED_PARITY_CERTIFICATION"
            if not blockers
            else "REPAIR_ONLY_CONFLICT_RESOLUTION_BLOCKERS"
        ),
        "policy_path": str(policy_path),
        "affected_ledgers_path": str(affected_path),
    }

    summary_path = out_dir / "signalforge_thetadata_oi_timestamp_conflict_resolution_v1576d_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    # Also publish a normalized-authority manifest closure.
    manifest_path = norm_root / "manifests" / "normalization_conflict_resolution_v1576d.json"
    manifest_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- v1.5.76d compact ---")
    print(f"affected OI ledgers:                    {len(affected):,}")
    print(f"resolved conflict keys:                 {total_keys:,}")
    print(f"source conflict rows:                   {total_conflict_rows:,}")
    print(f"latest-timestamp rows retained:         {total_keys:,}")
    print(f"earlier-timestamp rows excluded:        {total_keys:,}")
    print(f"normalized ledgers complete:            {complete:,} / 12,738")
    print(f"raw rows:                               {totals['raw_rows']:,}")
    print(f"retained normalized rows:               {totals['retained_normalized_rows']:,}")
    print(f"normalized duplicate rows excluded:     {totals['normalized_duplicate_rows_excluded']:,}")
    print(f"expired rows excluded:                  {totals['expired_rows_excluded']:,}")
    print(f"unresolved conflict keys:               {totals['unresolved_conflicting_key_count']:,}")
    print(f"malformed rows:                         {totals['malformed_rows_excluded']:,}")
    print(f"global accounting delta:                {global_delta:,}")
    print(f"blocker count:                          {len(blockers):,}")
    print(f"decision:                               {decision}")
    print(f"summary:                                {summary_path}")
    print(f"next gate:                              {summary['next_gate']}")

    conn.close()

    if blockers:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
