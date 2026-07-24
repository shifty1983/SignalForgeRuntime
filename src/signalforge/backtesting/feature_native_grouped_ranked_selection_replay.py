from __future__ import annotations

# _FEATURE_NATIVE_GROUPED_RANKED_SELECTION_REPLAY_V1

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

from signalforge.engines.strategy_selection.grouped_ranked_selection import (
    HISTORICAL_REPLAY_MODE,
    build_grouped_ranked_strategy_selection,
)
from signalforge.engines.strategy_selection.selection_decision import (
    _confidence_adjusted_selection_score,
    _is_selectable,
)

SCHEMA_VERSION = "signalforge_feature_native_grouped_ranked_selection_replay.v1"


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def date_text(value: Any) -> str:
    text = clean(value)
    return text[:10] if len(text) >= 10 else ""


def row_id(row: Mapping[str, Any]) -> str:
    return clean(
        row.get("quote_outcome_id")
        or row.get("source_leg_selection_id")
        or row.get("leg_selection_id")
    )


def group_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return (
        date_text(row.get("decision_date") or row.get("date")),
        clean(row.get("symbol")).upper(),
    )


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Expected object at {path}:{line_number}")
            yield value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            dict(value),
            indent=2,
            sort_keys=True,
            default=str,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    dict(row),
                    sort_keys=True,
                    default=str,
                    allow_nan=False,
                )
                + "\n"
            )


