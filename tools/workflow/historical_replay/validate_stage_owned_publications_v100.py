"""Three-date historical publication-only proof; never execute stage engines."""
import ast
import json
from pathlib import Path
import shutil
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from signalforge.runtime.storage_governance_v100 import VolumeGovernance,NativeFile,sha,digest,GIB,require
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import DESIGN,MANIFEST_SHA,CALLS_SHA,CORE,CORE_SHA
from tools.workflow.historical_replay.storage_governed_publication_boundaries_v100 import StageOwnedPublicationLifecycle

OUT=ROOT/'artifacts/current_run/531_reconcile_stage02_to_stage13_governed_publication_boundaries_v100'
RUN=ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g531'
ACCEPTED=ROOT/'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
DATES=('2021-08-03','2021-08-12','2025-08-15')


class Interrupted(Exception):pass


def write(name,value):
    (OUT/name).write_text(json.dumps(value,indent=2,sort_keys=True)+'\n',encoding='utf-8')


def statement(path,line,source,target):
    node=next(n for n in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig')))
              if isinstance(n,ast.Expr) and n.lineno==line)
    require(ast.unparse(node)=='temporary_path.replace(output_path)','PUBLICATION_STATEMENT_CHANGED')
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),'exec'),
         {'temporary_path':source,'output_path':target})


