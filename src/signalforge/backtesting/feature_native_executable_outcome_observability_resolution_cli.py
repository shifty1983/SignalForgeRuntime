from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.feature_native_executable_outcome_observability_resolution import (
    build_feature_native_executable_outcome_observability_resolution,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--outcome-rows", required=True)
    parser.add_argument("--outcome-summary", required=True)
    parser.add_argument("--option-rows", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--original-search-days", type=int, default=10)
    parser.add_argument("--recovery-extension-days", type=int, default=5)
    parser.add_argument("--minimum-risk-capital-dollars", type=float, default=1.0)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    summary = build_feature_native_executable_outcome_observability_resolution(
        outcome_rows_path=Path(args.outcome_rows),
        outcome_summary_path=Path(args.outcome_summary),
        option_rows_path=Path(args.option_rows),
        output_dir=Path(args.output_dir),
        original_search_days=args.original_search_days,
        recovery_extension_days=args.recovery_extension_days,
        minimum_executable_risk_capital_dollars=args.minimum_risk_capital_dollars,
    )
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
