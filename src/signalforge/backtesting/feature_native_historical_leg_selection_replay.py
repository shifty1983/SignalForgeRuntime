from __future__ import annotations

# _FEATURE_NATIVE_CONSTRUCTION_LEG_SELECTION_REPLAY_V1

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Optional

from signalforge.engines.strategy_selection.leg_selection import (
    select_legs_for_candidate,
)


SCHEMA_VERSION = (
    "signalforge_feature_native_construction_leg_selection_replay.v1.1"
)

_FEATURE_NATIVE_TERM_STRUCTURE_REPLAY_V1 = True


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def date_text(value: Any) -> str:
    text = clean(value)
    return text[:10] if len(text) >= 10 else ""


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


def candidate_key(
    row: Mapping[str, Any],
) -> tuple[str, str]:
    return (
        clean(
            row.get("symbol")
            or row.get("underlying_symbol")
        ).upper(),
        date_text(
            row.get("decision_date")
            or row.get("date")
            or row.get("quote_date")
        ),
    )


def option_key(
    row: Mapping[str, Any],
) -> tuple[str, str]:
    return (
        clean(
            row.get("underlying_symbol")
            or row.get("underlying")
            or row.get("symbol")
        ).upper(),
        date_text(
            row.get("quote_date")
            or row.get("date")
            or row.get("snapshot_date")
        ),
    )


def strategy_horizon_key(
    row: Mapping[str, Any],
) -> tuple[str, str, str, int]:
    symbol, decision_date = candidate_key(row)

    try:
        horizon = int(row.get("holding_period_days"))
    except (TypeError, ValueError):
        horizon = 0

    return (
        symbol,
        decision_date,
        clean(row.get("strategy")),
        horizon,
    )


def source_candidate_id(
    row: Mapping[str, Any],
) -> str:
    value = clean(
        row.get("strategy_candidate_id")
        or row.get("candidate_row_id")
        or row.get("decision_row_id")
    )

    if value:
        return value

    symbol, decision_date, strategy, horizon = (
        strategy_horizon_key(row)
    )
    return (
        f"{decision_date}_{symbol}_{strategy}"
        f"__{horizon}d__generated"
    )


def load_legacy_keys(
    path: Optional[Path],
) -> set[tuple[str, str, str, int]]:
    if path is None:
        return set()

    return {
        strategy_horizon_key(row)
        for row in read_jsonl(path)
        if all(strategy_horizon_key(row)[:3])
        and strategy_horizon_key(row)[3] > 0
    }


def scan_candidate_contract(
    path: Path,
) -> dict[str, Any]:
    row_count = 0
    unique_ids: set[str] = set()
    duplicate_ids = 0
    needed_symbol_dates: set[tuple[str, str]] = set()
    strategy_counts: Counter[str] = Counter()
    horizon_counts: Counter[int] = Counter()
    map_status_counts: Counter[str] = Counter()
    family_status_counts: Counter[str] = Counter()
    invalid_key_count = 0
    invalid_horizon_count = 0
    nonqualified_input_count = 0

    for row in read_jsonl(path):
        row_count += 1
        candidate_id = source_candidate_id(row)

        if candidate_id in unique_ids:
            duplicate_ids += 1

        unique_ids.add(candidate_id)
        symbol, decision_date = candidate_key(row)

        if not symbol or not decision_date:
            invalid_key_count += 1
        else:
            needed_symbol_dates.add((symbol, decision_date))

        strategy = clean(row.get("strategy"))
        strategy_counts[strategy] += 1

        try:
            horizon = int(row.get("holding_period_days"))
        except (TypeError, ValueError):
            horizon = 0

        if horizon <= 0:
            invalid_horizon_count += 1
        else:
            horizon_counts[horizon] += 1

        map_status_counts[
            clean(row.get("strategy_map_status"))
        ] += 1
        family_status_counts[
            clean(row.get("strategy_family_status"))
        ] += 1

        if not row.get("can_backtest_new_entry"):
            nonqualified_input_count += 1

    return {
        "row_count": row_count,
        "unique_candidate_id_count": len(unique_ids),
        "duplicate_candidate_id_count": duplicate_ids,
        "needed_symbol_dates": needed_symbol_dates,
        "needed_symbol_date_count": len(needed_symbol_dates),
        "strategy_counts": strategy_counts,
        "horizon_counts": horizon_counts,
        "map_status_counts": map_status_counts,
        "family_status_counts": family_status_counts,
        "invalid_key_count": invalid_key_count,
        "invalid_horizon_count": invalid_horizon_count,
        "nonqualified_input_count": nonqualified_input_count,
    }


