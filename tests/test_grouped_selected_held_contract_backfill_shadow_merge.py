from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "src/signalforge/backtesting/"
      "grouped_selected_held_contract_backfill_shadow_merge.py"
)


def load_module():
    spec = importlib.util.spec_from_file_location(
        "grouped_selected_held_contract_backfill_shadow_merge",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def installer_path() -> Path:
    root = Path(__file__).resolve().parents[1]
    candidates = (
        root
        / "tools/"
          "install_and_run_grouped_selected_held_contract_backfill_shadow_merge.ps1",
        root
        / "install_and_run_grouped_selected_held_contract_backfill_shadow_merge.ps1",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Shadow merge installer not found.")


def test_counts_balance() -> None:
    module = load_module()
    assert module.EXPECTED_SELECTED_WINNERS == 7150
    assert module.EXPECTED_BASE_COMPLETE == 5146
    assert module.EXPECTED_BASE_NONCOMPLETE == 2004
    assert module.EXPECTED_HELD_BACKFILL_COMPLETE == 1279
    assert module.EXPECTED_FINAL_COMPLETE == 6425
    assert module.EXPECTED_FINAL_NONCOMPLETE == 725
    assert 5146 + 1279 == 6425
    assert 2004 - 1279 == 725


def test_geometry_counts_balance() -> None:
    module = load_module()
    assert module.EXPECTED_BASE_SAME_COMPLETE == 4127
    assert module.EXPECTED_BASE_MULTI_COMPLETE == 1019
    assert module.EXPECTED_FINAL_SAME_COMPLETE == 5406
    assert module.EXPECTED_FINAL_MULTI_COMPLETE == 1019
    assert 5406 + 1019 == 6425


def test_pinned_inputs() -> None:
    module = load_module()
    assert module.EXPECTED_BASE_SUMMARY_SHA256 == (
        "79971da01be437710011eb692bbbda6f831b98345b98f9d20cbb3efe99c3dfae"
    )
    assert module.EXPECTED_BASE_STREAM_SHA256 == (
        "1f83d1d57e952b4c97af8128a507e536a7a5643e1b089120bdcf250093d387f0"
    )
    assert module.EXPECTED_RECOMPUTE_SUMMARY_SHA256 == (
        "bf3f3d31afca39d8ac5c02f1acb4a4b0767decddb84f9cd89f4d68a879e5ff55"
    )
    assert module.EXPECTED_RECOMPUTED_OUTCOMES_SHA256 == (
        "27e2f33c0239f056a4d35a706cf7037237f0a28f482b0d92c2b4e3ff0876ca47"
    )
    assert module.EXPECTED_RECOMPUTED_LINEAGE_SHA256 == (
        "61ca67b6b2b6b19a205b04ae960fd9a3d4ffbfc480c39577b7d7e5987b1c7692"
    )


def test_selection_identity_is_preserved() -> None:
    module = load_module()
    assert module.SELECTION_PRESERVE_COLUMNS == {
        "structure_id",
        "source_strategy_candidate_id",
        "symbol",
        "decision_date",
        "decision_year",
        "strategy",
        "is_current_control",
    }


def test_required_economics_are_declared() -> None:
    module = load_module()
    for column in (
        "data_state",
        "selected_exit_date",
        "entry_net_executable_debit",
        "exit_strategy_executable_value",
        "round_trip_fees_per_contract_dollars",
        "net_pnl_per_contract_dollars",
        "executable_risk_capital_per_contract_dollars",
        "net_executable_adjusted_return",
    ):
        assert column in module.REQUIRED_ECONOMIC_COLUMNS


def test_merge_projection_preserves_selection_columns() -> None:
    module = load_module()
    base = [
        "structure_id",
        "symbol",
        "data_state",
        "net_pnl_per_contract_dollars",
        "shadow_outcome_source",
        "shadow_merge_policy_id",
        "realized_positive_outcome",
        "observed_replay_state",
    ]
    outcomes = [
        "structure_id",
        "symbol",
        "data_state",
        "net_pnl_per_contract_dollars",
        "held_backfill_selected_close_date",
    ]
    sql, replaceable, new_columns = module.build_merge_projection(
        base_columns=base,
        outcome_columns=outcomes,
    )
    assert "symbol" not in replaceable
    assert "data_state" in replaceable
    assert "net_pnl_per_contract_dollars" in replaceable
    assert "held_backfill_selected_close_date" in new_columns
    assert "held_contract_backfill_complete" in sql


def test_new_outcomes_must_replace_only_noncomplete() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "overlap_previously_complete_count" in source
    assert "new_outcomes_replace_only_noncomplete" in source


def test_unaffected_rows_are_checked_bidirectionally() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "unaffected_source_to_merged" in source
    assert "unaffected_merged_to_source" in source
    assert "EXCEPT ALL" in source


def test_new_payload_is_checked_bidirectionally() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "new_payload_source_to_merged" in source
    assert "new_payload_merged_to_source" in source


def test_final_coverage_is_pinned() -> None:
    module = load_module()
    assert module.EXPECTED_FINAL_COMPLETE_FRACTION == pytest.approx(
        0.8986013986013986
    )


def test_no_forbidden_actions() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"canonical_outcome_stream_mutated": False' in source
    assert '"canonical_quote_warehouse_mutated": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_training_performed": False' in source
    assert '"lower_rank_backfill_not_performed": True' in source
    assert '"capital_reallocation_not_performed": True' in source


def test_cli_exists() -> None:
    path = (
        Path(__file__).resolve().parents[1]
        / "src/signalforge/backtesting/"
          "grouped_selected_held_contract_backfill_shadow_merge_cli.py"
    )
    assert path.is_file()
    assert "--output-dir" in path.read_text(encoding="utf-8")


def test_installer_is_minimal_wrapper() -> None:
    source = installer_path().read_text(encoding="utf-8-sig")
    assert (
        "install_and_run_grouped_selected_held_contract_backfill_shadow_merge.py"
        in source
    )


def test_bootstrap_runs_tests_before_merge() -> None:
    path = (
        Path(__file__).resolve().parents[1]
        / "tools/"
          "install_and_run_grouped_selected_held_contract_backfill_shadow_merge.py"
    )
    source = path.read_text(encoding="utf-8")
    assert source.index('"pytest"') < source.index(
        "--- held-contract shadow merge ---"
    )


def test_duckdb_available_in_target_environment() -> None:
    pytest.importorskip("duckdb")



def test_source_cohort_counts_are_complete_only() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert source.count(
        "WHEN data_state='complete'\n"
        "                      AND shadow_outcome_source=\n"
        "                          'original_selected_outcome'"
    ) == 2
    assert source.count(
        "WHEN data_state='complete'\n"
        "                      AND shadow_outcome_source=\n"
        "                          'locked_recovery_complete'"
    ) == 2
    assert (
        "WHEN data_state='complete'\n"
        "                      AND shadow_outcome_source=\n"
        "                          {sql_literal(NEW_OUTCOME_SOURCE)}"
        in source
    )


def test_noncomplete_original_rows_are_not_counted_as_original_complete() -> None:
    module = load_module()
    assert module.EXPECTED_SELECTED_WINNERS == 7150
    assert module.EXPECTED_ORIGINAL_COMPLETE == 4952
    assert module.EXPECTED_LOCKED_RECOVERY_COMPLETE == 194
    assert module.EXPECTED_BASE_COMPLETE == 5146
    assert (
        module.EXPECTED_ORIGINAL_COMPLETE
        + module.EXPECTED_LOCKED_RECOVERY_COMPLETE
        == module.EXPECTED_BASE_COMPLETE
    )
