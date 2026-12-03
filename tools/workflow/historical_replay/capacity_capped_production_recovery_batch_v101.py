"""Finite capacity-capped orchestration over the accepted production lifecycle.

Preflight performs no recovery or reservation. Execution requires the exact plan
hash. Qualification, engines, storage policy, codec, publication and cleanup
remain owned by the accepted implementations. Partial failures are retained.
"""
from __future__ import annotations
import argparse
from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import traceback
import types

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT/'src')]
sys.dont_write_bytecode = True
from signalforge.runtime.storage_governance_v100 import (
    GIB, NativeFile, RetentionClass as RC, canonical, digest, durable_replace,
    process_identity, require, safe_path, sha,
)
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance, MODE, EXTENT
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance
from tools.workflow.historical_replay.production_configuration_qualification_v100 import (
    ConfigurationQualifiedRecoveryLifecycle as QualifiedRecoveryLifecycle,
)
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import (
    QUALIFICATION, QUALIFICATION_SHA, ProductionRecoveryLifecycle,
)
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v109 as release_sources
release_qualification = release_sources.qualification
from tools.workflow.historical_replay import validate_production_recovery_execution_mode_v100 as validated
from tools.workflow.historical_replay import validate_two_group_storage_governed_recovery_canary_v100 as readers
from tools.workflow.historical_replay.sealed_failed_worker_reuse_v100 import verify_failed_source, import_owned_copy, verify_imported_copy
from tools.workflow.historical_replay.production_immutable_reference_receipt_v100 import ImmutableReferenceQualifiedLifecycle
class ReleaseQualifiedImmutableReferenceLifecycle(ImmutableReferenceQualifiedLifecycle):
    validate_receipt = release_sources.rebind_receipt_validation(
        ImmutableReferenceQualifiedLifecycle.validate_receipt)

DateOwnedScratchRecoveryLifecycle=ReleaseQualifiedImmutableReferenceLifecycle

GATE = 'IMPLEMENT_MINIMUM_CAPACITY_CAPPED_PRODUCTION_RECOVERY_BATCH_V101'
OUT = ROOT/'artifacts/current_run/537_capacity_capped_production_recovery_batch_v101'
PREDECESSOR = ROOT/'artifacts/current_run/535_repair_per_date_scratch_release_v100'
PREDECESSOR_SHA = 'a3967ec1ecfeca404d66a4298461c4cadea4549820d44030e641c964d71a6027'
PEAK_CAP, RETAINED_CAP, DATE_CAP, MAX_DATES = 12*GIB, 2*GIB, 10*GIB, 8
ADAPTER = ROOT/'tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py'
RESOLVER = ROOT/'tools/workflow/historical_replay/production_configuration_qualification_v100.py'
RELEASE_RESOLVER = ROOT/'tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v109.py'
REGISTRY_SUCCESSOR = ROOT/'tools/workflow/governance/signalforge_admin_registry_successor_v105.py'
CERTIFICATE_RESOLVER = ROOT/'tools/workflow/historical_replay/sustain103_inherited_certificate_resolution_candidate_v100.py'
REUSE_HELPER = ROOT/'tools/workflow/historical_replay/sealed_failed_worker_reuse_v100.py'
RECEIPT_ADAPTER = ROOT/'tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py'
PHASE_CAPS = {'RAW_REPLAY':5*GIB, 'ARCHIVE_STAGING':GIB, 'DECODED':3*GIB, 'EVIDENCE':GIB}
_PREDECESSOR_PREFLIGHT_SCOPE = ContextVar('predecessor_preflight_scope', default=None)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save_manifest(path, value, *, free_provider=None):
    """Small control metadata uses the accepted durable replacement primitive."""
    path = Path(path).absolute()
    require(len(canonical(value)) < 1024**2, 'BATCH_MANIFEST_CONTROL_CAP')
    free = free_provider() if free_provider else shutil.disk_usage(ROOT).free
    require(free >= 75*GIB + 2*1024**2, 'NO_SAFE_BATCH_CONTROL_CAPACITY')
    safe_path(path, path.parent)
    raw = canonical({'manifest':value, 'sha256':digest(value)}) + b'\n'
    if path.exists() and path.read_bytes()==raw:return
    temporary = path.with_name(path.name+'.tmp_'+str(os.getpid()))
    # A stale temp is evidence, not an overwrite target.
    require(not temporary.exists(), 'STALE_CONTROL_TEMP_REQUIRES_REVIEW')
    with temporary.open('xb') as f:
        f.write(raw); f.flush(); os.fsync(f.fileno())
    durable_replace(temporary, path)


def load_manifest(path):
    e = read(path)
    require(e['sha256'] == digest(e['manifest']), 'BATCH_MANIFEST_HASH_CONFLICT')
    m = e['manifest']
    require(m['plan_sha256'] == digest(m['plan']), 'BATCH_PLAN_CHANGED')
    return m


def choose_dates(rows, accepted, limit):
    require(type(limit) is int and 1 <= limit <= MAX_DATES, 'EXPLICIT_BOUNDED_DATE_LIMIT_REQUIRED')
    dates = [r['decision_date'] for r in rows]
    require(len(dates) == len(set(dates)), 'DUPLICATE_FROZEN_DATE')
    return sorted(set(dates) - set(accepted))[:limit]


