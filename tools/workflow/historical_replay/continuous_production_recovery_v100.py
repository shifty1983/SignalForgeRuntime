"""Finite automatic continuation over the unchanged capacity-capped controller."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sys
import time
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b

OUT=b.OUT/'continuations'


def validate_child(plan,m,path):
    identity=m['plan']['batch_id']
    b.require(re.fullmatch(re.escape(plan['run_id'])+r'_\d{4}',identity) and
        Path(path).absolute()==(b.OUT/'batches'/identity/'batch_manifest.json').absolute() and
        set(m['selected_dates'])<=set(plan['dates']), 'CHILD_BATCH_SCOPE_CHANGED')


def preflight(run_id,max_dates,batch_size,g):
    b.require(re.fullmatch(r'[A-Za-z0-9_-]{1,12}',run_id), 'INVALID_CONTINUATION_ID')
    b.require(type(max_dates) is int and 1<=max_dates<=1254, 'EXPLICIT_FINITE_DATE_LIMIT_REQUIRED')
    b.require(type(batch_size) is int and 1<=batch_size<=b.MAX_DATES, 'INVALID_EXISTING_BATCH_SIZE')
    _,pins=b.verify_predecessor();rows=b.frozen_rows();accepted=b.verified_accepted_dates(rows,g)
    all_pending=sorted({r['decision_date'] for r in rows}-set(accepted))
    first=b.preflight(run_id+'_0001',min(batch_size,max_dates,len(all_pending)),g) if all_pending else None
    pins[Path(__file__).relative_to(b.ROOT).as_posix()]=b.sha(Path(__file__))
    pins[Path(b.__file__).relative_to(b.ROOT).as_posix()]=b.sha(Path(b.__file__))
    plan={'run_id':run_id,'max_dates':max_dates,'batch_size':batch_size,'dates':all_pending[:max_dates],
        'manifest_sha256':b.base.MANIFEST_SHA,'call_inputs_sha256':b.base.CALLS_SHA,
        'policy_sha256':g.policy.sha256,'source_pins':pins,'whole_history_authorized':False}
    return {'plan':plan,'plan_sha256':b.digest(plan),'phase':'PREFLIGHT_READY' if not first or not first['blockers'] else 'PREFLIGHT_BLOCKED',
        'blockers':first['blockers'] if first else [],'completed':{},'active_batch':None,'batches':[],
        'calendar_start':min(r['decision_date'] for r in rows),'calendar_end':max(r['decision_date'] for r in rows),
        'frozen_reconstruction_count':len(rows),'accepted_before_count':len(accepted),'remaining_before_count':len(all_pending),
        'first_preflight_capacity':first['capacity'] if first else {},'elapsed_seconds':0.0}


def advance(state,path,g,*,resume=False,authorize_sustained=False,prepare=None,execute=None,save=None):
    """No engine calls, lease release, failed-permit changes, or new storage policy."""
    prepare=prepare or b.preflight;save=save or b.save_manifest
    execute=execute or (lambda m,p,r:b.BatchController(g,m,p).execute(m['plan_sha256'],resume=r))
    plan=state['plan'];start=time.perf_counter()
    b.require(state['plan_sha256']==b.digest(plan), 'CONTINUATION_PLAN_CHANGED')
    b.require(plan['max_dates']<=2 or authorize_sustained, 'EXPLICIT_SUSTAINED_SCOPE_AUTHORIZATION_REQUIRED')
    b.require(not plan['whole_history_authorized'] and len(plan['dates'])<=plan['max_dates'] and
        plan['dates']==sorted(set(plan['dates'])), 'FINITE_FROZEN_SCOPE_REQUIRED')
    b.require(plan['manifest_sha256']==b.base.MANIFEST_SHA and plan['call_inputs_sha256']==b.base.CALLS_SHA and
        plan['policy_sha256']==g.policy.sha256, 'CONTINUATION_CONTRACT_CHANGED')
    for name,h in plan['source_pins'].items():b.require(b.sha(b.ROOT/name)==h, 'CONTINUATION_SOURCE_CHANGED:'+name)
    b.require(state['phase']!='FAILED_BLOCKED', 'FAILED_CONTINUATION_REQUIRES_DISPOSITION')
    b.require(resume or state['phase']=='PREFLIGHT_READY', 'EXPLICIT_CONTINUATION_RESUME_REQUIRED')
    try:
        if resume:
            for link in sorted({e['batch'] for e in state['completed'].values() if 'batch' in e}):
                prior=b.load_manifest(Path(link))
                validate_child(plan,prior,Path(link))
                b.require(prior['phase']=='COMPLETE', 'PRIOR_BATCH_COMPLETION_CHANGED')
                execute(prior,Path(link),True)  # existing closed-lease hash validation; no reconstruction
        while set(plan['dates'])-set(state['completed']):
            for name,h in plan['source_pins'].items():b.require(b.sha(b.ROOT/name)==h, 'CONTINUATION_SOURCE_CHANGED:'+name)
            if state['active_batch']:
                b.require(resume, 'ACTIVE_BATCH_REQUIRES_RESUME')
                batch_path=Path(state['active_batch']);m=b.load_manifest(batch_path)
            else:
                remaining=set(plan['dates'])-set(state['completed'])
                index=len(state['batches'])+1;batch_id=plan['run_id']+'_'+str(index).zfill(4)
                b.require(index<=1254, 'BATCH_LIMIT_EXCEEDED')
                batch_path=b.OUT/'batches'/batch_id/'batch_manifest.json'
                limit=min(plan['batch_size'],len(remaining));m=prepare(batch_id,limit,g)
                for date,evidence in m['accepted_evidence'].items():
                    if date in remaining:state['completed'][date]={'externally_accepted':True,'evidence':evidence}
                remaining=set(plan['dates'])-set(state['completed'])
                if not remaining:break
                if len(remaining)<limit:m=prepare(batch_id,len(remaining),g)
                b.require(set(m['selected_dates'])<=remaining and m['selected_dates'], 'BATCH_OUTSIDE_AUTHORIZED_SCOPE')
                if batch_path.exists():
                    orphan=b.load_manifest(batch_path)
                    b.require(resume and orphan['lease'] is None and orphan['phase'] in ('PREFLIGHT_READY','PREFLIGHT_BLOCKED') and
                        orphan['plan']['batch_id']==batch_id and orphan['selected_dates']==m['selected_dates'] and
                        orphan['plan']['permit']['controller_sha256']==b.sha(Path(b.__file__)),
                        'UNLINKED_EXISTING_BATCH_REQUIRES_RECONCILIATION')
                    m=orphan
                else:
                    batch_path.parent.mkdir(parents=True,exist_ok=True);b.save_manifest(batch_path,m)
                state['batches'].append(str(batch_path));state['active_batch']=str(batch_path)
                state['phase']='RUNNING';save(path,state)
            if m['phase']=='PREFLIGHT_BLOCKED':
                state['blockers']=m['blockers']
                capacity_only=bool(m['blockers']) and all(x['classification']=='STORAGE_ADMISSION_DENIED' for x in m['blockers'])
                state['phase']='CAPACITY_STOPPED' if capacity_only else 'FAILED_BLOCKED'
                if capacity_only:state['active_batch']=None
                break
            validate_child(plan,m,batch_path)
            b.require(m['phase']!='FAILED_BLOCKED', 'FAILED_BATCH_REQUIRES_SEPARATE_DISPOSITION')
            execute(m,batch_path,resume)
            state['parent_peak_allocated_bytes']=max(state.get('parent_peak_allocated_bytes',0),
                getattr(g,'measurements',{}).get('peak_allocated_bytes',0))
            closed=b.load_manifest(batch_path)
            b.require(closed['phase']=='COMPLETE' and set(closed['completed'])==set(closed['selected_dates']), 'BATCH_ACCEPTANCE_INCOMPLETE')
            lease=g.snapshot()['leases'][closed['lease']]
            b.require(lease['status']=='CLOSED' and all(lease['dates'][d]['state']=='COMPLETE_ACCEPTED' for d in closed['selected_dates']) and
                all(a['deleted'] for a in lease['artifacts'].values() if a['storage_class']==b.RC.TEMPORARY_EXECUTION_ARTIFACT),
                'BATCH_LIFECYCLE_NOT_CLOSED')
            for date,e in closed['completed'].items():
                b.require(date in plan['dates'], 'ACCEPTANCE_OUTSIDE_AUTHORIZED_SCOPE')
                state['completed'][date]={'batch':str(batch_path),'receipt_sha256':e['receipt_sha256'],
                    'retained_bytes':e['actual_retained_bytes'],'wall_seconds':e['wall_seconds'],
                    'worker_peak_allocated_bytes':e['worker'].get('allocation',{}).get('peak_allocated_bytes')}
            state['active_batch']=None;state['blockers']=[];save(path,state)
            resume=False
        if set(plan['dates'])<=set(state['completed']):state['phase']='COMPLETE'
    except BaseException as error:
        state['phase']='FAILED_BLOCKED';state['blockers']=[{'classification':type(error).__name__,'detail':str(error)}]
        raise
    finally:
        state['elapsed_seconds']+=time.perf_counter()-start;save(path,state)
    return state


@contextmanager
def single_operator(path):
    # Same Windows lock primitive as volume governance; only serializes this
    # invocation. Child execution still uses the existing volume admission lock.
    import msvcrt
    with path.with_suffix('.lock').open('a+b') as lock:
        if lock.tell()==0:lock.write(b'0');lock.flush()
        lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        try:yield
        finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)


def terminal(state):
    result={'is_ready':state.get('phase') in ('PREFLIGHT_READY','COMPLETE'),'decision':'CONTINUOUS_PRODUCTION_'+state.get('phase','BLOCKED'),
        'blocker_count':len(state.get('blockers',[])),'blockers':state.get('blockers',[]),
        'completed_dates':sorted(state.get('completed',{})),'plan_sha256':state.get('plan_sha256'),
        'date_limit':state.get('plan',{}).get('max_dates'),'batch_size':state.get('plan',{}).get('batch_size'),
        'target_dates':state.get('plan',{}).get('dates') if len(state.get('plan',{}).get('dates',[]))<=8 else None,
        'whole_history_authorized':False,'stage14_executed':False,'performance_recomputed':False}
    t=b.ROOT/'artifacts/current_run/terminal_output'
    (t/'compact_result.txt').write_text(''.join(k+': '+json.dumps(v)+'\n' for k,v in result.items()),encoding='utf-8')
    (t/'errors.txt').write_text(json.dumps(result['blockers'],indent=2)+'\n' if result['blockers'] else '',encoding='utf-8')
    (t/'run_console.txt').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2),flush=True)
    return 0 if result['is_ready'] else 1


def main():
    p=argparse.ArgumentParser();mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--preflight',action='store_true');mode.add_argument('--execute',action='store_true')
    p.add_argument('--run-id');p.add_argument('--max-dates',type=int);p.add_argument('--batch-size',type=int,default=1)
    p.add_argument('--run');p.add_argument('--plan-sha256');p.add_argument('--resume',action='store_true')
    p.add_argument('--authorize-sustained',action='store_true');args=p.parse_args();state={}
    try:
        g=b.state_governance()
        if args.preflight:
            b.require(args.run_id and args.max_dates is not None,'EXPLICIT_SCOPE_REQUIRED')
            state=preflight(args.run_id,args.max_dates,args.batch_size,g)
            path=b.safe_path(OUT/args.run_id/'run_manifest.json',OUT)
            b.require(not path.exists(),'EXISTING_CONTINUATION_PRESERVED')
            path.parent.mkdir(parents=True,exist_ok=True)
            with single_operator(path):b.save_manifest(path,state)
        else:
            b.require(args.run and args.plan_sha256,'EXPLICIT_RUN_PLAN_REQUIRED')
            path=b.safe_path(Path(args.run).absolute(),OUT)
            with single_operator(path):
                state=b.load_manifest(path);b.require(args.plan_sha256==state['plan_sha256'],'EXPLICIT_PLAN_HASH_REQUIRED')
                advance(state,path,g,resume=args.resume,authorize_sustained=args.authorize_sustained)
        return terminal(state)
    except BaseException as error:
        state.update(phase='FAILED_BLOCKED',blockers=[{'classification':type(error).__name__,'detail':str(error)}])
        return terminal(state)


if __name__=='__main__':raise SystemExit(main())
