from datetime import date

from signalforge.engines.execution.historical_outcome_observability import (
    COMPLETE_EXISTING,
    EXECUTION_PRICE_KIND_FLIP,
    INVALID_CONSTRUCTION_HORIZON,
    INVALID_RISK_DENOMINATOR,
    LATE_QUOTE_GAP,
    RECOVERABLE_EXTENDED_QUOTE_GAP,
    RIGHT_CENSORED,
    OutcomeObservabilityPolicy,
    classify_existing_row,
    classify_quote_missing_context,
)

POLICY = OutcomeObservabilityPolicy()


def row(**updates):
    value = {
        "decision_date": "2024-01-01",
        "holding_period_days": 10,
        "target_exit_date": "2024-01-11",
        "selected_legs": [{"expiration": "2024-02-16"}],
    }
    value.update(updates)
    return value


def test_complete_existing_requires_valid_risk():
    result = classify_existing_row(row(data_state="complete", risk_capital=2.5), policy=POLICY)
    assert result["observability_category"] == COMPLETE_EXISTING
    assert result["training_eligible"] is True


def test_near_zero_risk_is_excluded():
    result = classify_existing_row(row(data_state="complete", risk_capital=0.001), policy=POLICY)
    assert result["observability_category"] == INVALID_RISK_DENOMINATOR
    assert result["training_eligible"] is False


def test_price_kind_flip_is_excluded():
    result = classify_existing_row(row(data_state="partial_execution_price_kind_flip"), policy=POLICY)
    assert result["observability_category"] == EXECUTION_PRICE_KIND_FLIP


def test_invalid_horizon_is_upstream_rejection():
    result = classify_quote_missing_context(
        row(target_exit_date="2024-03-01", selected_legs=[{"expiration": "2024-02-16"}]),
        dataset_max_date=date(2024, 12, 31),
        common_quote_dates_after_target=[],
        every_leg_has_history=True,
        every_leg_has_post_target_quote=False,
        policy=POLICY,
    )
    assert result["observability_category"] == INVALID_CONSTRUCTION_HORIZON


def test_dataset_end_is_right_censored():
    result = classify_quote_missing_context(
        row(target_exit_date="2024-12-28", selected_legs=[{"expiration": "2025-02-21"}]),
        dataset_max_date=date(2024, 12, 31),
        common_quote_dates_after_target=[],
        every_leg_has_history=True,
        every_leg_has_post_target_quote=False,
        policy=POLICY,
    )
    assert result["observability_category"] == RIGHT_CENSORED


def test_quote_inside_five_day_extension_is_recoverable():
    result = classify_quote_missing_context(
        row(),
        dataset_max_date=date(2024, 12, 31),
        common_quote_dates_after_target=[date(2024, 1, 23)],
        every_leg_has_history=True,
        every_leg_has_post_target_quote=True,
        policy=POLICY,
    )
    assert result["observability_category"] == RECOVERABLE_EXTENDED_QUOTE_GAP
    assert result["recovery_quote_date"] == "2024-01-23"


def test_quote_after_extension_is_late_not_training_eligible():
    result = classify_quote_missing_context(
        row(),
        dataset_max_date=date(2024, 12, 31),
        common_quote_dates_after_target=[date(2024, 2, 1)],
        every_leg_has_history=True,
        every_leg_has_post_target_quote=True,
        policy=POLICY,
    )
    assert result["observability_category"] == LATE_QUOTE_GAP
    assert result["training_eligible"] is False
