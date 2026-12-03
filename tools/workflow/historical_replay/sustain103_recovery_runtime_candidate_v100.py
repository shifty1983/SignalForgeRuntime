"""Unaccepted recovery-control adapters; no canonical execution entrypoint.

Keep historical evidence status separate from current state. Bind the same
qualified lookup into all three original production method bodies. Test-only
authority does not satisfy the original non-fixture acceptance guards.
"""
from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timezone
import inspect
import json
from pathlib import Path
import types

from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as registry
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v100 as transitions
from tools.workflow.historical_replay import sustain103_inherited_certificate_resolution_candidate_v100 as certificates
from tools.workflow.historical_replay import sustain103_successor_runtime_release_resolver_v108 as accepted_certificate_context

ROOT = registry.ROOT
CONTEXT = ContextVar('sustain103_reconciliation_candidate_context', default=None)


def legacy_source_map(verified):
    registry.require(verified.get('event_integrity_verified') and len(verified['events']) >= 78,
                     'VERIFIED_HISTORY_REQUIRED')
    ns = dict(vars(transitions))
    old_registry = types.SimpleNamespace(**vars(transitions.registry))
    def prefix(root, authority=None, **kwargs):
        registry.require(Path(root).resolve() == ROOT / 'workflow/governance/decision_registry_v100',
                         'SOURCE_HISTORY_LOCATOR_INVALID')
        events = verified['events'][:18]
        return {'event_count':18,'head_sha256':events[-1]['record_sha256'],
                'events':events,'pending_write_count':0}
    old_registry.verify_registry = prefix
    ns['registry'] = old_registry
    for name, fn in vars(transitions).items():
        if inspect.isfunction(fn) and fn.__module__ == transitions.__name__:
            clone = types.FunctionType(fn.__code__, ns, fn.__name__, fn.__defaults__, fn.__closure__)
            clone.__kwdefaults__ = fn.__kwdefaults__
            ns[name] = clone
    mapping = ns['effective_source_map']()
    registry.require(mapping['effective_map_sha256'] == registry.v102.EFFECTIVE_SOURCE_MAP_SHA256,
                     'HISTORICAL_SOURCE_MAP_CHANGED')
    return mapping


def bind_source_context(registry_path, *, root):
    verified = registry.verify_registry(registry_path, root=root)
    registry.require(verified['forward_source_qualified'], 'FORWARD_SOURCE_QUALIFICATION_REQUIRED')
    sources = verified['decisions'][1]['scope']['runtime_sources']
    for module in (registry, __import__(__name__, fromlist=['ROOT'])):
        relative = Path(module.__file__).resolve().relative_to(ROOT).as_posix()
        registry.require(sources.get(relative) == registry.sha(module.__file__), 'CANDIDATE_SOURCE_NOT_QUALIFIED')
    mapping = legacy_source_map(verified)
    accepted_certificate_context._QUALIFICATION_CONTEXT.set((mapping, ROOT, ROOT))
    CONTEXT.set({'registry_path':Path(registry_path), 'root':Path(root), 'mapping':mapping,
                 'head':verified['head_sha256'], 'sources':sources})
    return verified


def qualification(date):
    bound = CONTEXT.get()
    registry.require(bound is not None and date == registry.DATE, 'QUALIFIED_SINGLE_DATE_CONTEXT_REQUIRED')
    current = registry.verify_registry(bound['registry_path'], root=bound['root'])
    registry.require(current['head_sha256'] == bound['head'], 'QUALIFICATION_CONTEXT_STALE')
    for relative, expected in bound['sources'].items():
        registry.require(registry.sha(ROOT / relative) == expected, 'QUALIFIED_SOURCE_CHANGED:' + relative)
    return certificates.qualification(date)


def bind_lifecycle(qualified_lookup=qualification):
    """Change lookup dependencies only; original method code/guards survive."""
    methods = {}
    for name in ('reconstruct_once', 'accept_production_date', 'validate_receipt'):
        original = getattr(batch.DateOwnedScratchRecoveryLifecycle, name)
        namespace = dict(original.__globals__)
        namespace['qualification'] = qualified_lookup
        method = types.FunctionType(original.__code__, namespace, original.__name__,
                                    original.__defaults__, original.__closure__)
        method.__kwdefaults__ = original.__kwdefaults__
        methods[name] = method
    return type('ReconciledQualificationLifecycle', (batch.DateOwnedScratchRecoveryLifecycle,), methods)


def capture_observation(source, *, root):
    """Store present bytes as present evidence. Never claim the historical hash."""
    root = registry.fixture_root(root)
    source = Path(source).resolve()
    raw = source.read_bytes()
    envelope = json.loads(raw)
    registry.require(envelope['sha256'] == registry.digest(envelope['state']), 'OPERATIONAL_STATE_DIGEST_INVALID')
    state = envelope['state']
    payload = root / 'observation' / (registry.sha(source) + '.json')
    registry.publish(payload, raw)
    record = {'format':'PROSPECTIVE_POST_FAILURE_OBSERVATION_V100',
              'original_path':str(source), 'payload_path':str(payload),
              'payload_sha256':registry.sha(payload), 'state_generation':state['generation'],
              'observed_at_utc':datetime.now(timezone.utc).isoformat(),
              'historical_payload_verified':False, 'historical_expected_sha256':registry.GAP_SHA,
              'protected_leases':{k:registry.digest(state['leases'][k]) for k in
                                  (registry.OLD_LEASE,registry.USED_LEASE)}, 'record_sha256':None}
    record['record_sha256']=registry.digest(record)
    target = root / 'observation' / 'receipt.json'
    if target.exists():
        old = registry.read(target)
        registry.require(old.get('record_sha256') == registry.digest({**old,'record_sha256':None}) and
                         all(old.get(k) == v for k,v in record.items() if k not in ('observed_at_utc','record_sha256')),
                         'OBSERVATION_CONFLICT')
        return old
    registry.publish(target, registry.canonical(record) + b'\n')
    return record


