from __future__ import annotations

# _FEATURE_NATIVE_WALK_FORWARD_EXPECTANCY_V1

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional


SCHEMA_VERSION = (
    "signalforge_feature_native_walk_forward_expectancy.v1"
)

SCOPE_ORDER = (
    "symbol_strategy_horizon_feature_signature",
    "symbol_strategy_horizon_map_status",
    "symbol_strategy_horizon",
    "strategy_horizon_feature_signature",
    "strategy_horizon_map_status",
    "strategy_horizon",
)


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None

    try:
        result = float(value)
    except (TypeError, ValueError):
        return None

    return result if math.isfinite(result) else None


def date_text(value: Any) -> str:
    text = clean(value)
    return text[:10] if len(text) >= 10 else ""


def parse_date(value: Any) -> Optional[datetime]:
    text = date_text(value)

    if not text:
        return None

    try:
        return datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None


def sign_bucket(value: Any) -> str:
    parsed = number(value)

    if parsed is None:
        return "missing"

    if parsed > 0:
        return "positive"

    if parsed < 0:
        return "negative"

    return "neutral"


def strategy_horizon_key(row: Mapping[str, Any]) -> str:
    strategy = clean(row.get("strategy"))

    try:
        horizon = int(row.get("holding_period_days"))
    except (TypeError, ValueError):
        horizon = 0

    return f"{strategy}__holding_{horizon}"


def feature_signature(row: Mapping[str, Any]) -> str:
    return "|".join(
        (
            f"asset_{sign_bucket(row.get('asset_thesis_score'))}",
            (
                "option_"
                + sign_bucket(
                    row.get("option_structure_score")
                )
            ),
            (
                "regime_"
                + sign_bucket(
                    row.get("regime_context_score")
                )
            ),
        )
    )


def scope_keys(
    row: Mapping[str, Any],
) -> list[tuple[str, tuple[str, ...]]]:
    symbol = clean(row.get("symbol")).upper()
    strategy_key = strategy_horizon_key(row)
    map_status = clean(
        row.get("strategy_map_status")
    ) or "missing"
    signature = feature_signature(row)

    return [
        (
            "symbol_strategy_horizon_feature_signature",
            (
                symbol,
                strategy_key,
                signature,
            ),
        ),
        (
            "symbol_strategy_horizon_map_status",
            (
                symbol,
                strategy_key,
                map_status,
            ),
        ),
        (
            "symbol_strategy_horizon",
            (
                symbol,
                strategy_key,
            ),
        ),
        (
            "strategy_horizon_feature_signature",
            (
                strategy_key,
                signature,
            ),
        ),
        (
            "strategy_horizon_map_status",
            (
                strategy_key,
                map_status,
            ),
        ),
        (
            "strategy_horizon",
            (strategy_key,),
        ),
    ]


@dataclass
class RunningStats:
    count: int = 0
    win_count: int = 0
    total_return: float = 0.0
    gross_profit: float = 0.0
    gross_loss_abs: float = 0.0
    returns: list[float] = field(
        default_factory=list
    )
    first_availability_date: Optional[str] = None
    last_availability_date: Optional[str] = None

    def add(
        self,
        value: float,
        availability_date: str,
    ) -> None:
        self.count += 1
        self.total_return += value
        self.returns.append(value)

        if value > 0:
            self.win_count += 1
            self.gross_profit += value
        elif value < 0:
            self.gross_loss_abs += abs(value)

        if (
            self.first_availability_date is None
            or availability_date
            < self.first_availability_date
        ):
            self.first_availability_date = (
                availability_date
            )

        if (
            self.last_availability_date is None
            or availability_date
            > self.last_availability_date
        ):
            self.last_availability_date = (
                availability_date
            )

    def metrics(self) -> dict[str, Any]:
        if not self.count:
            return {
                "expectancy_sample_count": 0,
                "expectancy_average_return": None,
                "expectancy_median_return": None,
                "expectancy_win_rate": None,
                "expectancy_gross_profit": None,
                "expectancy_gross_loss_abs": None,
                "expectancy_profit_factor": None,
                "expectancy_profit_factor_is_infinite": False,
                "expectancy_min_return": None,
                "expectancy_max_return": None,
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
            "expectancy_sample_count": self.count,
            "expectancy_average_return": (
                self.total_return / self.count
            ),
            "expectancy_median_return": (
                statistics.median(self.returns)
            ),
            "expectancy_win_rate": (
                self.win_count / self.count
            ),
            "expectancy_gross_profit": (
                self.gross_profit
            ),
            "expectancy_gross_loss_abs": (
                self.gross_loss_abs
            ),
            "expectancy_profit_factor": (
                profit_factor
            ),
            "expectancy_profit_factor_is_infinite": (
                profit_factor_is_infinite
            ),
            "expectancy_min_return": (
                min(self.returns)
            ),
            "expectancy_max_return": (
                max(self.returns)
            ),
        }


