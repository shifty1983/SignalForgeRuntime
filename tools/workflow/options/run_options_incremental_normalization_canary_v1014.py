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
from pathlib import Path

VERSION = "1.0.14"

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

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def load_common(repo: Path):
    p = repo / COMMON_REL
    sys.path.insert(0, str(p.parent))
    spec = importlib.util.spec_from_file_location("sf_norm_v1576b_common", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def looks_like_target(path: Path, symbol: str, year: int, quarter: int, stream: str) -> bool:
    s = str(path).lower().replace("\\", "/")
    symbol_ok = re.search(rf"(^|[/_.-]){re.escape(symbol.lower())}([/_.-]|$)", s) is not None
    year_ok = str(year) in s
    q_ok = any(x in s for x in (f"q{quarter}", f"quarter{quarter}", f"{year}q{quarter}"))
    stream_ok = stream.lower() in s
    return symbol_ok and year_ok and q_ok and stream_ok

def bounded_payload_candidates(root: Path, symbol: str, year: int, quarter: int, stream: str):
    hits = []
    print("finding bounded ledger paths...", flush=True)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in {".previous", ".next", "__pycache__"}]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() not in {".zst", ".ndjson"}:
                continue
            if looks_like_target(p, symbol, year, quarter, stream):
                hits.append(p)
    return hits

