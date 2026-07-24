from __future__ import annotations

"""CLI adapter for the core expectancy feature-ablation engine."""

import argparse
import json

from signalforge.engines.strategy_selection.expectancy_feature_ablation import (
    MODEL_ORDER,
    build_expectancy_feature_ablation,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Compare eight availability-safe walk-forward expectancy "
            "feature models on one fixed historical outcome universe."
        )
    )
    parser.add_argument(
        "--decision-rows",
        required=True,
        help=(
            "Path to bounded historical quote-outcome JSONL rows."
        ),
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory for ablation artifacts.",
    )
    parser.add_argument(
        "--minimum-sample-count",
        type=int,
        default=20,
    )

    args = parser.parse_args()

    summary = build_expectancy_feature_ablation(
        decision_rows_path=args.decision_rows,
        output_dir=args.output_dir,
        minimum_sample_count=(
            args.minimum_sample_count
        ),
    )

    compact = {
        "is_ready": summary.get("is_ready"),
        "blockers": summary.get("blockers"),
        "warnings": summary.get("warnings"),
        "input_row_count": summary.get(
            "input_row_count"
        ),
        "output_model_row_count": summary.get(
            "output_model_row_count"
        ),
        "training_pool": summary.get(
            "training_pool"
        ),
        "feature_completeness": summary.get(
            "feature_completeness"
        ),
        "leakage_checks": summary.get(
            "leakage_checks"
        ),
        "common_sample_sufficient_row_count": (
            summary.get("common_comparisons", {}).get(
                "common_sample_sufficient_row_count"
            )
        ),
        "common_feature_exact_row_count": (
            summary.get("common_comparisons", {}).get(
                "common_feature_exact_row_count"
            )
        ),
        "model_positive_candidate_average_return": {
            model: (
                summary.get(
                    "model_summaries",
                    {},
                )
                .get(model, {})
                .get(
                    "positive_candidate",
                    {},
                )
                .get("average_return")
            )
            for model in MODEL_ORDER
        },
        "summary_path": (
            summary.get("paths", {}).get(
                "summary_path"
            )
        ),
    }

    print(
        json.dumps(
            compact,
            indent=2,
            sort_keys=True,
            default=str,
        )
    )

    return 0 if summary.get("is_ready") else 1


if __name__ == "__main__":
    raise SystemExit(main())
