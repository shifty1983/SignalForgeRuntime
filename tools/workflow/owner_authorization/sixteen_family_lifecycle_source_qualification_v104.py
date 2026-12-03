"""Owner-operated SOURCE_QUALIFICATION for the exact 99/495 replay source."""
from __future__ import annotations
import argparse,datetime as dt,hashlib,json,re,sys,uuid
from pathlib import Path
from tools.workflow.owner_authorization import owner_authorize_v100 as base
from tools.workflow.owner_authorization import sixteen_family_lifecycle_policy_acceptance_v100 as policy
from tools.workflow.owner_authorization import sixteen_family_lifecycle_source_qualification_v103 as prior_source

ROOT=Path(__file__).resolve().parents[3]
PKG=Path('artifacts/current_run/572_repair_sixteen_family_lifecycle_determinism_v104')
MANIFEST=PKG/'source_qualification_evidence_manifest_v104.json'
MANIFEST_SHA256='b2048c507349de50635708b33aee7940bbe70421c88a21c1e9704c5c74b88f7f'
CHARTER_SHA='c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f'
SOURCE_ID='D1_SIXTEEN_FAMILY_LIFECYCLE_REPLAY_V104'; VERSION='1.0.4'
DEST=PKG/'owner_decisions_v104/source_qualification_v104.json'

class Blocked(RuntimeError): pass
def sha(p):
    p=Path(p)
    if p.is_symlink() or not p.is_file(): raise Blocked('EVIDENCE_MISSING_OR_LINK:'+str(p))
    return hashlib.sha256(p.read_bytes()).hexdigest()
def readj(p):
    try: v=json.loads(Path(p).read_text(encoding='utf-8-sig'))
    except Exception as e: raise Blocked('EVIDENCE_JSON_INVALID:'+str(p)) from e
    if not isinstance(v,dict): raise Blocked('EVIDENCE_JSON_INVALID:'+str(p))
    return v
def canon(v): return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')
def recdigest(v): return base.digest({**v,'record_sha256':None})
def evidence(repo=ROOT):
    adopted=base.verify_adoption(repo)
    charter=(repo/base.CHARTER_PATH).read_text(encoding='utf-8')
    if sha(repo/base.CHARTER_PATH)!=CHARTER_SHA or 'SOURCE_QUALIFICATION' not in charter: raise Blocked('CHARTER_AUTHORITY_OR_HASH_INVALID')
    pol=policy.verify(repo)
    if pol.get('decision')!='APPROVE': raise Blocked('SIX_FAMILY_POLICY_APPROVAL_REQUIRED')
    prior=prior_source.verify()
    if prior.get('decision')!='APPROVE': raise Blocked('PRIOR_REPLAY_SOURCE_APPROVAL_NOT_VERIFIED')
    if sha(repo/MANIFEST)!=MANIFEST_SHA256: raise Blocked('SOURCE_RELEASE_MANIFEST_HASH_MISMATCH')
    m=readj(repo/MANIFEST)
    if m.get('source_id')!=SOURCE_ID or m.get('version')!=VERSION or m.get('release_status')!='SOURCE_QUALIFICATION_READY': raise Blocked('SOURCE_RELEASE_IDENTITY_INVALID')
    if m.get('predecessor_source_decision_id')!=prior.get('decision_id'):
        raise Blocked('PREDECESSOR_SOURCE_DECISION_BINDING_INVALID')
    preflight_key=str(m.get('whole_cohort_preflight_path','')).replace('/','\\')
    technical_key=str(m.get('technical_review_path','')).replace('/','\\')
    if m.get('whole_cohort_preflight_sha256')!=m.get('files',{}).get(preflight_key,{}).get('sha256'):
        raise Blocked('WHOLE_COHORT_PREFLIGHT_BINDING_INVALID')
    if m.get('technical_review_sha256')!=m.get('files',{}).get(technical_key,{}).get('sha256'):
        raise Blocked('TECHNICAL_REVIEW_BINDING_INVALID')
    required={
        'tools/workflow/research_v2/replay_sixteen_family_lifecycle_rules_v104.py'.replace('/','\\'),
        'tools/workflow/research_v2/validate_sixteen_family_lifecycle_rules_v104.py'.replace('/','\\'),
        'tools/workflow/research_v2/preflight_sixteen_family_lifecycle_inputs_v104.py'.replace('/','\\'),
        'tests/unit/test_sixteen_family_lifecycle_input_contract_v104.py'.replace('/','\\'),
        'tests/unit/test_sixteen_family_lifecycle_determinism_v104.py'.replace('/','\\'),
        'tests/unit/test_sixteen_family_lifecycle_source_qualification_fixtures_v104.py'.replace('/','\\'),
        preflight_key,technical_key}
    if not required.issubset(m.get('files',{})): raise Blocked('SOURCE_RELEASE_REQUIRED_BINDING_MISSING')
    files={}
    for rel,entry in m.get('files',{}).items():
        got=sha(repo/rel)
        if got!=entry.get('sha256') or (repo/rel).stat().st_size!=entry.get('bytes'): raise Blocked('SOURCE_PHYSICAL_HASH_MISMATCH:'+rel)
        files[rel]=got
    if len(files)<6: raise Blocked('SOURCE_RELEASE_EVIDENCE_INCOMPLETE')
    if m.get('bounded_scope')!={'candidate_count':99,'scenario_count':495,'candidate_session_observation_count':950,'scenario_session_observation_count':4750,'zero_session_candidate_count':4,'families':4}: raise Blocked('SOURCE_BOUNDED_SCOPE_INVALID')
    return {'adoption':adopted,'manifest':m,'manifest_sha256':MANIFEST_SHA256,'files':files,'policy_decision':pol,'prior_source_decision':prior}
