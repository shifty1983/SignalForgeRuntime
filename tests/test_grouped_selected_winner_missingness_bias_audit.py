from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_winner_missingness_bias_audit as audit,
)


def test_passing_inputs_are_pinned() -> None:
    assert audit.EXPECTED_SHADOW_SUMMARY_SHA256 == (
        "79971da01be437710011eb692bbbda6f831b98345b98f9d20cbb3efe99c3dfae"
    )
    assert audit.EXPECTED_SHADOW_STREAM_SHA256 == (
        "1f83d1d57e952b4c97af8128a507e536a7a5643e1b089120bdcf250093d387f0"
    )
    assert audit.EXPECTED_ROOT_CAUSE_SUMMARY_SHA256 == (
        "abba55bcba8219e56e4ea443abc31d87bbe5849a4a5c57b77e0201ab3514065a"
    )


def test_final_coverage_counts_are_pinned() -> None:
    assert audit.EXPECTED_SELECTED_WINNERS == 7150
    assert audit.EXPECTED_COMPLETE_WINNERS == 5146
    assert audit.EXPECTED_ORIGINAL_COMPLETE == 4952
    assert audit.EXPECTED_RECOVERED_COMPLETE == 194
    assert audit.EXPECTED_UNRESOLVED == 2004


def test_remaining_root_causes_reconcile() -> None:
    assert sum(audit.EXPECTED_REMAINING_ROOT_CAUSES.values()) == 2004
    assert audit.EXPECTED_REMAINING_ROOT_CAUSES[
        "held_contract_quote_history_ended_before_target"
    ] == 1544
    assert audit.EXPECTED_REMAINING_ROOT_CAUSES[
        "other_prior_common_close_available"
    ] == 224


def test_recovered_root_causes_reconcile() -> None:
    assert sum(audit.EXPECTED_RECOVERED_ROOT_CAUSES.values()) == 194
    assert audit.EXPECTED_RECOVERED_ROOT_CAUSES[
        "common_date_exists_only_across_source_layers"
    ] == 88
    assert audit.EXPECTED_RECOVERED_ROOT_CAUSES[
        "recoverable_common_layer_date_days_11_15"
    ] == 64


def test_audit_dimensions_include_required_slices() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    for value in (
        '"decision_year"',
        '"strategy"',
        '"symbol"',
        '"holding_period_days"',
        '"outcome_geometry_class"',
    ):
        assert value in source


def test_optional_regime_behavior_and_liquidity_are_dynamic() -> None:
    assert "market_regime" in audit.OPTIONAL_DIMENSION_CANDIDATES
    assert "behavior_state" in audit.OPTIONAL_DIMENSION_CANDIDATES
    assert "liquidity_bucket" in audit.OPTIONAL_DIMENSION_CANDIDATES


def test_bias_metrics_are_prespecified() -> None:
    assert audit.MATERIAL_CRAMERS_V == 0.10
    assert audit.MATERIAL_STANDARDIZED_DIFFERENCE == 0.20
    assert audit.MATERIAL_RECOVERED_RETURN_GAP == 0.05
    assert audit.MIN_RELIABLE_SEGMENT_COUNT == 20


def test_full_stream_bounds_do_not_mutate_outcomes() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "full_stream_scenarios_are_sensitivity_bounds_not_imputation" in source
    assert '"outcome_stream_mutated": False' in source
    assert "unknown_outcomes_not_imputed_into_stream" in source


def test_audit_compares_recovered_and_original_performance() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "recovered_minus_original_average_return" in source
    assert "recovered_cohort_bias_direction" in source
    assert "outcome-blind recovered cohort" in source


def test_audit_does_not_run_portfolio_or_train() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"training_authorized": False' in source
    assert '"canonical_mutation_policy": "none"' in source
    assert '"promotion_performed": False' in source
    assert '"commit_performed": False' in source
