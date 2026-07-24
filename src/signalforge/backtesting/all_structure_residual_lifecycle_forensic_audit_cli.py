from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.all_structure_residual_lifecycle_forensic_audit import run_audit


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit residual lifecycle-date unavailability after expanded quote-cache materialization.")
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--memory-limit", default="8GB")
    parser.add_argument("--extension-days", type=int, default=5)
    parser.add_argument("--sample-per-reason", type=int, default=30)
    args = parser.parse_args()
    summary = run_audit(
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        threads=args.threads,
        memory_limit=args.memory_limit,
        extension_days=args.extension_days,
        sample_per_reason=args.sample_per_reason,
    )
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
