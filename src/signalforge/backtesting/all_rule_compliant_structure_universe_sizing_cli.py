from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.all_rule_compliant_structure_universe_sizing import run_sizing


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--max-spread-pct", type=float, default=0.50)
    parser.add_argument("--exit-buffer-days", type=int, default=1)
    parser.add_argument("--sample-per-strategy-horizon", type=int, default=25)
    args = parser.parse_args()
    summary = run_sizing(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
        max_spread_pct=args.max_spread_pct,
        exit_buffer_days=args.exit_buffer_days,
        sample_per_strategy_horizon=args.sample_per_strategy_horizon,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
