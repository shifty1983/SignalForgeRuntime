"""Deterministic resume owner for the full-range R011 durable execution."""

import argparse
import json
from pathlib import Path
from r011_full_execution_owner_core_v100 import launch_worker, write_preflight


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--launch-validation-worker", action="store_true")
    parser.add_argument("--validation-root", type=str)
    args = parser.parse_args()
    result = write_preflight()
    if result["blocker_count"] != 0:
        raise SystemExit(1)
    if args.launch_validation_worker:
        validation_root = args.validation_root or (result["durability"]["checkpoint_root"] + "_resume_validation")
        process = launch_worker(Path(validation_root))
        print(json.dumps({"pid": process.pid, "validation": True}))
