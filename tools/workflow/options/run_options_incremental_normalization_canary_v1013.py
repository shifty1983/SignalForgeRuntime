from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

VERSION = "1.0.13"

RAW_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/thetadata_option_observation_authority_v1571"
)
NORM_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)
COMMON_REL = Path(
    "tools/workflow/options/thetadata_normalization_v1576b_common.py"
)

STREAMS = {"at_time_quote", "greeks_eod", "open_interest"}

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def load_common(repo: Path):
    path = repo / COMMON_REL
    if not path.exists():
        raise RuntimeError(f"Missing frozen normalization common: {path}")
    options_dir = str(path.parent)
    if options_dir not in sys.path:
        sys.path.insert(0, options_dir)
    spec = importlib.util.spec_from_file_location("sf_norm_v1576b_common", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "process_ledger"):
        raise RuntimeError("Frozen common module has no process_ledger.")
    return mod

def iter_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from iter_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from iter_dicts(v)

def first_value(d, names):
    for name in names:
        if name in d and d[name] not in (None, ""):
            return d[name]
    return None

def resolve_path(repo: Path, raw_root: Path, value):
    if value is None:
        return None
    s = str(value).replace("\\", os.sep)
    p = Path(s)
    if p.is_absolute():
        return p
    # Receipts may store repository-relative or authority-relative paths.
    candidates = [
        repo / p,
        raw_root / p,
        raw_root.parent / p,
    ]
    for c in candidates:
        if c.exists():
            return c.resolve()
    return (repo / p).resolve()

def parse_quarter(v):
    if v is None:
        return None
    s = str(v).strip().upper()
    m = re.search(r"Q([1-4])", s)
    if m:
        return int(m.group(1))
    try:
        q = int(v)
        if 1 <= q <= 4:
            return q
    except Exception:
        pass
    return None

def parse_year(v):
    try:
        y = int(v)
        if 2000 <= y <= 2100:
            return y
    except Exception:
        pass
    if v is not None:
        m = re.search(r"(20\d{2})", str(v))
        if m:
            return int(m.group(1))
    return None

def descriptor_from_dict(repo, raw_root, d, receipt_path):
    stream = first_value(d, ["stream", "stream_name", "data_stream"])
    if stream not in STREAMS:
        return None

    symbol = first_value(d, ["symbol", "underlying", "root_symbol"])
    shard_id = first_value(d, ["shard_id", "shard", "partition_id", "ledger_id"])
    year = parse_year(first_value(d, ["year", "shard_year"]))
    quarter = parse_quarter(first_value(d, ["quarter", "q", "shard_quarter"]))

    raw_value = first_value(
        d,
        ["input_path", "raw_path", "source_path", "input_file", "raw_file",
         "source_file", "ledger_path"]
    )
    raw_path = resolve_path(repo, raw_root, raw_value)

    # If year/quarter not explicit, recover from shard/path.
    basis = " ".join(
        str(x) for x in (shard_id, raw_value, receipt_path) if x is not None
    )
    if year is None:
        year = parse_year(basis)
    if quarter is None:
        quarter = parse_quarter(basis)

    if not symbol or not shard_id or year is None or quarter is None or raw_path is None:
        return None

    if not raw_path.exists() or raw_path.suffix.lower() not in {".zst", ".ndjson"}:
        # Some receipts expose normalized output paths as ledger_path. Reject them.
        return None
    try:
        if raw_root.resolve() not in raw_path.resolve().parents:
            return None
    except Exception:
        return None

    return {
        "stream": stream,
        "symbol": str(symbol).upper(),
        "shard_id": str(shard_id),
        "year": year,
        "quarter": quarter,
        "raw_path": str(raw_path),
        "receipt_path": str(receipt_path),
    }

