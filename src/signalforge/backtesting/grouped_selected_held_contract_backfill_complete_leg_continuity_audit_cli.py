from __future__ import annotations

import argparse
from pathlib import Path

from signalforge.backtesting.grouped_selected_held_contract_backfill_complete_leg_continuity_audit import (
    run_audit,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--delivery-path", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--memory-limit", default="8GB")
    args = parser.parse_args()

    summary = run_audit(
        repo_root=Path(args.repo_root),
        delivery_path=Path(args.delivery_path),
        output_dir=Path(args.output_dir),
        threads=args.threads,
        memory_limit=args.memory_limit,
    )
    return 0 if summary["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
