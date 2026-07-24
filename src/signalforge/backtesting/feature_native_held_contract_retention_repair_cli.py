from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.feature_native_held_contract_retention_repair import (
    build_feature_native_held_contract_retention_repair,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--maximum-forward-days", type=int, default=10)
    parser.add_argument("--observability-recovery-extension-days", type=int, default=5)
    parser.add_argument("--minimum-risk-capital-dollars", type=float, default=1.0)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    summary = build_feature_native_held_contract_retention_repair(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
        maximum_forward_days=args.maximum_forward_days,
        observability_recovery_extension_days=args.observability_recovery_extension_days,
        minimum_risk_capital_dollars=args.minimum_risk_capital_dollars,
    )
    print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
