from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.all_rule_compliant_structure_universe_control_reconciliation import run_reconciliation


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    summary = run_reconciliation(repo_root=Path(args.repo_root), output_dir=Path(args.output_dir))
    print(json.dumps(summary, indent=2, sort_keys=True, default=str), flush=True)
    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