def verify_operational_state(path, observation, *, root):
    root = registry.fixture_root(root)
    path = registry.confined(path, root)
    payload = registry.confined(observation['payload_path'], root)
    registry.require(observation == registry.read(root/'observation/receipt.json') and
                     observation.get('record_sha256') == registry.digest({**observation,'record_sha256':None}) and
                     observation.get('format') == 'PROSPECTIVE_POST_FAILURE_OBSERVATION_V100' and
                     observation.get('historical_payload_verified') is False and
                     observation.get('historical_expected_sha256') == registry.GAP_SHA and
                     registry.sha(payload) == observation['payload_sha256'] and
                     observation['payload_sha256'] != registry.GAP_SHA, 'OBSERVATION_NOT_HISTORICAL_RECOVERY')
    envelope = registry.read(path)
    state = envelope.get('state', {})
    registry.require(envelope.get('sha256') == registry.digest(state) and
                     state.get('fixture_mode') is True, 'OPERATIONAL_STATE_DIGEST_OR_MODE_INVALID')
    for lease, expected in observation['protected_leases'].items():
        registry.require(registry.digest(state.get('leases', {}).get(lease)) == expected,
                         'PROTECTED_FAILURE_CHANGED:' + lease)
    return state


def reserve_new_lineage(governance, lease_id, scope, *, observation, root):
    registry.check_lineage(scope)
    registry.require(governance.fixture_mode is True and governance.root.resolve().is_relative_to(
        registry.fixture_root(root)), 'ISOLATED_GOVERNANCE_REQUIRED')
    verify_operational_state(governance.state_path, observation, root=root)
    with governance.transaction() as state:
        lease = state['leases'][lease_id]
        p = lease['permit']
        registry.require(lease['status'] == 'ADMITTED' and not lease['dates'] and
                         p.get('exception_attempt_id') == scope['attempt_id'] and
                         p.get('lineage_sequence') == 2 and p.get('dates') == [registry.DATE] and
                         p.get('max_attempts') == 1 and p.get('retry_dates') == [] and
                         p.get('expires_epoch',0) > __import__('time').time(), 'RESERVATION_BINDING_INVALID')
        registry.require(not any(row.get('attempt_id') == scope['attempt_id'] for other in
                         state['leases'].values() for row in other.get('dates',{}).values()),
                         'EXCEPTION_ATTEMPT_ALREADY_CONSUMED')
        governance._capacity(state)
        lease['status']='RUNNING'; lease['active_date']=registry.DATE
        lease['dates'][registry.DATE]={'state':'RUNNING','attempts':1,'start_allocated':lease['allocated_bytes'],
            'attempt_id':scope['attempt_id'],'exceptional_lineage':{
                'sequence':2,'parent_attempt_ids':scope['parent_attempt_ids'],
                'kind':'OWNER_AUTHORIZED_EXCEPTIONAL_ATTEMPT'}}
        lease['publication']=None
    verify_operational_state(governance.state_path, observation, root=root)
    return scope['attempt_id']


def validate_fixture_authorization_pair(permit_path, live_path, *, plan, prefix_file, root):
    """Separate fixture records only; this function cannot authorize production."""
    root = registry.fixture_root(root)
    permit = registry.owner_record(permit_path, 'PERMIT_ISSUANCE', root)
    live = registry.owner_record(live_path, 'LIVE_PRODUCTION_CONTINUATION', root)
    bindings={'dates':[registry.DATE], 'max_dates':1,'hard_stop_before':'2023-06-28',
              'plan_sha256':registry.digest(plan),'permit_sha256':registry.digest(plan['permit']),
              'prefix_file_sha256':registry.sha(registry.confined(prefix_file, root)),
              'attempt_id':plan['permit']['exception_attempt_id']}
    for record in (permit,live):
        registry.require(all(record['scope'].get(k)==v for k,v in bindings.items()), 'OWNER_PAIR_BINDING_INVALID')
    registry.require(permit['scope'].get('permit_issuance_authorized') is True and
                     live['scope'].get('simulated_live_continuation_authorized') is True and
                     live['scope'].get('permit_issuance_decision_path')==str(Path(permit_path).resolve()) and
                     live['scope'].get('permit_issuance_decision_sha256')==registry.sha(permit_path),
                     'PERMIT_TO_LIVE_PHYSICAL_BINDING_INVALID')
    return {'fixture_only':True,'production_authority_granted':False,'bindings':bindings}


def execution_exit_code(controller_result):
    code = controller_result.get('returncode')
    registry.require(type(code) is int and 0 <= code <= 255, 'CONTROLLER_RETURN_CODE_REQUIRED')
    registry.require(code != 0 or (controller_result.get('phase') == 'COMPLETE' and
                     controller_result.get('completed_dates') == [registry.DATE]), 'DURABLE_ACCEPTANCE_REQUIRED')
    return code
