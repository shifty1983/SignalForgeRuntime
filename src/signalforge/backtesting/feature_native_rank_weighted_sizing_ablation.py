from __future__ import annotations

# _FEATURE_NATIVE_RANK_WEIGHTED_SIZING_ABLATION_V1

import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any, Optional

from signalforge.engines.portfolio_construction.feature_native_allocation_policy import (
    LOCKED_POLICY,
    policy_lock_sha256,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
    build_overlap_constrained_allocation,
    clean,
    normalize_sized_trade,
    number,
)
from signalforge.engines.portfolio_construction.rank_weighted_sizing import (
    EQUAL_RISK_CONTROL,
    PRESPECIFIED_POLICIES,
    RankSizingPolicy,
    apply_rank_weighted_sizing,
    policy_payload,
    policy_sha256,
)


EXPECTED_INPUT_ROWS = 7149
EXPECTED_CANDIDATE_TRADES = 5012
EXPECTED_SKIPPED_ROWS = 2137
EXPECTED_DEVELOPMENT_TRADES = 3854
EXPECTED_FORWARD_TRADES = 1158
STARTING_EQUITY = 100000.0
DEVELOPMENT_END = date(2024, 12, 31)
FORWARD_START = date(2025, 1, 1)
DEVELOPMENT_YEARS = (2021, 2022, 2023, 2024)


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))

    if not isinstance(value, dict):
        raise ValueError(f"Expected object in {path}")

    return value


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


def write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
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


def extract_sequence_rank_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    source = row.get("source_row")

    if not isinstance(source, Mapping):
        source = {}

    return {
        "selected_confidence_adjusted_expectancy_score": number(
            source.get("selected_confidence_adjusted_expectancy_score")
        ),
        "selected_expectancy_score": number(
            source.get("selected_expectancy_score")
        ),
        "selected_expectancy_sample_count": int(
            number(source.get("selected_expectancy_sample_count")) or 0
        ),
        "selected_expectancy_scope": clean(
            source.get("selected_expectancy_scope")
        ),
        "holding_period_days": int(
            number(
                source.get("selected_holding_period_days")
                or (source.get("source_candidate") or {}).get(
                    "holding_period_days"
                )
            )
            or 0
        ),
    }


def allocation_policy(policy_id: str) -> AllocationPolicy:
    return AllocationPolicy(
        policy_id=policy_id,
        heat_cap=LOCKED_POLICY.heat_cap,
        max_open_positions=LOCKED_POLICY.max_open_positions,
        max_open_positions_per_symbol=(
            LOCKED_POLICY.max_open_positions_per_symbol
        ),
        risk_mode="dynamic",
        risk_per_trade_pct=LOCKED_POLICY.risk_per_trade_pct,
        max_trade_risk_dollars=LOCKED_POLICY.max_trade_risk_dollars,
    )


