from __future__ import annotations

import json
from pathlib import Path

from signalforge.engines.strategy_selection.feature_native_stage11_candidate_expansion import (
    build_feature_native_stage11_candidates,
    build_output_row,
    normalise_horizons,
)


def basis(
    *,
    strategy: str = "long_call",
    horizons: list[int] | None = None,
) -> dict:
    return {
        "symbol": "SPY",
        "decision_date": "2025-01-02",
        "strategy": strategy,
        "strategy_family": "long_premium",
        "strategy_structure": "single_leg_option",
        "strategy_direction": "bullish",
        "premium_profile": "debit",
        "defined_risk": True,
        "candidate_rank": 1,
        "allowed_holding_period_days": horizons or [5, 10, 21, 45],
        "strategy_map_status": "discouraged",
        "strategy_family_status": "allowed",
        "strategy_family_statuses": {
            "long_premium": "allowed",
        },
        "asset_thesis_score": -1.0,
        "option_structure_score": 0.5,
        "regime_context_score": 0.0,
        "economic_map_score": -0.5,
        "classification_counts": {
            "affirm": 1,
            "contradict": 2,
        },
        "feature_evaluations": [],
        "source_features": {
            "asset": {
                "behavior_state": "constructive",
            },
            "option": {
                "option_behavior_state": "sample_limited",
                "liquidity_state": "liquid",
                "term_structure_shape": "backwardation",
                "term_expiration_count": 3,
            },
            "regime": {
                "regime_state": "risk_on",
            },
        },
        "source_availability": {},
        "source_control": {},
        "source_lineage": {},
        "candidate_generation_policy": {
            "economic_score_hard_gate": False,
        },
    }


def rule(
    *,
    can_backtest: bool = True,
) -> dict:
    return {
        "underlying_symbol": "SPY",
        "quote_date": "2025-01-02",
        "strategy_name": "long_call",
        "final_execution_state": (
            "allowed"
            if can_backtest
            else "block"
        ),
        "can_backtest_new_entry": can_backtest,
        "requires_manual_review": False,
        "structure_available": True,
        "candidate_contract_count": 100,
        "candidate_pair_count": 0,
        "candidate_structure_count": 100,
        "expiration_count_with_structures": 3,
        "overlay_state": "allowed",
        "rolling_liquidity_tier": "liquid",
        "fill_price_mode": "mid",
        "max_allowed_relative_spread": 0.15,
        "blockers": (
            []
            if can_backtest
            else ["metric_overlay_blocked"]
        ),
        "warnings": [],
    }


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(
            json.dumps(row) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def test_horizons_are_strategy_contract_driven() -> None:
    assert normalise_horizons(
        basis(horizons=[45, 5, 10, 5, 21])
    ) == [5, 10, 21, 45]


def test_discouraged_basis_remains_candidate() -> None:
    output = build_output_row(
        basis=basis(),
        rule=rule(),
        holding_period_days=5,
    )

    assert output["strategy_map_status"] == "discouraged"
    assert output["is_trainable_candidate"] is True
    assert output["can_backtest_new_entry"] is True
    assert output["strategy_candidate_state"] == "available"


def test_execution_rule_can_reject_without_removing_basis() -> None:
    output = build_output_row(
        basis=basis(),
        rule=rule(can_backtest=False),
        holding_period_days=10,
    )

    assert output["is_trainable_candidate"] is True
    assert output["can_backtest_new_entry"] is False
    assert output["strategy_candidate_state"] == "blocked"
    assert "execution_rule_blocked" in output[
        "execution_reject_reasons"
    ]


def test_missing_rule_is_explicit() -> None:
    output = build_output_row(
        basis=basis(),
        rule=None,
        holding_period_days=21,
    )

    assert output["execution_rule_found"] is False
    assert output["can_backtest_new_entry"] is False
    assert "missing_resolved_strategy_execution_rule" in output[
        "execution_reject_reasons"
    ]


def test_small_fixture_expands_and_partitions(tmp_path: Path) -> None:
    basis_path = tmp_path / "basis.jsonl"
    rules_path = tmp_path / "rules.jsonl"
    output_dir = tmp_path / "out"
    one_basis = basis(horizons=[5, 10])
    write_jsonl(basis_path, [one_basis])
    write_jsonl(rules_path, [rule()])

    summary = build_feature_native_stage11_candidates(
        candidate_basis_rows_path=basis_path,
        resolved_rules_path=rules_path,
        output_dir=output_dir,
    )

    # Production size checks intentionally make the synthetic summary not ready,
    # while the expansion and partition remain testable.
    assert summary["expected_expanded_row_count"] == 2
    assert summary["expanded_candidate_row_count"] == 2
    assert summary["qualified_row_count"] == 2
    assert summary["rejected_row_count"] == 0
    assert summary["missing_resolved_rule_basis_key_count"] == 0
