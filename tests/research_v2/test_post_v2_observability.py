from datetime import datetime, timezone

import pytest

from signalforge.research.v2.post_v2_observability import (
    CounterfactualObservation,
    canonical_candidate_identity,
    overlay_candidate_metadata,
    parity_errors,
    validate_candidate_dispositions,
    validate_field_role,
)


def candidate(key="c1"):
    return {
        "decision_event_id": "d1", "construction_request_id": "r1", "candidate_key": key,
        "system_id": "system", "operator_id": "operator", "structure_hash": "s1",
        "horizon_days": 5, "exact_legs": [{"strike": 100}],
        "candidate_eligibility_state": "VALIDATED",
        "entry_debit_credit": 12.5,
    }


def disposition(key="c1"):
    return {"candidate_key": key, "decision_event_id": "d1", "selected": False,
            "disposition": "DOMINATED", "stage": "PARETO", "reason": "test",
            "predecessor_identity": key}


def test_overlay_is_additive_and_economic_parity_holds():
    before = candidate()
    after = overlay_candidate_metadata(before, decision_event_id="d1", construction_request_id="r1", structure_hash_value="s1")
    assert before == candidate()
    assert parity_errors([before], [after], ["entry_debit_credit"]) == []
    assert canonical_candidate_identity(after)["candidate_key"] == "c1"


def test_candidate_disposition_contract_is_one_to_one():
    assert validate_candidate_dispositions([candidate()], [disposition()]) == []
    assert "disposition_without_candidate" in validate_candidate_dispositions([candidate()], [disposition("missing")])


def test_roles_fail_closed_and_counterfactual_has_no_execution():
    assert validate_field_role("OUTCOME_ONLY", timing_class="OUTCOME_ONLY", predictor_eligible=True)
    assert validate_field_role("POST_ENTRY_INPUT", timing_class="PRE_DECISION", predictor_eligible=False)
    with pytest.raises(ValueError):
        CounterfactualObservation("c1", "d1", actual_execution=True)
