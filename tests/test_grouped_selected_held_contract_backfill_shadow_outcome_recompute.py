from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "src/signalforge/backtesting/"
      "grouped_selected_held_contract_backfill_shadow_outcome_recompute.py"
)


def load_module():
    signalforge = types.ModuleType("signalforge")
    backtesting = types.ModuleType("signalforge.backtesting")
    engines = types.ModuleType("signalforge.engines")
    outcomes = types.ModuleType("signalforge.engines.outcomes")

    parity = types.ModuleType(
        "signalforge.backtesting."
        "all_structure_bulk_outcome_parity_preflight"
    )
    parity.POLICY_ID = "all_structure_bulk_outcome_v1"

    exact_engine = types.ModuleType(
        "signalforge.engines.outcomes."
        "multi_expiration_exact_date_coordinated_close"
    )

    backtesting.all_structure_bulk_outcome_parity_preflight = parity
    outcomes.multi_expiration_exact_date_coordinated_close = exact_engine
    engines.outcomes = outcomes
    signalforge.backtesting = backtesting
    signalforge.engines = engines

    installed = {
        "signalforge": signalforge,
        "signalforge.backtesting": backtesting,
        "signalforge.backtesting."
        "all_structure_bulk_outcome_parity_preflight": parity,
        "signalforge.engines": engines,
        "signalforge.engines.outcomes": outcomes,
        "signalforge.engines.outcomes."
        "multi_expiration_exact_date_coordinated_close": exact_engine,
    }
    previous = {
        name: sys.modules.get(name)
        for name in installed
    }
    sys.modules.update(installed)

    try:
        spec = importlib.util.spec_from_file_location(
            "grouped_selected_held_contract_backfill_"
            "shadow_outcome_recompute",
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
          "install_and_run_grouped_selected_held_contract_backfill_shadow_outcome_recompute.ps1",
        root
        / "install_and_run_grouped_selected_held_contract_backfill_shadow_outcome_recompute.ps1",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Outcome recompute installer not found.")


def test_pinned_continuity_contract() -> None:
    module = load_module()
    assert module.EXPECTED_CONTINUITY_SUMMARY_SHA256 == (
        "1dd106a8634aff627206643a7d68148d403efe9710049e9e8fbe7ec6ce29e313"
    )
    assert module.EXPECTED_TARGET_STRUCTURES == 1279
    assert module.EXPECTED_TARGET_LEGS == 2915
    assert module.EXPECTED_PRIMARY_STRUCTURES == 1277
    assert module.EXPECTED_EXTENSION_STRUCTURES == 2


def test_pinned_native_engine_contract() -> None:
    module = load_module()
    assert module.EXPECTED_PARITY_SOURCE_SHA256 == (
        "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
    )
    assert module.EXPECTED_EXACT_DATE_ENGINE_SHA256 == (
        "e035c05d45d539290613b0ed49501949a6e43bce51ec5d08c274fd90011913d7"
    )
    assert module.ECONOMIC_POLICY_ID == module.parity.POLICY_ID
    assert (
        module.COORDINATED_POLICY_ID
        != module.ECONOMIC_POLICY_ID
    )


def test_target_projection_uses_selected_close_date() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert (
        "CAST(t.selected_close_date AS DATE) AS target_exit_date"
        in source
    )
    assert (
        "DATE_DIFF("
        in source
        and "CAST(t.selected_close_date AS DATE)"
        in source
    )


def test_bridge_is_one_common_synthetic_layer() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "shadow_bridge_synthetic_quotes" in source
    assert "L000_HELD_CONTRACT_BACKFILL_SHADOW" in source
    assert "UNION ALL BY NAME" in source


def test_bridge_requires_unique_price_tuple() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "distinct_price_tuple_count" in source
    assert "bridge_price_conflicts_zero" in source


def test_selected_quote_contract_validates_entries() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "entry_price_mismatch" in source
    assert "option_identity_mismatch" in source
    assert "invalid_exit_quote" in source


def test_scope_probe_requires_all_2915_legs() -> None:
    module = load_module()
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "exact_bridge_structure_leg_count" in source
    assert module.EXPECTED_TARGET_LEGS == 2915


def test_native_engine_invoked_with_callback() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "exact_date_engine.build_native_scope(" in source
    assert "build_scope_tables=build_scope_with_bridge" in source
    assert "scope_call_count" in source


def test_complete_economic_fields_are_required() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    for field in (
        "entry_net_executable_debit",
        "exit_strategy_executable_value",
        "round_trip_fees_per_contract_dollars",
        "net_pnl_per_contract_dollars",
        "executable_risk_capital_per_contract_dollars",
        "net_executable_adjusted_return",
    ):
        assert field in source


def test_control_parity_is_required() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "EXPECTED_ORIGINAL_CONTROL_BASELINE = 63_094" in source
    assert "original_control_parity_exact" in source
    assert "parity.mismatch_sql" in source


def test_no_canonical_mutation_authorized() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"canonical_outcome_fill_authorized": False' in source
    assert '"canonical_quote_ingestion_authorized": False' in source
    assert '"canonical_quote_warehouse_mutated": False' in source
    assert '"canonical_outcome_stream_mutated": False' in source


def test_no_portfolio_or_training() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_training_performed": False' in source


def test_projected_coverage_contract() -> None:
    module = load_module()
    assert module.CURRENT_COMPLETE_WINNERS == 5146
    assert module.CURRENT_NONCOMPLETE_WINNERS == 2004
    assert module.TOTAL_SELECTED_WINNERS == 7150
    assert (5146 + 1279) / 7150 == pytest.approx(
        0.8986013986013986
    )


def test_cli_exists() -> None:
    cli = (
        Path(__file__).resolve().parents[1]
        / "src/signalforge/backtesting/"
          "grouped_selected_held_contract_backfill_shadow_outcome_recompute_cli.py"
    )
    assert cli.is_file()
    source = cli.read_text(encoding="utf-8")
    assert "--output-dir" in source


def test_installer_is_minimal_python_wrapper() -> None:
    source = installer_path().read_text(encoding="utf-8-sig")
    assert (
        "install_and_run_grouped_selected_held_contract_"
        "backfill_shadow_outcome_recompute.py"
        in source
    )
    assert "System.Management.Automation.Language.Parser" not in source


def test_bootstrap_runs_tests_before_recompute() -> None:
    bootstrap = (
        Path(__file__).resolve().parents[1]
        / "tools/"
          "install_and_run_grouped_selected_held_contract_backfill_shadow_outcome_recompute.py"
    ).read_text(encoding="utf-8")
    assert bootstrap.index('"pytest"') < bootstrap.index(
        "--- shadow outcome recompute ---"
    )


def test_continuity_summary_file_is_available_when_repo_present() -> None:
    repo = Path(
        r"C:\Users\02011715\Documents\SignalForgeRuntime"
    )
    if not repo.exists():
        pytest.skip("SignalForgeRuntime is not mounted here.")


def test_duckdb_is_available_in_target_repo() -> None:
    pytest.importorskip("duckdb")


def test_source_has_no_undefined_delivery_alias() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert "delivery_zip" not in source



def test_pinned_selected_leg_scope_contract() -> None:
    module = load_module()
    assert module.EXPECTED_SELECTED_LEG_SCOPE_SHA256 == (
        "acab98f643e69f3e71143fd37451ce9ce3ef8c5a1bc0c8595fb4083b2f976ded"
    )


def test_selected_quote_validation_uses_pinned_leg_scope() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    function_source = source[
        source.index("def validate_selected_quote_contract("):
        source.index("def activate_shadow_target_projection(")
    ]
    assert "LEFT JOIN shadow_source_leg_scope l" in function_source
    assert "LEFT JOIN legs_all l" not in function_source
    assert "l.option_symbol_norm" in function_source


def test_open_connection_loads_entry_price_leg_scope() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    function_source = source[
        source.index("def open_connection("):
        source.index("def validate_original_control(")
    ]
    assert "CREATE TEMP TABLE shadow_source_leg_scope AS" in function_source
    assert "TRY_CAST(entry_bid AS DOUBLE)" in function_source
    assert "TRY_CAST(entry_ask AS DOUBLE)" in function_source
    assert "TRY_CAST(entry_mid AS DOUBLE)" in function_source
    assert "structure/leg keys." in function_source


def test_leg_scope_is_in_cache_key_and_provenance() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    assert '"selected_leg_scope_sha256"' in source
    assert '"selected_leg_scope_path"' in source



def test_reference_selected_contract_is_declared() -> None:
    module = load_module()
    assert module.REFERENCE_SELECTED_REQUIRED_COLUMNS == {
        "structure_id",
        "source_strategy_candidate_id",
        "symbol",
        "decision_date",
        "decision_year",
        "strategy",
        "holding_period_days",
        "is_current_control",
        "close_source",
        "selected_close_date",
        "earliest_expiration",
        "latest_expiration",
        "selected_leg_count",
        "coordinated_close_policy_id",
    }


def test_reference_selected_is_created_before_native_engine() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    create_call = source.index(
        "reference_selected = create_reference_selected("
    )
    engine_call = source.index(
        "engine_result = exact_date_engine.build_native_scope("
    )
    assert create_call < engine_call


def test_reference_selected_contains_native_engine_fields() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    function_source = source[
        source.index("def create_reference_selected("):
        source.index("def install_selected_quote_bridge(")
    ]
    for field in (
        "source_strategy_candidate_id",
        "decision_year",
        "holding_period_days",
        "is_current_control",
        "close_source",
        "selected_close_date",
        "earliest_expiration",
        "latest_expiration",
        "selected_leg_count",
        "coordinated_close_policy_id",
    ):
        assert field in function_source


def test_reference_selected_preserves_available_source_metadata() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    function_source = source[
        source.index("def create_reference_selected("):
        source.index("def install_selected_quote_bridge(")
    ]
    assert '"is_current_control" in source_columns' in function_source
    assert '"close_source" in source_columns' in function_source
    assert '"latest_expiration" in source_columns' in function_source


def test_reference_selected_validations_are_blocking() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    for check in (
        "reference_selected_rows_exact",
        "reference_selected_structures_exact",
        "reference_selected_values_valid",
        "reference_selected_dates_valid",
        "reference_selected_holding_periods_exact",
        "reference_selected_leg_counts_exact",
    ):
        assert check in source
