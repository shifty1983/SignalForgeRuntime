from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_noncomplete_locked_recovery_quote_scope_boundary_audit as audit,
)


def test_expected_counts_are_pinned() -> None:
    assert audit.EXPECTED_CANDIDATES == 194
    assert audit.EXPECTED_STRUCTURE_LEGS == 430
    assert audit.EXPECTED_SYNTHETIC_IDENTITIES == 426


def test_provenance_split_balances() -> None:
    assert (
        audit.EXPECTED_COMMON_LAYER_STRUCTURES
        + audit.EXPECTED_LOCKED_CROSS_LAYER_STRUCTURES
        + audit.EXPECTED_FALLBACK_CROSS_LAYER_STRUCTURES
        == audit.EXPECTED_CANDIDATES
    )


def test_failed_result_is_pinned() -> None:
    assert audit.EXPECTED_FAILED_SUMMARY_SHA256 == (
        "a3722797fb6aef45669743041904d24eccc1b74d4217e2baa4b06a8426495e84"
    )


def test_sources_are_pinned() -> None:
    assert audit.EXPECTED_ECONOMIC_SOURCE_SHA256 == (
        "59c7385a7de755ed9b083571c45ff00139305913e83296189dfdfeb761f65d23"
    )
    assert audit.EXPECTED_PARITY_SOURCE_SHA256 == (
        "c7c17e1f9640f979bdf904b0cbc474f21cc2948c2c8f62631351258522d07dea"
    )
    assert audit.EXPECTED_ENGINE_SOURCE_SHA256 == (
        "e035c05d45d539290613b0ed49501949a6e43bce51ec5d08c274fd90011913d7"
    )


def test_boundary_stages_are_explicit() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "pre_engine_direct_match" in source
    assert "post_projection_direct_match" in source
    assert "boundary_scope_exact_leg_quotes" in source


def test_audit_uses_native_source_projection() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "exact_date_engine._create_source_projection" in source
    assert "exact_date_engine._activate_projected_sources" in source


def test_audit_builds_real_parity_scope() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert "parity.build_scope_tables" in source
    assert "locked_boundary_leg_quotes" not in source


def test_audit_does_not_run_economics_or_merge() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert '"economic_preflight_performed": False' in source
    assert '"outcome_merge_performed": False' in source
    assert '"portfolio_replay_performed": False' in source
    assert '"canonical_mutation_policy": "none"' in source