def main():
    require(not RUN.exists(),'FRESH_PUBLICATION_NAMESPACE_REQUIRED')
    require(json.loads((OUT/'preflight_authority_verification.json').read_text())['all_equal'],'PREFLIGHT_REQUIRED')
    require(sha(DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl')==CALLS_SHA,'CALLS_CHANGED')
    require(sha(DESIGN/'bulk_recovery_manifest_v100.jsonl')==MANIFEST_SHA,'MANIFEST_CHANGED')
    rows=[json.loads(line) for line in (DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl').read_text(encoding='utf-8-sig').splitlines()]
    selections={r['decision_date']:r for r in rows if r['decision_date'] in DATES}
    require(set(selections)==set(DATES),'EXACT_PUBLICATION_DATES_REQUIRED')
    old=json.loads((OUT/'prior_held_state.json').read_text())['state']
    before=shutil.disk_usage(ROOT).free
    g=VolumeGovernance(ROOT/'artifacts/storage_governance/3638523009')
    require(g.snapshot()['leases']==old['leases'],'HELD_LEASES_CHANGED_BEFORE_VALIDATION')
    p={'run_id':'RECONCILE_STAGE02_TO_STAGE13_GOVERNED_PUBLICATION_BOUNDARIES_V100',
       'scope':'BOUNDED_BATCH','dates':list(DATES),'manifest_sha256':MANIFEST_SHA,'call_inputs_sha256':CALLS_SHA,
       'binding_sha256':digest({d:selections[d]['binding'] for d in DATES}),
       'policy_sha256':g.policy.sha256,'retained_cap':1024**2,'date_caps':{d:GIB//2 for d in DATES},
       'max_attempts':1,'retry_dates':[],'expires_epoch':int(time.time())+3600,'known_writers':True,
       'phase_caps':{'RAW_REPLAY':2*GIB,'EVIDENCE':1024**2,'ARCHIVE_STAGING':1024**2,'DECODED':1024**2}}
    results=[];admissions=[];lease=None;leases=[]
    try:
        for number,date in enumerate(DATES,1):
            # Each publication-only date gets a fresh lease. A stopped lease is
            # never reopened or falsely marked COMPLETE to advance this test.
            p['run_id']='RECONCILE_STAGE02_TO_STAGE13_GOVERNED_PUBLICATION_BOUNDARIES_V100_'+date
            with g.transaction() as state:required=g._required(state)+GIB+g.policy.stop_budget
            lease=g.admit_batch(p,accepted_permit_sha256=digest(p),owned_root=RUN/('d'+str(number)),peak_cap=GIB)
            leases.append(lease)
            admissions.append({'lease':lease,'free_before_bytes':shutil.disk_usage(ROOT).free,
                'required_free_bytes':required,'permit':json.loads(json.dumps(p)),'permit_sha256':digest(p),'peak_cap_bytes':GIB,
                'scope':'Historical publication only; no reconstruction, full-date acceptance or cleanup'})
            write('publication_validation_admission.json',admissions)
            g.reserve_date(lease,date)
            producer={'path':str(CORE.relative_to(ROOT)),'version':'v102','sha256':CORE_SHA,'configuration_sha256':p['binding_sha256']}
            life=StageOwnedPublicationLifecycle(g,lease,producer,selection=selections[date])
            attempt=g.snapshot()['leases'][lease]['dates'][date]['attempt_id']
            date_before=shutil.disk_usage(ROOT).free
            for stage,name in [('Stage05','opportunity.jsonl'),('Stage06','construction.jsonl')]:
                original=ACCEPTED/'replay_1'/date/name
                target_probe=life.root/'.work'/date/attempt/'replay_1'/date/name
                expected,auth,line=life.publication_binding(stage,target_probe)
                require(original.is_file() and sha(original)==expected,'ACCEPTED_HISTORICAL_PAYLOAD_ORACLE_MISMATCH')
                pair=[]
                for replay in (1,2):
                    target=life.root/'.work'/date/attempt/f'replay_{replay}'/date/name
                    source=target.with_suffix('.jsonl.tmp')
                    with life.io_scope():
                        source.parent.mkdir(parents=True,exist_ok=True)
                        with original.open('rb') as incoming,source.open('wb') as output:
                            for block in iter(lambda:incoming.read(4*1024**2),b''):output.write(block)
                    with NativeFile(source,life.root) as h:native=dict(h.info)
                    allocated=g.snapshot()['leases'][lease]['allocated_bytes']
                    interrupted=False
                    if replay==2:
                        def fault(phase):
                            if phase=='after_rename':raise Interrupted(phase)
                        try:life.promote_producer(stage,source,target,inject=fault)
                        except Interrupted:interrupted=True
                        require(interrupted and target.exists() and not source.exists(),'REAL_INTERRUPTED_PROMOTION_UNPROVEN')
                    with life.io_scope():statement(Path(auth['producer_path']),line,source,target)
                    promotion=life.promote_producer(stage,source,target)
                    require(promotion['state']=='COMPLETE' and promotion['allocation_delta_bytes']==0,'PROMOTION_UNVERIFIED')
                    require(g.snapshot()['leases'][lease]['allocated_bytes']==allocated,'PROMOTION_DOUBLE_ACCOUNTED')
                    require(sha(target)==expected and sha(original)==expected,'HISTORICAL_PUBLICATION_HASH_CHANGED')
                    with NativeFile(target,life.root) as h:require(h.info==native,'PROMOTION_NATIVE_IDENTITY_CHANGED')
                    pair.append({'replay':replay,'source_authority':str(original),'target':str(target),
                                 'sha256':expected,'native_identity':native,'promotion':promotion,
                                 'interrupted_rename_resume_verified':interrupted})
                results.append({'decision_date':date,'stage':stage,'producer_path':auth['producer_path'],
                                'producer_sha256':auth['producer_sha256'],'historical_output_path':auth['historical_path'],
                                'exact_historical_raw_hash_parity':True,'deterministic_publication':True,
                                'calculation_reexecuted':False,'row_identity_order_serialization_preserved_by_exact_bytes':True,'replays':pair})
                write('historical_publication_validation.json',results)
                print(json.dumps({'date':date,'stage':stage,'exact_publication_parity':True,'allocated_bytes':g.snapshot()['leases'][lease]['allocated_bytes']}),flush=True)
            g.safe_stop(lease,{'classification':'PUBLICATION_ONLY_VALIDATION_BOUNDARY_REACHED','date':date,
                               'full_historical_date_accepted':False,'scratch_retained':True})
            write(date+'_publication_storage.json',{'free_before_bytes':date_before,'free_after_bytes':shutil.disk_usage(ROOT).free,
                  'cumulative_owned_allocated_bytes':g.snapshot()['leases'][lease]['allocated_bytes'],
                  'full_date_accepted':False,'scratch_released_bytes':0})
        write('publication_validation_summary.json',{'is_ready':True,'validated_dates':list(DATES),
              'historical_stage_output_boundary_count':len(results),'publication_replay_count':2*len(results),
              'historical_parity':True,'deterministic_publication':True,
              'full_reconstruction_executed':False,'whole_history_authorized':False,
              'free_before_bytes':before,'free_after_bytes':shutil.disk_usage(ROOT).free,
              'actual_owned_allocated_bytes':sum(g.snapshot()['leases'][identifier]['allocated_bytes'] for identifier in leases),
              'leases':leases,'lease_statuses':{identifier:g.snapshot()['leases'][identifier]['status'] for identifier in leases}})
    except BaseException as error:
        if lease:g.safe_stop(lease,{'classification':type(error).__name__,'detail':str(error)[:1024]})
        write('publication_validation_failure.json',{'type':type(error).__name__,'detail':str(error)})
        raise
    finally:
        state=g.snapshot()
        for identifier,l in old['leases'].items():require(state['leases'][identifier]==l,'PRIOR_HELD_LEASE_CHANGED')
        write('publication_validation_final_state.json',state)
    return 0


if __name__=='__main__':raise SystemExit(main())
