from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_winner_right_censoring_construction_audit as audit,
)


def test_passing_inputs_are_pinned() -> None:
    assert audit.EXPECTED_SHADOW_SUMMARY_SHA256 == (
        "79971da01be437710011eb692bbbda6f831b98345b98f9d20cbb3efe99c3dfae"
    )
    assert audit.EXPECTED_ROOT_CAUSE_SUMMARY_SHA256 == (
        "abba55bcba8219e56e4ea443abc31d87bbe5849a4a5c57b77e0201ab3514065a"
    )
    assert audit.EXPECTED_RESIDUAL_SUMMARY_SHA256 == (
        "91b66cf7c2875966dd75168c2f695033003df95a76c72a3af85deaf56d3ce9ea"
    )


def test_quote_inputs_are_pinned() -> None:
    assert audit.EXPECTED_QUOTE_SYMBOL_STATS_SHA256 == (
        "c4d0392f88d7ea742ba47abae1379252c96bf39b65d02ef0c31745c4df69aef7"
    )
    assert audit.EXPECTED_QUOTES_VALID_SHA256 == (
        "8ba896bd4556d713dfdf8e68d070efb416d4c2912b5941b6278b1dce4b141321"
    )


def test_scope_counts_are_pinned() -> None:
    assert audit.EXPECTED_SELECTED_WINNERS == 7150
    assert audit.EXPECTED_FINAL_COMPLETE == 5146
    assert audit.EXPECTED_FINAL_UNRESOLVED == 2004
    assert audit.EXPECTED_HISTORY_ENDED_SELECTED == 1544


def test_global_right_censoring_precedes_contract_classification() -> None:
    result = audit.classify_history_ended_structure(
        target_after_expiration=False,
        target_not_after_decision=False,
        leg_count_mismatch=False,
        missing_contract_identity_count=0,
        history_ended_leg_count=2,
        target_after_global_end=True,
        missing_leg_without_layer_lineage_count=0,
        missing_leg_source_continued_count=2,
        missing_leg_source_ended_count=0,
    )
    assert result == "global_dataset_right_censored"


def test_contract_truncation_classification() -> None:
    result = audit.classify_history_ended_structure(
        target_after_expiration=False,
        target_not_after_decision=False,
        leg_count_mismatch=False,
        missing_contract_identity_count=0,
        history_ended_leg_count=1,
        target_after_global_end=False,
        missing_leg_without_layer_lineage_count=0,
        missing_leg_source_continued_count=1,
        missing_leg_source_ended_count=0,
    )
    assert result == "contract_history_truncated_while_source_continued"


def test_source_layer_right_censoring_classification() -> None:
    result = audit.classify_history_ended_structure(
        target_after_expiration=False,
        target_not_after_decision=False,
        leg_count_mismatch=False,
        missing_contract_identity_count=0,
        history_ended_leg_count=2,
        target_after_global_end=False,
        missing_leg_without_layer_lineage_count=0,
        missing_leg_source_continued_count=0,
        missing_leg_source_ended_count=2,
    )
    assert result == "source_layer_right_censored"


def test_lifecycle_defect_is_fail_closed() -> None:
    result = audit.classify_history_ended_structure(
        target_after_expiration=True,
        target_not_after_decision=False,
        leg_count_mismatch=False,
        missing_contract_identity_count=0,
        history_ended_leg_count=1,
        target_after_global_end=True,
        missing_leg_without_layer_lineage_count=0,
        missing_leg_source_continued_count=0,
        missing_leg_source_ended_count=1,
    )
    assert result == (
        "construction_inconsistency_target_after_expiration"
    )


def test_audit_separates_construction_from_evaluation() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "construction_and_outcome_evaluation_are_separate" in source
    assert "target_exit_date_is_a_lifecycle_instruction_not_quote_proof" in source
    assert "globally_evaluable_at_dataset_cutoff_flag" in source


def test_audit_uses_contract_and_layer_history() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "target_contract_layer_stats" in source
    assert "layer_global_stats" in source
    assert "contract_layers_ended_while_source_continued_count" in source


def test_no_outcome_or_policy_mutation() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert '"outcomes_recomputed": False' in source
    assert '"outcome_stream_mutated": False' in source
    assert '"recovery_policy_changed": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source
    assert '"promotion_performed": False' in source
    assert '"commit_performed": False' in source



def test_plain_list_strategy_aggregation_requires_no_duckdb_registration() -> None:
    rows = [
        {
            "strategy": "iron_condor",
            "holding_period_days": 45,
            "right_censoring_class": "global_dataset_right_censored",
            "scheduled_follow_up_days": 45,
            "global_quote_days_remaining_at_decision": 12,
            "maximum_contract_history_shortfall_days": 33,
        },
        {
            "strategy": "iron_condor",
            "holding_period_days": 45,
            "right_censoring_class":
                "contract_history_truncated_while_source_continued",
            "scheduled_follow_up_days": 45,
            "global_quote_days_remaining_at_decision": 90,
            "maximum_contract_history_shortfall_days": 8,
        },
    ]
    result = audit._aggregate_strategy_horizon_rows(rows)
    assert result == [
        {
            "strategy": "iron_condor",
            "holding_period_days": 45,
            "structure_count": 2,
            "global_dataset_right_censored_count": 1,
            "inside_global_range_history_failure_count": 1,
            "average_scheduled_follow_up_days": 45.0,
            "average_global_quote_days_remaining_at_decision": 51.0,
            "average_maximum_contract_history_shortfall_days": 20.5,
        }
    ]


def test_plain_list_year_aggregation_preserves_date_bounds() -> None:
    rows = [
        {
            "decision_year": 2026,
            "decision_date": "2026-04-01",
            "target_exit_date": "2026-05-16",
            "right_censoring_class": "global_dataset_right_censored",
        },
        {
            "decision_year": 2026,
            "decision_date": "2026-03-01",
            "target_exit_date": "2026-04-15",
            "right_censoring_class": "source_layer_right_censored",
        },
    ]
    result = audit._aggregate_year_rows(rows)
    assert result == [
        {
            "decision_year": 2026,
            "structure_count": 2,
            "global_dataset_right_censored_count": 1,
            "inside_global_range_count": 1,
            "minimum_decision_date": "2026-03-01",
            "maximum_decision_date": "2026-04-01",
            "minimum_target_exit_date": "2026-04-15",
            "maximum_target_exit_date": "2026-05-16",
        }
    ]


def test_runtime_does_not_register_python_list_with_duckdb() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert 'connection.register(' not in source
    assert 'connection.unregister(' not in source
    assert "_aggregate_strategy_horizon_rows" in source
    assert "_aggregate_year_rows" in source