def build_record(choice,identity,rationale,ev,fixture=False):
    if choice not in ('APPROVE','REJECT') or not identity.strip() or not rationale.strip(): raise Blocked('INCOMPLETE_OWNER_DECISION')
    rows=[{'path':p,'sha256':h} for p,h in sorted(ev['files'].items())]
    rows.append({'path':MANIFEST.as_posix(),'sha256':ev['manifest_sha256']})
    polpath='artifacts/current_run/567_prepare_sixteen_family_lifecycle_research_acceptance_v100/owner_decisions_v100/policy_acceptance_v100.json'
    rows.append({'path':polpath,'sha256':sha(ROOT/polpath)})
    r={'record_type':'SIGNALFORGE_OWNER_GOVERNANCE_DECISION','record_version':'v100',
      'decision_id':f'{SOURCE_ID}_SOURCE_QUALIFICATION_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex}',
      'decision_type':'SOURCE_QUALIFICATION','decision':choice,
      'owner':{'full_identity':identity,'authority':'ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY' if fixture else f'SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 {CHARTER_SHA}'},
      'decided_at_utc':dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z'),
      'scope':{'operation':'QUALIFY_D1_SIXTEEN_FAMILY_LIFECYCLE_REPLAY_V104',
       'release_identity':{'source_id':SOURCE_ID,'version':VERSION,'manifest_sha256':ev['manifest_sha256'],'bounded_scope':ev['manifest']['bounded_scope']},
       'artifact_paths':[x['path'] for x in rows],'evidence':rows,'source_sha256':ev['files'],
       'limits_and_exclusions':['research-only lifecycle signals','no actual fills or realized outcomes','no full-universe materialization, expectancy, ranking, portfolio selection, orders, or trading','parent universe 119832184 unchanged']},
      'validation':{'technical_review_sha256':ev['manifest']['technical_review_sha256'],'whole_cohort_preflight_sha256':ev['manifest']['whole_cohort_preflight_sha256'],'policy_decision_id':ev['policy_decision']['decision_id'],'policy_decision_record_sha256':ev['policy_decision']['record_sha256'],'prior_source_decision_id':ev['prior_source_decision']['decision_id'],'prior_source_decision_record_sha256':ev['prior_source_decision']['record_sha256']},
      'rationale':rationale.strip(),'supersedes_decision_id':None,'record_sha256':None,'fixture_only':fixture}
    r['record_sha256']=recdigest(r);return r
