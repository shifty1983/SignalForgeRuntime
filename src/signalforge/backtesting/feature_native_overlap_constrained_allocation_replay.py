from __future__ import annotations

# _FEATURE_NATIVE_OVERLAP_CONSTRAINED_ALLOCATION_REPLAY_V1

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
    build_overlap_constrained_allocation,
    clean,
    normalize_sized_trade,
    number,
)


SCHEMA_VERSION = (
    "signalforge_feature_native_overlap_constrained_allocation_replay.v1"
)

EXPECTED_INPUT_ROWS = 7_149
EXPECTED_CANDIDATE_TRADES = 5_012
EXPECTED_SKIPPED_ROWS = 2_137
EXPECTED_STAGE24_ENDING_EQUITY = (
    1_473_891.5737726965
)
STARTING_EQUITY = 100_000.0


POLICIES = (
    AllocationPolicy(
        policy_id="stage24_source_risk_control",
        heat_cap=None,
        max_open_positions=None,
        max_open_positions_per_symbol=None,
        risk_mode="source",
    ),
    AllocationPolicy(
        policy_id="calendar_dynamic_uncapped_control",
        heat_cap=None,
        max_open_positions=None,
        max_open_positions_per_symbol=None,
        risk_mode="dynamic",
    ),
    AllocationPolicy(
        policy_id="defensive_05_heat_5_positions_symbol1",
        heat_cap=0.05,
        max_open_positions=5,
        max_open_positions_per_symbol=1,
    ),
    AllocationPolicy(
        policy_id="conservative_10_heat_10_positions_symbol1",
        heat_cap=0.10,
        max_open_positions=10,
        max_open_positions_per_symbol=1,
    ),
    AllocationPolicy(
        policy_id="balanced_15_heat_15_positions_symbol1",
        heat_cap=0.15,
        max_open_positions=15,
        max_open_positions_per_symbol=1,
    ),
    AllocationPolicy(
        policy_id="growth_20_heat_20_positions_symbol1",
        heat_cap=0.20,
        max_open_positions=20,
        max_open_positions_per_symbol=1,
    ),
    AllocationPolicy(
        policy_id="growth_20_heat_20_positions_no_symbol_cap",
        heat_cap=0.20,
        max_open_positions=20,
        max_open_positions_per_symbol=None,
    ),
    AllocationPolicy(
        policy_id="wide_25_heat_30_positions_symbol1",
        heat_cap=0.25,
        max_open_positions=30,
        max_open_positions_per_symbol=1,
    ),
)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8-sig",
            errors="replace",
        )
    )

    if not isinstance(value, dict):
        raise ValueError(
            f"Expected object in {path}"
        )

    return value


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
    rows: Sequence[
        Mapping[str, Any]
    ],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "w",
        encoding="utf-8",
    ) as handle:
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


def minimum_starting_equity_for_cap(
    daily_rows: Sequence[
        Mapping[str, Any]
    ],
    *,
    heat_cap: float,
    reference_starting_equity: float,
) -> dict[str, Any]:
    best_required = 0.0
    best_row: Mapping[str, Any] = {}

    for row in daily_rows:
        open_risk = number(
            row.get(
                "open_risk_dollars_pre_exit"
            )
        ) or 0.0
        realized_equity = number(
            row.get(
                "equity_before_entries"
            )
        )

        if realized_equity is None:
            continue

        cumulative_pnl = (
            realized_equity
            - reference_starting_equity
        )
        required = (
            open_risk / heat_cap
            - cumulative_pnl
        )

        if required > best_required:
            best_required = required
            best_row = row

    return {
        "heat_cap": heat_cap,
        "minimum_starting_equity_to_admit_all": (
            best_required
        ),
        "binding_date": best_row.get("date"),
        "binding_open_risk_dollars": (
            best_row.get(
                "open_risk_dollars_pre_exit"
            )
        ),
        "binding_reference_equity": (
            best_row.get(
                "equity_before_entries"
            )
        ),
    }


