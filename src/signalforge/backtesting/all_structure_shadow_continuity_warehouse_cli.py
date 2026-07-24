from __future__ import annotations

import argparse
from pathlib import Path

from signalforge.backtesting.all_structure_shadow_continuity_warehouse import run_build


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--memory-limit", default="8GB")
    parser.add_argument("--batch-size", type=int, default=50_000)
    args = parser.parse_args()

    summary = run_build(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
        threads=args.threads,
        memory_limit=args.memory_limit,
        batch_size=args.batch_size,
    )
    return 0 if summary["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
