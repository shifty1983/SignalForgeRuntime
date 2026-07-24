from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.all_structure_bulk_outcome_materialization import run_materialization


def main() -> int:
    parser = argparse.ArgumentParser(description="Materialize all rule-compliant structure outcomes into resumable Parquet.")
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    summary = run_materialization(repo_root=args.repo_root, output_dir=args.output_dir, threads=args.threads)
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if summary.get("is_ready") else 2


if __name__ == "__main__":
    raise SystemExit(main())
