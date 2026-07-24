from signalforge.engines.execution.historical_exit_timing_policy import (
    TimingCandidate, TimingPolicy, select_timing_candidate,
    timing_policy_accepts_lifecycle,
)


def test_previous_market_session_requires_exact_session():
    policy = TimingPolicy("calendar", "prior", 4, True)
    candidates = [
        TimingCandidate("execution", "execution_feature", "2024-07-05", -3),
        TimingCandidate("upstream", "source_raw", "2024-07-06", -2),
    ]
    chosen = select_timing_candidate(
        candidates, policy=policy, decision_date="2024-07-01",
        target_exit_date="2024-07-08", earliest_expiration="2024-07-19",
        previous_market_session="2024-07-05",
    )
    assert chosen is not None
    assert chosen.quote_date == "2024-07-05"


def test_prior_boundaries_are_fail_closed():
    policy = TimingPolicy("prior3", "prior", 3)
    candidates = [
        TimingCandidate("a", "source_raw", "2024-07-05", -3),
        TimingCandidate("b", "execution_feature", "2024-07-04", -4),
    ]
    chosen = select_timing_candidate(
        candidates, policy=policy, decision_date="2024-07-01",
        target_exit_date="2024-07-08", earliest_expiration="2024-07-19",
    )
    assert chosen is not None and chosen.deviation_days == -3


def test_same_day_as_entry_is_rejected():
    policy = TimingPolicy("prior5", "prior", 5)
    chosen = select_timing_candidate(
        [TimingCandidate("a", "source_raw", "2024-07-01", -5)],
        policy=policy, decision_date="2024-07-01", target_exit_date="2024-07-06",
        earliest_expiration="2024-07-19",
    )
    assert chosen is None


def test_after_expiration_is_rejected():
    policy = TimingPolicy("forward20", "forward", 20)
    chosen = select_timing_candidate(
        [TimingCandidate("a", "source_raw", "2024-07-20", 12)],
        policy=policy, decision_date="2024-07-01", target_exit_date="2024-07-08",
        earliest_expiration="2024-07-19",
    )
    assert chosen is None


def test_execution_layer_wins_equal_distance():
    policy = TimingPolicy("prior5", "prior", 5)
    candidates = [
        TimingCandidate("raw", "source_raw", "2024-07-05", -3),
        TimingCandidate("exec", "execution_feature", "2024-07-05", -3),
    ]
    chosen = select_timing_candidate(
        candidates, policy=policy, decision_date="2024-07-01",
        target_exit_date="2024-07-08", earliest_expiration="2024-07-19",
    )
    assert chosen is not None and chosen.layer_id == "exec"


def test_multi_expiration_is_excluded_from_prior_and_forward_policies():
    prior = TimingPolicy("prior5", "prior", 5)
    forward = TimingPolicy("forward15", "forward", 15)
    assert not timing_policy_accepts_lifecycle(
        category="same_expiration_quote_cessation_review",
        lifecycle_type="multi_expiration",
        policy=prior,
    )
    assert not timing_policy_accepts_lifecycle(
        category="bounded_extension_policy_candidate",
        lifecycle_type="multi_expiration",
        policy=forward,
    )


def test_same_expiration_and_forward_categories_remain_admitted():
    prior = TimingPolicy("prior5", "prior", 5)
    forward = TimingPolicy("forward15", "forward", 15)
    assert timing_policy_accepts_lifecycle(
        category="same_expiration_quote_cessation_review",
        lifecycle_type="same_expiration",
        policy=prior,
    )
    assert timing_policy_accepts_lifecycle(
        category="late_common_quote_policy_review",
        lifecycle_type="same_expiration",
        policy=forward,
    )
    assert not timing_policy_accepts_lifecycle(
        category="execution_price_kind_policy_required",
        lifecycle_type="same_expiration",
        policy=forward,
    )
