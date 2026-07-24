from __future__ import annotations

import argparse
from pathlib import Path

from signalforge.backtesting.all_structure_walk_forward_expectancy_features import build_features


def main() -> int:
    parser = argparse.ArgumentParser(description="Materialize leakage-safe all-structure historical expectancy rank features.")
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--minimum-scope-sample-count", type=int, default=20)
    parser.add_argument("--shrinkage-prior-count", type=float, default=40.0)
    args = parser.parse_args()
    summary = build_features(
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        threads=args.threads,
        minimum_scope_sample_count=args.minimum_scope_sample_count,
        shrinkage_prior_count=args.shrinkage_prior_count,
    )
    return 0 if summary.get("is_ready") else 2


if __name__ == "__main__":
    raise SystemExit(main())
