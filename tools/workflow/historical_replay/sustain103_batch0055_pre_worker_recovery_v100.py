"""Govern the exact sustain103 batch-0055 pre-worker failure and resume.

Disposition preserves the failed parent, batch, lease and attempt in an
immutable receipt, then returns that same reservation to RUNNING.  A separate
resume mode delegates to the unchanged v103 continuation and batch worker,
with a narrowly scoped hook for the reserved June 8 attempt.  No renewal
sidecar is read or extended.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
sys.dont_write_bytecode = True

from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch_api
from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
from signalforge.runtime.storage_governance_v100 import process_identity

PARENT_PLAN_SHA = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
BATCH_ID = 'sustain103_0055'
BATCH_PLAN_SHA = 'e7d3915c5d56f93830485434583d9d36363c79ad03dc6255e4f48d9dfa12140a'
LEASE_ID = '623ce0c055bd4f4887811d091716af82'
DATE = '2023-06-08'
ATTEMPT_ID = '8e8db52119d64047b6a051860a70f61c'
PARENT_FAILED_DIGEST = '87fe6f05f3df2dc3858ff976ac74e91ef407a7bef6e02456c967618a3cb5c222'
BATCH_FAILED_DIGEST = '8e9b585a8b3c0515d934156bd718d85d2a4a1e9f8319653d53770f5d833eda58'
LEASE_FAILED_DIGEST = 'e506ae438b81a56dd44320f5bf719cc98e56b0345353c663cd404d44ecd65e9a'
BATCH54_DIGEST = '3728d43367b272d043917aea1661783dedc6ec714b1d20a6024115c4dcb1dfa2'
CHECKPOINT54_DIGEST = '28b6dac5f36f8b9614b1feb4e4356be02c8bc2484679b8e8934ad90a4b28dc03'
STOP_SHA256 = '1a14142c758843eb39f5fb2f3b65293d009001287fe9a06d8d5d8861b93b12fc'
JUNE6_RECEIPT = '1e832042e45c1b8cc08bc537b400465c7b3230838721460545948030ddee934c'
JUNE7_RECEIPT = '44ae4d4c53b4926d5db7d06cec583cd8ecc6313f5da457c0a358b8b93973010a'
SOURCE_COUNT = 73
CHECKPOINT_GENERATION = 8
CONTROL_BUDGET = 2 * 1024 * 1024
MAX_PENDING = 8
EVENT = 'SUSTAIN103_BATCH0055_PREWORKER_DISPOSITIONED'
FORMAT = 'SUSTAIN103_BATCH0055_PREWORKER_DISPOSITION_V100'

OUT = ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100'
PARENT_MANIFEST = OUT / 'continuations/sustain103/run_manifest.json'
BATCH_MANIFEST = OUT / 'batches/sustain103_0055/batch_manifest.json'
BATCH54_MANIFEST = OUT / 'batches/sustain103_0054/batch_manifest.json'
STATE_ROOT = ROOT / 'artifacts/storage_governance/3638523009'
STATE_FILE = STATE_ROOT / 'admission_state_v100.json'
STOP_PATH = STATE_ROOT / 'stop_623ce0c0_0d25a3d7.json'
CHECKPOINT54 = ROOT / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0054/recovery_ledger_v100.json'
CHECKPOINT55 = ROOT / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0055/recovery_ledger_v100.json'
DISPOSITION_DIR = STATE_ROOT / 'failed_continuation_dispositions'
DISPOSITION_PATH = DISPOSITION_DIR / ('sustain103_0055_2023-06-08_' + ATTEMPT_ID + '.json')
TERMINAL_DIR = ROOT / 'artifacts/current_run/terminal_output'


class RecoveryBlocked(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise RecoveryBlocked(reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _read_manifest(path):
    envelope = read_json(path)
    require(isinstance(envelope, dict) and set(envelope) == {'manifest', 'sha256'} and
            envelope['sha256'] == digest(envelope['manifest']), 'MANIFEST_ENVELOPE_CORRUPT')
    return envelope['manifest']


def _read_state(path=STATE_FILE):
    envelope = read_json(path)
    require(isinstance(envelope, dict) and set(envelope) == {'state', 'sha256'} and
            envelope['sha256'] == digest(envelope['state']), 'GOVERNANCE_STATE_ENVELOPE_CORRUPT')
    return envelope['state']


def _verify_source_bindings(parent, child):
    parent_pins = parent.get('plan', {}).get('source_pins')
    child_pins = child.get('plan', {}).get('source_pins')
    require(isinstance(parent_pins, dict) and isinstance(child_pins, dict) and
            parent_pins == child_pins and len(parent_pins) == SOURCE_COUNT,
            'SOURCE_PIN_MAP_MISMATCH')
    for relative, expected in parent_pins.items():
        path = ROOT / relative.replace('\\', '/')
        require(path.is_file() and file_sha(path) == expected,
                'SOURCE_BINDING_CHANGED:' + relative)
    return digest(parent_pins), parent_pins


def _receipt_path():
    return DISPOSITION_PATH


def _envelope(body):
    return {'disposition': body, 'sha256': digest(body)}


def _active_attempt_paths(lease):
    owned = Path(lease['owned_root']).resolve()
    date_root = owned / '.work' / DATE
    attempt_root = date_root / ATTEMPT_ID
    return [
        date_root,
        attempt_root,
        attempt_root / 'worker_result_production_v100.json',
        date_root / ('publish_' + ATTEMPT_ID),
        owned / 'accepted' / DATE,
        owned / 'published' / DATE,
        owned / 'publication_intent' / DATE,
    ]


def _checkpoint_evidence(parent, batch54, checkpoint):
    require(digest(batch54) == BATCH54_DIGEST and batch54.get('phase') == 'COMPLETE' and
            batch54.get('plan_sha256') == '9fef88b3579e2219465eef6e1db1d9c56214afc87433baeb331441826e9e2edc',
            'BATCH0054_ACCEPTANCE_CHANGED')
    require(digest(checkpoint) == CHECKPOINT54_DIGEST and
            checkpoint.get('generation') == CHECKPOINT_GENERATION and
            len(checkpoint.get('dates', {})) == 8, 'CHECKPOINT0054_CHANGED')
    for date, expected in (('2023-06-06', JUNE6_RECEIPT), ('2023-06-07', JUNE7_RECEIPT)):
        entry = checkpoint.get('dates', {}).get(date, {})
        require(entry.get('state') == 'COMPLETE_ACCEPTED' and
                entry.get('receipt_sha256') == expected, 'ACCEPTED_CHECKPOINT_ENTRY_CHANGED:' + date)
        require(parent.get('completed', {}).get(date, {}).get('receipt_sha256') == expected and
                batch54.get('completed', {}).get(date, {}).get('receipt_sha256') == expected,
                'ACCEPTED_MANIFEST_ENTRY_CHANGED:' + date)
        receipt = Path(entry.get('bundle', '')) / 'acceptance_receipt.json'
        require(receipt.is_file() and file_sha(receipt) == expected,
                'ACCEPTED_PHYSICAL_RECEIPT_CHANGED:' + date)
    return {
        'generation': CHECKPOINT_GENERATION,
        'checkpoint_digest': digest(checkpoint),
        'batch0054_manifest_digest': digest(batch54),
        'accepted_receipts': {'2023-06-06': JUNE6_RECEIPT, '2023-06-07': JUNE7_RECEIPT},
    }


def _context(*, state=None):
    parent = _read_manifest(PARENT_MANIFEST)
    child = _read_manifest(BATCH_MANIFEST)
    batch54 = _read_manifest(BATCH54_MANIFEST)
    live_state = _read_state() if state is None else state
    lease = live_state.get('leases', {}).get(LEASE_ID)
    require(isinstance(lease, dict), 'LEASE0055_MISSING')
    checkpoint = read_json(CHECKPOINT54)
    stop = read_json(STOP_PATH)
    return {'parent': parent, 'batch': child, 'batch54': batch54,
            'state': live_state, 'lease': lease, 'checkpoint': checkpoint,
            'stop': stop}


def _verify_failed_context(context, *, owner_identity, now_epoch):
    parent, child, lease = (context[k] for k in ('parent', 'batch', 'lease'))
    require(digest(parent) == PARENT_FAILED_DIGEST and parent.get('phase') == 'FAILED_BLOCKED' and
            parent.get('plan_sha256') == PARENT_PLAN_SHA == digest(parent.get('plan')),
            'FAILED_PARENT_IDENTITY_MISMATCH')
    require(Path(parent.get('active_batch', '')).resolve() == BATCH_MANIFEST.resolve(),
            'PARENT_ACTIVE_BATCH_MISMATCH')
    blockers = parent.get('blockers', [])
    require(len(blockers) == 1 and blockers[0].get('classification') == 'RenewalBlocked' and
            blockers[0].get('detail') == 'BATCH_MANIFEST_PATH_MISMATCH',
            'PARENT_FAILURE_OUT_OF_SCOPE')

    require(digest(child) == BATCH_FAILED_DIGEST and child.get('phase') == 'FAILED_BLOCKED' and
            child.get('active_date') == DATE and child.get('lease') == LEASE_ID and
            child.get('failure') == {'detail': 'BATCH_MANIFEST_PATH_MISMATCH', 'type': 'RenewalBlocked'},
            'BATCH0055_FAILURE_OUT_OF_SCOPE')
    require(child.get('plan_sha256') == BATCH_PLAN_SHA == digest(child.get('plan')) and
            child['plan'].get('batch_id') == BATCH_ID and
            Path(child['plan'].get('owned_root', '')).resolve() ==
            (ROOT / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0055').resolve(),
            'BATCH0055_PLAN_BINDING_CHANGED')

    require(digest(lease) == LEASE_FAILED_DIGEST and lease.get('status') == 'FAILED_BLOCKED' and
            lease.get('active_date') is None and lease.get('run_id') ==
            'capacity_capped_v100_sustain103_0055', 'LEASE0055_FAILURE_OUT_OF_SCOPE')
    attempt = lease.get('dates', {}).get(DATE, {})
    require(attempt.get('state') == 'FAILED_BLOCKED' and attempt.get('attempts') == 1 and
            attempt.get('attempt_id') == ATTEMPT_ID and attempt.get('start_allocated') == 0,
            'JUNE08_ATTEMPT_BINDING_CHANGED')
    require(lease.get('workers') == [] and lease.get('artifacts') == {} and
            lease.get('directory_claims') == {} and lease.get('publication') is None and
            DATE not in lease.get('accounting', {}) and DATE not in lease.get('accepted_dates', {}),
            'JUNE08_WORKER_OR_OUTPUT_RECORD_PRESENT')
    require(lease.get('error', {}).get('detail') == 'BATCH_MANIFEST_PATH_MISMATCH' and
            lease.get('error', {}).get('gate') == batch_api.GATE,
            'LEASE_FAILURE_RECORD_CHANGED')

    owner = lease.get('owner')
    require(isinstance(owner, dict) and isinstance(owner.get('pid'), int) and
            isinstance(owner.get('start'), int), 'FAILED_OWNER_IDENTITY_MISSING')
    observed = owner_identity(owner['pid'])
    require(observed is None, 'LIVE_OR_REUSED_CONTROLLER_OWNER')
    stop = context['stop']
    require(file_sha(STOP_PATH) == STOP_SHA256 and stop.get('status') == 'FAILED_BLOCKED' and
            stop.get('run_id') == lease['run_id'] and stop.get('owner') == owner and
            stop.get('reason', {}).get('detail') == 'BATCH_MANIFEST_PATH_MISMATCH',
            'ORIGINAL_STOP_RECORD_CHANGED')

    permit = child['plan'].get('permit', {})
    require(permit == lease.get('permit') and
            digest(permit) == lease.get('permit_sha256') == child['plan'].get('permit_sha256') and
            permit.get('scope') == 'BOUNDED_BATCH' and
            permit.get('run_id') == 'capacity_capped_v100_sustain103_0055' and
            child['plan'].get('dates') == child.get('selected_dates') == permit.get('dates') and
            1 <= len(permit.get('dates', [])) <= batch_api.MAX_DATES and
            permit.get('max_attempts') == 1 and permit.get('retry_dates') == [] and
            permit.get('retained_cap') == batch_api.RETAINED_CAP and
            permit.get('phase_caps') == batch_api.PHASE_CAPS and
            set(permit.get('date_caps', {})) == set(permit.get('dates', [])) and
            all(value == batch_api.DATE_CAP for value in permit.get('date_caps', {}).values()) and
            permit.get('manifest_sha256') == batch_api.base.MANIFEST_SHA and
            permit.get('call_inputs_sha256') == batch_api.base.CALLS_SHA and
            permit.get('policy_sha256') == context['state'].get('policy_sha256') and
            permit.get('expires_epoch', 0) > now_epoch and DATE in permit.get('dates', []),
            'BATCH0055_PERMIT_INVALID_OR_EXPIRED')
    require(permit.get('controller_sha256') == batch_api.sha(Path(v103.__file__)),
            'BATCH0055_CONTROLLER_BINDING_CHANGED')
    source_digest, pins = _verify_source_bindings(parent, child)
    require(Path(parent['active_batch']).resolve() == BATCH_MANIFEST.resolve(),
            'ACTIVE_BATCH_PATH_CHANGED')

    accepted = _checkpoint_evidence(parent, context['batch54'], context['checkpoint'])
    require(DATE not in parent.get('completed', {}) and DATE not in child.get('completed', {}) and
            not CHECKPOINT55.exists(), 'JUNE08_ACCEPTANCE_OR_CHECKPOINT_PRESENT')
    owned = Path(lease['owned_root']).resolve()
    missing_paths = _active_attempt_paths(lease)
    require(all(not path.exists() for path in missing_paths), 'JUNE08_SCRATCH_OR_PUBLICATION_PRESENT')
    require(all(not any(item.get('date') == DATE for item in collection.values())
                for collection in (lease.get('artifacts', {}), lease.get('directory_claims', {}))),
            'JUNE08_ARTIFACT_OR_DIRECTORY_CLAIM_PRESENT')
    require(owned == Path(child['plan']['owned_root']).resolve(), 'OWNED_ROOT_BINDING_CHANGED')
    return {'source_bindings_sha256': source_digest, 'source_binding_count': len(pins),
            'accepted_checkpoint': accepted,
            'absence_paths': [str(path) for path in missing_paths]}


def _history_target(original, receipt_sha):
    target = json.loads(canonical(original))
    history = list(target.get('recovery_history', []))
    event = {'event': EVENT, 'date': DATE, 'attempt_id': ATTEMPT_ID,
             'receipt_sha256': receipt_sha, 'attempt_limit_changed': False}
    matches = [item for item in history if item.get('event') == EVENT and
               item.get('date') == DATE and item.get('attempt_id') == ATTEMPT_ID]
    require(not matches or matches == [event], 'CONFLICTING_DISPOSITION_HISTORY')
    if not matches:
        history.append(event)
    target['recovery_history'] = history
    return target


def _target_parent(original, receipt_sha):
    value = _history_target(original, receipt_sha)
    value['phase'] = 'RUNNING'
    value['blockers'] = []
    value.pop('failure', None)
    return value


def _target_batch(original, receipt_sha):
    value = _history_target(original, receipt_sha)
    value['phase'] = 'RUNNING'
    value['active_date'] = DATE
    value.pop('failure', None)
    return value


def _target_lease(original, receipt_sha):
    value = _history_target(original, receipt_sha)
    value['status'] = 'RUNNING'
    value['active_date'] = DATE
    value['dates'][DATE]['state'] = 'RUNNING'
    value['error'] = None
    return value


def _receipt_body(context, *, authorized_by, proof):
    protected_paths = [BATCH54_MANIFEST, CHECKPOINT54,
                       Path(context['checkpoint']['dates']['2023-06-06']['bundle']) / 'acceptance_receipt.json',
                       Path(context['checkpoint']['dates']['2023-06-07']['bundle']) / 'acceptance_receipt.json',
                       STOP_PATH]
    terminal = {}
    for path in (TERMINAL_DIR / 'compact_result.txt', TERMINAL_DIR / 'errors.txt',
                 TERMINAL_DIR / 'run_console.txt'):
        if path.is_file():
            terminal[str(path)] = path.read_text(encoding='utf-8', errors='replace')
    return {
        'format': FORMAT, 'event': EVENT, 'continuation': 'sustain103',
        'batch_id': BATCH_ID, 'batch_plan_sha256': BATCH_PLAN_SHA,
        'lease_id': LEASE_ID, 'parent_plan_sha256': PARENT_PLAN_SHA,
        'date': DATE, 'attempt_id': ATTEMPT_ID,
        'failure': 'BATCH_MANIFEST_PATH_MISMATCH',
        'authorized_by': authorized_by.strip(), 'authorized_utc_epoch': int(time.time()),
        'authorization': {'failed_state_disposition_authorized': True,
                          'sustained_production_authorized': False,
                          'permit_issuance_authorized': False},
        'preserved_policy': {'attempt_limit_changed': False, 'retry_policy_changed': False,
                             'attempt_count_incremented': False, 'attempt_id_changed': False,
                             'plan_changed': False, 'lease_identity_changed': False,
                             'source_bindings_changed': False},
        'same_attempt_reservation_resumed': True,
        'permit_authority': {'source': 'batch0055.plan.permit',
                             'scope': 'BOUNDED_BATCH',
                             'run_id': context['batch']['plan']['permit']['run_id'],
                             'permit_sha256': context['batch']['plan']['permit_sha256'],
                             'batch0054_renewal_used': False},
        'original_parent': context['parent'], 'original_batch': context['batch'],
        'original_lease': context['lease'], 'original_stop': context['stop'],
        'original_parent_digest': digest(context['parent']),
        'original_batch_digest': digest(context['batch']),
        'original_lease_digest': digest(context['lease']),
        'stop_record_sha256': STOP_SHA256,
        'source_bindings': {'sha256': proof['source_bindings_sha256'],
                            'count': proof['source_binding_count']},
        'accepted_checkpoint': proof['accepted_checkpoint'],
        'absence_paths': proof['absence_paths'],
        'protected_files': {str(path): file_sha(path) for path in protected_paths},
        'terminal_failure_evidence': terminal,
        'adapter_sha256': file_sha(Path(__file__)),
        'worker_controller_sha256': batch_api.sha(Path(v103.__file__)),
    }


def _verify_receipt(envelope, *, expected_sha=None):
    require(isinstance(envelope, dict) and set(envelope) == {'disposition', 'sha256'} and
            envelope['sha256'] == digest(envelope['disposition']), 'DISPOSITION_RECEIPT_CORRUPT')
    if expected_sha is not None:
        require(envelope['sha256'] == expected_sha, 'DISPOSITION_RECEIPT_HASH_MISMATCH')
    body = envelope['disposition']
    require(body.get('format') == FORMAT and body.get('event') == EVENT and
            body.get('continuation') == 'sustain103' and body.get('batch_id') == BATCH_ID and
            body.get('batch_plan_sha256') == BATCH_PLAN_SHA and
            body.get('lease_id') == LEASE_ID and body.get('parent_plan_sha256') == PARENT_PLAN_SHA and
            body.get('date') == DATE and body.get('attempt_id') == ATTEMPT_ID and
            body.get('failure') == 'BATCH_MANIFEST_PATH_MISMATCH',
            'DISPOSITION_RECEIPT_IDENTITY_CHANGED')
    require(body.get('authorization') == {'failed_state_disposition_authorized': True,
            'sustained_production_authorized': False, 'permit_issuance_authorized': False} and
            body.get('preserved_policy') == {'attempt_limit_changed': False,
                'retry_policy_changed': False, 'attempt_count_incremented': False,
                'attempt_id_changed': False, 'plan_changed': False,
                'lease_identity_changed': False, 'source_bindings_changed': False} and
            body.get('same_attempt_reservation_resumed') is True and
            body.get('permit_authority') == {'source': 'batch0055.plan.permit',
                'scope': 'BOUNDED_BATCH',
                'run_id': 'capacity_capped_v100_sustain103_0055',
                'permit_sha256': body.get('original_batch', {}).get('plan', {}).get('permit_sha256'),
                'batch0054_renewal_used': False},
            'DISPOSITION_RECEIPT_AUTHORITY_CHANGED')
    require(body.get('adapter_sha256') == file_sha(Path(__file__)) and
            body.get('worker_controller_sha256') == batch_api.sha(Path(v103.__file__)),
            'DISPOSITION_ADAPTER_BINDING_CHANGED')
    require(digest(body.get('original_parent')) == PARENT_FAILED_DIGEST and
            digest(body.get('original_batch')) == BATCH_FAILED_DIGEST and
            digest(body.get('original_lease')) == LEASE_FAILED_DIGEST and
            digest(body.get('original_stop')) == STOP_SHA256 and
            body.get('original_parent_digest') == PARENT_FAILED_DIGEST and
            body.get('original_batch_digest') == BATCH_FAILED_DIGEST and
            body.get('original_lease_digest') == LEASE_FAILED_DIGEST and
            body.get('stop_record_sha256') == STOP_SHA256,
            'DISPOSITION_ORIGINAL_EVIDENCE_CHANGED')
    require(isinstance(body.get('authorized_by'), str) and body['authorized_by'].strip(),
            'DISPOSITION_AUTHORIZER_MISSING')
    return body


def _verify_protected_files(body):
    protected = body.get('protected_files')
    require(isinstance(protected, dict) and protected, 'PROTECTED_EVIDENCE_LIST_MISSING')
    for path, expected in protected.items():
        candidate = Path(path)
        require(candidate.is_file() and file_sha(candidate) == expected,
                'PROTECTED_ACCEPTED_EVIDENCE_CHANGED:' + str(candidate))


def _validate_state_variants(context, body, receipt_sha, *, owner_identity, now_epoch):
    originals = {'parent': body['original_parent'], 'batch': body['original_batch'],
                 'lease': body['original_lease']}
    targets = {'parent': _target_parent(originals['parent'], receipt_sha),
               'batch': _target_batch(originals['batch'], receipt_sha),
               'lease': _target_lease(originals['lease'], receipt_sha)}
    for key in originals:
        require(context[key] in (originals[key], targets[key]),
                'DURABLE_STATE_OUTSIDE_DISPOSITION_BOUNDARY:' + key)
    if context['parent'] == targets['parent']:
        require(context['batch'] == targets['batch'] and context['lease'] == targets['lease'],
                'PARENT_PROMOTED_BEFORE_CHILD_AND_LEASE')
    if context['batch'] == targets['batch']:
        require(context['lease'] == targets['lease'], 'BATCH_PROMOTED_BEFORE_LEASE')
    # Re-run all static, source, permit, acceptance and no-output checks against
    # the immutable preimage. Then prove current state is its exact target or
    # an allowed interruption point.
    proof = _verify_failed_context({**context, 'parent': originals['parent'],
        'batch': originals['batch'], 'lease': originals['lease']},
        owner_identity=owner_identity, now_epoch=now_epoch)
    _verify_protected_files(body)
    require(body.get('source_bindings') == {'sha256': proof['source_bindings_sha256'],
            'count': proof['source_binding_count']} and
            body.get('accepted_checkpoint') == proof['accepted_checkpoint'],
            'DISPOSITION_CHECKPOINT_OR_SOURCE_BINDING_CHANGED')
    return targets


def _write_immutable(path, body, *, inject=lambda _: None):
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = _envelope(body)
    if path.exists():
        require(read_json(path) == expected, 'CONFLICTING_DISPOSITION_RECEIPT')
        return expected['sha256']
    pending = list(path.parent.glob(path.name + '.pending.*'))
    require(len(pending) < MAX_PENDING, 'PENDING_DISPOSITION_LIMIT_REQUIRES_REVIEW')
    temporary = path.with_name(path.name + '.pending.' + uuid.uuid4().hex)
    payload = (canonical(expected) + '\n').encode('utf-8')
    require(len(payload) <= CONTROL_BUDGET, 'DISPOSITION_RECEIPT_CONTROL_CAP')
    with temporary.open('xb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    inject('after_receipt_temp')
    try:
        os.link(temporary, path)
    except FileExistsError:
        require(read_json(path) == expected, 'CONFLICTING_DISPOSITION_RECEIPT')
    inject('after_receipt_publish')
    return expected['sha256']


def _capacity_check(governance, state):
    require(governance._free() >= governance._required(state) + CONTROL_BUDGET,
            'CURRENT_CAPACITY_DENIED')


def _mutate_lease(governance, original, target, *, inject):
    with governance.transaction() as state:
        current = state.get('leases', {}).get(LEASE_ID)
        require(current in (original, target), 'LEASE_CHANGED_DURING_DISPOSITION')
        _capacity_check(governance, state)
        if current == original:
            state['leases'][LEASE_ID] = target
    inject('after_lease_promotion')


def _promote_manifest(path, original, target, *, governance, inject, label):
    current = _read_manifest(path)
    require(current in (original, target), 'MANIFEST_CHANGED_DURING_DISPOSITION:' + label)
    if current == target:
        inject('after_' + label + '_promotion')
        return
    pending = list(path.parent.glob(path.name + '.preworker.*'))
    require(len(pending) < MAX_PENDING, 'PENDING_MANIFEST_LIMIT_REQUIRES_REVIEW:' + label)
    _capacity_check(governance, governance.snapshot())
    staging = path.with_name(path.name + '.preworker.' + uuid.uuid4().hex)
    batch_api.save_manifest(staging, target, free_provider=governance._free)
    require(_read_manifest(staging) == target, 'STAGED_MANIFEST_CORRUPT:' + label)
    inject('after_' + label + '_stage')
    batch_api.durable_replace(staging, path)
    require(_read_manifest(path) == target, 'PROMOTED_MANIFEST_CORRUPT:' + label)
    inject('after_' + label + '_promotion')


def execute_disposition(governance, *, authorized_by, owner_identity=process_identity,
                        now_epoch=None, inject=lambda _: None):
    require(isinstance(authorized_by, str) and authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    now_epoch = int(time.time()) if now_epoch is None else int(now_epoch)
    receipt_path = _receipt_path()
    with governance.transaction() as state:
        context = _context(state=state)
        _capacity_check(governance, state)
        if receipt_path.exists():
            receipt = read_json(receipt_path)
            body = _verify_receipt(receipt)
            require(body.get('authorized_by') == authorized_by.strip(),
                    'DISPOSITION_AUTHORIZER_CONFLICT')
            receipt_sha = receipt['sha256']
        else:
            proof = _verify_failed_context(context, owner_identity=owner_identity,
                                           now_epoch=now_epoch)
            body = _receipt_body(context, authorized_by=authorized_by, proof=proof)
            receipt_sha = _write_immutable(receipt_path, body, inject=inject)
            _verify_receipt(read_json(receipt_path), expected_sha=receipt_sha)
        targets = _validate_state_variants(context, body, receipt_sha,
            owner_identity=owner_identity, now_epoch=now_epoch)
        _verify_protected_files(body)

    _mutate_lease(governance, body['original_lease'], targets['lease'], inject=inject)

    # Keep the parent FAILED_BLOCKED until both its child and lease are ready.
    context = _context(state=governance.snapshot())
    targets = _validate_state_variants(context, body, receipt_sha,
        owner_identity=owner_identity, now_epoch=now_epoch)
    _promote_manifest(BATCH_MANIFEST, body['original_batch'], targets['batch'],
                      governance=governance, inject=inject, label='batch')
    context = _context(state=governance.snapshot())
    targets = _validate_state_variants(context, body, receipt_sha,
        owner_identity=owner_identity, now_epoch=now_epoch)
    require(context['batch'] == targets['batch'] and context['lease'] == targets['lease'],
            'PARENT_PROMOTION_REQUIRES_CHILD_AND_LEASE')
    _promote_manifest(PARENT_MANIFEST, body['original_parent'], targets['parent'],
                      governance=governance, inject=inject, label='parent')
    return {'is_ready': True, 'decision': 'SUSTAIN103_BATCH0055_PREWORKER_DISPOSITIONED',
            'blocker_count': 0, 'receipt_path': str(receipt_path),
            'receipt_sha256': receipt_sha, 'parent_phase': 'RUNNING',
            'batch_phase': 'RUNNING', 'lease_status': 'RUNNING',
            'active_date': DATE, 'attempt_id': ATTEMPT_ID, 'attempt_count': 1,
            'attempt_limit_changed': False, 'batch0054_renewal_used': False,
            'production_authorized': False, 'production_executed': False}


def apply_live(*, authorized, authorized_by, run_path, batch_path, plan_sha256,
               batch_plan_sha256, lease_id, attempt_id, failed_parent_sha256,
               inject=lambda _: None):
    require(authorized is True, 'EXPLICIT_PREWORKER_DISPOSITION_AUTHORIZATION_REQUIRED')
    require(run_path and Path(run_path).resolve() == PARENT_MANIFEST.resolve(),
            'RUN_MANIFEST_MISMATCH')
    require(batch_path and Path(batch_path).resolve() == BATCH_MANIFEST.resolve(),
            'BATCH_MANIFEST_PATH_MISMATCH')
    require(plan_sha256 == PARENT_PLAN_SHA, 'PARENT_PLAN_ARGUMENT_MISMATCH')
    require(batch_plan_sha256 == BATCH_PLAN_SHA, 'BATCH_PLAN_ARGUMENT_MISMATCH')
    require(lease_id == LEASE_ID, 'LEASE_ARGUMENT_MISMATCH')
    require(attempt_id == ATTEMPT_ID, 'ATTEMPT_ARGUMENT_MISMATCH')
    require(failed_parent_sha256 == PARENT_FAILED_DIGEST, 'FAILED_PARENT_ARGUMENT_MISMATCH')
    with v103.continuation.single_operator(PARENT_MANIFEST):
        governance = v103.batch.state_governance()
        return execute_disposition(governance, authorized_by=authorized_by, inject=inject)


def _verify_dispositioned(context, *, receipt, expected_receipt_sha, owner_identity, now_epoch):
    body = _verify_receipt(receipt, expected_sha=expected_receipt_sha)
    targets = {'parent': _target_parent(body['original_parent'], expected_receipt_sha),
               'batch': _target_batch(body['original_batch'], expected_receipt_sha),
               'lease': _target_lease(body['original_lease'], expected_receipt_sha)}
    require(context['parent'] == targets['parent'] and context['batch'] == targets['batch'] and
            context['lease'] == targets['lease'], 'DISPOSITIONED_STATE_MISMATCH')
    proof = _verify_failed_context({'state': context['state'],
        'parent': body['original_parent'],
        'batch': body['original_batch'], 'lease': body['original_lease'],
        'batch54': context['batch54'], 'checkpoint': context['checkpoint'], 'stop': context['stop']},
        owner_identity=owner_identity, now_epoch=now_epoch)
    _verify_protected_files(body)
    require(body.get('source_bindings') == {'sha256': proof['source_bindings_sha256'],
            'count': proof['source_binding_count']} and
            body.get('accepted_checkpoint') == proof['accepted_checkpoint'],
            'DISPOSITIONED_SOURCE_OR_CHECKPOINT_CHANGED')
    _capacity_check(v103.batch.state_governance(), context['state'])
    return body


def _wrap_batch_controller(receipt_sha):
    controller_class = v103.batch.BatchController
    installed = getattr(controller_class, '_sustain103_0055_preworker_guard', None)
    if installed:
        require(installed == receipt_sha, 'DIFFERENT_PREWORKER_RESUME_GUARD_INSTALLED')
        return
    original_execute = controller_class.execute

    def guarded_execute(controller, plan_sha, *, resume=False):
        lease_id = controller.m.get('lease')
        if (lease_id != LEASE_ID or controller.m.get('plan', {}).get('batch_id') != BATCH_ID or
                controller.m.get('active_date') != DATE):
            return original_execute(controller, plan_sha, resume=resume)
        require(resume, 'DISPOSITIONED_ATTEMPT_REQUIRES_RESUME')
        require(Path(controller.path).resolve() == BATCH_MANIFEST.resolve(),
                'BATCH_MANIFEST_PATH_MISMATCH')
        require(plan_sha == BATCH_PLAN_SHA == controller.m.get('plan_sha256'),
                'BATCH_PLAN_ARGUMENT_MISMATCH')
        context = _context(state=controller.g.snapshot())
        receipt = read_json(_receipt_path())
        _verify_dispositioned(context, receipt=receipt,
            expected_receipt_sha=receipt_sha, owner_identity=process_identity,
            now_epoch=int(time.time()))
        lease = context['lease']
        attempt = lease['dates'][DATE]
        attempt_root = Path(lease['owned_root']) / '.work' / DATE / ATTEMPT_ID
        require(attempt.get('attempts') == 1 and attempt.get('attempt_id') == ATTEMPT_ID and
                attempt.get('state') == 'RUNNING' and not lease.get('workers') and
                not attempt_root.exists(), 'RESERVED_ATTEMPT_NO_LONGER_UNSTARTED')
        try:
            controller.g.resume_reconcile(lease_id, owner_identity=lease['owner'],
                manifest_sha256=v103.batch.base.MANIFEST_SHA,
                policy_sha256=controller.g.policy.sha256)
            # The unchanged worker launcher receives the batch-0055 manifest and
            # the unchanged batch-0055 permit. No batch-0054 renewal is involved.
            controller.worker_runner(controller.g, lease_id, DATE, controller.path)
        except BaseException as error:
            current = controller.g.snapshot()['leases'][lease_id]
            if current.get('owner') == process_identity() and current.get('status') not in ('CLOSED', 'FAILED_BLOCKED'):
                controller.g.safe_stop(lease_id, {'gate': batch_api.GATE,
                                                   'detail': str(error)[-8192:]})
            controller.m['phase'] = 'FAILED_BLOCKED'
            controller.m['failure'] = {'type': type(error).__name__,
                                       'detail': str(error)[-8192:]}
            controller.save(controller.m)
            raise
        return original_execute(controller, plan_sha, resume=resume)

    controller_class.execute = guarded_execute
    controller_class._sustain103_0055_preworker_guard = receipt_sha


def resume_live(*, authorized_sustained, run_path, batch_path, plan_sha256,
                lease_id, attempt_id, disposition_sha256):
    require(authorized_sustained is True, 'SUSTAINED_PRODUCTION_AUTHORIZATION_REQUIRED')
    require(run_path and Path(run_path).resolve() == PARENT_MANIFEST.resolve(),
            'RUN_MANIFEST_MISMATCH')
    require(batch_path and Path(batch_path).resolve() == BATCH_MANIFEST.resolve(),
            'BATCH_MANIFEST_PATH_MISMATCH')
    require(plan_sha256 == PARENT_PLAN_SHA, 'PARENT_PLAN_ARGUMENT_MISMATCH')
    require(lease_id == LEASE_ID, 'LEASE_ARGUMENT_MISMATCH')
    require(attempt_id == ATTEMPT_ID, 'ATTEMPT_ARGUMENT_MISMATCH')
    receipt = read_json(_receipt_path())
    _verify_receipt(receipt, expected_sha=disposition_sha256)
    context = _context(state=v103.batch.state_governance().snapshot())
    _verify_dispositioned(context, receipt=receipt,
        expected_receipt_sha=disposition_sha256, owner_identity=process_identity,
        now_epoch=int(time.time()))
    _wrap_batch_controller(disposition_sha256)
    # Execute the accepted v103 CLI with the original plan and explicit
    # sustained authorization. The old 0054 renewal adapter is never imported.
    original_argv = sys.argv
    try:
        sys.argv = [str(Path(v103.__file__)), '--execute', '--run', str(PARENT_MANIFEST),
                    '--plan-sha256', PARENT_PLAN_SHA, '--resume', '--authorize-sustained']
        return v103.continuation.main()
    finally:
        sys.argv = original_argv


def write_terminal(result):
    TERMINAL_DIR.mkdir(parents=True, exist_ok=True)
    compact = ''.join(key + ': ' + json.dumps(value, sort_keys=True) + '\n'
                      for key, value in result.items())
    errors = json.dumps(result.get('blockers', []), indent=2, sort_keys=True) + '\n' \
        if result.get('blockers') else ''
    (TERMINAL_DIR / 'compact_result.txt').write_text(compact, encoding='utf-8')
    (TERMINAL_DIR / 'errors.txt').write_text(errors, encoding='utf-8')
    (TERMINAL_DIR / 'run_console.txt').write_text(
        json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--apply-disposition', action='store_true')
    mode.add_argument('--resume-after-disposition', action='store_true')
    parser.add_argument('--authorize-pre-worker-disposition', action='store_true')
    parser.add_argument('--authorize-sustained', action='store_true')
    parser.add_argument('--authorized-by')
    parser.add_argument('--run')
    parser.add_argument('--batch')
    parser.add_argument('--plan-sha256')
    parser.add_argument('--batch-plan-sha256')
    parser.add_argument('--failed-parent-sha256')
    parser.add_argument('--lease')
    parser.add_argument('--attempt-id')
    parser.add_argument('--disposition-sha256')
    args = parser.parse_args(argv)
    try:
        if args.apply_disposition:
            require(args.authorize_pre_worker_disposition and not args.authorize_sustained,
                    'EXPLICIT_PREWORKER_DISPOSITION_AUTHORIZATION_REQUIRED')
            result = apply_live(authorized=True, authorized_by=args.authorized_by,
                run_path=args.run, batch_path=args.batch, plan_sha256=args.plan_sha256,
                batch_plan_sha256=args.batch_plan_sha256, lease_id=args.lease,
                attempt_id=args.attempt_id, failed_parent_sha256=args.failed_parent_sha256)
            write_terminal(result)
            print(json.dumps(result, indent=2, sort_keys=True), flush=True)
            return 0
        require(not args.authorize_pre_worker_disposition and not args.authorized_by,
                'DISPOSITION_AUTHORIZATION_MUST_BE_SEPARATE')
        return resume_live(authorized_sustained=args.authorize_sustained,
            run_path=args.run, batch_path=args.batch, plan_sha256=args.plan_sha256,
            lease_id=args.lease, attempt_id=args.attempt_id,
            disposition_sha256=args.disposition_sha256)
    except BaseException as error:
        result = {'is_ready': False, 'decision': 'SUSTAIN103_BATCH0055_RECOVERY_BLOCKED',
                  'blocker_count': 1, 'blockers': [type(error).__name__ + ':' + str(error)],
                  'production_executed': False}
        write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
