from datetime import date, timedelta
import pytest

from signalforge.runtime.historical_replay.six_family_lifecycle_research_policy_v100 import (
    LifecyclePolicyInputError, evaluate_eod_signal, resolve_family_policy,
)

def _input(family="long_call_butterfly", mark=0.5, expiration="2026-12-18"):
    session="2026-11-30"
    if family.endswith("butterfly"):
        legs=[{"contract_id":"a","side":"long","quantity":1,"right":"call","strike":100,"expiration":expiration},
              {"contract_id":"b","side":"short","quantity":2,"right":"call","strike":105,"expiration":expiration},
              {"contract_id":"c","side":"long","quantity":1,"right":"call","strike":110,"expiration":expiration}]
    else:
        put_strike=100 if family=="long_straddle" else 95
        legs=[{"contract_id":"p","side":"long","quantity":1,"right":"put","strike":put_strike,"expiration":expiration},
              {"contract_id":"c","side":"long","quantity":1,"right":"call","strike":100,"expiration":expiration}]
    quotes=[]
    for leg in legs:
        side="long" if leg["side"]=="long" else "short"
        bid,ask=(0.5,0.6) if side=="long" else (0.2,0.3)
        quotes.append({"contract_identifier":leg["contract_id"],"status":"AVAILABLE","observation_session":session,
          "quote_timestamp":session+"T15:44:00-05:00","bid":bid,"ask":ask,"midpoint":(bid+ask)/2,
          "source_row_sha256":"a"*64,"source_checkpoint_physical_sha256":"b"*64})
    pkg=sum(x["quantity"]*(0.5 if x["side"]=="long" else -0.3) for x in legs)
    return dict(family=family,candidate_key="candidate-1",scenario="INSIDE_25",mark_session=session,
       next_supported_session="2026-12-01",supported_sessions=[session,"2026-12-01","2026-12-02"],opening_debit=0.5,
       quote_side_package_mark=pkg,mark_status="COMPLETE_PACKAGE_MARK",expected_legs=legs,observed_legs=quotes)

def test_aliases_are_explicit_and_experiments_research_only():
    assert resolve_family_policy("bear_call_credit_spread")["existing_rule"]=="call_credit_spread"
    assert resolve_family_policy("bull_put_credit_spread")["existing_rule"]=="put_credit_spread"
    assert resolve_family_policy("long_straddle")["research_only"] is True

@pytest.mark.parametrize("family",["long_call_butterfly","long_put_butterfly","long_straddle","long_strangle"])
def test_experimental_eod_signal_emits_no_execution(family):
    out=evaluate_eod_signal(**_input(family))
    assert out["signal_session"]=="2026-11-30"
    assert out["eligible_order_session_used_to_decide_signal"] is False
    assert out["actual_execution_status"]=="NOT_OBSERVED"
    assert out["verified_dollar_outcome"] is None

def test_post_cutoff_quote_rejected():
    data=_input(); data["observed_legs"][0]["quote_timestamp"]="2026-11-30T15:46:00-05:00"
    with pytest.raises(LifecyclePolicyInputError,match="CUTOFF"):
        evaluate_eod_signal(**data)

def test_asymmetric_butterfly_rejected():
    data=_input(); data["expected_legs"][2]["strike"]=111
    with pytest.raises(LifecyclePolicyInputError,match="GEOMETRY"):
        evaluate_eod_signal(**data)

def test_signal_without_supported_successor_keeps_eligibility_unavailable():
    data=_input(); data["supported_sessions"]=[data["mark_session"]]; data["next_supported_session"]=None
    out=evaluate_eod_signal(**data)
    assert out["hypothetical_close_order_eligible_session"] is None
