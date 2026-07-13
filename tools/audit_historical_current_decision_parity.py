from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.validation.historical_current_parity import (
    build_historical_current_decision_parity_audit,
    discover_default_parity_inputs,
    read_json,
    read_jsonl,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Validate historical_replay versus current_decision parity using "
            "real historical selected-strategy rows."
        )
    )
    parser.add_argument("--selection-rows", default=None)
    parser.add_argument("--resolved-execution-rules", default=None)
    parser.add_argument("--base-strategy-map", default=None)
    parser.add_argument(
        "--output-dir",
        default="artifacts/historical_current_decision_parity_audit",
    )
    parser.add_argument("--sample-count", type=int, default=5)
    parser.add_argument("--parity-equity", type=float, default=100000.0)
    parser.add_argument("--risk-per-trade-pct", type=float, default=0.01)
    parser.add_argument("--max-trade-risk-dollars", type=float, default=1000.0)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    discovered = discover_default_parity_inputs(".")

    source_paths = {
        "selection_rows": args.selection_rows or discovered["selection_rows"],
        "resolved_execution_rules": (
            args.resolved_execution_rules
            or discovered["resolved_execution_rules"]
        ),
        "base_strategy_map": (
            args.base_strategy_map or discovered["base_strategy_map"]
        ),
    }

    missing = [name for name, path in source_paths.items() if not path]
    if missing:
        raise SystemExit(
            "Missing parity inputs: " + ", ".join(sorted(missing))
        )

    for name, path in source_paths.items():
        if not Path(str(path)).exists():
            raise SystemExit(f"Parity input does not exist: {name}={path}")

    result = build_historical_current_decision_parity_audit(
        historical_selection_rows=read_jsonl(source_paths["selection_rows"]),
        resolved_execution_rule_rows=read_jsonl(
            source_paths["resolved_execution_rules"]
        ),
        base_strategy_map=read_json(source_paths["base_strategy_map"]),
        output_dir=args.output_dir,
        sample_count=args.sample_count,
        parity_equity=args.parity_equity,
        risk_per_trade_pct=args.risk_per_trade_pct,
        max_trade_risk_dollars=args.max_trade_risk_dollars,
        source_paths=source_paths,
    )

    compact = {
        "adapter_type": result.report["adapter_type"],
        "artifact_type": result.report["artifact_type"],
        "contract": result.report["contract"],
        "is_ready": result.report["is_ready"],
        "blocker_count": result.report["blocker_count"],
        "blockers": result.report["blockers"],
        "checks": result.report["checks"],
        "requested_sample_count": result.report["requested_sample_count"],
        "qualified_candidate_count": result.report["qualified_candidate_count"],
        "attempted_sample_count": result.report["attempted_sample_count"],
        "ready_sample_count": result.report["ready_sample_count"],
        "sampled_dates": result.report["sampled_dates"],
        "sampled_symbols": result.report["sampled_symbols"],
        "sampled_strategies": result.report["sampled_strategies"],
        "source_paths": result.report["source_paths"],
        "output_root": args.output_dir,
    }
    print(json.dumps(compact, indent=2, sort_keys=True))
    raise SystemExit(0 if result.report["is_ready"] else 1)


if __name__ == "__main__":
    main()
