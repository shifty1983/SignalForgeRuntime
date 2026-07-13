from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.engines.portfolio_construction.account_state import (
    account_state_input_template,
    build_from_path,
    write_json,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Validate and normalize a SignalForge account/open-position state "
            "snapshot for current-decision position sizing."
        )
    )
    parser.add_argument("--input", help="Path to account-state input JSON.")
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Output directory for the normalized account-state artifact.",
    )
    parser.add_argument(
        "--write-template",
        action="store_true",
        help="Write a manual paper-account input template and exit.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output_dir = Path(args.output_dir)

    if args.write_template:
        path = output_dir / "signalforge_account_state_input_template.json"
        write_json(path, account_state_input_template())
        print(json.dumps({"template_path": str(path), "is_ready": True}, indent=2))
        return 0

    if not args.input:
        raise SystemExit("--input is required unless --write-template is used")

    result = build_from_path(input_path=Path(args.input), output_dir=output_dir)
    print(json.dumps(result.summary, indent=2, sort_keys=True))
    return 0 if result.summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