def concentration_metrics(
    allocation_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    admitted = [
        row
        for row in allocation_rows
        if row.get("allocation_state") == "admitted"
    ]
    strategy_pnl: defaultdict[str, float] = defaultdict(float)
    pnl_values: list[float] = []
    multipliers: list[float] = []

    for row in admitted:
        pnl = number(row.get("allocated_realized_pnl_dollars")) or 0.0
        strategy_pnl[clean(row.get("strategy"))] += pnl
        pnl_values.append(pnl)
        multiplier = number(row.get("risk_multiplier"))

        if multiplier is not None:
            multipliers.append(multiplier)

    total_absolute_strategy_pnl = sum(abs(value) for value in strategy_pnl.values())
    top_strategy = max(
        strategy_pnl,
        key=lambda key: abs(strategy_pnl[key]),
        default="",
    )
    gross_profit = sum(value for value in pnl_values if value > 0)
    top_ten_profit = sum(
        sorted((value for value in pnl_values if value > 0), reverse=True)[:10]
    )

    return {
        "top_absolute_pnl_strategy": top_strategy,
        "top_absolute_pnl_strategy_share": (
            abs(strategy_pnl[top_strategy]) / total_absolute_strategy_pnl
            if top_strategy and total_absolute_strategy_pnl > 0
            else None
        ),
        "top_ten_winner_gross_profit_share": (
            top_ten_profit / gross_profit if gross_profit > 0 else None
        ),
        "average_risk_multiplier": (
            sum(multipliers) / len(multipliers) if multipliers else None
        ),
        "minimum_risk_multiplier": min(multipliers) if multipliers else None,
        "maximum_risk_multiplier": max(multipliers) if multipliers else None,
        "strategy_pnl_dollars": dict(sorted(strategy_pnl.items())),
    }


def run_policy_segment(
    *,
    rank_policy: RankSizingPolicy,
    segment_id: str,
    trades: Sequence[Mapping[str, Any]],
    output_dir: Path,
) -> dict[str, Any]:
    weighted = apply_rank_weighted_sizing(trades, policy=rank_policy)
    allocation_rows, daily_rows, summary = build_overlap_constrained_allocation(
        weighted,
        policy=allocation_policy(
            f"balanced_15_15_symbol1__{rank_policy.policy_id}__{segment_id}"
        ),
        starting_equity=STARTING_EQUITY,
    )
    segment_dir = output_dir / rank_policy.policy_id / segment_id
    allocation_path = segment_dir / "allocation_rows.jsonl"
    daily_path = segment_dir / "daily_ledger.csv"
    summary_path = segment_dir / "summary.json"
    write_jsonl(allocation_path, allocation_rows)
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
    enriched = dict(summary)
    enriched.update(
        {
            "rank_sizing_policy": policy_payload(rank_policy),
            "rank_sizing_policy_sha256": policy_sha256(rank_policy),
            "segment_id": segment_id,
            "concentration": concentration_metrics(allocation_rows),
            "paths": {
                "allocation_rows_path": str(allocation_path),
                "daily_ledger_path": str(daily_path),
                "summary_path": str(summary_path),
            },
        }
    )
    write_json(summary_path, enriched)
    return enriched


def segment_trades(
    trades: Sequence[Mapping[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    output = {
        "full_continuous": [dict(trade) for trade in trades],
        "development_2021_2024": [
            dict(trade)
            for trade in trades
            if trade["entry_date"] <= DEVELOPMENT_END
        ],
        "forward_2025_2026_reset_100k": [
            dict(trade)
            for trade in trades
            if trade["entry_date"] >= FORWARD_START
        ],
    }

    for year in DEVELOPMENT_YEARS:
        output[f"development_year_{year}_reset_100k"] = [
            dict(trade)
            for trade in trades
            if trade["entry_date"].year == year
        ]

    return output


def qualification(
    *,
    candidate: Mapping[str, Any],
    equal: Mapping[str, Any],
    candidate_years: Sequence[Mapping[str, Any]],
    equal_years: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    annual_wins = 0
    annual_pf_above_one = True
    annual_positive = True

    for candidate_year, equal_year in zip(candidate_years, equal_years):
        if (
            candidate_year["capital"]["ending_equity"]
            > equal_year["capital"]["ending_equity"] + 1e-8
        ):
            annual_wins += 1

        annual_pf_above_one = annual_pf_above_one and (
            (candidate_year["performance"].get("profit_factor") or 0.0) > 1.0
        )
        annual_positive = annual_positive and (
            candidate_year["capital"]["ending_equity"] > STARTING_EQUITY
        )

    candidate_concentration = candidate["concentration"]
    equal_concentration = equal["concentration"]
    concentration_not_worse = (
        (candidate_concentration["top_absolute_pnl_strategy_share"] or 0.0)
        <= (equal_concentration["top_absolute_pnl_strategy_share"] or 0.0)
        + 0.05
        and (
            candidate_concentration["top_ten_winner_gross_profit_share"] or 0.0
        )
        <= (equal_concentration["top_ten_winner_gross_profit_share"] or 0.0)
        + 0.05
    )
    checks = {
        "development_ending_equity_above_equal": (
            candidate["capital"]["ending_equity"]
            > equal["capital"]["ending_equity"] + 1e-8
        ),
        "development_profit_factor_above_one": (
            (candidate["performance"].get("profit_factor") or 0.0) > 1.0
        ),
        "development_drawdown_not_worse_by_more_than_2pct_points": (
            candidate["risk"]["max_drawdown_pct"]
            >= equal["risk"]["max_drawdown_pct"] - 0.02
        ),
        "development_admission_at_least_80pct_of_equal": (
            candidate["admitted_trade_count"]
            >= 0.80 * equal["admitted_trade_count"]
        ),
        "beats_equal_in_at_least_three_development_years": annual_wins >= 3,
        "profit_factor_above_one_in_every_development_year": annual_pf_above_one,
        "positive_ending_equity_in_every_development_year": annual_positive,
        "concentration_not_materially_worse_than_equal": concentration_not_worse,
        "heat_cap_respected": candidate["risk"]["maximum_portfolio_heat"] <= 0.15 + 1e-9,
        "position_cap_respected": candidate["risk"]["maximum_active_position_count"] <= 15,
        "symbol_cap_respected": candidate["risk"]["maximum_open_positions_per_symbol"] <= 1,
    }
    return {
        "qualifies": all(checks.values()),
        "checks": checks,
        "development_years_beating_equal": annual_wins,
    }


def forward_veto(summary: Mapping[str, Any]) -> dict[str, Any]:
    checks = {
        "at_least_100_admitted_trades": summary["admitted_trade_count"] >= 100,
        "positive_ending_equity": summary["capital"]["ending_equity"] > STARTING_EQUITY,
        "profit_factor_above_one": (
            (summary["performance"].get("profit_factor") or 0.0) > 1.0
        ),
        "drawdown_no_worse_than_15pct": summary["risk"]["max_drawdown_pct"] >= -0.15,
        "heat_cap_respected": summary["risk"]["maximum_portfolio_heat"] <= 0.15 + 1e-9,
        "position_cap_respected": summary["risk"]["maximum_active_position_count"] <= 15,
        "symbol_cap_respected": summary["risk"]["maximum_open_positions_per_symbol"] <= 1,
    }
    return {"passes": all(checks.values()), "checks": checks}


def build_ablation(
    *,
    sizing_rows_path: Path,
    sizing_summary_path: Path,
    sequence_rows_path: Path,
    sequence_summary_path: Path,
    temporal_summary_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    sizing_summary = read_json(sizing_summary_path)
    sequence_summary = read_json(sequence_summary_path)
    temporal_summary = read_json(temporal_summary_path)

    sequence_rank: dict[str, dict[str, Any]] = {}

    for row in read_jsonl(sequence_rows_path):
        if row.get("portfolio_usable") is not True:
            continue

        sequence_id = clean(row.get("sequence_id"))
        sequence_rank[sequence_id] = extract_sequence_rank_fields(row)

    input_count = 0
    skipped_count = 0
    invalid_count = 0
    missing_rank_join_count = 0
    duplicate_ids = 0
    ids: set[str] = set()
    trades: list[dict[str, Any]] = []
    invalid_reasons: Counter[str] = Counter()

    for row in read_jsonl(sizing_rows_path):
        input_count += 1

        if clean(row.get("sizing_state")) != "sized":
            skipped_count += 1
            continue

        trade, reasons = normalize_sized_trade(row)

        if trade is None:
            invalid_count += 1

            for reason in reasons:
                invalid_reasons[reason] += 1

            continue

        trade_id = clean(trade.get("trade_id"))

        if trade_id in ids:
            duplicate_ids += 1

        ids.add(trade_id)
        rank_fields = sequence_rank.get(clean(trade.get("sequence_id")))

        if rank_fields is None:
            missing_rank_join_count += 1
            continue

        trade.update(rank_fields)
        trades.append(trade)

    segments = segment_trades(trades)
    segment_summaries: dict[str, dict[str, dict[str, Any]]] = {}
    comparison_rows: list[dict[str, Any]] = []

    for rank_policy in PRESPECIFIED_POLICIES:
        policy_segments: dict[str, dict[str, Any]] = {}

        for segment_id, segment_rows in segments.items():
            summary = run_policy_segment(
                rank_policy=rank_policy,
                segment_id=segment_id,
                trades=segment_rows,
                output_dir=output_dir,
            )
            policy_segments[segment_id] = summary
            comparison_rows.append(
                {
                    "rank_sizing_policy_id": rank_policy.policy_id,
                    "segment_id": segment_id,
                    "candidate_trade_count": summary["candidate_trade_count"],
                    "admitted_trade_count": summary["admitted_trade_count"],
                    "admission_rate": summary["admission_rate"],
                    "ending_equity": summary["capital"]["ending_equity"],
                    "total_return": summary["capital"]["total_return"],
                    "profit_factor": summary["performance"]["profit_factor"],
                    "win_rate": summary["performance"]["win_rate"],
                    "max_drawdown_pct": summary["risk"]["max_drawdown_pct"],
                    "max_portfolio_heat": summary["risk"]["maximum_portfolio_heat"],
                    "max_active_positions": summary["risk"]["maximum_active_position_count"],
                    "average_risk_multiplier": summary["concentration"]["average_risk_multiplier"],
                    "top_strategy_abs_pnl_share": summary["concentration"]["top_absolute_pnl_strategy_share"],
                    "top_ten_winner_gross_profit_share": summary["concentration"]["top_ten_winner_gross_profit_share"],
                }
            )

        segment_summaries[rank_policy.policy_id] = policy_segments

    equal_segments = segment_summaries[EQUAL_RISK_CONTROL.policy_id]
    development_evaluations: dict[str, dict[str, Any]] = {}
    qualified: list[RankSizingPolicy] = []

    for policy in PRESPECIFIED_POLICIES:
        if policy.policy_id == EQUAL_RISK_CONTROL.policy_id:
            continue

        candidate_segments = segment_summaries[policy.policy_id]
        evaluation = qualification(
            candidate=candidate_segments["development_2021_2024"],
            equal=equal_segments["development_2021_2024"],
            candidate_years=[
                candidate_segments[f"development_year_{year}_reset_100k"]
                for year in DEVELOPMENT_YEARS
            ],
            equal_years=[
                equal_segments[f"development_year_{year}_reset_100k"]
                for year in DEVELOPMENT_YEARS
            ],
        )
        evaluation["complexity_rank"] = policy.complexity_rank
        evaluation["development_total_return"] = candidate_segments[
            "development_2021_2024"
        ]["capital"]["total_return"]
        development_evaluations[policy.policy_id] = evaluation

        if evaluation["qualifies"]:
            qualified.append(policy)

    selected_policy: Optional[RankSizingPolicy] = None

    if qualified:
        selected_policy = sorted(
            qualified,
            key=lambda policy: (
                policy.complexity_rank,
                -development_evaluations[policy.policy_id][
                    "development_years_beating_equal"
                ],
                -development_evaluations[policy.policy_id][
                    "development_total_return"
                ],
                policy.policy_id,
            ),
        )[0]

    selected_forward = (
        segment_summaries[selected_policy.policy_id][
            "forward_2025_2026_reset_100k"
        ]
        if selected_policy is not None
        else equal_segments["forward_2025_2026_reset_100k"]
    )
    veto = forward_veto(selected_forward)
    recommendation_state = (
        "rank_weighted_policy_candidate_passed_development_and_forward_veto"
        if selected_policy is not None and veto["passes"]
        else "retain_equal_risk_control"
    )

    temporal_by_id = {
        item["segment_id"]: item
        for item in temporal_summary.get("segment_summaries") or []
    }
    parity_checks = {
        "full_equal_control_matches_locked_temporal_replay": math.isclose(
            equal_segments["full_continuous"]["capital"]["ending_equity"],
            temporal_by_id["full_continuous"]["capital"]["ending_equity"],
            rel_tol=1e-12,
            abs_tol=1e-7,
        ),
        "development_equal_control_matches_locked_temporal_replay": math.isclose(
            equal_segments["development_2021_2024"]["capital"]["ending_equity"],
            temporal_by_id["development_2021_2024"]["capital"]["ending_equity"],
            rel_tol=1e-12,
            abs_tol=1e-7,
        ),
        "forward_equal_control_matches_locked_temporal_replay": math.isclose(
            equal_segments["forward_2025_2026_reset_100k"]["capital"]["ending_equity"],
            temporal_by_id["forward_2025_2026_reset_100k"]["capital"]["ending_equity"],
            rel_tol=1e-12,
            abs_tol=1e-7,
        ),
    }

    blockers: list[str] = []
    structural_checks = {
        "sizing_summary_ready": bool(sizing_summary.get("is_ready")),
        "sequence_summary_ready": bool(sequence_summary.get("is_ready")),
        "temporal_summary_ready": bool(temporal_summary.get("is_ready")),
        "input_rows_7149": input_count == EXPECTED_INPUT_ROWS,
        "candidate_trades_5012": len(trades) == EXPECTED_CANDIDATE_TRADES,
        "skipped_rows_2137": skipped_count == EXPECTED_SKIPPED_ROWS,
        "development_trades_3854": len(segments["development_2021_2024"]) == EXPECTED_DEVELOPMENT_TRADES,
        "forward_trades_1158": len(segments["forward_2025_2026_reset_100k"]) == EXPECTED_FORWARD_TRADES,
        "invalid_sized_rows_zero": invalid_count == 0,
        "missing_rank_joins_zero": missing_rank_join_count == 0,
        "duplicate_trade_ids_zero": duplicate_ids == 0,
        "policy_count_6": len(PRESPECIFIED_POLICIES) == 6,
        "all_policy_segments_ready": all(
            summary.get("is_ready")
            for policy_segments in segment_summaries.values()
            for summary in policy_segments.values()
        ),
        **parity_checks,
    }
    blockers.extend(
        name for name, passed in structural_checks.items() if not passed
    )

    comparison_path = (
        output_dir
        / "signalforge_feature_native_rank_weighted_sizing_comparison.csv"
    )
    development_path = (
        output_dir
        / "signalforge_feature_native_rank_weighted_sizing_development_evaluation.json"
    )
    candidate_path = (
        output_dir
        / "signalforge_feature_native_rank_weighted_sizing_candidate.json"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_rank_weighted_sizing_ablation_summary.json"
    )
    write_csv(
        comparison_path,
        comparison_rows,
        (
            "rank_sizing_policy_id",
            "segment_id",
            "candidate_trade_count",
            "admitted_trade_count",
            "admission_rate",
            "ending_equity",
            "total_return",
            "profit_factor",
            "win_rate",
            "max_drawdown_pct",
            "max_portfolio_heat",
            "max_active_positions",
            "average_risk_multiplier",
            "top_strategy_abs_pnl_share",
            "top_ten_winner_gross_profit_share",
        ),
    )
    write_json(development_path, development_evaluations)

    candidate = {
        "recommendation_state": recommendation_state,
        "selected_policy_id": (
            selected_policy.policy_id if selected_policy is not None else None
        ),
        "selected_policy_payload": (
            policy_payload(selected_policy) if selected_policy is not None else None
        ),
        "selected_policy_sha256": (
            policy_sha256(selected_policy) if selected_policy is not None else None
        ),
        "development_evaluation": (
            development_evaluations[selected_policy.policy_id]
            if selected_policy is not None
            else None
        ),
        "forward_veto": veto,
        "forward_summary": selected_forward,
        "selection_uses_forward_results": False,
        "forward_results_role": "stability_veto_only",
        "current_realized_outcomes_used_for_rank_or_size": False,
        "existing_allocation_policy_lock_sha256": policy_lock_sha256(),
        "existing_paper_candidate_lock_should_not_be_run": True,
        "paper_candidate_promotion_performed": False,
    }
    write_json(candidate_path, candidate)

    summary = {
        "artifact_type": (
            "signalforge_feature_native_rank_weighted_sizing_ablation"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "structural_checks": structural_checks,
        "input_position_sizing_row_count": input_count,
        "candidate_trade_count": len(trades),
        "skipped_input_row_count": skipped_count,
        "invalid_sized_trade_count": invalid_count,
        "invalid_sized_reason_counts": dict(sorted(invalid_reasons.items())),
        "missing_rank_join_count": missing_rank_join_count,
        "duplicate_trade_id_count": duplicate_ids,
        "policy_count": len(PRESPECIFIED_POLICIES),
        "development_evaluations": development_evaluations,
        "selected_candidate": candidate,
        "policy_summaries": segment_summaries,
        "methodology": {
            "development_selection_period": "2021-01-01_through_2024-12-31",
            "development_yearly_resets": list(DEVELOPMENT_YEARS),
            "forward_veto_period": "2025-01-01_through_available_history",
            "forward_period_is_pristine_holdout": False,
            "rank_basis": (
                "selected_confidence_adjusted_expectancy_score_then_raw_score_"
                "then_sample_count_then_shorter_holding_period"
            ),
            "position_policy": "15pct_heat_15_positions_one_per_symbol",
            "base_risk_rule": "min(1pct_realized_equity,1000)",
            "current_realized_outcome_used_for_sizing": False,
            "policy_optimization_scope": "six_prespecified_rank_weight_maps",
            "paper_candidate_lock_performed": False,
        },
        "recommended_next_action": (
            "build_revised_allocation_policy_lock_and_rerun_temporal_validation"
            if candidate["recommendation_state"].startswith(
                "rank_weighted_policy_candidate"
            )
            else "retain_equal_risk_policy_and_proceed_to_paper_candidate_lock"
        ),
        "paths": {
            "comparison_path": str(comparison_path),
            "development_evaluation_path": str(development_path),
            "candidate_path": str(candidate_path),
            "summary_path": str(summary_path),
        },
        "inputs": {
            "sizing_rows_path": str(sizing_rows_path),
            "sizing_rows_sha256": sha256(sizing_rows_path),
            "sizing_summary_path": str(sizing_summary_path),
            "sizing_summary_sha256": sha256(sizing_summary_path),
            "sequence_rows_path": str(sequence_rows_path),
            "sequence_rows_sha256": sha256(sequence_rows_path),
            "sequence_summary_path": str(sequence_summary_path),
            "sequence_summary_sha256": sha256(sequence_summary_path),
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
    parser.add_argument("--sequence-rows", required=True, type=Path)
    parser.add_argument("--sequence-summary", required=True, type=Path)
    parser.add_argument("--temporal-summary", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    summary = build_ablation(
        sizing_rows_path=args.sizing_rows.resolve(),
        sizing_summary_path=args.sizing_summary.resolve(),
        sequence_rows_path=args.sequence_rows.resolve(),
        sequence_summary_path=args.sequence_summary.resolve(),
        temporal_summary_path=args.temporal_summary.resolve(),
        output_dir=args.output_dir.resolve(),
    )
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
