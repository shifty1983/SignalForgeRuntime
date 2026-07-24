from __future__ import annotations

import argparse
from pathlib import Path

from signalforge.backtesting.all_structure_prior_common_date_recovery_audit import (
    run_audit,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--memory-limit", default="8GB")
    parser.add_argument("--max-prior-days", type=int, default=15)
    parser.add_argument("--sample-per-bucket", type=int, default=30)
    args = parser.parse_args()

    summary = run_audit(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
        threads=args.threads,
        memory_limit=args.memory_limit,
        max_prior_days=args.max_prior_days,
        sample_per_bucket=args.sample_per_bucket,
    )
    return 0 if summary["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
