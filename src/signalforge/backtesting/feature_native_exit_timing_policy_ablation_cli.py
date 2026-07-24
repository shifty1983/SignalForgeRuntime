from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.feature_native_exit_timing_policy_ablation import (
    build_feature_native_exit_timing_policy_ablation,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    summary = build_feature_native_exit_timing_policy_ablation(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
    )
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
