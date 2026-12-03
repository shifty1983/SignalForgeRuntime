"""Canonical full-range R011 owner; implementation gate only preflights."""

import argparse
import json
from r011_full_execution_owner_core_v100 import launch_production_worker, launch_worker, write_preflight


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--launch-validation-worker", action="store_true")
    parser.add_argument("--launch-production", action="store_true")
    args = parser.parse_args()
    result = write_preflight()
    if result["blocker_count"] != 0:
        raise SystemExit(1)
    if args.launch_validation_worker:
        process = launch_worker(result["durability"]["checkpoint_root"] + "_validation")
        print(json.dumps({"pid": process.pid, "validation": True}))
    if args.launch_production:
        process = launch_production_worker()
        if process is None:
            raise SystemExit("matching R011 production worker is already active")
        print(json.dumps({"pid": process.pid, "production": True}))