def build_option_index(
    *,
    option_rows_path: Path,
    needed_symbol_dates: set[tuple[str, str]],
) -> tuple[
    dict[tuple[str, str], list[dict[str, Any]]],
    dict[str, Any],
]:
    index: dict[
        tuple[str, str],
        list[dict[str, Any]],
    ] = defaultdict(list)
    source_row_count = 0
    indexed_row_count = 0
    rejected_counts: Counter[str] = Counter()

    for row in read_jsonl(option_rows_path):
        source_row_count += 1
        symbol, quote_date = option_key(row)

        if not symbol:
            rejected_counts["missing_underlying_symbol"] += 1
            continue

        if not quote_date:
            rejected_counts["missing_quote_date"] += 1
            continue

        key = (symbol, quote_date)

        if key not in needed_symbol_dates:
            continue

        index[key].append(row)
        indexed_row_count += 1

    return dict(index), {
        "source_option_row_count": source_row_count,
        "indexed_option_row_count": indexed_row_count,
        "indexed_symbol_date_count": len(index),
        "option_index_rejected_counts": dict(
            sorted(rejected_counts.items())
        ),
    }


def selected_output_row(
    *,
    candidate: Mapping[str, Any],
    selection: Mapping[str, Any],
) -> dict[str, Any]:
    candidate_id = source_candidate_id(candidate)
    output = dict(candidate)
    output.update(
        {
            "adapter_type": (
                "feature_native_historical_construction_leg_selection_builder"
            ),
            "artifact_type": (
                "signalforge_historical_strategy_leg_selection_row"
            ),
            "contract": "historical_strategy_leg_selection_rows",
            "schema_version": SCHEMA_VERSION,
            "leg_selection_id": f"{candidate_id}__legs",
            "source_strategy_candidate_id": candidate_id,
            "construction_owner": (
                "signalforge.engines.strategy_selection.leg_selection"
            ),
            "candidate_source": (
                candidate.get("candidate_source")
                or "feature_native_core_concrete_strategy_map"
            ),
        }
    )
    output.update(dict(selection))
    return output


def blocked_output_row(
    *,
    candidate: Mapping[str, Any],
    selection: Mapping[str, Any],
) -> dict[str, Any]:
    symbol, decision_date, strategy, horizon = (
        strategy_horizon_key(candidate)
    )

    return {
        "artifact_type": (
            "signalforge_feature_native_leg_selection_rejection"
        ),
        "schema_version": SCHEMA_VERSION,
        "source_strategy_candidate_id": source_candidate_id(candidate),
        "symbol": symbol,
        "decision_date": decision_date,
        "strategy": strategy,
        "holding_period_days": horizon,
        "strategy_map_status": candidate.get("strategy_map_status"),
        "strategy_family_status": candidate.get(
            "strategy_family_status"
        ),
        "asset_thesis_score": candidate.get("asset_thesis_score"),
        "option_structure_score": candidate.get(
            "option_structure_score"
        ),
        "regime_context_score": candidate.get("regime_context_score"),
        "economic_map_score": candidate.get("economic_map_score"),
        "leg_selection_state": selection.get("leg_selection_state"),
        "leg_selection_block_reasons": selection.get(
            "leg_selection_block_reasons"
        ),
        "execution_rule_validation": selection.get(
            "execution_rule_validation"
        ),
        "rejected_selection_rule": selection.get(
            "rejected_selection_rule"
        ),
    }


