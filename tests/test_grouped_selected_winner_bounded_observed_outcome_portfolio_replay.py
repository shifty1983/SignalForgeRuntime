from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "src/signalforge/backtesting/"
      "grouped_selected_winner_bounded_observed_outcome_portfolio_replay.py"
)


def load_module():
    duckdb = types.ModuleType("duckdb")
    signalforge = types.ModuleType("signalforge")
    backtesting = types.ModuleType("signalforge.backtesting")

    modules = {}
    for name in (
        "portfolio_equity_reconstruction",
        "portfolio_metrics_report",
        "portfolio_position_sizing_replay",
        "portfolio_selected_trade_sequence",
    ):
        module = types.ModuleType(
            "signalforge.backtesting." + name
        )
        setattr(backtesting, name, module)
        modules[
            "signalforge.backtesting." + name
        ] = module

    signalforge.backtesting = backtesting
    installed = {
        "duckdb": duckdb,
        "signalforge": signalforge,
        "signalforge.backtesting": backtesting,
        **modules,
    }
    previous = {
        name: sys.modules.get(name)
        for name in installed
    }
    sys.modules.update(installed)
    try:
        spec = importlib.util.spec_from_file_location(
            "grouped_selected_winner_bounded_observed_"
            "outcome_portfolio_replay",
            MODULE_PATH,
        )
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module
    finally:
        for name, value in previous.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value


