from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = "signalforge_historical_probability_expectancy.v1"
FEATURE_VERSION = "historical_probability_expectancy.prior_only.v1"


@dataclass(frozen=True)
class HistoricalExpectancyPolicy:
    minimum_scope_sample_count: int = 20
    shrinkage_prior_count: float = 40.0
    positive_return_threshold: float = 0.0

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.minimum_scope_sample_count < 1:
            errors.append("minimum_scope_sample_count_must_be_positive")
        if not math.isfinite(self.shrinkage_prior_count) or self.shrinkage_prior_count <= 0:
            errors.append("shrinkage_prior_count_must_be_finite_and_positive")
        if not math.isfinite(self.positive_return_threshold):
            errors.append("positive_return_threshold_must_be_finite")
        return errors


@dataclass(frozen=True)
class ScopeSnapshot:
    sample_count: int
    positive_count: int
    return_sum: float
    return_square_sum: float
    latest_availability_date: str | None = None

    def validate(self) -> list[str]:
        errors: list[str] = []
        if self.sample_count < 0:
            errors.append("sample_count_negative")
        if self.positive_count < 0 or self.positive_count > self.sample_count:
            errors.append("positive_count_out_of_range")
        for name, value in (("return_sum", self.return_sum), ("return_square_sum", self.return_square_sum)):
            if not math.isfinite(value):
                errors.append(f"{name}_not_finite")
        return errors


@dataclass(frozen=True)
class ScopeMetrics:
    sample_count: int
    positive_count: int
    positive_probability: float | None
    expected_return: float | None
    return_stddev: float | None
    confidence: float
    latest_availability_date: str | None


@dataclass(frozen=True)
class HistoricalExpectancySelection:
    state: str
    scope_name: str | None
    metrics: ScopeMetrics | None


def _raw_mean(snapshot: ScopeSnapshot | None) -> float | None:
    if snapshot is None or snapshot.sample_count <= 0:
        return None
    return snapshot.return_sum / snapshot.sample_count


def _stddev(snapshot: ScopeSnapshot | None) -> float | None:
    if snapshot is None or snapshot.sample_count < 2:
        return None
    numerator = snapshot.return_square_sum - (snapshot.return_sum * snapshot.return_sum / snapshot.sample_count)
    variance = max(0.0, numerator / (snapshot.sample_count - 1))
    return math.sqrt(variance)


def _metrics(
    snapshot: ScopeSnapshot | None,
    *,
    parent_probability: float | None,
    parent_mean: float | None,
    prior_count: float,
    global_scope: bool = False,
) -> ScopeMetrics | None:
    if snapshot is None or snapshot.sample_count <= 0:
        return None
    errors = snapshot.validate()
    if errors:
        raise ValueError(f"Invalid scope snapshot: {errors}")
    if global_scope:
        probability = (snapshot.positive_count + 0.5) / (snapshot.sample_count + 1.0)
        mean = _raw_mean(snapshot)
    else:
        raw_probability = snapshot.positive_count / snapshot.sample_count
        probability = (
            (snapshot.positive_count + prior_count * parent_probability) / (snapshot.sample_count + prior_count)
            if parent_probability is not None
            else raw_probability
        )
        mean = (
            (snapshot.return_sum + prior_count * parent_mean) / (snapshot.sample_count + prior_count)
            if parent_mean is not None
            else _raw_mean(snapshot)
        )
    return ScopeMetrics(
        sample_count=snapshot.sample_count,
        positive_count=snapshot.positive_count,
        positive_probability=probability,
        expected_return=mean,
        return_stddev=_stddev(snapshot),
        confidence=snapshot.sample_count / (snapshot.sample_count + prior_count),
        latest_availability_date=snapshot.latest_availability_date,
    )


