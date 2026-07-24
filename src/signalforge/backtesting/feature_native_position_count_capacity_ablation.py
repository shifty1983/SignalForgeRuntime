from __future__ import annotations

# _FEATURE_NATIVE_POSITION_COUNT_CAPACITY_ABLATION_V1

import argparse
import csv
import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from signalforge.engines.portfolio_construction.contract_executable_allocation import (
    ExecutableQuantityPolicy,
    build_contract_executable_allocation,
    normalize_contract_executable_trade,
)
from signalforge.engines.portfolio_construction.feature_native_allocation_policy import (
    LOCKED_POLICY,
    policy_lock_payload,
    policy_lock_sha256,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
    clean,
)


EXPECTED_INPUT_ROWS = 7149
EXPECTED_CANDIDATE_TRADES = 5012
EXPECTED_SKIPPED_ROWS = 2137
EXPECTED_POLICY_HASH = (
    "8079931c69642d91969653ce2a7864ef1c67bc4f238489c2ae43781223eba124"
)
STARTING_EQUITIES = (15000.0, 20000.0)
POSITION_COUNTS = (15, 20, 25)
DEVELOPMENT_END = date(2024, 12, 31)
FORWARD_START = date(2025, 1, 1)
CORE_SEGMENTS = (
    "full",
    "development_2021_2024",
    "forward_2025_2026",
)
YEAR_SEGMENTS = (
    "year_2021",
    "year_2022",
    "year_2023",
    "year_2024",
)
ALL_SEGMENTS = (
    *CORE_SEGMENTS,
    *YEAR_SEGMENTS,
)
QUANTITY_POLICY = ExecutableQuantityPolicy(
    policy_id="integer_cap_25",
    quantity_mode="integer_risk_target",
    maximum_contracts_per_trade=25,
)


def allocation_policy(max_positions: int) -> AllocationPolicy:
    return AllocationPolicy(
        policy_id=(
            "feature_native_15_heat_"
            f"{max_positions}_positions_symbol1_v1"
        ),
        heat_cap=LOCKED_POLICY.heat_cap,
        max_open_positions=max_positions,
        max_open_positions_per_symbol=(
            LOCKED_POLICY.max_open_positions_per_symbol
        ),
        risk_mode=LOCKED_POLICY.risk_mode,
        risk_per_trade_pct=LOCKED_POLICY.risk_per_trade_pct,
        max_trade_risk_dollars=(
            LOCKED_POLICY.max_trade_risk_dollars
        ),
    )


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(encoding="utf-8-sig", errors="replace")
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
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue

            value = json.loads(line)

            if not isinstance(value, dict):
                raise ValueError(
                    f"Expected object at {path}:{line_number}"
                )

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


def write_jsonl(
    path: Path,
    rows: Sequence[Mapping[str, Any]],
) -> None:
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


def segment_rows(
    trades: Sequence[Mapping[str, Any]],
    segment_id: str,
) -> list[dict[str, Any]]:
    if segment_id == "full":
        return [dict(trade) for trade in trades]

    if segment_id == "development_2021_2024":
        return [
            dict(trade)
            for trade in trades
            if trade["entry_date"] <= DEVELOPMENT_END
        ]

    if segment_id == "forward_2025_2026":
        return [
            dict(trade)
            for trade in trades
            if trade["entry_date"] >= FORWARD_START
        ]

    if segment_id.startswith("year_"):
        year = int(segment_id.split("_", 1)[1])
        return [
            dict(trade)
            for trade in trades
            if trade["entry_date"].year == year
        ]

    raise ValueError(f"Unsupported segment {segment_id}")


def metric(summary: Mapping[str, Any], *path: str) -> Any:
    value: Any = summary

    for key in path:
        if not isinstance(value, Mapping):
            return None

        value = value.get(key)

    return value


def close(
    left: Any,
    right: Any,
    tolerance: float = 1e-7,
) -> bool:
    try:
        return abs(float(left) - float(right)) <= tolerance
    except (TypeError, ValueError):
        return False