def load_receipt_descriptors(repo: Path, raw_root: Path, norm_root: Path):
    candidates = []
    json_paths = []

    # Receipts/manifests are metadata-sized. Do not inspect normalized payload files.
    for pattern in ("*.json", "*.jsonl"):
        json_paths.extend(norm_root.rglob(pattern))

    for path in sorted(set(json_paths)):
        # Safety: skip unexpectedly huge metadata files.
        try:
            if path.stat().st_size > 100 * 1024 * 1024:
                continue
        except OSError:
            continue

        try:
            if path.suffix.lower() == ".json":
                obj = json.loads(path.read_text(encoding="utf-8-sig"))
                objs = [obj]
            else:
                objs = []
                with path.open("r", encoding="utf-8-sig", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            objs.append(json.loads(line))
                        except Exception:
                            continue
        except Exception:
            continue

        for obj in objs:
            for d in iter_dicts(obj):
                desc = descriptor_from_dict(repo, raw_root, d, path)
                if desc:
                    candidates.append(desc)

    # De-duplicate by exact ledger role.
    unique = {}
    for d in candidates:
        key = (
            d["stream"], d["symbol"], d["year"], d["quarter"], d["shard_id"],
            d["raw_path"]
        )
        unique[key] = d
    return list(unique.values()), len(set(json_paths))

def find_data_outputs(root: Path):
    out = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        low = p.name.lower()
        if low.endswith(".zst") or low.endswith(".ndjson"):
            out.append(p)
    return sorted(out)

def compare_staging(stage: Path, norm_root: Path):
    stage_files = find_data_outputs(stage)
    comparisons = []
    for p in stage_files:
        rel = p.relative_to(stage)
        target = norm_root / rel
        if target.exists():
            actual = sha256(p)
            expected = sha256(target)
            comparisons.append({
                "stage": str(p),
                "target": str(target),
                "relative_path": str(rel),
                "stage_sha256": actual,
                "target_sha256": expected,
                "match": actual == expected,
            })
        else:
            # Fallback by basename for a deterministic diagnostic only.
            same = list(norm_root.rglob(p.name))
            if len(same) == 1:
                target = same[0]
                actual = sha256(p)
                expected = sha256(target)
                comparisons.append({
                    "stage": str(p),
                    "target": str(target),
                    "relative_path": None,
                    "stage_sha256": actual,
                    "target_sha256": expected,
                    "match": actual == expected,
                    "matched_by": "unique_basename",
                })
            else:
                comparisons.append({
                    "stage": str(p),
                    "target": None,
                    "relative_path": str(rel),
                    "match": False,
                    "reason": f"target_not_resolved;basename_matches={len(same)}",
                })
    return comparisons

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--canary-symbol", default="SPY")
    ap.add_argument("--canary-year", type=int, default=2026)
    ap.add_argument("--canary-quarter", type=int, default=2)
    ap.add_argument("--canary-stream", default="at_time_quote")
    ap.add_argument("--target-year", type=int, default=2026)
    ap.add_argument("--target-quarter", type=int, default=3)
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    raw_root = repo / RAW_REL
    norm_root = repo / NORM_REL

    print("\n--- Options incremental normalization canary v1.0.13 ---")
    print(f"repository root:       {repo}")
    print(f"RAW authority:         {raw_root}")
    print(f"normalized authority:  {norm_root}")
    print("authority mutation:    NONE")
    print("canary method:         frozen process_ledger -> isolated current-run staging")

    blockers = []
    if not raw_root.exists():
        blockers.append(f"missing_raw_authority:{raw_root}")
    if not norm_root.exists():
        blockers.append(f"missing_normalized_authority:{norm_root}")

    descriptors = []
    metadata_file_count = 0
    if not blockers:
        descriptors, metadata_file_count = load_receipt_descriptors(
            repo, raw_root, norm_root
        )

    by_stream = Counter(d["stream"] for d in descriptors)
    target = [
        d for d in descriptors
        if d["year"] == args.target_year and d["quarter"] == args.target_quarter
    ]
    target_roles = {
        (d["stream"], d["symbol"], d["year"], d["quarter"])
        for d in target
    }
    target_streams = Counter(d["stream"] for d in target_roles)
    target_symbols = {d["symbol"] for d in target}

    canaries = [
        d for d in descriptors
        if d["symbol"] == args.canary_symbol.upper()
        and d["year"] == args.canary_year
        and d["quarter"] == args.canary_quarter
        and d["stream"] == args.canary_stream
    ]

    if len(canaries) != 1:
        blockers.append(
            f"canary_descriptor_count:{len(canaries)}:"
            f"{args.canary_symbol}:{args.canary_year}Q{args.canary_quarter}:"
            f"{args.canary_stream}"
        )

    expected_target_roles = 193 * 3
    if len(target_roles) != expected_target_roles:
        blockers.append(
            f"target_role_count:{len(target_roles)}:expected={expected_target_roles}"
        )
    for stream in STREAMS:
        if target_streams[stream] != 193:
            blockers.append(
                f"target_stream_role_count:{stream}:{target_streams[stream]}:expected=193"
            )
    if len(target_symbols) != 193:
        blockers.append(
            f"target_symbol_count:{len(target_symbols)}:expected=193"
        )

    stage_root = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_canary_v1013/staging"
    )
    if stage_root.exists():
        shutil.rmtree(stage_root)
    stage_root.mkdir(parents=True, exist_ok=True)

    canary_result = None
    comparisons = []
    elapsed = None

    if not blockers:
        common = load_common(repo)
        c = canaries[0]
        raw_path = Path(c["raw_path"])
        input_sha = sha256(raw_path)

        print("\n--- historical parity canary ---")
        print(f"symbol:               {c['symbol']}")
        print(f"stream:               {c['stream']}")
        print(f"shard:                {c['shard_id']}")
        print(f"period:               {c['year']}Q{c['quarter']}")
        print(f"raw path:             {raw_path}")
        print(f"raw sha256:           {input_sha}")
        print(f"staging root:         {stage_root}")

        started = time.perf_counter()
        canary_result = common.process_ledger(
            raw_path,
            c["stream"],
            c["shard_id"],
            c["symbol"],
            c["year"],
            c["quarter"],
            stage_root,
            input_sha,
        )
        elapsed = time.perf_counter() - started

        comparisons = compare_staging(stage_root, norm_root)
        if not comparisons:
            blockers.append("canary_produced_no_normalized_data_files")
        elif any(not x.get("match") for x in comparisons):
            blockers.append("canary_normalized_output_sha_mismatch")

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_canary_v1013"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_options_incremental_normalization_canary_v1013_summary.json"
    detail_path = out_dir / "signalforge_options_incremental_normalization_canary_v1013_detail.json"

    detail = {
        "artifact_type": "signalforge_options_incremental_normalization_canary_detail",
        "version": VERSION,
        "metadata_file_count": metadata_file_count,
        "descriptor_count": len(descriptors),
        "descriptor_stream_counts": dict(by_stream),
        "target_role_count": len(target_roles),
        "target_stream_role_counts": dict(target_streams),
        "target_symbol_count": len(target_symbols),
        "canary_descriptor": canaries[0] if len(canaries) == 1 else canaries,
        "canary_process_result": canary_result,
        "canary_elapsed_seconds": elapsed,
        "comparisons": comparisons,
    }
    detail_path.write_text(json.dumps(detail, indent=2, sort_keys=True, default=str), encoding="utf-8")

    ready = not blockers
    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_canary",
        "version": VERSION,
        "is_ready": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "authority_mutation": "NONE",
        "historical_canary": {
            "symbol": args.canary_symbol.upper(),
            "year": args.canary_year,
            "quarter": args.canary_quarter,
            "stream": args.canary_stream,
            "output_file_count": len(comparisons),
            "all_output_sha256_match": bool(comparisons) and all(
                x.get("match") for x in comparisons
            ),
            "elapsed_seconds": elapsed,
        },
        "incremental_target": {
            "year": args.target_year,
            "quarter": args.target_quarter,
            "role_count": len(target_roles),
            "symbol_count": len(target_symbols),
            "stream_role_counts": dict(target_streams),
        },
        "decision": (
            "INCREMENTAL_NORMALIZATION_CANARY_READY_FOR_APPLY"
            if ready else
            "INCREMENTAL_NORMALIZATION_CANARY_BLOCKED"
        ),
        "next_gate": (
            "BUILD_AND_RUN_BOUNDED_2026Q3_INCREMENTAL_APPLY"
            if ready else
            "REPAIR_ONLY_REPORTED_CANARY_BLOCKER"
        ),
        "detail": str(detail_path),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- canary compact ---")
    print(f"metadata files read:      {metadata_file_count:,}")
    print(f"ledger descriptors:       {len(descriptors):,}")
    print(f"target 2026Q3 roles:      {len(target_roles):,} / {expected_target_roles:,}")
    print(f"target symbols:           {len(target_symbols):,} / 193")
    for stream in sorted(STREAMS):
        print(f"target {stream:15}: {target_streams[stream]:,} / 193")
    print(f"canary output files:      {len(comparisons)}")
    print(
        "canary SHA matches:       "
        f"{sum(1 for x in comparisons if x.get('match'))} / {len(comparisons)}"
    )
    if elapsed is not None:
        print(f"canary wall seconds:      {elapsed:.3f}")
    print(f"blocker count:            {len(blockers)}")
    print("authority mutation:       NONE")
    print(f"decision:                 {summary['decision']}")
    print(f"summary:                  {summary_path}")
    print(f"detail:                   {detail_path}")
    print(f"next gate:                {summary['next_gate']}")

    if blockers:
        print("\n--- blockers ---")
        for b in blockers:
            print(f"- {b}")

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
