#!/usr/bin/env python3
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

import zstandard as zstd

VERSION = "1.5.77a"

EXPECTED_SYMBOLS = 193
EXPECTED_SESSIONS = 1314
EXPECTED_UNITS = 253602
EXPECTED_STREAM_STATES = 760806
EXPECTED_SHARDS = 4246
EXPECTED_LEDGERS = 12738
EXPECTED_RAW_ROWS = 545866350
EXPECTED_RETAINED = 543699397
EXPECTED_EXPIRED = 2126671
EXPECTED_RESOLVED_TIMESTAMP_DUPLICATES = 40282
EXPECTED_PROVIDER_NO_DATA = 11830
EXPECTED_CONFLICT_KEYS = 40282
EXPECTED_CONFLICT_ROWS = 80564

STREAMS = ("at_time_quote", "greeks_eod", "open_interest")

READY = "OPTION_DATASET_READY_FOR_RESEARCH"
BLOCKED = "OPTION_DATASET_RAW_TO_NORMALIZED_PARITY_BLOCKED"


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--raw-authority-root", required=True)
    p.add_argument("--normalized-authority-root", required=True)
    p.add_argument("--workers", type=int, default=4)
    return p.parse_args()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(8 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def iter_zst_jsonl(path: Path):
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


def norm_date(v: Any) -> str | None:
    if v in (None, ""):
        return None
    s = str(v).strip()
    if len(s) < 10:
        return None
    candidate = s[:10]
    try:
        dt.date.fromisoformat(candidate)
        return candidate
    except Exception:
        return None


def norm_strike(v: Any) -> str | None:
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except Exception:
        return None
    if not math.isfinite(f) or f <= 0:
        return None
    return format(f, ".8f").rstrip("0").rstrip(".")


def norm_right(v: Any) -> str | None:
    s = str(v or "").strip().upper()
    if s in {"CALL", "C"}:
        return "CALL"
    if s in {"PUT", "P"}:
        return "PUT"
    return None


def canonical_key(row: dict[str, Any]):
    symbol = str(row.get("symbol") or "").strip().upper()
    obs = norm_date(row.get("observation_date"))
    exp = norm_date(row.get("expiration"))
    strike = norm_strike(row.get("strike"))
    right = norm_right(row.get("right"))
    if not all((symbol, obs, exp, strike, right)):
        return None
    return (symbol, obs, exp, strike, right)


def economic_payload(row: dict[str, Any]):
    return {
        k: v for k, v in row.items()
        if k != "timestamp"
    }


def parse_ts(v: Any):
    if v in (None, ""):
        return None
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except Exception:
        return None


def partition_from_path(path: Path):
    symbol = None
    year = None
    quarter = None
    for part in path.parts:
        if part.startswith("symbol="):
            symbol = part.split("=", 1)[1]
        elif part.startswith("year="):
            year = part.split("=", 1)[1]
    m = re.search(r"q=([1-4])", path.name)
    if m:
        quarter = m.group(1)
    if not (symbol and year and quarter):
        raise RuntimeError(f"Could not infer partition from {path}")
    return symbol.upper(), year, quarter


def shard_id_for(path: Path):
    symbol, year, quarter = partition_from_path(path)
    return f"{symbol}_{year}Q{quarter}"


def stream_from_path(path: Path):
    for s in STREAMS:
        if s in path.parts:
            return s
    raise RuntimeError(f"Could not infer stream from {path}")


def load_receipt(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def receipt_output_meta(receipt: dict, name: str):
    outputs = receipt.get("outputs") or {}
    meta = outputs.get(name)
    if not isinstance(meta, dict):
        raise RuntimeError(f"Receipt missing output metadata: {name}")
    return meta


def conflict_key_string(key):
    return "\x1f".join(key)


def build_conflict_authority(norm_root: Path):
    """
    Reads the preserved v1.5.76b conflict provenance (80,564 OI rows), proves
    all groups are pairs with identical economic payload and differing
    timestamps, and returns the expected retained latest timestamp by
    shard/key for targeted physical verification inside active normalized
    ledgers.
    """
    groups = collections.defaultdict(list)
    rows = 0

    base = norm_root / "conflicts" / "open_interest"
    if base.exists():
        for path in base.rglob("*.ndjson.zst"):
            if path.stat().st_size == 0:
                continue
            sid = shard_id_for(path)
            for row in iter_zst_jsonl(path):
                key = canonical_key(row)
                if key is None:
                    raise RuntimeError(f"Malformed conflict provenance row: {path}")
                groups[(sid, key)].append(row)
                rows += 1

    blockers = []
    latest_by_shard = collections.defaultdict(dict)
    same_timestamp = 0
    payload_mismatch = 0
    non_pair = 0

    for (sid, key), pair in groups.items():
        if len(pair) != 2:
            non_pair += 1
            continue

        a, b = pair
        if economic_payload(a) != economic_payload(b):
            payload_mismatch += 1
            continue

        ta = parse_ts(a.get("timestamp"))
        tb = parse_ts(b.get("timestamp"))
        if ta is None or tb is None:
            blockers.append(f"unparseable_conflict_timestamp:{sid}:{key}")
            continue
        if ta == tb:
            same_timestamp += 1
            continue

        chosen = a if ta > tb else b
        latest_by_shard[sid][conflict_key_string(key)] = str(chosen["timestamp"])

    if len(groups) != EXPECTED_CONFLICT_KEYS:
        blockers.append(
            f"conflict_key_count:{len(groups)}!={EXPECTED_CONFLICT_KEYS}"
        )
    if rows != EXPECTED_CONFLICT_ROWS:
        blockers.append(
            f"conflict_row_count:{rows}!={EXPECTED_CONFLICT_ROWS}"
        )
    if non_pair:
        blockers.append(f"non_pair_conflict_groups:{non_pair}")
    if payload_mismatch:
        blockers.append(f"economic_payload_conflicts:{payload_mismatch}")
    if same_timestamp:
        blockers.append(f"same_timestamp_conflicts:{same_timestamp}")

    return latest_by_shard, {
        "conflict_keys": len(groups),
        "conflict_rows": rows,
        "non_pair_groups": non_pair,
        "economic_payload_mismatches": payload_mismatch,
        "same_timestamp_groups": same_timestamp,
        "blockers": blockers,
    }


def scan_output_file(
    path: Path,
    expected_sha: str,
    expected_bytes: int,
    expected_rows: int,
    stream: str,
    shard_id: str,
    category: str,
    expected_conflicts: dict[str, str] | None,
):
    result = {
        "path": str(path),
        "stream": stream,
        "shard_id": shard_id,
        "category": category,
        "row_count": 0,
        "compressed_bytes": None,
        "compressed_sha256": None,
        "duplicate_keys": 0,
        "malformed_rows": 0,
        "wrong_partition_rows": 0,
        "observation_timestamp_date_mismatches": 0,
        "eligibility_violations": 0,
        "conflict_expected_keys": len(expected_conflicts or {}),
        "conflict_latest_rows_matched": 0,
        "conflict_latest_timestamp_mismatches": 0,
        "conflict_keys_missing": 0,
        "date_counts": {},
        "errors": [],
    }

    if not path.exists():
        result["errors"].append("missing_output_file")
        return result

    result["compressed_bytes"] = path.stat().st_size
    if int(result["compressed_bytes"]) != int(expected_bytes):
        result["errors"].append(
            f"compressed_bytes:{result['compressed_bytes']}!={expected_bytes}"
        )

    observed_sha = sha256_file(path)
    result["compressed_sha256"] = observed_sha
    if observed_sha.lower() != str(expected_sha).lower():
        result["errors"].append(
            f"compressed_sha256:{observed_sha}!={expected_sha}"
        )

    symbol_expected, year_expected, q_expected = partition_from_path(path)
    seen = set()
    date_counts = collections.Counter()
    expected_conflicts = expected_conflicts or {}
    conflict_seen = set()

    try:
        for row in iter_zst_jsonl(path):
            result["row_count"] += 1
            key = canonical_key(row)

            if category == "malformed":
                # malformed side-ledger rows have wrapper shape {reason,raw}.
                # The production build reported zero, so any physical row is a
                # blocker regardless of shape.
                result["malformed_rows"] += 1
                continue

            if key is None:
                result["malformed_rows"] += 1
                continue

            symbol, obs, exp, strike, right = key
            date_counts[obs] += 1

            # Physical partition must agree with row identity.
            obs_date = dt.date.fromisoformat(obs)
            obs_q = str(((obs_date.month - 1) // 3) + 1)
            if (
                symbol != symbol_expected
                or str(obs_date.year) != year_expected
                or obs_q != q_expected
            ):
                result["wrong_partition_rows"] += 1

            # Normalized observation_date must remain derivable from provider
            # timestamp; normalization cannot silently move a row across dates.
            ts_date = norm_date(row.get("timestamp"))
            if ts_date != obs:
                result["observation_timestamp_date_mismatches"] += 1

            if category == "normalized":
                if exp < obs:
                    result["eligibility_violations"] += 1

                if key in seen:
                    result["duplicate_keys"] += 1
                else:
                    seen.add(key)

                ck = conflict_key_string(key)
                expected_latest = expected_conflicts.get(ck)
                if expected_latest is not None:
                    conflict_seen.add(ck)
                    if str(row.get("timestamp")) == expected_latest:
                        result["conflict_latest_rows_matched"] += 1
                    else:
                        result["conflict_latest_timestamp_mismatches"] += 1

            elif category == "expired":
                if not (exp < obs):
                    result["eligibility_violations"] += 1

    except Exception as exc:
        result["errors"].append(
            f"scan_failed:{type(exc).__name__}:{exc}"
        )

    result["date_counts"] = dict(date_counts)

    if int(result["row_count"]) != int(expected_rows):
        result["errors"].append(
            f"row_count:{result['row_count']}!={expected_rows}"
        )

    if category == "normalized" and expected_conflicts:
        result["conflict_keys_missing"] = (
            len(expected_conflicts) - len(conflict_seen)
        )

    return result


def scan_ledger_task(task):
    (
        shard_id,
        stream,
        receipt_path,
        raw_expected_sha,
        raw_expected_rows,
        state_record,
        conflict_expected,
    ) = task

    out = {
        "shard_id": shard_id,
        "stream": stream,
        "input_lineage_errors": [],
        "outputs": {},
    }

    receipt = load_receipt(Path(receipt_path))

    receipt_input_sha = str(receipt.get("input_compressed_sha256") or "")
    if receipt_input_sha.lower() != str(raw_expected_sha).lower():
        out["input_lineage_errors"].append(
            f"receipt_input_sha:{receipt_input_sha}!={raw_expected_sha}"
        )

    if int(receipt.get("raw_rows", -1)) != int(raw_expected_rows):
        out["input_lineage_errors"].append(
            f"receipt_raw_rows:{receipt.get('raw_rows')}!={raw_expected_rows}"
        )

    expected_by_category = {
        "normalized": int(state_record["retained_rows"] or 0),
        "expired": int(state_record["expired_rows"] or 0),
        "malformed": int(state_record["malformed_rows"] or 0),
    }

    for category in ("normalized", "expired", "malformed"):
        meta = receipt_output_meta(receipt, category)
        path = Path(meta["path"])
        out["outputs"][category] = scan_output_file(
            path=path,
            expected_sha=str(meta["compressed_sha256"]),
            expected_bytes=int(meta["compressed_bytes"]),
            expected_rows=expected_by_category[category],
            stream=stream,
            shard_id=shard_id,
            category=category,
            expected_conflicts=(
                conflict_expected
                if category == "normalized" and stream == "open_interest"
                else None
            ),
        )

    return out


def scan_coverage_matrix(path: Path, raw_db: Path):
    matrix = {}
    rows = 0
    nodata = 0
    malformed = 0
    duplicate_keys = 0

    for row in iter_zst_jsonl(path):
        rows += 1
        key = (
            str(row.get("stream") or ""),
            str(row.get("symbol") or "").upper(),
            str(row.get("quote_date") or ""),
        )
        if not all(key):
            malformed += 1
            continue
        if key in matrix:
            duplicate_keys += 1
        matrix[key] = (
            str(row.get("status") or ""),
            int(row.get("row_count") or 0),
        )
        if str(row.get("status")) == "provider_no_data":
            nodata += 1

    conn = sqlite3.connect(str(raw_db))
    conn.row_factory = sqlite3.Row
    raw = {
        (
            str(r["stream"]),
            str(r["symbol"]).upper(),
            str(r["quote_date"]),
        ): (
            str(r["status"]),
            int(r["row_count"] or 0),
        )
        for r in conn.execute(
            "select stream,symbol,quote_date,status,row_count from requests"
        )
    }
    conn.close()

    missing = set(raw) - set(matrix)
    extra = set(matrix) - set(raw)
    mismatched = sum(
        1 for k in set(raw) & set(matrix)
        if raw[k] != matrix[k]
    )

    return matrix, {
        "row_count": rows,
        "provider_no_data_count": nodata,
        "malformed_rows": malformed,
        "duplicate_keys": duplicate_keys,
        "raw_db_state_count": len(raw),
        "missing_vs_raw_db": len(missing),
        "extra_vs_raw_db": len(extra),
        "status_or_row_count_mismatches": mismatched,
    }


def write_csv(path: Path, rows: list[dict[str, Any]]):
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = []
    seen = set()
    for row in rows:
        for k in row:
            if k not in seen:
                seen.add(k)
                keys.append(k)
    if not keys:
        keys = ["empty"]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        if rows:
            w.writerows(rows)


def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    raw_root = Path(a.raw_authority_root).resolve()
    norm_root = Path(a.normalized_authority_root).resolve()
    workers = max(1, min(int(a.workers), 6))

    raw_closure_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_certification_closure_v1575d"
        / "signalforge_thetadata_raw_authority_certification_closure_v1575d_summary.json"
    )
    resolution_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_oi_timestamp_conflict_resolution_v1576d"
        / "signalforge_thetadata_oi_timestamp_conflict_resolution_v1576d_summary.json"
    )
    physical_manifest_path = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_authority_completeness_certification_v1575c"
        / "physical_integrity_manifest.csv"
    )
    norm_state_db = norm_root / "state" / "normalization_state_v1576.sqlite"
    raw_state_db = raw_root / "state" / "acquisition_state_v1571.sqlite"
    coverage_path = (
        norm_root / "coverage"
        / "provider_request_state_matrix_v1576.ndjson.zst"
    )

    required = (
        raw_closure_path,
        resolution_path,
        physical_manifest_path,
        norm_state_db,
        raw_state_db,
        coverage_path,
    )
    for p in required:
        if not p.exists():
            raise RuntimeError(f"Required upstream evidence missing: {p}")

    raw_closure = load_json(raw_closure_path)
    resolution = load_json(resolution_path)

    if raw_closure.get("decision") != (
        "RAW_AUTHORITY_READY_FOR_NORMALIZATION_WITH_PROVIDER_EXCEPTIONS_INVENTORIED"
    ):
        raise RuntimeError("RAW authority closure is not green.")

    if resolution.get("decision") != (
        "NORMALIZED_AUTHORITY_CONFLICTS_RESOLVED_READY_FOR_PARITY_CERTIFICATION"
    ):
        raise RuntimeError("Normalized conflict resolution is not green.")

    out_dir = (
        repo / "artifacts" / "current_run" / "00_sources" / "options"
        / "thetadata_raw_to_normalized_parity_certification_v1577a"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\n--- ThetaData FINAL RAW -> NORMALIZED parity certification v1.5.77a ---")
    print(f"RAW authority:               {raw_root}")
    print(f"normalized authority:        {norm_root}")
    print(f"workers:                     {workers}")
    print("RAW mutation:                NONE")
    print("normalized ledger mutation:  NONE")
    print("scope:                       exhaustive physical normalized authority")
    print("success action:              write OPTION_DATASET_READY_FOR_RESEARCH lock")

    blockers = []

    # 1. Certified RAW physical lineage.
    physical = {}
    with physical_manifest_path.open("r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            physical[(r["shard_id"], r["stream"])] = r

    if len(physical) != EXPECTED_LEDGERS:
        blockers.append(
            f"raw_physical_manifest_ledgers:{len(physical)}!={EXPECTED_LEDGERS}"
        )

    # 2. Persistent normalization state.
    conn = sqlite3.connect(str(norm_state_db))
    conn.row_factory = sqlite3.Row
    state_rows = conn.execute(
        """
        select shard_id,stream,input_sha256,status,raw_rows,retained_rows,
               expired_rows,exact_duplicate_rows,conflicting_key_count,
               conflicting_rows,malformed_rows,accounting_delta,receipt_path,
               resolved_timestamp_duplicate_rows,resolution_version
        from ledgers
        """
    ).fetchall()

    state = {
        (str(r["shard_id"]), str(r["stream"])): dict(r)
        for r in state_rows
    }
    conn.close()

    if len(state) != EXPECTED_LEDGERS:
        blockers.append(
            f"normalization_state_ledgers:{len(state)}!={EXPECTED_LEDGERS}"
        )

    noncomplete_state = [
        k for k, r in state.items()
        if str(r["status"]) != "complete"
    ]
    if noncomplete_state:
        blockers.append(
            f"noncomplete_normalization_state_ledgers:{len(noncomplete_state)}"
        )

    state_totals = {
        "raw_rows": sum(int(r["raw_rows"] or 0) for r in state.values()),
        "retained_rows": sum(int(r["retained_rows"] or 0) for r in state.values()),
        "expired_rows": sum(int(r["expired_rows"] or 0) for r in state.values()),
        "duplicate_rows": sum(int(r["exact_duplicate_rows"] or 0) for r in state.values()),
        "conflicting_key_count": sum(int(r["conflicting_key_count"] or 0) for r in state.values()),
        "conflicting_rows": sum(int(r["conflicting_rows"] or 0) for r in state.values()),
        "malformed_rows": sum(int(r["malformed_rows"] or 0) for r in state.values()),
        "accounting_delta": sum(int(r["accounting_delta"] or 0) for r in state.values()),
        "resolved_timestamp_duplicates": sum(
            int(r["resolved_timestamp_duplicate_rows"] or 0)
            for r in state.values()
        ),
    }

    expected_totals = {
        "raw_rows": EXPECTED_RAW_ROWS,
        "retained_rows": EXPECTED_RETAINED,
        "expired_rows": EXPECTED_EXPIRED,
        "duplicate_rows": EXPECTED_RESOLVED_TIMESTAMP_DUPLICATES,
        "conflicting_key_count": 0,
        "conflicting_rows": 0,
        "malformed_rows": 0,
        "accounting_delta": 0,
        "resolved_timestamp_duplicates": EXPECTED_RESOLVED_TIMESTAMP_DUPLICATES,
    }
    for k, expected in expected_totals.items():
        if state_totals[k] != expected:
            blockers.append(
                f"state_{k}:{state_totals[k]}!={expected}"
            )

    # 3. Preserve and independently reconcile the conflict-resolution evidence.
    conflict_latest_by_shard, conflict_summary = build_conflict_authority(norm_root)
    blockers.extend(conflict_summary["blockers"])

    # 4. Provider request-state matrix must be byte-for-semantic equivalent to
    # the certified RAW acquisition DB. This also proves provider_no_data was
    # preserved and not imputed away.
    coverage_matrix, coverage_summary = scan_coverage_matrix(
        coverage_path,
        raw_state_db,
    )
    if coverage_summary["row_count"] != EXPECTED_STREAM_STATES:
        blockers.append(
            f"coverage_matrix_rows:{coverage_summary['row_count']}!={EXPECTED_STREAM_STATES}"
        )
    if coverage_summary["provider_no_data_count"] != EXPECTED_PROVIDER_NO_DATA:
        blockers.append(
            f"coverage_provider_no_data:{coverage_summary['provider_no_data_count']}!={EXPECTED_PROVIDER_NO_DATA}"
        )
    for k in (
        "malformed_rows",
        "duplicate_keys",
        "missing_vs_raw_db",
        "extra_vs_raw_db",
        "status_or_row_count_mismatches",
    ):
        if coverage_summary[k]:
            blockers.append(
                f"coverage_{k}:{coverage_summary[k]}"
            )

    # 5. Exhaustively hash + parse every active/expired/malformed output and
    # compare it to receipt metadata and persistent state.
    tasks = []
    missing_state_or_physical = []

    for key, rec in sorted(state.items()):
        sid, stream = key
        raw = physical.get(key)
        if raw is None:
            missing_state_or_physical.append(
                {"shard_id": sid, "stream": stream, "missing": "raw_physical_manifest"}
            )
            continue

        rp = Path(str(rec["receipt_path"]))
        if not rp.exists():
            missing_state_or_physical.append(
                {"shard_id": sid, "stream": stream, "missing": "normalization_receipt"}
            )
            continue

        if str(rec["input_sha256"]).lower() != str(raw["compressed_sha256"]).lower():
            blockers.append(
                f"state_input_sha_lineage_mismatch:{sid}:{stream}"
            )

        if int(rec["raw_rows"] or 0) != int(raw["row_count"] or 0):
            blockers.append(
                f"state_raw_row_lineage_mismatch:{sid}:{stream}:"
                f"{rec['raw_rows']}!={raw['row_count']}"
            )

        tasks.append(
            (
                sid,
                stream,
                str(rp),
                str(raw["compressed_sha256"]),
                int(raw["row_count"]),
                rec,
                conflict_latest_by_shard.get(sid, {})
                if stream == "open_interest"
                else {},
            )
        )

    if missing_state_or_physical:
        blockers.append(
            f"missing_state_or_physical_components:{len(missing_state_or_physical)}"
        )

    scan_results = []
    scan_failures = []
    started = time.time()

    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {
            ex.submit(scan_ledger_task, task): (task[0], task[1])
            for task in tasks
        }
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            sid, stream = futs[fut]
            try:
                r = fut.result()
                scan_results.append(r)
            except Exception as exc:
                scan_failures.append({
                    "shard_id": sid,
                    "stream": stream,
                    "error": f"{type(exc).__name__}: {exc}",
                })

            if done <= 10 or done % 100 == 0:
                elapsed = max(time.time() - started, 0.001)
                print(
                    f"[FINAL PARITY {done:>5}/{len(tasks)}] "
                    f"rate={done/elapsed*3600:,.0f} ledgers/h "
                    f"failures={len(scan_failures)}",
                    flush=True,
                )

    if scan_failures:
        blockers.append(f"physical_scan_failures:{len(scan_failures)}")

    physical_totals = collections.Counter()
    physical_errors = []
    date_counts = collections.Counter()
    conflict_latest_matched = 0
    conflict_latest_mismatches = 0
    conflict_keys_missing = 0

    for r in scan_results:
        if r["input_lineage_errors"]:
            for e in r["input_lineage_errors"]:
                physical_errors.append({
                    "shard_id": r["shard_id"],
                    "stream": r["stream"],
                    "category": "input_lineage",
                    "error": e,
                })

        for category, o in r["outputs"].items():
            physical_totals[f"{category}_rows"] += int(o["row_count"])
            physical_totals[f"{category}_duplicate_keys"] += int(o["duplicate_keys"])
            physical_totals[f"{category}_malformed_rows"] += int(o["malformed_rows"])
            physical_totals[f"{category}_wrong_partition_rows"] += int(o["wrong_partition_rows"])
            physical_totals[
                f"{category}_observation_timestamp_date_mismatches"
            ] += int(o["observation_timestamp_date_mismatches"])
            physical_totals[
                f"{category}_eligibility_violations"
            ] += int(o["eligibility_violations"])

            for d, n in o["date_counts"].items():
                date_counts[(r["stream"], r["shard_id"].rsplit("_", 1)[0], d)] += int(n)

            conflict_latest_matched += int(o["conflict_latest_rows_matched"])
            conflict_latest_mismatches += int(o["conflict_latest_timestamp_mismatches"])
            conflict_keys_missing += int(o["conflict_keys_missing"])

            for e in o["errors"]:
                physical_errors.append({
                    "shard_id": r["shard_id"],
                    "stream": r["stream"],
                    "category": category,
                    "error": e,
                })

    if physical_errors:
        blockers.append(f"physical_output_integrity_errors:{len(physical_errors)}")

    physical_expected = {
        "normalized_rows": EXPECTED_RETAINED,
        "expired_rows": EXPECTED_EXPIRED,
        "malformed_rows": 0,
        "normalized_duplicate_keys": 0,
        "normalized_malformed_rows": 0,
        "normalized_wrong_partition_rows": 0,
        "normalized_observation_timestamp_date_mismatches": 0,
        "normalized_eligibility_violations": 0,
        "expired_malformed_rows": 0,
        "expired_wrong_partition_rows": 0,
        "expired_observation_timestamp_date_mismatches": 0,
        "expired_eligibility_violations": 0,
        "malformed_malformed_rows": 0,
    }
    for k, expected in physical_expected.items():
        observed = int(physical_totals.get(k, 0))
        if observed != expected:
            blockers.append(
                f"physical_{k}:{observed}!={expected}"
            )

    if conflict_latest_matched != EXPECTED_CONFLICT_KEYS:
        blockers.append(
            f"resolved_latest_timestamp_rows_physically_matched:"
            f"{conflict_latest_matched}!={EXPECTED_CONFLICT_KEYS}"
        )
    if conflict_latest_mismatches:
        blockers.append(
            f"resolved_latest_timestamp_mismatches:{conflict_latest_mismatches}"
        )
    if conflict_keys_missing:
        blockers.append(
            f"resolved_conflict_keys_missing_from_active_normalized:{conflict_keys_missing}"
        )

    # 6. Explicit provider_no_data states must have zero normalized active rows.
    provider_nodata_with_rows = []
    complete_state_counts_checked = 0

    for (stream, symbol, date_), (status, raw_row_count) in coverage_matrix.items():
        normalized_count = int(date_counts.get((stream, symbol, date_), 0))
        if status == "provider_no_data":
            if normalized_count != 0:
                provider_nodata_with_rows.append({
                    "stream": stream,
                    "symbol": symbol,
                    "quote_date": date_,
                    "normalized_row_count": normalized_count,
                })
        elif status == "complete":
            complete_state_counts_checked += 1
            # Active normalized rows can be lower than RAW because expired OI
            # rows and resolved timestamp duplicates are intentionally excluded.
            if normalized_count > int(raw_row_count):
                provider_nodata_with_rows.append({
                    "stream": stream,
                    "symbol": symbol,
                    "quote_date": date_,
                    "normalized_row_count": normalized_count,
                    "raw_row_count": raw_row_count,
                    "error": "normalized_count_exceeds_raw_complete_count",
                })

    if provider_nodata_with_rows:
        blockers.append(
            f"provider_state_to_normalized_row_violations:{len(provider_nodata_with_rows)}"
        )

    # 7. Global accounting composition from independently scanned physical rows.
    physical_global_accounted = (
        int(physical_totals["normalized_rows"])
        + int(physical_totals["expired_rows"])
        + EXPECTED_RESOLVED_TIMESTAMP_DUPLICATES
        + int(physical_totals["malformed_rows"])
    )
    physical_global_delta = EXPECTED_RAW_ROWS - physical_global_accounted

    if physical_global_delta != 0:
        blockers.append(
            f"physical_global_accounting_delta:{physical_global_delta}"
        )

    # Deduplicate blocker strings without losing order.
    blockers = list(dict.fromkeys(blockers))

    write_csv(out_dir / "physical_output_integrity_errors.csv", physical_errors)
    write_csv(out_dir / "physical_scan_failures.csv", scan_failures)
    write_csv(
        out_dir / "provider_state_to_normalized_row_violations.csv",
        provider_nodata_with_rows,
    )
    write_csv(
        out_dir / "missing_state_or_physical_components.csv",
        missing_state_or_physical,
    )

    decision = READY if not blockers else BLOCKED

    summary = {
        "artifact_type": "signalforge_thetadata_raw_to_normalized_parity_certification",
        "version": VERSION,
        "raw_authority_root": str(raw_root),
        "normalized_authority_root": str(norm_root),
        "raw_authority_mutation": "none",
        "normalized_ledger_mutation": "none",
        "expected_symbols": EXPECTED_SYMBOLS,
        "expected_sessions": EXPECTED_SESSIONS,
        "expected_symbol_date_units": EXPECTED_UNITS,
        "expected_stream_states": EXPECTED_STREAM_STATES,
        "expected_shards": EXPECTED_SHARDS,
        "expected_ledgers": EXPECTED_LEDGERS,
        "raw_rows": EXPECTED_RAW_ROWS,
        "retained_normalized_rows": int(physical_totals["normalized_rows"]),
        "expired_rows_excluded": int(physical_totals["expired_rows"]),
        "resolved_timestamp_duplicate_rows_excluded": EXPECTED_RESOLVED_TIMESTAMP_DUPLICATES,
        "malformed_rows": int(physical_totals["malformed_rows"]),
        "physical_global_accounted_rows": physical_global_accounted,
        "physical_global_accounting_delta": physical_global_delta,
        "normalized_duplicate_keys": int(physical_totals["normalized_duplicate_keys"]),
        "normalized_eligibility_violations": int(physical_totals["normalized_eligibility_violations"]),
        "expired_eligibility_violations": int(physical_totals["expired_eligibility_violations"]),
        "partition_violations": (
            int(physical_totals["normalized_wrong_partition_rows"])
            + int(physical_totals["expired_wrong_partition_rows"])
        ),
        "observation_timestamp_date_mismatches": (
            int(physical_totals["normalized_observation_timestamp_date_mismatches"])
            + int(physical_totals["expired_observation_timestamp_date_mismatches"])
        ),
        "conflict_provenance": conflict_summary,
        "resolved_latest_timestamp_rows_physically_matched": conflict_latest_matched,
        "resolved_latest_timestamp_mismatches": conflict_latest_mismatches,
        "resolved_conflict_keys_missing": conflict_keys_missing,
        "coverage_matrix": coverage_summary,
        "provider_state_to_normalized_row_violation_count": len(provider_nodata_with_rows),
        "complete_provider_states_checked": complete_state_counts_checked,
        "physical_output_integrity_error_count": len(physical_errors),
        "physical_scan_failure_count": len(scan_failures),
        "state_totals": state_totals,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "decision": decision,
        "next_gate": (
            "STATE_OPTION_HISTORY_AND_EXECUTION_RESEARCH"
            if not blockers
            else "REPAIR_ONLY_PARITY_CERTIFICATION_BLOCKERS"
        ),
        "elapsed_seconds": time.time() - started,
    }

    summary_path = (
        out_dir
        / "signalforge_thetadata_raw_to_normalized_parity_certification_v1577a_summary.json"
    )
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    readiness_lock_path = (
        norm_root / "manifests" / "option_dataset_ready_for_research_v1577a.json"
    )

    if not blockers:
        readiness_lock = {
            "artifact_type": "signalforge_option_dataset_research_readiness_lock",
            "version": VERSION,
            "decision": READY,
            "raw_authority_root": str(raw_root),
            "normalized_authority_root": str(norm_root),
            "certification_summary": str(summary_path),
            "research_universe_symbols": EXPECTED_SYMBOLS,
            "trading_sessions": EXPECTED_SESSIONS,
            "symbol_date_units": EXPECTED_UNITS,
            "stream_states": EXPECTED_STREAM_STATES,
            "normalized_ledgers": EXPECTED_LEDGERS,
            "raw_rows_accounted": EXPECTED_RAW_ROWS,
            "retained_normalized_rows": EXPECTED_RETAINED,
            "expired_rows_excluded": EXPECTED_EXPIRED,
            "resolved_timestamp_duplicate_rows_excluded": EXPECTED_RESOLVED_TIMESTAMP_DUPLICATES,
            "provider_no_data_states_preserved": EXPECTED_PROVIDER_NO_DATA,
            "normalized_duplicate_keys": 0,
            "malformed_rows": 0,
            "unresolved_conflicts": 0,
            "global_accounting_delta": 0,
            "provider_exceptions_policy": (
                "Explicit provider_no_data terminal states are preserved as "
                "provenance and must not be silently imputed."
            ),
            "open_interest_conflict_policy": (
                "For the 40,282 proven OI duplicate pairs whose economic "
                "payload is identical and only timestamp differs, retain the "
                "later provider timestamp and classify the earlier observation "
                "as a normalized duplicate exclusion."
            ),
            "raw_authority_mutation": "none",
            "normalization_authority_state": "certified_research_ready",
            "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        }

        temp = readiness_lock_path.with_suffix(".json.partial")
        temp.write_text(
            json.dumps(readiness_lock, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temp, readiness_lock_path)

    print("\n--- v1.5.77a FINAL compact ---")
    print(f"RAW rows authoritative:                    {EXPECTED_RAW_ROWS:,}")
    print(f"retained normalized rows:                 {physical_totals['normalized_rows']:,}")
    print(f"expired rows excluded:                    {physical_totals['expired_rows']:,}")
    print(f"timestamp-duplicate rows excluded:        {EXPECTED_RESOLVED_TIMESTAMP_DUPLICATES:,}")
    print(f"physical global accounting delta:         {physical_global_delta:,}")
    print(f"normalized duplicate keys:                {physical_totals['normalized_duplicate_keys']:,}")
    print(f"normalized eligibility violations:        {physical_totals['normalized_eligibility_violations']:,}")
    print(f"expired-ledger eligibility violations:    {physical_totals['expired_eligibility_violations']:,}")
    print(f"partition violations:                     {summary['partition_violations']:,}")
    print(f"observation/timestamp date mismatches:     {summary['observation_timestamp_date_mismatches']:,}")
    print(f"provider state matrix rows:               {coverage_summary['row_count']:,}")
    print(f"provider-no-data states preserved:        {coverage_summary['provider_no_data_count']:,}")
    print(f"provider-state row violations:            {len(provider_nodata_with_rows):,}")
    print(f"resolved OI latest timestamps matched:    {conflict_latest_matched:,}")
    print(f"resolved OI timestamp mismatches:          {conflict_latest_mismatches:,}")
    print(f"physical output integrity errors:         {len(physical_errors):,}")
    print(f"physical scan failures:                   {len(scan_failures):,}")
    print(f"blocker count:                            {len(blockers):,}")
    print(f"decision:                                 {decision}")
    print(f"summary:                                  {summary_path}")
    if not blockers:
        print(f"readiness lock:                           {readiness_lock_path}")
    print(f"next gate:                                {summary['next_gate']}")

    if blockers:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
