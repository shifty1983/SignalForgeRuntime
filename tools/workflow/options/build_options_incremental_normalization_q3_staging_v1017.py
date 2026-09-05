from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

VERSION = "1.0.17"

RAW_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/thetadata_option_observation_authority_v1571"
)
COMMON_REL = Path(
    "tools/workflow/options/thetadata_normalization_v1576b_common.py"
)
READY_LOCK_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576/manifests/"
    "option_dataset_ready_for_research_v1577a.json"
)

STREAMS = ("at_time_quote", "greeks_eod", "open_interest")
EXPECTED_SYMBOLS = 193
EXPECTED_LEDGERS = EXPECTED_SYMBOLS * len(STREAMS)
HARD_FREE_GIB = 70.0
RESERVE_GIB = 5.0

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)

def load_symbols_from_ready_lock(repo: Path):
    p = repo / READY_LOCK_REL
    if not p.exists():
        raise RuntimeError(f"Historical readiness lock missing: {p}")
    obj = json.loads(p.read_text(encoding="utf-8-sig"))

    found = []
    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                kl = str(k).lower()
                if kl in {"symbols", "symbol_universe", "option_symbols", "universe"} and isinstance(v, list):
                    vals = [str(s).upper() for s in v if isinstance(s, (str, int))]
                    if vals:
                        found.append(vals)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(obj)

    candidates = [x for x in found if len(set(x)) == EXPECTED_SYMBOLS]
    if not candidates:
        return None
    symbols = sorted(set(candidates[0]))
    if len(symbols) != EXPECTED_SYMBOLS:
        return None
    return symbols

def discover_q3_raw(raw_root: Path, year: int, quarter: int):
    rows = []
    for stream in STREAMS:
        stream_root = raw_root / "raw" / stream
        if not stream_root.exists():
            continue
        for symbol_dir in stream_root.glob("symbol=*"):
            if not symbol_dir.is_dir():
                continue
            symbol = symbol_dir.name.split("=", 1)[1].upper()
            path = symbol_dir / f"year={year}" / f"q={quarter}.ndjson.zst"
            if path.exists():
                rows.append({
                    "stream": stream,
                    "symbol": symbol,
                    "year": year,
                    "quarter": quarter,
                    "shard_id": f"{symbol}_{year}Q{quarter}",
                    "raw_path": str(path.resolve()),
                })
    return rows

