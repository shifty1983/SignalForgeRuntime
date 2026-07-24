from signalforge.engines.execution.historical_exit_lifecycle_audit import LifecycleAuditPolicy, classify_lifecycle_row
P=LifecycleAuditPolicy()

def test_weekend_nearest_prior_is_calendar_candidate():
    r=classify_lifecycle_row({'root_cause':'execution_quotes_end_before_target','strategy':'long_call','lifecycle_type':'same_expiration','target_exit_date':'2026-03-28','execution_nearest_before_days':1},policy=P)
    assert r['lifecycle_audit_category']=='calendar_alignment_prior_trading_day_candidate'

def test_weekday_nearest_prior_is_bounded_policy_candidate():
    r=classify_lifecycle_row({'root_cause':'execution_quotes_end_before_target','strategy':'long_call','lifecycle_type':'same_expiration','target_exit_date':'2026-03-30','execution_nearest_before_days':2},policy=P)
    assert r['lifecycle_audit_category']=='bounded_prior_close_policy_candidate'

def test_calendar_requires_multi_expiration_state_machine():
    r=classify_lifecycle_row({'root_cause':'execution_quotes_end_before_target','strategy':'calendar_spread','lifecycle_type':'multi_expiration','target_exit_date':'2026-03-30','execution_nearest_before_days':2},policy=P)
    assert r['lifecycle_audit_category']=='multi_expiration_state_machine_required'

def test_long_gap_same_expiration_routes_to_settlement_audit():
    r=classify_lifecycle_row({'root_cause':'execution_quotes_end_before_target','strategy':'iron_condor','lifecycle_type':'same_expiration','target_exit_date':'2026-03-30','execution_nearest_before_days':14},policy=P)
    assert r['lifecycle_audit_category']=='same_expiration_quote_cessation_review'
