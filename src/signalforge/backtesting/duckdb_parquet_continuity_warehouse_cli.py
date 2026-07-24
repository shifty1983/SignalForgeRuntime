from __future__ import annotations

import argparse
import json
from pathlib import Path

from signalforge.backtesting.duckdb_parquet_continuity_warehouse import (
    run_build_and_benchmark,
    run_fast_validation,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build/validate the DuckDB-Parquet SignalForge continuity warehouse."
    )
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir")
    parser.add_argument(
        "--mode",
        choices=("build-and-benchmark", "validate-current"),
        default="build-and-benchmark",
    )
    parser.add_argument("--warehouse-database")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.mode == "validate-current":
        if not args.warehouse_database:
            raise SystemExit("--warehouse-database is required for validate-current")
        result = run_fast_validation(warehouse_database=Path(args.warehouse_database))
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    if not args.output_dir:
        raise SystemExit("--output-dir is required for build-and-benchmark")
    summary = run_build_and_benchmark(
        repo_root=Path(args.repo_root), output_dir=Path(args.output_dir)
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    marker_path = Path(args.output_dir) / "signalforge_continuity_warehouse_python_success.json"
    if summary.get("is_ready") and int(summary.get("blocker_count", 1)) == 0:
        marker_path.write_text(
            json.dumps(
                {
                    "artifact_type": "signalforge_continuity_warehouse_python_success",
                    "is_ready": True,
                    "blocker_count": 0,
                    "summary_path": str(
                        Path(args.output_dir)
                        / "signalforge_duckdb_parquet_continuity_warehouse_summary.json"
                    ),
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
