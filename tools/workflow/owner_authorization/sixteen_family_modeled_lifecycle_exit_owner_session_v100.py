"""Interactive, two-decision owner session for the bounded lifecycle exit release."""
from __future__ import annotations
import argparse, datetime as dt, hashlib, json, os, re, sys, uuid
from pathlib import Path
from tools.workflow.owner_authorization import owner_authorize_v100 as base

ROOT=Path(__file__).resolve().parents[3]
PKG=Path('artifacts/current_run/575_integrated_daily_opportunity_contract_v100')
MANIFEST=PKG/'owner_session_evidence_manifest_v100.json'
MANIFEST_SHA256='3b2b260cf56b48e4d953aacead1818a5dfda1047d36ff4c1340467a45610bce3'
CHARTER_SHA='c9c061e368e6fbe6141db0cfbfeacff272a57a6cd1ebab4568e1fcb426c9042f'
POLICY_ID='SIXTEEN_FAMILY_MODELED_LIFECYCLE_EXIT_OUTCOME_V1'; POLICY_VERSION='1.0.0'
SOURCE_ID='D1_SIXTEEN_FAMILY_MODELED_LIFECYCLE_EXIT_RESEARCH_V101'; SOURCE_VERSION='1.0.1'
DEST=PKG/'owner_decisions_v100'
REQUIRED_APPROVALS={
 'artifacts/current_run/558_prepare_d1_eod_asof_owner_acceptance_v101/owner_decisions_v101/d1_eod_policy_acceptance_v101.json':'POLICY_ACCEPTANCE',
 'artifacts/current_run/558_prepare_d1_eod_asof_owner_acceptance_v101/owner_decisions_v101/d1_eod_source_qualification_v101.json':'SOURCE_QUALIFICATION',
 'artifacts/current_run/560_prepare_d1_package_limit_owner_acceptance_v100/owner_decisions_v100/d1_package_limit_policy_acceptance_v100.json':'POLICY_ACCEPTANCE',
 'artifacts/current_run/560_prepare_d1_package_limit_owner_acceptance_v100/owner_decisions_v100/d1_package_limit_source_qualification_v100.json':'SOURCE_QUALIFICATION',
 'artifacts/current_run/567_prepare_sixteen_family_lifecycle_research_acceptance_v100/owner_decisions_v100/policy_acceptance_v100.json':'POLICY_ACCEPTANCE',
 'artifacts/current_run/572_repair_sixteen_family_lifecycle_determinism_v104/owner_decisions_v104/source_qualification_v104.json':'SOURCE_QUALIFICATION',
}
LIMITS=['Bounded 395-candidate/1975-entry-scenario historical research only.',
 'Modeled closing classifications are hypothetical and are not broker executions, observed fills, realized P&L, or verified dollar profitability.',
 'No full-universe materialization, expectancy training, ranking, portfolio selection, paper orders, or trading.',
 'The 119832184-structure parent universe and accepted historical artifacts remain unchanged.']

class Blocked(RuntimeError): pass
def sha(path):
 p=Path(path)
 if p.is_symlink() or not p.is_file(): raise Blocked('EVIDENCE_MISSING_OR_LINK:'+str(path))
 return hashlib.sha256(p.read_bytes()).hexdigest()
def readj(path):
 try: x=json.loads(Path(path).read_text(encoding='utf-8-sig'))
 except Exception as e: raise Blocked('EVIDENCE_JSON_INVALID:'+str(path)) from e
 if not isinstance(x,dict): raise Blocked('EVIDENCE_JSON_INVALID:'+str(path))
 return x
def digest(r): return base.digest({**r,'record_sha256':None})

