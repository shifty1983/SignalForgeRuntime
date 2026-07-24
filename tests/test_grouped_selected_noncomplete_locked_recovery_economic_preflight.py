from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_noncomplete_locked_recovery_economic_preflight as preflight,
)


def test_candidate_counts_balance() -> None:
    assert (
        preflight.EXPECTED_SAME_EXPIRATION
        + preflight.EXPECTED_MULTI_EXPIRATION
        == preflight.EXPECTED_CANDIDATES
    )
    assert (
        preflight.EXPECTED_CURRENT_CONTROLS
        + preflight.EXPECTED_ALTERNATIVES
        == preflight.EXPECTED_CANDIDATES
    )


def test_recovery_source_counts_balance() -> None:
    assert (
        preflight.EXPECTED_SAME_FORWARD
        + preflight.EXPECTED_SAME_CROSS_LAYER
        == preflight.EXPECTED_SAME_EXPIRATION
    )
    assert (
        preflight.EXPECTED_MULTI_FORWARD
        + preflight.EXPECTED_MULTI_PRIOR
        == preflight.EXPECTED_MULTI_EXPIRATION
    )


def test_selected_winner_counts() -> None:
    assert (
        preflight.CURRENT_COMPLETE_WINNERS
        + preflight.CURRENT_NONCOMPLETE_WINNERS
        == preflight.TOTAL_SELECTED_WINNERS
    )


def test_policy_and_provenance_ids_are_stable() -> None:
    assert preflight.LOCKED_POLICY_ID == (
        "selected_noncomplete_locked_recovery_v1"
    )
    assert preflight.CROSS_LAYER_POLICY_ID == (
        "per_leg_layer_id_priority_exact_date"
    )


def test_inputs_are_pinned() -> None:
    assert preflight.EXPECTED_LOCK_SUMMARY_SHA256 == (
        "e45d173ca0fcb45d1497340618645a915900cd4743ca10e7811e680b9ae66750"
    )
    assert preflight.EXPECTED_LOCK_SOURCE_SHA256 == (
        "f4003a6016e8a59e6c25db05726c02eac9c1f7040edc926f2eadbabc140dce79"
    )
    assert preflight.EXPECTED_PARITY_SOURCE_SHA256 == (
        "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
    )
    assert preflight.EXPECTED_EXACT_DATE_ENGINE_SHA256 == (
        "e035c05d45d539290613b0ed49501949a6e43bce51ec5d08c274fd90011913d7"
    )


def test_scope_drop_contract() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    for suffix in (
        "planning_outcomes",
        "selected_leg_quotes",
        "selected_exit",
        "leg_quotes",
        "base",
        "legs",
        "structures",
    ):
        assert f'"{suffix}"' in source


def test_engine_is_used_for_exact_date_economics() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "exact_date_engine.build_native_scope" in source
    assert "core_native_outcomes_enriched" in source
    assert "locked_selected_quote_rows" in source
    assert "recovery_quote_lineage.parquet" in source
    assert "original_layer_id" in source
    assert "original_source_path" in source


def test_current_outcomes_do_not_select_policy() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert (
        '"realized_profitability_used_to_select_policy":'
        in source
    )
    assert (
        '"historical_probability_used_to_select_policy":'
        in source
    )
    assert '"economic_results_may_change_policy": False' in source


def test_preflight_does_not_merge_or_run_portfolio() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert '"outcome_merge_performed": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source


def test_reference_selected_derives_expiration_bounds_from_legs() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "CREATE TEMP TABLE reference_selected AS" in source
    assert "WITH leg_geometry AS" in source
    assert "MIN(CAST(l.expiration AS DATE))::DATE" in source
    assert "MAX(CAST(l.expiration AS DATE))::DATE" in source
    assert "FROM legs_all l" in source
    assert "s.latest_expiration" not in source
    assert "c.* EXCLUDE (earliest_expiration)" in source


def test_reference_selected_supplies_engine_close_source() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "END AS close_source" in source
    assert "'prior_common_date'" in source
    assert "'exact_target'" in source
    assert "'forward_common_date'" in source
    assert "candidate_close_source_vocabulary_exact" in source


def test_direct_exact_date_quote_bridge_is_installed() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "def _install_locked_exact_date_quote_bridge" in source
    assert "locked_selected_quote_rows" in source
    assert "locked_bridge_synthetic_quotes" in source
    assert "bridge_required_leg_rows_selected" in source


def test_bridge_preserves_cross_layer_provenance() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "per_leg_layer_priority" in source
    assert "direct_cross_layer_bridge" in source
    assert "original_layer_id" in source
    assert "original_source_path" in source


def test_bridge_does_not_change_locked_policy() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "EXPECTED_CANDIDATES = 194" in source
    assert "EXPECTED_SAME_CROSS_LAYER = 88" in source
    assert '"economic_results_may_change_policy": False' in source


def test_direct_lineage_replaces_empty_native_post_bridge_lineage() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "locked_selected_quote_rows" in source
    assert "quote_lineage_path" in source
    assert "core_native_lineage" not in source


