from __future__ import annotations

import json
from pathlib import Path

from signalforge.backtesting.feature_native_walk_forward_expectancy_replay import (
    build_feature_native_walk_forward_expectancy_replay,
)
from signalforge.engines.strategy_selection.feature_native_expectancy import (
    build_feature_native_walk_forward_expectancy,
    compact_expectancy_row,
    feature_signature,
    scope_keys,
    sign_bucket,
)


def outcome(
    *,
    row_id: str,
    decision_date: str,
    outcome_date: str | None,
    realized_return: float | None,
    data_state: str = "complete",
    strategy: str = "long_call",
    horizon: int = 5,
    map_status: str = "favored",
    asset_score: float = 1.0,
    option_score: float = 1.0,
    regime_score: float = 0.25,
) -> dict:
    return {
        "quote_outcome_id": row_id,
        "symbol": "SPY",
        "decision_date": decision_date,
        "date": decision_date,
        "outcome_date": outcome_date,
        "outcome_availability_date": outcome_date,
        "strategy": strategy,
        "holding_period_days": horizon,
        "strategy_map_status": map_status,
        "asset_thesis_score": asset_score,
        "option_structure_score": option_score,
        "regime_context_score": regime_score,
        "economic_map_score": (
            asset_score
            + option_score
            + regime_score
        ),
        "data_state": data_state,
        "strategy_adjusted_return": realized_return,
    }


def write_jsonl(
    path: Path,
    rows: list[dict],
) -> None:
    path.write_text(
        "".join(
            json.dumps(row) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def test_sign_bucket_and_signature() -> None:
    row = outcome(
        row_id="x",
        decision_date="2025-01-01",
        outcome_date="2025-01-06",
        realized_return=0.1,
        asset_score=1.0,
        option_score=-0.5,
        regime_score=0.0,
    )

    assert sign_bucket(1.0) == "positive"
    assert sign_bucket(-0.1) == "negative"
    assert sign_bucket(0.0) == "neutral"
    assert feature_signature(row) == (
        "asset_positive|option_negative|regime_neutral"
    )


def test_scope_uses_concrete_strategy_and_horizon() -> None:
    row = outcome(
        row_id="x",
        decision_date="2025-01-01",
        outcome_date="2025-01-06",
        realized_return=0.1,
        strategy="calendar_spread",
        horizon=10,
    )
    keys = scope_keys(row)

    assert keys[-1] == (
        "strategy_horizon",
        ("calendar_spread__holding_10",),
    )


def test_same_row_and_future_outcomes_do_not_train() -> None:
    rows = [
        outcome(
            row_id="a",
            decision_date="2025-01-01",
            outcome_date="2025-01-10",
            realized_return=0.5,
        ),
        outcome(
            row_id="b",
            decision_date="2025-01-05",
            outcome_date="2025-01-12",
            realized_return=-0.5,
        ),
    ]
    compact = [
        compact_expectancy_row(row)
        for row in rows
    ]
    scores, summary = (
        build_feature_native_walk_forward_expectancy(
            compact,
            minimum_sample_count=1,
        )
    )

    assert summary["is_ready"] is True
    assert scores["a"]["expectancy_sample_count"] == 0
    assert scores["b"]["expectancy_sample_count"] == 0
    assert scores["a"]["uses_current_row_outcome"] is False
    assert scores["b"]["uses_future_rows"] is False


def test_prior_available_outcome_trains_later_row() -> None:
    rows = [
        outcome(
            row_id="a",
            decision_date="2025-01-01",
            outcome_date="2025-01-03",
            realized_return=0.5,
        ),
        outcome(
            row_id="b",
            decision_date="2025-01-05",
            outcome_date="2025-01-10",
            realized_return=-0.5,
        ),
    ]
    compact = [
        compact_expectancy_row(row)
        for row in rows
    ]
    scores, summary = (
        build_feature_native_walk_forward_expectancy(
            compact,
            minimum_sample_count=1,
        )
    )

    assert summary["is_ready"] is True
    assert scores["b"]["expectancy_sample_count"] == 1
    assert scores["b"]["expectancy_average_return"] == 0.5
    assert (
        scores["b"]["expectancy_state"]
        == "positive_expectancy_candidate"
    )


def test_partial_row_scores_but_does_not_train(
    tmp_path: Path,
) -> None:
    rows = [
        outcome(
            row_id="a",
            decision_date="2025-01-01",
            outcome_date="2025-01-03",
            realized_return=0.5,
        ),
        outcome(
            row_id="b",
            decision_date="2025-01-05",
            outcome_date=None,
            realized_return=None,
            data_state="partial_exit_quote_missing",
        ),
        outcome(
            row_id="c",
            decision_date="2025-01-10",
            outcome_date="2025-01-15",
            realized_return=-0.5,
        ),
    ]
    compact = [
        compact_expectancy_row(row)
        for row in rows
    ]
    scores, summary = (
        build_feature_native_walk_forward_expectancy(
            compact,
            minimum_sample_count=1,
        )
    )

    assert summary["training_sample_count"] == 2
    assert scores["b"]["expectancy_sample_count"] == 1
    assert scores["c"]["expectancy_sample_count"] == 1


def test_small_replay_writes_all_rows(
    tmp_path: Path,
) -> None:
    outcome_path = (
        tmp_path / "outcomes.jsonl"
    )
    output_dir = tmp_path / "out"
    rows = [
        outcome(
            row_id="a",
            decision_date="2025-01-01",
            outcome_date="2025-01-03",
            realized_return=0.5,
        ),
        outcome(
            row_id="b",
            decision_date="2025-01-05",
            outcome_date=None,
            realized_return=None,
            data_state="partial_exit_quote_missing",
        ),
    ]
    write_jsonl(outcome_path, rows)

    summary = (
        build_feature_native_walk_forward_expectancy_replay(
            outcome_rows_path=outcome_path,
            output_dir=output_dir,
            minimum_sample_count=1,
            enforce_production_contract=False,
        )
    )

    assert summary["is_ready"] is True
    assert summary["input_row_count"] == 2
    assert summary["output_row_count"] == 2
    assert summary["complete_output_row_count"] == 1
    assert summary["partial_output_row_count"] == 1
    assert summary["missing_score_count"] == 0


def test_production_contract_uses_repaired_partition() -> None:
    from pathlib import Path

    source = Path(__file__).parents[1] / (
        "src/signalforge/backtesting/"
        "feature_native_walk_forward_expectancy_replay.py"
    )
    text = source.read_text(encoding="utf-8")

    assert "complete_input_count != 65517" in text
    assert "partial_input_count != 11953" in text
    assert "complete_input_count_not_65529" not in text
    assert "partial_input_count_not_11941" not in text
