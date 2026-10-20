"""Linked, byte-verified reuse into a fresh owned namespace; no reconstruction."""
import json
from pathlib import Path
from signalforge.runtime.storage_governance_v100 import NativeFile, canonical, digest, process_identity, require, safe_path, sha
from signalforge.runtime.storage_governed_extent_writer_v100 import MODE
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base
from tools.workflow.historical_replay.production_configuration_qualification_v100 import qualification

REPAIR=base.ROOT/'artifacts/current_run/538_repair_batch_lifecycle_inject_v100'
REPAIR_SHA='2d155ca717afc546b0491d53a82706c4e3e6c058a62aa2186d39d7555b86f416'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def verify_failed_source(path,g,selection):
    path=safe_path(Path(path).absolute(),base.ROOT/'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches')
    envelope=read(path);m=envelope['manifest'];plan=m['plan'];date=selection['decision_date']
    require(envelope['sha256']==digest(m) and m['plan_sha256']==digest(plan) and
        plan['permit_sha256']==digest(plan['permit']), 'FAILED_SOURCE_MANIFEST_CONFLICT')
    require(sha(REPAIR/'package_manifest_v100.json')==REPAIR_SHA, 'ACCEPTED_CALLBACK_REPAIR_CHANGED')
    pkg=read(REPAIR/'package_manifest_v100.json');prior=REPAIR/'preservation_before.json'
    require(sha(prior)==pkg['evidence'][str(prior.relative_to(base.ROOT))], 'FAILED_SOURCE_REPAIR_EVIDENCE_CHANGED')
    repaired=read(prior)
    require(m['lease']==repaired['lease_id'] and plan['permit']['controller_sha256']==repaired['original_controller_sha256'],
        'FAILED_SOURCE_NOT_COVERED_BY_CALLBACK_REPAIR')
    require(m['phase']=='FAILED_BLOCKED' and date==m['active_date'] and not m['completed'] and
        m['failure']['type']=='TypeError' and "required keyword-only argument: 'inject'" in m['failure']['detail'],
        'FAILED_SOURCE_NOT_ACCEPTANCE_INTERFACE_FAILURE')
    l=g.snapshot()['leases'][m['lease']]
    require(l['status']=='FAILED_BLOCKED' and l['active_date'] is None and l['publication'] is None and
        l['permit']==plan['permit'] and l['permit_sha256']==plan['permit_sha256'] and
        l['owned_root']==plan['owned_root'] and date not in l['accounting'], 'FAILED_SOURCE_LEASE_CONFLICT')
    require(all(process_identity(p['pid'])!=p for p in [l['owner'],*l['workers']]), 'FAILED_SOURCE_WRITER_STILL_ALIVE')
    require(l['permit']['manifest_sha256']==base.MANIFEST_SHA and l['permit']['call_inputs_sha256']==base.CALLS_SHA and
        l['permit']['policy_sha256']==g.policy.sha256 and l['permit']['execution_mode']==MODE,
        'FAILED_SOURCE_CONTRACT_CHANGED')
    for name,value in plan['source_pins'].items():require(sha(base.ROOT/name)==value, 'FAILED_SOURCE_PRODUCER_CHANGED')
    require(not (Path(l['owned_root'])/'recovery_ledger_v100.json').exists(), 'FAILED_SOURCE_ALREADY_CHECKPOINTED')
    attempt=safe_path(Path(l['owned_root'])/'.work'/date/l['dates'][date]['attempt_id'],l['owned_root'])
    marker=attempt/'worker_result_production_v100.json';record=read(marker);result=record['result']
    require(record['decision_date']==date and record['core_sha256']==base.CORE_SHA and
        record['manifest_sha256']==base.MANIFEST_SHA and record['execution_mode']==MODE and
        record['second_replay_executed'] is False and record['batch_inventory']==plan['permit']['batch_inventory'],
        'FAILED_SOURCE_WORKER_BINDING_CHANGED')
    require(result['decision_date']==date and result['classification']=='EXACT_HISTORICAL_PARITY' and result['replay']==1 and
        all(result[k] is True for k in ('stage12_exact_parity','stage13_exact_parity','candidate_identity_parity','historical_ordering_parity')),
        'FAILED_SOURCE_PARITY_UNPROVEN')
    b=selection['binding'];a=selection['historical_manifest_record']
    require(result['producer_configuration_group']==b['producer_configuration_group'] and
        result['stage06_source_sha256']==b['stage06_source_sha256'] and result['stage13_source_sha256']==b['stage13_source_sha256'],
        'FAILED_SOURCE_CONFIGURATION_CHANGED')
    require(result['stage12_statistics']['row_count']==a['expected_stage12_row_count'] and
        result['stage12_statistics']['distinct_candidate_count']==a['expected_stage12_candidate_count'] and
        result['stage13_statistics']['retained_row_count']==a['expected_stage13_row_count'], 'FAILED_SOURCE_COUNTS_CHANGED')
    first=attempt/'replay_1'/date
    require(base.FULL_CHAIN<={p.name for p in first.iterdir() if p.is_file()} and not (attempt/'replay_2').exists(),
        'FAILED_SOURCE_FULL_CHAIN_REQUIRED')
    expected=qualification(date)
    require(record['payload_hashes']==expected=={p.name:sha(p) for p in first.iterdir() if p.suffix=='.jsonl'},
        'FAILED_SOURCE_PAYLOAD_DIVERGENCE')
    files=[]
    for p in sorted(attempt.rglob('*')):
        if not p.is_file():continue
        safe_path(p,l['owned_root']);aid=g.find_artifact(m['lease'],p);art=l['artifacts'][aid]
        require(art['date']==date and art['attempt_id']==l['dates'][date]['attempt_id'] and
            art['run_id']==art['retention_owner']==l['run_id'] and not art['deleted'] and
            art['hash_state']=='SEALED_EXACT' and not art['pending_allocation'] and
            (not art.get('extent_intent') or art['extent_intent']['state']=='CONFIRMED') and
            art['producer']['sha256']==base.CORE_SHA and art['producer']['configuration_sha256']==l['permit']['binding_sha256'] and
            sha(p)==art['stored_sha256'], 'FAILED_SOURCE_ARTIFACT_NOT_VERIFIED')
        with NativeFile(p,l['owned_root']) as native:
            require(native.info['link_count']==1 and native.info['file_id']==art['file_id'] and native.info['logical_bytes']==art['logical_bytes'] and
                native.info['allocated_bytes']==art['allocated_bytes'], 'FAILED_SOURCE_NATIVE_IDENTITY_CHANGED')
        tail=art.get('tail_release_intent')
        require(not tail or (tail['file_id']==art['file_id'] and art['allocated_bytes']<=tail['target']),
            'FAILED_SOURCE_TAIL_RELEASE_UNSETTLED')
        files.append({'relative_path':p.relative_to(attempt).as_posix(),'sha256':art['stored_sha256'],
                      'bytes':p.stat().st_size,'artifact_id':aid})
    require(files and sum(f['bytes'] for f in files)<5*1024**3, 'FAILED_SOURCE_IMPORT_CAP')
    return {'manifest_path':str(path),'manifest_sha256':sha(path),'source_lease':m['lease'],
        'source_lease_sha256':digest(l),'source_attempt':str(attempt),'decision_date':date,
        'selection_sha256':digest(selection),'worker_sha256':sha(marker),'files':files,
        'copy_bytes':sum(f['bytes'] for f in files),'batch_inventory':record['batch_inventory'],
        'publication_required':True,'source_accepted':False,'source_reservation_release_authorized':False}


