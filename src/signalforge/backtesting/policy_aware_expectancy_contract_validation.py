from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from signalforge.engines.execution.lifecycle_policy import (
    LifecycleOutcomeRecord,
    default_lifecycle_policy_catalog,
    validate_policy_catalog,
    validate_unique_outcomes,
)
from signalforge.engines.strategy_selection.policy_aware_expectancy import (
    ExpectancyObservation,
    ExpectancyQuery,
    ShrunkPriorOnlyPolicyExpectancy,
)


def build_contract_validation(output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    catalog = default_lifecycle_policy_catalog()
    catalog_errors = validate_policy_catalog(catalog)
    catalog_path = output_dir / "signalforge_lifecycle_policy_catalog.json"
    catalog_path.write_text(
        json.dumps([contract.to_dict() for contract in catalog], indent=2, sort_keys=True),
        encoding="utf-8",
    )

    scheduled = catalog[0]
    outcomes = [
        LifecycleOutcomeRecord(
            entry_id="fixture_loss",
            policy_id=scheduled.policy_id,
            strategy="bull_call_debit_spread",
            symbol="SPY",
            decision_date="2021-01-04",
            outcome_availability_date="2021-01-20",
            adjusted_return=-1.0,
            data_state="complete",
            outcome_date="2021-01-19",
            leg_quote_dates=("2021-01-19", "2021-01-19"),
        ),
        LifecycleOutcomeRecord(
            entry_id="fixture_win",
            policy_id=scheduled.policy_id,
            strategy="bull_call_debit_spread",
            symbol="SPY",
            decision_date="2021-02-01",
            outcome_availability_date="2021-02-20",
            adjusted_return=0.5,
            data_state="complete",
            outcome_date="2021-02-19",
            leg_quote_dates=("2021-02-19", "2021-02-19"),
        ),
    ]
    outcome_errors = []
    for outcome in outcomes:
        outcome_errors.extend(outcome.validate_against(scheduled))
    outcome_errors.extend(validate_unique_outcomes(outcomes))

    observations = [
        ExpectancyObservation.from_outcome(outcome, holding_period_days=10)
        for outcome in outcomes
    ]
    estimator = ShrunkPriorOnlyPolicyExpectancy(
        contracts={contract.policy_id: contract for contract in catalog},
        minimum_sample_count=1,
        shrinkage_prior_count=2.0,
    )
    estimator.fit(observations)
    estimate = estimator.estimate(
        ExpectancyQuery(
            entry_id="fixture_score",
            policy_id=scheduled.policy_id,
            symbol="SPY",
            strategy="bull_call_debit_spread",
            holding_period_days=10,
            decision_date="2021-03-01",
        )
    )
    estimate_path = output_dir / "signalforge_policy_aware_expectancy_fixture_estimate.json"
    estimate_path.write_text(json.dumps(asdict(estimate), indent=2, sort_keys=True), encoding="utf-8")

    checks = {
        "catalog_valid": not catalog_errors,
        "fixture_outcomes_valid": not outcome_errors,
        "negative_outcome_retained": estimate.negative_observation_count == 1,
        "positive_outcome_retained": estimate.positive_observation_count == 1,
        "policy_isolated": estimate.policy_id == scheduled.policy_id,
        "prior_only": estimate.last_availability_date == "2021-02-20",
        "one_outcome_per_entry_policy": not validate_unique_outcomes(outcomes),
        "no_performance_admission_gate": estimate.sample_count == 2,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    summary = {
        "artifact_type": "signalforge_lifecycle_policy_expectancy_contract_validation",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "policy_count": len(catalog),
        "training_authorized_policy_count": sum(
            contract.authorization.value == "training_authorized" for contract in catalog
        ),
        "research_only_policy_count": sum(
            contract.authorization.value == "research_only" for contract in catalog
        ),
        "contract_only_policy_count": sum(
            contract.authorization.value == "contract_only" for contract in catalog
        ),
        "fixture_observation_count": len(observations),
        "fixture_negative_count": estimate.negative_observation_count,
        "fixture_positive_count": estimate.positive_observation_count,
        "paths": {
            "catalog_path": str(catalog_path),
            "fixture_estimate_path": str(estimate_path),
        },
        "canonical_mutation_policy": "none",
        "expectancy_training_performed": False,
        "promotion_performed": False,
        "commit_performed": False,
    }
    summary_path = output_dir / "signalforge_lifecycle_policy_expectancy_contract_validation_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    summary["paths"]["summary_path"] = str(summary_path)
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    return summary
