"""Read-only eligibility, or separately authorized retirement of qualified_002.

No historical execution, evidence cleanup, lease completion, or broad release.
"""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode = True
from tools.workflow.historical_replay import continuous_production_recovery_v103 as runner
from tools.workflow.historical_replay.failed_lease_source_compatibility_v100 import source_matches,verify_amendment
from tools.workflow.historical_replay.production_configuration_qualification_v100 import certificate_identity, frozen_payloads
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import (
    DispositionVolumeGovernance, FORMAT, ORIGINAL_SHA, TARGET, held, retirement_receipt,
)
from signalforge.runtime.storage_governance_v100 import NativeFile,canonical,digest,require,safe_path,sha,process_identity,GIB

OUT = ROOT/'artifacts/current_run/547_failed_lease_disposition_v100'
EXECUTION_OUT = ROOT/'artifacts/current_run/548_execute_qualified_002_failed_reservation_retirement_v100'
PRIOR = ROOT/'artifacts/current_run/546_failed_lease_reservation_investigation_v100'
PRIOR_SHA = '8a53d7ec9fe9034d3b04e87510426e90a57e8d3a46ba6dbccde65acb724e1912'
MANIFEST = ROOT/'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/qualified_002/batch_manifest.json'
MANIFEST_SHA = 'a570c3cb032dec26c7274d188c83cc431bbbf28e0db9035f4259007448c329bd'
REPLACEMENTS = {'2021-08-04': '8a5464906ba849888b0cf1d6b322a6a2',
                '2021-08-05': '736f09408068483ea93ce702e16895d5'}
b = runner.batch


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def verify_prior():
    package = read(PRIOR/'package_manifest.json'); claim = package.pop('package_sha256')
    require(digest(package)==claim==PRIOR_SHA, 'FAILED_INVESTIGATION_PACKAGE_CHANGED')
    for name,value in package['evidence_files'].items():
        require(sha(ROOT/name)==value, 'FAILED_INVESTIGATION_EVIDENCE_CHANGED:'+name)
    for name,value in read(ROOT/'artifacts/current_run/544_prepare_sustained_production_scope_v100/preservation_after.json').items():
        # The admission state is live control metadata, not a historical oracle.
        # Its digest and immutable retirement refs are verified by governance;
        # each failed original record is separately pinned below.
        if Path(name).name=='admission_state_v100.json': continue
        require(source_matches(Path(name),value), 'PROTECTED_AUTHORITY_CHANGED:'+name)
    runner.verify_predecessor()


