from __future__ import annotations

from signalforge.backtesting import (
    all_structure_lifecycle_revised_outcome_materialization as materialization,
)


def test_revised_counts_balance() -> None:
    states = materialization.revised_state_counts()
    assert sum(states.values()) == materialization.EXPECTED_TOTAL_ROWS
    assert states["complete"] == 2_935_220
    assert (
        states["partial_missing_target_through_forward_common_date"]
        == 1_999_958
    )


def test_state_transition_arithmetic() -> None:
    assert (
        materialization.EXPECTED_ORIGINAL_COMPLETE
        + materialization.EXPECTED_SELECTED_COMPLETE
        == materialization.EXPECTED_REVISED_COMPLETE
    )
    assert (
        materialization.EXPECTED_ORIGINAL_MISSING_COMMON_DATE
        - materialization.EXPECTED_SELECTED_ROWS
        == materialization.EXPECTED_REVISED_MISSING_COMMON_DATE
    )
    assert (
        materialization.EXPECTED_ORIGINAL_RISK_MISSING
        + materialization.EXPECTED_SELECTED_RISK_MISSING
        == materialization.EXPECTED_REVISED_RISK_MISSING
    )


def test_identifier_quoting() -> None:
    assert materialization.quote_identifier("alpha") == '"alpha"'
    assert materialization.quote_identifier('a"b') == '"a""b"'


def test_selected_policy_contract() -> None:
    assert materialization.SELECTED_POLICY_ID == "prior_close_c05_s2000"
    assert materialization.EXPECTED_SELECTED_ROWS == 346_604
    assert materialization.EXPECTED_SELECTED_COMPLETE == 346_556
