import json
from pathlib import Path
import pytest
from tools.workflow.research_v2.replay_sixteen_family_lifecycle_rules_v104 import leg_input, supported_entry_reference, entry_reference_disposition, verify_asof_source_legs, P563, P565, FAMILIES
from tools.workflow.research_v2.preflight_sixteen_family_lifecycle_inputs_v104 import market, chronology, source_quote_matches

def frozen_parents():
    keys={x["candidate_key"] for x in (json.loads(y) for y in (P565/"lifecycle_outcomes_v100.jsonl").read_text(encoding="utf-8-sig").splitlines()) if x.get("strategy_family") in FAMILIES and x.get("terminal_disposition")=="UNSUPPORTED_MANAGEMENT_POLICY"}
    seen={}
    for part in sorted((P563/"date_partitions_v100").iterdir()):
        for line in (part/"candidate_evidence.jsonl").read_text(encoding="utf-8-sig").splitlines():
            row=json.loads(line); k=row["candidate_identity"]["candidate_key"]
            if k in keys: seen.setdefault(row["candidate_identity"]["strategy_family"],row)
    return seen

def test_genuine_frozen_family_quantities_and_sides():
    parents=frozen_parents(); assert set(parents)==FAMILIES
    for family,row in parents.items():
        got=[leg_input(x) for x in row["parent_candidate"]["legs"]]
        assert all(x["quantity"]>0 and x["side"] in {"long","short"} for x in got)
        if family.endswith("butterfly"):
            assert [x["quantity"] for x in got]==[1,2,1]
            assert [x["side"] for x in got]==["long","short","long"]
        else:
            assert [x["quantity"] for x in got]==[1,1]
            assert [x["side"] for x in got]==["long","long"]

def test_missing_quantity_fails_closed():
    with pytest.raises(RuntimeError,match="QUANTITY"):
        leg_input({"contract_id":"X","side":"long"})

def test_missing_side_fails_closed():
    with pytest.raises(RuntimeError,match="SIDE"):
        leg_input({"contract_id":"X","quantity":1})

def test_conflicting_quantity_alias_fails_closed():
    with pytest.raises(RuntimeError,match="ALIAS_CONFLICT"):
        leg_input({"contract_id":"X","quantity":2,"quantity_contracts":1,"side":"short"})

def test_action_side_conflict_fails_closed():
    with pytest.raises(RuntimeError,match="ACTION_SIDE_CONFLICT"):
        leg_input({"contract_id":"X","quantity":1,"side":"long","action":"SELL"})

def test_negative_entry_is_not_treated_as_an_opening_debit():
    row={"D_package_cashflow_limit_premium_units":-0.1,"classification_with_inside_spread_assumption":"MODELED_INSIDE_SPREAD_FILL_ASSUMED"}
    assert not supported_entry_reference(row)
    assert entry_reference_disposition(row)=="NONPOSITIVE_OPENING_DEBIT_REFERENCE"

def test_quote_integrity_rejects_future_invalid_and_altered_contract():
    quote={"contract_identifier":"ABC|2024-01-19|call|10.00000000","quote_timestamp":"2024-01-02T15:30:00-05:00","bid":1.0,"ask":1.2,"midpoint":1.1,"source_chain_record":{"contract_id":"ABC|2024-01-19|call|10.00000000","expiration":"2024-01-19","quote_timestamp":"2024-01-02T15:30:00-05:00","decision_date":"2024-01-02","observation_date":"2024-01-02","quote_date":"2024-01-02","bid":1.0,"ask":1.2,"mid_price":1.1}}
    assert chronology(quote,"2024-01-02")
    assert market(quote)
    assert source_quote_matches(quote,quote["contract_identifier"],"2024-01-02","2024-01-19")
    assert not chronology({**quote,"quote_timestamp":"2024-01-03T09:30:00-05:00"},"2024-01-02")
    assert not market({**quote,"ask":0.9})
    assert not source_quote_matches(quote,"OTHER|2024-01-19|call|10.00000000","2024-01-02","2024-01-19")
    assert not source_quote_matches(quote,quote["contract_identifier"],"2024-01-02","2024-02-16")

def test_invalid_price_disposition_preserves_provenance_without_marking():
    q={"status":"INVALID_BID_ASK_OR_MIDPOINT","contract_identifier":"ABC|2024-01-19|call|10.00000000","quote_timestamp":"2024-01-02T15:30:00-05:00","bid":1.2,"ask":1.0,"midpoint":1.1,"source_row_sha256":"a"*64,"source_partition_integrity":{"status":"PHYSICAL_PARTITION_HASH_VERIFIED","sha256":"b"*64},"source_chain_record":{"contract_id":"ABC|2024-01-19|call|10.00000000","decision_date":"2024-01-02","observation_date":"2024-01-02","quote_date":"2024-01-02"}}
    verify_asof_source_legs([q],"2024-01-02",[q["contract_identifier"]],"TEST")
    with pytest.raises(RuntimeError,match="INVALID_STATUS_WITH_VALID_MARKET"):
        verify_asof_source_legs([{**q,"bid":1.0,"ask":1.2,"midpoint":1.1}],"2024-01-02",[q["contract_identifier"]],"TEST")


def test_complete_real_cohort_preflight_has_no_unexplained_mismatches():
    from tools.workflow.research_v2.preflight_sixteen_family_lifecycle_inputs_v104 import validate
    result=validate()
    assert result["decision"]=="INPUT_PREFLIGHT_PASS", result.get("mismatch_counts")
    assert result["counts"]["candidates"]==99
    assert result["counts"]["scenarios"]==495
    assert result["counts"]["candidate_sessions"]==950
    assert result["counts"]["scenario_sessions"]==4750
    assert result["counts"]["selected_zero_session_right_censored_candidates"]==4
