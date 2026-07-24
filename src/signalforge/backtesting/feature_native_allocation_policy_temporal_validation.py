from __future__ import annotations

# _FEATURE_NATIVE_ALLOCATION_POLICY_TEMPORAL_VALIDATION_V1

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from signalforge.engines.portfolio_construction.feature_native_allocation_policy import (
    LOCKED_POLICY,
    policy_lock_payload,
    policy_lock_sha256,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    build_overlap_constrained_allocation,
    clean,
    normalize_sized_trade,
)


EXPECTED_INPUT_ROWS = 7149
EXPECTED_CANDIDATE_TRADES = 5012
EXPECTED_SKIPPED_ROWS = 2137
STARTING_EQUITY = 100000.0
DEVELOPMENT_END = date(2024, 12, 31)
FORWARD_START = date(2025, 1, 1)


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


def run_segment(
    *,
    segment_id: str,
    trades: Sequence[Mapping[str, Any]],
    output_dir: Path,
) -> dict[str, Any]:
    allocation_rows, daily_rows, summary = build_overlap_constrained_allocation(
        trades,
        policy=LOCKED_POLICY,
        starting_equity=STARTING_EQUITY,
    )
    segment_dir = output_dir / segment_id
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
    write_json(summary_path, summary)

    summary = dict(summary)
    summary["segment_id"] = segment_id
    summary["paths"] = {
        "allocation_rows_path": str(allocation_path),
        "daily_ledger_path": str(daily_path),
        "summary_path": str(summary_path),
    }
    return summary


def stability_flags(summary: Mapping[str, Any]) -> dict[str, bool]:
    performance = summary.get("performance") or {}
    risk = summary.get("risk") or {}
    capital = summary.get("capital") or {}

    profit_factor = performance.get("profit_factor")
    drawdown = risk.get("max_drawdown_pct")
    ending_equity = capital.get("ending_equity")

    return {
        "admitted_trades_at_least_100": (
            int(summary.get("admitted_trade_count") or 0) >= 100
        ),
        "ending_equity_above_start": (
            isinstance(ending_equity, (int, float))
            and float(ending_equity) > STARTING_EQUITY
        ),
        "profit_factor_above_one": (
            isinstance(profit_factor, (int, float))
            and float(profit_factor) > 1.0
        ),
        "maximum_drawdown_not_worse_than_15pct": (
            isinstance(drawdown, (int, float))
            and float(drawdown) >= -0.15
        ),
        "heat_cap_respected": (
            float(risk.get("maximum_portfolio_heat") or 0.0)
            <= 0.15 + 1e-9
        ),
        "position_cap_respected": (
            int(risk.get("maximum_active_position_count") or 0) <= 15
        ),
        "symbol_cap_respected": (
            int(risk.get("maximum_open_positions_per_symbol") or 0) <= 1
        ),
    }


