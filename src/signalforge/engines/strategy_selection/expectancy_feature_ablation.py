from __future__ import annotations

"""Availability-safe feature ablation for walk-forward expectancy.

This engine compares eight fixed feature models while holding the historical
universe, realized outcomes, decision dates, outcome-availability rules, and
minimum sample count constant.

_ABLATION_MODEL_MATRIX_V1
"""

import csv
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


MODEL_COMPONENTS: Dict[str, Tuple[str, ...]] = {
    "null": (),
    "regime": ("regime",),
    "asset": ("asset",),
    "option": ("option",),
    "regime_asset": ("regime", "asset"),
    "regime_option": ("regime", "option"),
    "asset_option": ("asset", "option"),
    "full": ("regime", "asset", "option"),
}

MODEL_ORDER = tuple(MODEL_COMPONENTS)

VALID_FEATURE_FIELDS = {
    "regime",
    "asset",
    "option",
}

COMPLETE_DATA_STATE = "complete"
DATE_FORMAT = "%Y-%m-%d"


@dataclass(frozen=True)
class TrainingSample:
    row_id: str
    decision_date: date
    availability_date: date
    return_value: float
    symbol: str
    strategy_key: str
    regime: str
    asset: str
    option: str


def read_jsonl(path: str | Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []

    with Path(path).open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue

            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSONL at line {line_number}: {exc}"
                ) from exc

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected object at line {line_number}, "
                    f"got {type(value).__name__}"
                )

            rows.append(value)

    return rows


def write_jsonl(
    path: str | Path,
    rows: Iterable[Mapping[str, Any]],
) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    row,
                    sort_keys=True,
                    separators=(",", ":"),
                    default=str,
                )
            )
            handle.write("\n")


def write_json(
    path: str | Path,
    payload: Mapping[str, Any],
) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            payload,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )


def _normalised(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_date(value: Any) -> Optional[date]:
    if value in (None, ""):
        return None

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, date):
        return value

    text = _normalised(value)
    if not text:
        return None

    for parser in (
        lambda item: datetime.strptime(item[:10], DATE_FORMAT).date(),
        lambda item: datetime.fromisoformat(
            item.replace("Z", "+00:00")
        ).date(),
    ):
        try:
            return parser(text)
        except ValueError:
            continue

    return None


