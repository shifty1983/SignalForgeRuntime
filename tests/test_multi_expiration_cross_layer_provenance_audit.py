from __future__ import annotations

from signalforge.backtesting import (
    multi_expiration_cross_layer_provenance_audit as audit,
)


def test_expected_cross_layer_counts() -> None:
    assert (
        audit.EXPECTED_EXACT_SAME_LAYER_ROWS
        + audit.EXPECTED_EXACT_CROSS_LAYER_ROWS
        == audit.EXPECTED_SELECTED_ROWS
    )


def test_residual_components() -> None:
    assert (
        audit.EXPECTED_MISSING_SAME_LAYER_ROWS
        + audit.EXPECTED_LATER_SAME_LAYER_ROWS
        + 1
        == audit.EXPECTED_EXACT_CROSS_LAYER_ROWS
    )


def test_reference_policy_identifier() -> None:
    assert (
        audit.REFERENCE_POLICY_ID
        == "per_leg_layer_id_priority_exact_date"
    )


def test_residual_summary_hash_is_pinned() -> None:
    assert (
        audit.EXPECTED_RESIDUAL_SUMMARY_SHA256
        == "f44705c11b4d1270b95e22fb1be756523c289bb483a9b0ef1ff03883970587f4"
    )


def test_no_profitability_or_merge_authorization() -> None:
    source = audit.Path(audit.__file__).read_text(encoding="utf-8")
    assert '"profitability_used_to_select_policy": False' in source
    assert '"outcome_merge_authorized": False' in source
    assert '"expectancy_rebuild_authorized": False' in source