def write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    fields: Sequence[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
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
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class ReturnStats:
    count: int = 0
    win_count: int = 0
    total_return: float = 0.0
    gross_profit: float = 0.0
    gross_loss_abs: float = 0.0
    returns: list[float] = field(default_factory=list)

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
        infinite = False
        if self.gross_loss_abs > 0:
            profit_factor = self.gross_profit / self.gross_loss_abs
        elif self.gross_profit > 0:
            infinite = True

        return {
            "count": self.count,
            "average_return": self.total_return / self.count,
            "median_return": statistics.median(self.returns),
            "win_rate": self.win_count / self.count,
            "gross_profit": self.gross_profit,
            "gross_loss_abs": self.gross_loss_abs,
            "profit_factor": profit_factor,
            "profit_factor_is_infinite": infinite,
            "min_return": min(self.returns),
            "max_return": max(self.returns),
        }


def selectable_without_outcome(
    row: Mapping[str, Any],
    minimum_sample_count: int,
) -> bool:
    selectable, _ = _is_selectable(
        row,
        minimum_sample_count=minimum_sample_count,
        allowed_construction_qualities=(),
    )
    return selectable


def build_feature_native_grouped_ranked_selection_replay(
    *,
    expectancy_rows_path: Path,
    output_dir: Path,
    minimum_sample_count: int = 20,
    enforce_production_contract: bool = True,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    selection_rows_path = output_dir / "signalforge_feature_native_grouped_ranked_selection_rows.jsonl"
    selected_rows_path = output_dir / "signalforge_feature_native_grouped_ranked_selected_rows.jsonl"
    no_trade_rows_path = output_dir / "signalforge_feature_native_grouped_ranked_no_trade_rows.jsonl"
    selected_sample_path = output_dir / "signalforge_feature_native_grouped_ranked_selected_sample.jsonl"
    control_evaluation_path = output_dir / "signalforge_feature_native_grouped_ranked_control_evaluation.csv"
    strategy_evaluation_path = output_dir / "signalforge_feature_native_grouped_ranked_strategy_evaluation.csv"
    strategy_horizon_evaluation_path = output_dir / "signalforge_feature_native_grouped_ranked_strategy_horizon_evaluation.csv"
    year_evaluation_path = output_dir / "signalforge_feature_native_grouped_ranked_year_evaluation.csv"
    selected_scope_counts_path = output_dir / "signalforge_feature_native_grouped_ranked_scope_counts.csv"
    summary_path = output_dir / "signalforge_feature_native_grouped_ranked_selection_summary.json"

    rows: list[dict[str, Any]] = []
    ids: set[str] = set()
    duplicate_id_count = 0
    decision_groups: set[tuple[str, str]] = set()
    invalid_group_count = 0
    complete_count = 0
    partial_count = 0
    strategy_counts: Counter[str] = Counter()
    horizon_counts: Counter[int] = Counter()
    leakage_count = 0
    invalid_confidence_score_count = 0
    all_complete_stats = ReturnStats()
    positive_complete_stats = ReturnStats()

    for raw in read_jsonl(expectancy_rows_path):
        row = dict(raw)
        identifier = row_id(row)
        if identifier in ids:
            duplicate_id_count += 1
        ids.add(identifier)

        key = group_key(row)
        if not all(key):
            invalid_group_count += 1
        else:
            decision_groups.add(key)

        strategy = clean(row.get("strategy"))
        strategy_counts[strategy] += 1
        try:
            horizon = int(row.get("holding_period_days"))
        except (TypeError, ValueError):
            horizon = 0
        horizon_counts[horizon] += 1

        if (
            row.get("uses_current_row_outcome") is True
            or row.get("uses_future_rows") is True
        ):
            leakage_count += 1

        confidence_score = _confidence_adjusted_selection_score(row)
        row["selection_confidence_adjusted_score"] = confidence_score
        if not math.isfinite(float(confidence_score)):
            invalid_confidence_score_count += 1

        complete = clean(row.get("data_state")) == "complete"
        realized_return = number(row.get("strategy_adjusted_return"))
        if complete:
            complete_count += 1
            if realized_return is not None:
                all_complete_stats.add(realized_return)
                if selectable_without_outcome(row, minimum_sample_count):
                    positive_complete_stats.add(realized_return)
        else:
            partial_count += 1

        rows.append(row)

    decision_group_rows = [
        {
            "decision_date": key[0],
            "date": key[0],
            "symbol": key[1],
            "decision_row_id": f"{key[1]}|{key[0]}",
        }
        for key in sorted(decision_groups)
    ]

    selection_rows, core_summary = build_grouped_ranked_strategy_selection(
        expectancy_rows=rows,
        decision_groups=decision_group_rows,
        minimum_sample_count=minimum_sample_count,
        allowed_construction_qualities=(),
        mode=HISTORICAL_REPLAY_MODE,
    )

    output_group_keys: set[tuple[str, str]] = set()
    duplicate_output_group_count = 0
    selected_rows: list[dict[str, Any]] = []
    no_trade_rows: list[dict[str, Any]] = []
    selected_sample: list[dict[str, Any]] = []
    selected_complete_stats = ReturnStats()
    selected_partial_count = 0
    selected_strategy_counts: Counter[str] = Counter()
    selected_horizon_counts: Counter[int] = Counter()
    selected_map_status_counts: Counter[str] = Counter()
    selected_scope_counts: Counter[str] = Counter()
    selected_state_counts: Counter[str] = Counter()
    selected_year_stats: dict[str, ReturnStats] = defaultdict(ReturnStats)
    selected_strategy_stats: dict[str, ReturnStats] = defaultdict(ReturnStats)
    selected_strategy_horizon_stats: dict[str, ReturnStats] = defaultdict(ReturnStats)
    selection_current_outcome_dependency_count = 0
    selection_future_dependency_count = 0

    for selection in selection_rows:
        key = group_key(selection)
        if key in output_group_keys:
            duplicate_output_group_count += 1
        output_group_keys.add(key)

        if selection.get("selection_state") != "selected":
            no_trade_rows.append(selection)
            continue

        selected_rows.append(selection)
        source = selection.get("source_candidate") or {}
        strategy = clean(selection.get("selected_strategy"))
        selected_strategy_counts[strategy] += 1
        try:
            horizon = int(selection.get("selected_holding_period_days"))
        except (TypeError, ValueError):
            horizon = 0
        selected_horizon_counts[horizon] += 1
        selected_map_status_counts[clean(source.get("strategy_map_status"))] += 1
        selected_scope_counts[clean(selection.get("selected_expectancy_scope"))] += 1
        selected_state_counts[clean(selection.get("selected_expectancy_state"))] += 1

        if selection.get("selection_uses_current_row_outcome") is True:
            selection_current_outcome_dependency_count += 1
        if selection.get("selection_uses_future_rows") is True:
            selection_future_dependency_count += 1

        complete = clean(source.get("data_state")) == "complete"
        realized_return = number(source.get("strategy_adjusted_return"))
        if complete and realized_return is not None:
            selected_complete_stats.add(realized_return)
            selected_strategy_stats[strategy].add(realized_return)
            strategy_horizon = strategy + "__holding_" + str(horizon)
            selected_strategy_horizon_stats[strategy_horizon].add(realized_return)
            year = date_text(source.get("decision_date") or source.get("date"))[:4]
            selected_year_stats[year].add(realized_return)
        else:
            selected_partial_count += 1

        if len(selected_sample) < 200:
            selected_sample.append(selection)

    write_jsonl(selection_rows_path, selection_rows)
    write_jsonl(selected_rows_path, selected_rows)
    write_jsonl(no_trade_rows_path, no_trade_rows)
    write_jsonl(selected_sample_path, selected_sample)

    metric_fields = (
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
    control_rows = [
        {"cohort": "all_complete_candidates", **all_complete_stats.metrics()},
        {
            "cohort": "all_positive_selectable_complete_candidates",
            **positive_complete_stats.metrics(),
        },
        {
            "cohort": "grouped_ranked_selected_complete_candidates",
            **selected_complete_stats.metrics(),
        },
    ]
    write_csv(control_evaluation_path, control_rows, ("cohort", *metric_fields))

    strategy_rows = [
        {"strategy": key, **stats.metrics()}
        for key, stats in sorted(selected_strategy_stats.items())
    ]
    write_csv(strategy_evaluation_path, strategy_rows, ("strategy", *metric_fields))

    strategy_horizon_rows = [
        {"strategy_horizon": key, **stats.metrics()}
        for key, stats in sorted(selected_strategy_horizon_stats.items())
    ]
    write_csv(
        strategy_horizon_evaluation_path,
        strategy_horizon_rows,
        ("strategy_horizon", *metric_fields),
    )

    year_rows = [
        {"decision_year": key, **stats.metrics()}
        for key, stats in sorted(selected_year_stats.items())
    ]
    write_csv(year_evaluation_path, year_rows, ("decision_year", *metric_fields))

    scope_rows = [
        {"expectancy_scope": key, "selected_row_count": value}
        for key, value in sorted(selected_scope_counts.items())
    ]
    write_csv(
        selected_scope_counts_path,
        scope_rows,
        ("expectancy_scope", "selected_row_count"),
    )

    selected_metrics = selected_complete_stats.metrics()
    positive_metrics = positive_complete_stats.metrics()
    all_metrics = all_complete_stats.metrics()

    def outperforms(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
        return bool(
            left["count"]
            and left["average_return"] is not None
            and right["average_return"] is not None
            and left["average_return"] > right["average_return"]
            and left["profit_factor"] is not None
            and right["profit_factor"] is not None
            and left["profit_factor"] > right["profit_factor"]
        )

    blockers: list[str] = []

    if enforce_production_contract:
        if len(rows) != 77470:
            blockers.append("input_row_count_not_77470")
        if complete_count != 65517:
            blockers.append("complete_input_count_not_65517")
        if partial_count != 11953:
            blockers.append("partial_input_count_not_11953")
        if len(strategy_counts) != 10:
            blockers.append("input_strategy_count_not_10")
        if set(horizon_counts) != {5, 10, 21, 45}:
            blockers.append("holding_period_set_not_5_10_21_45")

    if duplicate_id_count:
        blockers.append("duplicate_expectancy_row_ids")
    if invalid_group_count:
        blockers.append("invalid_symbol_date_group_keys")
    if leakage_count:
        blockers.append("input_expectancy_leakage_flags_present")
    if invalid_confidence_score_count:
        blockers.append("invalid_confidence_adjusted_scores")
    if not core_summary["is_ready"]:
        blockers.extend(["core_" + reason for reason in core_summary["blockers"]])
    if len(selection_rows) != len(decision_groups):
        blockers.append("selection_output_group_count_mismatch")
    if duplicate_output_group_count:
        blockers.append("duplicate_symbol_date_selection_rows")
    if len(output_group_keys) != len(decision_groups):
        blockers.append("missing_symbol_date_selection_rows")
    if not selected_rows:
        blockers.append("no_grouped_ranked_selections")
    if len(selected_rows) + len(no_trade_rows) != len(selection_rows):
        blockers.append("selected_no_trade_partition_mismatch")
    if selection_current_outcome_dependency_count:
        blockers.append("selection_used_current_outcome")
    if selection_future_dependency_count:
        blockers.append("selection_used_future_rows")
    if selected_state_counts and set(selected_state_counts) != {
        "positive_expectancy_candidate"
    }:
        blockers.append("nonpositive_expectancy_row_selected")

    summary = {
        "adapter_type": "feature_native_grouped_ranked_selection_replay_builder",
        "artifact_type": "signalforge_feature_native_grouped_ranked_selection",
        "contract": "historical_strategy_selection_rows",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_expectancy_row_count": len(rows),
        "complete_input_row_count": complete_count,
        "partial_input_row_count": partial_count,
        "unique_input_row_id_count": len(ids),
        "duplicate_input_row_id_count": duplicate_id_count,
        "decision_group_count": len(decision_groups),
        "output_selection_row_count": len(selection_rows),
        "selected_row_count": len(selected_rows),
        "no_trade_row_count": len(no_trade_rows),
        "selection_coverage_rate": (
            len(selected_rows) / len(selection_rows)
            if selection_rows
            else 0.0
        ),
        "selected_complete_outcome_count": selected_complete_stats.count,
        "selected_partial_outcome_count": selected_partial_count,
        "selected_strategy_counts": dict(sorted(selected_strategy_counts.items())),
        "selected_holding_period_counts": {
            str(key): value for key, value in sorted(selected_horizon_counts.items())
        },
        "selected_map_status_counts": dict(
            sorted(selected_map_status_counts.items())
        ),
        "selected_expectancy_scope_counts": dict(
            sorted(selected_scope_counts.items())
        ),
        "selected_expectancy_state_counts": dict(
            sorted(selected_state_counts.items())
        ),
        "blocked_reason_counts": core_summary["blocked_reason_counts"],
        "selection_policy": {
            "group_key": "one_row_per_symbol_per_decision_date",
            "minimum_sample_count": minimum_sample_count,
            "eligibility_owner": (
                "signalforge.engines.strategy_selection."
                "selection_decision._is_selectable"
            ),
            "ranking_owner": (
                "signalforge.engines.strategy_selection."
                "selection_decision._rank_tuple"
            ),
            "grouping_owner": (
                "signalforge.engines.strategy_selection."
                "grouped_ranked_selection."
                "build_grouped_ranked_strategy_selection"
            ),
            "primary_rank": (
                "prior_average_return_per_holding_day_adjusted_"
                "for_sample_depth_and_scope_specificity"
            ),
            "map_status_rank_preference": False,
            "uses_realized_outcome_for_selection": False,
            "uses_current_row_outcome": False,
            "uses_future_rows": False,
            "requires_manual_approval": True,
            "trade_authorization": "not_authorized_by_strategy_selection",
        },
        "walk_forward_evaluation": {
            "all_complete_candidate_metrics": all_metrics,
            "positive_selectable_complete_candidate_metrics": positive_metrics,
            "selected_complete_candidate_metrics": selected_metrics,
            "selected_outperforms_all_complete": outperforms(
                selected_metrics, all_metrics
            ),
            "selected_outperforms_positive_complete": outperforms(
                selected_metrics, positive_metrics
            ),
            "economic_results_are_structural_blockers": False,
        },
        "core_summary": core_summary,
        "recommended_next_action": (
            "review_grouped_ranked_selection_and_build_selected_trade_sequence"
            if not blockers
            else "resolve_grouped_ranked_selection_blockers"
        ),
        "paths": {
            "selection_rows_path": str(selection_rows_path),
            "selected_rows_path": str(selected_rows_path),
            "no_trade_rows_path": str(no_trade_rows_path),
            "selected_sample_path": str(selected_sample_path),
            "control_evaluation_path": str(control_evaluation_path),
            "strategy_evaluation_path": str(strategy_evaluation_path),
            "strategy_horizon_evaluation_path": str(
                strategy_horizon_evaluation_path
            ),
            "year_evaluation_path": str(year_evaluation_path),
            "selected_scope_counts_path": str(selected_scope_counts_path),
            "summary_path": str(summary_path),
        },
        "inputs": {
            "expectancy_rows_path": str(expectancy_rows_path),
            "expectancy_rows_sha256": sha256(expectancy_rows_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }

    write_json(summary_path, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expectancy-rows", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--minimum-sample-count", type=int, default=20)
    args = parser.parse_args()

    summary = build_feature_native_grouped_ranked_selection_replay(
        expectancy_rows_path=args.expectancy_rows.resolve(),
        output_dir=args.output_dir.resolve(),
        minimum_sample_count=args.minimum_sample_count,
        enforce_production_contract=True,
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
