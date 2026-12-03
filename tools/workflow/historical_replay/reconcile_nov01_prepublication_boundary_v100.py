"""One sealed November 1 publication; no reconstruction, compression or cleanup.

The accepted lifecycle owns promotion, checkpointing and accounting. This adapter
only verifies a pinned orphan and completes its existing publication protocol.
The original worker and scratch remain available for separately authorized resume.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT/'src')]
sys.dont_write_bytecode = True
from tools.workflow.historical_replay import continuous_production_recovery_v103 as runner
from signalforge.runtime.storage_governance_v100 import NativeFile, digest, internal_io, process_identity, require, safe_path, sha

b = runner.batch
OUT = ROOT/'artifacts/current_run/550_reconcile_nov01_prepublication_boundary_v100'
PARENT = b.OUT/'continuations/sustain103/run_manifest.json'
CHILD = b.OUT/'batches/sustain103_0005/batch_manifest.json'
DATE = '2021-11-01'
LEASE = '374dd03aa91d4bba9b844ca4b47b4dc4'
ATTEMPT = 'f4f4bc064d9243259a9fe01c3686ab97'
PARENT_SHA = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
CHILD_SHA = 'bf348ac2413fee135fd256bf6d0fc54dc228fa5c6469effa2b8919b714dda0c7'
WORKER_SHA = '07b8db7a01721163281e6f82e282b29bc515e3c3261d30bffe8f9fc2edc52174'
RECEIPT_SHA = '7af8715b7f6ddd2b00ff3ebc59756964148bc23fc14ec4128bd5809cdcc2b89f'
FIELDS = ('artifact_id','attempt_id','date','file_id','logical_bytes','allocated_bytes',
          'stored_sha256','raw_sha256','storage_class','producer','retention_owner','run_id',
          'manifest_sha256','policy_sha256','mutable','hash_state','pending_allocation')


def dead_or_current(owner, *, current_allowed=False):
    observed = process_identity(owner['pid'])
    return observed is None or (current_allowed and observed == owner == process_identity())


def verify_orphan(g, lease, life, plan, *, current_allowed=False):
    """Read-only verification, including interrupted promotion/checkpoint states."""
    l = g.snapshot()['leases'][lease]
    date = plan['date']; staging = Path(plan['staging']); accepted = Path(plan['accepted'])
    require(l['status']=='RUNNING' and l['active_date']==date and
            l['dates'][date]['state']=='RUNNING' and l['dates'][date]['attempt_id']==plan['attempt_id'],
            'ORPHAN_DATE_OR_LEASE_CONFLICT')
    require(l['permit_sha256']==plan['permit_sha256'] and l['owned_root']==str(life.root), 'ORPHAN_PERMIT_CONFLICT')
    require(l['permit']['expires_epoch']>time.time(), 'ORIGINAL_PERMIT_EXPIRED')
    require(dead_or_current(l['owner'],current_allowed=current_allowed), 'SURVIVING_OWNER')
    require(all(process_identity(w['pid']) is None for w in l['workers']), 'SURVIVING_WORKER')
    require(all(key==lease or other['status'] in ('CLOSED','FAILED_BLOCKED')
                for key,other in g.snapshot()['leases'].items()), 'OTHER_ACTIVE_LEASE')
    safe_path(staging,life.root);safe_path(accepted,life.root)
    require(staging==life.root/'.work'/date/('publish_'+plan['attempt_id']) and
            accepted==life.root/'accepted'/date/plan['attempt_id'], 'EXACT_PUBLICATION_PATH_REQUIRED')
    p = l['publication']
    if p:
        require(p['date']==date and p['staging']==str(staging) and p['accepted']==str(accepted) and
                p['receipt_sha256']==plan['receipt_sha256'] and p['state'] in ('PROMOTION_PENDING','PUBLISHED'),
                'CONFLICTING_PUBLICATION_INTENT')
    require(staging.exists()!=accepted.exists(), 'INCOMPLETE_OR_CONFLICTING_STAGING')
    require(not accepted.exists() or p is not None, 'UNOWNED_PUBLICATION')
    require(not (staging.exists() and p and p['state']=='PUBLISHED'), 'PUBLISHED_STAGING_CONFLICT')
    bundle = accepted if accepted.exists() else staging
    require(sha(bundle/'acceptance_receipt.json')==plan['receipt_sha256'], 'STAGED_RECEIPT_CHANGED')
    life.validate_receipt(bundle,date)
    require(sha(plan['worker'])==plan['worker_sha256'], 'SEALED_WORKER_CHANGED')
    physical = 0
    for aid,record in plan['artifacts'].items():
        a = l['artifacts'].get(aid)
        require(a is not None and not a['deleted'] and {k:a[k] for k in FIELDS}==record['identity'],
                'SEALED_REGISTRY_CHANGED:'+aid)
        original = Path(record['path'])
        path = accepted/original.relative_to(staging) if accepted.exists() and original.is_relative_to(staging) else original
        # Between rename and registry reconciliation the old staging path is expected.
        require(Path(a['path']) in (original,path), 'REGISTRY_PATH_CONFLICT:'+aid)
        require(a['date']==date and a['attempt_id']==plan['attempt_id'] and a['run_id']==l['run_id'] and
                a['retention_owner']==l['run_id'] and a['manifest_sha256']==l['permit']['manifest_sha256'] and
                a['policy_sha256']==g.policy.sha256 and a['hash_state']=='SEALED_EXACT' and
                not a['mutable'] and a['pending_allocation']==0, 'UNSEALED_OR_UNOWNED_FILE')
        with NativeFile(path,life.root,pin=True) as handle:
            require(handle.info['file_id']==a['file_id'] and handle.info['link_count']==1 and
                    handle.info['logical_bytes']==a['logical_bytes'] and
                    handle.info['allocated_bytes']==a['allocated_bytes'] and handle.hash()==a['stored_sha256'],
                    'NATIVE_FILE_OR_HASH_CONFLICT:'+aid)
            physical += handle.info['allocated_bytes']
    cp = b.read(life.ledger) if life.ledger.exists() else {'generation':0,'dates':{}}
    baseline = plan['checkpoint']
    require({d:cp['dates'].get(d) for d in baseline['dates']}==baseline['dates'], 'ACCEPTED_CHECKPOINT_CHANGED')
    require(set(cp['dates']) in (set(baseline['dates']),set(baseline['dates'])|{date}), 'UNEXPECTED_CHECKPOINT_DATE')
    require(cp['generation']==baseline['generation']+(date in cp['dates']), 'CHECKPOINT_GENERATION_CONFLICT')
    if date in cp['dates']:
        entry = cp['dates'][date]
        require(accepted.exists() and entry['state']=='COMPLETE_ACCEPTED' and entry['bundle']==str(accepted) and
                entry['receipt_sha256']==plan['receipt_sha256'], 'NOV01_CHECKPOINT_CONFLICT')
    require({d:l['accounting'].get(d) for d in baseline['dates']}==plan['accepted_accounting'], 'ACCEPTED_ACCOUNTING_CHANGED')
    if date in l['accounting']:
        require(date in cp['dates'] and l['accounting'][date]['receipt_sha256']==plan['receipt_sha256'] and
                l['ledger_generation']==cp['generation'], 'NOV01_ACCOUNTING_CONFLICT')
    capacity = b.capacity_evidence(g,admitting=False)
    require(capacity['capacity_passed'], 'EXISTING_LEASE_CAPACITY_INSUFFICIENT')
    return {'phase':'STAGED' if staging.exists() else 'PROMOTED', 'checkpoint_generation':cp['generation'],
            'accounting_complete':date in l['accounting'],'verified_file_count':len(plan['artifacts']),
            'verified_physical_bytes':physical,'capacity':capacity}


def recover_publication(g, lease, life, plan, *, authorized=False, inject=lambda phase:None):
    """No new lease, reservation, worker, compression, cleanup or batch advancement."""
    require(authorized, 'EXPLICIT_PUBLICATION_AUTHORIZATION_REQUIRED')
    verify_orphan(g,lease,life,plan,current_allowed=True)
    if not life.fixture:life.verify_bound_authorities()
    # Commit ownership alone: never wrap publication in an outer transaction,
    # because its intent must be durable before the physical directory promotion.
    with g.transaction() as state:
        l=state['leases'][lease]
        require(dead_or_current(l['owner'],current_allowed=True) and
                all(process_identity(w['pid']) is None for w in l['workers']), 'OWNER_CHANGED_BEFORE_RECONCILIATION')
        g.resume_reconcile(lease,owner_identity=l['owner'],manifest_sha256=l['permit']['manifest_sha256'],
                           policy_sha256=g.policy.sha256)
    inject('after_ownership')
    verify_orphan(g,lease,life,plan,current_allowed=True)
    p=g.snapshot()['leases'][lease]['publication']
    if p is None:
        result=life.publish(plan['staging'],plan['accepted'],plan['date'],inject=inject)
    else:
        if Path(plan['staging']).exists():
            # The accepted protocol persisted intent but was interrupted before
            # rename. Its same-volume, no-overwrite promotion is the sole writer.
            with g.transaction() as state:g._capacity(state)
            inject('before_pending_promotion')
            with internal_io():life.store.promote(Path(plan['staging']),Path(plan['accepted']),life.manifest,plan['date'])
            inject('after_rename')
        result=life.resume_publication(plan['date'],inject=inject)
    if not life.fixture:life.verify_bound_authorities()
    verified=verify_orphan(g,lease,life,plan,current_allowed=True)
    require(verified['accounting_complete'], 'PUBLICATION_ACCOUNTING_INCOMPLETE')
    return {'decision':'NOV01_PUBLICATION_RECONCILED_SCRATCH_PRESERVED','checkpoint_generation':result[0]['generation'],
            'receipt_sha256':plan['receipt_sha256'],'worker_sha256':sha(plan['worker']),
            'scratch_release_executed':False,'production_continuation_executed':False,**verified}


def live_context():
    runner.verify_predecessor()
    parent=b.load_manifest(PARENT); child=b.load_manifest(CHILD)
    require(parent['plan_sha256']==PARENT_SHA and child['plan_sha256']==CHILD_SHA and
            Path(parent['active_batch'])==CHILD and child['lease']==LEASE and
            parent['phase']==child['phase']=='RUNNING' and not parent['blockers'] and not child['blockers'],
            'ORIGINAL_V103_PLAN_CONFLICT')
    for m in (parent,child):
        for name,value in m['plan']['source_pins'].items():require(sha(ROOT/name)==value,'BOUND_SOURCE_CHANGED:'+name)
    g=b.state_governance();l=g.snapshot()['leases'][LEASE]
    require(l['permit']==child['plan']['permit'] and l['permit_sha256']==child['plan']['permit_sha256'] and
            l['dates'][DATE]['attempt_id']==ATTEMPT and DATE in child['plan']['dates'], 'ORIGINAL_LEASE_BINDING_CONFLICT')
    controller=b.BatchController(g,child,CHILD);life=controller.life(LEASE,DATE)
    expected=runner.qualification(DATE)
    worker=life.root/'.work'/DATE/ATTEMPT/'worker_result_production_v100.json'
    require(sha(worker)==WORKER_SHA,'ORIGINAL_WORKER_SHA_CONFLICT')
    w=b.read(worker);result=w['result']
    require(w['decision_date']==DATE and w['manifest_sha256']==life.manifest and
            w['execution_mode']==l['permit']['execution_mode'] and w['second_replay_executed'] is False and
            w['qualified_determinism_revalidated'] is True and w['payload_hashes']==expected,
            'SEALED_WORKER_BINDING_CONFLICT')
    require(result['classification']=='EXACT_HISTORICAL_PARITY' and result['decision_date']==DATE and
            all(result[k] is True for k in ('stage12_exact_parity','stage13_exact_parity','candidate_identity_parity',
                                           'historical_ordering_parity','stage12_semantic_parity','stage13_semantic_parity')),
            'SEALED_PARITY_UNPROVEN')
    for stage,name in ((12,'valuation_stage08_12.jsonl'),(13,'pareto_dispositions.jsonl')):
        require(result[f'stage{stage}_sha256']==result[f'expected_stage{stage}_sha256']==expected[name], 'FROZEN_ORACLE_CONFLICT')
    cp=b.read(life.ledger)
    # These six results were already accepted. Verify their immutable receipts
    # and checkpoint/accounting links, without decoding their entire chains again.
    for date,complete in child['completed'].items():
        entry=cp['dates'][date];account=l['accounting'][date]
        require(entry['state']=='COMPLETE_ACCEPTED' and entry['bundle']==complete['bundle'] and
                entry['receipt_sha256']==complete['receipt_sha256']==account['receipt_sha256'] and
                sha(Path(entry['bundle'])/'acceptance_receipt.json')==entry['receipt_sha256'] and
                l['dates'][date]['state']=='COMPLETE_ACCEPTED' and
                all(a['deleted'] for a in l['artifacts'].values() if a['date']==date and
                    a['storage_class']==b.RC.TEMPORARY_EXECUTION_ARTIFACT), 'PREVIOUS_ACCEPTED_DATE_CONFLICT')
    return g,life,parent,child,worker


def prepare():
    g,life,parent,child,worker=live_context();l=g.snapshot()['leases'][LEASE]
    print('Original plan, source pins, qualification and accepted checkpoint prefix verified.',file=sys.stderr,flush=True)
    require(l['publication'] is None,'RECOVERY_PLAN_ALREADY_REQUIRED_FOR_INTERRUPTED_PUBLICATION')
    registry={aid:{'path':a['path'],'identity':{k:a[k] for k in FIELDS}}
              for aid,a in l['artifacts'].items() if a['date']==DATE and not a['deleted']}
    require(len(registry)==55,'ORIGINAL_SEALED_FILE_POPULATION_CHANGED')
    cp=b.read(life.ledger)
    require(cp['generation']==6 and set(cp['dates'])==set(child['completed']) and DATE not in cp['dates'],
            'ORIGINAL_PREPUBLICATION_CHECKPOINT_CONFLICT')
    plan={'date':DATE,'lease':LEASE,'attempt_id':ATTEMPT,'parent_plan_sha256':PARENT_SHA,'child_plan_sha256':CHILD_SHA,
          'parent_manifest_sha256':sha(PARENT),'child_manifest_sha256':sha(CHILD),
          'adapter_sha256':sha(Path(__file__)),'permit_sha256':l['permit_sha256'],'worker':str(worker),
          'worker_sha256':WORKER_SHA,'receipt_sha256':RECEIPT_SHA,
          'staging':str(life.root/'.work'/DATE/('publish_'+ATTEMPT)),
          'accepted':str(life.root/'accepted'/DATE/ATTEMPT),'artifacts':registry,'checkpoint':cp,
          'accepted_accounting':{d:l['accounting'][d] for d in cp['dates']}}
    evidence=verify_orphan(g,LEASE,life,plan)
    print('All 55 sealed files and decoded staged receipt verified; checking protected authorities.',file=sys.stderr,flush=True)
    life.verify_bound_authorities()
    print('Protected authority hashes verified.',file=sys.stderr,flush=True)
    return {'plan':plan,'plan_sha256':digest(plan)},evidence


def execute(path,plan_sha,authorized):
    require(authorized,'EXPLICIT_PUBLICATION_AUTHORIZATION_REQUIRED')
    m=b.load_manifest(path);plan=m['plan']
    require(m['plan_sha256']==plan_sha and plan['adapter_sha256']==sha(Path(__file__)), 'EXPLICIT_RECOVERY_PLAN_HASH_REQUIRED')
    require(plan['lease']==LEASE and plan['date']==DATE and plan['attempt_id']==ATTEMPT and
            plan['worker_sha256']==WORKER_SHA and plan['receipt_sha256']==RECEIPT_SHA and
            plan['parent_plan_sha256']==PARENT_SHA and plan['child_plan_sha256']==CHILD_SHA,
            'EXACT_NOV01_RECOVERY_SCOPE_REQUIRED')
    with runner.continuation.single_operator(PARENT):
        g,life,_,_,_=live_context()
        require(sha(PARENT)==plan['parent_manifest_sha256'] and sha(CHILD)==plan['child_manifest_sha256'],
                'CONTINUATION_MANIFEST_CHANGED')
        result=recover_publication(g,LEASE,life,plan,authorized=True)
        b.save_manifest(OUT/'publication_result.json',{'plan':plan,'plan_sha256':plan_sha,'result':result})
        return result


def terminal(result):
    """Preserve the interruption logs before maintaining the three shared files."""
    OUT.mkdir(parents=True,exist_ok=True)
    shared=ROOT/'artifacts/current_run/terminal_output'
    prior=OUT/'prior_terminal';prior.mkdir(exist_ok=True)
    for name in ('compact_result.txt','errors.txt','run_console.txt'):
        source=shared/name;copy=prior/name
        if source.exists() and not copy.exists():
            with copy.open('xb') as f:f.write(source.read_bytes())
    (OUT/'latest_result.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    (shared/'compact_result.txt').write_text(''.join(k+': '+json.dumps(v)+'\n' for k,v in result.items()),encoding='utf-8')
    (shared/'errors.txt').write_text(result.get('error','')+('\n' if result.get('error') else ''),encoding='utf-8')
    (shared/'run_console.txt').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    action=parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--preflight',action='store_true');action.add_argument('--execute',action='store_true')
    parser.add_argument('--plan',type=Path,default=OUT/'publication_recovery_plan.json')
    parser.add_argument('--plan-sha256');parser.add_argument('--authorize-nov01-publication',action='store_true')
    args=parser.parse_args()
    try:
        if args.preflight:
            m,evidence=prepare();args.plan.parent.mkdir(parents=True,exist_ok=True)
            if args.plan.exists():require(b.load_manifest(args.plan)==m,'IMMUTABLE_RECOVERY_PLAN_EXISTS')
            else:b.save_manifest(args.plan,m)
            result={'is_ready':True,'decision':'NOV01_PUBLICATION_ONLY_RECOVERY_READY','blocker_count':0,
                    'plan_sha256':m['plan_sha256'],'publication_executed':False,**evidence}
        else:
            result={'is_ready':True,'blocker_count':0,**execute(args.plan,args.plan_sha256,args.authorize_nov01_publication)}
    except Exception as error:
        result={'is_ready':False,'decision':'NOV01_PUBLICATION_RECOVERY_BLOCKED','blocker_count':1,
                'error':type(error).__name__+': '+str(error)}
    terminal(result)
    print(json.dumps(result,indent=2),flush=True)
    return 0 if result['is_ready'] else 1


if __name__=='__main__':raise SystemExit(main())