def select_historical_expectancy(
    *,
    exact: ScopeSnapshot | None,
    strategy_horizon: ScopeSnapshot | None,
    strategy: ScopeSnapshot | None,
    global_scope: ScopeSnapshot | None,
    policy: HistoricalExpectancyPolicy | None = None,
) -> HistoricalExpectancySelection:
    policy = policy or HistoricalExpectancyPolicy()
    errors = policy.validate()
    if errors:
        raise ValueError(f"Invalid expectancy policy: {errors}")

    global_metrics = _metrics(
        global_scope,
        parent_probability=None,
        parent_mean=None,
        prior_count=policy.shrinkage_prior_count,
        global_scope=True,
    )
    strategy_metrics = _metrics(
        strategy,
        parent_probability=None if global_metrics is None else global_metrics.positive_probability,
        parent_mean=None if global_metrics is None else global_metrics.expected_return,
        prior_count=policy.shrinkage_prior_count,
    )
    horizon_metrics = _metrics(
        strategy_horizon,
        parent_probability=(
            strategy_metrics.positive_probability if strategy_metrics is not None
            else None if global_metrics is None else global_metrics.positive_probability
        ),
        parent_mean=(
            strategy_metrics.expected_return if strategy_metrics is not None
            else None if global_metrics is None else global_metrics.expected_return
        ),
        prior_count=policy.shrinkage_prior_count,
    )
    exact_metrics = _metrics(
        exact,
        parent_probability=(
            horizon_metrics.positive_probability if horizon_metrics is not None
            else strategy_metrics.positive_probability if strategy_metrics is not None
            else None if global_metrics is None else global_metrics.positive_probability
        ),
        parent_mean=(
            horizon_metrics.expected_return if horizon_metrics is not None
            else strategy_metrics.expected_return if strategy_metrics is not None
            else None if global_metrics is None else global_metrics.expected_return
        ),
        prior_count=policy.shrinkage_prior_count,
    )

    minimum = policy.minimum_scope_sample_count
    if exact_metrics is not None and exact_metrics.sample_count >= minimum:
        return HistoricalExpectancySelection("scored_exact_scope", "symbol_strategy_horizon", exact_metrics)
    if horizon_metrics is not None and horizon_metrics.sample_count >= minimum:
        return HistoricalExpectancySelection("scored_strategy_horizon_fallback", "strategy_horizon", horizon_metrics)
    if strategy_metrics is not None and strategy_metrics.sample_count >= minimum:
        return HistoricalExpectancySelection("scored_strategy_fallback", "strategy", strategy_metrics)
    if global_metrics is not None:
        return HistoricalExpectancySelection("scored_global_fallback", "global", global_metrics)
    return HistoricalExpectancySelection("no_prior_history", None, None)