def import_owned_copy(life,source):
    """Existing native writers own every new byte; source ownership never changes."""
    l=life.g.snapshot()['leases'][life.lease];date=l['active_date']
    require(date==source['decision_date'] and len(l['permit']['dates'])==1 and
        l['permit']['failed_worker_source']==source, 'LINKED_IMPORT_PERMIT_REQUIRED')
    attempt=life.root/'.work'/date/l['dates'][date]['attempt_id']
    life.g.governed_mkdir(life.lease,attempt)
    for item in source['files']:
        src=safe_path(Path(source['source_attempt'])/item['relative_path'],source['source_attempt'])
        dst=safe_path(attempt/item['relative_path'],attempt)
        require(sha(src)==item['sha256'] and src.stat().st_size==item['bytes'], 'FAILED_SOURCE_CHANGED_BEFORE_COPY')
        life.g.governed_mkdir(life.lease,dst.parent)
        cap=max(4096,((item['bytes']+4095)//4096)*4096)
        aid=life.declare(dst,cap=cap,phase_role='RAW_REPLAY' if dst.parent.name==date else 'EVIDENCE')
        with src.open('rb') as reader,life.g.governed_open(life.lease,aid) as writer:
            for chunk in iter(lambda:reader.read(1024**2),b''):writer.write(chunk)
        require(sha(dst)==sha(src)==item['sha256'], 'LINKED_IMPORT_HASH_MISMATCH')
    provenance=canonical({
        'source':source,'new_run_id':l['run_id'],'new_attempt_id':l['dates'][date]['attempt_id'],
        'historical_reconstruction_executed':False,'second_replay_executed':False})
    aid=life.declare(attempt/'failed_worker_import_provenance_v100.json',cap=1024**2,phase_role='EVIDENCE')
    with life.g.governed_open(life.lease,aid) as writer:writer.write(provenance)
    return attempt


def verify_imported_copy(life,attempt,source):
    l=life.g.snapshot()['leases'][life.lease];date=l['active_date'];attempt=Path(attempt)
    require(attempt==life.root/'.work'/date/l['dates'][date]['attempt_id'] and
        l['permit']['failed_worker_source']==source, 'LINKED_IMPORT_SCOPE_CHANGED')
    provenance=attempt/'failed_worker_import_provenance_v100.json'
    require(provenance.exists(), 'LINKED_IMPORT_INCOMPLETE')
    require(read(provenance)=={'source':source,'new_run_id':l['run_id'],
        'new_attempt_id':l['dates'][date]['attempt_id'],'historical_reconstruction_executed':False,
        'second_replay_executed':False}, 'LINKED_IMPORT_PROVENANCE_CHANGED')
    for item in [*source['files'],{'relative_path':provenance.name,'sha256':sha(provenance)}]:
        p=safe_path(attempt/item['relative_path'],attempt)
        a=life.g.artifact(life.lease,life.g.find_artifact(life.lease,p))
        require(a['date']==date and a['attempt_id']==l['dates'][date]['attempt_id'] and
            a['run_id']==a['retention_owner']==l['run_id'] and not a['deleted'] and
            a['hash_state']=='SEALED_EXACT' and sha(p)==a['stored_sha256']==item['sha256'],
            'LINKED_IMPORT_NOT_SEALED_OWNED_COPY')
