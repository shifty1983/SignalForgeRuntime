from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import time
from pathlib import Path

VERSION = "1.0.3"

def atomic_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--start-date", required=True)
    p.add_argument("--end-date", required=True)
    p.add_argument("--sources", default="fred,market_price,options")
    p.add_argument("--symbols", default="")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()

def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    python = repo / ".venv/Scripts/python.exe"
    requested = [x.strip() for x in a.sources.split(",") if x.strip()]
    valid = {"fred","market_price","options"}
    unknown = sorted(set(requested)-valid)
    if unknown:
        raise RuntimeError(f"Unknown sources: {unknown}")

    runners = {
        "fred": repo / "tools/workflow/acquisition/acquire_fred_point_in_time_v102.py",
        "market_price": repo / "tools/workflow/acquisition/acquire_market_price_yahoo_v102.py",
        "options": repo / "tools/workflow/options/acquire_thetadata_incremental_v103.py",
    }
    summaries = {
        "fred": repo / "artifacts/current_run/00_sources/fred/fred_acquisition_v102_summary.json",
        "market_price": repo / "artifacts/current_run/00_sources/market_price/market_price_acquisition_v102_summary.json",
        "options": repo / "artifacts/current_run/00_sources/options/thetadata_incremental_acquisition_v102_summary.json",
    }
    expected = {
        "fred": "FRED_ACQUISITION_PREFLIGHT_READY" if a.dry_run else "FRED_ACQUISITION_READY",
        "market_price": "MARKET_PRICE_ACQUISITION_PREFLIGHT_READY" if a.dry_run else "MARKET_PRICE_ACQUISITION_READY",
        "options": "THETADATA_ACQUISITION_PREFLIGHT_READY" if a.dry_run else "THETADATA_RAW_ACQUISITION_READY",
    }

    print("\n--- SignalForge THROUGHPUT-INSTRUMENTED acquisition v1.0.3 ---")
    print(f"range:                    {a.start_date} -> {a.end_date}")
    print(f"sources:                  {', '.join(requested)}")
    print(f"workers:                  {a.workers}")
    print(f"dry run:                  {a.dry_run}")
    print("data semantics vs v1.0.2: UNCHANGED")

    results = {}
    blocked = False
    all_started = time.perf_counter()

    for source in requested:
        cmd = [
            str(python), "-u", str(runners[source]),
            "--repository-root", str(repo),
            "--start-date", a.start_date,
            "--end-date", a.end_date,
        ]
        if source in ("market_price","options") and a.symbols:
            cmd += ["--symbols", a.symbols]
        if source == "options":
            cmd += ["--workers", str(a.workers)]
        if a.force:
            cmd += ["--force"]
        if a.dry_run:
            cmd += ["--dry-run"]

        print(f"\n[{source}] {' '.join(cmd)}")
        t0 = time.perf_counter()
        proc = subprocess.run(cmd, cwd=str(repo))
        elapsed = time.perf_counter() - t0

        payload = {}
        if summaries[source].exists():
            try:
                payload = json.loads(summaries[source].read_text(encoding="utf-8-sig"))
            except Exception:
                payload = {}
        decision = payload.get("decision")
        ready = proc.returncode == 0 and decision == expected[source]
        results[source] = {
            "returncode": proc.returncode,
            "decision": decision,
            "is_ready": ready,
            "wall_elapsed_seconds": round(elapsed, 6),
            "wall_elapsed_minutes": round(elapsed/60.0, 3),
            "summary": str(summaries[source]),
        }
        print(
            f"[{source}] wall={elapsed/60.0:.2f} min "
            f"ready={ready} decision={decision}"
        )
        if not ready:
            blocked = True
            break

    all_elapsed = time.perf_counter() - all_started
    out = repo / "artifacts/current_run/00_sources/data_acquisition"
    manifest_path = out / "signalforge_data_acquisition_manifest_v103.json"
    decision = (
        "DATA_ACQUISITION_PREFLIGHT_READY"
        if a.dry_run and not blocked and len(results)==len(requested)
        else "DATA_ACQUISITION_READY"
        if not a.dry_run and not blocked and len(results)==len(requested)
        else "DATA_ACQUISITION_BLOCKED"
    )

    manifest = {
        "artifact_type": "signalforge_throughput_instrumented_data_acquisition_manifest",
        "version": VERSION,
        "semantic_change_vs_v102": "none",
        "requested_start_date": a.start_date,
        "requested_end_date": a.end_date,
        "requested_sources": requested,
        "symbols_override": a.symbols or None,
        "workers": a.workers,
        "force": a.force,
        "dry_run": a.dry_run,
        "source_results": results,
        "total_wall_elapsed_seconds": round(all_elapsed, 6),
        "total_wall_elapsed_minutes": round(all_elapsed/60.0, 3),
        "decision": decision,
    }
    atomic_json(manifest_path, manifest)

    print("\n--- v1.0.3 acquisition compact ---")
    for source, r in results.items():
        print(
            f"{source:<14} ready={str(r['is_ready']):<5} "
            f"wall={r['wall_elapsed_minutes']:>7.2f} min "
            f"decision={r['decision']}"
        )
    print(f"total wall:               {all_elapsed/60.0:.2f} min")
    print(f"decision:                 {decision}")
    print(f"manifest:                 {manifest_path}")
    return 0 if decision != "DATA_ACQUISITION_BLOCKED" else 2

if __name__ == "__main__":
    raise SystemExit(main())