def test_prescribed_close_is_projected_as_economic_target() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "def _activate_locked_prescribed_target_projection" in source
    assert "AS target_exit_date" in source
    assert "prescribed_target_dates_exact" in source
    assert "prescribed_target_holding_periods_exact" in source


def test_bridge_has_no_common_layer_fallback() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "per_leg_layer_priority_no_common_layer_fallback" in source
    assert "EXPECTED_FALLBACK_CROSS_LAYER_BRIDGE = 5" in source
    assert "bridge_fallback_cross_layer_structure_count_exact" in source


def test_all_active_quote_relations_receive_bridge() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "available_quote_relations" in source
    assert "bridged_quote_relations" in source
    assert "UNION ALL BY NAME" in source


def test_boundary_audit_is_pinned() -> None:
    assert preflight.EXPECTED_BOUNDARY_SUMMARY_SHA256 == (
        "de3da8fcc3dfdc036cbcd1d7fe2f09636dba768d626ffa75e436b5dc2e54eb49"
    )
    assert preflight.EXPECTED_BOUNDARY_SOURCE_SHA256 == (
        "6df537b4a88d8c30216fd42c381f91303f668122f4cb8b6644dc4b9f1736a49d"
    )


def test_quote_overlay_is_schema_driven() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "quote_contract_columns" in source
    assert "information_schema.columns" in source
    assert "available_quote_relations" in source


def test_parity_scope_probe_is_fail_closed() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "def _probe_locked_parity_quote_scope" in source
    assert "post_projection_bridge_structure_leg_count_exact" in source
    assert "post_projection_bridge_geometry_counts_exact" in source
    assert "Post-projection parity quote bridge failed" in source


def test_structure_leg_constant_is_defined_and_pinned() -> None:
    assert preflight.EXPECTED_STRUCTURE_LEGS == 430


def test_boundary_discovery_uses_defined_structure_leg_constant() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "EXPECTED_STRUCTURE_LEGS = 430" in source
    assert source.count("EXPECTED_STRUCTURE_LEGS") == 3
    assert (
        "== EXPECTED_STRUCTURE_LEGS"
        in source[
            source.index("def _latest_ready_boundary_summary"):
            source.index("def discover_inputs")
        ]
    )


def test_initial_parity_geometry_split_is_pinned() -> None:
    assert preflight.EXPECTED_INITIAL_PARITY_STRUCTURES == 152
    assert preflight.EXPECTED_INITIAL_PARITY_STRUCTURE_LEGS == 346
    assert preflight.EXPECTED_INITIAL_PARITY_CONTRACT_ONLY == 42


def test_predecessor_probe_evidence_is_retained() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "predecessor_probe_evidence" in source
    assert "EXPECTED_INITIAL_PARITY_STRUCTURE_LEGS" in source
    assert "EXPECTED_INITIAL_PARITY_CONTRACT_ONLY" in source


def test_bridge_is_installed_after_native_source_projection() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "def _build_scope_with_post_projection_bridge" in source
    assert "build_scope_tables_with_locked_bridge" in source
    assert (
        "build_scope_tables=build_scope_tables_with_locked_bridge"
        in source
    )
    assert "build_scope_tables=parity.build_scope_tables" not in source


def test_stale_pre_projection_probe_contract_names_are_absent() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "parity_probe_structure_leg_count_exact" not in source
    assert "parity_probe_initial_structure_leg_count_exact" not in source
    assert "parity_probe_multi_expiration_residual_exact" not in source
    assert "post_projection_bridge_structure_leg_count_exact" in source


def test_failed_v109_summary_is_pinned() -> None:
    assert preflight.EXPECTED_FAILED_V109_SUMMARY_SHA256 == (
        "f13c1dbf927b221a0abefbffbf673178de2ac1166b1d2b9f24684abafb53c178"
    )


def test_post_projection_bridge_counts_are_pinned() -> None:
    assert preflight.EXPECTED_POST_PROJECTION_PARITY_STRUCTURES == 194
    assert preflight.EXPECTED_POST_PROJECTION_PARITY_STRUCTURE_LEGS == 430


def test_native_scope_callback_runs_exactly_twice() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert '"scope_call_count": 0' in source
    assert "!= 2" in source
    assert "Native scope callback did not produce complete" in source


def test_native_economic_policy_uses_parity_policy_id() -> None:
    assert preflight.ECONOMIC_POLICY_ID == preflight.parity.POLICY_ID
    assert preflight.ECONOMIC_POLICY_ID != preflight.LOCKED_POLICY_ID


def test_native_engine_policy_arguments_are_separated() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert "coordinated_policy_id=LOCKED_POLICY_ID" in source
    assert "economic_policy_id=ECONOMIC_POLICY_ID" in source
    assert "economic_policy_id=LOCKED_POLICY_ID" not in source


def test_cache_key_and_summary_pin_native_economic_policy() -> None:
    source = Path(preflight.__file__).read_text(
        encoding="utf-8"
    )
    assert '"native_economic_policy_id"' in source
    assert "native_policy_separation_exact" in source
    assert "economic_preflight.v1_0_11" in source