def build_temporal_validation(
    *,
    sizing_rows_path: Path,
    sizing_summary_path: Path,
    allocation_matrix_summary_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    sizing_summary = read_json(sizing_summary_path)
    matrix_summary = read_json(allocation_matrix_summary_path)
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
        trades.append(trade)

    development = [
        trade
        for trade in trades
        if trade["entry_date"] <= DEVELOPMENT_END
    ]
    forward = [
        trade
        for trade in trades
        if trade["entry_date"] >= FORWARD_START
    ]

    full_summary = run_segment(
        segment_id="full_continuous",
        trades=trades,
        output_dir=output_dir,
    )
    development_summary = run_segment(
        segment_id="development_2021_2024",
        trades=development,
        output_dir=output_dir,
    )
    forward_summary = run_segment(
        segment_id="forward_2025_2026_reset_100k",
        trades=forward,
        output_dir=output_dir,
    )

    segment_summaries = [
        full_summary,
        development_summary,
        forward_summary,
    ]
    comparison_rows = []

    for segment in segment_summaries:
        flags = stability_flags(segment)
        comparison_rows.append(
            {
                "segment_id": segment["segment_id"],
                "candidate_trade_count": segment["candidate_trade_count"],
                "admitted_trade_count": segment["admitted_trade_count"],
                "rejected_trade_count": segment["rejected_trade_count"],
                "admission_rate": segment["admission_rate"],
                "ending_equity": segment["capital"]["ending_equity"],
                "total_return": segment["capital"]["total_return"],
                "profit_factor": segment["performance"]["profit_factor"],
                "win_rate": segment["performance"]["win_rate"],
                "max_drawdown_pct": segment["risk"]["max_drawdown_pct"],
                "max_active_positions": (
                    segment["risk"]["maximum_active_position_count"]
                ),
                "max_portfolio_heat": (
                    segment["risk"]["maximum_portfolio_heat"]
                ),
                "max_symbol_concentration": (
                    segment["risk"]["maximum_open_positions_per_symbol"]
                ),
                "all_stability_flags_pass": all(flags.values()),
            }
        )

    comparison_path = (
        output_dir
        / "signalforge_feature_native_allocation_policy_temporal_comparison.csv"
    )
    lock_path = (
        output_dir
        / "signalforge_feature_native_allocation_policy_lock.json"
    )
    summary_path = (
        output_dir
        / "signalforge_feature_native_allocation_policy_temporal_validation_summary.json"
    )

    write_csv(
        comparison_path,
        comparison_rows,
        (
            "segment_id",
            "candidate_trade_count",
            "admitted_trade_count",
            "rejected_trade_count",
            "admission_rate",
            "ending_equity",
            "total_return",
            "profit_factor",
            "win_rate",
            "max_drawdown_pct",
            "max_active_positions",
            "max_portfolio_heat",
            "max_symbol_concentration",
            "all_stability_flags_pass",
        ),
    )

    lock_payload = policy_lock_payload()
    lock_payload["policy_lock_sha256"] = policy_lock_sha256()
    write_json(lock_path, lock_payload)

    blockers: list[str] = []

    if input_count != EXPECTED_INPUT_ROWS:
        blockers.append("input_row_count_not_7149")

    if len(trades) != EXPECTED_CANDIDATE_TRADES:
        blockers.append("candidate_trade_count_not_5012")

    if skipped_count != EXPECTED_SKIPPED_ROWS:
        blockers.append("skipped_row_count_not_2137")

    if invalid_count:
        blockers.append("invalid_sized_trade_rows")

    if duplicate_ids:
        blockers.append("duplicate_trade_ids")

    if not sizing_summary.get("is_ready"):
        blockers.append("sizing_summary_not_ready")

    if not matrix_summary.get("is_ready"):
        blockers.append("allocation_matrix_summary_not_ready")

    if any(not segment.get("is_ready") for segment in segment_summaries):
        blockers.append("one_or_more_segment_replays_not_ready")

    if len(development) + len(forward) != len(trades):
        blockers.append("temporal_partition_mismatch")

    summary = {
        "artifact_type": (
            "signalforge_feature_native_allocation_policy_temporal_validation"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "policy_lock": lock_payload,
        "input_position_sizing_row_count": input_count,
        "candidate_trade_count": len(trades),
        "skipped_input_row_count": skipped_count,
        "invalid_sized_trade_count": invalid_count,
        "invalid_sized_reason_counts": dict(sorted(invalid_reasons.items())),
        "duplicate_trade_id_count": duplicate_ids,
        "temporal_segments": {
            "development": {
                "start": min(
                    trade["entry_date"] for trade in development
                ).isoformat()
                if development
                else None,
                "end": DEVELOPMENT_END.isoformat(),
                "candidate_trade_count": len(development),
            },
            "forward_observed": {
                "start": FORWARD_START.isoformat(),
                "end": max(
                    trade["entry_date"] for trade in forward
                ).isoformat()
                if forward
                else None,
                "candidate_trade_count": len(forward),
                "starting_equity_reset": STARTING_EQUITY,
            },
        },
        "segment_summaries": segment_summaries,
        "stability_flags": {
            segment["segment_id"]: stability_flags(segment)
            for segment in segment_summaries
        },
        "interpretation": {
            "policy_selected_by_realized_return_optimization": False,
            "forward_segment_is_pristine_holdout": False,
            "reason_forward_is_not_pristine": (
                "full-period aggregate policy results were already observed"
            ),
            "forward_segment_role": (
                "temporal stability diagnostic before future paper trading"
            ),
            "deployment_authorized": False,
            "next_required_evidence": (
                "future paper-trading observations under the locked policy"
            ),
        },
        "recommended_next_action": (
            "lock_balanced_policy_for_paper_candidate_and_begin_future_paper_validation"
            if not blockers
            else "resolve_temporal_validation_blockers"
        ),
        "paths": {
            "comparison_path": str(comparison_path),
            "policy_lock_path": str(lock_path),
            "summary_path": str(summary_path),
            "segment_paths": {
                segment["segment_id"]: segment["paths"]
                for segment in segment_summaries
            },
        },
        "inputs": {
            "sizing_rows_path": str(sizing_rows_path),
            "sizing_rows_sha256": sha256(sizing_rows_path),
            "sizing_summary_path": str(sizing_summary_path),
            "sizing_summary_sha256": sha256(sizing_summary_path),
            "allocation_matrix_summary_path": str(
                allocation_matrix_summary_path
            ),
            "allocation_matrix_summary_sha256": sha256(
                allocation_matrix_summary_path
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
        "--allocation-matrix-summary",
        required=True,
        type=Path,
    )
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()

    summary = build_temporal_validation(
        sizing_rows_path=args.sizing_rows.resolve(),
        sizing_summary_path=args.sizing_summary.resolve(),
        allocation_matrix_summary_path=(
            args.allocation_matrix_summary.resolve()
        ),
        output_dir=args.output_dir.resolve(),
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