def build_replay(
    *,
    sizing_rows_path: Path,
    sizing_summary_path: Path,
    overlap_summary_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    sizing_summary = read_json(
        sizing_summary_path
    )
    overlap_summary = read_json(
        overlap_summary_path
    )
    input_row_count = 0
    skipped_input_count = 0
    invalid_sized_count = 0
    invalid_reason_counts: Counter[
        str
    ] = Counter()
    trade_ids: set[str] = set()
    duplicate_trade_id_count = 0
    trades: list[
        dict[str, Any]
    ] = []

    for row in read_jsonl(
        sizing_rows_path
    ):
        input_row_count += 1

        if clean(
            row.get("sizing_state")
        ) != "sized":
            skipped_input_count += 1
            continue

        trade, reasons = (
            normalize_sized_trade(row)
        )

        if trade is None:
            invalid_sized_count += 1

            for reason in reasons:
                invalid_reason_counts[
                    reason
                ] += 1

            continue

        trade_id = clean(
            trade.get("trade_id")
        )

        if trade_id in trade_ids:
            duplicate_trade_id_count += 1

        trade_ids.add(trade_id)
        trades.append(trade)

    policy_summaries: list[
        dict[str, Any]
    ] = []
    comparison_rows: list[
        dict[str, Any]
    ] = []
    sample_rows: list[
        dict[str, Any]
    ] = []
    policy_paths: dict[
        str,
        dict[str, str],
    ] = {}

    control_daily_rows: list[
        dict[str, Any]
    ] = []

    for policy in POLICIES:
        allocation_rows, daily_rows, summary = (
            build_overlap_constrained_allocation(
                trades,
                policy=policy,
                starting_equity=STARTING_EQUITY,
            )
        )
        policy_dir = (
            output_dir / policy.policy_id
        )
        allocation_path = (
            policy_dir
            / "allocation_rows.jsonl"
        )
        daily_path = (
            policy_dir
            / "daily_ledger.csv"
        )
        summary_path = (
            policy_dir
            / "summary.json"
        )
        write_jsonl(
            allocation_path,
            allocation_rows,
        )
        write_csv(
            daily_path,
            daily_rows,
            (
                "allocation_policy_id",
                "date",
                "equity_before_entries",
                "entry_candidate_count",
                "admitted_entry_count",
                "rejected_entry_count",
                "active_position_count_pre_exit",
                "open_risk_dollars_pre_exit",
                "portfolio_heat_pre_exit",
                "exit_count",
                "realized_pnl_dollars",
                "equity_after_exits",
                "active_position_count_after_exit",
                "open_risk_dollars_after_exit",
            ),
        )
        write_json(
            summary_path,
            summary,
        )
        policy_paths[
            policy.policy_id
        ] = {
            "allocation_rows_path": str(
                allocation_path
            ),
            "daily_ledger_path": str(
                daily_path
            ),
            "summary_path": str(
                summary_path
            ),
        }

        if (
            policy.policy_id
            == "stage24_source_risk_control"
        ):
            control_daily_rows = daily_rows

        if len(sample_rows) < 300:
            sample_rows.extend(
                allocation_rows[
                    : 300 - len(
                        sample_rows
                    )
                ]
            )

        policy_summaries.append(
            summary
        )
        comparison_rows.append(
            {
                "policy_id": (
                    policy.policy_id
                ),
                "heat_cap": (
                    policy.heat_cap
                ),
                "max_open_positions": (
                    policy.max_open_positions
                ),
                "max_open_positions_per_symbol": (
                    policy.max_open_positions_per_symbol
                ),
                "risk_mode": (
                    policy.risk_mode
                ),
                "candidate_trade_count": (
                    summary[
                        "candidate_trade_count"
                    ]
                ),
                "admitted_trade_count": (
                    summary[
                        "admitted_trade_count"
                    ]
                ),
                "rejected_trade_count": (
                    summary[
                        "rejected_trade_count"
                    ]
                ),
                "admission_rate": (
                    summary["admission_rate"]
                ),
                "ending_equity": (
                    summary["capital"][
                        "ending_equity"
                    ]
                ),
                "total_return": (
                    summary["capital"][
                        "total_return"
                    ]
                ),
                "total_pnl_dollars": (
                    summary["capital"][
                        "total_pnl_dollars"
                    ]
                ),
                "profit_factor": (
                    summary["performance"][
                        "profit_factor"
                    ]
                ),
                "win_rate": (
                    summary["performance"][
                        "win_rate"
                    ]
                ),
                "max_drawdown_pct": (
                    summary["risk"][
                        "max_drawdown_pct"
                    ]
                ),
                "max_active_positions": (
                    summary["risk"][
                        "maximum_active_position_count"
                    ]
                ),
                "max_open_risk_dollars": (
                    summary["risk"][
                        "maximum_open_risk_dollars"
                    ]
                ),
                "max_portfolio_heat": (
                    summary["risk"][
                        "maximum_portfolio_heat"
                    ]
                ),
                "max_symbol_concentration": (
                    summary["risk"][
                        "maximum_open_positions_per_symbol"
                    ]
                ),
                "event_day_sharpe": (
                    summary["performance"][
                        "event_day_annualized_sharpe"
                    ]
                ),
                "event_day_sortino": (
                    summary["performance"][
                        "event_day_annualized_sortino"
                    ]
                ),
            }
        )

    comparison_path = (
        output_dir
        / "signalforge_feature_native_overlap_constrained_policy_comparison.csv"
    )
    sample_path = (
        output_dir
        / "signalforge_feature_native_overlap_constrained_allocation_sample.jsonl"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_overlap_constrained_allocation_summary.json"
    )
    write_csv(
        comparison_path,
        comparison_rows,
        (
            "policy_id",
            "heat_cap",
            "max_open_positions",
            "max_open_positions_per_symbol",
            "risk_mode",
            "candidate_trade_count",
            "admitted_trade_count",
            "rejected_trade_count",
            "admission_rate",
            "ending_equity",
            "total_return",
            "total_pnl_dollars",
            "profit_factor",
            "win_rate",
            "max_drawdown_pct",
            "max_active_positions",
            "max_open_risk_dollars",
            "max_portfolio_heat",
            "max_symbol_concentration",
            "event_day_sharpe",
            "event_day_sortino",
        ),
    )
    write_jsonl(
        sample_path,
        sample_rows,
    )

    capital_requirements = [
        minimum_starting_equity_for_cap(
            control_daily_rows,
            heat_cap=cap,
            reference_starting_equity=(
                STARTING_EQUITY
            ),
        )
        for cap in (
            0.05,
            0.10,
            0.15,
            0.20,
            0.25,
            0.50,
            1.00,
        )
    ]

    control = next(
        summary
        for summary in policy_summaries
        if summary["policy"][
            "policy_id"
        ]
        == "stage24_source_risk_control"
    )
    stage24_end = number(
        sizing_summary.get(
            "capital_model",
            {},
        ).get("ending_equity")
    )
    stage24_pnl = number(
        sizing_summary.get(
            "performance_preview",
            {},
        ).get(
            "total_pnl_dollars"
        )
    )

    blockers: list[str] = []

    if input_row_count != EXPECTED_INPUT_ROWS:
        blockers.append(
            "input_row_count_not_7149"
        )

    if skipped_input_count != EXPECTED_SKIPPED_ROWS:
        blockers.append(
            "skipped_input_count_not_2137"
        )

    if len(trades) != EXPECTED_CANDIDATE_TRADES:
        blockers.append(
            "candidate_trade_count_not_5012"
        )

    if invalid_sized_count:
        blockers.append(
            "invalid_sized_trade_rows"
        )

    if duplicate_trade_id_count:
        blockers.append(
            "duplicate_trade_ids"
        )

    if not sizing_summary.get("is_ready"):
        blockers.append(
            "sizing_summary_not_ready"
        )

    if not overlap_summary.get("is_ready"):
        blockers.append(
            "overlap_summary_not_ready"
        )

    if any(
        not summary["is_ready"]
        for summary in policy_summaries
    ):
        blockers.append(
            "one_or_more_policy_replays_not_ready"
        )

    if control["admitted_trade_count"] != 5012:
        blockers.append(
            "source_control_did_not_admit_all"
        )

    if control["rejected_trade_count"] != 0:
        blockers.append(
            "source_control_rejected_rows"
        )

    if (
        stage24_end is None
        or not math.isclose(
            control["capital"][
                "ending_equity"
            ],
            stage24_end,
            rel_tol=1e-12,
            abs_tol=1e-7,
        )
    ):
        blockers.append(
            "source_control_ending_equity_mismatch"
        )

    if (
        stage24_pnl is None
        or not math.isclose(
            control["capital"][
                "total_pnl_dollars"
            ],
            stage24_pnl,
            rel_tol=1e-12,
            abs_tol=1e-7,
        )
    ):
        blockers.append(
            "source_control_pnl_mismatch"
        )

    summary = {
        "artifact_type": (
            "signalforge_feature_native_overlap_constrained_allocation_replay"
        ),
        "schema_version": (
            SCHEMA_VERSION
        ),
        "is_ready": not blockers,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "input_position_sizing_row_count": (
            input_row_count
        ),
        "candidate_sized_trade_count": (
            len(trades)
        ),
        "skipped_input_row_count": (
            skipped_input_count
        ),
        "invalid_sized_trade_count": (
            invalid_sized_count
        ),
        "invalid_sized_reason_counts": dict(
            sorted(
                invalid_reason_counts.items()
            )
        ),
        "duplicate_trade_id_count": (
            duplicate_trade_id_count
        ),
        "policy_count": len(POLICIES),
        "policy_summaries": (
            policy_summaries
        ),
        "all_trade_capital_requirements": (
            capital_requirements
        ),
        "policy_interpretation": {
            "prespecified_not_optimized": True,
            "same_day_boundary": (
                "entry_before_exit"
            ),
            "same_day_priority": (
                "selected_expectancy_score_then_sample_count"
            ),
            "dynamic_risk_rule": (
                "min(one_percent_of_realized_equity,1000)"
            ),
            "symbol_cap_role": (
                "prevents_simultaneous_duplicate_underlying_exposure"
            ),
            "economic_results_are_structural_blockers": False,
            "deployment_authorized": False,
        },
        "recommended_next_action": (
            "review_prespecified_allocation_matrix_and_lock_one_policy_for_reserved_validation"
            if not blockers
            else "resolve_overlap_constrained_allocation_blockers"
        ),
        "paths": {
            "comparison_path": str(
                comparison_path
            ),
            "sample_path": str(
                sample_path
            ),
            "summary_path": str(
                summary_path
            ),
            "policy_paths": (
                policy_paths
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
            "overlap_summary_path": str(
                overlap_summary_path
            ),
            "overlap_summary_sha256": sha256(
                overlap_summary_path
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
        "--overlap-summary",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    args = parser.parse_args()

    summary = build_replay(
        sizing_rows_path=(
            args.sizing_rows.resolve()
        ),
        sizing_summary_path=(
            args.sizing_summary.resolve()
        ),
        overlap_summary_path=(
            args.overlap_summary.resolve()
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
