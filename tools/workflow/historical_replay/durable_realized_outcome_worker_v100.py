"""Durable-worker binding for the generalized outcome orchestrator."""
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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from tools.workflow.historical_replay.full_range_realized_outcome_orchestrator_v100 import run_full_range
from tools.workflow.historical_replay.build_bounded_realized_outcome_materialization_canary_v100 import load_multipliers

WORKER_ID = "realized_outcome_full_range_worker_v100"
HEARTBEAT_FILE = "worker_heartbeat.json"
STDOUT_FILE = "worker_stdout.log"
STDERR_FILE = "worker_stderr.log"


def launch_contract() -> dict:
    return {"worker_id": WORKER_ID, "heartbeat": HEARTBEAT_FILE, "stdout": STDOUT_FILE, "stderr": STDERR_FILE, "duplicate_guard": "one active WORKER_ID/PID per production root", "stale_pid_rule": "PID must be present and alive; stale metadata is inactive"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def worker(meta: Path, output_root: Path) -> int:
    state = json.loads(meta.read_text(encoding="utf-8")); stop = threading.Event()

    def beat() -> None:
        while not stop.wait(5):
            state.update({"pid": os.getpid(), "state": "RUNNING", "heartbeat_utc": now()})
            atomic_json(meta, state)

    state.update({"pid": os.getpid(), "state": "RUNNING", "heartbeat_utc": now()}); atomic_json(meta, state)
    thread = threading.Thread(target=beat, daemon=True); thread.start(); code = 0
    try:
        root = Path(__file__).resolve().parents[3]
        authorities = {"multipliers": load_multipliers(), "parent_freeze_sha256": "f77629b829fdd81e6d946943246a0cdcf938ed092e4c58455acb26c694042f4a", "outcome_contract_sha256": "f7cfc468f828e9b1d86e22ec81fd10137342b5357701a956d5dba59a65b59ff9", "source_authorities": {"stage02": "accepted_compressed_local"}}
        run_full_range(root / "artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints", output_root, authorities)
        state["result"] = {"status": "FULL_RANGE_REALIZED_OUTCOME_MATERIALIZATION_COMPLETE"}
    except Exception as exc:
        code = 1; state["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        stop.set(); state.update({"state": "EXITED", "exit_code": code, "heartbeat_utc": now(), "exit_utc": now()}); atomic_json(meta, state)
    return code


def launch(output_root: Path) -> dict:
    output_root.mkdir(parents=True, exist_ok=True)
    meta = output_root / "worker_metadata.json"; stdout = output_root / STDOUT_FILE; stderr = output_root / STDERR_FILE
    if meta.exists():
        old = json.loads(meta.read_text(encoding="utf-8")); pid = int(old.get("pid", 0) or 0)
        if old.get("state") == "RUNNING" and pid:
            try:
                os.kill(pid, 0)
            except OSError:
                pass
            else:
                raise RuntimeError("duplicate_worker_active")
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", "--meta", str(meta), "--output-root", str(output_root)]
    payload = {"worker_id": WORKER_ID, "run_id": "historical_full_rerun_v100_20260912", "command": command, "output_root": str(output_root), "state": "STARTING", "launched_utc": now(), "heartbeat_path": str(meta), "stdout_path": str(stdout), "stderr_path": str(stderr)}
    atomic_json(meta, payload)
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    with stdout.open("ab") as so, stderr.open("ab") as se:
        process = subprocess.Popen(command, cwd=Path(__file__).resolve().parents[3], stdout=so, stderr=se, creationflags=flags, close_fds=True)
    payload.update({"pid": process.pid, "state": "RUNNING", "process_start_epoch": time.time()}); atomic_json(meta, payload)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(); parser.add_argument("--worker", action="store_true"); parser.add_argument("--meta", type=Path); parser.add_argument("--output-root", type=Path)
    args = parser.parse_args()
    if args.worker:
        return worker(args.meta, args.output_root)
    print(json.dumps(launch(args.output_root), sort_keys=True)); return 0


if __name__ == "__main__":
    raise SystemExit(main())
