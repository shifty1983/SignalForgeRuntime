from __future__ import annotations

# _FEATURE_NATIVE_STREAMING_QUOTE_OUTCOME_REPLAY_V1

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from signalforge.backtesting.historical_strategy_quote_outcome_rows_builder import (
    _build_quote_index,
    _needed_option_symbols,
    build_historical_strategy_quote_outcome_rows,
)


SCHEMA_VERSION = (
    "signalforge_feature_native_streaming_quote_outcome_replay.v1.1"
)

DEFAULT_CHUNK_SIZE = 500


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


def integer(value: Any) -> Optional[int]:
    if value in (None, ""):
        return None

    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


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


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))

    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")

    return value


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="replace",
    ) as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue

            value = json.loads(line)

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected JSON object at {path}:{line_number}"
                )

            yield value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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
    rows: Sequence[Mapping[str, Any]],
    fields: Sequence[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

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
            lambda: handle.read(1024 * 1024),
            b"",
        ):
            digest.update(block)

    return digest.hexdigest()


def leg_row_key(
    row: Mapping[str, Any],
) -> tuple[str, str, str, int]:
    try:
        horizon = int(row.get("holding_period_days"))
    except (TypeError, ValueError):
        horizon = 0

    return (
        clean(
            row.get("symbol")
            or row.get("underlying_symbol")
        ).upper(),
        date_text(
            row.get("decision_date")
            or row.get("date")
        ),
        clean(row.get("strategy")),
        horizon,
    )


def source_leg_id(row: Mapping[str, Any]) -> str:
    value = clean(row.get("leg_selection_id"))

    if value:
        return value

    symbol, decision_date, strategy, horizon = leg_row_key(row)
    return (
        f"{decision_date}_{symbol}_{strategy}"
        f"__{horizon}d__legs"
    )


def quote_outcome_id(row: Mapping[str, Any]) -> str:
    value = clean(row.get("quote_outcome_id"))

    if value:
        return value

    return f"{source_leg_id(row)}__quote_outcome"


def load_legacy_keys(
    path: Optional[Path],
) -> set[tuple[str, str, str, int]]:
    if path is None:
        return set()

    return {
        leg_row_key(row)
        for row in read_jsonl(path)
        if all(leg_row_key(row)[:3])
        and leg_row_key(row)[3] > 0
    }


def scan_leg_contract(path: Path) -> dict[str, Any]:
    row_count = 0
    unique_ids: set[str] = set()
    duplicate_ids = 0
    unique_keys: set[tuple[str, str, str, int]] = set()
    duplicate_keys = 0
    needed_symbols: set[str] = set()
    strategy_counts: Counter[str] = Counter()
    horizon_counts: Counter[int] = Counter()
    map_status_counts: Counter[str] = Counter()
    selected_leg_count_distribution: Counter[str] = Counter()
    invalid_key_count = 0
    invalid_horizon_count = 0
    invalid_selected_leg_count = 0
    nonselected_input_count = 0

    for row in read_jsonl(path):
        row_count += 1
        leg_id = source_leg_id(row)

        if leg_id in unique_ids:
            duplicate_ids += 1

        unique_ids.add(leg_id)
        key = leg_row_key(row)

        if not all(key[:3]):
            invalid_key_count += 1

        if key[3] <= 0:
            invalid_horizon_count += 1

        if key in unique_keys:
            duplicate_keys += 1

        unique_keys.add(key)
        strategy_counts[key[2]] += 1
        horizon_counts[key[3]] += 1
        map_status_counts[
            clean(row.get("strategy_map_status"))
        ] += 1

        selected_legs = row.get("selected_legs") or []
        selected_leg_count_distribution[
            str(len(selected_legs))
        ] += 1

        if clean(row.get("leg_selection_state")).lower() != "selected":
            nonselected_input_count += 1

        for leg in selected_legs:
            if not isinstance(leg, Mapping):
                invalid_selected_leg_count += 1
                continue

            option_symbol = clean(leg.get("option_symbol"))

            if not option_symbol:
                invalid_selected_leg_count += 1
                continue

            needed_symbols.add(option_symbol)

    return {
        "row_count": row_count,
        "unique_leg_id_count": len(unique_ids),
        "duplicate_leg_id_count": duplicate_ids,
        "unique_leg_key_count": len(unique_keys),
        "duplicate_leg_key_count": duplicate_keys,
        "needed_option_symbols": needed_symbols,
        "needed_option_symbol_count": len(needed_symbols),
        "strategy_counts": strategy_counts,
        "horizon_counts": horizon_counts,
        "map_status_counts": map_status_counts,
        "selected_leg_count_distribution": (
            selected_leg_count_distribution
        ),
        "invalid_key_count": invalid_key_count,
        "invalid_horizon_count": invalid_horizon_count,
        "invalid_selected_leg_count": invalid_selected_leg_count,
        "nonselected_input_count": nonselected_input_count,
    }


