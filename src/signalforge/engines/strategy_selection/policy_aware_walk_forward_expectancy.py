from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "signalforge_policy_aware_walk_forward_expectancy.v1"


@dataclass(frozen=True)
class ScopeDefinition:
    name: str
    fields: tuple[str, ...]

    def key(self, row: Mapping[str, Any], policy_id: str) -> tuple[str, ...]:
        values = [policy_id]
        for field in self.fields:
            value = row.get(field)
            if field == "symbol":
                values.append(str(value or "").strip().upper())
            elif field == "holding_period_days":
                try:
                    values.append(str(int(value)))
                except (TypeError, ValueError):
                    values.append("0")
            else:
                values.append(str(value or "").strip())
        return tuple(values)


DEFAULT_SCOPE_LADDER: tuple[ScopeDefinition, ...] = (
    ScopeDefinition("symbol_strategy_horizon", ("symbol", "strategy", "holding_period_days")),
    ScopeDefinition("strategy_horizon", ("strategy", "holding_period_days")),
    ScopeDefinition("strategy", ("strategy",)),
    ScopeDefinition("policy", ()),
)


def _date(value: Any) -> date:
    text = str(value or "").strip()[:10]
    return datetime.strptime(text, "%Y-%m-%d").date()


def _finite(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


@dataclass
class RunningMoments:
    count: int = 0
    total: float = 0.0
    total_sq: float = 0.0
    negative_count: int = 0
    zero_count: int = 0
    positive_count: int = 0
    first_availability_date: str = ""
    last_availability_date: str = ""

    def add(self, value: float, availability_date: str) -> None:
        self.count += 1
        self.total += value
        self.total_sq += value * value
        self.negative_count += int(value < 0)
        self.zero_count += int(value == 0)
        self.positive_count += int(value > 0)
        if not self.first_availability_date or availability_date < self.first_availability_date:
            self.first_availability_date = availability_date
        if not self.last_availability_date or availability_date > self.last_availability_date:
            self.last_availability_date = availability_date

    @property
    def mean(self) -> float | None:
        return self.total / self.count if self.count else None

    @property
    def standard_error(self) -> float | None:
        if self.count < 2:
            return None
        variance_numerator = self.total_sq - (self.total * self.total / self.count)
        variance = max(variance_numerator / (self.count - 1), 0.0)
        return math.sqrt(variance / self.count)


@dataclass(frozen=True)
class TrainingObservation:
    entry_id: str
    policy_id: str
    availability_date: str
    decision_date: str
    adjusted_return: float
    row: Mapping[str, Any]


@dataclass(frozen=True)
class ScoredExpectation:
    entry_id: str
    policy_id: str
    decision_date: str
    state: str
    scope_name: str
    scope_key: tuple[str, ...]
    sample_count: int
    raw_mean: float | None
    parent_mean: float | None
    shrinkage_weight: float | None
    shrunk_mean: float | None
    standard_error: float | None
    lower_confidence_bound_95: float | None
    negative_observation_count: int
    zero_observation_count: int
    positive_observation_count: int
    first_availability_date: str
    last_availability_date: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_aware_expectancy_schema_version": SCHEMA_VERSION,
            "expectancy_policy_id": self.policy_id,
            "expectancy_state": self.state,
            "expectancy_scope": self.scope_name,
            "expectancy_scope_key": list(self.scope_key),
            "expectancy_sample_count": self.sample_count,
            "expectancy_raw_mean": self.raw_mean,
            "expectancy_parent_mean": self.parent_mean,
            "expectancy_shrinkage_weight": self.shrinkage_weight,
            "expectancy_score": self.shrunk_mean,
            "expectancy_standard_error": self.standard_error,
            "expectancy_lower_confidence_bound_95": self.lower_confidence_bound_95,
            "expectancy_negative_observation_count": self.negative_observation_count,
            "expectancy_zero_observation_count": self.zero_observation_count,
            "expectancy_positive_observation_count": self.positive_observation_count,
            "expectancy_first_availability_date": self.first_availability_date or None,
            "expectancy_last_availability_date": self.last_availability_date or None,
            "expectancy_performance_admission_gate": "none",
            "expectancy_availability_rule": "outcome_availability_date_strictly_before_decision_date",
        }


