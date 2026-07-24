from __future__ import annotations

# _FEATURE_NATIVE_CONTRACT_EXECUTABLE_TEMPORAL_VALIDATION_V1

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
    build_overlap_constrained_allocation,
    clean,
)


EXPECTED_INPUT_ROWS = 7149
EXPECTED_CANDIDATE_TRADES = 5012
EXPECTED_SKIPPED_ROWS = 2137
EXPECTED_POLICY_HASH = (
    "8079931c69642d91969653ce2a7864ef1c67bc4f238489c2ae43781223eba124"
)
DEVELOPMENT_END = date(2024, 12, 31)
FORWARD_START = date(2025, 1, 1)
STARTING_EQUITIES = (15000.0, 20000.0, 100000.0)
QUANTITY_POLICIES = (
    ExecutableQuantityPolicy(
        policy_id="one_contract",
        quantity_mode="one_contract",
        maximum_contracts_per_trade=1,
    ),
    ExecutableQuantityPolicy(
        policy_id="integer_cap_10",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=10,
    ),
    ExecutableQuantityPolicy(
        policy_id="integer_cap_25",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=25,
    ),
    ExecutableQuantityPolicy(
        policy_id="integer_cap_50",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=50,
    ),
    ExecutableQuantityPolicy(
        policy_id="integer_uncapped",
        quantity_mode="integer_risk_target",
        maximum_contracts_per_trade=None,
    ),
)
SEGMENTS = (
    "full",
    "development_2021_2024",
    "forward_2025_2026",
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


def _segment(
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

    raise ValueError(f"Unsupported segment {segment_id}")


def _temporal_reference(
    temporal_summary: Mapping[str, Any],
) -> dict[str, Mapping[str, Any]]:
    output: dict[str, Mapping[str, Any]] = {}

    for segment in temporal_summary.get("segment_summaries", []):
        segment_id = clean(segment.get("segment_id"))

        if segment_id == "full_continuous":
            output["full"] = segment
        elif segment_id == "development_2021_2024":
            output["development_2021_2024"] = segment
        elif segment_id == "forward_2025_2026_reset_100k":
            output["forward_2025_2026"] = segment

    return output


def _metric(
    summary: Mapping[str, Any],
    *path: str,
) -> Any:
    value: Any = summary

    for key in path:
        if not isinstance(value, Mapping):
            return None

        value = value.get(key)

    return value


def _close(
    left: Any,
    right: Any,
    tolerance: float = 1e-7,
) -> bool:
    try:
        return abs(float(left) - float(right)) <= tolerance
    except (TypeError, ValueError):
        return False


def build_validation(
    *,
    sizing_rows_path: Path,
    sizing_summary_path: Path,
    temporal_summary_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    sizing_summary = read_json(sizing_summary_path)
    temporal_summary = read_json(temporal_summary_path)
    input_count = 0
    skipped_count = 0
    invalid_count = 0
    invalid_reasons: Counter[str] = Counter()
    duplicate_ids = 0
    trade_ids: set[str] = set()
    common_trades: list[dict[str, Any]] = []
    executable_trades: list[dict[str, Any]] = []

    for row in read_jsonl(sizing_rows_path):
        input_count += 1

        if clean(row.get("sizing_state")) != "sized":
            skipped_count += 1
            continue

        executable, reasons = normalize_contract_executable_trade(row)

        if executable is None:
            invalid_count += 1

            for reason in reasons:
                invalid_reasons[reason] += 1

            continue

        trade_id = clean(executable.get("trade_id"))

        if trade_id in trade_ids:
            duplicate_ids += 1

        trade_ids.add(trade_id)
        executable_trades.append(executable)
        common_trades.append(
            {
                key: value
                for key, value in executable.items()
                if key
                not in {
                    "one_contract_normalization_risk_dollars",
                    "one_contract_capital_risk_dollars",
                    "entry_net_mid_debit_per_share",
                    "entry_net_conservative_debit_per_share",
                    "minimum_leg_entry_volume",
                    "minimum_leg_entry_open_interest",
                }
            }
        )

    prior_reference = _temporal_reference(temporal_summary)
    scenario_summaries: list[dict[str, Any]] = []
    comparison_rows: list[dict[str, Any]] = []
    continuous_controls: dict[tuple[float, str], dict[str, Any]] = {}
    continuous_parity: dict[str, bool] = {}

    for starting_equity in STARTING_EQUITIES:
        for segment_id in SEGMENTS:
            segment_common = _segment(common_trades, segment_id)
            allocation_rows, daily_rows, control = (
                build_overlap_constrained_allocation(
                    segment_common,
                    policy=LOCKED_POLICY,
                    starting_equity=starting_equity,
                )
            )
            control = dict(control)
            control.update(
                {
                    "scenario_id": (
                        f"continuous_control__"
                        f"{int(starting_equity)}__{segment_id}"
                    ),
                    "quantity_policy_id": "continuous_control",
                    "starting_equity": starting_equity,
                    "segment_id": segment_id,
                    "contract_executable": False,
                }
            )
            continuous_controls[(starting_equity, segment_id)] = control
            scenario_summaries.append(control)

            if starting_equity == 100000.0:
                scenario_dir = (
                    output_dir
                    / f"continuous_control__{int(starting_equity)}"
                    / segment_id
                )
                write_json(
                    scenario_dir / "summary.json",
                    control,
                )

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

                reference = prior_reference.get(segment_id, {})
                parity_checks = {
                    "candidate_count": (
                        int(control["candidate_trade_count"])
                        == int(reference.get("candidate_trade_count", -1))
                    ),
                    "admitted_count": (
                        int(control["admitted_trade_count"])
                        == int(reference.get("admitted_trade_count", -1))
                    ),
                    "ending_equity": _close(
                        _metric(control, "capital", "ending_equity"),
                        _metric(reference, "capital", "ending_equity"),
                    ),
                    "profit_factor": _close(
                        _metric(control, "performance", "profit_factor"),
                        _metric(reference, "performance", "profit_factor"),
                    ),
                    "max_drawdown": _close(
                        _metric(control, "risk", "max_drawdown_pct"),
                        _metric(reference, "risk", "max_drawdown_pct"),
                    ),
                }
                continuous_parity[segment_id] = all(
                    parity_checks.values()
                )

            comparison_rows.append(
                {
                    "scenario_id": control["scenario_id"],
                    "starting_equity": starting_equity,
                    "segment_id": segment_id,
                    "quantity_policy_id": "continuous_control",
                    "contract_executable": False,
                    "maximum_contracts_per_trade": None,
                    "candidate_trade_count": control[
                        "candidate_trade_count"
                    ],
                    "admitted_trade_count": control[
                        "admitted_trade_count"
                    ],
                    "ending_equity": control["capital"]["ending_equity"],
                    "total_return": control["capital"]["total_return"],
                    "profit_factor": control["performance"]["profit_factor"],
                    "max_drawdown_pct": control["risk"]["max_drawdown_pct"],
                    "average_contracts_per_trade": None,
                    "p90_contracts_per_trade": None,
                    "maximum_contracts_observed": None,
                    "contract_cap_bound_trade_rate": None,
                    "average_risk_utilization": 1.0,
                    "pnl_retention_vs_continuous": 1.0,
                    "ending_equity_gain_retention_vs_continuous": 1.0,
                    "liquidity_cap_enforced": False,
                }
            )

        for quantity_policy in QUANTITY_POLICIES:
            for segment_id in SEGMENTS:
                segment_exec = _segment(executable_trades, segment_id)
                allocation_rows, daily_rows, summary = (
                    build_contract_executable_allocation(
                        segment_exec,
                        allocation_policy=LOCKED_POLICY,
                        quantity_policy=quantity_policy,
                        starting_equity=starting_equity,
                    )
                )
                summary = dict(summary)
                scenario_id = (
                    f"{quantity_policy.policy_id}__"
                    f"{int(starting_equity)}__{segment_id}"
                )
                summary.update(
                    {
                        "scenario_id": scenario_id,
                        "starting_equity": starting_equity,
                        "segment_id": segment_id,
                        "contract_executable": True,
                    }
                )
                control = continuous_controls[
                    (starting_equity, segment_id)
                ]
                continuous_pnl = float(
                    control["capital"]["total_pnl_dollars"]
                )
                executable_pnl = float(
                    summary["capital"]["total_pnl_dollars"]
                )
                pnl_retention = (
                    executable_pnl / continuous_pnl
                    if continuous_pnl != 0
                    else None
                )
                summary["continuous_control_comparison"] = {
                    "continuous_scenario_id": control["scenario_id"],
                    "continuous_admitted_trade_count": control[
                        "admitted_trade_count"
                    ],
                    "continuous_ending_equity": control[
                        "capital"
                    ]["ending_equity"],
                    "continuous_total_pnl_dollars": continuous_pnl,
                    "admitted_trade_count_difference": (
                        summary["admitted_trade_count"]
                        - control["admitted_trade_count"]
                    ),
                    "ending_equity_difference": (
                        summary["capital"]["ending_equity"]
                        - control["capital"]["ending_equity"]
                    ),
                    "pnl_retention_vs_continuous": pnl_retention,
                    "ending_equity_gain_retention_vs_continuous": (
                        pnl_retention
                    ),
                }
                scenario_summaries.append(summary)

                if starting_equity == 100000.0:
                    scenario_dir = (
                        output_dir
                        / f"{quantity_policy.policy_id}__{int(starting_equity)}"
                        / segment_id
                    )
                    write_json(
                        scenario_dir / "summary.json",
                        summary,
                    )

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

                comparison_rows.append(
                    {
                        "scenario_id": scenario_id,
                        "starting_equity": starting_equity,
                        "segment_id": segment_id,
                        "quantity_policy_id": quantity_policy.policy_id,
                        "contract_executable": True,
                        "maximum_contracts_per_trade": (
                            quantity_policy.maximum_contracts_per_trade
                        ),
                        "candidate_trade_count": summary[
                            "candidate_trade_count"
                        ],
                        "admitted_trade_count": summary[
                            "admitted_trade_count"
                        ],
                        "ending_equity": summary["capital"][
                            "ending_equity"
                        ],
                        "total_return": summary["capital"]["total_return"],
                        "profit_factor": summary["performance"][
                            "profit_factor"
                        ],
                        "max_drawdown_pct": summary["risk"][
                            "max_drawdown_pct"
                        ],
                        "average_contracts_per_trade": summary[
                            "contracts"
                        ]["average_contracts_per_trade"],
                        "p90_contracts_per_trade": summary[
                            "contracts"
                        ]["p90_contracts_per_trade"],
                        "maximum_contracts_observed": summary[
                            "contracts"
                        ]["maximum_contracts_per_trade"],
                        "contract_cap_bound_trade_rate": summary[
                            "contracts"
                        ]["contract_cap_bound_trade_rate"],
                        "average_risk_utilization": summary[
                            "risk_utilization"
                        ]["average"],
                        "pnl_retention_vs_continuous": pnl_retention,
                        "ending_equity_gain_retention_vs_continuous": (
                            pnl_retention
                        ),
                        "liquidity_cap_enforced": summary[
                            "liquidity_observability"
                        ]["liquidity_cap_enforced"],
                    }
                )

    comparison_path = (
        output_dir
        / "signalforge_feature_native_contract_executable_temporal_comparison.csv"
    )
    write_csv(
        comparison_path,
        comparison_rows,
        (
            "scenario_id",
            "starting_equity",
            "segment_id",
            "quantity_policy_id",
            "contract_executable",
            "maximum_contracts_per_trade",
            "candidate_trade_count",
            "admitted_trade_count",
            "ending_equity",
            "total_return",
            "profit_factor",
            "max_drawdown_pct",
            "average_contracts_per_trade",
            "p90_contracts_per_trade",
            "maximum_contracts_observed",
            "contract_cap_bound_trade_rate",
            "average_risk_utilization",
            "pnl_retention_vs_continuous",
            "ending_equity_gain_retention_vs_continuous",
            "liquidity_cap_enforced",
        ),
    )

    scenario_index = {
        summary["scenario_id"]: summary
        for summary in scenario_summaries
    }
    blockers: list[str] = []
    checks = {
        "input_rows_7149": input_count == EXPECTED_INPUT_ROWS,
        "candidate_trades_5012": (
            len(executable_trades) == EXPECTED_CANDIDATE_TRADES
        ),
        "skipped_rows_2137": skipped_count == EXPECTED_SKIPPED_ROWS,
        "invalid_trades_zero": invalid_count == 0,
        "duplicate_trade_ids_zero": duplicate_ids == 0,
        "sizing_summary_ready": bool(sizing_summary.get("is_ready")),
        "temporal_summary_ready": bool(temporal_summary.get("is_ready")),
        "policy_hash_exact": (
            policy_lock_sha256() == EXPECTED_POLICY_HASH
        ),
        "continuous_100k_full_parity": bool(
            continuous_parity.get("full")
        ),
        "continuous_100k_development_parity": bool(
            continuous_parity.get("development_2021_2024")
        ),
        "continuous_100k_forward_parity": bool(
            continuous_parity.get("forward_2025_2026")
        ),
        "scenario_count_54": len(scenario_summaries) == 54,
        "all_scenarios_ready": all(
            bool(summary.get("is_ready"))
            for summary in scenario_summaries
        ),
        "all_executable_scenarios_respect_caps": all(
            (
                float(
                    _metric(
                        summary,
                        "risk",
                        "maximum_portfolio_heat",
                    )
                    or 0.0
                )
                <= 0.15 + 1e-9
                and int(
                    _metric(
                        summary,
                        "risk",
                        "maximum_active_position_count",
                    )
                    or 0
                )
                <= 15
                and int(
                    _metric(
                        summary,
                        "risk",
                        "maximum_open_positions_per_symbol",
                    )
                    or 0
                )
                <= 1
            )
            for summary in scenario_summaries
            if summary.get("contract_executable")
        ),
    }
    blockers.extend(
        key
        for key, passed in checks.items()
        if not passed
    )

    summary_path = (
        output_dir
        / "signalforge_feature_native_contract_executable_temporal_validation_summary.json"
    )
    summary = {
        "artifact_type": (
            "signalforge_feature_native_contract_executable_temporal_validation"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_position_sizing_row_count": input_count,
        "candidate_trade_count": len(executable_trades),
        "skipped_input_row_count": skipped_count,
        "invalid_trade_count": invalid_count,
        "invalid_reason_counts": dict(sorted(invalid_reasons.items())),
        "duplicate_trade_id_count": duplicate_ids,
        "policy_lock": {
            **policy_lock_payload(),
            "policy_lock_sha256": policy_lock_sha256(),
        },
        "starting_equities": list(STARTING_EQUITIES),
        "quantity_policy_ids": [
            "continuous_control",
            *[policy.policy_id for policy in QUANTITY_POLICIES],
        ],
        "segments": list(SEGMENTS),
        "scenario_count": len(scenario_summaries),
        "continuous_control_parity": continuous_parity,
        "scenario_index": scenario_index,
        "interpretation": {
            "continuous_control_contract_executable": False,
            "integer_contracts_only_in_executable_scenarios": True,
            "contract_count_formula": (
                "floor(target_risk / conservative_one_contract_max_loss)"
            ),
            "target_risk_formula": (
                "min(1_percent_realized_equity, 1000_dollars)"
            ),
            "pnl_formula": (
                "contracts * mid_normalization_max_loss * realized_return"
            ),
            "heat_formula": (
                "contracts * conservative_one_contract_max_loss"
            ),
            "contract_caps_are_sensitivities_not_optimized_choices": True,
            "liquidity_cap_enforced": False,
            "forward_segment_is_pristine_holdout": False,
            "deployment_authorized": False,
            "paper_candidate_lock_authorized": False,
        },
        "recommended_review_order": [
            "confirm exact 100k continuous-control parity",
            "compare integer_uncapped to isolate pure whole-contract granularity",
            "compare caps 50, 25, and 10 to quantify operational-cap drag",
            "inspect maximum contract counts and volume/open-interest diagnostics",
            "choose an operational cap from paper execution and liquidity evidence, not historical return",
            "rerun the paper-candidate lock only after the executable rule is fixed",
        ],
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
            "temporal_summary_path": str(temporal_summary_path),
            "temporal_summary_sha256": sha256(temporal_summary_path),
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
    parser.add_argument("--temporal-summary", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    summary = build_validation(
        sizing_rows_path=args.sizing_rows.resolve(),
        sizing_summary_path=args.sizing_summary.resolve(),
        temporal_summary_path=args.temporal_summary.resolve(),
        output_dir=args.output_dir.resolve(),
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
