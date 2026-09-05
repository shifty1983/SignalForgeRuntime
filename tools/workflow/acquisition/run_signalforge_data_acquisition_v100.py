from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
from pathlib import Path

from acquisition_common_v100 import atomic_write_json, load_json, validate_range

def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--repository-root", required=True)
    p.add_argument("--start-date", required=True)
    p.add_argument("--end-date", required=True)
    p.add_argument("--sources", default="fred,market_price,options")
    p.add_argument("--symbols", default="")
    p.add_argument("--force", action="store_true")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()

def main():
    a = parse_args()
    repo = Path(a.repository_root).resolve()
    validate_range(a.start_date, a.end_date)

    binding_path = repo / "workflow/current/data_acquisition_bindings_v100.json"
    contract_path = repo / "workflow/current/data_acquisition_contract_v100.json"
    if not contract_path.exists():
        raise RuntimeError(f"Acquisition contract missing: {contract_path}")
    if not binding_path.exists():
        raise RuntimeError(
            "Permanent acquisition bindings are not frozen yet. "
            "Run .\\bind_signalforge_data_acquisition_v100.ps1 first."
        )

    bindings = load_json(binding_path)
    requested = [x.strip() for x in a.sources.split(",") if x.strip()]
    allowed = {"fred", "market_price", "options"}
    unknown = [x for x in requested if x not in allowed]
    if unknown:
        raise RuntimeError(f"Unknown source(s): {unknown}")

    out_dir = repo / "artifacts/current_run/00_sources/data_acquisition"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "signalforge_data_acquisition_manifest.json"

    source_results = {}
    overall_ok = True

    print("\n--- SignalForge permanent data acquisition v1.0.0 ---")
    print(f"range:       {a.start_date} -> {a.end_date}")
    print(f"sources:     {', '.join(requested)}")
    print(f"dry run:     {a.dry_run}")
    print("downstream:  NOT RUN")

    for source in requested:
        b = (bindings.get("bindings") or {}).get(source)
        if not b:
            raise RuntimeError(f"No permanent binding for source: {source}")
        runner = repo / b["path"]
        if not runner.exists():
            raise RuntimeError(f"Bound runner missing for {source}: {runner}")

        invocation = b.get("invocation") or {}
        command = [str(runner)]
        shell = False

        if runner.suffix.lower() == ".ps1":
            command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(runner)]
        elif runner.suffix.lower() == ".py":
            python = repo / ".venv/Scripts/python.exe"
            command = [str(python), "-u", str(runner)]
        else:
            raise RuntimeError(f"Unsupported runner type: {runner}")

        argmap = invocation.get("args") or {}
        def add_arg(name, value):
            flag = argmap.get(name)
            if flag and value not in (None, ""):
                command.extend([flag, str(value)])

        add_arg("repository_root", str(repo))
        add_arg("start_date", a.start_date)
        add_arg("end_date", a.end_date)
        if a.symbols:
            add_arg("symbols", a.symbols)
        if a.force:
            flag = argmap.get("force")
            if flag:
                command.append(flag)
        add_arg("workers", a.workers)

        print(f"\n[{source}] runner: {b['path']}")
        print(f"[{source}] command: {' '.join(command)}")

        if a.dry_run:
            source_results[source] = {
                "status": "dry_run",
                "runner": b["path"],
                "command": command,
            }
            continue

        started = dt.datetime.now(dt.timezone.utc)
        proc = subprocess.run(command, cwd=str(repo))
        ended = dt.datetime.now(dt.timezone.utc)

        status = "complete" if proc.returncode == 0 else "failed"
        source_results[source] = {
            "status": status,
            "runner": b["path"],
            "returncode": proc.returncode,
            "started_utc": started.isoformat(),
            "ended_utc": ended.isoformat(),
        }
        if proc.returncode != 0:
            overall_ok = False
            break

    decision = "DATA_ACQUISITION_READY" if overall_ok and not a.dry_run and len(source_results)==len(requested) else (
        "DATA_ACQUISITION_DRY_RUN" if a.dry_run else "DATA_ACQUISITION_BLOCKED"
    )

    manifest = {
        "artifact_type": "signalforge_data_acquisition_manifest",
        "version": "1.0.0",
        "requested_start_date": a.start_date,
        "requested_end_date": a.end_date,
        "requested_sources": requested,
        "symbols_override": a.symbols or None,
        "force": a.force,
        "workers": a.workers,
        "source_results": source_results,
        "decision": decision,
        "downstream_state_run": False,
    }
    atomic_write_json(manifest_path, manifest)

    print(f"\nmanifest: {manifest_path}")
    print(f"decision: {decision}")
    if decision == "DATA_ACQUISITION_BLOCKED":
        raise SystemExit(2)

if __name__ == "__main__":
    main()
