from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.policy_aware_expectancy_contract_validation import (
    build_contract_validation,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    summary = build_contract_validation(args.output_dir)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