class StreamingPriorOnlyPolicyExpectancy:
    """Efficient prior-only hierarchical expectancy scorer.

    Every finite training return is retained regardless of sign. Observations are
    introduced into the running state only when availability_date is strictly
    before the scored decision date. Lifecycle policy is included in every key.
    """

    def __init__(
        self,
        *,
        policy_id: str,
        minimum_sample_count: int = 20,
        shrinkage_prior_count: float = 40.0,
        scopes: Sequence[ScopeDefinition] = DEFAULT_SCOPE_LADDER,
    ) -> None:
        if not policy_id.strip():
            raise ValueError("policy_id is required")
        if minimum_sample_count < 1:
            raise ValueError("minimum_sample_count must be positive")
        if shrinkage_prior_count <= 0:
            raise ValueError("shrinkage_prior_count must be positive")
        self.policy_id = policy_id
        self.minimum_sample_count = int(minimum_sample_count)
        self.shrinkage_prior_count = float(shrinkage_prior_count)
        self.scopes = tuple(scopes)

    def _validate_observations(
        self, observations: Iterable[TrainingObservation]
    ) -> list[TrainingObservation]:
        accepted: list[TrainingObservation] = []
        seen: set[tuple[str, str]] = set()
        for observation in observations:
            if observation.policy_id != self.policy_id:
                raise ValueError(f"policy mismatch: {observation.policy_id}")
            value = _finite(observation.adjusted_return)
            if value is None:
                raise ValueError(f"non-finite return: {observation.entry_id}")
            key = (observation.entry_id, observation.policy_id)
            if key in seen:
                raise ValueError(f"duplicate entry/policy observation: {key}")
            seen.add(key)
            if _date(observation.availability_date) < _date(observation.decision_date):
                raise ValueError(f"outcome available before its decision: {observation.entry_id}")
            accepted.append(observation)
        return sorted(accepted, key=lambda row: (row.availability_date, row.entry_id))

    def score(
        self,
        *,
        query_rows: Sequence[Mapping[str, Any]],
        observations: Iterable[TrainingObservation],
        entry_id_getter,
    ) -> tuple[list[ScoredExpectation], dict[str, Any]]:
        training = self._validate_observations(observations)
        queries = sorted(
            query_rows,
            key=lambda row: (str(row.get("decision_date") or row.get("date") or "")[:10], entry_id_getter(row)),
        )
        stats: dict[tuple[str, tuple[str, ...]], RunningMoments] = defaultdict(RunningMoments)
        pointer = 0
        scores: list[ScoredExpectation] = []
        max_visible_availability = ""
        visible_entry_ids: set[str] = set()
        future_visibility_violation_count = 0
        current_row_visibility_violation_count = 0

        for query in queries:
            decision_text = str(query.get("decision_date") or query.get("date") or "")[:10]
            decision = _date(decision_text)
            while pointer < len(training) and _date(training[pointer].availability_date) < decision:
                observation = training[pointer]
                for scope in self.scopes:
                    stats[(scope.name, scope.key(observation.row, self.policy_id))].add(
                        observation.adjusted_return, observation.availability_date
                    )
                max_visible_availability = max(max_visible_availability, observation.availability_date)
                visible_entry_ids.add(observation.entry_id)
                pointer += 1

            entry_id = entry_id_getter(query)
            if max_visible_availability and _date(max_visible_availability) >= decision:
                future_visibility_violation_count += 1
            # The input contract requires the scored row's own outcome to be unavailable.
            current_row_visibility_violation_count += int(entry_id in visible_entry_ids)

            selected_index: int | None = None
            selected_stats: RunningMoments | None = None
            for index, scope in enumerate(self.scopes):
                candidate = stats.get((scope.name, scope.key(query, self.policy_id)))
                if candidate is not None and candidate.count >= self.minimum_sample_count:
                    selected_index = index
                    selected_stats = candidate
                    break

            state = "observed_or_shrunk"
            if selected_stats is None:
                policy_scope = self.scopes[-1]
                selected_index = len(self.scopes) - 1
                selected_stats = stats.get((policy_scope.name, policy_scope.key(query, self.policy_id)))
                if selected_stats is None or selected_stats.count == 0:
                    scores.append(
                        ScoredExpectation(
                            entry_id=entry_id,
                            policy_id=self.policy_id,
                            decision_date=decision_text,
                            state="insufficient_prior_history",
                            scope_name="none",
                            scope_key=(),
                            sample_count=0,
                            raw_mean=None,
                            parent_mean=None,
                            shrinkage_weight=None,
                            shrunk_mean=None,
                            standard_error=None,
                            lower_confidence_bound_95=None,
                            negative_observation_count=0,
                            zero_observation_count=0,
                            positive_observation_count=0,
                            first_availability_date="",
                            last_availability_date="",
                        )
                    )
                    continue
                state = "policy_fallback_low_sample"

            selected_scope = self.scopes[selected_index]
            raw_mean = selected_stats.mean
            parent_mean = raw_mean
            if selected_index + 1 < len(self.scopes):
                parent_scope = self.scopes[selected_index + 1]
                parent_stats = stats.get((parent_scope.name, parent_scope.key(query, self.policy_id)))
                if parent_stats is not None and parent_stats.count:
                    parent_mean = parent_stats.mean
            assert raw_mean is not None
            if parent_mean is None:
                parent_mean = raw_mean
            weight = selected_stats.count / (selected_stats.count + self.shrinkage_prior_count)
            shrunk = weight * raw_mean + (1.0 - weight) * parent_mean
            standard_error = selected_stats.standard_error
            lower_bound = shrunk - 1.96 * standard_error if standard_error is not None else None
            scores.append(
                ScoredExpectation(
                    entry_id=entry_id,
                    policy_id=self.policy_id,
                    decision_date=decision_text,
                    state=state,
                    scope_name=selected_scope.name,
                    scope_key=selected_scope.key(query, self.policy_id),
                    sample_count=selected_stats.count,
                    raw_mean=raw_mean,
                    parent_mean=parent_mean,
                    shrinkage_weight=weight,
                    shrunk_mean=shrunk,
                    standard_error=standard_error,
                    lower_confidence_bound_95=lower_bound,
                    negative_observation_count=selected_stats.negative_count,
                    zero_observation_count=selected_stats.zero_count,
                    positive_observation_count=selected_stats.positive_count,
                    first_availability_date=selected_stats.first_availability_date,
                    last_availability_date=selected_stats.last_availability_date,
                )
            )

        diagnostics = {
            "query_row_count": len(queries),
            "training_observation_count": len(training),
            "future_visibility_violation_count": future_visibility_violation_count,
            "current_row_visibility_violation_count": current_row_visibility_violation_count,
            "training_negative_count": sum(row.adjusted_return < 0 for row in training),
            "training_zero_count": sum(row.adjusted_return == 0 for row in training),
            "training_positive_count": sum(row.adjusted_return > 0 for row in training),
            "scope_count": len(stats),
            "minimum_sample_count": self.minimum_sample_count,
            "shrinkage_prior_count": self.shrinkage_prior_count,
            "schema_version": SCHEMA_VERSION,
        }
        return scores, diagnostics
