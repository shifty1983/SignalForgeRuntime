from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .feature_native_strategy_family_eligibility_core import (
    build_feature_native_strategy_family_eligibility,
    describe_map_contract,
)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--describe-contract", action="store_true")
    parser.add_argument("--input-json", type=Path)
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--allow-missing-data-gate", action="store_true")
    args = parser.parse_args()

    if args.describe_contract:
        result = describe_map_contract()
    elif args.input_json:
        payload = _read_json(args.input_json)
        result = build_feature_native_strategy_family_eligibility(
            payload,
            strict_data_gate=not args.allow_missing_data_gate,
        )
    else:
        parser.error("choose --describe-contract or --input-json")

    text = json.dumps(result, indent=2, sort_keys=True, default=str)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