def validate_record(r,ev,fixture=False):
    if r.get('decision_type')!='SOURCE_QUALIFICATION' or r.get('decision') not in ('APPROVE','REJECT') or not r.get('rationale','').strip(): raise Blocked('DECISION_INCOMPLETE_OR_TYPE_INVALID')
    if r.get('record_sha256')!=recdigest(r): raise Blocked('DECISION_DIGEST_INVALID')
    expected=build_record(r['decision'],r.get('owner',{}).get('full_identity',''),r['rationale'],ev,fixture)
    if r.get('scope')!=expected['scope'] or r.get('validation')!=expected['validation']: raise Blocked('DECISION_SOURCE_BINDING_INVALID')
    expected_identity='ISOLATED TEST OWNER' if fixture else ev['adoption']['owner']['full_identity']
    if r.get('owner',{}).get('full_identity')!=expected_identity: raise Blocked('OWNER_IDENTITY_MISMATCH')
    expected_authority='ISOLATED_TEST_ONLY_NO_GOVERNANCE_AUTHORITY' if fixture else f'SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER under adopted charter SHA-256 {CHARTER_SHA}'
    if r.get('owner',{}).get('authority')!=expected_authority: raise Blocked('OWNER_AUTHORITY_MISMATCH')
    if not re.fullmatch(re.escape(SOURCE_ID+r'_SOURCE_QUALIFICATION_')+r'[0-9]{8}T[0-9]{6}Z_[0-9a-f]{32}',str(r.get('decision_id',''))): raise Blocked('DECISION_ID_INVALID')
    if r.get('fixture_only') is not fixture: raise Blocked('FIXTURE_SCOPE_MISMATCH')
    try: stamp=dt.datetime.fromisoformat(r.get('decided_at_utc','').replace('Z','+00:00'))
    except Exception as e: raise Blocked('DECISION_TIME_INVALID') from e
    if stamp.tzinfo!=dt.timezone.utc: raise Blocked('DECISION_TIME_INVALID')
def _root(fixture_root=None):
    if fixture_root is None:return ROOT/PKG/'owner_decisions_v104',False
    root=Path(fixture_root).resolve(); allowed=(ROOT/PKG/'fixtures').resolve()
    if allowed not in root.parents: raise Blocked('FIXTURE_ROOT_OUTSIDE_PACKAGE')
    mark=readj(root/'source_qualification_fixture_marker_v104.json')
    if mark.get('fixture_only') is not True or mark.get('path')!=root.name: raise Blocked('FIXTURE_MARKER_INVALID')
    return root,True
def _publish(path,record,ev,fixture):
    path.parent.mkdir(parents=True,exist_ok=True);pending=path.with_name(path.name+'.pending')
    if path.exists():
        old=readj(path);validate_record(old,ev,fixture)
        if path.read_bytes()!=json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True).encode('ascii')+b'\n': raise Blocked('EXISTING_RECORD_ENCODING_INVALID')
        return {'status':'EXISTING_IMMUTABLE_DECISION_PRESERVED','path':str(path),'physical_sha256':sha(path)}
    if pending.exists():
        old=readj(pending);validate_record(old,ev,fixture)
        if pending.read_bytes()!=json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True).encode('ascii')+b'\n': raise Blocked('PENDING_RECORD_ENCODING_INVALID')
        base.atomic_move_no_replace_write_through(pending,path);return {'status':'INTERRUPTED_DECISION_RECOVERED','path':str(path),'physical_sha256':sha(path)}
    payload=json.dumps(record,sort_keys=True,indent=2,ensure_ascii=True).encode('ascii')+b'\n'
    base.write_exclusive_durable(pending,payload);base.atomic_move_no_replace_write_through(pending,path)
    if sha(path)!=hashlib.sha256(payload).hexdigest(): raise Blocked('PUBLISHED_DECISION_HASH_INVALID')
    return {'status':'OWNER_DECISION_RECORDED_FIXTURE_ONLY' if fixture else 'OWNER_DECISION_RECORDED','path':str(path),'physical_sha256':sha(path)}
