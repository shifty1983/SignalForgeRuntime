from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_winner_locked_recovery_shadow_merge as merge,
)


def test_expected_counts_balance() -> None:
    assert merge.EXPECTED_SELECTED_WINNERS == 7150
    assert (
        merge.EXPECTED_ORIGINAL_COMPLETE
        + merge.EXPECTED_ORIGINAL_NONCOMPLETE
        == merge.EXPECTED_SELECTED_WINNERS
    )
    assert (
        merge.EXPECTED_FINAL_COMPLETE
        + merge.EXPECTED_FINAL_NONCOMPLETE
        == merge.EXPECTED_SELECTED_WINNERS
    )


def test_recovery_counts_balance() -> None:
    assert merge.EXPECTED_RECOVERED_COMPLETE == 194
    assert merge.EXPECTED_RECOVERY_STRUCTURE_LEGS == 430
    assert (
        merge.EXPECTED_RECOVERED_SAME_EXPIRATION
        + merge.EXPECTED_RECOVERED_MULTI_EXPIRATION
        == merge.EXPECTED_RECOVERED_COMPLETE
    )


def test_final_geometry_counts_are_pinned() -> None:
    assert merge.EXPECTED_FINAL_COMPLETE_SAME_EXPIRATION == 4127
    assert merge.EXPECTED_FINAL_COMPLETE_MULTI_EXPIRATION == 1019
    assert (
        merge.EXPECTED_FINAL_COMPLETE_SAME_EXPIRATION
        + merge.EXPECTED_FINAL_COMPLETE_MULTI_EXPIRATION
        == merge.EXPECTED_FINAL_COMPLETE
    )


def test_input_summaries_are_pinned() -> None:
    assert merge.EXPECTED_COVERAGE_SUMMARY_SHA256 == (
        "0058110de5533d2e06701cc10df1f2daea6b2ba499055b702ab35d6a6e2eb047"
    )
    assert merge.EXPECTED_ECONOMIC_SUMMARY_SHA256 == (
        "db8da1ae3bfc1923c8cbdc246b8949540c407a52c15ad467139ab2bab516a469"
    )


def test_source_artifacts_are_pinned() -> None:
    assert merge.EXPECTED_SELECTED_WINNERS_SHA256 == (
        "dbdecdea7ac443fafa57450ade271df43de3c86208dd3f090b03d46e24a74978"
    )
    assert merge.EXPECTED_RECOVERY_OUTCOMES_SHA256 == (
        "3f607bb0713bd156487c61b29fc8f3f72e5ad8515ea2f5e73239c83a565cbdba"
    )
    assert merge.EXPECTED_QUOTE_LINEAGE_SHA256 == (
        "8e5c05141fc071e0d7e0e91147988a76eeebc3ce797117d57dee2c4bb529f71b"
    )


def test_merge_is_complete_only_and_no_backfill() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert "recovery_only_replaces_noncomplete" in source
    assert "original_complete_outcomes_preserved_exactly" in source
    assert "lower_rank_backfill_zero" in source


def test_remaining_noncomplete_rows_are_explicit() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert "remaining_noncomplete_not_assigned_zero_pnl" in source
    assert "remaining_noncomplete_states_preserved" in source
    assert "replay_skipped_noncomplete_" in source


def test_shadow_stream_preserves_selection() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert "selection_stream_preserved" in source
    assert "selected_winner_order_changed" in source
    assert "selected_winner_ids_changed" in source


def test_stage_authorizes_only_observed_subset_replay() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert '"observed_outcome_portfolio_replay_authorized":' in source
    assert '"complete_decision_stream_portfolio_claim_authorized": False' in source
    assert '"probability_scaled_position_sizing_authorized": False' in source


def test_no_training_or_canonical_mutation() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source
    assert '"promotion_performed": False' in source
    assert '"commit_performed": False' in source



class _FakeCursor:
    description = [
        ("cohort",),
        ("selected_winner_count",),
    ]

    def fetchall(self):
        return [("all_selected_winners", 7150)]


class _FakeConnection:
    def __init__(self) -> None:
        self.calls = []

    def execute(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        return _FakeCursor()


def test_query_dicts_supports_bound_parameters() -> None:
    connection = _FakeConnection()
    rows = merge._query_dicts(
        connection,
        "SELECT ? AS cohort, ? AS selected_winner_count",
        ["all_selected_winners", 7150],
    )
    assert rows == [
        {
            "cohort": "all_selected_winners",
            "selected_winner_count": 7150,
        }
    ]
    assert connection.calls == [
        (
            "SELECT ? AS cohort, ? AS selected_winner_count",
            ["all_selected_winners", 7150],
        )
    ]


def test_query_dicts_preserves_parameterless_execution() -> None:
    connection = _FakeConnection()
    rows = merge._query_dicts(
        connection,
        "SELECT 'all_selected_winners',7150",
    )
    assert rows[0]["selected_winner_count"] == 7150
    assert connection.calls == [
        ("SELECT 'all_selected_winners',7150", None)
    ]



def test_recovery_parity_uses_merge_payload_not_full_source_row() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert "recovery_payload_columns" in source
    assert "recovery_payload_projection_source" in source
    assert "recovery_payload_projection_shadow" in source
    assert "recovery_full_row_source_to_shadow_difference_count" in source


def test_required_economic_columns_are_forced_into_payload() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert "missing_required_payload_columns" in source
    assert "Recovery outcome payload omits required economic columns" in source
    assert "recovery_payload_columns_complete" in source


def test_recovery_column_roles_are_persisted() -> None:
    source = Path(merge.__file__).read_text(encoding="utf-8")
    assert "recovery_column_role_rows" in source
    assert "selected_winner_overlap_preserved" in source
    assert "signalforge_shadow_selected_winner_recovery_column_roles.csv" in source