def _as_float(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None

    try:
        number = float(value)
    except (TypeError, ValueError):
        return None

    if not math.isfinite(number):
        return None

    return number


def _first_text(
    row: Mapping[str, Any],
    names: Sequence[str],
) -> str:
    for name in names:
        value = row.get(name)

        if isinstance(value, Mapping):
            nested = (
                value.get("state")
                or value.get("label")
                or value.get("value")
            )
            text = _normalised(nested)
        else:
            text = _normalised(value)

        if text:
            return text

    return ""


def _row_id(row: Mapping[str, Any]) -> str:
    value = (
        row.get("quote_outcome_id")
        or row.get("leg_selection_id")
        or row.get("strategy_candidate_id")
        or row.get("candidate_id")
    )

    if value not in (None, ""):
        return str(value)

    return "|".join(
        [
            _decision_date_text(row),
            _symbol(row),
            _strategy_key(row),
        ]
    )


def _decision_date(row: Mapping[str, Any]) -> Optional[date]:
    for field in (
        "decision_date",
        "date",
        "as_of_date",
        "signal_date",
        "snapshot_date",
    ):
        parsed = _parse_date(row.get(field))
        if parsed is not None:
            return parsed
    return None


def _decision_date_text(row: Mapping[str, Any]) -> str:
    parsed = _decision_date(row)
    return parsed.strftime(DATE_FORMAT) if parsed is not None else ""


def _availability_date(row: Mapping[str, Any]) -> Optional[date]:
    for field in (
        "outcome_availability_date",
        "outcome_date",
        "resolved_date",
        "close_date",
        "exit_date",
    ):
        parsed = _parse_date(row.get(field))
        if parsed is not None:
            return parsed
    return None


def _symbol(row: Mapping[str, Any]) -> str:
    return _first_text(
        row,
        (
            "symbol",
            "underlying",
            "underlying_symbol",
            "ticker",
        ),
    ).upper()


def _strategy(row: Mapping[str, Any]) -> str:
    return _first_text(
        row,
        (
            "strategy_instance",
            "strategy",
            "strategy_name",
            "candidate_strategy",
            "selected_strategy",
        ),
    ).lower()


def _holding_period(row: Mapping[str, Any]) -> str:
    for field in (
        "holding_period_days",
        "target_holding_period_days",
        "expected_holding_period_days",
        "holding_period",
    ):
        value = row.get(field)
        if value in (None, ""):
            continue

        try:
            number = int(float(str(value).strip()))
        except (TypeError, ValueError):
            continue

        if number > 0:
            return str(number)

    return ""


def _strategy_key(row: Mapping[str, Any]) -> str:
    strategy = _strategy(row)
    holding_period = _holding_period(row)

    if holding_period:
        return f"{strategy}__holding_{holding_period}"

    return strategy


def _regime(row: Mapping[str, Any]) -> str:
    return _first_text(
        row,
        (
            "regime_state",
            "macro_regime",
            "market_regime",
            "regime",
        ),
    )


def _asset(row: Mapping[str, Any]) -> str:
    return _first_text(
        row,
        (
            "asset_behavior_state",
            "asset_state",
            "asset_behavior",
        ),
    )


def _option(row: Mapping[str, Any]) -> str:
    return _first_text(
        row,
        (
            "options_behavior_state",
            "option_behavior_state",
            "option_state",
            "option_behavior",
        ),
    )


def _realized_return(row: Mapping[str, Any]) -> Optional[float]:
    for field in (
        "strategy_adjusted_return",
        "adjusted_strategy_return",
        "strategy_return",
        "strategy_realized_return",
        "realized_return",
        "outcome_return",
        "return",
    ):
        number = _as_float(row.get(field))
        if number is not None:
            return number
    return None


def _evaluation_return(
    row: Mapping[str, Any],
) -> Optional[float]:
    if (
        _normalised(row.get("data_state"))
        != COMPLETE_DATA_STATE
    ):
        return None

    return _realized_return(row)


def _feature_value(
    sample: TrainingSample,
    component: str,
) -> str:
    if component == "regime":
        return sample.regime
    if component == "asset":
        return sample.asset
    if component == "option":
        return sample.option
    raise ValueError(f"Unsupported feature component: {component}")


def _row_feature_value(
    row: Mapping[str, Any],
    component: str,
) -> str:
    if component == "regime":
        return _regime(row)
    if component == "asset":
        return _asset(row)
    if component == "option":
        return _option(row)
    raise ValueError(f"Unsupported feature component: {component}")


def _scope_keys_for_sample(
    sample: TrainingSample,
    model: str,
) -> List[Tuple[str, Tuple[str, ...]]]:
    components = MODEL_COMPONENTS[model]
    values = tuple(
        _feature_value(sample, component)
        for component in components
    )

    scopes: List[Tuple[str, Tuple[str, ...]]] = []

    if all(values):
        suffix = "_".join(components)
        if suffix:
            scopes.append(
                (
                    f"symbol_strategy_{suffix}",
                    (
                        sample.symbol,
                        sample.strategy_key,
                        *values,
                    ),
                )
            )
            scopes.append(
                (
                    f"strategy_{suffix}",
                    (
                        sample.strategy_key,
                        *values,
                    ),
                )
            )
        else:
            scopes.append(
                (
                    "symbol_strategy",
                    (
                        sample.symbol,
                        sample.strategy_key,
                    ),
                )
            )

    scopes.append(
        (
            "strategy_global",
            (sample.strategy_key,),
        )
    )

    return scopes


def _scope_keys_for_row(
    row: Mapping[str, Any],
    model: str,
) -> List[Tuple[str, Tuple[str, ...]]]:
    components = MODEL_COMPONENTS[model]
    values = tuple(
        _row_feature_value(row, component)
        for component in components
    )
    symbol = _symbol(row)
    strategy_key = _strategy_key(row)

    scopes: List[Tuple[str, Tuple[str, ...]]] = []

    if all(values):
        suffix = "_".join(components)
        if suffix:
            scopes.append(
                (
                    f"symbol_strategy_{suffix}",
                    (
                        symbol,
                        strategy_key,
                        *values,
                    ),
                )
            )
            scopes.append(
                (
                    f"strategy_{suffix}",
                    (
                        strategy_key,
                        *values,
                    ),
                )
            )
        else:
            scopes.append(
                (
                    "symbol_strategy",
                    (
                        symbol,
                        strategy_key,
                    ),
                )
            )

    scopes.append(
        (
            "strategy_global",
            (strategy_key,),
        )
    )

    return scopes


def _training_sample(
    row: Mapping[str, Any],
) -> Optional[TrainingSample]:
    if _normalised(row.get("data_state")) != COMPLETE_DATA_STATE:
        return None

    decision_date = _decision_date(row)
    availability_date = _availability_date(row)
    return_value = _realized_return(row)
    symbol = _symbol(row)
    strategy_key = _strategy_key(row)

    if (
        decision_date is None
        or availability_date is None
        or return_value is None
        or not symbol
        or not strategy_key
    ):
        return None

    return TrainingSample(
        row_id=_row_id(row),
        decision_date=decision_date,
        availability_date=availability_date,
        return_value=return_value,
        symbol=symbol,
        strategy_key=strategy_key,
        regime=_regime(row),
        asset=_asset(row),
        option=_option(row),
    )


def _valid_samples(
    samples: Sequence[TrainingSample],
    *,
    current_row_id: str,
    current_decision_date: date,
    training_window_end: date,
) -> List[TrainingSample]:
    return [
        sample
        for sample in samples
        if sample.row_id != current_row_id
        and sample.availability_date <= training_window_end
        and sample.decision_date < current_decision_date
    ]


def _choose_scope(
    row: Mapping[str, Any],
    model: str,
    pools: Mapping[
        Tuple[str, str, Tuple[str, ...]],
        List[TrainingSample],
    ],
    *,
    minimum_sample_count: int,
    current_row_id: str,
    current_decision_date: date,
    training_window_end: date,
) -> Tuple[str, List[TrainingSample]]:
    candidate_scopes = _scope_keys_for_row(row, model)
    best_scope = candidate_scopes[0][0]
    best_samples: List[TrainingSample] = []

    for scope_name, key in candidate_scopes:
        valid = _valid_samples(
            pools.get(
                (model, scope_name, key),
                [],
            ),
            current_row_id=current_row_id,
            current_decision_date=current_decision_date,
            training_window_end=training_window_end,
        )

        if len(valid) >= minimum_sample_count:
            return scope_name, valid

        if len(valid) > len(best_samples):
            best_scope = scope_name
            best_samples = valid

    return best_scope, best_samples


def _metrics(
    samples: Sequence[TrainingSample],
) -> Dict[str, Any]:
    returns = [
        sample.return_value
        for sample in samples
    ]

    if not returns:
        return {
            "sample_count": 0,
            "predicted_average_return": None,
            "predicted_median_return": None,
            "predicted_win_rate": None,
            "predicted_min_return": None,
            "predicted_max_return": None,
        }

    return {
        "sample_count": len(returns),
        "predicted_average_return": sum(returns) / len(returns),
        "predicted_median_return": statistics.median(returns),
        "predicted_win_rate": sum(
            1
            for value in returns
            if value > 0
        )
        / len(returns),
        "predicted_min_return": min(returns),
        "predicted_max_return": max(returns),
    }


def _classify(
    metrics: Mapping[str, Any],
    minimum_sample_count: int,
) -> str:
    sample_count = int(metrics.get("sample_count") or 0)

    if sample_count == 0:
        return "no_prior_sample"

    if sample_count < minimum_sample_count:
        return "sample_limited"

    average = _as_float(
        metrics.get("predicted_average_return")
    )
    median_value = _as_float(
        metrics.get("predicted_median_return")
    )
    win_rate = _as_float(
        metrics.get("predicted_win_rate")
    )

    if (
        average is None
        or median_value is None
        or win_rate is None
    ):
        return "mixed_expectancy"

    if average > 0 and (
        median_value > 0
        or win_rate >= 0.5
    ):
        return "positive_expectancy_candidate"

    if average < 0 and (
        median_value < 0
        or win_rate <= 0.5
    ):
        return "negative_expectancy_candidate"

    return "mixed_expectancy"


def _cohort_metrics(
    rows: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    returns = [
        float(row["actual_return"])
        for row in rows
        if _as_float(row.get("actual_return")) is not None
    ]

    positive_total = sum(
        value
        for value in returns
        if value > 0
    )
    negative_total = abs(
        sum(
            value
            for value in returns
            if value < 0
        )
    )

    return {
        "count": len(returns),
        "average_return": (
            sum(returns) / len(returns)
            if returns
            else None
        ),
        "median_return": (
            statistics.median(returns)
            if returns
            else None
        ),
        "win_rate": (
            sum(
                1
                for value in returns
                if value > 0
            )
            / len(returns)
            if returns
            else None
        ),
        "unit_return_sum": sum(returns),
        "profit_factor": (
            positive_total / negative_total
            if negative_total > 0
            else None
        ),
        "gross_positive_return": positive_total,
        "gross_negative_return": negative_total,
        "minimum_return": (
            min(returns)
            if returns
            else None
        ),
        "maximum_return": (
            max(returns)
            if returns
            else None
        ),
    }


def _pearson(
    left: Sequence[float],
    right: Sequence[float],
) -> Optional[float]:
    if len(left) != len(right) or len(left) < 2:
        return None

    left_mean = sum(left) / len(left)
    right_mean = sum(right) / len(right)

    numerator = sum(
        (x - left_mean) * (y - right_mean)
        for x, y in zip(left, right)
    )
    left_ss = sum(
        (x - left_mean) ** 2
        for x in left
    )
    right_ss = sum(
        (y - right_mean) ** 2
        for y in right
    )

    if left_ss <= 0 or right_ss <= 0:
        return None

    return numerator / math.sqrt(left_ss * right_ss)


def _average_ranks(
    values: Sequence[float],
) -> List[float]:
    ordered = sorted(
        enumerate(values),
        key=lambda item: item[1],
    )
    ranks = [0.0] * len(values)
    index = 0

    while index < len(ordered):
        end = index + 1

        while (
            end < len(ordered)
            and ordered[end][1] == ordered[index][1]
        ):
            end += 1

        average_rank = (
            (index + 1) + end
        ) / 2.0

        for position in range(index, end):
            ranks[
                ordered[position][0]
            ] = average_rank

        index = end

    return ranks


def _rank_diagnostics(
    rows: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    scored = [
        row
        for row in rows
        if _as_float(
            row.get("predicted_average_return")
        )
        is not None
        and _as_float(row.get("actual_return"))
        is not None
    ]

    predicted = [
        float(row["predicted_average_return"])
        for row in scored
    ]
    actual = [
        float(row["actual_return"])
        for row in scored
    ]

    if not scored:
        return {
            "count": 0,
            "pearson_correlation": None,
            "spearman_correlation": None,
            "mean_absolute_error": None,
            "root_mean_squared_error": None,
            "directional_accuracy": None,
            "top_quintile": _cohort_metrics([]),
            "bottom_quintile": _cohort_metrics([]),
            "top_minus_bottom_average_return": None,
        }

    ordered = sorted(
        scored,
        key=lambda row: float(
            row["predicted_average_return"]
        ),
    )
    quintile_size = max(
        1,
        len(ordered) // 5,
    )
    bottom = ordered[:quintile_size]
    top = ordered[-quintile_size:]
    top_metrics = _cohort_metrics(top)
    bottom_metrics = _cohort_metrics(bottom)

    directional_count = sum(
        1
        for prediction, outcome in zip(
            predicted,
            actual,
        )
        if (
            prediction > 0
            and outcome > 0
        )
        or (
            prediction < 0
            and outcome < 0
        )
        or (
            prediction == 0
            and outcome == 0
        )
    )

    return {
        "count": len(scored),
        "pearson_correlation": _pearson(
            predicted,
            actual,
        ),
        "spearman_correlation": _pearson(
            _average_ranks(predicted),
            _average_ranks(actual),
        ),
        "mean_absolute_error": (
            sum(
                abs(
                    prediction - outcome
                )
                for prediction, outcome
                in zip(predicted, actual)
            )
            / len(scored)
        ),
        "root_mean_squared_error": math.sqrt(
            sum(
                (
                    prediction - outcome
                )
                ** 2
                for prediction, outcome
                in zip(predicted, actual)
            )
            / len(scored)
        ),
        "directional_accuracy": (
            directional_count
            / len(scored)
        ),
        "top_quintile": top_metrics,
        "bottom_quintile": bottom_metrics,
        "top_minus_bottom_average_return": (
            (
                top_metrics["average_return"]
                - bottom_metrics["average_return"]
            )
            if (
                top_metrics["average_return"]
                is not None
                and bottom_metrics["average_return"]
                is not None
            )
            else None
        ),
    }


def _year_stability(
    rows: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    by_year: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)

    for row in rows:
        year = _normalised(
            row.get("decision_year")
        )
        if year:
            by_year[year].append(row)

    yearly = {
        year: _cohort_metrics(year_rows)
        for year, year_rows
        in sorted(by_year.items())
    }

    yearly_averages = [
        value["average_return"]
        for value in yearly.values()
        if value["average_return"] is not None
    ]

    return {
        "year_count": len(yearly),
        "positive_year_count": sum(
            1
            for value in yearly_averages
            if value > 0
        ),
        "negative_year_count": sum(
            1
            for value in yearly_averages
            if value < 0
        ),
        "best_year_average_return": (
            max(yearly_averages)
            if yearly_averages
            else None
        ),
        "worst_year_average_return": (
            min(yearly_averages)
            if yearly_averages
            else None
        ),
        "yearly_average_return_stddev": (
            statistics.pstdev(yearly_averages)
            if len(yearly_averages) >= 2
            else None
        ),
        "years": yearly,
    }


def _model_summary(
    model_rows: Sequence[Mapping[str, Any]],
    minimum_sample_count: int,
) -> Dict[str, Any]:
    evaluable = [
        row
        for row in model_rows
        if _as_float(
            row.get("actual_return")
        )
        is not None
    ]
    sufficient = [
        row
        for row in evaluable
        if int(row.get("sample_count") or 0)
        >= minimum_sample_count
    ]
    positive = [
        row
        for row in evaluable
        if row.get("expectancy_state")
        == "positive_expectancy_candidate"
    ]
    negative = [
        row
        for row in evaluable
        if row.get("expectancy_state")
        == "negative_expectancy_candidate"
    ]
    feature_used = [
        row
        for row in evaluable
        if row.get("selected_scope")
        != "strategy_global"
    ]

    all_metrics = _cohort_metrics(evaluable)
    positive_metrics = _cohort_metrics(positive)
    negative_metrics = _cohort_metrics(negative)

    positive_average = positive_metrics["average_return"]
    all_average = all_metrics["average_return"]
    negative_average = negative_metrics["average_return"]

    state_counts = Counter(
        str(
            row.get("expectancy_state")
            or "missing"
        )
        for row in model_rows
    )
    scope_counts = Counter(
        str(
            row.get("selected_scope")
            or "missing"
        )
        for row in model_rows
    )

    return {
        "row_count": len(model_rows),
        "evaluable_row_count": len(evaluable),
        "sample_sufficient_row_count": len(sufficient),
        "sample_sufficient_coverage": (
            len(sufficient) / len(evaluable)
            if evaluable
            else None
        ),
        "feature_scope_used_row_count": len(
            feature_used
        ),
        "feature_scope_used_coverage": (
            len(feature_used) / len(evaluable)
            if evaluable
            else None
        ),
        "expectancy_state_counts": dict(
            sorted(state_counts.items())
        ),
        "selected_scope_counts": dict(
            sorted(scope_counts.items())
        ),
        "all_evaluable": all_metrics,
        "positive_candidate": positive_metrics,
        "negative_candidate": negative_metrics,
        "positive_selection_lift_vs_all": (
            positive_average - all_average
            if (
                positive_average is not None
                and all_average is not None
            )
            else None
        ),
        "positive_minus_negative_average_return": (
            positive_average - negative_average
            if (
                positive_average is not None
                and negative_average is not None
            )
            else None
        ),
        "rank_diagnostics": _rank_diagnostics(
            sufficient
        ),
        "positive_candidate_year_stability": (
            _year_stability(positive)
        ),
    }


def _write_csv(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
    fieldnames: Sequence[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def build_expectancy_feature_ablation(
    *,
    decision_rows_path: str | Path,
    output_dir: str | Path,
    minimum_sample_count: int = 20,
) -> Dict[str, Any]:
    if minimum_sample_count <= 0:
        raise ValueError(
            "minimum_sample_count must be positive"
        )

    input_rows = read_jsonl(
        decision_rows_path
    )
    output_root = Path(output_dir)
    output_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    rows_path = (
        output_root
        / "signalforge_expectancy_feature_ablation_rows.jsonl"
    )
    summary_path = (
        output_root
        / "signalforge_expectancy_feature_ablation_summary.json"
    )
    model_csv_path = (
        output_root
        / "signalforge_expectancy_feature_ablation_model_comparison.csv"
    )
    strategy_csv_path = (
        output_root
        / "signalforge_expectancy_feature_ablation_strategy_comparison.csv"
    )
    year_csv_path = (
        output_root
        / "signalforge_expectancy_feature_ablation_year_comparison.csv"
    )

    rows_sorted = sorted(
        input_rows,
        key=lambda row: (
            _decision_date(row)
            or date.max,
            _symbol(row),
            _strategy_key(row),
            _row_id(row),
        ),
    )

    training_samples: List[TrainingSample] = []
    rejected_training_counts = Counter()
    feature_missing_complete_counts = Counter()

    for row in rows_sorted:
        if _normalised(
            row.get("data_state")
        ) == COMPLETE_DATA_STATE:
            for feature, resolver in (
                ("regime", _regime),
                ("asset", _asset),
                ("option", _option),
            ):
                if not resolver(row):
                    feature_missing_complete_counts[
                        feature
                    ] += 1

        sample = _training_sample(row)

        if sample is None:
            if _normalised(
                row.get("data_state")
            ) != COMPLETE_DATA_STATE:
                rejected_training_counts[
                    "non_complete"
                ] += 1
            elif _realized_return(row) is None:
                rejected_training_counts[
                    "missing_return"
                ] += 1
            elif _decision_date(row) is None:
                rejected_training_counts[
                    "missing_decision_date"
                ] += 1
            elif _availability_date(row) is None:
                rejected_training_counts[
                    "missing_availability_date"
                ] += 1
            else:
                rejected_training_counts[
                    "invalid_training_sample"
                ] += 1
            continue

        training_samples.append(sample)

    training_samples.sort(
        key=lambda sample: (
            sample.availability_date,
            sample.decision_date,
            sample.row_id,
        )
    )

    pools: Dict[
        Tuple[str, str, Tuple[str, ...]],
        List[TrainingSample],
    ] = defaultdict(list)

    training_index = 0
    ablation_rows: List[Dict[str, Any]] = []
    leakage_current_count = 0
    leakage_future_count = 0
    invalid_decision_row_count = 0

    for row in rows_sorted:
        current_decision_date = _decision_date(row)
        current_row_id = _row_id(row)

        if current_decision_date is None:
            invalid_decision_row_count += 1

            for model in MODEL_ORDER:
                ablation_rows.append(
                    {
                        "artifact_type": (
                            "signalforge_expectancy_feature_ablation_row"
                        ),
                        "contract": (
                            "expectancy_feature_ablation"
                        ),
                        "model": model,
                        "components": list(
                            MODEL_COMPONENTS[model]
                        ),
                        "row_id": current_row_id,
                        "decision_date": "",
                        "decision_year": "",
                        "symbol": _symbol(row),
                        "strategy": _strategy(row),
                        "strategy_key": _strategy_key(row),
                        "regime_state": _regime(row),
                        "asset_behavior_state": _asset(row),
                        "option_behavior_state": _option(row),
                        "data_state": _normalised(
                            row.get("data_state")
                        ),
                        "actual_return": _evaluation_return(
                            row
                        ),
                        "selected_scope": "none",
                        "sample_count": 0,
                        "predicted_average_return": None,
                        "predicted_median_return": None,
                        "predicted_win_rate": None,
                        "predicted_min_return": None,
                        "predicted_max_return": None,
                        "expectancy_state": (
                            "invalid_missing_decision_date"
                        ),
                        "training_window_start": None,
                        "training_window_end": None,
                        "uses_current_row_outcome": False,
                        "uses_future_rows": False,
                    }
                )

            continue

        training_window_end = (
            current_decision_date
            - timedelta(days=1)
        )

        while (
            training_index
            < len(training_samples)
            and training_samples[
                training_index
            ].availability_date
            <= training_window_end
        ):
            sample = training_samples[
                training_index
            ]

            for model in MODEL_ORDER:
                for scope_name, key in (
                    _scope_keys_for_sample(
                        sample,
                        model,
                    )
                ):
                    pools[
                        (
                            model,
                            scope_name,
                            key,
                        )
                    ].append(sample)

            training_index += 1

        for model in MODEL_ORDER:
            selected_scope, selected_samples = (
                _choose_scope(
                    row,
                    model,
                    pools,
                    minimum_sample_count=(
                        minimum_sample_count
                    ),
                    current_row_id=current_row_id,
                    current_decision_date=(
                        current_decision_date
                    ),
                    training_window_end=(
                        training_window_end
                    ),
                )
            )
            metrics = _metrics(
                selected_samples
            )
            state = _classify(
                metrics,
                minimum_sample_count,
            )

            uses_current = any(
                sample.row_id
                == current_row_id
                for sample in selected_samples
            )
            uses_future = any(
                sample.availability_date
                > training_window_end
                or sample.decision_date
                >= current_decision_date
                for sample in selected_samples
            )

            if uses_current:
                leakage_current_count += 1
            if uses_future:
                leakage_future_count += 1

            training_window_start = (
                min(
                    sample.availability_date
                    for sample in selected_samples
                ).strftime(DATE_FORMAT)
                if selected_samples
                else None
            )

            output_row = {
                "artifact_type": (
                    "signalforge_expectancy_feature_ablation_row"
                ),
                "contract": (
                    "expectancy_feature_ablation"
                ),
                "model": model,
                "components": list(
                    MODEL_COMPONENTS[model]
                ),
                "row_id": current_row_id,
                "decision_date": (
                    current_decision_date.strftime(
                        DATE_FORMAT
                    )
                ),
                "decision_year": str(
                    current_decision_date.year
                ),
                "symbol": _symbol(row),
                "strategy": _strategy(row),
                "strategy_key": _strategy_key(row),
                "regime_state": _regime(row),
                "asset_behavior_state": _asset(row),
                "option_behavior_state": _option(row),
                "data_state": _normalised(
                    row.get("data_state")
                ),
                "actual_return": _evaluation_return(
                    row
                ),
                "selected_scope": selected_scope,
                "expectancy_state": state,
                "training_window_start": (
                    training_window_start
                ),
                "training_window_end": (
                    training_window_end.strftime(
                        DATE_FORMAT
                    )
                ),
                "uses_current_row_outcome": (
                    uses_current
                ),
                "uses_future_rows": uses_future,
            }
            output_row.update(metrics)
            ablation_rows.append(output_row)

    write_jsonl(
        rows_path,
        ablation_rows,
    )

    rows_by_model: Dict[
        str,
        List[Dict[str, Any]],
    ] = {
        model: []
        for model in MODEL_ORDER
    }

    for row in ablation_rows:
        rows_by_model[
            str(row["model"])
        ].append(row)

    model_summaries = {
        model: _model_summary(
            rows_by_model[model],
            minimum_sample_count,
        )
        for model in MODEL_ORDER
    }

    row_models: Dict[
        str,
        Dict[str, Mapping[str, Any]],
    ] = defaultdict(dict)

    for row in ablation_rows:
        row_models[
            str(row["row_id"])
        ][
            str(row["model"])
        ] = row

    common_sufficient_ids = {
        row_id
        for row_id, model_map
        in row_models.items()
        if len(model_map) == len(MODEL_ORDER)
        and all(
            _as_float(
                model_map[model].get(
                    "actual_return"
                )
            )
            is not None
            and int(
                model_map[model].get(
                    "sample_count"
                )
                or 0
            )
            >= minimum_sample_count
            for model in MODEL_ORDER
        )
    }

    common_feature_exact_ids = {
        row_id
        for row_id in common_sufficient_ids
        if all(
            row_models[row_id][model].get(
                "selected_scope"
            )
            != "strategy_global"
            for model in MODEL_ORDER
            if model != "null"
        )
    }

    common_sufficient = {
        model: _model_summary(
            [
                row_models[row_id][model]
                for row_id
                in sorted(common_sufficient_ids)
            ],
            minimum_sample_count,
        )
        for model in MODEL_ORDER
    }

    common_feature_exact = {
        model: _model_summary(
            [
                row_models[row_id][model]
                for row_id
                in sorted(
                    common_feature_exact_ids
                )
            ],
            minimum_sample_count,
        )
        for model in MODEL_ORDER
    }

    strategy_comparison_rows: List[
        Dict[str, Any]
    ] = []
    year_comparison_rows: List[
        Dict[str, Any]
    ] = []
    model_comparison_rows: List[
        Dict[str, Any]
    ] = []

    for model in MODEL_ORDER:
        model_summary = model_summaries[
            model
        ]
        positive = model_summary[
            "positive_candidate"
        ]
        rank = model_summary[
            "rank_diagnostics"
        ]
        stability = model_summary[
            "positive_candidate_year_stability"
        ]

        model_comparison_rows.append(
            {
                "model": model,
                "components": "+".join(
                    MODEL_COMPONENTS[model]
                )
                or "none",
                "evaluable_row_count": (
                    model_summary[
                        "evaluable_row_count"
                    ]
                ),
                "sample_sufficient_row_count": (
                    model_summary[
                        "sample_sufficient_row_count"
                    ]
                ),
                "sample_sufficient_coverage": (
                    model_summary[
                        "sample_sufficient_coverage"
                    ]
                ),
                "feature_scope_used_row_count": (
                    model_summary[
                        "feature_scope_used_row_count"
                    ]
                ),
                "positive_candidate_count": (
                    positive["count"]
                ),
                "positive_candidate_average_return": (
                    positive[
                        "average_return"
                    ]
                ),
                "positive_candidate_win_rate": (
                    positive["win_rate"]
                ),
                "positive_candidate_profit_factor": (
                    positive[
                        "profit_factor"
                    ]
                ),
                "positive_selection_lift_vs_all": (
                    model_summary[
                        "positive_selection_lift_vs_all"
                    ]
                ),
                "positive_minus_negative_average_return": (
                    model_summary[
                        "positive_minus_negative_average_return"
                    ]
                ),
                "pearson_correlation": (
                    rank[
                        "pearson_correlation"
                    ]
                ),
                "spearman_correlation": (
                    rank[
                        "spearman_correlation"
                    ]
                ),
                "top_minus_bottom_average_return": (
                    rank[
                        "top_minus_bottom_average_return"
                    ]
                ),
                "positive_year_count": (
                    stability[
                        "positive_year_count"
                    ]
                ),
                "negative_year_count": (
                    stability[
                        "negative_year_count"
                    ]
                ),
                "worst_year_average_return": (
                    stability[
                        "worst_year_average_return"
                    ]
                ),
                "yearly_average_return_stddev": (
                    stability[
                        "yearly_average_return_stddev"
                    ]
                ),
            }
        )

        strategy_groups: Dict[
            str,
            List[Mapping[str, Any]],
        ] = defaultdict(list)

        for row in rows_by_model[model]:
            if _as_float(
                row.get("actual_return")
            ) is not None:
                strategy_groups[
                    str(row.get("strategy") or "")
                ].append(row)

        for strategy, strategy_rows in sorted(
            strategy_groups.items()
        ):
            strategy_summary = _model_summary(
                strategy_rows,
                minimum_sample_count,
            )
            positive_strategy = strategy_summary[
                "positive_candidate"
            ]
            rank_strategy = strategy_summary[
                "rank_diagnostics"
            ]
            stability_strategy = strategy_summary[
                "positive_candidate_year_stability"
            ]

            strategy_comparison_rows.append(
                {
                    "model": model,
                    "strategy": strategy,
                    "evaluable_row_count": (
                        strategy_summary[
                            "evaluable_row_count"
                        ]
                    ),
                    "sample_sufficient_row_count": (
                        strategy_summary[
                            "sample_sufficient_row_count"
                        ]
                    ),
                    "positive_candidate_count": (
                        positive_strategy[
                            "count"
                        ]
                    ),
                    "positive_candidate_average_return": (
                        positive_strategy[
                            "average_return"
                        ]
                    ),
                    "positive_candidate_win_rate": (
                        positive_strategy[
                            "win_rate"
                        ]
                    ),
                    "positive_candidate_profit_factor": (
                        positive_strategy[
                            "profit_factor"
                        ]
                    ),
                    "positive_selection_lift_vs_all": (
                        strategy_summary[
                            "positive_selection_lift_vs_all"
                        ]
                    ),
                    "positive_minus_negative_average_return": (
                        strategy_summary[
                            "positive_minus_negative_average_return"
                        ]
                    ),
                    "spearman_correlation": (
                        rank_strategy[
                            "spearman_correlation"
                        ]
                    ),
                    "top_minus_bottom_average_return": (
                        rank_strategy[
                            "top_minus_bottom_average_return"
                        ]
                    ),
                    "positive_year_count": (
                        stability_strategy[
                            "positive_year_count"
                        ]
                    ),
                    "negative_year_count": (
                        stability_strategy[
                            "negative_year_count"
                        ]
                    ),
                    "worst_year_average_return": (
                        stability_strategy[
                            "worst_year_average_return"
                        ]
                    ),
                }
            )

        for year, year_metrics in (
            stability["years"].items()
        ):
            year_comparison_rows.append(
                {
                    "model": model,
                    "year": year,
                    **year_metrics,
                }
            )

    _write_csv(
        model_csv_path,
        model_comparison_rows,
        (
            "model",
            "components",
            "evaluable_row_count",
            "sample_sufficient_row_count",
            "sample_sufficient_coverage",
            "feature_scope_used_row_count",
            "positive_candidate_count",
            "positive_candidate_average_return",
            "positive_candidate_win_rate",
            "positive_candidate_profit_factor",
            "positive_selection_lift_vs_all",
            "positive_minus_negative_average_return",
            "pearson_correlation",
            "spearman_correlation",
            "top_minus_bottom_average_return",
            "positive_year_count",
            "negative_year_count",
            "worst_year_average_return",
            "yearly_average_return_stddev",
        ),
    )

    _write_csv(
        strategy_csv_path,
        strategy_comparison_rows,
        (
            "model",
            "strategy",
            "evaluable_row_count",
            "sample_sufficient_row_count",
            "positive_candidate_count",
            "positive_candidate_average_return",
            "positive_candidate_win_rate",
            "positive_candidate_profit_factor",
            "positive_selection_lift_vs_all",
            "positive_minus_negative_average_return",
            "spearman_correlation",
            "top_minus_bottom_average_return",
            "positive_year_count",
            "negative_year_count",
            "worst_year_average_return",
        ),
    )

    _write_csv(
        year_csv_path,
        year_comparison_rows,
        (
            "model",
            "year",
            "count",
            "average_return",
            "median_return",
            "win_rate",
            "unit_return_sum",
            "profit_factor",
            "minimum_return",
            "maximum_return",
        ),
    )

    model_row_counts = {
        model: len(rows_by_model[model])
        for model in MODEL_ORDER
    }

    blockers: List[str] = []
    warnings: List[str] = []

    if not input_rows:
        blockers.append(
            "no_input_rows"
        )

    if not training_samples:
        blockers.append(
            "no_training_samples"
        )

    if leakage_current_count:
        blockers.append(
            "uses_current_row_outcome"
        )

    if leakage_future_count:
        blockers.append(
            "uses_future_rows"
        )

    if invalid_decision_row_count:
        blockers.append(
            "invalid_missing_decision_date"
        )

    if any(
        feature_missing_complete_counts.values()
    ):
        blockers.append(
            "complete_rows_missing_ablation_features"
        )

    for model, count in model_row_counts.items():
        if count != len(input_rows):
            blockers.append(
                f"{model}_row_count_mismatch"
            )

        if (
            model_summaries[model][
                "sample_sufficient_row_count"
            ]
            == 0
        ):
            blockers.append(
                f"{model}_no_sample_sufficient_rows"
            )

    if not common_sufficient_ids:
        warnings.append(
            "no_common_sample_sufficient_rows"
        )

    if not common_feature_exact_ids:
        warnings.append(
            "no_common_feature_exact_rows"
        )

    summary = {
        "adapter_type": (
            "expectancy_feature_ablation_builder"
        ),
        "artifact_type": (
            "signalforge_expectancy_feature_ablation"
        ),
        "contract": (
            "expectancy_feature_ablation"
        ),
        "version": (
            "expectancy_feature_ablation.v1"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "input_row_count": len(input_rows),
        "output_model_row_count": len(
            ablation_rows
        ),
        "expected_output_model_row_count": (
            len(input_rows)
            * len(MODEL_ORDER)
        ),
        "model_row_counts": (
            model_row_counts
        ),
        "model_order": list(
            MODEL_ORDER
        ),
        "model_components": {
            model: list(components)
            for model, components
            in MODEL_COMPONENTS.items()
        },
        "model_scope_policy": {
            "exact_symbol_scope": (
                "symbol+strategy+selected_model_features"
            ),
            "exact_strategy_scope": (
                "strategy+selected_model_features"
            ),
            "fallback_scope": (
                "strategy_global"
            ),
            "scope_selection_rule": (
                "first_scope_with_minimum_sample_count_"
                "else_scope_with_largest_prior_sample"
            ),
        },
        "sample_policy": {
            "minimum_sample_count": (
                minimum_sample_count
            ),
            "training_data_state_required": (
                COMPLETE_DATA_STATE
            ),
            "training_availability_rule": (
                "outcome_availability_date_lte_"
                "decision_date_minus_1_day"
            ),
            "prior_decision_rule": (
                "training_decision_date_lt_"
                "current_decision_date"
            ),
            "strategy_key_rule": (
                "strategy_plus_holding_period_days"
            ),
        },
        "training_pool": {
            "training_rows_accepted": len(
                training_samples
            ),
            "training_rows_rejected": sum(
                rejected_training_counts.values()
            ),
            "training_rows_rejected_counts": (
                dict(
                    sorted(
                        rejected_training_counts.items()
                    )
                )
            ),
        },
        "feature_completeness": {
            "complete_row_missing_counts": (
                dict(
                    sorted(
                        feature_missing_complete_counts.items()
                    )
                )
            ),
        },
        "leakage_checks": {
            "rows_using_current_row_outcome": (
                leakage_current_count
            ),
            "rows_using_future_rows": (
                leakage_future_count
            ),
            "invalid_missing_decision_date": (
                invalid_decision_row_count
            ),
        },
        "model_summaries": model_summaries,
        "common_comparisons": {
            "common_sample_sufficient_row_count": (
                len(common_sufficient_ids)
            ),
            "common_sample_sufficient": (
                common_sufficient
            ),
            "common_feature_exact_row_count": (
                len(common_feature_exact_ids)
            ),
            "common_feature_exact": (
                common_feature_exact
            ),
        },
        "paths": {
            "decision_rows_path": str(
                decision_rows_path
            ),
            "rows_path": str(
                rows_path
            ),
            "summary_path": str(
                summary_path
            ),
            "model_comparison_csv_path": str(
                model_csv_path
            ),
            "strategy_comparison_csv_path": str(
                strategy_csv_path
            ),
            "year_comparison_csv_path": str(
                year_csv_path
            ),
        },
    }

    write_json(
        summary_path,
        summary,
    )

    return summary


__all__ = [
    "MODEL_COMPONENTS",
    "MODEL_ORDER",
    "build_expectancy_feature_ablation",
    "read_jsonl",
    "write_json",
    "write_jsonl",
]
