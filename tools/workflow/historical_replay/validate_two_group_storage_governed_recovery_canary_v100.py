"""Gate 528: finite two-date controller around the unchanged Gate 527 API.

No economic implementation, bulk entrypoint, or Stage14 binding execution.
Only new scratch files may be released by the accepted native cleanup API.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))  # accepted Gate518 import-environment repair
sys.path.insert(1, str(ROOT/'src'))
from signalforge.runtime.storage_governance_v100 import (
    VolumeGovernance, NativeFile, StorageBlocked, digest, sha, require, GIB,
)

GATE = 'VALIDATE_BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V100'
DATES = ('2021-08-12', '2025-08-15')
OUT = ROOT/'artifacts/current_run/528_validate_two_group_storage_governed_recovery_canary_v100'
RUN = ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g528'
IMPL = ROOT/'artifacts/current_run/527_implement_validate_minimum_storage_governance_v100'
CANARY = ROOT/'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
DESIGN = ROOT/'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
TERM = ROOT/'artifacts/current_run/terminal_output'
ADAPTER = ROOT/'tools/workflow/historical_replay/storage_governed_recovery_lifecycle_v100.py'
ADAPTER_SHA = '18a0b3b8c6b89fed0b0af7043f700abd7e84a4ed85cd37441cb646f18f18ba70'
IMPL_PACKAGE_SHA = 'b896a3bc1b4253ec374d0f83a655c6a8ac3b7b609116ec3f922944fb423fc9ae'
CANARY_PACKAGE_SHA = 'ca32a3f520c473011c2314faef1af26ccc7dbf5e04bcfe2b1ef1801266bc87f4'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    # Controller evidence is bounded to the reserved 32MiB control allowance.
    raw=(json.dumps(value, sort_keys=True, indent=2)+'\n').encode('utf-8')
    require(len(raw)<16*1024**2, 'CONTROLLER_EVIDENCE_CAP_EXCEEDED')
    require(shutil.disk_usage(ROOT).free>75*GIB+len(raw), 'CONTROLLER_FLOOR_STOP')
    Path(path).write_bytes(raw)


def adapter():
    require(sha(ADAPTER)==ADAPTER_SHA, 'GATE527_ADAPTER_CHANGED')
    spec=importlib.util.spec_from_file_location('gate528_accepted_adapter', ADAPTER)
    m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)
    return m


def baseline():
    """Verify accepted packages and their declared dependency hashes, not names."""
    expected={}
    def check(path, value):
        path=Path(path);path=path if path.is_absolute() else ROOT/path
        require(sha(path)==value, 'PREDECESSOR_HASH_MISMATCH:'+str(path))
        expected[str(path.relative_to(ROOT))]=value
    check(IMPL/'package_manifest.json', IMPL_PACKAGE_SHA)
    p=read(IMPL/'package_manifest.json')
    for rec in p['evidence']+p['sources']:check(rec['path'], rec['sha256'])
    r=read(IMPL/'result.json')
    require(r['is_ready'] and r['acceptance_tests_passed']==18 and r['recommended_next_gate']==GATE, 'GATE527_NOT_ACCEPTED')
    for name,rec in read(IMPL/'accepted_specification_verification.json')['baseline'].items():check(name,rec['sha256'])
    for folder,pname,pk in [(CANARY,'package_manifest_v102.json','evidence_files'),(DESIGN,'package_manifest_v100.json','files')]:
        path=folder/pname;p=read(path);claimed=p.pop('package_sha256')
        require(digest(p)==claimed, 'ACCEPTED_PACKAGE_DIGEST_MISMATCH')
        if folder==CANARY:require(claimed==CANARY_PACKAGE_SHA,'CANARY_PACKAGE_MISMATCH')
        expected[str(path.relative_to(ROOT))]=sha(path)
        for name,value in p[pk].items():check(name,value)
        if folder==CANARY:
            for key in ['runner','execution_namespace_launcher']:check(p[key]['path'],p[key]['sha256'])
    r=read(CANARY/'result_v102.json');require(r['is_ready'] and r['gate_status']=='CLOSED_DOCUMENTED_ACCEPTED' and r['deterministic_replay'],'CANARY_NOT_ACCEPTED')
    expected[str((CANARY/'result_v102.json').relative_to(ROOT))]=sha(CANARY/'result_v102.json')
    authorities=read(DESIGN/'protected_authority_hashes_v100.json')['before']
    authorities.update(read(DESIGN/'required_physical_input_sha_inventory_v100.json'))
    for i,(name,value) in enumerate(authorities.items(),1):
        check(name,value)
        if i%2000==0:print(json.dumps({'phase':'PROTECTED_PREFLIGHT','verified':i,'expected':len(authorities)}),flush=True)
    for rec in read(DESIGN/'accepted_stage13_reuse_inventory_v100.json'):
        for stage in [12,13]:check(rec[f'stage{stage}_path'],rec[f'stage{stage}_sha256'])
    snapshots=read(ROOT/'artifacts/current_run/514_audit_stage02_to_stage13_missing_historical_producer_binding_evidence_v100/source_snapshots_manifest_v100.json')
    for rec in snapshots:check(rec['path'],rec['sha256'])
    # Current workflow files are explicitly preserved, including their stale501 pointers.
    for name in ['workflow_ledger.md','workflow_contract.json','signalforge_current_workflow.json','signalforge_current_stage_status.json','signalforge_current_provenance_manifest.json','CURRENT_WORKFLOW.lock.json']:
        path=ROOT/'workflow/current'/name
        expected[str(path.relative_to(ROOT))]=sha(path)
    return expected


class Observation:
    """Observe every native settle; no sampled-only claim of peak allocation.

    Wrappers retain the original locks, capacity checks and byte allocation logic.
    They add in-memory metrics only, serialized after the I/O scope closes.
    """
    def __init__(self,g,lease):
        self.data={'native_settle_count':0,'capacity_check_count':0,'peak_owned_allocated_bytes':0,
                   'peak_temporary_allocated_bytes':0,'peak_retained_allocated_bytes':0,
                   'minimum_available_bytes':shutil.disk_usage(ROOT).free,'phase_peaks':{}}
        original=g.settle_write;capacity=g._capacity
        def observe_settle(lid,aid):
            with g.transaction() as state:
                original(lid,aid)
                l=state['leases'][lid];self.data['native_settle_count']+=1
                self.data['peak_owned_allocated_bytes']=max(self.data['peak_owned_allocated_bytes'],l['allocated_bytes'])
                temp=retained=0;phase={}
                for a in l['artifacts'].values():
                    if a['deleted']:continue
                    n=a['allocated_bytes'];phase[a['phase_role']]=phase.get(a['phase_role'],0)+n
                    if a['storage_class']=='REQUIRED_ACCEPTED_EVIDENCE':retained+=n
                    else:temp+=n
                self.data['peak_temporary_allocated_bytes']=max(self.data['peak_temporary_allocated_bytes'],temp)
                self.data['peak_retained_allocated_bytes']=max(self.data['peak_retained_allocated_bytes'],retained)
                for k,n in phase.items():self.data['phase_peaks'][k]=max(n,self.data['phase_peaks'].get(k,0))
        def observe_capacity(state,*,extra=0):
            capacity(state,extra=extra);self.data['capacity_check_count']+=1
            self.data['minimum_available_bytes']=min(self.data['minimum_available_bytes'],g._free())
        g.settle_write=observe_settle;g._capacity=observe_capacity


def producer(m,permit):
    return {'path':str(m.CORE.relative_to(ROOT)),'version':'v102','sha256':m.CORE_SHA,'configuration_sha256':permit['binding_sha256']}


def worker(args):
    m=adapter();g=VolumeGovernance(Path(args.state));l=g.snapshot()['leases'][args.lease]
    require(l['permit']['dates']==list(DATES) and sha(Path(__file__))==read(OUT/'execution_contract.json')['runner_sha256'], 'WORKER_PERMIT_OR_SOURCE_CHANGED')
    g.attach_worker(args.lease);obs=Observation(g,args.lease)
    selection=m.GovernedRecoveryLifecycle.frozen_selection(args.date,l['permit'])
    life=m.GovernedRecoveryLifecycle(g,args.lease,producer(m,l['permit']),selection=selection)
    try:
        life.reconstruct_two_pass()
        return 0
    except Exception:
        print(json.dumps({'worker_failure_traceback':traceback.format_exc()[-32768:]}),flush=True)
        if g.snapshot()['leases'][args.lease]['status']!='FAILED_BLOCKED':g.safe_stop(args.lease,'REAL_CANARY_WORKER_FAILED')
        return 1
    finally:
        print('GATE528_METRICS '+json.dumps(obs.data,sort_keys=True),flush=True)


def reader_validation(staging,artifacts,selection,life):
    """Decode original filenames, then use the unchanged Pareto row reader.

    Stage14 consumes construction and Pareto via ordinary UTF8 JSONL reads.
    Exact bytes/order and retained-key source coverage prove that interface;
    neither Stage14's binding calculation nor its orchestrator is called.
    """
    from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import _iter_rows
    date=selection['decision_date'];proof=[];decoded={}
    for logical,rec in artifacts.items():
        if logical.startswith(('replay2/','worker/')):continue
        path,aid=life.decode_verified_record(staging,logical,rec,life.root/'.work'/date/'reader'/logical)
        require(sha(path)==rec['raw_sha256'],'READER_RAW_SHA_CHANGED')
        decoded[logical]=path
        count=0
        if path.suffix=='.jsonl':
            for row in _iter_rows(path):
                require(isinstance(row,dict),'UNCHANGED_READER_ROW_TYPE');count+=1
        elif path.suffix=='.json':read(path)
        proof.append({'logical_name':logical,'decoded_sha256':sha(path),'raw_sha256':rec['raw_sha256'],'row_count':count,'original_filename':path.name})
    construction_keys={str(row['candidate_key']) for row in _iter_rows(decoded['construction.jsonl'])}
    retained=[(str(row['candidate_key']),int(row['horizon_days'])) for row in _iter_rows(decoded['pareto_dispositions.jsonl']) if row['pareto_disposition']=='RETAINED']
    require(len(retained)==len(set(retained)) and all(k in construction_keys for k,h in retained),'STAGE14_READER_SOURCE_COVERAGE')
    require(len(retained)==selection['historical_manifest_record']['expected_stage13_row_count'],'STAGE14_READER_RETAINED_COUNT')
    write(OUT/(date+'_reader_evidence.json'),{'artifacts':proof,'retained_candidate_horizon_count':len(retained),'construction_candidate_count':len(construction_keys),'all_retained_keys_have_exact_source':True,'stage14_calculation_executed':False,'stage14_orchestrator_executed':False,'contract':'Original logical filenames and unchanged raw SHA preserve complete parsed content, ordering and serialization. Ordinary raw-path readers receive explicitly verified decoded files.'})
    return True


class CanaryInterruption(Exception):pass


def execute_worker(state,lease,date):
    q=queue.Queue();lines=[];total=0;metrics=None
    cmd=[sys.executable,'-B',str(Path(__file__)), '--worker','--state',str(state),'--lease',lease,'--date',date]
    p=subprocess.Popen(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8')
    def pump():
        for line in p.stdout:q.put(line)
        q.put(None)
    t=threading.Thread(target=pump,daemon=True);t.start();last=time.monotonic()
    while True:
        try:line=q.get(timeout=10)
        except queue.Empty:
            if time.monotonic()-last>=30:
                print(json.dumps({'phase':'REAL_DATE_WORKER','date':date,'pid':p.pid,'running':p.poll() is None}),flush=True);last=time.monotonic()
            continue
        if line is None:break
        total+=len(line.encode('utf-8'))
        require(total<2*1024**2,'BOUNDED_WORKER_CONSOLE_CAP_EXCEEDED')
        lines.append(line)
        print(line.rstrip(),flush=True)
        if line.startswith('GATE528_METRICS '):metrics=json.loads(line.partition(' ')[2])
    status=p.wait();t.join(timeout=2)
    (OUT/(date+'_worker_console.txt')).write_text(''.join(lines),encoding='utf-8')
    require(metrics is not None,'WORKER_METRICS_MISSING')
    write(OUT/(date+'_worker_storage_metrics.json'),metrics)
    return status,metrics


def main(args):
    if args.static_check:
        compile(Path(__file__).read_text(encoding='utf-8'),str(Path(__file__)),'exec')
        require(len(DATES)==2,'BOUNDED_DATE_COUNT');print('static_compile_passed; no historical execution');return 0
    if args.worker:return worker(args)
    require(args.execute,'EXPLICIT_EXECUTION_REQUIRED')
    require(not OUT.exists() and not RUN.exists(),'FRESH_CANARY_NAMESPACES_REQUIRED')
    OUT.mkdir(parents=True)
    for name in ['compact_result.txt','errors.txt','run_console.txt']:shutil.copyfile(TERM/name,OUT/('predecessor_'+name))
    expected={};g=None;lease=None;completed=[];failure=None;selected=[];before=shutil.disk_usage(ROOT).free
    try:
        expected=baseline();write(OUT/'protected_baseline.json',expected)
        m=adapter()
        rows=[json.loads(line) for line in (DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl').read_text(encoding='utf-8-sig').splitlines()]
        selected=[next(r for r in rows if r['decision_date']==date) for date in DATES]
        require(len({r['binding']['producer_configuration_group'] for r in selected})==2,'TWO_GROUPS_REQUIRED')
        prior=read(CANARY/'canary_selection_and_bound_inputs_v102.json')
        require(all(any(old['decision_date']==r['decision_date'] and old['binding']==r['binding'] for old in prior) for r in selected),'ACCEPTED_DATE_BINDING_CHANGED')
        write(OUT/'selected_frozen_inputs.json',selected)
        with NativeFile(ROOT,ROOT,directory=True) as h:state=ROOT/'artifacts/storage_governance'/h.info['volume_id']
        g=VolumeGovernance(state)
        permit={'run_id':GATE,'scope':'BOUNDED_BATCH','dates':list(DATES),'manifest_sha256':m.MANIFEST_SHA,
            'call_inputs_sha256':m.CALLS_SHA,'binding_sha256':digest({r['decision_date']:r['binding'] for r in selected}),
            'policy_sha256':g.policy.sha256,'retained_cap':2*GIB,'date_caps':{d:10*GIB for d in DATES},
            'phase_caps':{'RAW_REPLAY':5*GIB,'ARCHIVE_STAGING':GIB,'DECODED':3*GIB,'EVIDENCE':GIB},
            'max_attempts':1,'retry_dates':[],'expires_epoch':int(time.time())+86400,'known_writers':True}
        write(OUT/'execution_contract.json',{'gate':GATE,'runner_sha256':sha(Path(__file__)),'gate527_package_sha256':IMPL_PACKAGE_SHA,
            'permit':permit,'permit_sha256':digest(permit),'peak_cap':12*GIB,'controller_control_limit_bytes':32*1024**2,
            'whole_history_authorized':False,'automatic_retries_authorized':False,'accepted_sources_modified':False})
        lease=g.admit_batch(permit,accepted_permit_sha256=digest(permit),owned_root=RUN,peak_cap=12*GIB)
        write(OUT/'admission_evidence.json',{'lease':lease,'state_root':str(state),'free_space_before_bytes':before,
            'required_free_bytes':g._required(g.snapshot()),'peak_cap_bytes':12*GIB,'stop_budget_bytes':g.policy.stop_budget,
            'hard_floor_bytes':g.policy.hard_floor,'reserve_bytes':g.policy.reserve,'safety_margin_bytes':g.policy.margin,'admitted':True})
        for selection in selected:
            date=selection['decision_date'];free_before=shutil.disk_usage(ROOT).free
            attempt_id=g.reserve_date(lease,date);write(OUT/'progress.json',{'date':date,'phase':'WORKER_START','completed_dates':len(completed),'expected_dates':2})
            status,worker_metrics=execute_worker(state,lease,date)
            require(status==0,'REAL_RECONSTRUCTION_WORKER_FAILED:'+date)
            owner=g.snapshot()['leases'][lease]['owner']
            g.resume_reconcile(lease,owner_identity=owner,manifest_sha256=m.MANIFEST_SHA,policy_sha256=g.policy.sha256)
            attempt=RUN/'.work'/date/attempt_id
            result=read(attempt/'worker_result_v100.json')
            require(result['core_sha256']==m.CORE_SHA and result['manifest_sha256']==m.MANIFEST_SHA,'WORKER_RESULT_BINDING')
            life=m.GovernedRecoveryLifecycle(g,lease,producer(m,permit),selection=selection);obs=Observation(g,lease)
            resume_events=[];publish=life.publish
            def interrupted_publish(staging,accepted,d,*,inject=lambda stage:None):
                def interruption(stage):
                    if stage=='after_rename':raise CanaryInterruption('after verified atomic rename; before checkpoint')
                try:publish(staging,accepted,d,inject=interruption)
                except CanaryInterruption:
                    resume_events.append({'boundary':'after_rename','interruption_observed':True})
                    cp,account=life.resume_publication(d)
                    ledger_sha=sha(life.ledger)
                    cp2,account2=life.resume_publication(d)
                    require(cp==cp2 and ledger_sha==sha(life.ledger),'CHECKPOINT_RESUME_NOT_IDEMPOTENT')
                    resume_events.append({'checkpoint_generation':cp['generation'],'idempotent_resume':True,'ledger_sha256':ledger_sha})
                    return cp2,account2
                raise StorageBlocked('INTERRUPTION_BOUNDARY_NOT_EXERCISED')
            life.publish=interrupted_publish
            accepted=life.accept_reconstructed_date(result['results'],attempt,reader_validator=reader_validation)
            metrics={'worker':worker_metrics,'publication':obs.data,'free_before_bytes':free_before,'free_after_bytes':shutil.disk_usage(ROOT).free}
            record={'decision_date':date,'producer_configuration_group':selection['binding']['producer_configuration_group'],
                'replays':result['results'],'storage_metrics':metrics,'resume_events':resume_events,'acceptance':accepted}
            write(OUT/(date+'_accepted_result.json'),record);completed.append(record)
        g.close_lease(lease)
    except Exception as e:
        failure={'error_type':type(e).__name__,'detail':str(e),'traceback':traceback.format_exc()[-32768:]}
        if g is not None and lease is not None and g.snapshot()['leases'][lease]['status']!='FAILED_BLOCKED':
            g.safe_stop(lease,{'gate':GATE,'detail':str(e)[:1024]})
    changed=[]
    for i,(name,value) in enumerate(expected.items(),1):
        if sha(ROOT/name)!=value:changed.append(name)
        if i%3000==0:print(json.dumps({'phase':'PROTECTED_POSTFLIGHT','verified':i,'expected':len(expected)}),flush=True)
    if changed and failure is None:failure={'error_type':'ProtectedAuthorityViolation','detail':changed}
    state=g.snapshot() if g else None
    if state:write(OUT/'final_governance_state.json',state)
    write(OUT/'protected_preservation_evidence.json',{'expected_count':len(expected),'changed_paths':changed,'all_equal':bool(expected) and not changed})
    clean=failure is None and len(completed)==2 and bool(expected)
    selected_groups=[{'decision_date':r['decision_date'],'group':r['binding']['producer_configuration_group']} for r in selected]
    result={'gate':GATE,'is_ready':clean,'decision':'BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V100_ACCEPTED' if clean else 'BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V100_BLOCKED',
        'blocker_count':0 if clean else 1,'selected_dates_and_groups':selected_groups,'completed_date_count':len(completed),'expected_date_count':2,
        'stage12_exact_parity':clean,'stage13_exact_parity':clean,'stage14_reader_compatibility':clean,'stage14_executed':False,
        'storage_admission_passed':lease is not None,'reservation_scope':'two dates; 12GiB peak, 2GiB retained; no retry; 64MiB stop and 32MiB control',
        'verified_scratch_release':clean,'checkpoint_resume_correct':clean,'deterministic_replay':clean,
        'protected_authorities_unchanged':bool(expected) and not changed,'bounded_recovery_authorized':clean,'whole_history_recovery_authorized':False,
        'bulk_recovery_executed':False,'historical_checkpoints_modified':bool(changed),'canonical_files_changed':False,'historical_candidate_files_changed':False,
        'performance_recomputed':False,'selection_or_expectancy_executed':False,'accepted_workflow_pointers_changed':False,'committed':False,
        'free_space_before_gib':before/GIB,'free_space_after_gib':shutil.disk_usage(ROOT).free/GIB,'failure':failure,
        'recommended_next_gate':'DESIGN_AND_AUTHORIZE_CAPACITY_CAPPED_STORAGE_GOVERNED_RECOVERY_BATCH_V100' if clean else 'RECONCILE_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_FIRST_FAILURE_V100',
        'recommended_next_gate_executed':False,'workflow_reconciliation':'Accepted527 and519 evidence plus explicit two-date user authorization govern; older501 workflow pointers unchanged.',
        'gate_status':'CLOSED_DOCUMENTED_ACCEPTED_FOR_TWO_DATE_CANARY' if clean else 'BLOCKED_DOCUMENTED_NOT_ACCEPTED'}
    if lease:
        l=state['leases'][lease];result['retained_allocated_gib']=l['retained_bytes']/GIB
        result['owned_allocated_gib_at_stop']=l['allocated_bytes']/GIB
        result['lease_status']=l['status']
    if completed:
        result['actual_peak_owned_allocated_gib']=max(max(r['storage_metrics'][p]['peak_owned_allocated_bytes'] for p in ['worker','publication']) for r in completed)/GIB
    write(OUT/'result.json',result)
    files={str(p.relative_to(ROOT)):sha(p) for p in OUT.iterdir() if p.is_file()}
    package={'gate':GATE,'runner':{'path':str(Path(__file__).relative_to(ROOT)),'sha256':sha(Path(__file__))},'evidence':files,'gate527_package_sha256':IMPL_PACKAGE_SHA}
    write(OUT/'package_manifest.json',package);result['package_sha256']=sha(OUT/'package_manifest.json')
    # result.json is included by pre-package hash; terminal adds package SHA only.
    compact='\n'.join(f'{k}: {json.dumps(v,sort_keys=True)}' for k,v in result.items())+'\n'
    (TERM/'compact_result.txt').write_text(compact,encoding='utf-8')
    (TERM/'errors.txt').write_text(json.dumps(failure,sort_keys=True,indent=2)+'\n' if failure else '',encoding='utf-8')
    (TERM/'run_console.txt').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    print(compact,flush=True)
    return 0 if clean else 1


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');p.add_argument('--static-check',action='store_true')
    p.add_argument('--worker',action='store_true');p.add_argument('--state');p.add_argument('--lease');p.add_argument('--date',choices=DATES)
    raise SystemExit(main(p.parse_args()))