def capacity_evidence(g, *, admitting=True):
    s = g.snapshot()
    required = g._required(s, extra=PEAK_CAP+g.policy.stop_budget if admitting else 0)
    return {'available_bytes':g._free(), 'required_free_bytes':required,
            'capacity_passed':g._free() >= required, 'peak_reservation_bytes':PEAK_CAP,
            'retained_cap_bytes':RETAINED_CAP, 'date_cap_bytes':DATE_CAP,
            'hard_floor_bytes':g.policy.hard_floor, 'reserve_bytes':g.policy.reserve,
            'margin_bytes':g.policy.margin, 'control_allowance_bytes':g.policy.control_allowance,
            'new_stop_budget_bytes':g.policy.stop_budget,
            'held_reservations_bytes':g._required(s)-g.policy.hard_floor-g.policy.reserve-g.policy.margin-g.policy.control_allowance,
            'open_lease_count':sum(l['status'] != 'CLOSED' for l in s['leases'].values())}


def _effective_predecessor_pin(name, expected, *, registry_root=None,
                               batch_id=None, max_dates=None, lease_id=None):
    """Resolve only exact, accepted predecessor source transitions.

    The June 27 controller transition remains independently date/batch scoped.
    Gate 536 and Gate 547 predecessor identities are accepted only for this
    one-date preflight and remain labeled with their original authority. They
    never change the 73 historical source bindings or authorize a lease.
    """
    path = (ROOT/name).resolve()
    require(ROOT.resolve() in path.parents and not path.is_symlink() and path.is_file(),
            'ACCEPTED_IMPLEMENTATION_MISSING:'+name)
    actual = sha(path)
    if actual == expected:
        return expected, None
    require(lease_id is None, 'PREDECESSOR_SOURCE_TRANSITION_PREFLIGHT_ONLY')
    controller = 'tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py'
    mapping = release_sources.effective_source_map(
        registry_root=registry_root or ROOT/'workflow/governance/decision_registry_v100',
        repo=ROOT, source_root=ROOT)
    require(mapping.get('effective_map_sha256') == release_sources.BASE_EFFECTIVE_SOURCE_MAP_SHA256 and
            mapping.get('production_authority_granted') is False,
            'QUALIFIED_PREDECESSOR_SOURCE_MAP_INVALID')
    normalized = name.replace('\\','/')
    if normalized == controller:
        require(expected == qualified_successor_sources.OLD_CONTROLLER_SHA256,
                'ACCEPTED_IMPLEMENTATION_CHANGED:'+name)
        transition = mapping.get('retirement_preflight_source_transition', {})
        require(transition.get('source_path') == controller and
                transition.get('historical_sha256') == expected and
                transition.get('effective_sha256') == actual and
                transition.get('date_scope') == ['2023-06-27'] and
                transition.get('batch_id') == 'sustain103-june27-canary' and
                transition.get('max_dates') == 1 and
                transition.get('production_authority_granted') is False,
                'RETIREMENT_PREFLIGHT_SOURCE_TRANSITION_MISMATCH')
        return actual, transition

    scope = _PREDECESSOR_PREFLIGHT_SCOPE.get() or {}
    if batch_id is not None or max_dates is not None:
        scope = {'batch_id': batch_id, 'max_dates': max_dates}
    require(scope == {'batch_id': 'sustain103-june27-canary', 'max_dates': 1},
            'QUALIFIED_PREDECESSOR_TRANSITION_SCOPE_INVALID')
    allowed = {
        'src/signalforge/runtime/storage_governance_v100.py':
            'GATE547_EXACT_STORAGE_AMENDMENT',
        'tests/test_production_recovery_execution_v100.py':
            'GATE536_QUALIFICATION_TEST_DEPENDENCY_ONLY',
    }
    authority = allowed.get(normalized)
    require(authority is not None, 'ACCEPTED_IMPLEMENTATION_CHANGED:'+name)
    entries = [row for row in mapping.get('effective_entries', [])
               if row.get('path', '').replace('\\','/') == normalized]
    require(len(entries) == 1 and entries[0].get('historical_sha256') == expected and
            entries[0].get('effective_sha256') == actual and
            entries[0].get('authority') == authority,
            'QUALIFIED_PREDECESSOR_SOURCE_TRANSITION_MISMATCH:'+name)
    # Keep the Gate 536 test identity explicitly test-only. This record is
    # evidence for predecessor pin verification, not production-code authority.
    transition = {
        'source_path': normalized,
        'historical_sha256': expected,
        'effective_sha256': actual,
        'authority': authority,
        'effective_source_map_sha256': mapping['effective_map_sha256'],
        'date_scope': ['2023-06-27'],
        'batch_id': 'sustain103-june27-canary',
        'max_dates': 1,
        'production_authority_granted': False,
        'application_scope': 'PREDECESSOR_PIN_VERIFICATION_ONLY',
    }
    return actual, transition