def record(fixture_root=None,input_fn=input):
    ev=evidence(ROOT);root,fixture=_root(fixture_root);path=root/'source_qualification_v104.json'
    if not fixture and not sys.stdin.isatty(): raise Blocked('OWNER_INTERACTIVE_CONSOLE_REQUIRED')
    if path.exists():
        old=readj(path);validate_record(old,ev,fixture);return {'status':'EXISTING_IMMUTABLE_DECISION_PRESERVED','path':str(path),'physical_sha256':sha(path)}
    pending=path.with_name(path.name+'.pending')
    if pending.exists():
        old=readj(pending);validate_record(old,ev,fixture)
        if pending.read_bytes()!=json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True).encode('ascii')+b'\n': raise Blocked('PENDING_RECORD_ENCODING_INVALID')
        base.atomic_move_no_replace_write_through(pending,path);return {'status':'INTERRUPTED_DECISION_RECOVERED','path':str(path),'physical_sha256':sha(path)}
    print(f'Source {SOURCE_ID} v{VERSION}; manifest SHA-256 {ev["manifest_sha256"]}.')
    print('Bound source files: '+str(len(ev['files']))+'; candidate/scenario scope: 99 / 495; 950 candidate-session and 4750 scenario-session observations.')
    print('Technical review SHA-256: '+ev['manifest']['technical_review_sha256'])
    print('Whole-cohort preflight SHA-256: '+ev['manifest']['whole_cohort_preflight_sha256'])
    print('This is source qualification only; no full-universe, expectancy, ranking, selection, orders, or trading authority.')
    ident=input_fn('Enter adopted System Owner identity exactly: ').strip()
    choice=input_fn('Type exactly APPROVE SOURCE_QUALIFICATION or REJECT SOURCE_QUALIFICATION: ').strip()
    rationale=input_fn('Enter this source decision rationale: ').strip()
    expected='ISOLATED TEST OWNER' if fixture else ev['adoption']['owner']['full_identity']
    if ident!=expected or choice not in ('APPROVE SOURCE_QUALIFICATION','REJECT SOURCE_QUALIFICATION') or not rationale: raise Blocked('OWNER_IDENTITY_CHOICE_OR_RATIONALE_INVALID')
    rec=build_record(choice.split()[0],ident,rationale,ev,fixture);validate_record(rec,ev,fixture)
    return _publish(path,rec,ev,fixture)
def verify(fixture_root=None):
    ev=evidence(ROOT);root,fixture=_root(fixture_root);path=root/'source_qualification_v104.json'
    if not path.is_file(): raise Blocked('SOURCE_QUALIFICATION_DECISION_NOT_RECORDED')
    r=readj(path);validate_record(r,ev,fixture)
    if path.read_bytes()!=json.dumps(r,sort_keys=True,indent=2,ensure_ascii=True).encode('ascii')+b'\n': raise Blocked('DECISION_PHYSICAL_ENCODING_INVALID')
    return {'decision':r['decision'],'decision_id':r['decision_id'],'record_sha256':r['record_sha256'],'physical_sha256':sha(path)}
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['record','verify']);p.add_argument('--fixture-root',type=Path);a=p.parse_args()
    try:
        x=record(a.fixture_root) if a.action=='record' else verify(a.fixture_root);print(json.dumps(x,indent=2,sort_keys=True));return 0
    except (Blocked,OSError,ValueError) as e:print('LIFECYCLE_SOURCE_QUALIFICATION_BLOCKED:'+str(e),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
