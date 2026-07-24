from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.feature_native_executable_quote_outcome_replay import (
    build_feature_native_executable_quote_outcome_replay,
)
from signalforge.engines.execution.historical_executable_outcome import PLANNING_POLICY_ID


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build quote-native executable historical outcome rows in shadow mode."
    )
    parser.add_argument("--selected-leg-rows", required=True, type=Path)
    parser.add_argument("--option-rows", required=True, type=Path)
    parser.add_argument("--legacy-midpoint-rows", required=True, type=Path)
    parser.add_argument("--legacy-midpoint-summary", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--max-exit-search-days", type=int, default=10)
    parser.add_argument("--chunk-size", type=int, default=500)
    parser.add_argument("--training-policy-id", default=PLANNING_POLICY_ID)
    parser.add_argument("--no-enforce-retained-contract", action="store_true")
    args = parser.parse_args()

    summary = build_feature_native_executable_quote_outcome_replay(
        selected_leg_rows_path=args.selected_leg_rows.resolve(),
        option_rows_path=args.option_rows.resolve(),
        legacy_midpoint_rows_path=args.legacy_midpoint_rows.resolve(),
        legacy_midpoint_summary_path=args.legacy_midpoint_summary.resolve(),
        output_dir=args.output_dir.resolve(),
        max_exit_search_days=args.max_exit_search_days,
        chunk_size=args.chunk_size,
        training_policy_id=args.training_policy_id,
        enforce_retained_contract=not args.no_enforce_retained_contract,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
