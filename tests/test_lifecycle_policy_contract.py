from __future__ import annotations

from dataclasses import replace

from signalforge.engines.execution.lifecycle_policy import (
    LifecycleAuthorization,
    LifecycleOutcomeRecord,
    SettlementSource,
    default_lifecycle_policy_catalog,
    validate_policy_catalog,
    validate_unique_outcomes,
)


def test_default_catalog_is_valid_and_versioned() -> None:
    catalog = default_lifecycle_policy_catalog()
    assert not validate_policy_catalog(catalog)
    assert all(".v" in contract.policy_id for contract in catalog)


def test_proxy_policy_cannot_be_training_authorized() -> None:
    proxy = default_lifecycle_policy_catalog()[1]
    invalid = replace(proxy, authorization=LifecycleAuthorization.TRAINING_AUTHORIZED)
    assert "expiration_close_proxy_cannot_be_training_authorized" in invalid.validate()


def test_valid_negative_outcome_is_retained() -> None:
    scheduled = default_lifecycle_policy_catalog()[0]
    outcome = LifecycleOutcomeRecord(
        entry_id="entry_1",
        policy_id=scheduled.policy_id,
        strategy="iron_condor",
        symbol="SPY",
        decision_date="2021-01-01",
        outcome_availability_date="2021-01-20",
        adjusted_return=-1.0,
        data_state="complete",
        outcome_date="2021-01-19",
        leg_quote_dates=("2021-01-19",) * 4,
    )
    assert not outcome.validate_against(scheduled)


def test_asynchronous_package_is_invalid_for_common_date_policy() -> None:
    scheduled = default_lifecycle_policy_catalog()[0]
    outcome = LifecycleOutcomeRecord(
        entry_id="entry_2",
        policy_id=scheduled.policy_id,
        strategy="iron_condor",
        symbol="SPY",
        decision_date="2021-01-01",
        outcome_availability_date="2021-01-20",
        adjusted_return=-0.5,
        data_state="complete",
        outcome_date="2021-01-19",
        leg_quote_dates=("2021-01-18", "2021-01-19", "2021-01-19", "2021-01-19"),
    )
    assert "valid_outcome_requires_common_package_date" in outcome.validate_against(scheduled)


def test_duplicate_entry_policy_is_rejected() -> None:
    scheduled = default_lifecycle_policy_catalog()[0]
    base = dict(
        entry_id="entry_dup",
        policy_id=scheduled.policy_id,
        strategy="long_call",
        symbol="SPY",
        decision_date="2021-01-01",
        outcome_availability_date="2021-01-20",
        adjusted_return=0.1,
        data_state="complete",
        outcome_date="2021-01-19",
        leg_quote_dates=("2021-01-19",),
    )
    rows = [LifecycleOutcomeRecord(**base), LifecycleOutcomeRecord(**base)]
    assert validate_unique_outcomes(rows)
