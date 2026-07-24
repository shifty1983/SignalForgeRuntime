from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional, Protocol, Sequence

from signalforge.engines.execution.lifecycle_policy import (
    LifecycleAuthorization,
    LifecycleOutcomeRecord,
    LifecyclePolicyContract,
)

SCHEMA_VERSION = "signalforge_policy_aware_expectancy_interface.v1"


def _date(value: str) -> date:
    return datetime.strptime(value[:10], "%Y-%m-%d").date()


@dataclass(frozen=True)
class ExpectancyScope:
    scope_name: str
    key_fields: tuple[str, ...]

    def key_for(self, row: Mapping[str, Any]) -> tuple[str, ...]:
        return tuple(str(row.get(field, "")).strip() for field in self.key_fields)


DEFAULT_SCOPE_LADDER: tuple[ExpectancyScope, ...] = (
    ExpectancyScope("symbol_strategy_horizon", ("symbol", "strategy", "holding_period_days")),
    ExpectancyScope("strategy_horizon", ("strategy", "holding_period_days")),
    ExpectancyScope("strategy", ("strategy",)),
    ExpectancyScope("policy", ("policy_id",)),
)


@dataclass(frozen=True)
class ExpectancyObservation:
    entry_id: str
    policy_id: str
    symbol: str
    strategy: str
    holding_period_days: int
    decision_date: str
    availability_date: str
    adjusted_return: float

    @classmethod
    def from_outcome(
        cls,
        outcome: LifecycleOutcomeRecord,
        holding_period_days: int,
    ) -> "ExpectancyObservation":
        if outcome.adjusted_return is None or not math.isfinite(float(outcome.adjusted_return)):
            raise ValueError("complete outcome requires finite adjusted return")
        return cls(
            entry_id=outcome.entry_id,
            policy_id=outcome.policy_id,
            symbol=outcome.symbol,
            strategy=outcome.strategy,
            holding_period_days=int(holding_period_days),
            decision_date=outcome.decision_date,
            availability_date=outcome.outcome_availability_date,
            adjusted_return=float(outcome.adjusted_return),
        )

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "policy_id": self.policy_id,
            "symbol": self.symbol,
            "strategy": self.strategy,
            "holding_period_days": self.holding_period_days,
            "decision_date": self.decision_date,
            "availability_date": self.availability_date,
            "adjusted_return": self.adjusted_return,
        }


@dataclass(frozen=True)
class ExpectancyQuery:
    entry_id: str
    policy_id: str
    symbol: str
    strategy: str
    holding_period_days: int
    decision_date: str

    def as_mapping(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "policy_id": self.policy_id,
            "symbol": self.symbol,
            "strategy": self.strategy,
            "holding_period_days": self.holding_period_days,
            "decision_date": self.decision_date,
        }


@dataclass(frozen=True)
class ExpectancyEstimate:
    entry_id: str
    policy_id: str
    decision_date: str
    state: str
    scope_name: str
    scope_key: tuple[str, ...]
    sample_count: int
    raw_mean: Optional[float]
    median_return: Optional[float]
    standard_error: Optional[float]
    parent_mean: Optional[float]
    shrinkage_weight: Optional[float]
    shrunk_mean: Optional[float]
    first_availability_date: Optional[str]
    last_availability_date: Optional[str]
    negative_observation_count: int
    zero_observation_count: int
    positive_observation_count: int
    uncertainty_note: str
    schema_version: str = SCHEMA_VERSION


class PolicyAwareExpectancyEstimator(Protocol):
    def fit(self, observations: Iterable[ExpectancyObservation]) -> None: ...
    def estimate(self, query: ExpectancyQuery) -> ExpectancyEstimate: ...


@dataclass
class _Stats:
    returns: list[float] = field(default_factory=list)
    first_date: Optional[str] = None
    last_date: Optional[str] = None

    def add(self, value: float, availability_date: str) -> None:
        self.returns.append(value)
        if self.first_date is None or availability_date < self.first_date:
            self.first_date = availability_date
        if self.last_date is None or availability_date > self.last_date:
            self.last_date = availability_date

    @property
    def count(self) -> int:
        return len(self.returns)

    @property
    def mean(self) -> Optional[float]:
        return statistics.fmean(self.returns) if self.returns else None

    @property
    def median(self) -> Optional[float]:
        return statistics.median(self.returns) if self.returns else None

    @property
    def standard_error(self) -> Optional[float]:
        if len(self.returns) < 2:
            return None
        return statistics.stdev(self.returns) / math.sqrt(len(self.returns))


