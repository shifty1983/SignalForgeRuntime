from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from acquisition_common_v102 import atomic_json, validate_range

VERSION="1.0.2"

def args():
    p=argparse.ArgumentParser()
    p.add_argument("--repository-root",required=True)
    p.add_argument("--start-date",required=True)
    p.add_argument("--end-date",required=True)
    p.add_argument("--sources",default="fred,market_price,options")
    p.add_argument("--symbols",default="")
    p.add_argument("--workers",type=int,default=4)
    p.add_argument("--force",action="store_true")
    p.add_argument("--dry-run",action="store_true")
    return p.parse_args()

def main():
    a=args()
    repo=Path(a.repository_root).resolve()
    validate_range(a.start_date,a.end_date)
    py=repo/".venv/Scripts/python.exe"
    requested=[x.strip() for x in a.sources.split(",") if x.strip()]
    valid={"fred","market_price","options"}
    bad=sorted(set(requested)-valid)
    if bad: raise RuntimeError(f"Unknown Sources: {bad}")

    runners={
        "fred":repo/"tools/workflow/acquisition/acquire_fred_point_in_time_v102.py",
        "market_price":repo/"tools/workflow/acquisition/acquire_market_price_yahoo_v102.py",
        "options":repo/"tools/workflow/options/acquire_thetadata_incremental_v102.py",
    }
    summaries={
        "fred":repo/"artifacts/current_run/00_sources/fred/fred_acquisition_v102_summary.json",
        "market_price":repo/"artifacts/current_run/00_sources/market_price/market_price_acquisition_v102_summary.json",
        "options":repo/"artifacts/current_run/00_sources/options/thetadata_incremental_acquisition_v102_summary.json",
    }
    success={
        "fred":"FRED_ACQUISITION_PREFLIGHT_READY" if a.dry_run else "FRED_ACQUISITION_READY",
        "market_price":"MARKET_PRICE_ACQUISITION_PREFLIGHT_READY" if a.dry_run else "MARKET_PRICE_ACQUISITION_READY",
        "options":"THETADATA_ACQUISITION_PREFLIGHT_READY" if a.dry_run else "THETADATA_RAW_ACQUISITION_READY",
    }

    print("\n--- SignalForge PERMANENT data acquisition v1.0.2 ---")
    print(f"range:                    {a.start_date} -> {a.end_date}")
    print(f"sources:                  {', '.join(requested)}")
    print(f"workers:                  {a.workers}")
    print(f"dry run:                  {a.dry_run}")
    print("downstream State:         NOT RUN")
    print("options normalization:    NOT RUN")

    results={}
    blocked=False
    for source in requested:
        runner=runners[source]
        cmd=[str(py),"-u",str(runner),"--repository-root",str(repo),
             "--start-date",a.start_date,"--end-date",a.end_date]
        if source in ("market_price","options") and a.symbols:
            cmd += ["--symbols",a.symbols]
        if source=="options":
            cmd += ["--workers",str(a.workers)]
        if a.force: cmd += ["--force"]
        if a.dry_run: cmd += ["--dry-run"]

        print(f"\n[{source}] {' '.join(cmd)}")
        proc=subprocess.run(cmd,cwd=str(repo))
        payload={}
        if summaries[source].exists():
            payload=json.loads(summaries[source].read_text(encoding="utf-8-sig"))
        decision=payload.get("decision")
        ok=(proc.returncode==0 and decision==success[source])
        results[source]={
            "returncode":proc.returncode,
            "decision":decision,
            "summary":str(summaries[source]),
            "is_ready":ok,
        }
        if not ok:
            blocked=True
            break

    manifest_path=repo/"artifacts/current_run/00_sources/data_acquisition/signalforge_data_acquisition_manifest.json"
    manifest={
        "artifact_type":"signalforge_data_acquisition_manifest",
        "version":VERSION,
        "requested_start_date":a.start_date,
        "requested_end_date":a.end_date,
        "requested_sources":requested,
        "symbols_override":a.symbols or None,
        "workers":a.workers,
        "force":a.force,
        "dry_run":a.dry_run,
        "source_results":results,
        "downstream_state_run":False,
        "options_normalization_run":False,
        "decision":(
            "DATA_ACQUISITION_PREFLIGHT_READY"
            if a.dry_run and not blocked and len(results)==len(requested)
            else "DATA_ACQUISITION_READY"
            if not a.dry_run and not blocked and len(results)==len(requested)
            else "DATA_ACQUISITION_BLOCKED"
        )
    }
    atomic_json(manifest_path,manifest)

    print("\n--- acquisition compact ---")
    for source,r in results.items():
        print(f"{source:<14} ready={str(r['is_ready']):<5} decision={r['decision']}")
    print(f"decision:                 {manifest['decision']}")
    print(f"manifest:                 {manifest_path}")
    if manifest["decision"]=="DATA_ACQUISITION_BLOCKED": return 2
    return 0

if __name__=="__main__":
    raise SystemExit(main())
