from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from signalforge.engines.strategy_selection.expectancy_feature_ablation import (
    MODEL_ORDER,
    build_expectancy_feature_ablation,
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(
            json.dumps(row) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def _row(
    *,
    index: int,
    decision_date: date,
    realized_return: float | None,
    regime: str,
    asset: str,
    option: str,
    data_state: str = "complete",
) -> dict:
    availability = decision_date + timedelta(days=2)

    return {
        "quote_outcome_id": f"row-{index}",
        "date": decision_date.isoformat(),
        "decision_date": decision_date.isoformat(),
        "symbol": "SPY",
        "strategy": "long_call",
        "holding_period_days": 10,
        "regime_state": regime,
        "asset_behavior_state": asset,
        "option_behavior_state": option,
        "data_state": data_state,
        "strategy_adjusted_return": realized_return,
        "outcome_availability_date": (
            availability.isoformat()
        ),
        "outcome_date": availability.isoformat(),
    }


def test_ablation_emits_eight_models_and_no_leakage(
    tmp_path: Path,
) -> None:
    rows = []

    start = date(2024, 1, 1)

    for index in range(80):
        rows.append(
            _row(
                index=index,
                decision_date=(
                    start
                    + timedelta(days=index * 3)
                ),
                realized_return=(
                    0.20
                    if index % 2 == 0
                    else -0.10
                ),
                regime=(
                    "risk_on"
                    if index % 4 < 2
                    else "risk_off"
                ),
                asset=(
                    "constructive"
                    if index % 2 == 0
                    else "defensive"
                ),
                option=(
                    "cheap"
                    if index % 3
                    else "rich"
                ),
            )
        )

    input_path = tmp_path / "rows.jsonl"
    output_dir = tmp_path / "output"
    _write_jsonl(input_path, rows)

    summary = build_expectancy_feature_ablation(
        decision_rows_path=input_path,
        output_dir=output_dir,
        minimum_sample_count=5,
    )

    assert summary["is_ready"] is True
    assert summary["input_row_count"] == 80
    assert summary[
        "output_model_row_count"
    ] == 80 * len(MODEL_ORDER)
    assert set(
        summary["model_row_counts"]
    ) == set(MODEL_ORDER)
    assert all(
        count == 80
        for count in summary[
            "model_row_counts"
        ].values()
    )
    assert summary["leakage_checks"] == {
        "rows_using_current_row_outcome": 0,
        "rows_using_future_rows": 0,
        "invalid_missing_decision_date": 0,
    }


def test_asset_model_uses_asset_conditioning(
    tmp_path: Path,
) -> None:
    rows = []
    start = date(2023, 1, 1)

    for index in range(60):
        constructive = index % 2 == 0

        rows.append(
            _row(
                index=index,
                decision_date=(
                    start
                    + timedelta(days=index * 3)
                ),
                realized_return=(
                    0.40
                    if constructive
                    else -0.30
                ),
                regime="same_regime",
                asset=(
                    "constructive"
                    if constructive
                    else "defensive"
                ),
                option="same_option",
            )
        )

    input_path = tmp_path / "rows.jsonl"
    output_dir = tmp_path / "output"
    _write_jsonl(input_path, rows)

    summary = build_expectancy_feature_ablation(
        decision_rows_path=input_path,
        output_dir=output_dir,
        minimum_sample_count=5,
    )

    asset_summary = summary[
        "model_summaries"
    ]["asset"]
    null_summary = summary[
        "model_summaries"
    ]["null"]

    assert (
        asset_summary[
            "feature_scope_used_row_count"
        ]
        > 0
    )
    assert (
        asset_summary[
            "positive_minus_negative_average_return"
        ]
        is not None
    )
    assert (
        asset_summary[
            "positive_minus_negative_average_return"
        ]
        > null_summary[
            "positive_minus_negative_average_return"
        ]
        if null_summary[
            "positive_minus_negative_average_return"
        ]
        is not None
        else True
    )


def test_complete_rows_missing_asset_block_readiness(
    tmp_path: Path,
) -> None:
    rows = []
    start = date(2024, 1, 1)

    for index in range(30):
        rows.append(
            _row(
                index=index,
                decision_date=(
                    start
                    + timedelta(days=index * 3)
                ),
                realized_return=0.10,
                regime="risk_on",
                asset=(
                    ""
                    if index == 4
                    else "constructive"
                ),
                option="cheap",
            )
        )

    input_path = tmp_path / "rows.jsonl"
    output_dir = tmp_path / "output"
    _write_jsonl(input_path, rows)

    summary = build_expectancy_feature_ablation(
        decision_rows_path=input_path,
        output_dir=output_dir,
        minimum_sample_count=5,
    )

    assert summary["is_ready"] is False
    assert (
        "complete_rows_missing_ablation_features"
        in summary["blockers"]
    )
    assert (
        summary["feature_completeness"][
            "complete_row_missing_counts"
        ]["asset"]
        == 1
    )