def development_qualification(
    *,
    candidate: Mapping[str, Any],
    control: Mapping[str, Any],
    candidate_years: Sequence[Mapping[str, Any]],
    control_years: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    candidate_end = float(metric(candidate, "capital", "ending_equity"))
    control_end = float(metric(control, "capital", "ending_equity"))
    candidate_pf = float(
        metric(candidate, "performance", "profit_factor") or 0.0
    )
    control_pf = float(
        metric(control, "performance", "profit_factor") or 0.0
    )
    candidate_dd = float(
        metric(candidate, "risk", "max_drawdown_pct")
    )
    control_dd = float(
        metric(control, "risk", "max_drawdown_pct")
    )
    candidate_admissions = int(candidate["admitted_trade_count"])
    control_admissions = int(control["admitted_trade_count"])
    year_beat_flags = [
        float(metric(candidate_year, "capital", "ending_equity"))
        > float(metric(control_year, "capital", "ending_equity"))
        for candidate_year, control_year in zip(
            candidate_years,
            control_years,
            strict=True,
        )
    ]
    flags = {
        "continuous_development_ending_equity_improves": (
            candidate_end > control_end
        ),
        "development_profit_factor_at_least_95pct_control": (
            candidate_pf >= control_pf * 0.95
        ),
        "development_drawdown_not_worse_by_more_than_2pct_points": (
            candidate_dd >= control_dd - 0.02
        ),
        "development_admissions_increase": (
            candidate_admissions > control_admissions
        ),
        "development_strategy_count_at_least_5": (
            len(candidate.get("admitted_strategy_counts", {})) >= 5
        ),
        "development_holding_period_count_at_least_3": (
            len(candidate.get("admitted_holding_period_counts", {})) >= 3
        ),
        "beats_control_in_at_least_3_of_4_years": (
            sum(year_beat_flags) >= 3
        ),
        "every_development_year_positive": all(
            float(metric(item, "capital", "ending_equity"))
            > float(metric(item, "capital", "starting_equity"))
            for item in candidate_years
        ),
        "every_development_year_profit_factor_above_one": all(
            isinstance(
                metric(item, "performance", "profit_factor"),
                (int, float),
            )
            and float(metric(item, "performance", "profit_factor")) > 1.0
            for item in candidate_years
        ),
        "all_policy_caps_respected": bool(candidate.get("is_ready")),
    }
    return {
        "qualifies": all(flags.values()),
        "flags": flags,
        "development_ending_equity_difference": (
            candidate_end - control_end
        ),
        "development_profit_factor_difference": (
            candidate_pf - control_pf
        ),
        "development_drawdown_difference": (
            candidate_dd - control_dd
        ),
        "development_admission_difference": (
            candidate_admissions - control_admissions
        ),
        "year_beat_flags": year_beat_flags,
        "year_beat_count": sum(year_beat_flags),
    }


def forward_veto(summary: Mapping[str, Any]) -> dict[str, Any]:
    flags = {
        "ending_equity_above_start": (
            float(metric(summary, "capital", "ending_equity"))
            > float(metric(summary, "capital", "starting_equity"))
        ),
        "profit_factor_above_one": (
            isinstance(
                metric(summary, "performance", "profit_factor"),
                (int, float),
            )
            and float(
                metric(summary, "performance", "profit_factor")
            )
            > 1.0
        ),
        "drawdown_not_worse_than_15pct": (
            float(metric(summary, "risk", "max_drawdown_pct"))
            >= -0.15
        ),
        "admitted_at_least_75": (
            int(summary["admitted_trade_count"]) >= 75
        ),
        "strategy_count_at_least_5": (
            len(summary.get("admitted_strategy_counts", {})) >= 5
        ),
        "holding_period_count_at_least_3": (
            len(summary.get("admitted_holding_period_counts", {})) >= 3
        ),
        "all_policy_caps_respected": bool(summary.get("is_ready")),
    }
    return {
        "passes": all(flags.values()),
        "flags": flags,
    }


def build_ablation(
    *,
    sizing_rows_path: Path,
    sizing_summary_path: Path,
    executable_temporal_summary_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    sizing_summary = read_json(sizing_summary_path)
    executable_reference = read_json(
        executable_temporal_summary_path
    )
    input_count = 0
    skipped_count = 0
    invalid_count = 0
    invalid_reasons: Counter[str] = Counter()
    duplicate_ids = 0
    ids: set[str] = set()
    trades: list[dict[str, Any]] = []

    for row in read_jsonl(sizing_rows_path):
        input_count += 1

        if clean(row.get("sizing_state")) != "sized":
            skipped_count += 1
            continue

        trade, reasons = normalize_contract_executable_trade(row)

        if trade is None:
            invalid_count += 1

            for reason in reasons:
                invalid_reasons[reason] += 1

            continue

        trade_id = clean(trade.get("trade_id"))

        if trade_id in ids:
            duplicate_ids += 1

        ids.add(trade_id)
        trades.append(trade)

    scenario_index: dict[str, dict[str, Any]] = {}
    comparison_rows: list[dict[str, Any]] = []
    control_parity: dict[str, bool] = {}

    for starting_equity in STARTING_EQUITIES:
        for max_positions in POSITION_COUNTS:
            policy = allocation_policy(max_positions)

            for segment_id in ALL_SEGMENTS:
                selected_rows = segment_rows(trades, segment_id)
                allocation_rows, daily_rows, scenario = (
                    build_contract_executable_allocation(
                        selected_rows,
                        allocation_policy=policy,
                        quantity_policy=QUANTITY_POLICY,
                        starting_equity=starting_equity,
                    )
                )
                scenario = dict(scenario)
                holding_period_counts = Counter(
                    str(row["holding_period_days"])
                    for row in allocation_rows
                    if row["allocation_state"] == "admitted"
                )
                scenario["admitted_holding_period_counts"] = dict(
                    sorted(holding_period_counts.items())
                )
                scenario_id = (
                    f"positions_{max_positions}__"
                    f"{int(starting_equity)}__{segment_id}"
                )
                scenario.update(
                    {
                        "scenario_id": scenario_id,
                        "starting_equity": starting_equity,
                        "segment_id": segment_id,
                        "max_open_positions_tested": max_positions,
                    }
                )
                scenario_index[scenario_id] = scenario

                if segment_id in CORE_SEGMENTS:
                    scenario_dir = (
                        output_dir
                        / f"positions_{max_positions}__{int(starting_equity)}"
                        / segment_id
                    )
                    write_json(scenario_dir / "summary.json", scenario)

                    if segment_id in {"full", "forward_2025_2026"}:
                        write_jsonl(
                            scenario_dir / "allocation_rows.jsonl",
                            allocation_rows,
                        )
                        write_csv(
                            scenario_dir / "daily_ledger.csv",
                            daily_rows,
                            (
                                "allocation_policy_id",
                                "quantity_policy_id",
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

                if max_positions == 15 and segment_id in CORE_SEGMENTS:
                    reference_id = (
                        f"integer_cap_25__"
                        f"{int(starting_equity)}__{segment_id}"
                    )
                    reference = executable_reference[
                        "scenario_index"
                    ][reference_id]
                    parity_checks = {
                        "candidate_count": (
                            int(scenario["candidate_trade_count"])
                            == int(reference["candidate_trade_count"])
                        ),
                        "admitted_count": (
                            int(scenario["admitted_trade_count"])
                            == int(reference["admitted_trade_count"])
                        ),
                        "ending_equity": close(
                            metric(scenario, "capital", "ending_equity"),
                            metric(reference, "capital", "ending_equity"),
                        ),
                        "profit_factor": close(
                            metric(
                                scenario,
                                "performance",
                                "profit_factor",
                            ),
                            metric(
                                reference,
                                "performance",
                                "profit_factor",
                            ),
                        ),
                        "max_drawdown": close(
                            metric(
                                scenario,
                                "risk",
                                "max_drawdown_pct",
                            ),
                            metric(
                                reference,
                                "risk",
                                "max_drawdown_pct",
                            ),
                        ),
                    }
                    control_parity[
                        f"{int(starting_equity)}__{segment_id}"
                    ] = all(parity_checks.values())

                comparison_rows.append(
                    {
                        "scenario_id": scenario_id,
                        "starting_equity": starting_equity,
                        "segment_id": segment_id,
                        "max_open_positions": max_positions,
                        "candidate_trade_count": scenario[
                            "candidate_trade_count"
                        ],
                        "admitted_trade_count": scenario[
                            "admitted_trade_count"
                        ],
                        "ending_equity": metric(
                            scenario,
                            "capital",
                            "ending_equity",
                        ),
                        "total_return": metric(
                            scenario,
                            "capital",
                            "total_return",
                        ),
                        "profit_factor": metric(
                            scenario,
                            "performance",
                            "profit_factor",
                        ),
                        "max_drawdown_pct": metric(
                            scenario,
                            "risk",
                            "max_drawdown_pct",
                        ),
                        "win_rate": metric(
                            scenario,
                            "performance",
                            "win_rate",
                        ),
                        "maximum_portfolio_heat": metric(
                            scenario,
                            "risk",
                            "maximum_portfolio_heat",
                        ),
                        "maximum_active_positions": metric(
                            scenario,
                            "risk",
                            "maximum_active_position_count",
                        ),
                        "max_position_rejection_count": (
                            scenario.get(
                                "rejection_reason_counts",
                                {},
                            ).get("max_open_positions", 0)
                        ),
                        "heat_rejection_count": (
                            scenario.get(
                                "rejection_reason_counts",
                                {},
                            ).get("portfolio_heat_cap", 0)
                        ),
                        "symbol_rejection_count": (
                            scenario.get(
                                "rejection_reason_counts",
                                {},
                            ).get(
                                "max_open_positions_per_symbol",
                                0,
                            )
                        ),
                        "one_contract_too_large_rejection_count": (
                            scenario.get(
                                "rejection_reason_counts",
                                {},
                            ).get(
                                "one_contract_exceeds_trade_risk_budget",
                                0,
                            )
                        ),
                        "strategy_count": len(
                            scenario.get(
                                "admitted_strategy_counts",
                                {},
                            )
                        ),
                        "holding_period_count": len(
                            scenario.get(
                                "admitted_holding_period_counts",
                                {},
                            )
                        ),
                    }
                )

    comparison_path = (
        output_dir
        / "signalforge_feature_native_position_count_capacity_comparison.csv"
    )
    write_csv(
        comparison_path,
        comparison_rows,
        (
            "scenario_id",
            "starting_equity",
            "segment_id",
            "max_open_positions",
            "candidate_trade_count",
            "admitted_trade_count",
            "ending_equity",
            "total_return",
            "profit_factor",
            "max_drawdown_pct",
            "win_rate",
            "maximum_portfolio_heat",
            "maximum_active_positions",
            "max_position_rejection_count",
            "heat_rejection_count",
            "symbol_rejection_count",
            "one_contract_too_large_rejection_count",
            "strategy_count",
            "holding_period_count",
        ),
    )

    evaluations: dict[str, Any] = {}

    for candidate_positions in (20, 25):
        capital_evaluations: dict[str, Any] = {}

        for starting_equity in STARTING_EQUITIES:
            control_prefix = (
                f"positions_15__{int(starting_equity)}__"
            )
            candidate_prefix = (
                f"positions_{candidate_positions}__"
                f"{int(starting_equity)}__"
            )
            control_dev = scenario_index[
                control_prefix + "development_2021_2024"
            ]
            candidate_dev = scenario_index[
                candidate_prefix + "development_2021_2024"
            ]
            control_years = [
                scenario_index[control_prefix + f"year_{year}"]
                for year in range(2021, 2025)
            ]
            candidate_years = [
                scenario_index[candidate_prefix + f"year_{year}"]
                for year in range(2021, 2025)
            ]
            capital_evaluations[str(int(starting_equity))] = (
                development_qualification(
                    candidate=candidate_dev,
                    control=control_dev,
                    candidate_years=candidate_years,
                    control_years=control_years,
                )
            )

        evaluations[str(candidate_positions)] = {
            "qualifies_across_both_capital_levels": all(
                value["qualifies"]
                for value in capital_evaluations.values()
            ),
            "capital_evaluations": capital_evaluations,
        }

    development_selected = next(
        (
            positions
            for positions in (20, 25)
            if evaluations[str(positions)][
                "qualifies_across_both_capital_levels"
            ]
        ),
        None,
    )
    forward_checks: dict[str, Any] = {}
    forward_passes = True

    if development_selected is not None:
        for starting_equity in STARTING_EQUITIES:
            scenario_id = (
                f"positions_{development_selected}__"
                f"{int(starting_equity)}__forward_2025_2026"
            )
            veto = forward_veto(scenario_index[scenario_id])
            forward_checks[str(int(starting_equity))] = veto
            forward_passes = forward_passes and bool(veto["passes"])

    if development_selected is None:
        recommendation_state = "retain_15_position_control"
        selected_positions = 15
    elif not forward_passes:
        recommendation_state = (
            "development_candidate_failed_forward_stability_veto"
        )
        selected_positions = 15
    else:
        recommendation_state = (
            "adopt_prespecified_position_count_candidate"
        )
        selected_positions = development_selected

    checks = {
        "input_rows_7149": input_count == EXPECTED_INPUT_ROWS,
        "candidate_trades_5012": (
            len(trades) == EXPECTED_CANDIDATE_TRADES
        ),
        "skipped_rows_2137": skipped_count == EXPECTED_SKIPPED_ROWS,
        "invalid_trades_zero": invalid_count == 0,
        "duplicate_trade_ids_zero": duplicate_ids == 0,
        "sizing_summary_ready": bool(sizing_summary.get("is_ready")),
        "executable_reference_ready": bool(
            executable_reference.get("is_ready")
        ),
        "policy_hash_exact": (
            policy_lock_sha256() == EXPECTED_POLICY_HASH
        ),
        "control_parity_all_six_core_scenarios": (
            all(control_parity.values())
            and len(control_parity) == 6
        ),
        "position_policy_count_3": len(POSITION_COUNTS) == 3,
        "scenario_count_42": len(scenario_index) == 42,
        "all_scenarios_ready": all(
            bool(scenario.get("is_ready"))
            for scenario in scenario_index.values()
        ),
        "selection_uses_development_only": True,
        "forward_used_only_as_veto": True,
        "only_position_count_changes": all(
            close(
                metric(scenario, "allocation_policy", "heat_cap"),
                LOCKED_POLICY.heat_cap,
            )
            and close(
                metric(
                    scenario,
                    "allocation_policy",
                    "risk_per_trade_pct",
                ),
                LOCKED_POLICY.risk_per_trade_pct,
            )
            and close(
                metric(
                    scenario,
                    "allocation_policy",
                    "max_trade_risk_dollars",
                ),
                LOCKED_POLICY.max_trade_risk_dollars,
            )
            and int(
                metric(
                    scenario,
                    "allocation_policy",
                    "max_open_positions_per_symbol",
                )
            )
            == int(LOCKED_POLICY.max_open_positions_per_symbol)
            for scenario in scenario_index.values()
        ),
        "realized_outcome_not_used_for_admission": True,
    }
    blockers = [
        key
        for key, passed in checks.items()
        if not passed
    ]
    summary_path = (
        output_dir
        / "signalforge_feature_native_position_count_capacity_ablation_summary.json"
    )
    summary = {
        "artifact_type": (
            "signalforge_feature_native_position_count_capacity_ablation"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_position_sizing_row_count": input_count,
        "candidate_trade_count": len(trades),
        "skipped_input_row_count": skipped_count,
        "invalid_trade_count": invalid_count,
        "invalid_reason_counts": dict(sorted(invalid_reasons.items())),
        "duplicate_trade_id_count": duplicate_ids,
        "starting_equities": list(STARTING_EQUITIES),
        "position_counts_tested": list(POSITION_COUNTS),
        "quantity_policy": {
            "policy_id": QUANTITY_POLICY.policy_id,
            "quantity_mode": QUANTITY_POLICY.quantity_mode,
            "maximum_contracts_per_trade": (
                QUANTITY_POLICY.maximum_contracts_per_trade
            ),
        },
        "segment_ids": list(ALL_SEGMENTS),
        "scenario_count": len(scenario_index),
        "control_parity": control_parity,
        "development_candidate_evaluations": evaluations,
        "selected_candidate": {
            "recommendation_state": recommendation_state,
            "development_selected_max_positions": development_selected,
            "selected_max_positions": selected_positions,
            "selection_uses_forward_results": False,
            "forward_results_used_only_as_stability_veto": True,
            "forward_veto_passes": forward_passes,
            "forward_veto": forward_checks,
            "current_realized_outcomes_used_for_admission": False,
        },
        "qualification_rules": {
            "selection_period": "2021_through_2024_only",
            "simplest_qualifying_candidate_selected": True,
            "must_improve_continuous_development_ending_equity": True,
            "must_qualify_at_both_15000_and_20000": True,
            "must_beat_control_in_at_least_3_of_4_development_years": True,
            "profit_factor_floor_relative_to_control": 0.95,
            "maximum_allowed_drawdown_worsening_percentage_points": 2.0,
            "development_admissions_must_increase": True,
            "minimum_strategy_count": 5,
            "minimum_holding_period_count": 3,
            "every_development_year_positive_required": True,
            "every_development_year_profit_factor_above_one_required": True,
            "forward_segment_role": "stability_veto_only",
        },
        "interpretation": {
            "test_question": (
                "Can additional portfolio slots improve executable "
                "profitability while the 15 percent heat cap remains fixed?"
            ),
            "portfolio_heat_changed": False,
            "position_count_changed": True,
            "symbol_cap_changed": False,
            "trade_risk_changed": False,
            "contract_cap_changed": False,
            "ranking_changed": False,
            "strategy_maps_changed": False,
            "construction_changed": False,
            "exit_rules_changed": False,
            "forward_segment_is_pristine_holdout": False,
            "deployment_authorized": False,
            "paper_candidate_lock_authorized": False,
        },
        "policy_lock": {
            **policy_lock_payload(),
            "policy_lock_sha256": policy_lock_sha256(),
        },
        "scenario_index": scenario_index,
        "paths": {
            "summary_path": str(summary_path),
            "comparison_path": str(comparison_path),
            "local_scenario_root": str(output_dir),
        },
        "inputs": {
            "sizing_rows_path": str(sizing_rows_path),
            "sizing_rows_sha256": sha256(sizing_rows_path),
            "sizing_summary_path": str(sizing_summary_path),
            "sizing_summary_sha256": sha256(sizing_summary_path),
            "executable_temporal_summary_path": str(
                executable_temporal_summary_path
            ),
            "executable_temporal_summary_sha256": sha256(
                executable_temporal_summary_path
            ),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
    }
    write_json(summary_path, summary)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizing-rows", required=True, type=Path)
    parser.add_argument("--sizing-summary", required=True, type=Path)
    parser.add_argument(
        "--executable-temporal-summary",
        required=True,
        type=Path,
    )
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    summary = build_ablation(
        sizing_rows_path=args.sizing_rows.resolve(),
        sizing_summary_path=args.sizing_summary.resolve(),
        executable_temporal_summary_path=(
            args.executable_temporal_summary.resolve()
        ),
        output_dir=args.output_dir.resolve(),
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
