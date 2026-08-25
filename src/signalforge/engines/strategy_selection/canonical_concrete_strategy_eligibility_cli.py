from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .canonical_concrete_strategy_eligibility import (
    build_canonical_concrete_strategy_eligibility,
    describe_engine_contract,
)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--describe-contract", action="store_true")
    p.add_argument("--input-json", type=Path)
    p.add_argument("--output-json", type=Path)
    p.add_argument("--allow-missing-data-gate", action="store_true")
    args = p.parse_args()
    if args.describe_contract:
        result = describe_engine_contract()
    elif args.input_json:
        result = build_canonical_concrete_strategy_eligibility(
            _read(args.input_json),
            strict_data_gate=not args.allow_missing_data_gate,
        )
    else:
        p.error("choose --describe-contract or --input-json")
    text = json.dumps(result, indent=2, sort_keys=True, default=str)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
