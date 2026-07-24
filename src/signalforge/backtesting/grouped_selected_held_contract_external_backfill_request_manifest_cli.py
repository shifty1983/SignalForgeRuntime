from __future__ import annotations

import argparse
from pathlib import Path

from signalforge.backtesting.grouped_selected_held_contract_external_backfill_request_manifest import (
    run_manifest,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    summary = run_manifest(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
    )
    return 0 if summary["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
