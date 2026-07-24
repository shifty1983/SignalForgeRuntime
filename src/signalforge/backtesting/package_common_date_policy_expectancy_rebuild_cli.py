from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.package_common_date_policy_expectancy_rebuild import build_policy_expectancy


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description="Build policy-aware prior-only expectancy from clean package-level scheduled-close outcomes.")
    value.add_argument("--repo-root", required=True)
    value.add_argument("--output-dir", required=True)
    value.add_argument("--minimum-sample-count", type=int, default=20)
    value.add_argument("--shrinkage-prior-count", type=float, default=40.0)
    return value


def main() -> int:
    args = parser().parse_args()
    summary = build_policy_expectancy(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
        minimum_sample_count=args.minimum_sample_count,
        shrinkage_prior_count=args.shrinkage_prior_count,
    )
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