def evidence():
 adopt=base.verify_adoption(ROOT)
 charter=(ROOT/base.CHARTER_PATH).read_text(encoding='utf-8')
 if sha(ROOT/base.CHARTER_PATH)!=CHARTER_SHA or 'SOURCE_QUALIFICATION | POLICY_ACCEPTANCE' not in charter:
  raise Blocked('CHARTER_HASH_OR_DECISION_AUTHORITY_INVALID')
 mpath=ROOT/MANIFEST
 if sha(mpath)!=MANIFEST_SHA256: raise Blocked('OWNER_EVIDENCE_MANIFEST_HASH_MISMATCH')
 m=readj(mpath)
 if m.get('charter_sha256')!=CHARTER_SHA or m.get('parent_universe')!=119832184: raise Blocked('MANIFEST_SCOPE_OR_CHARTER_INVALID')
 actual={}
 for rel,expected in m['files'].items():
  actual[rel]=sha(ROOT/rel)
  if actual[rel]!=expected: raise Blocked('PHYSICAL_EVIDENCE_HASH_MISMATCH:'+rel)
 predecessor=readj(ROOT/'artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/evidence_manifest_v101.json')
 if predecessor.get('decision')!='BOUNDED_RESEARCH_REPLAY_COMPLETE_NOT_OUTCOME_POLICY_ACCEPTED': raise Blocked('PREDECESSOR_RELEASE_STATE_INVALID')
 for rel,entry in predecessor.get('files',{}).items():
  expected=entry.get('sha256')
  if sha(ROOT/rel)!=expected: raise Blocked('PACKAGE_574_EVIDENCE_HASH_MISMATCH:'+rel)
 for rel,dtype in REQUIRED_APPROVALS.items():
  if rel not in actual: raise Blocked('REQUIRED_PREDECESSOR_DECISION_NOT_BOUND:'+rel)
  decision=readj(ROOT/rel)
  if (decision.get('decision')!='APPROVE' or decision.get('decision_type')!=dtype or
      decision.get('owner',{}).get('full_identity')!=adopt.get('owner',{}).get('full_identity')): raise Blocked('REQUIRED_PREDECESSOR_DECISION_NOT_APPROVED_OR_OWNER_MISMATCH:'+rel)
  if decision.get('record_sha256')!=base.digest({**decision,'record_sha256':None}): raise Blocked('PREDECESSOR_DECISION_DIGEST_INVALID:'+rel)
 contract=readj(ROOT/PKG/'modeled_lifecycle_exit_outcome_contract_v100.json')
 if contract.get('contract_id')!=POLICY_ID or contract.get('version')!=POLICY_VERSION: raise Blocked('POLICY_IDENTITY_INVALID')
 report=readj(ROOT/'artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/result_v101.json')
 if report.get('candidate_count')!=395 or report.get('entry_scenario_count')!=1975 or report.get('exit_scenario_count')!=5 or report.get('deterministic_byte_identical_double_replay') is not True: raise Blocked('BOUNDED_REPLAY_EVIDENCE_INVALID')
 validation=readj(ROOT/'artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/independent_validation_v101.json')
 if validation.get('decision')!='SIXTEEN_FAMILY_MODELED_EXIT_INDEPENDENTLY_VALIDATED': raise Blocked('INDEPENDENT_VALIDATION_INVALID')
 return {'adoption':adopt,'manifest':m,'files':actual,'contract':contract,'replay':report,'validation':validation}

def build(kind,choice,identity,rationale,ev,fixture=False):
 if kind not in ('policy','source') or choice not in ('APPROVE','REJECT') or not identity.strip() or not rationale.strip(): raise Blocked('INCOMPLETE_OWNER_DECISION')
 pol=kind=='policy'; dtype='POLICY_ACCEPTANCE' if pol else 'SOURCE_QUALIFICATION'
 evidence_key='policy_evidence' if pol else 'source_evidence'
 rows=[{'path':p.replace('\\','/'),'sha256':ev['files'][p.replace('\\','/')]} for p in ev['manifest'][evidence_key]]
 source_paths=ev['manifest']['source_paths']
 record={'record_type':'SIGNALFORGE_OWNER_GOVERNANCE_DECISION','record_version':'v100',
  'decision_id':f'{POLICY_ID if pol else SOURCE_ID}_{dtype}_{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex}',
  'decision_type':dtype,'decision':choice,
  'owner':{'full_identity':identity,'authority':'ISOLATED TEST ONLY; NO GOVERNANCE AUTHORITY' if fixture else ('SYSTEM_OWNER' if pol else 'SYSTEM_OWNER / PRODUCTION_QUALIFICATION_OWNER')+f' under adopted charter SHA-256 {CHARTER_SHA}'},
  'decided_at_utc':dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z'),
  'scope':{'operation':'ACCEPT_MODELED_LIFECYCLE_EXIT_OUTCOME_CONTRACT' if pol else 'QUALIFY_MODELED_LIFECYCLE_EXIT_REPLAY_SOURCE',
   'release_identity':{'policy_id':POLICY_ID,'version':POLICY_VERSION,'physical_sha256':ev['files'][(PKG/'modeled_lifecycle_exit_outcome_contract_v100.json').as_posix()]} if pol else {'source_id':SOURCE_ID,'version':SOURCE_VERSION,'sources':[{'path':p,'sha256':ev['files'][p]} for p in source_paths]},
   'artifact_paths':[x['path'] for x in rows],'source_sha256':{} if pol else {p:ev['files'][p] for p in source_paths},'evidence':rows,'limits_and_exclusions':LIMITS},
  'validation':{'commands':ev['manifest']['validation_commands'],'interpreter':f'{sys.executable} ({sys.version.split()[0]})','automated_result_sha256':ev['files']['artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/independent_validation_v101.json'],'separate_technical_review_sha256':ev['files']['artifacts/current_run/574_sixteen_family_modeled_lifecycle_exit_v101/research_report_v101.md']},
  'rationale':rationale.strip(),'supersedes_decision_id':None,'record_sha256':None,'fixture_only':fixture}
 record['record_sha256']=digest(record); return record

