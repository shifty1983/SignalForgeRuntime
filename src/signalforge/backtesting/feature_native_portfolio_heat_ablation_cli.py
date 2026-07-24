from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.feature_native_portfolio_heat_ablation import (
    DEFAULT_HEAT_CAPS,
    build_feature_native_portfolio_heat_ablation,
)


def _parse_float_list(value: str) -> list[float]:
    values = [float(item.strip()) for item in value.split(",") if item.strip()]
    if not values:
        raise argparse.ArgumentTypeError("at least one value is required")
    return values


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run the feature-native portfolio heat-cap ablation while retaining "
            "1.25% trade risk, 15 positions, one position per symbol, and 25 contracts."
        )
    )
    parser.add_argument("--sizing-rows", required=True)
    parser.add_argument("--sizing-summary", required=True)
    parser.add_argument("--executable-temporal-summary", required=True)
    parser.add_argument("--position-count-summary", required=True)
    parser.add_argument("--trade-risk-summary", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--trade-risk-source", default=None)
    parser.add_argument(
        "--heat-caps",
        type=_parse_float_list,
        default=list(DEFAULT_HEAT_CAPS),
        help="Comma-separated heat caps. Required validation matrix: 0.125,0.15,0.175.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    result = build_feature_native_portfolio_heat_ablation(
        sizing_rows_path=Path(args.sizing_rows),
        sizing_summary_path=Path(args.sizing_summary),
        executable_temporal_summary_path=Path(args.executable_temporal_summary),
        position_count_summary_path=Path(args.position_count_summary),
        trade_risk_summary_path=Path(args.trade_risk_summary),
        output_dir=Path(args.output_dir),
        trade_risk_source_path=(Path(args.trade_risk_source) if args.trade_risk_source else None),
        heat_caps=args.heat_caps,
    )
    print(json.dumps(result.summary, indent=2, sort_keys=True))
    return 0 if result.summary.get("is_ready") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