def _load_common(common_path: str):
    path = Path(common_path)
    options_dir = str(path.parent)
    if options_dir not in sys.path:
        sys.path.insert(0, options_dir)
    spec = importlib.util.spec_from_file_location(
        f"sf_norm_v1576b_common_{os.getpid()}", path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot import frozen normalizer: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def worker(task):
    common = _load_common(task["common_path"])
    raw = Path(task["raw_path"])
    input_sha = sha256(raw)
    started = time.perf_counter()
    result = common.process_ledger(
        raw,
        task["stream"],
        task["shard_id"],
        task["symbol"],
        task["year"],
        task["quarter"],
        Path(task["output_root"]),
        input_sha,
    )
    elapsed = time.perf_counter() - started
    return {
        "stream": task["stream"],
        "symbol": task["symbol"],
        "year": task["year"],
        "quarter": task["quarter"],
        "shard_id": task["shard_id"],
        "raw_path": task["raw_path"],
        "raw_sha256": input_sha,
        "elapsed_seconds": elapsed,
        "result": result,
    }

def extract_counts(obj):
    counts = Counter()
    if not isinstance(obj, dict):
        return counts
    for k, v in obj.items():
        kl = str(k).lower()
        if isinstance(v, bool):
            continue
        if isinstance(v, int):
            if any(tok in kl for tok in (
                "row", "count", "malformed", "expired", "conflict",
                "duplicate", "retained", "excluded"
            )):
                counts[k] += v
    return counts

def count_zst_rows(path: Path) -> int:
    try:
        import zstandard as zstd
    except Exception as exc:
        raise RuntimeError("zstandard is required in the SignalForge venv") from exc

    count = 0
    with path.open("rb") as fh:
        with zstd.ZstdDecompressor().stream_reader(fh) as reader:
            buf = b""
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                buf += chunk
                count += buf.count(b"\n")
                # retain only trailing partial line to cap memory
                pos = buf.rfind(b"\n")
                if pos >= 0:
                    buf = buf[pos + 1:]
            if buf:
                count += 1
    return count

def category_inventory(stage_root: Path, year: int, quarter: int):
    categories = ("normalized", "malformed", "excluded_expired", "conflicts")
    out = {}
    for category in categories:
        cat = {
            "file_count": 0,
            "bytes": 0,
            "nonempty_file_count": 0,
            "rows": 0,
            "stream_file_counts": {},
            "stream_rows": {},
        }
        for stream in STREAMS:
            files = sorted(
                (stage_root / category / stream).glob(
                    f"symbol=*/year={year}/q={quarter}.ndjson.zst"
                )
            )
            rows = 0
            nonempty = 0
            total_bytes = 0
            for p in files:
                total_bytes += p.stat().st_size
                n = count_zst_rows(p)
                rows += n
                if n:
                    nonempty += 1
            cat["file_count"] += len(files)
            cat["bytes"] += total_bytes
            cat["nonempty_file_count"] += nonempty
            cat["rows"] += rows
            cat["stream_file_counts"][stream] = len(files)
            cat["stream_rows"][stream] = rows
        out[category] = cat
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repository-root", required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--year", type=int, default=2026)
    ap.add_argument("--quarter", type=int, default=3)
    a = ap.parse_args()

    repo = Path(a.repository_root).resolve()
    raw_root = repo / RAW_REL
    common_path = repo / COMMON_REL
    out_dir = (
        repo / "artifacts/current_run/00_sources/options/"
        "incremental_normalization_q3_v1017"
    )
    stage_root = out_dir / "staging_authority"

    print("\n--- Options bounded 2026Q3 normalization staging v1.0.17 ---", flush=True)
    print(f"repository root:       {repo}", flush=True)
    print(f"RAW authority:         {raw_root}", flush=True)
    print(f"frozen engine:         {common_path}", flush=True)
    print(f"candidate staging:     {stage_root}", flush=True)
    print(f"workers:               {a.workers}", flush=True)
    print("authority mutation:    NONE", flush=True)
    print("candidate reuse:       YES - this is the promotion candidate", flush=True)

    blockers = []
    if not raw_root.exists():
        blockers.append(f"missing_raw_authority:{raw_root}")
    if not common_path.exists():
        blockers.append(f"missing_frozen_normalizer:{common_path}")

    free0 = free_gib(repo)
    print(f"disk free:             {free0:.2f} GiB", flush=True)
    print(f"hard free floor:       {HARD_FREE_GIB:.2f} GiB", flush=True)
    if free0 - RESERVE_GIB < HARD_FREE_GIB:
        blockers.append(
            f"insufficient_disk:free={free0:.2f}:reserve={RESERVE_GIB}:floor={HARD_FREE_GIB}"
        )

    symbols = None
    try:
        symbols = load_symbols_from_ready_lock(repo)
    except Exception as exc:
        blockers.append(f"readiness_lock_error:{type(exc).__name__}:{exc}")

    rows = discover_q3_raw(raw_root, a.year, a.quarter) if not blockers else []
    roles = {(r["stream"], r["symbol"]) for r in rows}
    found_symbols = sorted({r["symbol"] for r in rows})
    by_stream = Counter(r["stream"] for r in rows)

    if len(rows) != EXPECTED_LEDGERS:
        blockers.append(f"raw_q3_ledger_count:{len(rows)}:expected={EXPECTED_LEDGERS}")
    for stream in STREAMS:
        if by_stream[stream] != EXPECTED_SYMBOLS:
            blockers.append(
                f"raw_q3_stream_count:{stream}:{by_stream[stream]}:expected={EXPECTED_SYMBOLS}"
            )
    if len(found_symbols) != EXPECTED_SYMBOLS:
        blockers.append(
            f"raw_q3_symbol_count:{len(found_symbols)}:expected={EXPECTED_SYMBOLS}"
        )
    if symbols is not None and found_symbols != symbols:
        missing = sorted(set(symbols) - set(found_symbols))
        extra = sorted(set(found_symbols) - set(symbols))
        blockers.append(
            f"raw_q3_universe_mismatch:missing={missing[:20]}:extra={extra[:20]}"
        )

    print("\n--- bounded RAW Q3 inventory ---", flush=True)
    print(f"ledgers:               {len(rows)} / {EXPECTED_LEDGERS}", flush=True)
    print(f"symbols:               {len(found_symbols)} / {EXPECTED_SYMBOLS}", flush=True)
    for stream in STREAMS:
        print(f"{stream:20} {by_stream[stream]} / {EXPECTED_SYMBOLS}", flush=True)

    if blockers:
        print("\n--- preflight blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)

    if stage_root.exists():
        print("\nremoving prior v1.0.17 staging candidate...", flush=True)
        shutil.rmtree(stage_root)
    stage_root.mkdir(parents=True, exist_ok=True)

    results = []
    failures = []
    total_started = time.perf_counter()

    if not blockers:
        tasks = []
        for r in rows:
            tasks.append({
                **r,
                "common_path": str(common_path),
                "output_root": str(stage_root),
            })

        print("\n--- build actual 2026Q3 normalized candidate ---", flush=True)
        completed = 0
        with cf.ProcessPoolExecutor(max_workers=max(1, a.workers)) as ex:
            futs = {ex.submit(worker, t): t for t in tasks}
            for fut in cf.as_completed(futs):
                t = futs[fut]
                try:
                    result = fut.result()
                    results.append(result)
                except Exception as exc:
                    failures.append({
                        "stream": t["stream"],
                        "symbol": t["symbol"],
                        "shard_id": t["shard_id"],
                        "error": f"{type(exc).__name__}: {exc}",
                    })
                completed += 1
                if completed % 25 == 0 or completed == len(tasks):
                    print(
                        f"normalized ledgers: {completed}/{len(tasks)} "
                        f"failures: {len(failures)}",
                        flush=True,
                    )

    wall = time.perf_counter() - total_started

    if failures:
        blockers.append(f"normalization_worker_failures:{len(failures)}")
    if len(results) != EXPECTED_LEDGERS and not any(
        b.startswith("raw_q3_") for b in blockers
    ):
        blockers.append(
            f"completed_normalized_ledgers:{len(results)}:expected={EXPECTED_LEDGERS}"
        )

    inventory = {}
    if len(results) == EXPECTED_LEDGERS and not failures:
        print("\n--- inventory staged candidate ---", flush=True)
        inventory = category_inventory(stage_root, a.year, a.quarter)

        for category, inv in inventory.items():
            print(
                f"{category:18} files={inv['file_count']:,} "
                f"nonempty={inv['nonempty_file_count']:,} "
                f"rows={inv['rows']:,} "
                f"bytes={inv['bytes']:,}",
                flush=True,
            )

        for category in ("normalized", "malformed", "excluded_expired", "conflicts"):
            if inventory[category]["file_count"] != EXPECTED_LEDGERS:
                blockers.append(
                    f"staged_file_count:{category}:"
                    f"{inventory[category]['file_count']}:expected={EXPECTED_LEDGERS}"
                )

        # Do not promote unresolved conflict rows. Historical v1.5.76c/v1.5.76d
        # stages remain authoritative for those cases.
        conflict_rows = inventory["conflicts"]["rows"]
        if conflict_rows:
            blockers.append(f"staged_conflict_rows_require_frozen_resolution:{conflict_rows}")

        malformed_rows = inventory["malformed"]["rows"]
        if malformed_rows:
            blockers.append(f"staged_malformed_rows:{malformed_rows}")

    aggregate_counts = Counter()
    for r in results:
        aggregate_counts.update(extract_counts(r.get("result")))

    free1 = free_gib(repo)
    if free1 < HARD_FREE_GIB:
        blockers.append(
            f"post_build_disk_below_floor:free={free1:.2f}:floor={HARD_FREE_GIB}"
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    detail_path = out_dir / "signalforge_options_incremental_normalization_q3_v1017_detail.json"
    summary_path = out_dir / "signalforge_options_incremental_normalization_q3_v1017_summary.json"

    detail = {
        "artifact_type": "signalforge_options_incremental_normalization_q3_staging_detail",
        "version": VERSION,
        "raw_inventory": rows,
        "results": results,
        "failures": failures,
        "aggregate_process_result_counts": dict(aggregate_counts),
        "category_inventory": inventory,
    }
    detail_path.write_text(
        json.dumps(detail, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    ready = not blockers
    decision = (
        "BOUNDED_2026Q3_NORMALIZED_CANDIDATE_READY_FOR_PROMOTION"
        if ready else
        "BOUNDED_2026Q3_NORMALIZED_CANDIDATE_BLOCKED"
    )
    if ready:
        next_gate = "PROMOTE_STAGED_2026Q3_NORMALIZED_CANDIDATE"
    elif inventory.get("conflicts", {}).get("rows", 0):
        next_gate = "APPLY_ONLY_FROZEN_V1576C_V1576D_TO_STAGED_CONFLICTS"
    else:
        next_gate = "REPAIR_ONLY_REPORTED_Q3_STAGING_BLOCKER"

    summary = {
        "artifact_type": "signalforge_options_incremental_normalization_q3_staging",
        "version": VERSION,
        "is_ready": ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "authority_mutation": "NONE",
        "candidate_reusable_for_promotion": True,
        "year": a.year,
        "quarter": a.quarter,
        "raw_ledger_count": len(rows),
        "completed_ledger_count": len(results),
        "failure_count": len(failures),
        "symbol_count": len(found_symbols),
        "stream_counts": dict(by_stream),
        "wall_seconds": wall,
        "disk_free_gib_before": free0,
        "disk_free_gib_after": free1,
        "aggregate_process_result_counts": dict(aggregate_counts),
        "category_inventory": inventory,
        "staging_root": str(stage_root),
        "decision": decision,
        "next_gate": next_gate,
        "detail": str(detail_path),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print("\n--- bounded 2026Q3 staging compact ---", flush=True)
    print(f"RAW ledgers:             {len(rows)} / {EXPECTED_LEDGERS}", flush=True)
    print(f"normalized ledgers:      {len(results)} / {EXPECTED_LEDGERS}", flush=True)
    print(f"worker failures:         {len(failures)}", flush=True)
    if inventory:
        print(f"normalized rows:         {inventory['normalized']['rows']:,}", flush=True)
        print(f"expired rows:            {inventory['excluded_expired']['rows']:,}", flush=True)
        print(f"malformed rows:          {inventory['malformed']['rows']:,}", flush=True)
        print(f"conflict rows:           {inventory['conflicts']['rows']:,}", flush=True)
    print(f"wall minutes:            {wall/60:.2f}", flush=True)
    print(f"disk free after:         {free1:.2f} GiB", flush=True)
    print(f"blocker count:           {len(blockers)}", flush=True)
    print("authority mutation:      NONE", flush=True)
    print("candidate reusable:      YES", flush=True)
    print(f"decision:                {decision}", flush=True)
    print(f"summary:                 {summary_path}", flush=True)
    print(f"detail:                  {detail_path}", flush=True)
    print(f"next gate:               {next_gate}", flush=True)

    if blockers:
        print("\n--- blockers ---", flush=True)
        for b in blockers:
            print(f"- {b}", flush=True)

    return 0 if ready else 2

if __name__ == "__main__":
    raise SystemExit(main())