def validate(r,kind,ev,fixture=False):
 dtype='POLICY_ACCEPTANCE' if kind=='policy' else 'SOURCE_QUALIFICATION'
 prefix=POLICY_ID if kind=='policy' else SOURCE_ID
 if r.get('record_type')!='SIGNALFORGE_OWNER_GOVERNANCE_DECISION' or r.get('decision_type')!=dtype or r.get('decision') not in ('APPROVE','REJECT') or not re.fullmatch(re.escape(prefix+'_'+dtype+'_')+r'[0-9]{8}T[0-9]{6}Z_[0-9a-f]{32}',str(r.get('decision_id',''))): raise Blocked('DECISION_ID_OR_TYPE_INVALID')
 if not r.get('rationale','').strip() or r.get('record_sha256')!=digest(r): raise Blocked('DECISION_INCOMPLETE_OR_DIGEST_INVALID')
 expected=build(kind,r['decision'],r.get('owner',{}).get('full_identity',''),r['rationale'],ev,fixture)
 if r.get('scope')!=expected['scope'] or r.get('validation')!=expected['validation']: raise Blocked('DECISION_EVIDENCE_BINDING_INVALID')
 if r.get('fixture_only') is not fixture: raise Blocked('DECISION_FIXTURE_SCOPE_INVALID')
 if r.get('owner',{}).get('full_identity') != ('ISOLATED TEST OWNER' if fixture else ev['adoption']['owner']['full_identity']): raise Blocked('OWNER_IDENTITY_MISMATCH')
 try: stamp=dt.datetime.fromisoformat(r['decided_at_utc'].replace('Z','+00:00'))
 except Exception as e: raise Blocked('DECISION_TIME_INVALID') from e
 if stamp.tzinfo!=dt.timezone.utc: raise Blocked('DECISION_TIME_INVALID')

def root_for(fixture_root=None):
 if fixture_root is None:return ROOT/DEST,False
 root=Path(fixture_root).resolve(); allowed=(ROOT/PKG/'fixtures').resolve()
 if allowed not in root.parents: raise Blocked('FIXTURE_ROOT_OUTSIDE_PACKAGE')
 marker=readj(root/'owner_fixture_marker_v100.json')
 if marker.get('fixture_only') is not True or marker.get('path')!=root.name: raise Blocked('FIXTURE_MARKER_INVALID')
 return root,True

