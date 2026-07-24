from __future__ import annotations

from signalforge.backtesting import all_structure_prior_close_policy_decision_grid_audit as audit


def test_policy_id() -> None:
    assert audit.policy_id(5, 0.20) == "prior_close_c05_s2000"
    assert audit.policy_id(10, 1.0 / 3.0) == "prior_close_c10_s3333"


def test_grid_contract() -> None:
    assert audit.CALENDAR_CAPS == (1, 3, 5, 10, 15)
    assert audit.SHORTFALL_CAPS[2] == 0.20
    assert audit.REFERENCE_CALENDAR_CAP == 5
    assert audit.REFERENCE_SHORTFALL_CAP == 0.20


def test_expected_counts() -> None:
    assert audit.EXPECTED_RESIDUAL_ROWS == 2_346_562
    assert audit.EXPECTED_CURRENT_COMPLETE_ROWS == 2_588_664
    assert audit.EXPECTED_SAME_EXPIRATION_ROWS == 4_935_443
