from __future__ import annotations

from pathlib import Path

from signalforge.backtesting import (
    grouped_selected_noncomplete_root_cause_audit as audit,
)


def test_selected_counts_balance() -> None:
    assert (
        audit.EXPECTED_SAME_EXPIRATION_NONCOMPLETE
        + audit.EXPECTED_MULTI_EXPIRATION_NONCOMPLETE
        == audit.EXPECTED_NONCOMPLETE_WINNERS
    )
    assert (
        audit.EXPECTED_NONCOMPLETE_WINNERS
        < audit.EXPECTED_SELECTED_WINNERS
    )


def test_same_expiration_reason_vocabulary() -> None:
    assert len(audit.SAME_EXPIRATION_REASON_VOCABULARY) == 6
    assert (
        "recoverable_common_layer_date_days_11_15"
        in audit.SAME_EXPIRATION_REASON_VOCABULARY
    )
    assert (
        "common_date_exists_only_across_source_layers"
        in audit.SAME_EXPIRATION_REASON_VOCABULARY
    )


def test_multi_expiration_recoverability_vocabulary() -> None:
    assert audit.MULTI_EXPIRATION_RECOVERABILITY_VOCABULARY == (
        "common_close_after_standard_forward_window",
        "other_prior_common_close_available",
    )


def test_policy_branch_maps_are_total() -> None:
    assert set(audit.POLICY_BRANCH_BY_SAME_REASON) == set(
        audit.SAME_EXPIRATION_REASON_VOCABULARY
    )
    assert set(audit.POLICY_BRANCH_BY_MULTI_CLASS) == set(
        audit.MULTI_EXPIRATION_RECOVERABILITY_VOCABULARY
    )


def test_inputs_are_pinned() -> None:
    assert audit.EXPECTED_COVERAGE_SUMMARY_SHA256 == (
        "0058110de5533d2e06701cc10df1f2daea6b2ba499055b702ab35d6a6e2eb047"
    )
    assert audit.EXPECTED_RESIDUAL_SUMMARY_SHA256 == (
        "91b66cf7c2875966dd75168c2f695033003df95a76c72a3af85deaf56d3ce9ea"
    )
    assert audit.EXPECTED_MULTI_SUMMARY_SHA256 == (
        "6a516880eee87fcb9c253b21413c7c9bb64dc315c5bfce394424a09d3301d0e7"
    )


def test_no_economics_or_portfolio_execution() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert '"portfolio_replay_performed": False' in source
    assert '"outcome_rematerialization_performed": False' in source
    assert '"expectancy_trained": False' in source
    assert '"canonical_mutation_policy": "none"' in source


def test_classification_is_outcome_blind() -> None:
    source = Path(audit.__file__).read_text(encoding="utf-8")
    assert '"classification_is_outcome_blind": True' in source
    assert '"future_profitability_used": False' in source
    assert '"recovery_policy_selected": False' in source