def eligibility(g, lease_id=TARGET):
    require(lease_id == TARGET, 'ONLY_QUALIFIED_002_ELIGIBILITY_SUPPORTED')
    verify_prior()
    state = g.snapshot(); original = state['leases'][TARGET]
    for row in read(PRIOR/'failed_lease_inventory.json'):
        require(digest(state['leases'][row['lease_id']])==row['lease_record_sha256'],
                'ORIGINAL_FAILED_LEASE_CHANGED')
    require(digest(original)==ORIGINAL_SHA and sha(MANIFEST)==MANIFEST_SHA, 'FAILED_SOURCE_IDENTITY_CHANGED')
    plan = b.load_manifest(MANIFEST)['plan']
    require(plan['permit']==original['permit'] and plan['owned_root']==original['owned_root'] and
            original['status']=='FAILED_BLOCKED' and original['active_date'] is None and
            original['publication'] is None and not original['accounting'], 'FAILED_SCOPE_CONFLICT')
    for identity in [original['owner'],*original['workers']]:
        require(process_identity(identity['pid']) != identity, 'FAILED_OWNER_OR_WORKER_ACTIVE')
    root = Path(original['owned_root']); files = []
    prior_files = [p for p in read(PRIOR/'failed_owned_root_file_inventory.json') if p['lease']==TARGET]
    require(set(p['path'] for p in prior_files)=={str(p.absolute()) for p in root.rglob('*') if p.is_file()},
            'FAILED_EVIDENCE_INVENTORY_CHANGED')
    # Pin every original file through all source/receipt/oracle verification.
    with ExitStack() as pins:
        for row in prior_files:
            p = safe_path(row['path'],root)
            handle = pins.enter_context(NativeFile(p,root,pin=True))
            require(handle.hash()==row['sha256'] and handle.info['file_id']==row['file_id'] and
                    handle.info['link_count']==1 and handle.info['allocated_bytes']==row['allocated_bytes'] and
                    handle.info['logical_bytes']==row['logical_bytes'], 'FAILED_FORENSIC_FILE_CHANGED')
            files.append({k:row[k] for k in ('path','sha256','file_id','allocated_bytes','logical_bytes')})
        for artifact in original['artifacts'].values():
            require(not artifact['deleted'] and artifact['hash_state']=='SEALED_EXACT' and
                    not artifact['pending_allocation'] and
                    (not artifact.get('extent_intent') or artifact['extent_intent']['state']=='CONFIRMED'),
                    'FAILED_ALLOCATION_INTENT_UNSETTLED')
            tail = artifact.get('tail_release_intent')
            require(not tail or (tail['file_id']==artifact['file_id'] and artifact['allocated_bytes']<=tail['target']),
                    'FAILED_TAIL_INTENT_UNSETTLED')
        source_selection = b.base.GovernedRecoveryLifecycle.frozen_selection('2021-08-04',original['permit'])
        sealed = b.verify_failed_source(MANIFEST,g,source_selection)
        require(sealed['source_lease_sha256']==ORIGINAL_SHA and sealed['source_reservation_release_authorized'] is False,
                'FAILED_SOURCE_PROVENANCE_CONFLICT')
        coverage = {}
        accepted_prior = read(PRIOR/'accepted_scope_coverage.json')
        for date,key in REPLACEMENTS.items():
            replacement = state['leases'][key]
            require(replacement['status']=='CLOSED' and replacement['active_date'] is None and not replacement['workers'],
                    'REPLACEMENT_LEASE_NOT_CLOSED')
            source_row = b.base.GovernedRecoveryLifecycle.frozen_selection(date,original['permit'])
            replacement_row = b.base.GovernedRecoveryLifecycle.frozen_selection(date,replacement['permit'])
            require(source_row==replacement_row and certificate_identity(source_row)==certificate_identity(replacement_row) and
                    source_row['binding']['producer_configuration_group']=='VENDOR_SPOT_ONLY', 'REPLACEMENT_IDENTITY_CONFLICT')
            require(b.qualification(date)==frozen_payloads(source_row), 'REPLACEMENT_QUALIFICATION_CONFLICT')
            proof = b.BatchController(g,{},OUT/'unused_verifier.json').verify_complete(key,date)
            receipt_path = Path(proof['bundle'])/'acceptance_receipt.json'; receipt = read(receipt_path)
            require(proof['receipt_sha256']==accepted_prior[date]['receipt_sha256'] and
                    all(receipt['required_checks'].values()) and receipt['second_replay_executed'] is False,
                    'REPLACEMENT_ACCEPTANCE_CONFLICT')
            coverage[date] = {'lease_id':key,'lease_sha256':digest(replacement),
                'receipt_path':str(receipt_path),'receipt_sha256':proof['receipt_sha256'],
                'selection_sha256':digest(source_row),'producer_configuration_identity_sha256':digest(certificate_identity(source_row)),
                'stage12_sha256':receipt['artifacts']['valuation_stage08_12.jsonl']['raw_sha256'],
                'stage13_sha256':receipt['artifacts']['pareto_dispositions.jsonl']['raw_sha256'],
                'accepted':True,'identity_match':True,'raw_hash_reader_verification':True,
                'second_replay_executed':False}
        dependencies = []
        for row in read(PRIOR/'failed_source_reference_dependencies.json'):
            if row['source_lease'] != TARGET: continue
            consumer = state['leases'][row['consumer_lease']]
            require(consumer['permit']['failed_worker_source']['source_lease_sha256']==ORIGINAL_SHA,
                    'FAILED_SOURCE_CONSUMER_BINDING_CHANGED')
            require(consumer['status'] in ('CLOSED','FAILED_BLOCKED') and
                    all(process_identity(p['pid'])!=p for p in [consumer['owner'],*consumer['workers']]),
                    'FAILED_SOURCE_RECOVERY_CONSUMER_ACTIVE')
            dependencies.append({'lease_id':row['consumer_lease'],'lease_sha256':digest(consumer),
                                 'source_reference_remains_required':True})
        for key,value in state['leases'].items():
            if key == TARGET: continue
            reference = value['permit'].get('failed_worker_source',{})
            overlapping = Path(value['owned_root']).is_relative_to(root) or root.is_relative_to(Path(value['owned_root']))
            if reference.get('source_lease')==TARGET or overlapping:
                require(value['status'] in ('CLOSED','FAILED_BLOCKED') and
                        all(process_identity(p['pid'])!=p for p in [value['owner'],*value['workers']]),
                        'ACTIVE_FAILED_SOURCE_RECOVERY_REFERENCE')
    result = {'lease_id':TARGET,'original_lease_sha256':ORIGINAL_SHA,'run_id':original['run_id'],
        'volume_id':g.volume_id,'policy_sha256':g.policy.sha256,
        'implementation_sha256':sha(runner.ADDON),'guard_amendment_sha256':sha(runner.CORE),
        'eligibility_verifier_sha256':sha(Path(__file__)),'source_compatibility_sha256':sha(runner.COMPAT),
        'prior_package_sha256':PRIOR_SHA,'source_manifest_sha256':MANIFEST_SHA,
        'sealed_worker_proof_sha256':digest(sealed),'released_logical_bytes':held(original),
        'failed_physical_bytes_preserved':sum(x['allocated_bytes'] for x in files),
        'forensic_file_inventory':sorted(files,key=lambda x:x['path']), 'source_dependencies':dependencies,
        'replacement_coverage':coverage,'forensic_evidence_verified':True,
        'no_active_recovery_reference':True,'allocation_intents_settled':True,
        'original_failed_record_preserved':True,'physical_evidence_release_authorized':False,
        'retired_lease_resume_authorized':False}
    g.validate_plan(TARGET,original,result)
    return result