def classify_expectancy(
    metrics: Mapping[str, Any],
    minimum_sample_count: int,
) -> str:
    sample_count = int(
        metrics.get(
            "expectancy_sample_count"
        )
        or 0
    )

    if sample_count == 0:
        return "no_prior_sample"

    if sample_count < minimum_sample_count:
        return "sample_limited"

    average = number(
        metrics.get(
            "expectancy_average_return"
        )
    )
    median = number(
        metrics.get(
            "expectancy_median_return"
        )
    )
    win_rate = number(
        metrics.get(
            "expectancy_win_rate"
        )
    )
    profit_factor = number(
        metrics.get(
            "expectancy_profit_factor"
        )
    )
    profit_factor_is_infinite = bool(
        metrics.get(
            "expectancy_profit_factor_is_infinite"
        )
    )
    positive_profit_factor = bool(
        profit_factor_is_infinite
        or (
            profit_factor is not None
            and profit_factor > 1
        )
    )

    if (
        average is not None
        and average > 0
        and positive_profit_factor
        and (
            (median is not None and median > 0)
            or (
                win_rate is not None
                and win_rate >= 0.50
            )
        )
    ):
        return "positive_expectancy_candidate"

    if (
        average is not None
        and average < 0
        and profit_factor is not None
        and profit_factor < 1
        and (
            (median is not None and median < 0)
            or (
                win_rate is not None
                and win_rate < 0.50
            )
        )
    ):
        return "negative_expectancy_candidate"

    return "mixed_expectancy"


def compact_expectancy_row(
    row: Mapping[str, Any],
) -> dict[str, Any]:
    row_id = clean(
        row.get("quote_outcome_id")
        or row.get("source_leg_selection_id")
        or row.get("leg_selection_id")
    )
    decision_date = date_text(
        row.get("decision_date")
        or row.get("date")
    )
    availability_date = date_text(
        row.get("outcome_availability_date")
        or row.get("outcome_date")
    )
    realized_return = number(
        row.get("strategy_adjusted_return")
    )
    complete = (
        clean(row.get("data_state"))
        == "complete"
    )

    return {
        "row_id": row_id,
        "symbol": clean(
            row.get("symbol")
        ).upper(),
        "strategy": clean(
            row.get("strategy")
        ),
        "holding_period_days": (
            row.get("holding_period_days")
        ),
        "strategy_map_status": clean(
            row.get("strategy_map_status")
        ) or "missing",
        "asset_thesis_score": (
            row.get("asset_thesis_score")
        ),
        "option_structure_score": (
            row.get("option_structure_score")
        ),
        "regime_context_score": (
            row.get("regime_context_score")
        ),
        "economic_map_score": (
            row.get("economic_map_score")
        ),
        "decision_date": decision_date,
        "availability_date": availability_date,
        "realized_return": realized_return,
        "is_complete_training_row": bool(
            complete
            and row_id
            and decision_date
            and availability_date
            and realized_return is not None
        ),
    }


def _choose_scope(
    row: Mapping[str, Any],
    pools: Mapping[
        tuple[str, tuple[str, ...]],
        RunningStats,
    ],
    minimum_sample_count: int,
) -> tuple[
    str,
    tuple[str, ...],
    Optional[RunningStats],
]:
    candidates: list[
        tuple[
            int,
            str,
            tuple[str, ...],
            RunningStats,
        ]
    ] = []

    for order_index, (
        scope_name,
        key,
    ) in enumerate(scope_keys(row)):
        stats = pools.get(
            (scope_name, key)
        )

        if stats is None or stats.count == 0:
            continue

        candidates.append(
            (
                order_index,
                scope_name,
                key,
                stats,
            )
        )

        if stats.count >= minimum_sample_count:
            return scope_name, key, stats

    if not candidates:
        scope_name, key = scope_keys(row)[0]
        return scope_name, key, None

    _, scope_name, key, stats = max(
        candidates,
        key=lambda item: (
            item[3].count,
            -item[0],
        ),
    )
    return scope_name, key, stats


