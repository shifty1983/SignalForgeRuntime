"""CLI for the SignalForge execution translation core engine."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.engines.execution.translation_rulebook import (
    CURRENT_DECISION_MODE,
    DEFAULT_BASE_STRATEGY_MAP_PATH,
    HISTORICAL_REPLAY_MODE,
    build_portfolio_execution_translation_rulebook,
    read_json,
    read_jsonl,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Translate SignalForge position-sizing rows into historical or current "
            "execution instructions using the core execution rulebook."
        )
    )
    parser.add_argument("--position-sizing-rows", required=True)
    parser.add_argument("--position-sizing-summary", required=True)
    parser.add_argument("--resolved-execution-rules", required=True)
    parser.add_argument(
        "--base-strategy-map",
        default=str(DEFAULT_BASE_STRATEGY_MAP_PATH),
    )
    parser.add_argument("--output-dir", required=True)
    parser.add_argument(
        "--mode",
        choices=(HISTORICAL_REPLAY_MODE, CURRENT_DECISION_MODE),
        default=HISTORICAL_REPLAY_MODE,
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=read_jsonl(args.position_sizing_rows),
        position_sizing_summary=read_json(args.position_sizing_summary),
        resolved_execution_rule_rows=read_jsonl(args.resolved_execution_rules),
        base_strategy_map=read_json(args.base_strategy_map),
        output_dir=Path(args.output_dir),
        mode=args.mode,
    )
    print(json.dumps(result.summary, indent=2, sort_keys=True))
    return 0 if result.summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
