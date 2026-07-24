from __future__ import annotations

# _FEATURE_NATIVE_MINIMUM_CAPITAL_AUDIT_V1_0_1

import argparse
import csv
import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from signalforge.engines.portfolio_construction.contract_quantized_allocation import (
    ContractAllocationPolicy,
    clean,
    normalize_sized_trade,
    run_contract_quantized_allocation,
)


CAPITAL_GRID = (
    2500.0,
    5000.0,
    7500.0,
    10000.0,
    12500.0,
    15000.0,
    20000.0,
    25000.0,
    30000.0,
    40000.0,
    50000.0,
    75000.0,
    100000.0,
)

QUANTITY_MODES = (
    "one_contract",
    "integer_risk_target_cap_10",
)

EXPECTED_INPUT_ROWS = 7149
EXPECTED_CANDIDATE_TRADES = 5012
EXPECTED_SKIPPED_ROWS = 2137
DEVELOPMENT_END = date(2024, 12, 31)
FORWARD_START = date(2025, 1, 1)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="replace",
        )
    )

    if not isinstance(value, dict):
        raise ValueError(f"Expected object in {path}")

    return value


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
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


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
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


def write_jsonl(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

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


def segment_trades(
    trades: Sequence[Mapping[str, Any]],
    segment_id: str,
) -> list[dict[str, Any]]:
    if segment_id == "full":
        return [
            dict(trade)
            for trade in trades
        ]

    if segment_id == "development_2021_2024":
        return [
            dict(trade)
            for trade in trades
            if trade["entry_date"]
            <= DEVELOPMENT_END
        ]

    if segment_id == "forward_2025_2026":
        return [
            dict(trade)
            for trade in trades
            if trade["entry_date"]
            >= FORWARD_START
        ]

    if segment_id.startswith("year_"):
        year = int(
            segment_id.split("_", 1)[1]
        )
        return [
            dict(trade)
            for trade in trades
            if trade["entry_date"].year
            == year
        ]

    raise ValueError(
        f"Unsupported segment {segment_id}"
    )


def qualifying_flags(
    summary: Mapping[str, Any],
    *,
    forward_summary: Mapping[str, Any],
    yearly_summaries: Sequence[Mapping[str, Any]],
) -> dict[str, bool]:
    performance = summary.get("performance") or {}
    risk = summary.get("risk") or {}
    capital = summary.get("capital") or {}
    forward_performance = (
        forward_summary.get("performance")
        or {}
    )
    forward_risk = (
        forward_summary.get("risk")
        or {}
    )
    forward_capital = (
        forward_summary.get("capital")
        or {}
    )

    paper_observation = {
        "full_admitted_at_least_250": (
            int(
                summary.get(
                    "admitted_trade_count",
                    0,
                )
            )
            >= 250
        ),
        "forward_admitted_at_least_75": (
            int(
                forward_summary.get(
                    "admitted_trade_count",
                    0,
                )
            )
            >= 75
        ),
        "full_strategy_count_at_least_5": (
            len(
                summary.get(
                    "admitted_strategy_counts",
                    {},
                )
            )
            >= 5
        ),
        "forward_strategy_count_at_least_5": (
            len(
                forward_summary.get(
                    "admitted_strategy_counts",
                    {},
                )
            )
            >= 5
        ),
        "full_holding_period_count_at_least_3": (
            len(
                summary.get(
                    "admitted_holding_period_counts",
                    {},
                )
            )
            >= 3
        ),
        "forward_holding_period_count_at_least_3": (
            len(
                forward_summary.get(
                    "admitted_holding_period_counts",
                    {},
                )
            )
            >= 3
        ),
        "full_profit_factor_above_one": (
            isinstance(
                performance.get(
                    "profit_factor"
                ),
                (int, float),
            )
            and float(
                performance[
                    "profit_factor"
                ]
            )
            > 1.0
        ),
        "forward_profit_factor_above_one": (
            isinstance(
                forward_performance.get(
                    "profit_factor"
                ),
                (int, float),
            )
            and float(
                forward_performance[
                    "profit_factor"
                ]
            )
            > 1.0
        ),
        "full_ending_equity_above_start": (
            float(
                capital.get(
                    "ending_equity",
                    0.0,
                )
            )
            > float(
                capital.get(
                    "starting_equity",
                    0.0,
                )
            )
        ),
        "forward_ending_equity_above_start": (
            float(
                forward_capital.get(
                    "ending_equity",
                    0.0,
                )
            )
            > float(
                forward_capital.get(
                    "starting_equity",
                    0.0,
                )
            )
        ),
        "full_drawdown_not_worse_than_15pct": (
            float(
                risk.get(
                    "maximum_drawdown_pct",
                    -999.0,
                )
            )
            >= -0.15
        ),
        "forward_drawdown_not_worse_than_15pct": (
            float(
                forward_risk.get(
                    "maximum_drawdown_pct",
                    -999.0,
                )
            )
            >= -0.15
        ),
        "all_policy_caps_respected": (
            bool(summary.get("is_ready"))
            and bool(
                forward_summary.get(
                    "is_ready"
                )
            )
        ),
    }

    robust = dict(
        paper_observation
    )
    robust.update(
        {
            "full_admitted_at_least_500": (
                int(
                    summary.get(
                        "admitted_trade_count",
                        0,
                    )
                )
                >= 500
            ),
            "forward_admitted_at_least_100": (
                int(
                    forward_summary.get(
                        "admitted_trade_count",
                        0,
                    )
                )
                >= 100
            ),
            "every_year_at_least_25_admitted": all(
                int(
                    item.get(
                        "admitted_trade_count",
                        0,
                    )
                )
                >= 25
                for item in yearly_summaries
            ),
            "every_year_positive_equity": all(
                float(
                    item.get(
                        "capital",
                        {},
                    ).get(
                        "ending_equity",
                        0.0,
                    )
                )
                > float(
                    item.get(
                        "capital",
                        {},
                    ).get(
                        "starting_equity",
                        0.0,
                    )
                )
                for item in yearly_summaries
            ),
            "every_year_profit_factor_above_one": all(
                isinstance(
                    item.get(
                        "performance",
                        {},
                    ).get(
                        "profit_factor"
                    ),
                    (int, float),
                )
                and float(
                    item[
                        "performance"
                    ]["profit_factor"]
                )
                > 1.0
                for item in yearly_summaries
            ),
        }
    )

    return {
        "paper_observation_minimum": all(
            paper_observation.values()
        ),
        "robust_minimum": all(
            robust.values()
        ),
        "paper_observation_flags": (
            paper_observation
        ),
        "robust_flags": robust,
    }


def build_audit(
    *,
    sizing_rows_path: Path,
    sizing_summary_path: Path,
    temporal_summary_path: Path,
    sizing_ablation_summary_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )
    sizing_summary = read_json(
        sizing_summary_path
    )
    temporal_summary = read_json(
        temporal_summary_path
    )
    sizing_ablation = read_json(
        sizing_ablation_summary_path
    )
    input_count = 0
    skipped_count = 0
    invalid_count = 0
    invalid_reasons: Counter[str] = Counter()
    duplicate_ids = 0
    ids: set[str] = set()
    trades: list[dict[str, Any]] = []

    for row in read_jsonl(
        sizing_rows_path
    ):
        input_count += 1

        if clean(
            row.get("sizing_state")
        ) != "sized":
            skipped_count += 1
            continue

        trade, reasons = (
            normalize_sized_trade(row)
        )

        if trade is None:
            invalid_count += 1

            for reason in reasons:
                invalid_reasons[
                    reason
                ] += 1

            continue

        trade_id = clean(
            trade["trade_id"]
        )

        if trade_id in ids:
            duplicate_ids += 1

        ids.add(trade_id)
        trades.append(trade)

    contract_risk_values = sorted(
        float(
            trade[
                "capital_requirement_per_contract"
            ]
        )
        for trade in trades
    )
    normalization_values = sorted(
        float(
            trade[
                "normalization_max_loss_per_contract"
            ]
        )
        for trade in trades
    )

    comparison_rows: list[
        dict[str, Any]
    ] = []
    scenario_summaries: list[
        dict[str, Any]
    ] = []
    scenario_paths: dict[
        str,
        dict[str, str],
    ] = {}

    segment_ids = (
        "full",
        "development_2021_2024",
        "forward_2025_2026",
        "year_2021",
        "year_2022",
        "year_2023",
        "year_2024",
        "year_2025",
        "year_2026",
    )

    for quantity_mode in QUANTITY_MODES:
        for starting_equity in CAPITAL_GRID:
            scenario_id = (
                f"{quantity_mode}__"
                f"{int(starting_equity)}"
            )
            segment_results: dict[
                str,
                dict[str, Any],
            ] = {}

            for segment_id in segment_ids:
                segment = segment_trades(
                    trades,
                    segment_id,
                )
                policy = ContractAllocationPolicy(
                    policy_id=(
                        f"{scenario_id}__"
                        f"{segment_id}"
                    ),
                    starting_equity=(
                        starting_equity
                    ),
                    quantity_mode=quantity_mode,
                )
                allocation_rows, daily_rows, summary = (
                    run_contract_quantized_allocation(
                        segment,
                        policy=policy,
                    )
                )
                segment_dir = (
                    output_dir
                    / scenario_id
                    / segment_id
                )
                summary_path = (
                    segment_dir
                    / "summary.json"
                )
                write_json(
                    summary_path,
                    summary,
                )

                if segment_id in {
                    "full",
                    "forward_2025_2026",
                }:
                    allocation_path = (
                        segment_dir
                        / "allocation_sample.jsonl"
                    )
                    daily_path = (
                        segment_dir
                        / "daily_ledger.csv"
                    )
                    write_jsonl(
                        allocation_path,
                        allocation_rows[:250],
                    )
                    write_csv(
                        daily_path,
                        daily_rows,
                        (
                            "policy_id",
                            "date",
                            "equity_before_entries_and_exits",
                            "entry_candidate_count",
                            "admitted_entry_count",
                            "rejected_entry_count",
                            "active_position_count_pre_exit",
                            "open_risk_dollars_pre_exit",
                            "portfolio_heat_pre_exit",
                            "exit_count",
                            "realized_pnl_dollars",
                            "equity_after_exits",
                        ),
                    )

                segment_results[
                    segment_id
                ] = summary

            full = segment_results["full"]
            forward = segment_results[
                "forward_2025_2026"
            ]
            yearly = [
                segment_results[
                    f"year_{year}"
                ]
                for year in range(
                    2021,
                    2027,
                )
            ]
            flags = qualifying_flags(
                full,
                forward_summary=forward,
                yearly_summaries=yearly,
            )
            scenario_summary = {
                "scenario_id": scenario_id,
                "quantity_mode": quantity_mode,
                "starting_equity": (
                    starting_equity
                ),
                "full_summary": full,
                "development_summary": (
                    segment_results[
                        "development_2021_2024"
                    ]
                ),
                "forward_summary": forward,
                "yearly_summaries": {
                    str(year): (
                        segment_results[
                            f"year_{year}"
                        ]
                    )
                    for year in range(
                        2021,
                        2027,
                    )
                },
                "qualification": flags,
            }
            scenario_summaries.append(
                scenario_summary
            )
            scenario_paths[scenario_id] = {
                segment_id: str(
                    output_dir
                    / scenario_id
                    / segment_id
                    / "summary.json"
                )
                for segment_id in segment_ids
            }
            comparison_rows.append(
                {
                    "scenario_id": scenario_id,
                    "quantity_mode": quantity_mode,
                    "starting_equity": (
                        starting_equity
                    ),
                    "full_admitted_trade_count": (
                        full[
                            "admitted_trade_count"
                        ]
                    ),
                    "full_admission_rate": (
                        full["admission_rate"]
                    ),
                    "full_ending_equity": (
                        full["capital"][
                            "ending_equity"
                        ]
                    ),
                    "full_total_return": (
                        full["capital"][
                            "total_return"
                        ]
                    ),
                    "full_profit_factor": (
                        full[
                            "performance"
                        ]["profit_factor"]
                    ),
                    "full_max_drawdown_pct": (
                        full["risk"][
                            "maximum_drawdown_pct"
                        ]
                    ),
                    "full_strategy_count": len(
                        full[
                            "admitted_strategy_counts"
                        ]
                    ),
                    "full_holding_period_count": len(
                        full[
                            "admitted_holding_period_counts"
                        ]
                    ),
                    "full_average_contracts_per_trade": (
                        full["contracts"][
                            "average_contracts_per_trade"
                        ]
                    ),
                    "forward_admitted_trade_count": (
                        forward[
                            "admitted_trade_count"
                        ]
                    ),
                    "forward_ending_equity": (
                        forward["capital"][
                            "ending_equity"
                        ]
                    ),
                    "forward_profit_factor": (
                        forward[
                            "performance"
                        ]["profit_factor"]
                    ),
                    "forward_max_drawdown_pct": (
                        forward["risk"][
                            "maximum_drawdown_pct"
                        ]
                    ),
                    "paper_observation_minimum_pass": (
                        flags[
                            "paper_observation_minimum"
                        ]
                    ),
                    "robust_minimum_pass": (
                        flags[
                            "robust_minimum"
                        ]
                    ),
                }
            )

    comparison_path = (
        output_dir
        / "signalforge_feature_native_minimum_capital_comparison.csv"
    )
    write_csv(
        comparison_path,
        comparison_rows,
        (
            "scenario_id",
            "quantity_mode",
            "starting_equity",
            "full_admitted_trade_count",
            "full_admission_rate",
            "full_ending_equity",
            "full_total_return",
            "full_profit_factor",
            "full_max_drawdown_pct",
            "full_strategy_count",
            "full_holding_period_count",
            "full_average_contracts_per_trade",
            "forward_admitted_trade_count",
            "forward_ending_equity",
            "forward_profit_factor",
            "forward_max_drawdown_pct",
            "paper_observation_minimum_pass",
            "robust_minimum_pass",
        ),
    )

    minimums: dict[str, Any] = {}

    for quantity_mode in QUANTITY_MODES:
        mode_rows = [
            row
            for row in scenario_summaries
            if row["quantity_mode"]
            == quantity_mode
        ]
        mode_rows.sort(
            key=lambda item: item[
                "starting_equity"
            ]
        )

        mechanical = next(
            (
                row
                for row in mode_rows
                if row["full_summary"][
                    "admitted_trade_count"
                ]
                > 0
            ),
            None,
        )
        paper_observation = next(
            (
                row
                for row in mode_rows
                if row[
                    "qualification"
                ][
                    "paper_observation_minimum"
                ]
            ),
            None,
        )
        robust = next(
            (
                row
                for row in mode_rows
                if row[
                    "qualification"
                ]["robust_minimum"]
            ),
            None,
        )

        minimums[quantity_mode] = {
            "mechanical_minimum_starting_equity": (
                mechanical[
                    "starting_equity"
                ]
                if mechanical
                else None
            ),
            "paper_observation_minimum_starting_equity": (
                paper_observation[
                    "starting_equity"
                ]
                if paper_observation
                else None
            ),
            "robust_minimum_starting_equity": (
                robust[
                    "starting_equity"
                ]
                if robust
                else None
            ),
            "paper_observation_scenario_id": (
                paper_observation[
                    "scenario_id"
                ]
                if paper_observation
                else None
            ),
            "robust_scenario_id": (
                robust["scenario_id"]
                if robust
                else None
            ),
        }

    blockers: list[str] = []

    checks = {
        "input_rows_7149": (
            input_count
            == EXPECTED_INPUT_ROWS
        ),
        "candidate_trades_5012": (
            len(trades)
            == EXPECTED_CANDIDATE_TRADES
        ),
        "skipped_rows_2137": (
            skipped_count
            == EXPECTED_SKIPPED_ROWS
        ),
        "invalid_trade_rows_zero": (
            invalid_count == 0
        ),
        "duplicate_trade_ids_zero": (
            duplicate_ids == 0
        ),
        "sizing_summary_ready": bool(
            sizing_summary.get("is_ready")
        ),
        "temporal_summary_ready": bool(
            temporal_summary.get("is_ready")
        ),
        "sizing_ablation_ready": bool(
            sizing_ablation.get("is_ready")
        ),
        "equal_risk_was_retained": (
            sizing_ablation.get(
                "selected_candidate",
                {},
            ).get(
                "recommendation_state"
            )
            == "retain_equal_risk_control"
        ),
        "all_contract_risks_positive": all(
            value >= 1.0
            for value in contract_risk_values
        ),
        "all_normalization_risks_positive": all(
            value >= 1.0
            for value in normalization_values
        ),
        "scenario_count_exact": (
            len(scenario_summaries)
            == len(CAPITAL_GRID)
            * len(QUANTITY_MODES)
        ),
        "all_scenarios_ready": all(
            row["full_summary"][
                "is_ready"
            ]
            and row[
                "forward_summary"
            ]["is_ready"]
            for row in scenario_summaries
        ),
    }

    blockers.extend(
        key
        for key, passed in checks.items()
        if not passed
    )

    summary_path = (
        output_dir
        / "signalforge_feature_native_minimum_capital_audit_summary.json"
    )
    summary = {
        "artifact_type": (
            "signalforge_feature_native_minimum_capital_audit"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_position_sizing_row_count": (
            input_count
        ),
        "candidate_trade_count": len(
            trades
        ),
        "skipped_input_row_count": (
            skipped_count
        ),
        "invalid_trade_count": (
            invalid_count
        ),
        "invalid_reason_counts": dict(
            sorted(
                invalid_reasons.items()
            )
        ),
        "duplicate_trade_id_count": (
            duplicate_ids
        ),
        "capital_grid": list(
            CAPITAL_GRID
        ),
        "quantity_modes": list(
            QUANTITY_MODES
        ),
        "scenario_count": len(
            scenario_summaries
        ),
        "contract_risk_distribution": {
            "minimum": (
                contract_risk_values[0]
            ),
            "p10": contract_risk_values[
                round(
                    (
                        len(
                            contract_risk_values
                        )
                        - 1
                    )
                    * 0.10
                )
            ],
            "median": contract_risk_values[
                round(
                    (
                        len(
                            contract_risk_values
                        )
                        - 1
                    )
                    * 0.50
                )
            ],
            "p90": contract_risk_values[
                round(
                    (
                        len(
                            contract_risk_values
                        )
                        - 1
                    )
                    * 0.90
                )
            ],
            "maximum": (
                contract_risk_values[-1]
            ),
        },
        "minimum_capital_results": (
            minimums
        ),
        "qualification_definitions": {
            "paper_observation_minimum": (
                "At least 250 full-period admissions, "
                "75 forward-era admissions, five strategies, "
                "three holding periods, positive full and forward "
                "equity, profit factor above one, drawdown no worse "
                "than 15 percent, and all policy caps respected."
            ),
            "robust_minimum": (
                "Paper-observation minimum plus 500 full admissions, "
                "100 forward admissions, and at least 25 profitable "
                "profit-factor-above-one admissions in every calendar year."
            ),
        },
        "interpretation": {
            "primary_minimum_mode": (
                "one_contract"
            ),
            "integer_target_mode_role": (
                "quantity sensitivity capped at ten contracts per trade"
            ),
            "fractional_contracts_allowed": False,
            "capital_requirement_uses": (
                "conservative entry ask for buys and bid for sells"
            ),
            "pnl_scaling_uses": (
                "mid-entry normalization max loss times realized return"
            ),
            "fees_and_commissions_added_here": False,
            "assignment_and_pin_risk_modeled": False,
            "paper_candidate_lock_authorized": False,
        },
        "scenario_summaries": (
            scenario_summaries
        ),
        "paths": {
            "comparison_path": str(
                comparison_path
            ),
            "summary_path": str(
                summary_path
            ),
            "scenario_paths": (
                scenario_paths
            ),
        },
        "inputs": {
            "sizing_rows_path": str(
                sizing_rows_path
            ),
            "sizing_rows_sha256": sha256(
                sizing_rows_path
            ),
            "sizing_summary_path": str(
                sizing_summary_path
            ),
            "sizing_summary_sha256": sha256(
                sizing_summary_path
            ),
            "temporal_summary_path": str(
                temporal_summary_path
            ),
            "temporal_summary_sha256": sha256(
                temporal_summary_path
            ),
            "sizing_ablation_summary_path": str(
                sizing_ablation_summary_path
            ),
            "sizing_ablation_summary_sha256": sha256(
                sizing_ablation_summary_path
            ),
        },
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
        "--sizing-rows",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--sizing-summary",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--temporal-summary",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--sizing-ablation-summary",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    args = parser.parse_args()

    summary = build_audit(
        sizing_rows_path=(
            args.sizing_rows.resolve()
        ),
        sizing_summary_path=(
            args.sizing_summary.resolve()
        ),
        temporal_summary_path=(
            args.temporal_summary.resolve()
        ),
        sizing_ablation_summary_path=(
            args.sizing_ablation_summary.resolve()
        ),
        output_dir=(
            args.output_dir.resolve()
        ),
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