def bounded_metadata_files(norm_root: Path):
    roots = []
    for name in ("receipts", "manifests", "metadata", "ledgers"):
        roots.extend([p for p in norm_root.rglob(name) if p.is_dir()])
    # De-duplicate and only include small JSON metadata files.
    files = []
    seen = set()
    for root in roots:
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in {".json", ".jsonl"}:
                continue
            try:
                if p.stat().st_size > 10 * 1024 * 1024:
                    continue
            except OSError:
                continue
            key = str(p.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            files.append(p)
    return files

def iter_json_objects(path: Path):
    try:
        if path.suffix.lower() == ".json":
            yield json.loads(path.read_text(encoding="utf-8-sig"))
        else:
            with path.open("r", encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            yield json.loads(line)
                        except Exception:
                            pass
    except Exception:
        return

def walk_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_dicts(v)

def metadata_descriptor(repo: Path, raw_root: Path, files, symbol, year, quarter, stream):
    symbol = symbol.upper()
    for i, p in enumerate(files, 1):
        if i % 250 == 0:
            print(f"metadata receipts checked: {i}/{len(files)}", flush=True)
        for obj in iter_json_objects(p):
            for d in walk_dicts(obj):
                sval = str(d.get("symbol") or d.get("underlying") or "").upper()
                st = str(d.get("stream") or d.get("stream_name") or "")
                if sval != symbol or st != stream:
                    continue
                blob = json.dumps(d, default=str).lower()
                if str(year) not in blob or f"q{quarter}" not in blob:
                    continue
                shard_id = d.get("shard_id") or d.get("shard") or d.get("partition_id") or d.get("ledger_id")
                raw_value = (
                    d.get("input_path") or d.get("raw_path") or d.get("source_path") or
                    d.get("input_file") or d.get("raw_file") or d.get("source_file")
                )
                if not shard_id or not raw_value:
                    continue
                rp = Path(str(raw_value).replace("\\", os.sep))
                choices = [rp] if rp.is_absolute() else [repo / rp, raw_root / rp]
                raw_path = next((x.resolve() for x in choices if x.exists()), None)
                if raw_path is None:
                    continue
                return {
                    "symbol": symbol,
                    "stream": stream,
                    "year": year,
                    "quarter": quarter,
                    "shard_id": str(shard_id),
                    "raw_path": raw_path,
                    "metadata_path": p,
                }
    return None

def infer_descriptor_from_raw_path(path: Path, symbol, year, quarter, stream):
    # shard_id is usually represented in the filename/stem; preserve the full stem
    # rather than guessing a synthetic identifier.
    return {
        "symbol": symbol.upper(),
        "stream": stream,
        "year": year,
        "quarter": quarter,
        "shard_id": path.stem.replace(".ndjson", ""),
        "raw_path": path,
        "metadata_path": None,
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--symbol", default="SPY")
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--quarter", type=int, default=2)
    ap.add_argument("--stream", default="at_time_quote")
    args = ap.parse_args()

    repo = Path(args.repository_root).resolve()
    raw_root = repo / RAW_REL
    norm_root = repo / NORM_REL

    print("\n--- Options incremental normalization canary v1.0.14 ---", flush=True)
    print(f"repository root:       {repo}", flush=True)
    print(f"RAW authority:         {raw_root}", flush=True)
    print(f"normalized authority:  {norm_root}", flush=True)
    print("authority mutation:    NONE", flush=True)
    print("repair:                no full normalized metadata scan", flush=True)

    blockers = []
    if not raw_root.exists():
        blockers.append(f"missing_raw_authority:{raw_root}")
    if not norm_root.exists():
        blockers.append(f"missing_normalized_authority:{norm_root}")

    desc = None
    meta_files = []
    raw_hits = []

    if not blockers:
        meta_files = bounded_metadata_files(norm_root)
        print(f"bounded metadata files: {len(meta_files):,}", flush=True)
        desc = metadata_descriptor(
            repo, raw_root, meta_files,
            args.symbol, args.year, args.quarter, args.stream
        )

        if desc is None:
            raw_hits = bounded_payload_candidates(
                raw_root, args.symbol, args.year, args.quarter, args.stream
            )
            print(f"bounded raw matches:    {len(raw_hits)}", flush=True)
            if len(raw_hits) == 1:
                desc = infer_descriptor_from_raw_path(
                    raw_hits[0], args.symbol, args.year, args.quarter, args.stream
                )
            elif len(raw_hits) == 0:
                blockers.append("historical_canary_raw_ledger_not_found")
            else:
                blockers.append(f"historical_canary_raw_ledger_ambiguous:{len(raw_hits)}")

    stage_root = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_canary_v1014/staging"
    )
    if stage_root.exists():
        shutil.rmtree(stage_root)
    stage_root.mkdir(parents=True, exist_ok=True)

    comparisons = []
    elapsed = None
    process_result = None

    if not blockers and desc:
        print("\n--- selected historical canary ---", flush=True)
        print(f"symbol:       {desc['symbol']}", flush=True)
        print(f"stream:       {desc['stream']}", flush=True)
        print(f"period:       {desc['year']}Q{desc['quarter']}", flush=True)
        print(f"shard_id:     {desc['shard_id']}", flush=True)
        print(f"raw path:     {desc['raw_path']}", flush=True)
        if desc["metadata_path"]:
            print(f"metadata:     {desc['metadata_path']}", flush=True)

        common = load_common(repo)
        input_sha = sha256(desc["raw_path"])
        print("running frozen process_ledger into isolated staging...", flush=True)
        t0 = time.perf_counter()
        process_result = common.process_ledger(
            desc["raw_path"],
            desc["stream"],
            desc["shard_id"],
            desc["symbol"],
            desc["year"],
            desc["quarter"],
            stage_root,
            input_sha,
        )
        elapsed = time.perf_counter() - t0
        print(f"process_ledger complete in {elapsed:.2f}s", flush=True)

        staged = [
            p for p in stage_root.rglob("*")
            if p.is_file() and p.suffix.lower() in {".zst", ".ndjson"}
        ]
        print(f"staged payload files: {len(staged)}", flush=True)
        for p in staged:
            same = list(norm_root.rglob(p.name))
            if len(same) != 1:
                comparisons.append({
                    "staged": str(p),
                    "match": False,
                    "reason": f"certified_basename_matches={len(same)}",
                })
                continue
            tgt = same[0]
            ssha = sha256(p)
            tsha = sha256(tgt)
            comparisons.append({
                "staged": str(p),
                "certified": str(tgt),
                "staged_sha256": ssha,
                "certified_sha256": tsha,
                "match": ssha == tsha,
            })

        if not comparisons:
            blockers.append("process_ledger_produced_no_payload")
        if comparisons and any(not x["match"] for x in comparisons):
            blockers.append("historical_canary_sha_mismatch")

    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_canary_v1014"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out_dir / "signalforge_options_incremental_normalization_canary_v1014_summary.json"
    detail_path = out_dir / "signalforge_options_incremental_normalization_canary_v1014_detail.json"

    detail = {
        "artifact_type": "signalforge_options_incremental_normalization_canary_detail",
        "version": VERSION,
        "bounded_metadata_file_count": len(meta_files),
        "bounded_raw_hits": [str(x) for x in raw_hits],
        "descriptor": {
            **({k: str(v) if isinstance(v, Path) else v for k, v in desc.items()} if desc else {})
        },
        "process_result": process_result,
        "elapsed_seconds": elapsed,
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
        "comparison_count": len(comparisons),
        "all_sha_match": bool(comparisons) and all(x["match"] for x in comparisons),
        "elapsed_seconds": elapsed,
        "decision": (
            "INCREMENTAL_NORMALIZATION_CANARY_READY_FOR_APPLY"
            if ready else
            "INCREMENTAL_NORMALIZATION_CANARY_BLOCKED"
        ),
        "next_gate": (
            "BUILD_BOUNDED_2026Q3_INCREMENTAL_APPLY"
            if ready else
            "REPAIR_ONLY_REPORTED_CANARY_BLOCKER"
        ),
        "detail": str(detail_path),
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")

    print("\n--- canary compact ---", flush=True)
    print(f"bounded metadata files:  {len(meta_files):,}", flush=True)
    print(f"comparison count:        {len(comparisons)}", flush=True)
    print(
        f"SHA matches:             {sum(1 for x in comparisons if x['match'])} / {len(comparisons)}",
        flush=True
    )
    if elapsed is not None:
        print(f"process wall seconds:    {elapsed:.2f}", flush=True)
    print(f"blocker count:           {len(blockers)}", flush=True)
    print("authority mutation:      NONE", flush=True)
    print(f"decision:                {summary['decision']}", flush=True)
    print(f"summary:                 {summary_path}", flush=True)
    print(f"detail:                  {detail_path}", flush=True)
    print(f"next gate:               {summary['next_gate']}", flush=True)

    if blockers:
        print("\n--- blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
