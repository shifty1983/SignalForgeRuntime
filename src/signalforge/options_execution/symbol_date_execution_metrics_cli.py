from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from signalforge.options_execution.symbol_date_execution_metrics import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    build_symbol_date_execution_metrics_from_jsonl,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build SignalForge symbol/date execution metrics from canonical "
            "option-contract execution features."
        )
    )
    parser.add_argument("--contract-features", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument(
        "--mode",
        choices=[HISTORICAL_REPLAY_MODE, CURRENT_DECISION_MODE],
        default=HISTORICAL_REPLAY_MODE,
    )
    parser.add_argument("--decision-date")
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument(
        "--lookback-calendar-days",
        type=int,
        default=None,
        help=(
            "When current_decision mode is used, derive start-date as "
            "decision-date minus this many calendar days."
        ),
    )
    parser.add_argument(
        "--decision-contract-rows",
        default=None,
        help="Optional JSONL output containing exact decision-date contracts.",
    )
    args = parser.parse_args()

    start_date = args.start_date
    end_date = args.end_date

    if args.mode == CURRENT_DECISION_MODE:
        if not args.decision_date:
            parser.error("--decision-date is required in current_decision mode")
        decision = date.fromisoformat(args.decision_date[:10])
        end_date = decision.isoformat()
        if args.lookback_calendar_days is not None:
            if args.lookback_calendar_days < 1:
                parser.error("--lookback-calendar-days must be positive")
            start_date = (decision - timedelta(days=args.lookback_calendar_days)).isoformat()

    summary = build_symbol_date_execution_metrics_from_jsonl(
        contract_features_path=Path(args.contract_features),
        output_dir=Path(args.output_dir),
        mode=args.mode,
        decision_date=args.decision_date,
        start_date=start_date,
        end_date=end_date,
        decision_contract_rows_path=(
            Path(args.decision_contract_rows)
            if args.decision_contract_rows
            else None
        ),
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
