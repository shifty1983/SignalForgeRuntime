"""Finite Gate 534 validation: two dates, one accepted reconstruction/date.

No bulk entrypoint. Matched writer benchmarks are not full-pipeline speedups.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT),str(ROOT/'src')]
from signalforge.runtime.storage_governance_v100 import VolumeGovernance, NativeFile, digest, sha, require, GIB
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance, MODE, EXTENT
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import ProductionRecoveryLifecycle, QUALIFICATION_SHA
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base
from tools.workflow.historical_replay import validate_two_group_storage_governed_recovery_canary_v100 as legacy

GATE = 'IMPLEMENT_AND_VALIDATE_STAGE02_TO_STAGE13_PRODUCTION_EXECUTION_MODE_V100'
DATES = ('2021-08-12','2025-08-15')
OUT = ROOT/'artifacts/current_run/534_implement_validate_production_execution_mode_v100'
RUN = ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g534'
PREVIOUS = ROOT/'artifacts/current_run/533_measure_optimize_stage02_to_stage13_recovery_execution_overhead_v100'
TERM = ROOT/'artifacts/current_run/terminal_output'
WRITER = ROOT/'src/signalforge/runtime/storage_governed_extent_writer_v100.py'
LIFECYCLE = ROOT/'tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    raw=(json.dumps(value,sort_keys=True,indent=2)+'\n').encode('utf-8')
    require(len(raw)<16*1024**2 and shutil.disk_usage(ROOT).free>75*GIB+len(raw),'CONTROL_EVIDENCE_CAPACITY')
    Path(path).write_bytes(raw)


class Profile:
    """Nested clocks: exclusive leaves do not sum overlapping child time twice."""
    def __init__(self):
        self.owner=threading.get_ident();self.local=threading.local();self.rows={}

    @contextmanager
    def span(self,label):
        stack=getattr(self.local,'stack',None)
        if stack is None:self.local.stack=stack=[]
        row=[time.perf_counter(),0.0];stack.append(row)
        try:yield
        finally:
            elapsed=time.perf_counter()-row[0];stack.pop()
            if stack:stack[-1][1]+=elapsed
            name=('background/' if threading.get_ident()!=self.owner else '')+label
            out=self.rows.setdefault(name,{'count':0,'inclusive_seconds':0.0,'exclusive_seconds':0.0})
            out['count']+=1;out['inclusive_seconds']+=elapsed;out['exclusive_seconds']+=elapsed-row[1]

    def wrap(self, obj, name, label):
        old=getattr(obj,name)
        def measured(*args,**kwargs):
            with self.span(label):return old(*args,**kwargs)
        setattr(obj,name,measured)

    def governance(self,g):
        old=g.transaction
        @contextmanager
        def transaction():
            with self.span('governance_lock_state_and_native_accounting'):
                with old() as state:yield state
        g.transaction=transaction
        self.wrap(g,'_capacity','capacity_admission')

    def lifecycle(self,life):
        for name,label in [('archive','archive_lifecycle'),('decode_verified_record','reader_materialization'),
                           ('publish','publication_lifecycle'),('resume_publication','checkpoint_resume_lifecycle'),
                           ('cleanup','verified_scratch_release'),('verify_bound_authorities','protected_hash_verification')]:
            self.wrap(life,name,label)
        for name,label in [('archive','compression_and_stream_io'),('sha','content_hash'),
                           ('decoded_digest','lossless_decode_and_raw_hash'),('promote','atomic_bundle_publication'),
                           ('commit_checkpoint','checkpoint_commit')]:
            self.wrap(life.store,name,label)


def producer(permit):
    return {'path':str(base.CORE.relative_to(ROOT)),'version':'v102','sha256':base.CORE_SHA,
            'configuration_sha256':permit['binding_sha256']}


def worker(args):
    contract=read(OUT/'execution_contract.json')
    require(sha(Path(__file__))==contract['runner_sha256'],'RUNNER_CHANGED')
    g=ProductionVolumeGovernance(args.state);l=g.snapshot()['leases'][args.lease]
    require(l['permit']==contract['permit'] and l['active_date']==args.date,'WORKER_PERMIT_CHANGED')
    g.attach_worker(args.lease);profile=Profile();profile.governance(g)
    selection=base.GovernedRecoveryLifecycle.frozen_selection(args.date,l['permit'])
    life=ProductionRecoveryLifecycle(g,args.lease,producer(l['permit']),selection=selection,batch_inventory=l['permit']['batch_inventory'],profiler=profile)
    profile.lifecycle(life);start=time.perf_counter()
    try:
        with profile.span('reconstruction_and_worker_evidence'):
            life.reconstruct_once()
        return 0
    except BaseException:
        print(json.dumps({'worker_failure':traceback.format_exc()[-32768:]}),flush=True)
        if g.snapshot()['leases'][args.lease]['status']!='FAILED_BLOCKED':g.safe_stop(args.lease,'PRODUCTION_VALIDATION_WORKER_FAILED')
        return 1
    finally:
        print('GATE534_METRICS '+json.dumps({'wall_seconds':time.perf_counter()-start,
            'allocation':g.measurements,'profile':profile.rows,'stages':life.timings},sort_keys=True),flush=True)


def child(command,label):
    p=subprocess.Popen(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8')
    q=queue.Queue();lines=[];metrics=None;start=time.perf_counter()
    def pump():
        for line in p.stdout:q.put(line)
        q.put(None)
    t=threading.Thread(target=pump,daemon=True);t.start()
    while True:
        try:line=q.get(timeout=20)
        except queue.Empty:
            print(json.dumps({'phase':label,'running':p.poll() is None,'elapsed_seconds':time.perf_counter()-start}),flush=True)
            continue
        if line is None:break
        lines.append(line);require(sum(len(x) for x in lines)<2*1024**2,'WORKER_CONSOLE_LIMIT')
        print(line.rstrip(),flush=True)
        if line.startswith('GATE534_METRICS '):metrics=json.loads(line.partition(' ')[2])
    status=p.wait();t.join(timeout=2)
    (OUT/(label+'_console.txt')).write_text(''.join(lines),encoding='utf-8')
    return status,metrics,time.perf_counter()-start


def benchmark(args):
    """Same 512 source rows, binary bytes, fresh process, admission and sealing.

    Calculation, compression and downstream publication deliberately excluded;
    this measures the writer mechanism only, never whole-pipeline acceleration.
    """
    mode=args.benchmark_mode;date=args.date
    source=legacy.CANARY/'replay_1'/date/'construction.jsonl'
    qualification=read(legacy.CANARY/'deterministic_replay_checks_v102.json')
    expected=next(r for r in qualification if r['decision_date']==date)['payload_file_sha256_replay1']['construction.jsonl']
    require(sha(source)==expected,'BENCHMARK_AUTHORITY_CHANGED')
    with source.open('rb') as f:rows=[f.readline() for _ in range(512)]
    require(all(rows),'BENCHMARK_ROWS_MISSING')
    root=ROOT/'artifacts/sg534'/('bench_'+mode+'_'+date)
    require(not root.exists(),'FRESH_BENCHMARK_REQUIRED')
    root.mkdir(parents=True)
    g=(ProductionVolumeGovernance if mode=='production' else VolumeGovernance)(root/'volume',fixture_mode=True)
    permit={'run_id':uuid.uuid4().hex,'scope':'BOUNDED_BATCH','dates':[date],
        'manifest_sha256':base.MANIFEST_SHA,'call_inputs_sha256':base.CALLS_SHA,'binding_sha256':'3'*64,
        'policy_sha256':g.policy.sha256,'retained_cap':16*1024**2,'date_caps':{date:32*1024**2},
        'max_attempts':1,'retry_dates':[],'expires_epoch':time.time()+3600,'known_writers':True,
        'execution_mode':MODE,'extent_bytes':EXTENT,'determinism_qualification_sha256':QUALIFICATION_SHA,
        'extent_writer_sha256':sha(WRITER),'production_lifecycle_sha256':sha(LIFECYCLE)}
    start=time.perf_counter()
    lease=g.admit_batch(permit,accepted_permit_sha256=digest(permit),owned_root=root/'run',peak_cap=48*1024**2)
    g.reserve_date(lease,date);path=root/'run'/'rows.jsonl'
    aid=g.declare_artifact(lease,path,storage_class='TEMPORARY_EXECUTION_ARTIFACT',producer=producer(permit),
        owner=permit['run_id'],cap=16*1024**2)
    profile=Profile();profile.governance(g);writing=time.perf_counter()
    with g.governed_open(lease,aid) as w:
        for row in rows:w.write(row)
    result={'mode':mode,'date':date,'row_count':len(rows),'bytes':sum(map(len,rows)),
        'raw_sha256':sha(path),'write_and_seal_seconds':time.perf_counter()-writing,
        'admission_write_and_seal_seconds':time.perf_counter()-start,'profile':profile.rows,
        'allocated_bytes':g.artifact(lease,aid)['allocated_bytes'],'input_sha256':expected,
        'source':'Accepted Gate519 Construction, first 512 raw rows; no calculation executed',
        'capacity_policy':'70GiB floor + 5GiB reserve + accepted margin/stop/control; isolated equal-size fixture state',
        'scope':'WRITER_MECHANISM_ONLY_NOT_END_TO_END'}
    # This diagnostic is retained; no automatic cleanup or bogus complete date.
    g.safe_stop(lease,'BENCHMARK_DIAGNOSTIC_RETAINED_NO_HISTORICAL_PUBLICATION')
    write(OUT/('benchmark_'+mode+'_'+date+'.json'),result)
    print(json.dumps(result),flush=True)
    return 0


def predecessor_baseline():
    require(sha(PREVIOUS/'package_manifest.json')=='3829d998fe79c2563275f25aa6678514d57e128698e0d55d6015ac7f9f81e353',
            'GATE533_PACKAGE_CHANGED')
    package=read(PREVIOUS/'package_manifest.json')
    for name,value in package['evidence'].items():require(sha(ROOT/name)==value,'GATE533_EVIDENCE_CHANGED:'+name)
    result=read(PREVIOUS/'result.json')
    require(result['is_ready'] and result['recommended_next_gate']==GATE,'GATE533_NOT_ACCEPTED')
    provenance=read(PREVIOUS/'provenance_and_workflow_reconciliation.json')
    references={}
    for name,value in provenance['protected_paths'].items():
        p=Path(name);require(sha(p)==value,'ACCEPTED_REFERENCE_CHANGED:'+name)
        references[str(p.relative_to(ROOT))]=value
    for folder,value in provenance['packages'].items():
        p=ROOT/'artifacts/current_run'/folder
        candidates=[p/'package_manifest.json',p/'package_manifest_v100.json',p/'package_manifest_v102.json']
        manifest=next(x for x in candidates if x.exists())
        expected=value['raw_sha256'] if isinstance(value,dict) else value
        require(sha(manifest)==expected,'ACCEPTED_PREDECESSOR_PACKAGE_CHANGED:'+folder)
        references[str(manifest.relative_to(ROOT))]=expected
    return {**legacy.baseline(),**references}


def main(args):
    if args.worker:return worker(args)
    if args.benchmark_mode:return benchmark(args)
    require(args.execute,'EXPLICIT_BOUNDED_VALIDATION_REQUIRED')
    require(not RUN.exists() and not (OUT/'execution_contract.json').exists(),'FRESH_EXECUTION_BOUNDARY_REQUIRED')
    OUT.mkdir(parents=True,exist_ok=True)
    for name in ('compact_result.txt','errors.txt','run_console.txt'):
        shutil.copyfile(TERM/name,OUT/('predecessor_'+name))
    start=time.perf_counter();before=shutil.disk_usage(ROOT).free
    expected={};completed=[];g=None;lease=None;failure=None;benchmarks=[];prior=None
    try:
        expected=predecessor_baseline()
        for test in ('original_governance/acceptance_test_results.json','stage05/regression_results.json',
                     'publication/publication_test_results.json','production_release/production_tests.json'):
            r=read(OUT/'tests'/test);require(r['failures']==0 and r['errors']==0,'TEST_SUITE_FAILED:'+test)
        inventory=OUT/'batch_authority_inventory.json'
        write(inventory,{'execution_mode':MODE,'manifest_sha256':base.MANIFEST_SHA,'protected_hashes':expected,
            'retention_class':'REQUIRED_ACCEPTED_EVIDENCE','producer':GATE,'run_id':GATE,'owner':GATE})
        reference={'path':str(inventory),'sha256':sha(inventory)}
        rows=[json.loads(line) for line in (base.DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl').read_text(encoding='utf-8-sig').splitlines()]
        selected=[next(r for r in rows if r['decision_date']==date) for date in DATES]
        accepted=read(legacy.CANARY/'canary_selection_and_bound_inputs_v102.json')
        require(all(any(old['decision_date']==r['decision_date'] and old['binding']==r['binding'] for old in accepted) for r in selected),
                'PRODUCER_CONFIGURATION_CHANGED')
        require(len({r['binding']['producer_configuration_group'] for r in selected})==2,'TWO_GROUP_COVERAGE_REQUIRED')
        write(OUT/'selected_frozen_inputs.json',selected)
        for date,order in zip(DATES,(('legacy','production'),('production','legacy'))):
            for mode in order:
                status,_,_=child([sys.executable,'-B',str(Path(__file__)),'--benchmark-mode',mode,'--date',date],
                    'benchmark_'+mode+'_'+date)
                require(status==0,'BENCHMARK_FAILED');benchmarks.append(read(OUT/('benchmark_'+mode+'_'+date+'.json')))
            a,b=[read(OUT/('benchmark_'+m+'_'+date+'.json')) for m in ('legacy','production')]
            require((a['raw_sha256'],a['bytes'],a['row_count'])==(b['raw_sha256'],b['bytes'],b['row_count']),'MATCHED_BENCHMARK_DIVERGENCE')
        with NativeFile(ROOT,ROOT,directory=True) as h:state=ROOT/'artifacts/storage_governance'/h.info['volume_id']
        g=ProductionVolumeGovernance(state)
        prior={k:v for k,v in g.snapshot()['leases'].items() if v['status']!='CLOSED'}
        require(all(v['status']=='FAILED_BLOCKED' for v in prior.values()),'OTHER_ACTIVE_RECOVERY_PRESENT')
        write(OUT/'prior_held_leases.json',prior)
        permit={'run_id':GATE,'scope':'BOUNDED_BATCH','dates':list(DATES),'manifest_sha256':base.MANIFEST_SHA,
            'call_inputs_sha256':base.CALLS_SHA,'binding_sha256':digest({r['decision_date']:r['binding'] for r in selected}),
            'policy_sha256':g.policy.sha256,'retained_cap':2*GIB,'date_caps':{d:10*GIB for d in DATES},
            'phase_caps':{'RAW_REPLAY':5*GIB,'ARCHIVE_STAGING':GIB,'DECODED':3*GIB,'EVIDENCE':GIB},
            'max_attempts':1,'retry_dates':[],'expires_epoch':int(time.time())+86400,'known_writers':True,
            'execution_mode':MODE,'extent_bytes':EXTENT,'determinism_qualification_sha256':QUALIFICATION_SHA,
            'extent_writer_sha256':sha(WRITER),'production_lifecycle_sha256':sha(LIFECYCLE),'batch_inventory':reference}
        write(OUT/'execution_contract.json',{'gate':GATE,'runner_sha256':sha(Path(__file__)),'permit':permit,
            'permit_sha256':digest(permit),'peak_cap':12*GIB,'whole_history_authorized':False})
        lease=g.admit_batch(permit,accepted_permit_sha256=digest(permit),owned_root=RUN,peak_cap=12*GIB)
        write(OUT/'admission_evidence.json',{'lease':lease,'state_root':str(state),'required_free_bytes':g._required(g.snapshot()),
            'actual_free_bytes':shutil.disk_usage(ROOT).free,'hard_floor_gib':70,'reserve_gib':5,'concurrent_failed_held_count':len(prior)})
        legacy.OUT=OUT # Reader callback only; neither legacy main nor Stage14 is called.
        for selection in selected:
            date=selection['decision_date'];date_start=time.perf_counter();free_before=shutil.disk_usage(ROOT).free
            attempt_id=g.reserve_date(lease,date)
            status,metrics,process_seconds=child([sys.executable,'-B',str(Path(__file__)),'--worker','--state',str(state),
                '--lease',lease,'--date',date],date+'_worker')
            require(status==0 and metrics is not None,'HISTORICAL_WORKER_FAILED:'+date)
            owner=g.snapshot()['leases'][lease]['owner']
            g.resume_reconcile(lease,owner_identity=owner,manifest_sha256=base.MANIFEST_SHA,policy_sha256=g.policy.sha256)
            attempt=RUN/'.work'/date/attempt_id
            record=read(attempt/'worker_result_production_v100.json')
            require(record['execution_mode']==MODE and record['second_replay_executed'] is False and
                record['core_sha256']==base.CORE_SHA and record['manifest_sha256']==base.MANIFEST_SHA and
                record['batch_inventory']==reference,'WORKER_RESULT_CHANGED')
            life=ProductionRecoveryLifecycle(g,lease,producer(permit),selection=selection,batch_inventory=reference)
            profile=Profile();profile.governance(g);profile.lifecycle(life)
            publication_start=time.perf_counter()
            accepted=life.accept_production_date(record['result'],attempt,reader_validator=legacy.reader_validation)
            summary={'decision_date':date,'producer_configuration_group':selection['binding']['producer_configuration_group'],
                'historical_result':record['result'],'worker_metrics':metrics,'worker_process_seconds':process_seconds,
                'publication_validation_cleanup_seconds':time.perf_counter()-publication_start,
                'total_date_seconds':time.perf_counter()-date_start,'publication_profile':profile.rows,
                'controller_allocation':dict(g.measurements),'acceptance':accepted,
                'free_before_bytes':free_before,'free_after_bytes':shutil.disk_usage(ROOT).free,
                'second_replay_executed':False,'qualification_package_sha256':QUALIFICATION_SHA}
            write(OUT/(date+'_accepted_result.json'),summary);completed.append(summary)
        g.close_lease(lease)
    except BaseException as error:
        failure={'type':type(error).__name__,'detail':str(error),'traceback':traceback.format_exc()[-32768:]}
        if g and lease and g.snapshot()['leases'][lease]['status']!='FAILED_BLOCKED':g.safe_stop(lease,{'gate':GATE,'detail':str(error)[:1024]})
    changed=[]
    for i,(name,value) in enumerate(expected.items(),1):
        if sha(ROOT/name)!=value:changed.append(name)
        if i%3000==0:print(json.dumps({'phase':'PROTECTED_POSTFLIGHT','verified':i,'expected':len(expected)}),flush=True)
    final=g.snapshot() if g else None
    prior_equal=bool(prior) and all(final['leases'][k]==v for k,v in prior.items()) if final else False
    if (changed or final and not prior_equal) and failure is None:failure={'type':'ProtectedAuthorityChanged','detail':changed,'prior_leases_equal':prior_equal}
    clean=failure is None and len(completed)==2 and bool(expected)
    speedups={}
    for date in DATES:
        pair={r['mode']:r for r in benchmarks if r['date']==date}
        if len(pair)==2:speedups[date]=pair['legacy']['write_and_seal_seconds']/pair['production']['write_and_seal_seconds']
    result={'gate':GATE,'is_ready':clean,'decision':'STAGE02_TO_STAGE13_PRODUCTION_EXECUTION_MODE_V100_VALIDATED' if clean else 'STAGE02_TO_STAGE13_PRODUCTION_EXECUTION_MODE_V100_BLOCKED',
        'blocker_count':0 if clean else 1,'completed_dates':[r['decision_date'] for r in completed],
        'selected_dates':list(DATES),'stage12_exact_parity':clean,'stage13_exact_parity':clean,'stage14_reader_compatibility':clean,
        'qualified_determinism_revalidated':clean,'second_replay_executed':False,'checkpoint_resume_tests_passed':clean,
        'verified_scratch_release':clean,'storage_admission_passed':lease is not None,'protected_authorities_unchanged':bool(expected) and not changed,
        'prior_failed_evidence_and_reservations_preserved':prior_equal,'bounded_recovery_ready':clean,
        'whole_history_recovery_authorized':False,'bulk_recovery_executed':False,'stage14_executed':False,
        'performance_recomputed':False,'historical_checkpoint_modified':False,'canonical_files_changed':False,
        'historical_candidate_files_changed':False,'accepted_workflow_pointers_changed':False,'committed':False,
        'matched_writer_speedup_ratios':speedups,'full_pipeline_speedup_measured':False,
        'speedup_scope':'Matched 512-row writer admission/sealing mechanism; full historical baseline incomplete, no end-to-end speedup claimed',
        'total_validation_seconds':time.perf_counter()-start,'free_space_before_gib':before/GIB,
        'free_space_after_gib':shutil.disk_usage(ROOT).free/GIB,'failure':failure,
        'recommended_next_gate':'DESIGN_AND_AUTHORIZE_CAPACITY_CAPPED_PRODUCTION_RECOVERY_BATCH_V100' if clean else 'RECONCILE_PRODUCTION_EXECUTION_MODE_FIRST_FAILURE_V100',
        'recommended_next_gate_executed':False,'workflow_reconciliation':'Older Gate501 pointers preserved; Gate533 accepted contract plus explicit current two-group validation authorization govern.',
        'gate_status':'CLOSED_DOCUMENTED_FOR_BOUNDED_PRODUCTION_MODE' if clean else 'BLOCKED_DOCUMENTED_NOT_ACCEPTED'}
    if final:
        write(OUT/'final_governance_state.json',final)
        if lease:result.update(retained_allocated_gib=final['leases'][lease]['retained_bytes']/GIB,lease_status=final['leases'][lease]['status'])
    write(OUT/'protected_preservation_evidence.json',{'expected_count':len(expected),'changed_paths':changed,'prior_held_leases_unchanged':prior_equal})
    write(OUT/'result.json',result)
    package={'gate':GATE,'sources':{str(p.relative_to(ROOT)):sha(p) for p in (Path(__file__),WRITER,LIFECYCLE,ROOT/'tests/test_production_recovery_execution_v100.py')},
        'evidence':{str(p.relative_to(ROOT)):sha(p) for p in OUT.rglob('*') if p.is_file() and p.name!='package_manifest.json'}}
    write(OUT/'package_manifest.json',package);result['package_sha256']=sha(OUT/'package_manifest.json')
    compact='\n'.join(f'{k}: {json.dumps(v,sort_keys=True)}' for k,v in result.items())+'\n'
    (TERM/'compact_result.txt').write_text(compact,encoding='utf-8')
    (TERM/'errors.txt').write_text(json.dumps(failure,indent=2)+'\n' if failure else '',encoding='utf-8')
    (TERM/'run_console.txt').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(compact,flush=True)
    return 0 if clean else 1


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');p.add_argument('--worker',action='store_true')
    p.add_argument('--state');p.add_argument('--lease');p.add_argument('--date',choices=DATES)
    p.add_argument('--benchmark-mode',choices=('legacy','production'))
    raise SystemExit(main(p.parse_args()))