def projection(g,plan):
    capacity = b.capacity_evidence(g)
    released = TARGET in g.index_snapshot().get('failed_lease_retirements',{})
    growth = read(PRIOR/'result.json')['projected_retention_and_bounded_metadata_gib']
    headroom = (capacity['available_bytes']-capacity['required_free_bytes'])/GIB
    after = headroom + (0 if released else plan['released_logical_bytes']/GIB)
    return {'available_free_gib':capacity['available_bytes']/GIB,'required_admission_before_gib':capacity['required_free_bytes']/GIB,
        'current_headroom_gib':headroom,'reservation_disposition_gib':plan['released_logical_bytes']/GIB,
        'projected_headroom_after_gib':after,'projected_retained_and_metadata_gib':growth,
        'remaining_projected_shortfall_gib':max(0,growth-after),'projected_surplus_gib':after-growth,
        'physical_free_space_reclaimed_gib':0,'whole_calendar_storage_upper_bound_proven':False}


def run(args):
    g=b.state_governance()
    plan=eligibility(g); plan_sha=digest(plan)
    if args.retire:
        require(args.authorize_qualified_002_retirement and args.plan_sha256==plan_sha,
                'EXPLICIT_MATCHING_QUALIFIED_002_AUTHORIZATION_REQUIRED')
        g.retire_failed(TARGET,plan,plan_sha256=plan_sha,authorize=True,verify_eligibility=lambda key:eligibility(g,key))
    else:
        receipt=retirement_receipt(plan,authorized=False)
        proposed=OUT/'proposed_retirement_receipt.json';payload=canonical(receipt)+b'\n'
        if (OUT/'package_manifest.json').exists():
            require(proposed.read_bytes()==payload, 'FROZEN_RETIREMENT_PROPOSAL_CHANGED')
        else:
            proposed.write_bytes(payload)
    result={'is_ready':True,'decision':'QUALIFIED_002_RETIREMENT_COMPLETE' if args.retire else
            'QUALIFIED_002_RETIREMENT_ELIGIBLE_SEPARATE_AUTHORIZATION_REQUIRED',
            'blocker_count':0,'lease_id':TARGET,'plan_sha256':plan_sha,'retirement_executed':args.retire,
            'original_failed_record_preserved':True,'accepted_replacement_dates':sorted(REPLACEMENTS),
            'files_deleted':False,'historical_reconstruction_executed':False,'stage14_executed':False,
            'capacity_projection':projection(g,plan),'recommended_next_gate':'EXECUTE_QUALIFIED_002_FAILED_RESERVATION_RETIREMENT_V100'}
    emit(result)
    return 0


def emit(result):
    # Execution evidence cannot overwrite the accepted design/proposal package.
    destination = EXECUTION_OUT if (result.get('retirement_executed') or result.get('retirement_requested') or
                                    (OUT/'package_manifest.json').exists()) else OUT
    destination.mkdir(parents=True,exist_ok=True)
    (destination/'eligibility_result.json').write_bytes(canonical(result)+b'\n')
    terminal=ROOT/'artifacts/current_run/terminal_output'
    (terminal/'compact_result.txt').write_text(''.join(k+': '+json.dumps(v)+'\n' for k,v in result.items()),encoding='utf-8')
    (terminal/'errors.txt').write_text(json.dumps(result['blockers'],indent=2)+'\n' if result.get('blockers') else '',encoding='utf-8')
    (terminal/'run_console.txt').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))


def main():
    p=argparse.ArgumentParser(); mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--preflight',action='store_true'); mode.add_argument('--retire',action='store_true')
    p.add_argument('--authorize-qualified-002-retirement',action='store_true'); p.add_argument('--plan-sha256')
    args=p.parse_args()
    try:
        return run(args)
    except Exception as error:
        # No rollback/deletion of a staged receipt or atomic commit. A retry
        # must verify the same immutable receipt and original failed record.
        emit({'is_ready':False,'decision':'QUALIFIED_002_RETIREMENT_BLOCKED','blocker_count':1,
              'blockers':[{'classification':type(error).__name__,'detail':str(error)}],
              'retirement_requested':args.retire,'retirement_completion_verified':False,
              'files_deleted':False,'historical_reconstruction_executed':False})
        return 1


if __name__=='__main__':
    raise SystemExit(main())