def verify_predecessor(*, registry_root=None, batch_id=None, max_dates=None,
                       lease_id=None):
    package_path = PREDECESSOR/'package_manifest_verified_v100.json'
    require(sha(package_path) == PREDECESSOR_SHA, 'ACCEPTED_REPAIR_PACKAGE_CHANGED')
    package = read(package_path)
    source_transition = None
    predecessor_transitions = {}
    scope = _PREDECESSOR_PREFLIGHT_SCOPE.get() or {}
    if batch_id is not None or max_dates is not None:
        scope = {'batch_id': batch_id, 'max_dates': max_dates}
    require(lease_id is None, 'PREDECESSOR_SOURCE_TRANSITION_PREFLIGHT_ONLY')
    def check(name, expected):
        nonlocal source_transition
        effective, transition = _effective_predecessor_pin(
            name, expected, registry_root=registry_root,
            batch_id=scope.get('batch_id'), max_dates=scope.get('max_dates'),
            lease_id=lease_id)
        if transition is not None:
            if transition.get('source_path') == 'tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py':
                require(source_transition in (None, transition), 'CONFLICTING_CONTROLLER_SOURCE_TRANSITIONS')
                source_transition = transition
            else:
                key = transition.get('source_path')
                require(isinstance(key, str) and
                        predecessor_transitions.get(key, transition) == transition,
                        'CONFLICTING_PREDECESSOR_SOURCE_TRANSITIONS')
                predecessor_transitions[key] = transition
        return effective
    for group in ('sources','evidence'):
        for name, value in package[group].items():
            check(name, value)
    result = read(PREDECESSOR/'repair_verification_report_v100.json')
    require(result['is_ready'] and result['verified_scratch_release'] and result['protected_authorities_unchanged'],
            'ACCEPTED_REPAIR_REQUIRED')
    require(sha(base.DESIGN/'bulk_recovery_manifest_v100.jsonl') == base.MANIFEST_SHA and
            sha(base.DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl') == base.CALLS_SHA, 'FROZEN_AUTHORITY_CHANGED')
    # Bind all existing source owners without repeating a repository inventory.
    inv = read(PREDECESSOR/'batch_authority_inventory.json')['protected_hashes']
    pins = {n:v for n,v in inv.items() if n.startswith(('src\\','src/','tools\\workflow\\historical_replay\\','tools/workflow/historical_replay/')) and n.endswith('.py')}
    pins.update(package['sources'])
    for name,value in list(pins.items()):pins[name]=check(name,value)
    pins[RESOLVER.relative_to(ROOT).as_posix()] = sha(RESOLVER)
    pins[RELEASE_RESOLVER.relative_to(ROOT).as_posix()] = sha(RELEASE_RESOLVER)
    pins[RECEIPT_ADAPTER.relative_to(ROOT).as_posix()] = sha(RECEIPT_ADAPTER)
    pins[REGISTRY_SUCCESSOR.relative_to(ROOT).as_posix()] = sha(REGISTRY_SUCCESSOR)
    pins[CERTIFICATE_RESOLVER.relative_to(ROOT).as_posix()] = sha(CERTIFICATE_RESOLVER)
    current_controller = Path(__file__).resolve()
    pins[current_controller.relative_to(ROOT).as_posix()] = sha(current_controller)
    effective_map_sha256 = None
    if scope == {'batch_id':'sustain103-june27-canary', 'max_dates':1}:
        mapping = release_sources.effective_source_map(
            registry_root=registry_root or ROOT/'workflow/governance/decision_registry_v100',
            repo=ROOT, source_root=ROOT)
        release_sources.bind_qualification_context(
            mapping, registry_root=registry_root or ROOT/'workflow/governance/decision_registry_v100',
            repo=ROOT, source_root=ROOT, batch_id='sustain103-june27-canary', max_dates=1)
        accepted_controller_transition = mapping.get('retirement_preflight_source_transition', {})
        require(accepted_controller_transition.get('source_path') ==
                'tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v101.py' and
                accepted_controller_transition.get('effective_sha256') == sha(Path(__file__)) and
                accepted_controller_transition.get('date_scope') == ['2023-06-27'] and
                accepted_controller_transition.get('batch_id') == 'sustain103-june27-canary' and
                accepted_controller_transition.get('max_dates') == 1 and
                accepted_controller_transition.get('production_authority_granted') is False,
                'RETIREMENT_PREFLIGHT_CONTROLLER_TRANSITION_MISMATCH')
        require(source_transition in (None, accepted_controller_transition),
                'CONFLICTING_CONTROLLER_SOURCE_TRANSITIONS')
        source_transition = accepted_controller_transition
        effective_map_sha256 = mapping['effective_map_sha256']
        release_sources_inventory = mapping.get('successor_release_source_map', {}).get('runtime_sources', {})
        require(isinstance(release_sources_inventory, dict) and bool(release_sources_inventory),
                'SUCCESSOR_RELEASE_RUNTIME_INVENTORY_MISSING')
        for name, value in release_sources_inventory.items():
            require(isinstance(name, str) and isinstance(value, str) and len(value) == 64,
                    'SUCCESSOR_RELEASE_RUNTIME_INVENTORY_INVALID')
            pins[name] = value
    reference = {'path':str(PREDECESSOR/'batch_authority_inventory.json'),
                 'sha256':sha(PREDECESSOR/'batch_authority_inventory.json'),
                 'successor_source_transition':source_transition,
                 'effective_source_map_sha256':effective_map_sha256,
                 'qualified_predecessor_source_transitions':[
                     predecessor_transitions[key] for key in sorted(predecessor_transitions)]}
    return reference, pins


def frozen_rows():
    with (base.DESIGN/'frozen_reconstruction_call_inputs_v100.jsonl').open(encoding='utf-8-sig') as f:
        rows = [json.loads(line) for line in f]
    require(len(rows)==1254 and len({r['decision_date'] for r in rows})==1254, 'FROZEN_RECONSTRUCTION_COUNT_CHANGED')
    return rows


def verified_accepted_dates(rows, g):
    """Only physically available, hash-proven accepted evidence excludes dates."""
    by_date = {r['decision_date']:r for r in rows}; accepted = {}
    package = read(QUALIFICATION/'package_manifest_v102.json'); claim = package.pop('package_sha256')
    require(digest(package)==claim==QUALIFICATION_SHA, 'ACCEPTED_CANARY_PACKAGE_CHANGED')
    results_path = QUALIFICATION/'per_date_results_v102.json'
    require(sha(results_path)==package['evidence_files'][str(results_path.relative_to(ROOT)).replace('\\','/')],
            'ACCEPTED_CANARY_RESULTS_CHANGED')
    results = read(results_path)
    checks_path = QUALIFICATION/'deterministic_replay_checks_v102.json'
    require(checks_path.is_file() and
            sha(checks_path)==package['evidence_files'][str(checks_path.relative_to(ROOT)).replace('\\','/')],
            'ACCEPTED_CANARY_DETERMINISM_EVIDENCE_CHANGED')
    checks = read(checks_path)
    for date in sorted(by_date):
        records = [x for x in results if x['decision_date']==date]
        if not records:continue
        require(len(records)==2 and {x.get('replay') for x in records}=={1,2} and
                all(x['classification']=='EXACT_HISTORICAL_PARITY' and
                    x.get('candidate_identity_parity') is True and
                    x.get('stage02_authority_verified') is True and
                    x.get('stage12_execution_success') is True and x.get('stage12_exact_parity') is True and
                    x.get('stage13_execution_success') is True and x.get('stage13_exact_parity') is True
                    for x in records), 'ACCEPTED_CANARY_PARITY_CONFLICT')
        proof_rows = [x for x in checks if x.get('decision_date')==date]
        require(len(proof_rows)==1 and proof_rows[0].get('deterministic') is True,
                'ACCEPTED_CANARY_DETERMINISM_PROOF_MISSING')
        expected = proof_rows[0].get('payload_file_sha256_replay1')
        replay2 = proof_rows[0].get('payload_file_sha256_replay2')
        require(isinstance(expected,dict) and bool(expected) and expected==replay2 and
                all(isinstance(name,str) and Path(name).name==name and
                    isinstance(value,str) and re.fullmatch(r'[0-9a-f]{64}',value)
                    for name,value in expected.items()), 'ACCEPTED_CANARY_PAYLOAD_HASH_MAP_INVALID')
        require(expected.get('valuation_stage08_12.jsonl')==records[0].get('expected_stage12_sha256')==
                records[1].get('expected_stage12_sha256') and
                expected.get('pareto_dispositions.jsonl')==records[0].get('expected_stage13_sha256')==
                records[1].get('expected_stage13_sha256'), 'ACCEPTED_CANARY_ORACLE_CONFLICT')
        folder = QUALIFICATION/'replay_1'/date
        require(all((folder/n).is_file() for n in base.FULL_CHAIN),
                'ACCEPTED_CANARY_OUTPUT_MISSING:'+date)
        for replay in (1,2):
            folder = QUALIFICATION/f'replay_{replay}'/date
            require(all((folder/n).is_file() and sha(folder/n)==value for n,value in expected.items()),
                    'ACCEPTED_DATE_PAYLOAD_CHANGED:'+date)
        oracle = by_date[date]['historical_manifest_record']
        require(expected['valuation_stage08_12.jsonl']==oracle['expected_stage12_sha256'] and
                expected['pareto_dispositions.jsonl']==oracle['expected_stage13_sha256'], 'ACCEPTED_DATE_ORACLE_CONFLICT')
        accepted[date] = {'kind':'ACCEPTED_TWO_PASS_CANARY','package_sha256':QUALIFICATION_SHA}
    # Include subsequent fully completed governed dates; pending/failed dates do not qualify.
    for lease, l in g.snapshot()['leases'].items():
        if l['permit'].get('execution_mode') != MODE:continue
        completed = [d for d,s in l['dates'].items() if s['state']=='COMPLETE_ACCEPTED' and d in by_date]
        if not completed:continue
        ledger = read(Path(l['owned_root'])/'recovery_ledger_v100.json')
        for date in completed:
            entry = ledger['dates'][date]
            require(entry['state']=='COMPLETE_ACCEPTED' and date in l['accounting'] and
                    entry['receipt_sha256']==l['accounting'][date]['receipt_sha256'], 'ACCEPTED_CHECKPOINT_CONFLICT')
            lifecycle = (DateOwnedScratchRecoveryLifecycle if l['permit'].get('immutable_receipt_adapter_sha256') else
                QualifiedRecoveryLifecycle if l['permit'].get('qualification_resolver_sha256') else ProductionRecoveryLifecycle)
            life = lifecycle(g,lease,validated.producer(l['permit']),
                selection=by_date[date],batch_inventory=l['permit']['batch_inventory'])
            require(Path(entry['bundle']).is_relative_to(Path(l['owned_root'])/'accepted'/date), 'ACCEPTED_BUNDLE_SCOPE_CONFLICT')
            require(sha(Path(entry['bundle'])/'acceptance_receipt.json')==entry['receipt_sha256'], 'ACCEPTED_RECEIPT_CHANGED')
            life.validate_receipt(entry['bundle'],date)
            require(all(a['deleted'] for a in l['artifacts'].values() if a['date']==date and a['storage_class']==RC.TEMPORARY_EXECUTION_ARTIFACT),
                    'ACCEPTED_DATE_SCRATCH_STATE_CONFLICT')
            accepted[date] = {'kind':'GOVERNED_COMPLETE_ACCEPTED','lease':lease,'receipt_sha256':entry['receipt_sha256']}
    return accepted


def preflight(batch_id, limit, g, *, from_failed_batch=None, registry_root=None):
    require(re.fullmatch(r'[A-Za-z0-9_-]{1,24}',batch_id), 'INVALID_BATCH_ID')
    token = _PREDECESSOR_PREFLIGHT_SCOPE.set({'batch_id':batch_id, 'max_dates':limit})
    try:
        reference,pins = verify_predecessor(registry_root=registry_root)
    finally:
        _PREDECESSOR_PREFLIGHT_SCOPE.reset(token)
    rows = frozen_rows()
    accepted = verified_accepted_dates(rows,g)
    dates = choose_dates(rows,accepted,limit); selected = [r for r in rows if r['decision_date'] in dates]
    if isinstance(reference, dict) and reference.get('qualified_predecessor_source_transitions'):
        require(batch_id == 'sustain103-june27-canary' and limit == 1 and
                dates == ['2023-06-27'], 'QUALIFIED_PREDECESSOR_TRANSITION_DATE_SCOPE_INVALID')
    reuse=None
    if from_failed_batch:
        require(limit==1 and len(selected)==1, 'LINKED_REUSE_SINGLE_DATE_REQUIRED')
        reuse=verify_failed_source(from_failed_batch,g,selected[0])
        require(reuse['batch_inventory']==reference, 'LINKED_REUSE_AUTHORITY_INVENTORY_CHANGED')
        pins[REUSE_HELPER.relative_to(ROOT).as_posix()]=sha(REUSE_HELPER)
    blockers = []
    for date in dates:
        try:release_qualification(date)
        except RuntimeError as e:blockers.append({'classification':'PRODUCER_CONFIGURATION_QUALIFICATION_REQUIRED','date':date,'detail':str(e)})
    cap = capacity_evidence(g)
    if not cap['capacity_passed']:blockers.append({'classification':'STORAGE_ADMISSION_DENIED'})
    if any(l['status'] not in ('CLOSED','FAILED_BLOCKED') for l in g.snapshot()['leases'].values()):
        blockers.append({'classification':'OTHER_ACTIVE_RECOVERY_PRESENT'})
    permit = {'run_id':'capacity_capped_v100_'+batch_id,'scope':'BOUNDED_BATCH','dates':dates,
        'manifest_sha256':base.MANIFEST_SHA,'call_inputs_sha256':base.CALLS_SHA,
        'binding_sha256':digest({r['decision_date']:r['binding'] for r in selected}),
        'policy_sha256':g.policy.sha256,'retained_cap':RETAINED_CAP,'date_caps':{d:DATE_CAP for d in dates},
        'phase_caps':PHASE_CAPS,'max_attempts':1,'retry_dates':[], 'expires_epoch':int(time.time())+86400,
        'known_writers':True,'execution_mode':MODE,'extent_bytes':EXTENT,'determinism_qualification_sha256':QUALIFICATION_SHA,
        'extent_writer_sha256':sha(validated.WRITER),'production_lifecycle_sha256':sha(validated.LIFECYCLE),
        'scratch_release_adapter_sha256':sha(ADAPTER),'qualification_resolver_sha256':sha(RESOLVER),
        'immutable_receipt_adapter_sha256':sha(RECEIPT_ADAPTER),
        'batch_inventory':reference,'controller_sha256':sha(Path(__file__))}
    if reuse:
        permit.update(failed_worker_source=reuse,failed_worker_import_sha256=sha(REUSE_HELPER))
    plan = {'batch_id':batch_id,'dates':dates,'limit':limit,'permit':permit,'permit_sha256':digest(permit),
        'owned_root':str(ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g536'/batch_id),
        'source_pins':pins,'predecessor_package_sha256':PREDECESSOR_SHA,'whole_history_authorized':False}
    return {'plan':plan,'plan_sha256':digest(plan),'phase':'PREFLIGHT_BLOCKED' if blockers else 'PREFLIGHT_READY',
        'selected_dates':dates,'accepted_date_count':len(accepted),'missing_date_count':len(rows)-len(accepted),
        'accepted_evidence':accepted,'capacity':cap,'blockers':blockers,'completed':{},'lease':None,
        'recovery_executed':False,'whole_history_authorized':False}


def reader_callback(capture):
    # Same accepted function/code and readers, with compact proof captured in the
    # single batch manifest instead of another per-date audit file.
    environment = dict(readers.reader_validation.__globals__)
    environment['write'] = lambda path,value:capture.update(value)
    return types.FunctionType(readers.reader_validation.__code__,environment,
                              readers.reader_validation.__name__,readers.reader_validation.__defaults__)


def worker(args):
    m=load_manifest(safe_path(Path(args.batch).absolute(),OUT/'batches'));plan=m['plan']
    require(m['lease']==args.lease and m['phase']=='RUNNING' and m['active_date']==args.date, 'WORKER_NOT_ADMITTED_BY_BATCH')
    require(plan['permit']['controller_sha256']==sha(Path(__file__)), 'CONTROLLER_CHANGED')
    # Use the same retirement-aware reader in the child process as in the
    # parent preflight/controller. The legacy reader rejects a state containing
    # failed-lease retirement receipts, even when the selected lease is new.
    g=DispositionVolumeGovernance(args.state);l=g.snapshot()['leases'][args.lease]
    require(l['permit']==plan['permit'] and l['active_date']==args.date and args.date in plan['dates'], 'WORKER_BOUNDARY_CHANGED')
    g.attach_worker(args.lease)
    selection=base.GovernedRecoveryLifecycle.frozen_selection(args.date,l['permit'])
    life=DateOwnedScratchRecoveryLifecycle(g,args.lease,validated.producer(l['permit']),selection=selection,
                                         batch_inventory=l['permit']['batch_inventory'])
    start=time.perf_counter()
    if l['permit'].get('failed_worker_source'):
        require(sha(REUSE_HELPER)==l['permit']['failed_worker_import_sha256'], 'LINKED_IMPORT_IMPLEMENTATION_CHANGED')
        source=verify_failed_source(l['permit']['failed_worker_source']['manifest_path'],g,selection)
        require(source==l['permit']['failed_worker_source'], 'LINKED_SOURCE_CHANGED')
        import_owned_copy(life,source)
    else:life.reconstruct_once()
    print('BATCH_WORKER_RESULT '+json.dumps({'wall_seconds':time.perf_counter()-start,'allocation':g.measurements,
        'source_worker_reused':bool(l['permit'].get('failed_worker_source')),
        'historical_reconstruction_executed':not bool(l['permit'].get('failed_worker_source'))}),flush=True)
    return 0


def fresh_worker(g, lease, date, manifest):
    command=[sys.executable,'-B',str(Path(__file__)),'--worker','--batch',str(manifest),
             '--state',str(g.root),'--lease',lease,'--date',date]
    p=subprocess.Popen(command,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8')
    tail='';metric={}
    for line in p.stdout:
        tail=(tail+line)[-65536:]
        if line.startswith('BATCH_WORKER_RESULT '):metric=json.loads(line.partition(' ')[2])
        else:print(line.rstrip(),flush=True)
    status=p.wait()
    require(status==0 and metric, 'HISTORICAL_WORKER_FAILED:'+str(status)+':'+tail)
    return metric


class BatchController:
    """Orchestration only. Tests inject the accepted fixture lifecycle/worker."""
    def __init__(self,g,manifest,path,*,selection_loader=None,lifecycle_factory=None,worker_runner=None,save=None):
        self.g,self.m,self.path=g,manifest,Path(path)
        self.select=selection_loader or base.GovernedRecoveryLifecycle.frozen_selection
        self.life_factory=lifecycle_factory or DateOwnedScratchRecoveryLifecycle
        self.worker_runner=worker_runner or fresh_worker
        self.save=save or (lambda m:save_manifest(self.path,m))

    def life(self,lease,date):
        l=self.g.snapshot()['leases'][lease]
        return self.life_factory(self.g,lease,validated.producer(l['permit']),selection=self.select(date,l['permit']),
                                 batch_inventory=l['permit']['batch_inventory'])

    def verify_complete(self,lease,date):
        l=self.g.snapshot()['leases'][lease];life=self.life(lease,date);cp=read(life.ledger);e=cp['dates'][date]
        require(e['state']=='COMPLETE_ACCEPTED' and date in l['accounting'] and
                e['receipt_sha256']==l['accounting'][date]['receipt_sha256'], 'COMPLETE_CHECKPOINT_CONFLICT')
        require(sha(Path(e['bundle'])/'acceptance_receipt.json')==e['receipt_sha256'], 'COMPLETE_RECEIPT_CHANGED')
        require(Path(e['bundle']).is_relative_to(life.root/'accepted'/date), 'COMPLETE_BUNDLE_SCOPE_CONFLICT')
        life.validate_receipt(e['bundle'],date)
        require(all(a['deleted'] for a in l['artifacts'].values() if a['date']==date and a['storage_class']==RC.TEMPORARY_EXECUTION_ARTIFACT),
                'COMPLETE_SCRATCH_UNRELEASED')
        return {'receipt_sha256':e['receipt_sha256'],'bundle':e['bundle'],
                'actual_retained_bytes':l['accounting'][date]['actual_retained_bytes'],
                'actual_owned_allocated_bytes':l['accounting'][date]['actual_owned_allocated_bytes']}

    def resume_published(self,lease,date):
        life=self.life(lease,date);l=self.g.snapshot()['leases'][lease]
        p=l['publication'];require(p and p['date']==date and Path(p['accepted']).exists(), 'NO_RESUMABLE_PUBLICATION')
        ledger=read(life.ledger) if life.ledger.exists() else {}
        entry=ledger.get('dates',{}).get(date,{})
        if not (p['state']=='PUBLISHED' and entry.get('state')=='COMPLETE_ACCEPTED' and
                entry.get('receipt_sha256')==p['receipt_sha256'] and date in l['accounting']):
            life.resume_publication(date)
        else:life.validate_receipt(p['accepted'],date)
        l=self.g.snapshot()['leases'][lease]
        scratch=[aid for aid,a in l['artifacts'].items() if a['date']==date and a['storage_class']==RC.TEMPORARY_EXECUTION_ARTIFACT]
        # Include committed rows too, so the strict journal's allowed set is stable.
        for aid in scratch:
            a=l['artifacts'][aid]
            self.g.record_dependency_release(lease,aid,'archive_and_reader_validation',owner=l['run_id'],
                evidence_sha256=p['receipt_sha256'],consumed_raw_sha256=a['raw_sha256'])
        life.cleanup(scratch);self.g.finish_date(lease,date)

    def execute(self,plan_sha,*,resume=False):
        plan=self.m['plan'];require(plan_sha==self.m['plan_sha256']==digest(plan), 'EXPLICIT_PLAN_HASH_REQUIRED')
        require(not self.m['blockers'] and not plan['whole_history_authorized'], 'PREFLIGHT_NOT_READY')
        require(plan['permit']['controller_sha256']==sha(Path(__file__)), 'CONTROLLER_CHANGED')
        require(plan['permit_sha256']==digest(plan['permit']), 'PERMIT_CHANGED')
        require(1<=len(plan['dates'])<=MAX_DATES and plan['dates']==sorted(set(plan['dates']))==plan['permit']['dates'], 'BOUNDED_ORDERED_PLAN_REQUIRED')
        permit=plan['permit']
        require(permit['scope']=='BOUNDED_BATCH' and permit['retained_cap']==RETAINED_CAP and
                permit['phase_caps']==PHASE_CAPS and all(v==DATE_CAP for v in permit['date_caps'].values()), 'ACCEPTED_CAPS_REQUIRED')
        for date in plan['dates']:release_qualification(date)
        for name,value in plan['source_pins'].items():require(sha(ROOT/name)==value, 'ACCEPTED_SOURCE_CHANGED')
        if permit.get('failed_worker_source'):
            require(len(plan['dates'])==1 and sha(REUSE_HELPER)==permit['failed_worker_import_sha256'], 'LINKED_IMPORT_BOUNDARY_CHANGED')
            selection=base.GovernedRecoveryLifecycle.frozen_selection(plan['dates'][0],permit)
            require(verify_failed_source(permit['failed_worker_source']['manifest_path'],self.g,selection)==permit['failed_worker_source'],
                    'LINKED_SOURCE_CHANGED')
        require(plan['permit']['expires_epoch']>time.time() or self.m['phase']=='COMPLETE', 'BATCH_PLAN_EXPIRED')
        state=self.g.snapshot();lease=self.m['lease']
        if lease is None:
            found=[key for key,l in state['leases'].items() if l['run_id']==plan['permit']['run_id']]
            require(len(found)<=1,'AMBIGUOUS_ADMISSION')
            if found:
                require(resume,'EXPLICIT_ADMISSION_RESUME_REQUIRED');lease=found[0]
                require(state['leases'][lease]['owned_root']==plan['owned_root'] and
                        state['leases'][lease]['permit_sha256']==plan['permit_sha256'],'ORPHAN_ADMISSION_BINDING_CONFLICT')
            else:
                require(all(l['status'] in ('CLOSED','FAILED_BLOCKED') for l in state['leases'].values()), 'OTHER_ACTIVE_RECOVERY_PRESENT')
                lease=self.g.admit_batch(plan['permit'],accepted_permit_sha256=plan['permit_sha256'],
                                         owned_root=plan['owned_root'],peak_cap=PEAK_CAP)
            self.m['lease']=lease;self.m['phase']='ADMITTED';self.save(self.m)
        l=self.g.snapshot()['leases'][lease]
        require(l['permit']==plan['permit'] and l['owned_root']==plan['owned_root'], 'LEASE_PLAN_CONFLICT')
        if l['status']!='CLOSED':
            require(l['status']!='FAILED_BLOCKED','FAILED_EVIDENCE_REQUIRES_SEPARATE_DISPOSITION')
            require(resume or l['owner']==process_identity(),'EXPLICIT_OWNER_RESUME_REQUIRED')
            self.g.resume_reconcile(lease,owner_identity=l['owner'],manifest_sha256=base.MANIFEST_SHA,policy_sha256=self.g.policy.sha256)
        try:
            for date in plan['dates']:
                start=time.perf_counter();l=self.g.snapshot()['leases'][lease]
                if l['dates'].get(date,{}).get('state')=='COMPLETE_ACCEPTED':
                    self.m['completed'][date]={**self.m['completed'].get(date,{}),**self.verify_complete(lease,date)};self.save(self.m);continue
                require(l['status']!='CLOSED','CLOSED_BATCH_CHECKPOINT_INCOMPLETE')
                metric={};proof={}
                if l['active_date']:
                    require(resume and l['active_date']==date,'ACTIVE_DATE_RESUME_REQUIRED')
                    if l['publication']:
                        self.resume_published(lease,date)
                    else:
                        attempt=Path(l['owned_root'])/'.work'/date/l['dates'][date]['attempt_id']
                        marker=attempt/'worker_result_production_v100.json'
                        require(marker.exists() and not (attempt.parent/('publish_'+l['dates'][date]['attempt_id'])).exists(),
                                'PARTIAL_DATE_REQUIRES_EXPLICIT_RETRY_GATE')
                        a=self.g.artifact(lease,self.g.find_artifact(lease,marker))
                        require(a['hash_state']=='SEALED_EXACT' and sha(marker)==a['stored_sha256'],'WORKER_RESUME_EVIDENCE_CHANGED')
                        self.accept_worker(lease,date,marker,proof)
                else:
                    self.g.reserve_date(lease,date)
                    self.m['phase']='RUNNING';self.m['active_date']=date;self.save(self.m)
                    metric=self.worker_runner(self.g,lease,date,self.path)
                    l=self.g.snapshot()['leases'][lease]
                    self.g.resume_reconcile(lease,owner_identity=l['owner'],manifest_sha256=base.MANIFEST_SHA,policy_sha256=self.g.policy.sha256)
                    marker=Path(l['owned_root'])/'.work'/date/l['dates'][date]['attempt_id']/'worker_result_production_v100.json'
                    self.accept_worker(lease,date,marker,proof)
                self.m['completed'][date]={**self.verify_complete(lease,date),'wall_seconds':time.perf_counter()-start,
                    'worker':metric,'reader_compatibility':proof}
                self.m['active_date']=None;self.m['recovery_executed']=True
                self.m['latest_capacity']=capacity_evidence(self.g,admitting=False);self.save(self.m)
            if self.g.snapshot()['leases'][lease]['status']!='CLOSED':self.g.close_lease(lease)
            self.m['phase']='COMPLETE';self.save(self.m)
            return self.m
        except BaseException as error:
            l=self.g.snapshot()['leases'][lease]
            if l['owner']==process_identity() and l['status'] not in ('CLOSED','FAILED_BLOCKED'):
                self.g.safe_stop(lease,{'gate':GATE,'detail':str(error)[-8192:]})
            self.m['phase']='FAILED_BLOCKED';self.m['failure']={'type':type(error).__name__,'detail':str(error)[-8192:]}
            self.save(self.m)
            raise

    def accept_worker(self,lease,date,marker,proof):
        a=self.g.artifact(lease,self.g.find_artifact(lease,marker))
        require(a['date']==date and a['hash_state']=='SEALED_EXACT' and sha(marker)==a['stored_sha256'], 'WORKER_RESULT_HASH_CONFLICT')
        record=read(marker);p=self.m['plan']['permit']
        require(record['decision_date']==date and record['execution_mode']==MODE and record['core_sha256']==base.CORE_SHA and
                record['manifest_sha256']==base.MANIFEST_SHA and record['second_replay_executed'] is False and
                record['batch_inventory']==p['batch_inventory'],'WORKER_RESULT_BOUNDARY_CONFLICT')
        # The qualified method requires this keyword. Use the accepted default
        # fault-injection hook; publication checks do not depend on its return.
        life=self.life(lease,date)
        if p.get('failed_worker_source'):verify_imported_copy(life,marker.parent,p['failed_worker_source'])
        life.accept_production_date(record['result'],marker.parent,
            reader_validator=reader_callback(proof),
            inject=ProductionRecoveryLifecycle.accept_production_date.__kwdefaults__['inject'])


def state_governance():
    with NativeFile(ROOT,ROOT,directory=True) as h:state=ROOT/'artifacts/storage_governance'/h.info['volume_id']
    require(state.exists() and (state/'admission_state_v100.json').exists(), 'EXISTING_GOVERNANCE_STATE_REQUIRED')
    return DispositionVolumeGovernance(state)


def terminal(m, failure=None):
    cap=m.get('capacity',{});ready=m.get('phase') in ('PREFLIGHT_READY','COMPLETE')
    result={'gate':GATE,'is_ready':ready,'decision':'CAPACITY_CAPPED_PRODUCTION_BATCH_'+m.get('phase','BLOCKED'),
        'blocker_count':len(m.get('blockers',[])) or (1 if failure else 0),'selected_dates':m.get('selected_dates',[]),
        'completed_dates':sorted(m.get('completed',{})),'required_free_space_gib':cap.get('required_free_bytes',0)/GIB,
        'available_free_space_gib':cap.get('available_bytes',0)/GIB,'peak_reservation_gib':12,'retained_cap_gib':2,
        'hard_floor_gib':70,'reserve_gib':5,'recovery_executed':m.get('recovery_executed',False),
        'whole_history_authorized':False,'stage14_executed':False,'performance_recomputed':False,
        'plan_sha256':m.get('plan_sha256'),'failure':failure,'blockers':m.get('blockers',[])}
    t=ROOT/'artifacts/current_run/terminal_output'
    (t/'compact_result.txt').write_text(''.join(k+': '+json.dumps(v,sort_keys=True)+'\n' for k,v in result.items()),encoding='utf-8')
    (t/'errors.txt').write_text(json.dumps(failure or m.get('blockers',[]),indent=2)+'\n' if not ready else '',encoding='utf-8')
    (t/'run_console.txt').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2),flush=True)
    return 0 if ready else 1


def main():
    p=argparse.ArgumentParser();mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--preflight',action='store_true');mode.add_argument('--execute',action='store_true');mode.add_argument('--worker',action='store_true')
    p.add_argument('--batch-id');p.add_argument('--max-dates',type=int);p.add_argument('--batch');p.add_argument('--plan-sha256')
    p.add_argument('--resume',action='store_true');p.add_argument('--state');p.add_argument('--lease');p.add_argument('--date')
    p.add_argument('--registry',type=Path,help='Registry override is restricted to nonexecuting preflight validation')
    p.add_argument('--from-failed-batch')
    args=p.parse_args()
    if args.worker:return worker(args)
    require(args.registry is None or args.preflight, 'ISOLATED_REGISTRY_PREFLIGHT_ONLY')
    m={};path=None
    try:
        g=state_governance()
        if args.preflight:
            require(args.batch_id and args.max_dates is not None,'EXPLICIT_BATCH_AND_LIMIT_REQUIRED')
            require(re.fullmatch(r'[A-Za-z0-9_-]{1,24}',args.batch_id),'INVALID_BATCH_ID')
            path=safe_path(OUT/'batches'/args.batch_id/'batch_manifest.json',OUT)
            if path.exists():
                m=load_manifest(path);require(m['plan']['limit']==args.max_dates,'EXISTING_PLAN_LIMIT_CONFLICT')
                if args.from_failed_batch:
                    require(m['plan']['permit'].get('failed_worker_source',{}).get('manifest_path')==str(Path(args.from_failed_batch).absolute()),
                            'EXISTING_LINKED_PLAN_CONFLICT')
            else:
                m=preflight(args.batch_id,args.max_dates,g,from_failed_batch=args.from_failed_batch,
                            registry_root=args.registry)
                safe_path(path.parent,OUT);path.parent.mkdir(parents=True,exist_ok=True);save_manifest(path,m)
        else:
            require(args.batch and args.plan_sha256,'EXPLICIT_BATCH_PLAN_HASH_REQUIRED')
            path=safe_path(Path(args.batch).absolute(),OUT/'batches');m=load_manifest(path)
            BatchController(g,m,path).execute(args.plan_sha256,resume=args.resume)
        return terminal(m)
    except BaseException as error:
        failure={'type':type(error).__name__,'detail':str(error)[-8192:]}
        if path and path.parent.exists():
            evidence={**failure,'traceback':traceback.format_exc()[-16384:]}
            save_manifest(path.parent/('failure_'+digest(evidence)[:12]+'.json'),{'plan':{},'plan_sha256':digest({}),**evidence})
        return terminal(m,failure)

if __name__=='__main__':raise SystemExit(main())
