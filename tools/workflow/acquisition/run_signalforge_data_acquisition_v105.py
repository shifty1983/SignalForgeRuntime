from __future__ import annotations
import argparse, json, subprocess, time
from pathlib import Path

def atomic_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--start-date", required=True)
    p.add_argument("--end-date", required=True)
    p.add_argument("--sources", default="fred,market_price,options")
    p.add_argument("--symbols", default="")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()

    repo = Path(a.repository_root).resolve()
    py = repo / ".venv/Scripts/python.exe"
    requested = [x.strip() for x in a.sources.split(",") if x.strip()]
    runners = {
        "fred": repo / "tools/workflow/acquisition/acquire_fred_point_in_time_v102.py",
        "market_price": repo / "tools/workflow/acquisition/acquire_market_price_yahoo_v102.py",
        "options": repo / "tools/workflow/options/acquire_thetadata_incremental_v105.py",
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

    print("\n--- SignalForge ThetaClient-only current-day acquisition v1.0.5 ---")
    print(f"range:                    {a.start_date} -> {a.end_date}")
    print(f"sources:                  {', '.join(requested)}")
    print(f"workers:                  {a.workers}")
    print(f"dry run:                  {a.dry_run}")
    print("new provider transports:  NONE")

    results = {}
    blocked = False
    total0 = time.perf_counter()

    for source in requested:
        cmd = [
            str(py), "-u", str(runners[source]),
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

        t0 = time.perf_counter()
        proc = subprocess.run(cmd, cwd=str(repo))
        elapsed = time.perf_counter() - t0

        payload = {}
        if summaries[source].exists():
            try:
                payload = json.loads(summaries[source].read_text(encoding="utf-8-sig"))
            except Exception:
                pass
        decision = payload.get("decision")
        ready = proc.returncode == 0 and decision == expected[source]
        results[source] = {
            "is_ready": ready,
            "decision": decision,
            "returncode": proc.returncode,
            "wall_minutes": round(elapsed/60.0, 3),
        }
        if not ready:
            blocked = True
            break

    total = time.perf_counter() - total0
    decision = (
        "DATA_ACQUISITION_PREFLIGHT_READY"
        if a.dry_run and not blocked and len(results) == len(requested)
        else "DATA_ACQUISITION_READY"
        if not a.dry_run and not blocked and len(results) == len(requested)
        else "DATA_ACQUISITION_BLOCKED"
    )

    manifest = (
        repo / "artifacts/current_run/00_sources/data_acquisition/"
        "signalforge_data_acquisition_manifest_v105.json"
    )
    atomic_json(manifest, {
        "artifact_type": "signalforge_thetaclient_only_current_day_acquisition_manifest",
        "version": "1.0.5",
        "range": [a.start_date, a.end_date],
        "source_results": results,
        "total_wall_minutes": round(total/60.0, 3),
        "new_provider_transports": [],
        "decision": decision,
    })

    print("\n--- v1.0.5 acquisition compact ---")
    for source, r in results.items():
        print(
            f"{source:<14} ready={str(r['is_ready']):<5} "
            f"wall={r['wall_minutes']:>7.2f} min decision={r['decision']}"
        )
    print(f"total wall:               {total/60.0:.2f} min")
    print(f"decision:                 {decision}")
    print(f"manifest:                 {manifest}")
    return 0 if decision != "DATA_ACQUISITION_BLOCKED" else 2

if __name__ == "__main__":
    raise SystemExit(main())
