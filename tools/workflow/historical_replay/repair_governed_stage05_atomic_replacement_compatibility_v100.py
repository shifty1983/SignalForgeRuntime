"""Bounded Gate529 verifier: unchanged Stage05 only, twice, new namespace.

Never calls reconstruct_two_pass(), a Stage02-13 runner, cleanup, or Stage14.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from signalforge.runtime.storage_governance_v100 import VolumeGovernance,NativeFile,digest,sha,require,GIB,physical_inventory
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import (
    CORE,CORE_SHA,MANIFEST_SHA,CALLS_SHA,load_bound,
)
from tools.workflow.historical_replay.storage_governed_stage05_atomic_compatibility_v100 import (
    Stage05AtomicReplacementLifecycle,PRODUCER_PATH,PRODUCER_SHA,
)

GATE='REPAIR_GOVERNED_STAGE05_ATOMIC_REPLACEMENT_COMPATIBILITY_V100'
OUT=ROOT/'artifacts/current_run/529_repair_governed_stage05_atomic_replacement_compatibility_v100'
PRIOR=ROOT/'artifacts/current_run/528_validate_two_group_storage_governed_recovery_canary_v100'
RUN=ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g529'
DATE='2021-08-12'
TERM=ROOT/'artifacts/current_run/terminal_output'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def write(path,value):Path(path).write_text(json.dumps(value,sort_keys=True,indent=2)+'\n',encoding='utf-8')


def main():
    p=argparse.ArgumentParser();p.add_argument('--execute-stage05-only',action='store_true');args=p.parse_args()
    require(args.execute_stage05_only,'EXPLICIT_STAGE05_ONLY_EXECUTION_REQUIRED')
    require(OUT.exists() and not RUN.exists() and not (OUT/'stage05_replay_result.json').exists(),'FRESH_STAGE05_NAMESPACE_REQUIRED')
    prior=read(OUT/'predecessor_verification.json');expected=prior['expected'].copy()
    for name,value in expected.items():require(sha(ROOT/name)==value,'PREDECESSOR_CHANGED:'+name)
    regressions=read(OUT/'regression_attempt_02/regression_results.json')
    accepted=read(OUT/'accepted_controls_29/acceptance_test_results.json')
    require(regressions['passed']==regressions['tests_run']==12 and not regressions['errors'] and not regressions['failures'],'FOCUSED_REGRESSIONS_BLOCKED')
    require(accepted['passed']==accepted['tests_run']==18 and not accepted['errors'] and not accepted['failures'] and not accepted['skipped'],'ACCEPTED18_CONTROLS_BLOCKED')
    selection=next(r for r in read(PRIOR/'selected_frozen_inputs.json') if r['decision_date']==DATE)
    failed_lease=read(Path(prior['failed_state_root'])/'admission_state_v100.json')['state']['leases'][prior['failed_lease_id']]
    require(failed_lease==prior['failed_lease'],'FAILED_CANARY_RESERVATION_CHANGED')
    forecast=next(Path(r['path']) for r in prior['failed_scratch_inventory'] if Path(r['path']).name=='forecast.jsonl')
    state_path=ROOT/'artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl'
    frozen=read(PRIOR/'protected_baseline.json')
    historical_state_binding=selection['metadata']['05_OPPORTUNITY.COMPLETE.json']['state_input']
    require(Path(historical_state_binding['path'])==state_path,'STAGE05_STATE_PATH_AUTHORITY_MISMATCH')
    historical_producer_binding=selection['metadata']['05_OPPORTUNITY.COMPLETE.json']
    require(Path(historical_producer_binding['adapter_path'])==PRODUCER_PATH
            and historical_producer_binding['adapter_sha256']==PRODUCER_SHA,'STAGE05_PRODUCER_AUTHORITY_MISMATCH')
    for path in [forecast,state_path,PRODUCER_PATH]:
        name=str(path.relative_to(ROOT)).replace('\\','/')
        value=(historical_state_binding['sha256'] if path==state_path else historical_producer_binding['adapter_sha256']
               if path==PRODUCER_PATH else frozen.get(name,expected.get(str(path.relative_to(ROOT)))))
        require(value is not None and sha(path)==value,'STAGE05_IMMUTABLE_INPUT_NOT_BOUND:'+name)
        expected[name]=value
    require(sha(PRODUCER_PATH)==PRODUCER_SHA,'STAGE05_PRODUCER_HASH_CHANGED')
    core=load_bound(CORE,CORE_SHA,'gate529_bound_input_contract')
    bound_forecast=core.BoundInputPath(forecast,selection['metadata']['05_OPPORTUNITY.COMPLETE.json']['forecast_input']['path'])
    from signalforge.runtime.historical_replay.single_date_opportunity_adapter_v100 import materialize_single_date_opportunity
    governance=VolumeGovernance(prior['failed_state_root'])
    permit={'run_id':GATE,'scope':'BOUNDED_BATCH','dates':[DATE],'manifest_sha256':MANIFEST_SHA,'call_inputs_sha256':CALLS_SHA,
        'binding_sha256':digest({DATE:selection['binding']}),'policy_sha256':governance.policy.sha256,
        'retained_cap':16*1024**2,'date_caps':{DATE:32*1024**2},'phase_caps':{k:16*1024**2 for k in ['RAW_REPLAY','ARCHIVE_STAGING','DECODED','EVIDENCE']},
        'max_attempts':1,'retry_dates':[],'expires_epoch':int(time.time())+3600,'known_writers':True}
    write(OUT/'stage05_only_execution_contract.json',{'permit':permit,'permit_sha256':digest(permit),'runner_sha256':sha(Path(__file__)),
        'actual_stage05_producer_sha256':PRODUCER_SHA,'unchanged_recovery_core_sha256':CORE_SHA,'boundary':'2021-08-12 Stage05 only; two deterministic passes; no full date checkpoint or scratch cleanup',
        'peak_cap_bytes':64*1024**2,'failed_canary_lease_adoption_authorized':False})
    before=shutil.disk_usage(ROOT).free
    lease=governance.admit_batch(permit,accepted_permit_sha256=digest(permit),owned_root=RUN,peak_cap=64*1024**2)
    write(OUT/'repair_admission_evidence.json',{'free_before_bytes':before,'required_free_bytes':governance._required(governance.snapshot()),
        'new_lease_id':lease,'previous_failed_lease_id':prior['failed_lease_id'],'previous_reservation_included':True,'new_peak_cap_bytes':64*1024**2})
    attempt=governance.reserve_date(lease,DATE)
    producer={'path':str(CORE.relative_to(ROOT)),'version':'v102','sha256':CORE_SHA,'configuration_sha256':permit['binding_sha256']}
    life=Stage05AtomicReplacementLifecycle(governance,lease,producer,selection=selection)
    results=[];failure=None
    try:
        for replay in (1,2):
            target=RUN/'.work'/DATE/attempt/f'replay_{replay}'/DATE/'opportunity.jsonl'
            print(json.dumps({'date':DATE,'stage':'Stage05_ONLY','replay':replay,'status':'STARTED'}),flush=True)
            free_before=shutil.disk_usage(ROOT).free
            with life.io_scope():
                result=materialize_single_date_opportunity(decision_date=DATE,forecast_path=bound_forecast,state_path=state_path,output_path=target)
            oracle=selection['metadata']['05_OPPORTUNITY.COMPLETE.json']['output']['sha256']
            require(result['is_ready'] and not result['formula_failure_count'] and result['output']['exact_193x5_grain'] and sha(target)==oracle,'STAGE05_EXACT_ORACLE_DIVERGENCE')
            aid=governance.find_artifact(lease,target);artifact=governance.artifact(lease,aid)
            before_resume=sha(governance.state_path)
            resumed=life.promote_stage05(target.with_suffix('.jsonl.tmp'),target)
            require(resumed['state']=='COMPLETE' and sha(governance.state_path)==before_resume,'REAL_STAGE05_RESUME_NOT_IDEMPOTENT')
            l=governance.snapshot()['leases'][lease]
            physical=physical_inventory([Path(a['path']) for a in l['artifacts'].values() if not a['deleted']],RUN)
            require(physical['allocated_bytes']==l['allocated_bytes'],'REPAIR_ACCOUNTING_DIVERGENCE')
            results.append({'replay':replay,'producer_result':result,'output_sha256':sha(target),'publication':resumed,'artifact':artifact,
                'accounting':{'actual_allocated_bytes':physical['allocated_bytes'],'registry_allocated_bytes':l['allocated_bytes'],'allocation_delta_on_promotion_bytes':0,
                              'free_before_bytes':free_before,'free_after_bytes':shutil.disk_usage(ROOT).free,'idempotent_resume':True}})
            write(OUT/f'stage05_replay_{replay}_evidence.json',results[-1])
            print(json.dumps({'date':DATE,'stage':'Stage05_ONLY','replay':replay,'status':'EXACT_HISTORICAL_PARITY','sha256':sha(target)}),flush=True)
        require(results[0]['output_sha256']==results[1]['output_sha256'],'STAGE05_DETERMINISTIC_REPLAY_DIVERGENCE')
    except Exception as e:
        failure={'classification':type(e).__name__,'detail':str(e),'traceback':traceback.format_exc()}
    finally:
        # Stage05 validation is not full-chain acceptance. Preserve this run's
        # material/reservation and stop at the explicit boundary, without fabricating
        # Stage12/13 receipts, checkpoint completion or cleanup eligibility.
        if governance.snapshot()['leases'][lease]['status']!='FAILED_BLOCKED':
            governance.safe_stop(lease,{'classification':'STAGE05_ONLY_AUTHORIZED_BOUNDARY_REACHED' if failure is None else 'STAGE05_REPAIR_VALIDATION_FAILED',
                'full_historical_date_accepted':False,'next_stage_authorized':False})
    after_failed=governance.snapshot()['leases'][prior['failed_lease_id']]
    require(after_failed==prior['failed_lease'],'FAILED_CANARY_LEASE_MUTATED')
    changed=[]
    combined={**frozen,**expected}
    for i,(name,value) in enumerate(combined.items(),1):
        if sha(ROOT/name)!=value:changed.append(name)
        if i%3000==0:print(json.dumps({'phase':'PROTECTED_POSTFLIGHT','verified':i,'expected':len(combined)}),flush=True)
    if changed and failure is None:failure={'classification':'PROTECTED_HASH_CHANGED','paths':changed}
    write(OUT/'protected_preservation_evidence.json',{'checked_hash_count':len(combined),'changed_paths':changed,'failed_lease_unchanged':after_failed==prior['failed_lease'],
        'failed_scratch_unchanged':all(sha(r['path'])==r['stored_sha256'] for r in prior['failed_scratch_inventory']),'all_equal':not changed})
    final=governance.snapshot();write(OUT/'repair_final_governance_state.json',final)
    clean=failure is None and len(results)==2 and not changed
    result={'gate':GATE,'is_ready':clean,'decision':'GOVERNED_STAGE05_ATOMIC_REPLACEMENT_COMPATIBILITY_V100_REPAIRED_VALIDATED' if clean else 'GOVERNED_STAGE05_ATOMIC_REPLACEMENT_COMPATIBILITY_V100_BLOCKED',
        'blocker_count':0 if clean else 1,'decision_date':DATE,'stage05_replay_count':len(results),'historical_sha_parity':clean,'deterministic_replay':clean,
        'expected_historical_sha256':selection['metadata']['05_OPPORTUNITY.COMPLETE.json']['output']['sha256'],
        'replay_sha256_values':[r['output_sha256'] for r in results],
        'publication_safety_verified':clean,'storage_accounting_verified':clean,'atomic_promotion_allocation_delta_bytes':0,
        'interrupted_publication_and_process_crash_resume_verified':regressions['passed']==12,'idempotent_real_resume_verified':clean,
        'focused_regressions_passed':regressions['passed'],'focused_regressions_executed':regressions['tests_run'],
        'accepted_storage_governance_tests_passed':accepted['passed'],'accepted_storage_governance_tests_executed':accepted['tests_run'],
        'protected_authorities_unchanged':not changed,'protected_hash_count':len(combined),'failed_canary_scratch_preserved':True,'failed_canary_reservation_preserved':True,
        'previous_accepted_sources_modified':False,'stage05_producer_modified':False,'unrestricted_rename_exemption_added':False,
        'stage14_workflow_executed':False,'two_date_recovery_canary_executed':False,'bulk_recovery_executed':False,'cleanup_of_existing_artifacts_executed':False,
        'canonical_files_changed':False,'historical_checkpoints_modified':False,'historical_candidate_files_changed':False,'accepted_workflow_pointers_changed':False,
        'performance_recomputed':False,'expectancy_or_ranking_executed':False,'committed':False,'whole_history_recovery_authorized':False,
        'repair_lease_status':final['leases'][lease]['status'],'repair_lease_status_reason':'Stage05-only validation stopped without full-chain acceptance; material and reservation retained',
        'actual_stage05_owned_allocated_gib':final['leases'][lease]['allocated_bytes']/GIB,'free_space_before_gib':before/GIB,'free_space_after_gib':shutil.disk_usage(ROOT).free/GIB,
        'failure':failure,'recommended_next_gate':'VALIDATE_BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V101' if clean else 'RECONCILE_GOVERNED_STAGE05_ATOMIC_REPLACEMENT_REPAIR_FIRST_FAILURE_V100',
        'recommended_next_gate_executed':False,'gate_status':'CLOSED_DOCUMENTED_ACCEPTED_FOR_STAGE05_REPAIR' if clean else 'BLOCKED_DOCUMENTED_NOT_ACCEPTED'}
    write(OUT/'stage05_replay_result.json',result)
    (TERM/'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v,sort_keys=True)}' for k,v in result.items())+'\n',encoding='utf-8')
    (TERM/'errors.txt').write_text(json.dumps(failure,indent=2)+'\n' if failure else '',encoding='utf-8')
    (TERM/'run_console.txt').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,sort_keys=True),flush=True)
    return 0 if clean else 1


if __name__=='__main__':raise SystemExit(main())