def expectancy_projection_sql(
    *,
    policy: HistoricalExpectancyPolicy,
    candidate_relation: str = "year_candidates",
    exact_relation: str = "expectancy_exact_cumulative",
    horizon_relation: str = "expectancy_horizon_cumulative",
    strategy_relation: str = "expectancy_strategy_cumulative",
    global_relation: str = "expectancy_global_cumulative",
) -> str:
    errors = policy.validate()
    if errors:
        raise ValueError(f"Invalid expectancy policy: {errors}")
    minimum = int(policy.minimum_scope_sample_count)
    prior = float(policy.shrinkage_prior_count)
    feature_version = FEATURE_VERSION.replace("'", "''")
    return f"""
    WITH joined AS (
      SELECT
        c.structure_id, c.source_strategy_candidate_id, c.symbol,
        CAST(c.decision_date AS DATE) AS decision_date,
        CAST(c.decision_year AS INTEGER) AS decision_year,
        c.strategy, CAST(c.holding_period_days AS INTEGER) AS holding_period_days,
        c.lifecycle_policy_id, c.is_current_control, c.target_exit_date,
        c.earliest_expiration, c.expiration_count, c.selected_leg_count,
        e.sample_count AS e_n, e.positive_count AS e_pos, e.return_sum AS e_sum,
        e.return_square_sum AS e_sq, e.availability_date AS e_date,
        h.sample_count AS h_n, h.positive_count AS h_pos, h.return_sum AS h_sum,
        h.return_square_sum AS h_sq, h.availability_date AS h_date,
        s.sample_count AS s_n, s.positive_count AS s_pos, s.return_sum AS s_sum,
        s.return_square_sum AS s_sq, s.availability_date AS s_date,
        g.sample_count AS g_n, g.positive_count AS g_pos, g.return_sum AS g_sum,
        g.return_square_sum AS g_sq, g.availability_date AS g_date
      FROM {candidate_relation} c
      ASOF LEFT JOIN {exact_relation} e
        ON upper(c.symbol)=e.symbol_key
       AND c.strategy=e.strategy
       AND CAST(c.holding_period_days AS INTEGER)=e.holding_period_days
       AND CAST(c.decision_date AS DATE)>e.availability_date
      ASOF LEFT JOIN {horizon_relation} h
        ON c.strategy=h.strategy
       AND CAST(c.holding_period_days AS INTEGER)=h.holding_period_days
       AND CAST(c.decision_date AS DATE)>h.availability_date
      ASOF LEFT JOIN {strategy_relation} s
        ON c.strategy=s.strategy
       AND CAST(c.decision_date AS DATE)>s.availability_date
      ASOF LEFT JOIN {global_relation} g
        ON CAST(c.decision_date AS DATE)>g.availability_date
    ), base AS (
      SELECT *,
        CASE WHEN g_n>0 THEN (g_pos+0.5)/(g_n+1.0) END AS g_prob,
        CASE WHEN g_n>0 THEN g_sum/g_n END AS g_mean,
        CASE WHEN g_n>1 THEN SQRT(GREATEST(0.0,(g_sq-g_sum*g_sum/g_n)/(g_n-1))) END AS g_std
      FROM joined
    ), strategy_metrics AS (
      SELECT *,
        CASE WHEN s_n>0 THEN (s_pos+{prior}*g_prob)/(s_n+{prior}) END AS s_prob,
        CASE WHEN s_n>0 THEN (s_sum+{prior}*g_mean)/(s_n+{prior}) END AS s_mean,
        CASE WHEN s_n>1 THEN SQRT(GREATEST(0.0,(s_sq-s_sum*s_sum/s_n)/(s_n-1))) END AS s_std
      FROM base
    ), horizon_metrics AS (
      SELECT *,
        CASE WHEN h_n>0 THEN (h_pos+{prior}*COALESCE(s_prob,g_prob))/(h_n+{prior}) END AS h_prob,
        CASE WHEN h_n>0 THEN (h_sum+{prior}*COALESCE(s_mean,g_mean))/(h_n+{prior}) END AS h_mean,
        CASE WHEN h_n>1 THEN SQRT(GREATEST(0.0,(h_sq-h_sum*h_sum/h_n)/(h_n-1))) END AS h_std
      FROM strategy_metrics
    ), exact_metrics AS (
      SELECT *,
        CASE WHEN e_n>0 THEN (e_pos+{prior}*COALESCE(h_prob,s_prob,g_prob))/(e_n+{prior}) END AS e_prob,
        CASE WHEN e_n>0 THEN (e_sum+{prior}*COALESCE(h_mean,s_mean,g_mean))/(e_n+{prior}) END AS e_mean,
        CASE WHEN e_n>1 THEN SQRT(GREATEST(0.0,(e_sq-e_sum*e_sum/e_n)/(e_n-1))) END AS e_std
      FROM horizon_metrics
    )
    SELECT
      structure_id, source_strategy_candidate_id, symbol, decision_date, decision_year,
      strategy, holding_period_days, lifecycle_policy_id, is_current_control,
      target_exit_date, earliest_expiration, expiration_count, selected_leg_count,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN 'scored_exact_scope'
        WHEN COALESCE(h_n,0)>={minimum} THEN 'scored_strategy_horizon_fallback'
        WHEN COALESCE(s_n,0)>={minimum} THEN 'scored_strategy_fallback'
        WHEN COALESCE(g_n,0)>0 THEN 'scored_global_fallback'
        ELSE 'no_prior_history'
      END AS expectancy_state,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN 'symbol_strategy_horizon'
        WHEN COALESCE(h_n,0)>={minimum} THEN 'strategy_horizon'
        WHEN COALESCE(s_n,0)>={minimum} THEN 'strategy'
        WHEN COALESCE(g_n,0)>0 THEN 'global'
        ELSE NULL
      END AS expectancy_scope,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN e_n
        WHEN COALESCE(h_n,0)>={minimum} THEN h_n
        WHEN COALESCE(s_n,0)>={minimum} THEN s_n
        WHEN COALESCE(g_n,0)>0 THEN g_n
        ELSE 0
      END::BIGINT AS historical_sample_count,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN e_pos
        WHEN COALESCE(h_n,0)>={minimum} THEN h_pos
        WHEN COALESCE(s_n,0)>={minimum} THEN s_pos
        WHEN COALESCE(g_n,0)>0 THEN g_pos
        ELSE 0
      END::BIGINT AS historical_positive_count,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN e_prob
        WHEN COALESCE(h_n,0)>={minimum} THEN h_prob
        WHEN COALESCE(s_n,0)>={minimum} THEN s_prob
        WHEN COALESCE(g_n,0)>0 THEN g_prob
        ELSE NULL
      END::DOUBLE AS historical_positive_probability,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN e_mean
        WHEN COALESCE(h_n,0)>={minimum} THEN h_mean
        WHEN COALESCE(s_n,0)>={minimum} THEN s_mean
        WHEN COALESCE(g_n,0)>0 THEN g_mean
        ELSE NULL
      END::DOUBLE AS historical_expected_return,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN e_std
        WHEN COALESCE(h_n,0)>={minimum} THEN h_std
        WHEN COALESCE(s_n,0)>={minimum} THEN s_std
        WHEN COALESCE(g_n,0)>0 THEN g_std
        ELSE NULL
      END::DOUBLE AS historical_return_stddev,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN e_n/(e_n+{prior})
        WHEN COALESCE(h_n,0)>={minimum} THEN h_n/(h_n+{prior})
        WHEN COALESCE(s_n,0)>={minimum} THEN s_n/(s_n+{prior})
        WHEN COALESCE(g_n,0)>0 THEN g_n/(g_n+{prior})
        ELSE 0.0
      END::DOUBLE AS historical_score_confidence,
      CASE
        WHEN COALESCE(e_n,0)>={minimum} THEN e_date
        WHEN COALESCE(h_n,0)>={minimum} THEN h_date
        WHEN COALESCE(s_n,0)>={minimum} THEN s_date
        WHEN COALESCE(g_n,0)>0 THEN g_date
        ELSE NULL
      END AS history_latest_availability_date,
      '{feature_version}' AS expectancy_feature_version,
      TRUE AS ranking_feature_only,
      FALSE AS positive_or_negative_filter_applied
    FROM exact_metrics
    """