def build_feature_native_walk_forward_expectancy(
    compact_rows: Sequence[
        Mapping[str, Any]
    ],
    *,
    minimum_sample_count: int = 20,
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, Any],
]:
    if minimum_sample_count < 1:
        raise ValueError(
            "minimum_sample_count must be >= 1"
        )

    unique_ids: set[str] = set()
    duplicate_id_count = 0
    invalid_id_count = 0
    invalid_decision_date_count = 0
    missing_feature_component_counts: Counter[
        str
    ] = Counter()

    normalized_rows: list[
        dict[str, Any]
    ] = []

    for raw in compact_rows:
        row = dict(raw)
        row_id = clean(row.get("row_id"))

        if not row_id:
            invalid_id_count += 1
        elif row_id in unique_ids:
            duplicate_id_count += 1

        unique_ids.add(row_id)

        if not parse_date(
            row.get("decision_date")
        ):
            invalid_decision_date_count += 1

        for field_name in (
            "strategy_map_status",
            "asset_thesis_score",
            "option_structure_score",
            "regime_context_score",
        ):
            if row.get(field_name) in (
                None,
                "",
                "missing",
            ):
                missing_feature_component_counts[
                    field_name
                ] += 1

        normalized_rows.append(row)

    training_samples = [
        row
        for row in normalized_rows
        if row.get(
            "is_complete_training_row"
        )
    ]
    training_samples.sort(
        key=lambda row: (
            clean(row.get(
                "availability_date"
            )),
            clean(row.get(
                "decision_date"
            )),
            clean(row.get("row_id")),
        )
    )
    scoring_rows = sorted(
        normalized_rows,
        key=lambda row: (
            clean(row.get(
                "decision_date"
            ))
            or "9999-99-99",
            clean(row.get("symbol")),
            strategy_horizon_key(row),
            clean(row.get("row_id")),
        ),
    )

    pools: dict[
        tuple[str, tuple[str, ...]],
        RunningStats,
    ] = {}
    training_index = 0
    scores: dict[
        str,
        dict[str, Any],
    ] = {}
    state_counts: Counter[str] = Counter()
    scope_counts: Counter[str] = Counter()
    sample_count_counts: Counter[str] = Counter()
    map_status_counts: Counter[str] = Counter()
    signature_counts: Counter[str] = Counter()
    rows_using_current_outcome = 0
    rows_using_future_rows = 0
    rows_missing_training_window_end = 0

    for row in scoring_rows:
        current_date = clean(
            row.get("decision_date")
        )
        current_id = clean(
            row.get("row_id")
        )

        if not current_date:
            continue

        while (
            training_index
            < len(training_samples)
            and clean(
                training_samples[
                    training_index
                ].get("availability_date")
            )
            < current_date
        ):
            sample = training_samples[
                training_index
            ]

            if (
                clean(
                    sample.get(
                        "decision_date"
                    )
                )
                < current_date
            ):
                for scope_name, key in (
                    scope_keys(sample)
                ):
                    stats = pools.setdefault(
                        (
                            scope_name,
                            key,
                        ),
                        RunningStats(),
                    )
                    stats.add(
                        float(
                            sample[
                                "realized_return"
                            ]
                        ),
                        clean(
                            sample[
                                "availability_date"
                            ]
                        ),
                    )

            training_index += 1

        (
            scope_name,
            scope_key,
            stats,
        ) = _choose_scope(
            row,
            pools,
            minimum_sample_count,
        )
        metrics = (
            stats.metrics()
            if stats is not None
            else RunningStats().metrics()
        )
        state = classify_expectancy(
            metrics,
            minimum_sample_count,
        )
        training_start = (
            stats.first_availability_date
            if stats is not None
            else None
        )
        training_end = (
            stats.last_availability_date
            if stats is not None
            else None
        )
        uses_future = bool(
            training_end
            and training_end >= current_date
        )

        if uses_future:
            rows_using_future_rows += 1

        if not training_end:
            rows_missing_training_window_end += 1

        result = {
            "adapter_type": (
                "feature_native_walk_forward_expectancy_builder"
            ),
            "artifact_type": (
                "signalforge_feature_native_walk_forward_expectancy_row"
            ),
            "contract": (
                "walk_forward_expectancy"
            ),
            "expectancy_schema_version": (
                SCHEMA_VERSION
            ),
            "expectancy_state": state,
            "expectancy_scope": scope_name,
            "expectancy_scope_key": list(
                scope_key
            ),
            "expectancy_strategy_key": (
                strategy_horizon_key(row)
            ),
            "expectancy_feature_signature": (
                feature_signature(row)
            ),
            "expectancy_map_status": (
                row.get(
                    "strategy_map_status"
                )
            ),
            "expectancy_asset_sign": (
                sign_bucket(
                    row.get(
                        "asset_thesis_score"
                    )
                )
            ),
            "expectancy_option_sign": (
                sign_bucket(
                    row.get(
                        "option_structure_score"
                    )
                )
            ),
            "expectancy_regime_sign": (
                sign_bucket(
                    row.get(
                        "regime_context_score"
                    )
                )
            ),
            "expectancy_minimum_sample_count": (
                minimum_sample_count
            ),
            "training_window_start": (
                training_start
            ),
            "training_window_end": (
                training_end
            ),
            "uses_current_row_outcome": False,
            "uses_future_rows": uses_future,
            "is_sample_limited": (
                state == "sample_limited"
            ),
            **metrics,
        }

        if current_id in scores:
            rows_using_current_outcome += 1

        scores[current_id] = result
        state_counts[state] += 1
        scope_counts[scope_name] += 1
        sample_count_counts[
            str(
                metrics[
                    "expectancy_sample_count"
                ]
            )
        ] += 1
        map_status_counts[
            clean(
                row.get(
                    "strategy_map_status"
                )
            )
        ] += 1
        signature_counts[
            feature_signature(row)
        ] += 1

    blockers: list[str] = []

    if len(scores) != len(normalized_rows):
        blockers.append(
            "score_count_does_not_match_input"
        )

    if duplicate_id_count:
        blockers.append(
            "duplicate_quote_outcome_ids"
        )

    if invalid_id_count:
        blockers.append(
            "missing_quote_outcome_ids"
        )

    if invalid_decision_date_count:
        blockers.append(
            "invalid_decision_dates"
        )

    if any(
        missing_feature_component_counts.values()
    ):
        blockers.append(
            "missing_feature_native_expectancy_components"
        )

    if rows_using_current_outcome:
        blockers.append(
            "rows_using_current_row_outcome"
        )

    if rows_using_future_rows:
        blockers.append(
            "rows_using_future_rows"
        )

    summary = {
        "artifact_type": (
            "signalforge_feature_native_walk_forward_expectancy_core_summary"
        ),
        "schema_version": (
            SCHEMA_VERSION
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_row_count": len(
            normalized_rows
        ),
        "output_score_count": len(
            scores
        ),
        "unique_row_id_count": len(
            unique_ids
        ),
        "duplicate_row_id_count": (
            duplicate_id_count
        ),
        "invalid_row_id_count": (
            invalid_id_count
        ),
        "invalid_decision_date_count": (
            invalid_decision_date_count
        ),
        "training_sample_count": len(
            training_samples
        ),
        "expectancy_state_counts": dict(
            sorted(state_counts.items())
        ),
        "expectancy_scope_counts": dict(
            sorted(scope_counts.items())
        ),
        "expectancy_sample_count_counts": dict(
            sorted(
                sample_count_counts.items(),
                key=lambda item: int(
                    item[0]
                ),
            )
        ),
        "map_status_counts": dict(
            sorted(map_status_counts.items())
        ),
        "feature_signature_counts": dict(
            sorted(signature_counts.items())
        ),
        "missing_feature_component_counts": dict(
            sorted(
                missing_feature_component_counts.items()
            )
        ),
        "leakage_checks": {
            "rows_using_current_row_outcome": (
                rows_using_current_outcome
            ),
            "rows_using_future_rows": (
                rows_using_future_rows
            ),
            "rows_missing_training_window_end": (
                rows_missing_training_window_end
            ),
        },
        "scope_order": list(
            SCOPE_ORDER
        ),
        "policy": {
            "minimum_sample_count": (
                minimum_sample_count
            ),
            "training_rows_required_state": (
                "complete"
            ),
            "training_availability_rule": (
                "outcome_availability_date_strictly_before_decision_date"
            ),
            "strategy_key_rule": (
                "concrete_strategy_plus_holding_period_days"
            ),
            "feature_signature_rule": (
                "sign_of_asset_option_regime_map_component_scores"
            ),
            "map_status_role": (
                "cohort_context_not_hard_filter"
            ),
            "current_row_outcome_role": (
                "evaluation_only_after_expectancy_scoring"
            ),
        },
    }

    return scores, summary
