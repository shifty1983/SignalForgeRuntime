"""Governed disposition of the exact sustain103 pre-worker reservation failure.

The immutable receipt preserves the failed reservation and stop evidence.  The
live reservation slot is returned only after proving that no worker started and
no May 31 output exists; the original plan and max_attempts remain unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import uuid

# Direct script execution sets sys.path[0] to this file's directory. Add the
# repository root before importing sibling workflow modules.
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.workflow.historical_replay import renew_sustained_active_lease_permit_v100 as renewal

ROOT = renewal.ROOT
LEASE_ID = renewal.LEASE_ID
PARENT_PLAN_SHA = renewal.PARENT_PLAN_SHA
DATE = '2023-05-31'
# The live admission record contains this canonical 32-character attempt ID.
# The task handoff omitted the additional "4e" in the middle; fail-closed
# checks below bind to the durable record, never to an inferred ID.
ATTEMPT_ID = '6ff62533e42e4e4e8cc9135ff44caba2'
STOP_PATH = renewal.STATE_ROOT / 'stop_a8375546_04205e60.json'
DISPOSITION_DIR = renewal.STATE_ROOT / 'failed_continuation_dispositions'
FORMAT = 'SUSTAIN103_UNSTARTED_ATTEMPT_DISPOSITION_V100'


def require(ok, reason):
    if not ok:
        raise renewal.RenewalBlocked(reason)


def make_envelope(body):
    return {'disposition': body, 'sha256': renewal.digest(body)}


def verify_envelope(value, *, expected_sha=None):
    require(isinstance(value, dict) and set(value) == {'disposition', 'sha256'},
            'DISPOSITION_ENVELOPE_INVALID')
    require(value['sha256'] == renewal.digest(value['disposition']), 'DISPOSITION_EVIDENCE_CORRUPT')
    if expected_sha is not None:
        require(value['sha256'] == expected_sha, 'DISPOSITION_SHA_MISMATCH')
    body = value['disposition']
    require(body.get('format') == FORMAT and body.get('lease_id') == LEASE_ID and
            body.get('plan_sha256') == PARENT_PLAN_SHA and body.get('date') == DATE and
            body.get('attempt_id') == ATTEMPT_ID and body.get('disposition_id') == renewal.digest({
        'format': body.get('format'), 'lease_id': body.get('lease_id'),
        'plan_sha256': body.get('plan_sha256'), 'attempt_id': body.get('attempt_id'),
        'failed_lease_sha256': body.get('failed_lease_sha256')}), 'DISPOSITION_IDENTITY_INVALID')
    return body


def validate_authorization(*, authorized, authorized_by, plan_sha256, lease_id, attempt_id):
    require(authorized is True, 'EXPLICIT_DISPOSITION_AUTHORIZATION_REQUIRED')
    require(isinstance(authorized_by, str) and authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    require(plan_sha256 == PARENT_PLAN_SHA, 'PARENT_PLAN_ARGUMENT_MISMATCH')
    require(lease_id == LEASE_ID, 'LEASE_ARGUMENT_MISMATCH')
    require(attempt_id == ATTEMPT_ID, 'ATTEMPT_ARGUMENT_MISMATCH')
    return authorized_by.strip()


def require_stale_owner(lease, *, process_identity):
    owner = lease.get('owner')
    require(isinstance(owner, dict) and process_identity(owner.get('pid')) is None,
            'FAILED_OWNER_STILL_ACTIVE')
    require(not lease.get('workers') and all(process_identity(w.get('pid')) is None
            for w in lease.get('workers', [])), 'FAILED_WORKER_STILL_ACTIVE')
    return True


def _receipt_path():
    return DISPOSITION_DIR / f'sustain103_{LEASE_ID}_{ATTEMPT_ID}.json'


def verify_active_disposition(lease):
    """Verify the immutable receipt authorizing same-attempt worker startup."""
    require(lease.get('status') == 'RUNNING' and lease.get('active_date') == DATE,
            'DISPOSITIONED_ATTEMPT_NOT_ACTIVE')
    attempt = lease.get('dates', {}).get(DATE, {})
    require(attempt.get('state') == 'RUNNING' and attempt.get('attempts') == 1 and
            attempt.get('attempt_id') == ATTEMPT_ID, 'DISPOSITIONED_ATTEMPT_BINDING_CHANGED')
    refs = [entry for entry in lease.get('recovery_history', [])
            if entry.get('event') == 'UNSTARTED_ATTEMPT_DISPOSITIONED' and
            entry.get('date') == DATE and entry.get('attempt_id') == ATTEMPT_ID]
    require(len(refs) == 1, 'DISPOSITION_RECEIPT_REFERENCE_MISSING')
    envelope = renewal.read_json(_receipt_path())
    body = verify_envelope(envelope, expected_sha=refs[0].get('receipt_sha256'))
    require(body.get('lease_id') == LEASE_ID and body.get('plan_sha256') == PARENT_PLAN_SHA and
            body.get('attempt_id') == ATTEMPT_ID and body.get('date') == DATE and
            body.get('reservation_resumed_without_new_attempt') is True and
            body.get('attempt_limit_changed') is False, 'DISPOSITION_RECEIPT_BINDING_CHANGED')
    return body


def _source_evidence(parent, batch):
    parent_sha, parent_pins = renewal._verify_source_bindings(parent['plan'])
    batch_sha, batch_pins = renewal._verify_source_bindings(batch['plan'])
    require(len(parent_pins) == 73 and len(batch_pins) == 73, 'SOURCE_BINDING_COUNT_CHANGED')
    return {'parent_sha256': parent_sha, 'parent_pins': parent_pins,
            'batch_sha256': batch_sha, 'batch_pins': batch_pins}


def _validate_current(parent, batch, lease, ledger, stop, *, process_identity):
    require(parent.get('plan_sha256') == PARENT_PLAN_SHA and
            renewal.digest(parent.get('plan')) == PARENT_PLAN_SHA, 'PARENT_PLAN_MISMATCH')
    require(parent.get('phase') == 'FAILED_BLOCKED' and
            Path(parent.get('active_batch', '')).resolve() == renewal.BATCH_MANIFEST.resolve(),
            'PARENT_FAILURE_STATE_MISMATCH')
    require(batch.get('phase') == 'FAILED_BLOCKED' and batch.get('lease') == LEASE_ID and
            batch.get('active_date') == DATE, 'BATCH_FAILURE_STATE_MISMATCH')
    require(batch.get('plan_sha256') == renewal.digest(batch.get('plan')) and
            batch.get('plan', {}).get('permit', {}).get('run_id') ==
            'capacity_capped_v100_sustain103_0054', 'BATCH_PLAN_MISMATCH')
    require('CONTROLLER_STILL_OWNED' in json.dumps(batch.get('failure', {}), sort_keys=True),
            'FAILURE_CAUSE_OUT_OF_SCOPE')
    require(lease.get('run_id') == 'capacity_capped_v100_sustain103_0054' and
            lease.get('status') == 'FAILED_BLOCKED' and lease.get('active_date') is None,
            'LEASE_FAILURE_STATE_MISMATCH')
    failed = lease.get('dates', {}).get(DATE, {})
    require(failed.get('state') == 'FAILED_BLOCKED' and failed.get('attempt_id') == ATTEMPT_ID and
            failed.get('attempts') == 1, 'FAILED_ATTEMPT_MISMATCH')
    require(lease.get('permit', {}).get('max_attempts') == 1 and
            lease.get('permit', {}).get('retry_dates') == [] and DATE in lease.get('permit', {}).get('dates', []),
            'ATTEMPT_POLICY_CHANGED')
    require(not lease.get('workers') and not any(a.get('date') == DATE for a in lease.get('artifacts', {}).values()),
            'MAY31_WORKER_OR_ARTIFACT_PRESENT')
    owner = lease.get('owner')
    require_stale_owner(lease, process_identity=process_identity)
    require(lease.get('accounting', {}).get(DATE) is None and lease.get('publication') is None and
            ledger.get('dates', {}).get(DATE) is None, 'MAY31_ACCEPTANCE_OR_PUBLICATION_PRESENT')
    require(ledger.get('generation') == 2 and
            ledger.get('dates', {}).get('2023-05-30', {}).get('state') == 'COMPLETE_ACCEPTED' and
            ledger['dates']['2023-05-30'].get('receipt_sha256') == renewal.EXPECTED_RECEIPT and
            lease.get('accounting', {}).get('2023-05-30', {}).get('receipt_sha256') == renewal.EXPECTED_RECEIPT and
            lease['accounting']['2023-05-30'].get('checkpoint_generation') == 2,
            'MAY30_ACCEPTED_CHECKPOINT_CHANGED')
    stop_owner = stop.get('owner', {})
    require(stop.get('status') == 'FAILED_BLOCKED' and stop.get('run_id') == lease['run_id'] and
            stop_owner == owner, 'STOP_EVIDENCE_BINDING_CHANGED')
    attempt_root = Path(lease['owned_root']) / '.work' / DATE
    forbidden = [attempt_root, attempt_root / ATTEMPT_ID,
                 attempt_root / ('publish_' + ATTEMPT_ID),
                 ROOT / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0054/accepted' / DATE]
    require(not any(path.exists() for path in forbidden), 'MAY31_SCRATCH_OR_DATE_OUTPUT_PRESENT')
    require(batch.get('completed', {}).get('2023-05-30', {}).get('receipt_sha256') == renewal.EXPECTED_RECEIPT,
            'MAY30_BATCH_RECEIPT_CHANGED')
    accepted_receipt = Path(ledger['dates']['2023-05-30']['bundle']) / 'acceptance_receipt.json'
    require(accepted_receipt.is_file() and renewal.file_sha(accepted_receipt) == renewal.EXPECTED_RECEIPT,
            'MAY30_PHYSICAL_RECEIPT_CHANGED')
    # Formally revalidate the already issued renewal against the exact post-
    # disposition boundary before making any state transition.
    prior_renewal_envelope = renewal.read_json(
        renewal.RENEWAL_DIR / ('sustain103_' + LEASE_ID + '.json'))
    prior_renewal = renewal.verify_envelope(prior_renewal_envelope)
    require(prior_renewal.get('authorization') == 'EXPLICIT_OPERATOR_RENEWAL' and
            DATE in prior_renewal.get('authorized_dates', []), 'PRIOR_RENEWAL_SCOPE_INVALID')
    target_parent = json.loads(renewal.canonical(parent))
    target_batch = json.loads(renewal.canonical(batch))
    target_lease = _mutated_lease(lease, '0' * 64)
    target_parent['phase'] = 'RUNNING'
    target_parent['blockers'] = []
    target_parent.pop('failure', None)
    target_batch['phase'] = 'RUNNING'
    target_batch['active_date'] = DATE
    target_batch.pop('failure', None)
    renewal.verify_live_binding(prior_renewal, parent=target_parent, batch=target_batch,
        lease=target_lease, ledger=ledger, now_epoch=int(time.time()),
        expected_sha=prior_renewal_envelope['sha256'])
    return forbidden


def _make_body(parent, batch, lease, stop, *, authorized_by, evidence_paths):
    require(isinstance(authorized_by, str) and authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    failed_lease_sha = renewal.digest(lease)
    body = {
        'format': FORMAT, 'lease_id': LEASE_ID, 'plan_sha256': PARENT_PLAN_SHA,
        'batch_plan_sha256': batch['plan_sha256'], 'date': DATE, 'attempt_id': ATTEMPT_ID,
        'failed_lease_sha256': failed_lease_sha,
        'disposition': 'RETURN_PRE_WORKER_RESERVATION_TO_SAME_PLAN',
        'attempt_limit_changed': False, 'new_attempt_authorized': False,
        'reservation_resumed_without_new_attempt': True,
        'authorized_by': authorized_by.strip(), 'authorized_utc_epoch': int(time.time()),
        'source_evidence': _source_evidence(parent, batch),
        'stop_record_sha256': renewal.file_sha(STOP_PATH),
        'reusable_renewal_sha256': renewal.read_json(
            renewal.RENEWAL_DIR / ('sustain103_' + LEASE_ID + '.json'))['sha256'],
        'accepted_boundary': {'date': '2023-05-30', 'checkpoint_generation': 2,
                              'receipt_sha256': renewal.EXPECTED_RECEIPT},
        'absence_evidence_paths': [str(path) for path in evidence_paths],
        # Exact prior records make the failed attempt, owner, and prior manifest
        # state recoverable even if the staged disposition is interrupted.
        'original_parent': parent, 'original_batch': batch, 'original_lease': lease,
        'original_stop': stop,
    }
    body['disposition_id'] = renewal.digest({
        'format': body['format'], 'lease_id': LEASE_ID, 'plan_sha256': PARENT_PLAN_SHA,
        'attempt_id': ATTEMPT_ID, 'failed_lease_sha256': failed_lease_sha})
    return body


def _write_immutable(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (renewal.canonical(make_envelope(body)) + '\n').encode('utf-8')
    expected = make_envelope(body)
    if path.exists():
        require(renewal.read_json(path) == expected, 'CONFLICTING_DISPOSITION_EXISTS')
        return expected['sha256']
    pending = path.with_name(path.name + '.pending.' + uuid.uuid4().hex)
    with pending.open('xb') as stream:
        stream.write(data); stream.flush(); os.fsync(stream.fileno())
    try:
        os.link(pending, path)
    except FileExistsError:
        require(renewal.read_json(path) == expected, 'CONFLICTING_DISPOSITION_EXISTS')
    return expected['sha256']


def _mutated_lease(original, receipt_sha):
    value = json.loads(renewal.canonical(original))
    value['status'] = 'RUNNING'
    value['active_date'] = DATE
    value['dates'][DATE]['state'] = 'RUNNING'
    value['error'] = None
    value.setdefault('recovery_history', []).append({
        'event': 'UNSTARTED_ATTEMPT_DISPOSITIONED', 'date': DATE,
        'attempt_id': ATTEMPT_ID, 'receipt_sha256': receipt_sha,
        'attempt_limit_changed': False, 'same_attempt_id_reused': True,
    })
    return value


def _mutated_manifest(original, receipt_sha, *, parent):
    value = json.loads(renewal.canonical(original))
    value['phase'] = 'RUNNING'
    value.pop('failure', None)
    value['blockers'] = []
    if not parent:
        value['active_date'] = DATE
    value.setdefault('recovery_history', []).append({
        'event': 'UNSTARTED_ATTEMPT_DISPOSITIONED', 'date': DATE,
        'attempt_id': ATTEMPT_ID, 'receipt_sha256': receipt_sha,
    })
    return value


def _apply_body(body, receipt_sha, *, governance, parent_path, batch_path,
                inject=lambda _: None, read_manifest=None, write_manifest=None):
    require(body.get('lease_id') == LEASE_ID and body.get('plan_sha256') == PARENT_PLAN_SHA and
            body.get('date') == DATE and body.get('attempt_id') == ATTEMPT_ID and
            body.get('failed_lease_sha256') == renewal.digest(body.get('original_lease')) and
            body.get('disposition_id') == renewal.digest({
        'format': body['format'], 'lease_id': LEASE_ID, 'plan_sha256': PARENT_PLAN_SHA,
        'attempt_id': ATTEMPT_ID, 'failed_lease_sha256': body['failed_lease_sha256']}),
        'DISPOSITION_IDENTITY_INVALID')
    original_lease = body['original_lease']
    target_lease = _mutated_lease(original_lease, receipt_sha)
    with governance.transaction() as state:
        current = state['leases'].get(LEASE_ID)
        require(current in (original_lease, target_lease), 'LEASE_CHANGED_DURING_DISPOSITION')
        if current == original_lease:
            require(governance._free() >= governance._required(state), 'CURRENT_CAPACITY_DENIED')
            state['leases'][LEASE_ID] = target_lease
    inject('after_lease')
    if read_manifest is None:
        read_manifest = renewal.read_json
    if write_manifest is None:
        from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch_api
        write_manifest = lambda path, value: batch_api.save_manifest(
            path, value, free_provider=governance._free)
    for path, key, is_parent in ((batch_path, 'original_batch', False),
                                 (parent_path, 'original_parent', True)):
        current = read_manifest(path)
        require(current.get('sha256') == renewal.digest(current.get('manifest')),
                'MANIFEST_ENVELOPE_CORRUPT')
        old = body[key]
        target = _mutated_manifest(old, receipt_sha, parent=is_parent)
        require(current['manifest'] in (old, target), 'MANIFEST_CHANGED_DURING_DISPOSITION')
        if current['manifest'] != target:
            write_manifest(path, target)
        inject('after_parent' if is_parent else 'after_batch')
    return {'disposition_sha256': receipt_sha, 'lease_status': 'RUNNING',
            'active_date': DATE, 'same_attempt_id_reused': True,
            'attempt_limit_changed': False, 'production_executed': False}


def apply_live(*, authorized_by, plan_sha256, lease_id, attempt_id, inject=lambda _: None):
    authorized_by = validate_authorization(authorized=True, authorized_by=authorized_by,
        plan_sha256=plan_sha256, lease_id=lease_id, attempt_id=attempt_id)
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    path = renewal.PARENT_MANIFEST
    with v103.continuation.single_operator(path):
        receipt_path = _receipt_path()
        governance = v103.batch.state_governance()
        if receipt_path.exists():
            envelope = renewal.read_json(receipt_path)
            body = verify_envelope(envelope)
            require(body['authorized_by'] == authorized_by.strip(), 'DISPOSITION_AUTHORIZER_CONFLICT')
            receipt_sha = envelope['sha256']
        else:
            parent_env = renewal.read_json(renewal.PARENT_MANIFEST)
            batch_env = renewal.read_json(renewal.BATCH_MANIFEST)
            state_env = renewal.read_json(renewal.STATE_FILE)
            require(parent_env.get('sha256') == renewal.digest(parent_env.get('manifest')) and
                    batch_env.get('sha256') == renewal.digest(batch_env.get('manifest')) and
                    state_env.get('sha256') == renewal.digest(state_env.get('state')),
                    'LIVE_EVIDENCE_ENVELOPE_CORRUPT')
            parent, batch = parent_env['manifest'], batch_env['manifest']
            state = state_env['state']
            lease = state['leases'].get(LEASE_ID)
            ledger = renewal.read_json(renewal.LEDGER)
            stop = renewal.read_json(STOP_PATH)
            from signalforge.runtime.storage_governance_v100 import process_identity
            absence_paths = _validate_current(parent, batch, lease, ledger, stop,
                                              process_identity=process_identity)
            body = _make_body(parent, batch, lease, stop, authorized_by=authorized_by,
                              evidence_paths=absence_paths)
            live_state = governance.snapshot()
            require(governance._free() >= governance._required(live_state) + 1024 * 1024,
                    'DISPOSITION_RECEIPT_CAPACITY_DENIED')
            receipt_sha = _write_immutable(receipt_path, body)
            inject('after_receipt')
        envelope = renewal.read_json(receipt_path)
        body = verify_envelope(envelope, expected_sha=receipt_sha)
        from signalforge.runtime.storage_governance_v100 import process_identity
        original = body['original_lease']
        require_stale_owner(original, process_identity=process_identity)
        result = _apply_body(body, receipt_sha, governance=governance,
                             parent_path=renewal.PARENT_MANIFEST,
                             batch_path=renewal.BATCH_MANIFEST, inject=inject)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--authorize-disposition', action='store_true')
    parser.add_argument('--authorized-by')
    parser.add_argument('--parent-plan-sha256')
    parser.add_argument('--lease')
    parser.add_argument('--attempt-id')
    args = parser.parse_args(argv)
    try:
        require(args.apply and args.authorize_disposition, 'EXPLICIT_DISPOSITION_AUTHORIZATION_REQUIRED')
        result = apply_live(authorized_by=args.authorized_by,
                            plan_sha256=args.parent_plan_sha256,
                            lease_id=args.lease, attempt_id=args.attempt_id)
        result.update(is_ready=True, decision='SUSTAIN103_UNSTARTED_ATTEMPT_DISPOSITIONED',
                      blocker_count=0)
    except Exception as error:
        result = {'is_ready': False, 'decision': 'SUSTAIN103_DISPOSITION_BLOCKED',
                  'blocker_count': 1, 'blockers': [str(error)], 'production_executed': False}
    renewal.write_terminal(result)
    return 0 if result.get('is_ready') else 2


if __name__ == '__main__':
    raise SystemExit(main())
