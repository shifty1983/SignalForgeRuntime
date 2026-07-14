from __future__ import annotations

import argparse
import json
from typing import Any

from signalforge.workflows.daily_core_decision import (
    DEFAULT_CONFIG_PATH,
    daily_core_status,
    prepare_daily_core_run,
    run_daily_core_decision,
)


ROLE_FLAGS = {
    "regime_source": "regime-source",
    "asset_behavior_source": "asset-behavior-source",
    "option_contract_features": "option-contract-features",
    "expectancy_training_rows": "expectancy-training-rows",
    "account_state": "account-state",
    "universe_config": "universe-config",
    "base_strategy_map": "base-strategy-map",
    "market_price_rows": "market-price-rows",
    "strategy_policy": "strategy-policy",
}


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    parser.add_argument("--decision-date", required=True)
    for role, flag in ROLE_FLAGS.items():
        parser.add_argument(f"--{flag}", dest=role)


def _overrides(args: argparse.Namespace) -> dict[str, str | None]:
    return {role: getattr(args, role, None) for role in ROLE_FLAGS}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Prepare, run, or inspect the forward-safe SignalForge daily core "
            "decision workflow."
        )
    )
    subparsers = parser.add_subparsers(dest="action", required=True)

    prepare = subparsers.add_parser(
        "prepare",
        help="Resolve and validate current-date workflow inputs without running engines.",
    )
    _add_common(prepare)

    run = subparsers.add_parser(
        "run",
        help="Prepare inputs and run the current-date core decision workflow.",
    )
    _add_common(run)

    status = subparsers.add_parser(
        "status",
        help="Show the latest daily-core closure status.",
    )
    status.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        if args.action == "prepare":
            result: dict[str, Any] = prepare_daily_core_run(
                decision_date=args.decision_date,
                config_path=args.config,
                input_overrides=_overrides(args),
            ).report
        elif args.action == "run":
            result = run_daily_core_decision(
                decision_date=args.decision_date,
                config_path=args.config,
                input_overrides=_overrides(args),
            )
        else:
            result = daily_core_status(config_path=args.config)
    except Exception as exc:
        result = {
            "artifact_type": "signalforge_daily_core_cli_error",
            "is_ready": False,
            "readiness_state": "daily_core_cli_failed",
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1

    print(json.dumps(result, indent=2, sort_keys=True, default=str))
    return 0 if result.get("is_ready") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
