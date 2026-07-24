from __future__ import annotations

# _FEATURE_NATIVE_WALK_FORWARD_EXPECTANCY_REPLAY_V1

import argparse
import csv
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from signalforge.engines.strategy_selection.feature_native_expectancy import (
    build_feature_native_walk_forward_expectancy,
    clean,
    compact_expectancy_row,
    number,
)


SCHEMA_VERSION = (
    "signalforge_feature_native_walk_forward_expectancy_replay.v1.1"
)


def read_jsonl(
    path: Path,
) -> Iterable[dict[str, Any]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(
            handle,
            start=1,
        ):
            if not line.strip():
                continue

            value = json.loads(line)

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected object at "
                    f"{path}:{line_number}"
                )

            yield value


def write_json(
    path: Path,
    value: Mapping[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
    path.write_text(
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )


def write_csv(
    path: Path,
    rows: Sequence[
        Mapping[str, Any]
    ],
    fields: Sequence[str],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(fields),
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for block in iter(
            lambda: handle.read(
                1024 * 1024
            ),
            b"",
        ):
            digest.update(block)

    return digest.hexdigest()


@dataclass
class EvaluationStats:
    count: int = 0
    win_count: int = 0
    total_return: float = 0.0
    gross_profit: float = 0.0
    gross_loss_abs: float = 0.0
    returns: list[float] = field(
        default_factory=list
    )

    def add(self, value: float) -> None:
        self.count += 1
        self.total_return += value
        self.returns.append(value)

        if value > 0:
            self.win_count += 1
            self.gross_profit += value
        elif value < 0:
            self.gross_loss_abs += abs(value)

    def metrics(self) -> dict[str, Any]:
        if not self.count:
            return {
                "count": 0,
                "average_return": None,
                "median_return": None,
                "win_rate": None,
                "gross_profit": None,
                "gross_loss_abs": None,
                "profit_factor": None,
                "profit_factor_is_infinite": False,
                "min_return": None,
                "max_return": None,
            }

        profit_factor = None
        profit_factor_is_infinite = False

        if self.gross_loss_abs > 0:
            profit_factor = (
                self.gross_profit
                / self.gross_loss_abs
            )
        elif self.gross_profit > 0:
            profit_factor_is_infinite = True

        return {
            "count": self.count,
            "average_return": (
                self.total_return / self.count
            ),
            "median_return": (
                statistics.median(self.returns)
            ),
            "win_rate": (
                self.win_count / self.count
            ),
            "gross_profit": (
                self.gross_profit
            ),
            "gross_loss_abs": (
                self.gross_loss_abs
            ),
            "profit_factor": (
                profit_factor
            ),
            "profit_factor_is_infinite": (
                profit_factor_is_infinite
            ),
            "min_return": min(
                self.returns
            ),
            "max_return": max(
                self.returns
            ),
        }


def group_rows(
    groups: Mapping[
        str,
        EvaluationStats,
    ],
    key_name: str,
) -> list[dict[str, Any]]:
    rows = []

    for key, stats in sorted(
        groups.items()
    ):
        rows.append(
            {
                key_name: key,
                **stats.metrics(),
            }
        )

    return rows


def build_feature_native_walk_forward_expectancy_replay(
    *,
    outcome_rows_path: Path,
    output_dir: Path,
    minimum_sample_count: int = 20,
    enforce_production_contract: bool = True,
) -> dict[str, Any]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    rows_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_rows.jsonl"
    )
    complete_sample_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_complete_sample.jsonl"
    )
    partial_sample_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_partial_sample.jsonl"
    )
    state_evaluation_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_state_evaluation.csv"
    )
    map_status_evaluation_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_map_status_evaluation.csv"
    )
    strategy_evaluation_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_strategy_evaluation.csv"
    )
    strategy_horizon_evaluation_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_strategy_horizon_evaluation.csv"
    )
    scope_counts_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_scope_counts.csv"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_walk_forward_expectancy_summary.json"
    )

    compact_rows: list[
        dict[str, Any]
    ] = []
    input_row_count = 0
    complete_input_count = 0
    partial_input_count = 0
    input_strategy_counts: Counter[
        str
    ] = Counter()
    input_horizon_counts: Counter[
        int
    ] = Counter()

    for row in read_jsonl(
        outcome_rows_path
    ):
        input_row_count += 1
        compact = compact_expectancy_row(
            row
        )
        compact_rows.append(compact)
        input_strategy_counts[
            clean(row.get("strategy"))
        ] += 1

        try:
            horizon = int(
                row.get(
                    "holding_period_days"
                )
            )
        except (TypeError, ValueError):
            horizon = 0

        input_horizon_counts[
            horizon
        ] += 1

        if (
            clean(
                row.get("data_state")
            )
            == "complete"
        ):
            complete_input_count += 1
        else:
            partial_input_count += 1

    scores, core_summary = (
        build_feature_native_walk_forward_expectancy(
            compact_rows,
            minimum_sample_count=minimum_sample_count,
        )
    )

    output_row_count = 0
    missing_score_count = 0
    duplicate_output_id_count = 0
    output_ids: set[str] = set()
    complete_output_count = 0
    partial_output_count = 0
    state_groups: dict[
        str,
        EvaluationStats,
    ] = defaultdict(
        EvaluationStats
    )
    map_status_groups: dict[
        str,
        EvaluationStats,
    ] = defaultdict(
        EvaluationStats
    )
    strategy_groups: dict[
        str,
        EvaluationStats,
    ] = defaultdict(
        EvaluationStats
    )
    strategy_horizon_groups: dict[
        str,
        EvaluationStats,
    ] = defaultdict(
        EvaluationStats
    )
    scope_counts: Counter[
        str
    ] = Counter()
    complete_sample: list[
        dict[str, Any]
    ] = []
    partial_sample: list[
        dict[str, Any]
    ] = []

    with rows_path.open(
        "w",
        encoding="utf-8",
    ) as output_handle:
        for row in read_jsonl(
            outcome_rows_path
        ):
            compact = compact_expectancy_row(
                row
            )
            row_id = clean(
                compact.get("row_id")
            )
            score = scores.get(row_id)

            if score is None:
                missing_score_count += 1
                continue

            if row_id in output_ids:
                duplicate_output_id_count += 1

            output_ids.add(row_id)
            enriched = dict(row)
            enriched.update(score)
            output_handle.write(
                json.dumps(
                    enriched,
                    sort_keys=True,
                    default=str,
                )
                + "\n"
            )
            output_row_count += 1
            scope_counts[
                clean(
                    score.get(
                        "expectancy_scope"
                    )
                )
            ] += 1
            is_complete = (
                clean(
                    row.get("data_state")
                )
                == "complete"
            )

            if is_complete:
                complete_output_count += 1
                realized_return = number(
                    row.get(
                        "strategy_adjusted_return"
                    )
                )

                if realized_return is not None:
                    state_groups[
                        clean(
                            score.get(
                                "expectancy_state"
                            )
                        )
                    ].add(
                        realized_return
                    )
                    map_status_groups[
                        clean(
                            row.get(
                                "strategy_map_status"
                            )
                        )
                    ].add(
                        realized_return
                    )
                    strategy = clean(
                        row.get("strategy")
                    )
                    strategy_groups[
                        strategy
                    ].add(
                        realized_return
                    )
                    strategy_horizon_groups[
                        (
                            strategy
                            + "__holding_"
                            + str(
                                row.get(
                                    "holding_period_days"
                                )
                            )
                        )
                    ].add(
                        realized_return
                    )

                if len(
                    complete_sample
                ) < 200:
                    complete_sample.append(
                        enriched
                    )
            else:
                partial_output_count += 1

                if len(
                    partial_sample
                ) < 200:
                    partial_sample.append(
                        enriched
                    )

    complete_sample_path.write_text(
        "".join(
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in complete_sample
        ),
        encoding="utf-8",
    )
    partial_sample_path.write_text(
        "".join(
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in partial_sample
        ),
        encoding="utf-8",
    )

    state_rows = group_rows(
        state_groups,
        "expectancy_state",
    )
    map_status_rows = group_rows(
        map_status_groups,
        "strategy_map_status",
    )
    strategy_rows = group_rows(
        strategy_groups,
        "strategy",
    )
    strategy_horizon_rows = group_rows(
        strategy_horizon_groups,
        "strategy_horizon",
    )
    scope_rows = [
        {
            "expectancy_scope": key,
            "row_count": value,
        }
        for key, value in sorted(
            scope_counts.items()
        )
    ]

    evaluation_fields = (
        "count",
        "average_return",
        "median_return",
        "win_rate",
        "gross_profit",
        "gross_loss_abs",
        "profit_factor",
        "profit_factor_is_infinite",
        "min_return",
        "max_return",
    )
    write_csv(
        state_evaluation_path,
        state_rows,
        (
            "expectancy_state",
            *evaluation_fields,
        ),
    )
    write_csv(
        map_status_evaluation_path,
        map_status_rows,
        (
            "strategy_map_status",
            *evaluation_fields,
        ),
    )
    write_csv(
        strategy_evaluation_path,
        strategy_rows,
        (
            "strategy",
            *evaluation_fields,
        ),
    )
    write_csv(
        strategy_horizon_evaluation_path,
        strategy_horizon_rows,
        (
            "strategy_horizon",
            *evaluation_fields,
        ),
    )
    write_csv(
        scope_counts_path,
        scope_rows,
        (
            "expectancy_scope",
            "row_count",
        ),
    )

    overall_stats = EvaluationStats()

    for stats in strategy_groups.values():
        for value in stats.returns:
            overall_stats.add(value)

    overall_metrics = (
        overall_stats.metrics()
    )
    positive_metrics = (
        state_groups[
            "positive_expectancy_candidate"
        ].metrics()
        if (
            "positive_expectancy_candidate"
            in state_groups
        )
        else EvaluationStats().metrics()
    )
    positive_outperforms_all = bool(
        positive_metrics["count"]
        and positive_metrics[
            "average_return"
        ]
        is not None
        and overall_metrics[
            "average_return"
        ]
        is not None
        and positive_metrics[
            "average_return"
        ]
        > overall_metrics[
            "average_return"
        ]
        and (
            positive_metrics[
                "profit_factor_is_infinite"
            ]
            or (
                positive_metrics[
                    "profit_factor"
                ]
                is not None
                and overall_metrics[
                    "profit_factor"
                ]
                is not None
                and positive_metrics[
                    "profit_factor"
                ]
                > overall_metrics[
                    "profit_factor"
                ]
            )
        )
    )

    blockers: list[str] = []

    if enforce_production_contract:
        if input_row_count != 77470:
            blockers.append(
                "input_row_count_not_77470"
            )

        if complete_input_count != 65517:
            blockers.append(
                "complete_input_count_not_65517"
            )

        if partial_input_count != 11953:
            blockers.append(
                "partial_input_count_not_11953"
            )

        if len(
            input_strategy_counts
        ) != 10:
            blockers.append(
                "input_strategy_count_not_10"
            )

        if set(
            input_horizon_counts
        ) != {
            5,
            10,
            21,
            45,
        }:
            blockers.append(
                "holding_period_set_not_5_10_21_45"
            )

    if not core_summary[
        "is_ready"
    ]:
        blockers.extend(
            [
                (
                    "core_"
                    + blocker
                )
                for blocker
                in core_summary[
                    "blockers"
                ]
            ]
        )

    if output_row_count != input_row_count:
        blockers.append(
            "output_input_row_count_mismatch"
        )

    if missing_score_count:
        blockers.append(
            "missing_expectancy_scores"
        )

    if duplicate_output_id_count:
        blockers.append(
            "duplicate_output_ids"
        )

    if (
        complete_output_count
        + partial_output_count
        != output_row_count
    ):
        blockers.append(
            "complete_partial_partition_mismatch"
        )

    summary = {
        "adapter_type": (
            "feature_native_walk_forward_expectancy_replay_builder"
        ),
        "artifact_type": (
            "signalforge_feature_native_walk_forward_expectancy"
        ),
        "contract": (
            "walk_forward_expectancy"
        ),
        "schema_version": (
            SCHEMA_VERSION
        ),
        "is_ready": not blockers,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "input_row_count": (
            input_row_count
        ),
        "output_row_count": (
            output_row_count
        ),
        "complete_input_row_count": (
            complete_input_count
        ),
        "partial_input_row_count": (
            partial_input_count
        ),
        "complete_output_row_count": (
            complete_output_count
        ),
        "partial_output_row_count": (
            partial_output_count
        ),
        "unique_output_id_count": len(
            output_ids
        ),
        "duplicate_output_id_count": (
            duplicate_output_id_count
        ),
        "missing_score_count": (
            missing_score_count
        ),
        "strategy_count": len(
            input_strategy_counts
        ),
        "holding_periods": sorted(
            input_horizon_counts
        ),
        "strategy_input_counts": dict(
            sorted(
                input_strategy_counts.items()
            )
        ),
        "holding_period_input_counts": {
            str(key): value
            for key, value
            in sorted(
                input_horizon_counts.items()
            )
        },
        "core_summary": (
            core_summary
        ),
        "walk_forward_evaluation": {
            "overall_complete_metrics": (
                overall_metrics
            ),
            "positive_expectancy_metrics": (
                positive_metrics
            ),
            "positive_expectancy_outperforms_all_complete": (
                positive_outperforms_all
            ),
            "evaluation_rule": (
                "current_row_outcome_used_only_after_prior_only_expectancy_score"
            ),
            "state_rows": state_rows,
            "map_status_rows": (
                map_status_rows
            ),
        },
        "architectural_changes": [
            "concrete_strategy_and_holding_period_are_primary_expectancy_key",
            "feature_native_asset_option_regime_score_signatures_replace_compressed_behavior_labels",
            "strategy_map_status_is_context_not_hard_filter",
            "only_complete_outcomes_enter_training",
            "partial_outcome_rows_receive_prior_only_scores_but_never_train",
            "outcome_availability_must_be_strictly_before_decision_date",
        ],
        "recommended_next_action": (
            "review_feature_native_expectancy_discrimination_before_grouped_ranked_selection"
        ),
        "paths": {
            "rows_path": str(
                rows_path
            ),
            "complete_sample_path": str(
                complete_sample_path
            ),
            "partial_sample_path": str(
                partial_sample_path
            ),
            "state_evaluation_path": str(
                state_evaluation_path
            ),
            "map_status_evaluation_path": str(
                map_status_evaluation_path
            ),
            "strategy_evaluation_path": str(
                strategy_evaluation_path
            ),
            "strategy_horizon_evaluation_path": str(
                strategy_horizon_evaluation_path
            ),
            "scope_counts_path": str(
                scope_counts_path
            ),
            "summary_path": str(
                summary_path
            ),
        },
        "inputs": {
            "outcome_rows_path": str(
                outcome_rows_path
            ),
            "outcome_rows_sha256": (
                sha256(
                    outcome_rows_path
                )
            ),
        },
        "source_modification_performed": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }

    write_json(
        summary_path,
        summary,
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--outcome-rows",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--minimum-sample-count",
        type=int,
        default=20,
    )
    args = parser.parse_args()

    summary = (
        build_feature_native_walk_forward_expectancy_replay(
            outcome_rows_path=(
                args.outcome_rows.resolve()
            ),
            output_dir=(
                args.output_dir.resolve()
            ),
            minimum_sample_count=(
                args.minimum_sample_count
            ),
            enforce_production_contract=True,
        )
    )
    print(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
        )
    )
    return 0 if summary[
        "is_ready"
    ] else 1


if __name__ == "__main__":
    raise SystemExit(main())