def build_feature_native_construction_leg_selection_replay(
    *,
    qualified_candidate_rows_path: Path,
    option_rows_path: Path,
    output_dir: Path,
    legacy_leg_rows_path: Optional[Path] = None,
    max_spread_pct: float = 0.50,
    exit_buffer_days: int = 1,
    enforce_production_contract: bool = True,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    selected_rows_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_rows.jsonl"
    )
    rejected_rows_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_rejections.jsonl"
    )
    selected_sample_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_sample.jsonl"
    )
    rejected_sample_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_rejection_sample.jsonl"
    )
    strategy_summary_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_strategy_summary.csv"
    )
    horizon_summary_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_horizon_summary.csv"
    )
    legacy_comparison_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_legacy_comparison.csv"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_historical_strategy_leg_selection_summary.json"
    )

    contract = scan_candidate_contract(qualified_candidate_rows_path)
    option_index, option_stats = build_option_index(
        option_rows_path=option_rows_path,
        needed_symbol_dates=contract["needed_symbol_dates"],
    )
    legacy_keys = load_legacy_keys(legacy_leg_rows_path)

    selected_count = 0
    blocked_count = 0
    missing_option_group_count = 0
    selected_candidate_ids: set[str] = set()
    duplicate_selected_id_count = 0
    selected_keys: set[tuple[str, str, str, int]] = set()
    strategy_selected_counts: Counter[str] = Counter()
    strategy_blocked_counts: Counter[str] = Counter()
    strategy_input_counts: Counter[str] = Counter()
    horizon_selected_counts: Counter[int] = Counter()
    horizon_blocked_counts: Counter[int] = Counter()
    block_reason_counts: Counter[str] = Counter()
    selection_rule_counts: Counter[str] = Counter()
    selected_leg_count_distribution: Counter[str] = Counter()
    selected_map_status_counts: Counter[str] = Counter()
    blocked_map_status_counts: Counter[str] = Counter()
    execution_validation_block_count = 0
    selected_sample: list[dict[str, Any]] = []
    rejected_sample: list[dict[str, Any]] = []

    with (
        selected_rows_path.open("w", encoding="utf-8") as selected_handle,
        rejected_rows_path.open("w", encoding="utf-8") as rejected_handle,
    ):
        for candidate in read_jsonl(qualified_candidate_rows_path):
            symbol, decision_date = candidate_key(candidate)
            strategy = clean(candidate.get("strategy"))
            strategy_input_counts[strategy] += 1

            try:
                horizon = int(candidate.get("holding_period_days"))
            except (TypeError, ValueError):
                horizon = 0

            options = option_index.get(
                (symbol, decision_date),
                [],
            )

            if not options:
                selection = {
                    "leg_selection_state": "blocked",
                    "leg_selection_block_reasons": [
                        "missing_option_rows_for_candidate_symbol_date"
                    ],
                    "selection_rule": None,
                    "selection_assumptions": [],
                    "selected_leg_count": 0,
                    "selected_legs": [],
                    "entry_net_mid_debit": None,
                    "entry_net_mid_credit": None,
                    "data_state": "partial_leg_selection_missing",
                }
                missing_option_group_count += 1
            else:
                selection = select_legs_for_candidate(
                    candidate=candidate,
                    options=options,
                    max_spread_pct=max_spread_pct,
                    exit_buffer_days=exit_buffer_days,
                )

            state = clean(
                selection.get("leg_selection_state")
            ).lower()

            if state == "selected":
                output = selected_output_row(
                    candidate=candidate,
                    selection=selection,
                )
                candidate_id = source_candidate_id(candidate)

                if candidate_id in selected_candidate_ids:
                    duplicate_selected_id_count += 1

                selected_candidate_ids.add(candidate_id)
                selected_key = strategy_horizon_key(candidate)
                selected_keys.add(selected_key)
                selected_handle.write(
                    json.dumps(
                        output,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )
                selected_count += 1
                strategy_selected_counts[strategy] += 1
                horizon_selected_counts[horizon] += 1
                selected_map_status_counts[
                    clean(candidate.get("strategy_map_status"))
                ] += 1
                selection_rule_counts[
                    clean(selection.get("selection_rule"))
                ] += 1
                selected_leg_count_distribution[
                    str(selection.get("selected_leg_count"))
                ] += 1

                if len(selected_sample) < 200:
                    selected_sample.append(output)
            else:
                compact = blocked_output_row(
                    candidate=candidate,
                    selection=selection,
                )
                rejected_handle.write(
                    json.dumps(
                        compact,
                        sort_keys=True,
                        default=str,
                    )
                    + "\n"
                )
                blocked_count += 1
                strategy_blocked_counts[strategy] += 1
                horizon_blocked_counts[horizon] += 1
                blocked_map_status_counts[
                    clean(candidate.get("strategy_map_status"))
                ] += 1

                reasons = selection.get(
                    "leg_selection_block_reasons"
                ) or ["unknown"]

                for reason in reasons:
                    block_reason_counts[clean(reason)] += 1

                if selection.get("execution_rule_validation"):
                    execution_validation_block_count += 1

                if len(rejected_sample) < 200:
                    rejected_sample.append(compact)

    selected_sample_path.write_text(
        "".join(
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in selected_sample
        ),
        encoding="utf-8",
    )
    rejected_sample_path.write_text(
        "".join(
            json.dumps(
                row,
                sort_keys=True,
                default=str,
            )
            + "\n"
            for row in rejected_sample
        ),
        encoding="utf-8",
    )

    strategies = sorted(strategy_input_counts)
    strategy_summary_rows = [
        {
            "strategy": strategy,
            "input_qualified_candidate_count": (
                strategy_input_counts[strategy]
            ),
            "selected_leg_row_count": (
                strategy_selected_counts[strategy]
            ),
            "blocked_leg_row_count": (
                strategy_blocked_counts[strategy]
            ),
            "selection_rate": (
                strategy_selected_counts[strategy]
                / strategy_input_counts[strategy]
                if strategy_input_counts[strategy]
                else 0.0
            ),
        }
        for strategy in strategies
    ]
    write_csv(
        strategy_summary_path,
        strategy_summary_rows,
        (
            "strategy",
            "input_qualified_candidate_count",
            "selected_leg_row_count",
            "blocked_leg_row_count",
            "selection_rate",
        ),
    )

    horizons = sorted(
        set(contract["horizon_counts"])
        | set(horizon_selected_counts)
        | set(horizon_blocked_counts)
    )
    horizon_summary_rows = [
        {
            "holding_period_days": horizon,
            "input_qualified_candidate_count": (
                contract["horizon_counts"][horizon]
            ),
            "selected_leg_row_count": (
                horizon_selected_counts[horizon]
            ),
            "blocked_leg_row_count": (
                horizon_blocked_counts[horizon]
            ),
            "selection_rate": (
                horizon_selected_counts[horizon]
                / contract["horizon_counts"][horizon]
                if contract["horizon_counts"][horizon]
                else 0.0
            ),
        }
        for horizon in horizons
    ]
    write_csv(
        horizon_summary_path,
        horizon_summary_rows,
        (
            "holding_period_days",
            "input_qualified_candidate_count",
            "selected_leg_row_count",
            "blocked_leg_row_count",
            "selection_rate",
        ),
    )

    comparison_rows = []
    all_comparison_strategies = sorted(
        set(strategies)
        | {key[2] for key in legacy_keys}
    )

    for strategy in all_comparison_strategies:
        current = {
            key
            for key in selected_keys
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
                "feature_native_selected_key_count": len(current),
                "legacy_selected_key_count": len(legacy),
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
            "feature_native_selected_key_count",
            "legacy_selected_key_count",
            "overlap_key_count",
            "feature_native_only_key_count",
            "legacy_only_key_count",
        ),
    )

    overlap_keys = selected_keys & legacy_keys
    feature_native_only_keys = selected_keys - legacy_keys
    legacy_only_keys = legacy_keys - selected_keys

    blockers: list[str] = []

    if enforce_production_contract:
        if contract["row_count"] <= 0:
            blockers.append(
                "no_qualified_candidate_input_rows"
            )

        if (
            contract["unique_candidate_id_count"]
            != contract["row_count"]
        ):
            blockers.append(
                "qualified_candidate_id_count_mismatch"
            )

        if option_stats["source_option_row_count"] != 3940855:
            blockers.append(
                "source_option_row_count_not_3940855"
            )

        if len(strategies) != 10:
            blockers.append("input_strategy_count_not_10")

        if set(contract["horizon_counts"]) != {5, 10, 21, 45}:
            blockers.append(
                "input_holding_period_set_not_5_10_21_45"
            )

    if contract["duplicate_candidate_id_count"] != 0:
        blockers.append("duplicate_source_candidate_ids")

    if contract["invalid_key_count"] != 0:
        blockers.append("invalid_source_candidate_keys")

    if contract["invalid_horizon_count"] != 0:
        blockers.append("invalid_source_holding_periods")

    if contract["nonqualified_input_count"] != 0:
        blockers.append("nonqualified_rows_in_qualified_input")

    if missing_option_group_count != 0:
        blockers.append("missing_option_groups_for_qualified_candidates")

    if selected_count == 0:
        blockers.append("no_selected_leg_rows")

    if selected_count + blocked_count != contract["row_count"]:
        blockers.append("selected_blocked_partition_mismatch")

    if duplicate_selected_id_count != 0:
        blockers.append("duplicate_selected_source_candidate_ids")

    summary = {
        "adapter_type": (
            "feature_native_historical_construction_leg_selection_builder"
        ),
        "artifact_type": (
            "signalforge_feature_native_historical_strategy_leg_selection"
        ),
        "contract": "historical_strategy_leg_selection_rows",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_qualified_candidate_row_count": (
            contract["row_count"]
        ),
        "unique_source_candidate_id_count": (
            contract["unique_candidate_id_count"]
        ),
        "duplicate_source_candidate_id_count": (
            contract["duplicate_candidate_id_count"]
        ),
        "needed_symbol_date_count": (
            contract["needed_symbol_date_count"]
        ),
        "input_strategy_count": len(strategies),
        "input_holding_periods": sorted(
            contract["horizon_counts"]
        ),
        "selected_leg_row_count": selected_count,
        "blocked_leg_row_count": blocked_count,
        "selection_rate": (
            selected_count / contract["row_count"]
            if contract["row_count"]
            else 0.0
        ),
        "missing_option_group_count": (
            missing_option_group_count
        ),
        "unique_selected_source_candidate_id_count": len(
            selected_candidate_ids
        ),
        "duplicate_selected_source_candidate_id_count": (
            duplicate_selected_id_count
        ),
        "selected_strategy_count": len(
            strategy_selected_counts
        ),
        "strategy_input_counts": dict(
            sorted(strategy_input_counts.items())
        ),
        "strategy_selected_counts": dict(
            sorted(strategy_selected_counts.items())
        ),
        "strategy_blocked_counts": dict(
            sorted(strategy_blocked_counts.items())
        ),
        "horizon_input_counts": {
            str(key): value
            for key, value
            in sorted(contract["horizon_counts"].items())
        },
        "horizon_selected_counts": {
            str(key): value
            for key, value
            in sorted(horizon_selected_counts.items())
        },
        "horizon_blocked_counts": {
            str(key): value
            for key, value
            in sorted(horizon_blocked_counts.items())
        },
        "selected_map_status_counts": dict(
            sorted(selected_map_status_counts.items())
        ),
        "blocked_map_status_counts": dict(
            sorted(blocked_map_status_counts.items())
        ),
        "selection_rule_counts": dict(
            sorted(selection_rule_counts.items())
        ),
        "selected_leg_count_distribution": dict(
            sorted(selected_leg_count_distribution.items())
        ),
        "block_reason_counts": dict(
            sorted(block_reason_counts.items())
        ),
        "execution_rule_validation_block_count": (
            execution_validation_block_count
        ),
        "option_index": option_stats,
        "legacy_stage16_comparison": {
            "legacy_rows_provided": legacy_leg_rows_path is not None,
            "legacy_selected_key_count": len(legacy_keys),
            "overlap_key_count": len(overlap_keys),
            "feature_native_only_key_count": len(
                feature_native_only_keys
            ),
            "legacy_only_key_count": len(legacy_only_keys),
            "feature_native_expands_selected_universe": (
                len(selected_keys) > len(legacy_keys)
                if legacy_keys
                else None
            ),
        },
        "core_ownership": {
            "construction_and_leg_selection_owner": (
                "signalforge.engines.strategy_selection.leg_selection"
            ),
            "vertical_pair_owner": (
                "signalforge.engines.strategy_selection.vertical_pair_search"
            ),
            "execution_rule_validation_owner": (
                "signalforge.engines.strategy_selection."
                "leg_execution_rule_alignment"
            ),
            "backtesting_logic_reimplemented": False,
        },
        "recommended_next_action": (
            "run_feature_native_streaming_quote_outcome_replay"
            if not blockers
            else "resolve_feature_native_construction_leg_selection_blockers"
        ),
        "parameters": {
            "max_spread_pct": max_spread_pct,
            "exit_buffer_days": exit_buffer_days,
        },
        "paths": {
            "selected_rows_path": str(selected_rows_path),
            "rejected_rows_path": str(rejected_rows_path),
            "selected_sample_path": str(selected_sample_path),
            "rejected_sample_path": str(rejected_sample_path),
            "strategy_summary_path": str(strategy_summary_path),
            "horizon_summary_path": str(horizon_summary_path),
            "legacy_comparison_path": str(legacy_comparison_path),
            "summary_path": str(summary_path),
        },
        "inputs": {
            "qualified_candidate_rows_path": str(
                qualified_candidate_rows_path
            ),
            "qualified_candidate_rows_sha256": sha256(
                qualified_candidate_rows_path
            ),
            "option_rows_path": str(option_rows_path),
            "option_rows_sha256": sha256(option_rows_path),
            "legacy_leg_rows_path": (
                str(legacy_leg_rows_path)
                if legacy_leg_rows_path
                else None
            ),
            "legacy_leg_rows_sha256": (
                sha256(legacy_leg_rows_path)
                if legacy_leg_rows_path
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
        "--qualified-candidate-rows",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--option-rows",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--legacy-leg-rows",
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--max-spread-pct",
        type=float,
        default=0.50,
    )
    parser.add_argument(
        "--exit-buffer-days",
        type=int,
        default=1,
    )
    args = parser.parse_args()

    summary = build_feature_native_construction_leg_selection_replay(
        qualified_candidate_rows_path=(
            args.qualified_candidate_rows.resolve()
        ),
        option_rows_path=args.option_rows.resolve(),
        legacy_leg_rows_path=(
            args.legacy_leg_rows.resolve()
            if args.legacy_leg_rows
            else None
        ),
        output_dir=args.output_dir.resolve(),
        max_spread_pct=args.max_spread_pct,
        exit_buffer_days=args.exit_buffer_days,
        enforce_production_contract=True,
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
