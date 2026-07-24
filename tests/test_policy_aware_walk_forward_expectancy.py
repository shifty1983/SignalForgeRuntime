from __future__ import annotations

from signalforge.engines.strategy_selection.policy_aware_walk_forward_expectancy import (
    StreamingPriorOnlyPolicyExpectancy,
    TrainingObservation,
)

POLICY = "scheduled_close_common_date.planning_25pct_fees.v1"


def row(entry_id, decision, symbol="SPY", strategy="long_call", horizon=5):
    return {
        "quote_outcome_id": entry_id,
        "decision_date": decision,
        "symbol": symbol,
        "strategy": strategy,
        "holding_period_days": horizon,
    }


def obs(entry_id, decision, availability, value, **kwargs):
    base = row(entry_id, decision, **kwargs)
    return TrainingObservation(entry_id, POLICY, availability, decision, value, base)


def score(queries, observations, minimum=2, prior=2.0):
    engine = StreamingPriorOnlyPolicyExpectancy(
        policy_id=POLICY,
        minimum_sample_count=minimum,
        shrinkage_prior_count=prior,
    )
    return engine.score(query_rows=queries, observations=observations, entry_id_getter=lambda x: x["quote_outcome_id"])


def test_negative_and_positive_outcomes_are_both_retained():
    scores, diagnostics = score(
        [row("q", "2024-02-01")],
        [obs("a", "2024-01-01", "2024-01-06", -1.0), obs("b", "2024-01-02", "2024-01-07", 0.5)],
    )
    assert diagnostics["training_negative_count"] == 1
    assert diagnostics["training_positive_count"] == 1
    assert scores[0].raw_mean == -0.25


def test_current_and_future_outcomes_are_not_visible():
    scores, diagnostics = score(
        [row("q", "2024-01-10")],
        [obs("a", "2024-01-01", "2024-01-09", -1.0), obs("b", "2024-01-02", "2024-01-10", 10.0)],
        minimum=1,
    )
    assert scores[0].sample_count == 1
    assert scores[0].raw_mean == -1.0
    assert diagnostics["future_visibility_violation_count"] == 0


def test_low_sample_uses_policy_fallback_not_quarantine():
    scores, _ = score(
        [row("q", "2024-02-01", symbol="QQQ", strategy="iron_condor", horizon=45)],
        [obs("a", "2024-01-01", "2024-01-06", -0.4)],
        minimum=20,
    )
    assert scores[0].state == "policy_fallback_low_sample"
    assert scores[0].sample_count == 1
    assert scores[0].shrunk_mean == -0.4


def test_hierarchical_scope_and_shrinkage():
    observations = [
        obs("a", "2024-01-01", "2024-01-05", 1.0, symbol="SPY"),
        obs("b", "2024-01-02", "2024-01-06", -0.5, symbol="SPY"),
        obs("c", "2024-01-03", "2024-01-07", -1.0, symbol="QQQ"),
    ]
    scores, _ = score([row("q", "2024-02-01", symbol="SPY")], observations, minimum=2, prior=2.0)
    value = scores[0]
    assert value.scope_name == "symbol_strategy_horizon"
    assert value.sample_count == 2
    assert value.raw_mean == 0.25
    assert value.parent_mean == -1.0 / 6.0
    assert value.shrunk_mean < value.raw_mean


def test_duplicate_entry_policy_fails_closed():
    try:
        score(
            [row("q", "2024-02-01")],
            [obs("a", "2024-01-01", "2024-01-06", -1.0), obs("a", "2024-01-01", "2024-01-06", 1.0)],
        )
    except ValueError as exc:
        assert "duplicate entry/policy" in str(exc)
    else:
        raise AssertionError("duplicate observation was accepted")


def test_outcome_available_before_its_own_decision_fails_closed():
    try:
        score([row("q", "2024-02-01")], [obs("a", "2024-01-10", "2024-01-09", -1.0)])
    except ValueError as exc:
        assert "available before" in str(exc)
    else:
        raise AssertionError("invalid chronology was accepted")