def chunks(
    rows: Iterable[dict[str, Any]],
    size: int,
) -> Iterable[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []

    for row in rows:
        batch.append(row)

        if len(batch) >= size:
            yield batch
            batch = []

    if batch:
        yield batch


def build_feature_native_streaming_quote_outcome_replay(
    *,
    selected_leg_rows_path: Path,
    option_rows_path: Path,
    output_dir: Path,
    legacy_outcome_rows_path: Optional[Path] = None,
    max_exit_search_days: int = 10,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    enforce_production_contract: bool = True,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    rows_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_rows.jsonl"
    )
    complete_ids_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_complete_ids.csv"
    )
    partial_rows_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_partial_rows.jsonl"
    )
    complete_sample_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_complete_sample.jsonl"
    )
    partial_sample_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_partial_sample.jsonl"
    )
    strategy_summary_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_strategy_summary.csv"
    )
    horizon_summary_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_horizon_summary.csv"
    )
    map_status_summary_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_map_status_summary.csv"
    )
    legacy_comparison_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_legacy_comparison.csv"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_quote_outcome_summary.json"
    )

    contract = scan_leg_contract(selected_leg_rows_path)
    quote_index, quote_index_stats = _build_quote_index(
        option_rows_path=option_rows_path,
        needed_symbols=contract["needed_option_symbols"],
    )
    legacy_keys = load_legacy_keys(legacy_outcome_rows_path)

    output_count = 0
    complete_count = 0
    partial_count = 0
    unique_outcome_ids: set[str] = set()
    duplicate_outcome_id_count = 0
    output_keys: set[tuple[str, str, str, int]] = set()
    strategy_output_counts: Counter[str] = Counter()
    strategy_complete_counts: Counter[str] = Counter()
    horizon_output_counts: Counter[int] = Counter()
    horizon_complete_counts: Counter[int] = Counter()
    map_status_output_counts: Counter[str] = Counter()
    map_status_complete_counts: Counter[str] = Counter()
    data_state_counts: Counter[str] = Counter()
    outcome_state_counts: Counter[str] = Counter()
    missing_reason_counts: Counter[str] = Counter()
    exit_offset_counts: Counter[str] = Counter()
    bounded_count = 0
    unbounded_complete_count = 0
    lower_bound_violation_count = 0
    future_outcome_availability_count = 0
    outcome_availability_mismatch_count = 0
    complete_sample: list[dict[str, Any]] = []
    partial_sample: list[dict[str, Any]] = []
    complete_id_rows: list[dict[str, Any]] = []

    with (
        rows_path.open("w", encoding="utf-8") as rows_handle,
        partial_rows_path.open("w", encoding="utf-8") as partial_handle,
    ):
        for batch in chunks(
            read_jsonl(selected_leg_rows_path),
            chunk_size,
        ):
            outcome_rows, _ = (
                build_historical_strategy_quote_outcome_rows(
                    leg_rows=batch,
                    quote_index=quote_index,
                    max_exit_search_days=max_exit_search_days,
                )
            )

            for row in outcome_rows:
                output_count += 1
                outcome_id = quote_outcome_id(row)

                if outcome_id in unique_outcome_ids:
                    duplicate_outcome_id_count += 1

                unique_outcome_ids.add(outcome_id)
                key = leg_row_key(row)
                output_keys.add(key)
                strategy = key[2]
                horizon = key[3]
                map_status = clean(row.get("strategy_map_status"))
                strategy_output_counts[strategy] += 1
                horizon_output_counts[horizon] += 1
                map_status_output_counts[map_status] += 1
                data_state = clean(row.get("data_state"))
                outcome_state = clean(row.get("outcome_state"))
                data_state_counts[data_state] += 1
                outcome_state_counts[outcome_state] += 1

                for reason in (
                    row.get("missing_exit_quote_reasons")
                    or []
                ):
                    missing_reason_counts[clean(reason)] += 1

                decision_date = parse_date(
                    row.get("decision_date")
                    or row.get("date")
                )
                outcome_date = parse_date(row.get("outcome_date"))
                availability_date = parse_date(
                    row.get("outcome_availability_date")
                )

                if (
                    outcome_date is not None
                    and availability_date is not None
                    and outcome_date != availability_date
                ):
                    outcome_availability_mismatch_count += 1

                if (
                    decision_date is not None
                    and availability_date is not None
                    and availability_date <= decision_date
                ):
                    future_outcome_availability_count += 1

                target_exit = parse_date(
                    row.get("target_exit_date")
                )

                if (
                    target_exit is not None
                    and outcome_date is not None
                ):
                    offset = (
                        outcome_date - target_exit
                    ).days
                    exit_offset_counts[str(offset)] += 1

                if data_state == "complete":
                    complete_count += 1
                    strategy_complete_counts[strategy] += 1
                    horizon_complete_counts[horizon] += 1
                    map_status_complete_counts[map_status] += 1

                    if row.get(
                        "pnl_was_theoretically_bounded"
                    ):
                        bounded_count += 1
                    else:
                        unbounded_complete_count += 1

                    adjusted_return = number(
                        row.get("strategy_adjusted_return")
                    )

                    if (
                        adjusted_return is not None
                        and adjusted_return < -1.000000001
                    ):
                        lower_bound_violation_count += 1

                    complete_id_rows.append(
                        {
                            "quote_outcome_id": outcome_id,
                            "source_leg_selection_id": source_leg_id(row),
                            "symbol": key[0],
                            "decision_date": key[1],
                            "strategy": strategy,
                            "holding_period_days": horizon,
                            "outcome_date": date_text(
                                row.get("outcome_date")
                            ),
                            "strategy_adjusted_return": adjusted_return,
                            "strategy_map_status": map_status,
                            "economic_map_score": row.get(
                                "economic_map_score"
                            ),
                        }
                    )

                    if len(complete_sample) < 200:
                        complete_sample.append(row)
                else:
                    partial_count += 1
                    partial_handle.write(
                        json.dumps(
                            row,
                            sort_keys=True,
                            default=str,
                        )
                        + "\n"
                    )

                    if len(partial_sample) < 200:
                        partial_sample.append(row)

                rows_handle.write(
                    json.dumps(
                        row,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )

    write_csv(
        complete_ids_path,
        complete_id_rows,
        (
            "quote_outcome_id",
            "source_leg_selection_id",
            "symbol",
            "decision_date",
            "strategy",
            "holding_period_days",
            "outcome_date",
            "strategy_adjusted_return",
            "strategy_map_status",
            "economic_map_score",
        ),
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

    strategy_summary_rows = []

    for strategy in sorted(strategy_output_counts):
        strategy_summary_rows.append(
            {
                "strategy": strategy,
                "output_row_count": strategy_output_counts[strategy],
                "complete_outcome_row_count": (
                    strategy_complete_counts[strategy]
                ),
                "partial_outcome_row_count": (
                    strategy_output_counts[strategy]
                    - strategy_complete_counts[strategy]
                ),
                "completion_rate": (
                    strategy_complete_counts[strategy]
                    / strategy_output_counts[strategy]
                    if strategy_output_counts[strategy]
                    else 0.0
                ),
            }
        )

    write_csv(
        strategy_summary_path,
        strategy_summary_rows,
        (
            "strategy",
            "output_row_count",
            "complete_outcome_row_count",
            "partial_outcome_row_count",
            "completion_rate",
        ),
    )

    horizon_summary_rows = []

    for horizon in sorted(horizon_output_counts):
        horizon_summary_rows.append(
            {
                "holding_period_days": horizon,
                "output_row_count": horizon_output_counts[horizon],
                "complete_outcome_row_count": (
                    horizon_complete_counts[horizon]
                ),
                "partial_outcome_row_count": (
                    horizon_output_counts[horizon]
                    - horizon_complete_counts[horizon]
                ),
                "completion_rate": (
                    horizon_complete_counts[horizon]
                    / horizon_output_counts[horizon]
                    if horizon_output_counts[horizon]
                    else 0.0
                ),
            }
        )

    write_csv(
        horizon_summary_path,
        horizon_summary_rows,
        (
            "holding_period_days",
            "output_row_count",
            "complete_outcome_row_count",
            "partial_outcome_row_count",
            "completion_rate",
        ),
    )

    map_status_rows = []

    for status in sorted(map_status_output_counts):
        map_status_rows.append(
            {
                "strategy_map_status": status,
                "output_row_count": map_status_output_counts[status],
                "complete_outcome_row_count": (
                    map_status_complete_counts[status]
                ),
                "partial_outcome_row_count": (
                    map_status_output_counts[status]
                    - map_status_complete_counts[status]
                ),
                "completion_rate": (
                    map_status_complete_counts[status]
                    / map_status_output_counts[status]
                    if map_status_output_counts[status]
                    else 0.0
                ),
            }
        )

    write_csv(
        map_status_summary_path,
        map_status_rows,
        (
            "strategy_map_status",
            "output_row_count",
            "complete_outcome_row_count",
            "partial_outcome_row_count",
            "completion_rate",
        ),
    )

    overlap_keys = output_keys & legacy_keys
    feature_native_only_keys = output_keys - legacy_keys
    legacy_only_keys = legacy_keys - output_keys
    comparison_rows = []

    for strategy in sorted(
        set(strategy_output_counts)
        | {key[2] for key in legacy_keys}
    ):
        current = {
            key
            for key in output_keys
            if key[2] == strategy
        }
        legacy = {
            key
            for key in legacy_keys
            if key[2] == strategy
        }
        comparison_rows.append(
            {
                "strategy": strategy,
                "feature_native_outcome_key_count": len(current),
                "legacy_outcome_key_count": len(legacy),
                "overlap_key_count": len(current & legacy),
                "feature_native_only_key_count": len(current - legacy),
                "legacy_only_key_count": len(legacy - current),
            }
        )

    write_csv(
        legacy_comparison_path,
        comparison_rows,
        (
            "strategy",
            "feature_native_outcome_key_count",
            "legacy_outcome_key_count",
            "overlap_key_count",
            "feature_native_only_key_count",
            "legacy_only_key_count",
        ),
    )

    blockers: list[str] = []

    if enforce_production_contract:
        if contract["row_count"] != 77470:
            blockers.append(
                "selected_leg_input_count_not_77470"
            )

        if contract["unique_leg_id_count"] != 77470:
            blockers.append(
                "unique_leg_selection_id_count_not_77470"
            )

        if quote_index_stats["source_option_row_count"] != 3940855:
            blockers.append(
                "source_option_row_count_not_3940855"
            )

        if len(contract["strategy_counts"]) != 10:
            blockers.append(
                "input_selected_strategy_count_not_10"
            )

        if set(contract["horizon_counts"]) != {5, 10, 21, 45}:
            blockers.append(
                "input_holding_period_set_not_5_10_21_45"
            )

    if contract["duplicate_leg_id_count"] != 0:
        blockers.append("duplicate_source_leg_selection_ids")

    if contract["duplicate_leg_key_count"] != 0:
        blockers.append("duplicate_source_strategy_horizon_keys")

    if contract["invalid_key_count"] != 0:
        blockers.append("invalid_source_leg_keys")

    if contract["invalid_horizon_count"] != 0:
        blockers.append("invalid_source_holding_periods")

    if contract["invalid_selected_leg_count"] != 0:
        blockers.append("invalid_selected_legs")

    if contract["nonselected_input_count"] != 0:
        blockers.append("nonselected_rows_in_selected_input")

    if output_count != contract["row_count"]:
        blockers.append("output_input_row_count_mismatch")

    if complete_count + partial_count != output_count:
        blockers.append("complete_partial_partition_mismatch")

    if duplicate_outcome_id_count != 0:
        blockers.append("duplicate_quote_outcome_ids")

    if complete_count == 0:
        blockers.append("no_complete_quote_outcomes")

    if lower_bound_violation_count != 0:
        blockers.append("theoretical_lower_bound_violations")

    if future_outcome_availability_count != 0:
        blockers.append("outcome_available_on_or_before_decision")

    if outcome_availability_mismatch_count != 0:
        blockers.append("outcome_availability_date_mismatch")

    summary = {
        "adapter_type": (
            "feature_native_streaming_quote_outcome_replay_builder"
        ),
        "artifact_type": (
            "signalforge_feature_native_historical_strategy_quote_outcome_rows"
        ),
        "contract": "historical_strategy_quote_outcome_rows",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_leg_row_count": contract["row_count"],
        "unique_source_leg_selection_id_count": (
            contract["unique_leg_id_count"]
        ),
        "duplicate_source_leg_selection_id_count": (
            contract["duplicate_leg_id_count"]
        ),
        "needed_option_symbol_count": (
            contract["needed_option_symbol_count"]
        ),
        "output_row_count": output_count,
        "unique_quote_outcome_id_count": len(unique_outcome_ids),
        "duplicate_quote_outcome_id_count": (
            duplicate_outcome_id_count
        ),
        "complete_outcome_row_count": complete_count,
        "partial_outcome_row_count": partial_count,
        "completion_rate": (
            complete_count / output_count
            if output_count
            else 0.0
        ),
        "strategy_count": len(strategy_output_counts),
        "holding_periods": sorted(horizon_output_counts),
        "strategy_counts": dict(
            sorted(strategy_output_counts.items())
        ),
        "strategy_complete_counts": dict(
            sorted(strategy_complete_counts.items())
        ),
        "holding_period_counts": {
            str(key): value
            for key, value
            in sorted(horizon_output_counts.items())
        },
        "holding_period_complete_counts": {
            str(key): value
            for key, value
            in sorted(horizon_complete_counts.items())
        },
        "map_status_counts": dict(
            sorted(map_status_output_counts.items())
        ),
        "map_status_complete_counts": dict(
            sorted(map_status_complete_counts.items())
        ),
        "data_state_counts": dict(
            sorted(data_state_counts.items())
        ),
        "outcome_state_counts": dict(
            sorted(outcome_state_counts.items())
        ),
        "missing_reason_counts": dict(
            sorted(missing_reason_counts.items())
        ),
        "exit_offset_day_counts": dict(
            sorted(exit_offset_counts.items())
        ),
        "pnl_was_theoretically_bounded_count": bounded_count,
        "complete_rows_not_requiring_bound_count": (
            unbounded_complete_count
        ),
        "theoretical_lower_bound_violation_count": (
            lower_bound_violation_count
        ),
        "future_outcome_availability_violation_count": (
            future_outcome_availability_count
        ),
        "outcome_availability_date_mismatch_count": (
            outcome_availability_mismatch_count
        ),
        "quote_index": quote_index_stats,
        "legacy_stage17_comparison": {
            "legacy_rows_provided": (
                legacy_outcome_rows_path is not None
            ),
            "legacy_outcome_key_count": len(legacy_keys),
            "overlap_key_count": len(overlap_keys),
            "feature_native_only_key_count": len(
                feature_native_only_keys
            ),
            "legacy_only_key_count": len(legacy_only_keys),
            "feature_native_expands_outcome_universe": (
                len(output_keys) > len(legacy_keys)
                if legacy_keys
                else None
            ),
        },
        "core_ownership": {
            "outcome_row_owner": (
                "signalforge.backtesting."
                "historical_strategy_quote_outcome_rows_builder"
            ),
            "maximum_loss_owner": (
                "signalforge.engines.execution."
                "capacity_policy.entry_max_loss_per_contract"
            ),
            "bounded_pnl_owner": (
                "signalforge.engines.execution."
                "capacity_policy.execution_adjusted_pnl_per_contract"
            ),
            "outcome_logic_reimplemented": False,
            "streaming_adapter_role": (
                "chunking_and_summary_aggregation_only"
            ),
        },
        "recommended_next_action": (
            "run_feature_native_walk_forward_expectancy_on_complete_outcomes"
            if not blockers
            else "resolve_feature_native_quote_outcome_replay_blockers"
        ),
        "parameters": {
            "max_exit_search_days": max_exit_search_days,
            "chunk_size": chunk_size,
        },
        "paths": {
            "rows_path": str(rows_path),
            "complete_ids_path": str(complete_ids_path),
            "partial_rows_path": str(partial_rows_path),
            "complete_sample_path": str(complete_sample_path),
            "partial_sample_path": str(partial_sample_path),
            "strategy_summary_path": str(strategy_summary_path),
            "horizon_summary_path": str(horizon_summary_path),
            "map_status_summary_path": str(map_status_summary_path),
            "legacy_comparison_path": str(legacy_comparison_path),
            "summary_path": str(summary_path),
        },
        "inputs": {
            "selected_leg_rows_path": str(selected_leg_rows_path),
            "selected_leg_rows_sha256": sha256(selected_leg_rows_path),
            "option_rows_path": str(option_rows_path),
            "option_rows_sha256": sha256(option_rows_path),
            "legacy_outcome_rows_path": (
                str(legacy_outcome_rows_path)
                if legacy_outcome_rows_path
                else None
            ),
            "legacy_outcome_rows_sha256": (
                sha256(legacy_outcome_rows_path)
                if legacy_outcome_rows_path
                else None
            ),
        },
        "source_modification_performed": False,
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }

    write_json(summary_path, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--selected-leg-rows",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--option-rows",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--legacy-outcome-rows",
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--max-exit-search-days",
        type=int,
        default=10,
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
    )
    args = parser.parse_args()

    summary = build_feature_native_streaming_quote_outcome_replay(
        selected_leg_rows_path=args.selected_leg_rows.resolve(),
        option_rows_path=args.option_rows.resolve(),
        legacy_outcome_rows_path=(
            args.legacy_outcome_rows.resolve()
            if args.legacy_outcome_rows
            else None
        ),
        output_dir=args.output_dir.resolve(),
        max_exit_search_days=args.max_exit_search_days,
        chunk_size=args.chunk_size,
        enforce_production_contract=True,
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