class ShrunkPriorOnlyPolicyExpectancy:
    """Reference implementation of the policy-aware interface.

    It keeps all finite returns, including every negative return. Policy IDs are
    part of every scope key, so outcomes from different lifecycle policies can
    never mix. A query sees only observations whose availability date is
    strictly before its decision date.
    """

    def __init__(
        self,
        contracts: Mapping[str, LifecyclePolicyContract],
        scopes: Sequence[ExpectancyScope] = DEFAULT_SCOPE_LADDER,
        minimum_sample_count: int = 20,
        shrinkage_prior_count: float = 40.0,
    ) -> None:
        if minimum_sample_count < 1:
            raise ValueError("minimum_sample_count must be positive")
        if shrinkage_prior_count <= 0:
            raise ValueError("shrinkage_prior_count must be positive")
        self.contracts = dict(contracts)
        self.scopes = tuple(scopes)
        self.minimum_sample_count = int(minimum_sample_count)
        self.shrinkage_prior_count = float(shrinkage_prior_count)
        self._observations: list[ExpectancyObservation] = []

    def fit(self, observations: Iterable[ExpectancyObservation]) -> None:
        seen: set[tuple[str, str]] = set()
        accepted: list[ExpectancyObservation] = []
        for observation in observations:
            contract = self.contracts.get(observation.policy_id)
            if contract is None:
                raise ValueError(f"unknown policy_id: {observation.policy_id}")
            if contract.authorization == LifecycleAuthorization.CONTRACT_ONLY:
                raise ValueError(f"contract-only policy has no outcomes: {observation.policy_id}")
            value = float(observation.adjusted_return)
            if not math.isfinite(value):
                raise ValueError("non-finite expectancy observation")
            key = (observation.entry_id, observation.policy_id)
            if key in seen:
                raise ValueError(f"duplicate entry/policy observation: {key}")
            seen.add(key)
            accepted.append(observation)
        self._observations = sorted(
            accepted,
            key=lambda row: (row.availability_date, row.entry_id, row.policy_id),
        )

    def _prior_rows(self, query: ExpectancyQuery) -> list[ExpectancyObservation]:
        if query.policy_id not in self.contracts:
            return []
        decision = _date(query.decision_date)
        return [
            row
            for row in self._observations
            if row.policy_id == query.policy_id and _date(row.availability_date) < decision
        ]

    @staticmethod
    def _scope_stats(
        rows: Iterable[ExpectancyObservation],
        scope: ExpectancyScope,
        query_map: Mapping[str, Any],
    ) -> _Stats:
        target_key = scope.key_for(query_map)
        stats = _Stats()
        for row in rows:
            mapping = row.as_mapping()
            if scope.key_for(mapping) == target_key:
                stats.add(row.adjusted_return, row.availability_date)
        return stats

    def estimate(self, query: ExpectancyQuery) -> ExpectancyEstimate:
        contract = self.contracts.get(query.policy_id)
        if contract is None:
            return self._empty(query, "unknown_policy", "unknown policy_id")
        if contract.authorization == LifecycleAuthorization.CONTRACT_ONLY:
            return self._empty(query, "policy_not_implemented", "contract exists but lifecycle is not implemented")

        prior_rows = self._prior_rows(query)
        if not prior_rows:
            return self._empty(query, "insufficient_prior_history", "no prior-only observations")

        query_map = query.as_mapping()
        parent_stats: Optional[_Stats] = None
        selected_scope: Optional[ExpectancyScope] = None
        selected_stats: Optional[_Stats] = None

        for index, scope in enumerate(self.scopes):
            stats = self._scope_stats(prior_rows, scope, query_map)
            if stats.count >= self.minimum_sample_count:
                selected_scope = scope
                selected_stats = stats
                if index + 1 < len(self.scopes):
                    parent_stats = self._scope_stats(prior_rows, self.scopes[index + 1], query_map)
                break

        if selected_scope is None or selected_stats is None:
            fallback_scope = self.scopes[-1]
            fallback_stats = self._scope_stats(prior_rows, fallback_scope, query_map)
            if not fallback_stats.count:
                return self._empty(query, "insufficient_prior_history", "no policy-level prior observations")
            selected_scope = fallback_scope
            selected_stats = fallback_stats
            parent_stats = None
            state = "policy_fallback_low_sample"
        else:
            state = "observed_or_shrunk"

        raw_mean = selected_stats.mean
        parent_mean = parent_stats.mean if parent_stats and parent_stats.count else raw_mean
        if raw_mean is None:
            return self._empty(query, "insufficient_prior_history", "selected scope has no observations")
        if parent_mean is None:
            parent_mean = raw_mean
        weight = selected_stats.count / (selected_stats.count + self.shrinkage_prior_count)
        shrunk = weight * raw_mean + (1.0 - weight) * parent_mean

        negatives = sum(value < 0 for value in selected_stats.returns)
        zeros = sum(value == 0 for value in selected_stats.returns)
        positives = sum(value > 0 for value in selected_stats.returns)
        note = (
            "All finite returns retained regardless of sign; estimate uses only "
            "observations available strictly before the scored decision date."
        )
        return ExpectancyEstimate(
            entry_id=query.entry_id,
            policy_id=query.policy_id,
            decision_date=query.decision_date,
            state=state,
            scope_name=selected_scope.scope_name,
            scope_key=selected_scope.key_for(query_map),
            sample_count=selected_stats.count,
            raw_mean=raw_mean,
            median_return=selected_stats.median,
            standard_error=selected_stats.standard_error,
            parent_mean=parent_mean,
            shrinkage_weight=weight,
            shrunk_mean=shrunk,
            first_availability_date=selected_stats.first_date,
            last_availability_date=selected_stats.last_date,
            negative_observation_count=negatives,
            zero_observation_count=zeros,
            positive_observation_count=positives,
            uncertainty_note=note,
        )

    @staticmethod
    def _empty(query: ExpectancyQuery, state: str, note: str) -> ExpectancyEstimate:
        return ExpectancyEstimate(
            entry_id=query.entry_id,
            policy_id=query.policy_id,
            decision_date=query.decision_date,
            state=state,
            scope_name="none",
            scope_key=(),
            sample_count=0,
            raw_mean=None,
            median_return=None,
            standard_error=None,
            parent_mean=None,
            shrinkage_weight=None,
            shrunk_mean=None,
            first_availability_date=None,
            last_availability_date=None,
            negative_observation_count=0,
            zero_observation_count=0,
            positive_observation_count=0,
            uncertainty_note=note,
        )
