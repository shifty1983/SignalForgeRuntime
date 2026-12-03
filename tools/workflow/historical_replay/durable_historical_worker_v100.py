from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def worker(meta: Path, mode: str, date: str | None) -> int:
    m = json.loads(meta.read_text(encoding="utf-8"))
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(5):
            m.update({"heartbeat_utc": now(), "pid": os.getpid(), "state": "RUNNING"})
            atomic_json(meta, m)

    m.update({"pid": os.getpid(), "state": "RUNNING", "heartbeat_utc": now()})
    atomic_json(meta, m)
    t = threading.Thread(target=beat, daemon=True); t.start()
    code = 0
    try:
        if mode == "lifecycle":
            time.sleep(12)
        else:
            sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "src"))
            from tools.workflow.historical_replay.canonical_full_range_historical_decision_data_orchestrator_v100 import CHECKPOINT_ROOT, MULTIPLIER_REGISTRY, ROOT as ORCH_ROOT, run_full_range, run_historical_decision_date
            manifest = ORCH_ROOT / "artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json"
            if date:
                result = run_historical_decision_date(date, manifest, CHECKPOINT_ROOT / date, MULTIPLIER_REGISTRY, execute=True, max_stage=18, stage13_18_execution_mode="IN_PROCESS")
            else:
                result = run_full_range(execute=True, stage13_18_execution_mode="IN_PROCESS")
            m["result"] = {"status": result.get("status", "FULL_RANGE_COMPLETE"), "decision_date": result.get("decision_date"), "dates_planned": result.get("dates_planned")}
    except Exception as exc:
        code = 1; m["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        stop.set(); m.update({"state": "EXITED", "exit_code": code, "heartbeat_utc": now(), "exit_utc": now()}); atomic_json(meta, m)
    return code


def launch(out: Path, mode: str, date: str | None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    meta = out / "worker_metadata.json"; stdout = out / "worker_stdout.log"; stderr = out / "worker_stderr.log"
    if meta.exists():
        old = json.loads(meta.read_text(encoding="utf-8"))
        pid = int(old.get("pid", 0))
        if old.get("state") == "RUNNING" and pid:
            try:
                os.kill(pid, 0); raise RuntimeError("duplicate_worker_active")
            except ProcessLookupError:
                pass
    payload = {"run_id": "historical_full_rerun_v100_20260912", "mode": mode, "date": date, "root": str(ROOT), "command": [sys.executable, __file__, "--worker", "--meta", str(meta), "--mode", mode], "launched_utc": now(), "heartbeat_path": str(meta)}
    atomic_json(meta, payload)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    with stdout.open("ab") as so, stderr.open("ab") as se:
        p = subprocess.Popen([sys.executable, __file__, "--worker", "--meta", str(meta), "--mode", mode, "--date", date or ""], cwd=ROOT, stdout=so, stderr=se, creationflags=flags, close_fds=True)
    payload.update({"pid": p.pid, "process_start_epoch": time.time(), "stdout_path": str(stdout), "stderr_path": str(stderr), "state": "RUNNING"}); atomic_json(meta, payload)
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--worker", action="store_true"); ap.add_argument("--meta", type=Path); ap.add_argument("--mode", default="production"); ap.add_argument("--date"); ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.worker: return worker(a.meta, a.mode, a.date or None)
    print(json.dumps(launch(a.out, a.mode, a.date), sort_keys=True)); return 0


if __name__ == "__main__": raise SystemExit(main())
