from __future__ import annotations

import pytest

from signalforge.engines.execution.lifecycle_policy import default_lifecycle_policy_catalog
from signalforge.engines.strategy_selection.policy_aware_expectancy import (
    ExpectancyObservation,
    ExpectancyQuery,
    ShrunkPriorOnlyPolicyExpectancy,
)


def obs(entry: str, policy: str, available: str, value: float, strategy: str = "long_call") -> ExpectancyObservation:
    return ExpectancyObservation(
        entry_id=entry,
        policy_id=policy,
        symbol="SPY",
        strategy=strategy,
        holding_period_days=10,
        decision_date="2021-01-01",
        availability_date=available,
        adjusted_return=value,
    )


def test_negative_and_positive_observations_both_enter_estimate() -> None:
    catalog = default_lifecycle_policy_catalog()
    scheduled = catalog[0]
    estimator = ShrunkPriorOnlyPolicyExpectancy(
        {item.policy_id: item for item in catalog}, minimum_sample_count=1, shrinkage_prior_count=2
    )
    estimator.fit([
        obs("loss", scheduled.policy_id, "2021-01-10", -1.0),
        obs("win", scheduled.policy_id, "2021-01-11", 0.5),
    ])
    estimate = estimator.estimate(ExpectancyQuery(
        entry_id="score", policy_id=scheduled.policy_id, symbol="SPY",
        strategy="long_call", holding_period_days=10, decision_date="2021-02-01"
    ))
    assert estimate.sample_count == 2
    assert estimate.negative_observation_count == 1
    assert estimate.positive_observation_count == 1
    assert estimate.raw_mean == pytest.approx(-0.25)


def test_future_outcome_is_not_visible() -> None:
    catalog = default_lifecycle_policy_catalog()
    scheduled = catalog[0]
    estimator = ShrunkPriorOnlyPolicyExpectancy(
        {item.policy_id: item for item in catalog}, minimum_sample_count=1
    )
    estimator.fit([
        obs("past", scheduled.policy_id, "2021-01-10", -0.2),
        obs("future", scheduled.policy_id, "2021-03-10", 10.0),
    ])
    estimate = estimator.estimate(ExpectancyQuery(
        entry_id="score", policy_id=scheduled.policy_id, symbol="SPY",
        strategy="long_call", holding_period_days=10, decision_date="2021-02-01"
    ))
    assert estimate.sample_count == 1
    assert estimate.raw_mean == pytest.approx(-0.2)
    assert estimate.last_availability_date == "2021-01-10"


def test_lifecycle_policies_never_mix() -> None:
    catalog = default_lifecycle_policy_catalog()
    scheduled, proxy = catalog[:2]
    estimator = ShrunkPriorOnlyPolicyExpectancy(
        {item.policy_id: item for item in catalog}, minimum_sample_count=1
    )
    estimator.fit([
        obs("scheduled", scheduled.policy_id, "2021-01-10", -1.0),
        obs("proxy", proxy.policy_id, "2021-01-10", 4.0),
    ])
    estimate = estimator.estimate(ExpectancyQuery(
        entry_id="score", policy_id=scheduled.policy_id, symbol="SPY",
        strategy="long_call", holding_period_days=10, decision_date="2021-02-01"
    ))
    assert estimate.sample_count == 1
    assert estimate.raw_mean == pytest.approx(-1.0)


def test_duplicate_entry_policy_fails_closed() -> None:
    catalog = default_lifecycle_policy_catalog()
    scheduled = catalog[0]
    estimator = ShrunkPriorOnlyPolicyExpectancy({item.policy_id: item for item in catalog})
    row = obs("dup", scheduled.policy_id, "2021-01-10", -1.0)
    with pytest.raises(ValueError, match="duplicate entry/policy"):
        estimator.fit([row, row])


def test_contract_only_policy_cannot_fit_outcomes() -> None:
    catalog = default_lifecycle_policy_catalog()
    contract_only = catalog[2]
    estimator = ShrunkPriorOnlyPolicyExpectancy({item.policy_id: item for item in catalog})
    with pytest.raises(ValueError, match="contract-only policy"):
        estimator.fit([obs("row", contract_only.policy_id, "2021-01-10", -1.0, "calendar_spread")])
