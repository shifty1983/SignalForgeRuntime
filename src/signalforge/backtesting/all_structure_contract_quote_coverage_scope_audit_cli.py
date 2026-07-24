from __future__ import annotations

import argparse
from pathlib import Path

from signalforge.backtesting.all_structure_contract_quote_coverage_scope_audit import run_audit


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--memory-limit", default="8GB")
    parser.add_argument("--sample-limit", type=int, default=500)
    args = parser.parse_args()

    summary = run_audit(
        repo_root=Path(args.repo_root),
        output_dir=Path(args.output_dir),
        threads=args.threads,
        memory_limit=args.memory_limit,
        sample_limit=args.sample_limit,
    )
    print("")
    print("--- all-structure contract quote coverage scope audit compact ---")
    print(f"is_ready: {summary['is_ready']}")
    print(f"blocker_count: {summary['blocker_count']}")
    print(f"dominant_assessment: {summary['assessment']['dominant_assessment']}")
    print(f"contract_key_recoverable: {summary['metrics']['missing_contract_key_recoverable_structure_count']:,}")
    print(f"missing_no_complete_identity_history: {summary['metrics']['missing_no_complete_identity_history_structure_count']:,}")
    print(f"control_identity_coverage: {summary['metrics']['control_complete_identity_history_fraction']:.6f}")
    print(f"alternative_identity_coverage: {summary['metrics']['alternative_complete_identity_history_fraction']:.6f}")
    print(f"training_authorized: {summary['training_authorized']}")
    print(f"recommended_next_action: {summary['recommended_next_action']}")
    return 0 if summary["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
