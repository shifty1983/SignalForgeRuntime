import copy
import uuid
from pathlib import Path
import pytest
from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v103 as source

def _ev():
    return {
      'adoption': {'owner': {'full_identity':'TEST OWNER'}},
      'manifest': {'technical_review_sha256':'a'*64,'whole_cohort_preflight_sha256':'b'*64,
        'bounded_scope':{'candidate_count':99,'scenario_count':495,'candidate_session_observation_count':950,'scenario_session_observation_count':4750,'zero_session_candidate_count':4,'families':4}},
      'manifest_sha256':'c'*64,'files':{'source.py':'d'*64},
      'policy_decision':{'decision':'APPROVE','decision_id':'D1_SIX_FAMILY_POLICY_ACCEPTANCE_TEST','record_sha256':'e'*64},
      'prior_source_decision':{'decision':'APPROVE','decision_id':'PRIOR_SOURCE_TEST','record_sha256':'f'*64},
    }

def test_reject_decision_is_valid_but_not_approval():
    ev=_ev(); rec=source.build_record('REJECT','ISOLATED TEST OWNER','Rejected in isolated fixture.',ev,True)
    source.validate_record(rec,ev,True)
    assert rec['decision']=='REJECT'

def test_tampered_evidence_hash_rejected():
    ev=_ev(); rec=source.build_record('APPROVE','ISOLATED TEST OWNER','Fixture only.',ev,True)
    altered=copy.deepcopy(ev); altered['files']['source.py']='f'*64
    with pytest.raises(source.Blocked,match='BINDING'):
        source.validate_record(rec,altered,True)

def test_incomplete_decision_rejected():
    with pytest.raises(source.Blocked,match='INCOMPLETE'):
        source.build_record('APPROVE','','',_ev(),True)

def test_duplicate_publication_preserves_first_record():
    ev=_ev(); rec=source.build_record('APPROVE','ISOLATED TEST OWNER','Fixture only.',ev,True)
    dest=Path('artifacts/current_run/571_repair_sixteen_family_lifecycle_input_contract_v103/fixtures_v103')/('duplicate_'+uuid.uuid4().hex+'.json')
    try:
        first=source._publish(dest,rec,ev,True); second=source._publish(dest,rec,ev,True)
        assert first['status']=='OWNER_DECISION_RECORDED_FIXTURE_ONLY'
        assert second['status']=='EXISTING_IMMUTABLE_DECISION_PRESERVED'
    finally:
        dest.unlink(missing_ok=True); dest.with_name(dest.name+'.pending').unlink(missing_ok=True)
        if dest.parent.exists(): dest.parent.rmdir()

def test_interrupted_publication_recovers_complete_pending_record():
    ev=_ev(); rec=source.build_record('APPROVE','ISOLATED TEST OWNER','Fixture only.',ev,True)
    dest=Path('artifacts/current_run/571_repair_sixteen_family_lifecycle_input_contract_v103/fixtures_v103')/('interrupted_'+uuid.uuid4().hex+'.json')
    pending=dest.with_name(dest.name+'.pending')
    try:
        dest.parent.mkdir(parents=True,exist_ok=True)
        pending.write_bytes((__import__('json').dumps(rec,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii'))
        got=source._publish(dest,rec,ev,True)
        assert got['status']=='INTERRUPTED_DECISION_RECOVERED'
    finally:
        dest.unlink(missing_ok=True); pending.unlink(missing_ok=True)
        if dest.parent.exists(): dest.parent.rmdir()
