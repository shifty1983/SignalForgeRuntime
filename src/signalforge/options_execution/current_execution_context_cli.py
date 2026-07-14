from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.options_execution.current_execution_context import (
    DEFAULT_LOOKBACK_CALENDAR_DAYS,
    DEFAULT_ROLLING_WINDOW,
    build_current_execution_context,
)


DEFAULT_CONTRACT_FEATURES = (
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/"
    "options_data/signalforge_option_contract_execution_features_v21.jsonl"
)
DEFAULT_BASE_STRATEGY_MAP = "config/options_execution/base_strategy_execution_map_v1.json"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build exact-date SignalForge execution context from canonical option "
            "contract features using the core rolling, overlay, structure, and "
            "resolved-rule engines."
        )
    )
    parser.add_argument(
        "--contract-features",
        default=DEFAULT_CONTRACT_FEATURES,
    )
    parser.add_argument(
        "--base-strategy-map",
        default=DEFAULT_BASE_STRATEGY_MAP,
    )
    parser.add_argument("--decision-date", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument(
        "--lookback-calendar-days",
        type=int,
        default=DEFAULT_LOOKBACK_CALENDAR_DAYS,
    )
    parser.add_argument(
        "--rolling-window",
        type=int,
        default=DEFAULT_ROLLING_WINDOW,
    )
    args = parser.parse_args()

    result = build_current_execution_context(
        contract_features_path=Path(args.contract_features),
        base_strategy_map_path=Path(args.base_strategy_map),
        decision_date=args.decision_date,
        output_dir=Path(args.output_dir),
        lookback_calendar_days=args.lookback_calendar_days,
        rolling_window=args.rolling_window,
    )

    print(json.dumps(result.summary, indent=2, sort_keys=True))
    return 0 if result.summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
