from __future__ import annotations

from signalforge.engines.strategy_selection.historical_probability_expectancy import (
    HistoricalExpectancyPolicy,
    ScopeSnapshot,
    expectancy_projection_sql,
    select_historical_expectancy,
)


def snap(n, positive, total, squares, date="2024-01-01"):
    return ScopeSnapshot(n, positive, total, squares, date)


def test_positive_and_negative_history_are_both_used():
    selected = select_historical_expectancy(
        exact=snap(2, 1, -0.5, 1.25),
        strategy_horizon=snap(2, 1, -0.5, 1.25),
        strategy=snap(2, 1, -0.5, 1.25),
        global_scope=snap(2, 1, -0.5, 1.25),
        policy=HistoricalExpectancyPolicy(minimum_scope_sample_count=2, shrinkage_prior_count=2.0),
    )
    assert selected.scope_name == "symbol_strategy_horizon"
    assert selected.metrics is not None
    assert selected.metrics.sample_count == 2
    assert 0.0 < selected.metrics.positive_probability < 1.0
    assert selected.metrics.expected_return < 0.0


def test_low_exact_support_falls_back_without_dropping_candidate():
    selected = select_historical_expectancy(
        exact=snap(3, 3, 1.5, 0.75),
        strategy_horizon=snap(25, 12, 1.0, 4.0),
        strategy=snap(100, 51, 2.0, 10.0),
        global_scope=snap(200, 100, 0.0, 20.0),
        policy=HistoricalExpectancyPolicy(minimum_scope_sample_count=20, shrinkage_prior_count=40.0),
    )
    assert selected.state == "scored_strategy_horizon_fallback"
    assert selected.metrics is not None and selected.metrics.sample_count == 25


def test_no_history_is_explicit_not_filtered():
    selected = select_historical_expectancy(
        exact=None, strategy_horizon=None, strategy=None, global_scope=None
    )
    assert selected.state == "no_prior_history"
    assert selected.scope_name is None
    assert selected.metrics is None


def test_global_probability_uses_bounded_jeffreys_smoothing():
    selected = select_historical_expectancy(
        exact=None, strategy_horizon=None, strategy=None,
        global_scope=snap(1, 1, 0.5, 0.25),
    )
    assert selected.metrics is not None
    assert selected.metrics.positive_probability == 0.75


def test_invalid_policy_fails_closed():
    try:
        select_historical_expectancy(
            exact=None, strategy_horizon=None, strategy=None, global_scope=None,
            policy=HistoricalExpectancyPolicy(minimum_scope_sample_count=0),
        )
    except ValueError as exc:
        assert "minimum_scope_sample_count" in str(exc)
    else:
        raise AssertionError("invalid policy accepted")


def test_projection_sql_enforces_strict_prior_visibility():
    sql = expectancy_projection_sql(policy=HistoricalExpectancyPolicy())
    assert "c.decision_date AS DATE)>e.availability_date" in sql
    assert "c.decision_date AS DATE)>h.availability_date" in sql
    assert "c.decision_date AS DATE)>s.availability_date" in sql
    assert "c.decision_date AS DATE)>g.availability_date" in sql


def test_projection_sql_excludes_realized_outcome_fields():
    sql = expectancy_projection_sql(policy=HistoricalExpectancyPolicy())
    projection = sql.split("FROM exact_metrics", 1)[0].rsplit("SELECT", 1)[-1]
    assert "net_executable_adjusted_return" not in projection
    assert "selected_exit_date" not in projection
    assert "data_state" not in projection
    assert "ranking_feature_only" in projection
    assert "positive_or_negative_filter_applied" in projection