def installer_path() -> Path:
    root = Path(__file__).resolve().parents[1]
    candidates = (
        root
        / "tools/"
          "install_and_run_grouped_selected_winner_bounded_observed_outcome_portfolio_replay.ps1",
        root
        / "install_and_run_grouped_selected_winner_bounded_observed_outcome_portfolio_replay.ps1",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Replay installer not found.")


def test_shadow_inputs_are_pinned() -> None:
    replay = load_module()
    assert replay.EXPECTED_SHADOW_MERGE_SUMMARY_SHA256 == (
        "a1dd3b6d3e4e9d5a45969bccfc9fb711118d103db1033d636b296cc4cefc5eae"
    )
    assert replay.EXPECTED_SHADOW_MERGE_SOURCE_SHA256 == (
        "2611dd67d1ff547a15354b8c2c187cee369ef354b9847fd01c915902571ad196"
    )
    assert replay.EXPECTED_SHADOW_STREAM_SHA256 == (
        "08cb137cfe8152342f9f966a4521c69226e13092450b742b13224f106599ca7a"
    )


def test_coverage_counts_are_pinned() -> None:
    replay = load_module()
    assert replay.EXPECTED_SELECTED_WINNERS == 7150
    assert replay.EXPECTED_COMPLETE_WINNERS == 6425
    assert replay.EXPECTED_ORIGINAL_COMPLETE == 4952
    assert replay.EXPECTED_LOCKED_RECOVERY_COMPLETE == 194
    assert replay.EXPECTED_HELD_BACKFILL_COMPLETE == 1279
    assert replay.EXPECTED_RECOVERED_COMPLETE == 1473
    assert replay.EXPECTED_NONCOMPLETE == 725


def test_coverage_fraction_is_exact() -> None:
    replay = load_module()
    assert replay.EXPECTED_COVERAGE_FRACTION == pytest.approx(
        0.8986013986013986
    )


def test_complete_only_summary_contract() -> None:
    replay = load_module()
    complete = [
        {"structure_id": "a"},
        {"structure_id": "b"},
    ]
    noncomplete = [{"structure_id": "c"}]
    value = replay._complete_only_sequence_summary(
        shadow_summary={
            "metrics": {"selected_winner_count": 3},
            "coverage": {},
        },
        complete_rows=complete,
        noncomplete_rows=noncomplete,
    )
    assert value["complete_only_filter_applied"] is True
    assert value["selected_winner_count"] == 2
    assert value["filtered_noncomplete_count"] == 1
    assert value["metrics"]["complete_count"] == 2
    assert value["metrics"]["noncomplete_count"] == 0
    assert value["coverage"]["complete_selected_winner_fraction"] == 1.0


def test_complete_rows_are_passed_to_sequence() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "strategy_selection_rows=sequence_input_rows" in source
    assert "strategy_selection_rows=complete_rows" not in source
    assert "strategy_selection_rows=shadow_rows" not in source
    assert (
        "strategy_selection_summary="
        "complete_only_sequence_summary"
        in source
    )


def test_noncomplete_filter_is_before_sequence_call() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    run_start = source.index("def run_replay(")
    filter_position = source.index(
        "complete_rows = [",
        run_start,
    )
    summary_position = source.index(
        "complete_only_sequence_summary =",
        filter_position,
    )
    sequence_position = source.index(
        "selected_sequence.build_portfolio_selected_trade_sequence(",
        summary_position,
    )
    assert filter_position < summary_position < sequence_position


def test_fixed_risk_policy_is_prespecified() -> None:
    replay = load_module()
    assert replay.STARTING_EQUITY == 100000.0
    assert replay.RISK_PER_TRADE_PCT == 0.01
    assert replay.MAX_TRADE_RISK_DOLLARS == 1000.0
    assert replay.MIN_REALIZED_RETURN == -1.0
    assert replay.MAX_REALIZED_RETURN == 10.0


def test_pipeline_uses_existing_replay_modules() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "portfolio_selected_trade_sequence" in source
    assert "portfolio_position_sizing_replay" in source
    assert "portfolio_equity_reconstruction" in source
    assert "portfolio_metrics_report" in source


def test_noncomplete_rows_are_explicit_skips() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert (
        "signalforge_observed_outcome_noncomplete_skip_ledger.csv"
        in source
    )
    assert "noncomplete_skip_ledger_exact" in source
    assert "capital_reallocation_after_noncomplete_zero" in source


def test_recovery_cohorts_are_separate() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "locked_recovery_complete_rows" in source
    assert "held_backfill_complete_rows" in source
    assert "selected_sequence_held_backfill_count_exact" in source


def test_no_probability_scaled_sizing() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"probability_scaled_position_sizing": False' in source
    assert "probability_scaled_sizing_not_used" in source


def test_full_stream_claim_is_prohibited() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert (
        '"complete_decision_stream_portfolio_claim_authorized":'
        in source
    )
    assert "complete_stream_claim_not_authorized" in source


def test_no_training_or_canonical_mutation() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"expectancy_trained": False' in source
    assert '"training_authorized": False' in source
    assert '"canonical_mutation_policy": "none"' in source
    assert '"promotion_performed": False' in source
    assert '"commit_performed": False' in source


def test_installer_is_present() -> None:
    source = installer_path().read_text(encoding="utf-8-sig")
    assert "bounded_observed_outcome_portfolio_replay_cli" in source


def test_duckdb_available_in_target_environment() -> None:
    pytest.importorskip("duckdb")



def test_installer_is_part_of_install_set() -> None:
    source = installer_path().read_text(encoding="utf-8-sig")
    assert (
        'Target = Join-Path $RepoRoot '
        '"tools\\install_and_run_grouped_selected_winner_'
        'bounded_observed_outcome_portfolio_replay.ps1"'
        in source
    )



def test_sequence_adapter_maps_observed_return_and_date() -> None:
    replay = load_module()
    rows = replay._build_sequence_input_rows(
        [
            {
                "structure_id": "structure-1",
                "decision_date": "2025-01-02",
                "symbol": "SPY",
                "strategy": "iron_condor",
                "data_state": "complete",
                "net_executable_adjusted_return": 0.25,
                "selected_exit_date": "2025-01-24",
            }
        ]
    )
    assert len(rows) == 1
    row = rows[0]
    assert row["realized_return"] == pytest.approx(0.25)
    assert row["selected_outcome_return"] == pytest.approx(0.25)
    assert row["selected_strategy_outcome_return"] == pytest.approx(0.25)
    assert row["realization_date"] == "2025-01-24"
    assert row["outcome_availability_date"] == "2025-01-24"
    assert row["selected_outcome_state"] == "complete"
    assert row["selection_state"] == "selected"
    assert row["portfolio_usable"] is True


def test_sequence_adapter_rejects_missing_realized_return() -> None:
    replay = load_module()
    with pytest.raises(ValueError, match="realized return"):
        replay._build_sequence_input_rows(
            [
                {
                    "structure_id": "structure-1",
                    "decision_date": "2025-01-02",
                    "symbol": "SPY",
                    "strategy": "iron_condor",
                    "data_state": "complete",
                    "selected_exit_date": "2025-01-24",
                }
            ]
        )


def test_sequence_adapter_rejects_out_of_bound_return() -> None:
    replay = load_module()
    with pytest.raises(
        ValueError,
        match="outside the prespecified replay bounds",
    ):
        replay._build_sequence_input_rows(
            [
                {
                    "structure_id": "structure-1",
                    "decision_date": "2025-01-02",
                    "symbol": "SPY",
                    "strategy": "iron_condor",
                    "data_state": "complete",
                    "net_executable_adjusted_return": 10.5,
                    "selected_exit_date": "2025-01-24",
                }
            ]
        )


def test_sequence_adapter_runs_before_sequence_call() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    run_start = source.index("def run_replay(")
    adapter_position = source.index(
        "sequence_input_rows = _build_sequence_input_rows(",
        run_start,
    )
    sequence_position = source.index(
        "selected_sequence.build_portfolio_selected_trade_sequence(",
        adapter_position,
    )
    assert adapter_position < sequence_position
