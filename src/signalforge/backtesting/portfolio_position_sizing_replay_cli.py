from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.portfolio_position_sizing_replay import build_from_paths
from signalforge.engines.portfolio_construction.position_sizing import (
    CURRENT_DECISION_MODE,
    HISTORICAL_REPLAY_MODE,
    VALID_POSITION_SIZING_MODES,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build SignalForge portfolio position sizing artifact."
    )

    parser.add_argument(
        "--selected-trade-sequence-rows",
        required=True,
        help="Path to portfolio selected trade sequence JSONL rows.",
    )

    parser.add_argument(
        "--selected-trade-sequence-summary",
        required=True,
        help="Path to portfolio selected trade sequence summary JSON.",
    )

    parser.add_argument(
        "--output-dir",
        required=True,
        help="Output directory for portfolio position sizing artifacts.",
    )

    parser.add_argument(
        "--mode",
        choices=VALID_POSITION_SIZING_MODES,
        default=HISTORICAL_REPLAY_MODE,
        help=(
            "Sizing mode. historical_replay requires realized outcomes and "
            "preserves legacy compounding; current_decision allocates forward-safe "
            "risk budgets without realized outcomes or contract quantities."
        ),
    )

    parser.add_argument(
        "--starting-equity",
        type=float,
        default=100000.0,
        help="Historical replay starting portfolio equity. Default: 100000.",
    )

    parser.add_argument(
        "--risk-per-trade-pct",
        type=float,
        default=0.01,
        help="Risk fraction of equity per trade. Default: 0.01.",
    )

    parser.add_argument(
        "--max-trade-risk-dollars",
        type=float,
        default=1000.0,
        help="Maximum risk dollars per trade. Default: 1000.",
    )

    parser.add_argument(
        "--min-realized-return",
        type=float,
        default=-1.0,
        help="Historical replay minimum allowed realized return multiple. Default: -1.0.",
    )

    parser.add_argument(
        "--max-realized-return",
        type=float,
        default=10.0,
        help="Historical replay maximum allowed realized return multiple. Default: 10.0.",
    )

    parser.add_argument(
        "--account-state",
        default=None,
        help=(
            "Path to a validated or raw SignalForge account-state JSON. "
            "Preferred for current_decision mode."
        ),
    )

    parser.add_argument(
        "--current-account-equity",
        type=float,
        default=None,
        help=(
            "Legacy scalar account net liquidation value. Prefer --account-state "
            "for current_decision mode."
        ),
    )

    parser.add_argument(
        "--max-portfolio-heat-pct",
        type=float,
        default=None,
        help="Maximum total portfolio risk fraction. Required in current_decision mode.",
    )

    parser.add_argument(
        "--existing-open-risk-dollars",
        type=float,
        default=None,
        help=(
            "Legacy scalar maximum-loss risk already open. Required only when "
            "--account-state is not supplied in current_decision mode."
        ),
    )

    parser.add_argument(
        "--max-new-positions",
        type=int,
        default=None,
        help="Maximum new positions for this decision run. Required in current_decision mode.",
    )

    parser.add_argument(
        "--existing-open-symbol",
        action="append",
        default=None,
        help=(
            "Legacy scalar symbol already represented by an open position. Repeat "
            "for each symbol when --account-state is not supplied."
        ),
    )

    parser.add_argument(
        "--pending-order-symbol",
        action="append",
        default=None,
        help=(
            "Legacy scalar symbol with a pending order. Repeat for each symbol "
            "when --account-state is not supplied."
        ),
    )

    parser.add_argument(
        "--symbol-risk-cap-dollars",
        type=float,
        default=None,
        help="Optional per-symbol risk cap for current_decision mode.",
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()

    existing_open_symbols = args.existing_open_symbol
    pending_order_symbols = args.pending_order_symbol

    # argparse cannot express an explicit empty repeated option.  For the CLI,
    # current mode treats omitted symbol lists as empty declarations, while the
    # direct Python API can still distinguish None from an explicit empty list.
    if args.mode == CURRENT_DECISION_MODE and not args.account_state:
        if existing_open_symbols is None:
            existing_open_symbols = []
        if pending_order_symbols is None:
            pending_order_symbols = []

    result = build_from_paths(
        selected_trade_sequence_rows_path=Path(args.selected_trade_sequence_rows),
        selected_trade_sequence_summary_path=Path(args.selected_trade_sequence_summary),
        output_dir=Path(args.output_dir),
        starting_equity=args.starting_equity,
        risk_per_trade_pct=args.risk_per_trade_pct,
        max_trade_risk_dollars=args.max_trade_risk_dollars,
        min_realized_return=args.min_realized_return,
        max_realized_return=args.max_realized_return,
        mode=args.mode,
        account_state_path=(Path(args.account_state) if args.account_state else None),
        current_account_equity=args.current_account_equity,
        max_portfolio_heat_pct=args.max_portfolio_heat_pct,
        existing_open_risk_dollars=args.existing_open_risk_dollars,
        max_new_positions=args.max_new_positions,
        existing_open_symbols=existing_open_symbols,
        pending_order_symbols=pending_order_symbols,
        symbol_risk_cap_dollars=args.symbol_risk_cap_dollars,
    )

    print(json.dumps(result.summary, indent=2, sort_keys=True))

    return 0 if result.summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