def publish(path,r,kind,ev,fixture):
 path.parent.mkdir(parents=True,exist_ok=True); pending=path.with_name(path.name+'.pending')
 payload=(json.dumps(r,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii')
 if path.exists():
  old=readj(path);validate(old,kind,ev,fixture)
  if path.read_bytes()!= (json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii'): raise Blocked('EXISTING_DECISION_ENCODING_INVALID')
  return {'status':'EXISTING_IMMUTABLE_DECISION_PRESERVED','path':str(path),'physical_sha256':sha(path)}
 if pending.exists():
  old=readj(pending);validate(old,kind,ev,fixture)
  if pending.read_bytes()!=(json.dumps(old,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii'): raise Blocked('PENDING_DECISION_ENCODING_INVALID')
  base.atomic_move_no_replace_write_through(pending,path)
  return {'status':'INTERRUPTED_DECISION_RECOVERED','path':str(path),'physical_sha256':sha(path)}
 base.write_exclusive_durable(pending,payload);base.atomic_move_no_replace_write_through(pending,path)
 if sha(path)!=hashlib.sha256(payload).hexdigest(): raise Blocked('PUBLISHED_DECISION_HASH_INVALID')
 return {'status':'OWNER_DECISION_RECORDED_FIXTURE_ONLY' if fixture else 'OWNER_DECISION_RECORDED','path':str(path),'physical_sha256':sha(path)}

def record(input_fn=input,fixture_root=None):
 ev=evidence();root,fixture=root_for(fixture_root)
 if not fixture and (not sys.stdin.isatty() or not sys.stdout.isatty()): raise Blocked('OWNER_INTERACTIVE_CONSOLE_REQUIRED')
 print(f'Policy: {POLICY_ID} v{POLICY_VERSION}; SHA-256 {ev["files"][(PKG/"modeled_lifecycle_exit_outcome_contract_v100.json").as_posix()]}.')
 print(f'Source: {SOURCE_ID} v{SOURCE_VERSION}; frozen replay rows {ev["replay"]["exit_rows_canonical_sha256"]}; 395 candidates / 1975 entry scenarios / 5 alternatives.')
 for path in ev['manifest']['source_paths']: print(f'Source SHA-256 {path}: {ev["files"][path]}')
 print('Research only: hypothetical modeled outcomes; no fills, dollar P&L, expectancy, portfolio, or trading authority.')
 out=[]
 for kind,name in [('policy','policy_acceptance_v100.json'),('source','source_qualification_v100.json')]:
  p=root/name
  if p.exists():
   r=readj(p);validate(r,kind,ev,fixture);out.append({'status':'EXISTING_IMMUTABLE_DECISION_PRESERVED','path':str(p),'physical_sha256':sha(p)});continue
  pending=p.with_name(p.name+'.pending')
  if pending.exists():
   r=readj(pending);validate(r,kind,ev,fixture)
   expected_bytes=(json.dumps(r,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii')
   if pending.read_bytes()!=expected_bytes: raise Blocked('PENDING_DECISION_ENCODING_INVALID')
   base.atomic_move_no_replace_write_through(pending,p)
   if sha(p)!=hashlib.sha256(expected_bytes).hexdigest(): raise Blocked('RECOVERED_DECISION_HASH_INVALID')
   out.append({'status':'INTERRUPTED_DECISION_RECOVERED','path':str(p),'physical_sha256':sha(p)});continue
  expected='ISOLATED TEST OWNER' if fixture else ev['adoption']['owner']['full_identity']
  ident=input_fn(f'Enter adopted System Owner identity exactly ({expected}): ').strip()
  if ident!=expected: raise Blocked('OWNER_IDENTITY_ATTESTATION_MISMATCH')
  dtype='POLICY_ACCEPTANCE' if kind=='policy' else 'SOURCE_QUALIFICATION'
  choice=input_fn(f'Type exactly APPROVE {dtype} or REJECT {dtype}: ').strip()
  rationale=input_fn(f'Enter separate rationale for {dtype}: ').strip()
  if choice not in (f'APPROVE {dtype}',f'REJECT {dtype}') or not rationale: raise Blocked('OWNER_CHOICE_OR_RATIONALE_REQUIRED')
  r=build(kind,choice.split()[0],ident,rationale,ev,fixture);validate(r,kind,ev,fixture);out.append(publish(p,r,kind,ev,fixture))
 return {'decisions':out,'fixture_only':fixture,'workflow_pointer_changed':False,'production_authority_granted':False}

def verify(fixture_root=None):
 ev=evidence();root,fixture=root_for(fixture_root);out={}
 for kind,name in [('policy','policy_acceptance_v100.json'),('source','source_qualification_v100.json')]:
  p=root/name
  if not p.is_file(): raise Blocked('DECISION_NOT_RECORDED:'+kind)
  r=readj(p);validate(r,kind,ev,fixture)
  if p.read_bytes()!=(json.dumps(r,sort_keys=True,indent=2,ensure_ascii=True)+'\n').encode('ascii'): raise Blocked('DECISION_ENCODING_INVALID:'+kind)
  out[kind]={'decision':r['decision'],'decision_id':r['decision_id'],'record_sha256':r['record_sha256'],'physical_sha256':sha(p)}
 return out

def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument('action',choices=['record','verify']);p.add_argument('--fixture-root',type=Path);a=p.parse_args(argv)
 try:
  if a.action=='record':
   if a.fixture_root and os.environ.get('SIGNALFORGE_FIXTURE_SCRIPTED_INPUT')!='1': raise Blocked('FIXTURE_SCRIPTED_INPUT_NOT_ENABLED')
   result=record(fixture_root=a.fixture_root)
  else: result=verify(a.fixture_root)
  print(json.dumps(result,sort_keys=True,indent=2));return 0
 except (Blocked,OSError,ValueError) as e: print('LIFECYCLE_EXIT_OWNER_SESSION_BLOCKED:'+str(e),file=sys.stderr);return 2
if __name__=='__main__': raise SystemExit(main())
