"""Immutable publication-only renewal for the existing sustain103 batch 0056 lease.

This sidecar leaves the expired BOUNDED_BATCH permit untouched. It authorizes
only the June 26 reader/publication recovery boundary; it does not authorize a
worker, reconstruction, retry, later date, or sustained continuation.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
sys.dont_write_bytecode = True

PARENT_PLAN_SHA = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
BATCH_ID = 'sustain103_0056'
BATCH_PLAN_SHA = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
LEASE_ID = '2b50fecb297b4d40bceb468eda1d5284'
DATE = '2023-06-26'
ATTEMPT_ID = '124e79d3ffdd48beb90312c70f454d54'
CHECKPOINT_GENERATION = 2
MAX_RENEWAL_SECONDS = 30 * 24 * 60 * 60
FORMAT = 'SUSTAIN103_BATCH0056_PUBLICATION_PERMIT_RENEWAL_V100'
SCOPE = 'PUBLICATION_RECOVERY_ONLY'
STATE_ROOT = ROOT / 'artifacts/storage_governance/3638523009'
RENEWAL_PATH = STATE_ROOT / 'permit_renewals' / (
    'sustain103_batch0056_publication_' + LEASE_ID + '.json')
TERMINAL_DIR = ROOT / 'artifacts/current_run/terminal_output'
CONTROL_BUDGET = 2 * 1024 * 1024


class RenewalBlocked(RuntimeError):
    pass


def require(ok, reason):
    if not ok:
        raise RenewalBlocked(reason)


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


def _recovery_module():
    from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100
    return sustain103_june26_reader_recovery_v100


def _assert_identity(context, disposition, disposition_sha256):
    recovery = _recovery_module()
    parent, batch, lease = (context[key] for key in ('parent', 'batch', 'lease'))
    permit = lease.get('permit', {})
    require(parent.get('plan_sha256') == PARENT_PLAN_SHA and
            digest(parent.get('plan')) == PARENT_PLAN_SHA,
            'PARENT_PLAN_BINDING_CHANGED')
    require(Path(parent.get('active_batch', '')).resolve() ==
            recovery.BATCH_MANIFEST.resolve(), 'PARENT_ACTIVE_BATCH_CHANGED')
    require(batch.get('plan_sha256') == BATCH_PLAN_SHA and
            digest(batch.get('plan')) == BATCH_PLAN_SHA and
            batch.get('lease') == LEASE_ID and batch.get('phase') == 'RUNNING' and
            batch.get('active_date') == DATE,
            'BATCH0056_BINDING_CHANGED')
    require(parent.get('phase') == 'RUNNING' and
            lease.get('status') == 'RUNNING' and lease.get('active_date') == DATE and
            lease.get('run_id') == 'capacity_capped_v100_sustain103_0056',
            'ACTIVE_LEASE_STATE_CHANGED')
    require(context['state'].get('leases', {}).get(LEASE_ID) == lease and
            batch.get('lease') == LEASE_ID,
            'RENEWAL_LEASE_IDENTITY_MISMATCH')
    attempt = lease.get('dates', {}).get(DATE, {})
    require(attempt.get('state') == 'RUNNING' and
            attempt.get('attempt_id') == ATTEMPT_ID and
            attempt.get('attempts') == 1 and
            permit.get('max_attempts') == 1 and permit.get('retry_dates') == [],
            'ATTEMPT_POLICY_CHANGED')
    require(permit.get('scope') == 'BOUNDED_BATCH' and
            permit.get('run_id') == lease.get('run_id') and
            DATE in permit.get('dates', []) and
            lease.get('permit_sha256') == digest(permit) and
            batch.get('plan', {}).get('permit') == permit and
            batch.get('plan', {}).get('permit_sha256') == lease.get('permit_sha256'),
            'ORIGINAL_PERMIT_BINDING_CHANGED')
    require(disposition_sha256 == digest(disposition) and
            disposition.get('authorization', {}).get('failed_state_disposition_authorized') is True and
            disposition.get('authorization', {}).get('publication_recovery_authorized') is False and
            disposition.get('authorization', {}).get('sustained_production_authorized') is False and
            disposition.get('date') == DATE and disposition.get('attempt_id') == ATTEMPT_ID and
            disposition.get('lease_id') == LEASE_ID,
            'DISPOSITION_AUTHORITY_CHANGED')
    require(context['checkpoint'].get('generation') == CHECKPOINT_GENERATION and
            digest(context['checkpoint']) == recovery.CHECKPOINT_SHA256 and
            recovery.file_sha(recovery.CHECKPOINT) == recovery.CHECKPOINT_FILE_SHA256 and
            set(context['checkpoint'].get('dates', {})) == {'2023-06-21', '2023-06-23'} and
            context['checkpoint']['dates']['2023-06-21'].get('receipt_sha256') == recovery.JUNE21_RECEIPT and
            context['checkpoint']['dates']['2023-06-23'].get('receipt_sha256') == recovery.JUNE23_RECEIPT,
            'ACCEPTED_CHECKPOINT_BINDING_CHANGED')
    require(disposition.get('archive_inventory', {}).get('count') == recovery.ARCHIVE_COUNT and
            disposition.get('archive_inventory', {}).get('sha256') == recovery.ARCHIVE_INVENTORY_SHA256 and
            digest(disposition['archive_inventory'].get('records', [])) ==
            recovery.ARCHIVE_INVENTORY_SHA256,
            'SEALED_ARCHIVE_INVENTORY_CHANGED')
    pins_sha, pins = recovery._source_bindings(parent, batch, verify_files=True)
    require(disposition.get('source_bindings') == {'sha256': pins_sha, 'count': len(pins)},
            'SOURCE_BINDING_MAP_CHANGED')
    require(recovery.DATE not in context['checkpoint'].get('dates', {}) and
            DATE not in lease.get('accounting', {}) and lease.get('publication') is None,
            'JUNE26_PUBLICATION_ALREADY_ADVANCED')
    return pins_sha, pins


def capacity_evidence(state, *, extra=CONTROL_BUDGET):
    """Reproduce VolumeGovernance._required/_capacity without opening its lock."""
    from signalforge.runtime.storage_governance_v100 import StoragePolicy
    policy = StoragePolicy()
    free = shutil.disk_usage(ROOT).free
    required = (policy.hard_floor + policy.reserve + policy.margin +
                policy.control_allowance + extra +
                sum(max(0, lease['peak_cap'] - lease['allocated_bytes']) +
                    lease['stop_remaining'] for lease in state['leases'].values()
                    if lease['status'] != 'CLOSED'))
    require(free >= required, 'CURRENT_CAPACITY_DENIED')
    return {'free_bytes': free, 'required_bytes': required,
            'hard_floor_bytes': policy.hard_floor, 'reserve_bytes': policy.reserve,
            'margin_bytes': policy.margin,
            'control_allowance_bytes': policy.control_allowance,
            'recovery_control_budget_bytes': extra}


def build_renewal(*, context, disposition, disposition_sha256, now_epoch,
                  renewed_expires_epoch, authorized_by):
    recovery = _recovery_module()
    require(isinstance(authorized_by, str) and authorized_by.strip(),
            'OPERATOR_ID_REQUIRED')
    require(isinstance(now_epoch, int) and isinstance(renewed_expires_epoch, int) and
            now_epoch < renewed_expires_epoch <= now_epoch + MAX_RENEWAL_SECONDS,
            'RENEWAL_WINDOW_INVALID')
    pins_sha, pins = _assert_identity(context, disposition, disposition_sha256)
    lease = context['lease']
    permit = lease['permit']
    require(permit.get('expires_epoch', 0) <= now_epoch, 'ORIGINAL_PERMIT_NOT_EXPIRED')
    owner = lease.get('owner') or {}
    require(not owner.get('pid') or recovery.process_identity(owner['pid']) is None,
            'CONTROLLER_STILL_OWNED')
    for worker in lease.get('workers', []):
        require(not worker.get('pid') or recovery.process_identity(worker['pid']) is None,
                'WORKER_STILL_OWNED')
    capacity = capacity_evidence(context['state'])
    body = {
        'format': FORMAT,
        'issuer': Path(__file__).name,
        'issuer_sha256': file_sha(Path(__file__)),
        'recovery_adapter_sha256': file_sha(Path(recovery.__file__)),
        'scope': SCOPE,
        'continuation': 'sustain103',
        'parent_plan_sha256': PARENT_PLAN_SHA,
        'parent_manifest_sha256': file_sha(recovery.PARENT_MANIFEST),
        'batch_id': BATCH_ID,
        'batch_manifest_path': str(recovery.BATCH_MANIFEST.resolve()),
        'batch_manifest_sha256': file_sha(recovery.BATCH_MANIFEST),
        'batch_plan_sha256': BATCH_PLAN_SHA,
        'lease_id': LEASE_ID,
        'lease_snapshot_sha256': digest(lease),
        'run_id': lease['run_id'],
        'original_permit_sha256': lease['permit_sha256'],
        'original_permit_expires_epoch': permit['expires_epoch'],
        'source_bindings_sha256': pins_sha,
        'source_binding_count': len(pins),
        'checkpoint_generation': CHECKPOINT_GENERATION,
        'checkpoint_sha256': recovery.CHECKPOINT_SHA256,
        'checkpoint_file_sha256': recovery.CHECKPOINT_FILE_SHA256,
        'accepted_receipts': {
            '2023-06-21': recovery.JUNE21_RECEIPT,
            '2023-06-23': recovery.JUNE23_RECEIPT},
        'date': DATE,
        'attempt_id': ATTEMPT_ID,
        'attempt_count': 1,
        'max_attempts': 1,
        'retry_dates': [],
        'disposition_receipt_sha256': disposition_sha256,
        'archive_inventory_sha256': recovery.ARCHIVE_INVENTORY_SHA256,
        'worker_result_sha256': recovery.WORKER_RESULT_SHA256,
        'capacity_at_issue': capacity,
        'issued_epoch': now_epoch,
        'renewed_expires_epoch': renewed_expires_epoch,
        'authorization': {
            'permit_renewal_authorized': True,
            'publication_recovery_authorized': False,
            'sustained_production_authorized': False},
        'authorized_by': authorized_by.strip(),
    }
    body['renewal_id'] = digest(body)
    return body


def envelope(body):
    return {'renewal': body, 'sha256': digest(body)}


def verify_envelope(value, expected_sha=None):
    require(isinstance(value, dict) and set(value) == {'renewal', 'sha256'} and
            isinstance(value.get('renewal'), dict) and
            value.get('sha256') == digest(value['renewal']), 'RENEWAL_ENVELOPE_CORRUPT')
    if expected_sha is not None:
        require(value['sha256'] == expected_sha, 'RENEWAL_SHA_MISMATCH')
    body = dict(value['renewal'])
    renewal_id = body.pop('renewal_id', None)
    require(renewal_id == digest(body), 'RENEWAL_ID_MISMATCH')
    return value['renewal']


def verify_live_renewal(value, *, context, disposition, disposition_sha256,
                        now_epoch=None, expected_sha=None):
    recovery = _recovery_module()
    now_epoch = int(time.time()) if now_epoch is None else int(now_epoch)
    renewal = verify_envelope(value, expected_sha)
    require(renewal.get('format') == FORMAT and renewal.get('issuer') == Path(__file__).name and
            renewal.get('issuer_sha256') == file_sha(Path(__file__)) and
            renewal.get('recovery_adapter_sha256') == file_sha(Path(recovery.__file__)),
            'RENEWAL_CODE_BINDING_CHANGED')
    require(renewal.get('scope') == SCOPE and renewal.get('date') == DATE and
            renewal.get('attempt_id') == ATTEMPT_ID and
            renewal.get('authorization') == {
                'permit_renewal_authorized': True,
                'publication_recovery_authorized': False,
                'sustained_production_authorized': False},
            'RENEWAL_SCOPE_OR_AUTHORITY_CHANGED')
    pins_sha, pins = _assert_identity(context, disposition, disposition_sha256)
    parent, batch, lease = (context[key] for key in ('parent', 'batch', 'lease'))
    require(renewal.get('parent_plan_sha256') == PARENT_PLAN_SHA and
            renewal.get('parent_manifest_sha256') == file_sha(recovery.PARENT_MANIFEST) and
            renewal.get('batch_id') == BATCH_ID and
            renewal.get('batch_manifest_path') == str(recovery.BATCH_MANIFEST.resolve()) and
            renewal.get('batch_manifest_sha256') == file_sha(recovery.BATCH_MANIFEST) and
            renewal.get('batch_plan_sha256') == BATCH_PLAN_SHA,
            'RENEWAL_PLAN_OR_MANIFEST_BINDING_CHANGED')
    require(renewal.get('lease_id') == LEASE_ID and
            renewal.get('lease_snapshot_sha256') == digest(lease) and
            renewal.get('run_id') == lease.get('run_id') and
            renewal.get('original_permit_sha256') == lease.get('permit_sha256') and
            renewal.get('original_permit_expires_epoch') == lease.get('permit', {}).get('expires_epoch'),
            'RENEWAL_LEASE_OR_PERMIT_BINDING_CHANGED')
    require(renewal.get('source_bindings_sha256') == pins_sha and
            renewal.get('source_binding_count') == len(pins),
            'RENEWAL_SOURCE_BINDING_CHANGED')
    require(renewal.get('checkpoint_generation') == CHECKPOINT_GENERATION and
            renewal.get('checkpoint_sha256') == recovery.CHECKPOINT_SHA256 and
            renewal.get('checkpoint_file_sha256') == recovery.CHECKPOINT_FILE_SHA256 and
            renewal.get('accepted_receipts') == {
                '2023-06-21': recovery.JUNE21_RECEIPT,
                '2023-06-23': recovery.JUNE23_RECEIPT},
            'RENEWAL_CHECKPOINT_BINDING_CHANGED')
    require(renewal.get('attempt_count') == 1 and renewal.get('max_attempts') == 1 and
            renewal.get('retry_dates') == [] and
            renewal.get('disposition_receipt_sha256') == disposition_sha256 and
            renewal.get('archive_inventory_sha256') == recovery.ARCHIVE_INVENTORY_SHA256 and
            renewal.get('worker_result_sha256') == recovery.WORKER_RESULT_SHA256,
            'RENEWAL_RECOVERY_EVIDENCE_BINDING_CHANGED')
    issued = renewal.get('issued_epoch', 0)
    require(lease['permit']['expires_epoch'] <= issued <= now_epoch and
            issued < renewal.get('renewed_expires_epoch', 0) <=
            issued + MAX_RENEWAL_SECONDS and now_epoch < renewal['renewed_expires_epoch'],
            'RENEWAL_EXPIRED_OR_WINDOW_INVALID')
    capacity_evidence(context['state'])
    owner = lease.get('owner') or {}
    require(not owner.get('pid') or recovery.process_identity(owner['pid']) is None,
            'CONTROLLER_STILL_OWNED')
    for worker in lease.get('workers', []):
        require(not worker.get('pid') or recovery.process_identity(worker['pid']) is None,
                'WORKER_STILL_OWNED')
    return True


def load_verified_renewal(path, expected_sha):
    require(Path(path).resolve() == RENEWAL_PATH.resolve(), 'RENEWAL_PATH_NOT_GOVERNED')
    require(RENEWAL_PATH.is_file(), 'RENEWAL_ARTIFACT_MISSING')
    return verify_envelope(read_json(RENEWAL_PATH), expected_sha)


@contextmanager
def publication_expiry_guards(renewal):
    """Temporarily honor this sidecar only inside the June 26 publisher call."""
    recovery = _recovery_module()
    from signalforge.runtime import storage_governance_v100 as gov
    from signalforge.runtime import storage_governed_extent_writer_v100 as extent
    from signalforge.runtime import storage_atomic_promotion_v100 as promo100
    from signalforge.runtime import storage_atomic_promotion_v101 as promo101
    from tools.workflow.historical_replay import storage_governed_publication_boundaries_v100 as publication
    from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as lifecycle

    allowed = {'PERMIT_EXPIRED', 'WRITER_PERMIT_EXPIRED', 'PROMOTION_PERMIT_EXPIRED',
               'METADATA_PERMIT_EXPIRED'}
    expiry = renewal['renewed_expires_epoch']
    renewal_id_body = dict(renewal)
    renewal_id = renewal_id_body.pop('renewal_id', None)
    require(renewal.get('scope') == SCOPE and renewal.get('date') == DATE and
            renewal.get('lease_id') == LEASE_ID and renewal.get('format') == FORMAT and
            renewal.get('authorization') == {
                'permit_renewal_authorized': True,
                'publication_recovery_authorized': False,
                'sustained_production_authorized': False} and
            renewal_id == digest(renewal_id_body) and
            renewal.get('issuer_sha256') == file_sha(Path(__file__)) and
            renewal.get('recovery_adapter_sha256') == file_sha(Path(recovery.__file__)) and
            int(time.time()) < expiry,
            'RENEWAL_NOT_AUTHORIZED')
    modules = (recovery, recovery.recovery_batch, recovery.v103.batch,
               recovery.lifecycle_api, lifecycle, gov, extent, promo100, promo101,
               publication)
    with ExitStack() as stack:
        for module in dict.fromkeys(modules):
            original = getattr(module, 'require', None)
            if original is None:
                continue
            def guarded(condition, reason, *, _original=original):
                if not condition and reason in allowed:
                    require(int(time.time()) < expiry and
                            renewal.get('lease_id') == LEASE_ID and
                            renewal.get('scope') == SCOPE and renewal.get('date') == DATE,
                            'RENEWAL_NOT_AUTHORIZED')
                    return None
                return _original(condition, reason)
            stack.callback(setattr, module, 'require', original)
            setattr(module, 'require', guarded)

        writer_class = extent.ExtentWriter
        original_init = writer_class.__init__
        def renewed_writer_init(self, governance, lease, aid, stream, newline, permit):
            original_init(self, governance, lease, aid, stream, newline, permit)
            if lease == LEASE_ID:
                artifact = governance.artifact(lease, aid)
                require(artifact.get('date') == DATE and
                        artifact.get('attempt_id') == ATTEMPT_ID,
                        'RENEWAL_ARTIFACT_OUT_OF_SCOPE')
                self.expires = expiry
        stack.callback(setattr, writer_class, '__init__', original_init)
        writer_class.__init__ = renewed_writer_init

        production_class = extent.ProductionVolumeGovernance
        original_capacity = production_class._capacity
        base_capacity = gov.VolumeGovernance._capacity
        def renewed_capacity(self, state, *, extra=0):
            start = time.perf_counter()
            try:
                for writer in self._writers:
                    lease = state['leases'].get(writer.lease)
                    valid = bool(lease and lease['status'] == 'RUNNING' and
                        (lease['permit']['expires_epoch'] > time.time() or
                         (writer.lease == LEASE_ID and writer.expires == expiry and
                          int(time.time()) < expiry)))
                    if not valid:
                        writer.stopped.set()
                return base_capacity(self, state, extra=extra)
            except BaseException:
                for writer in self._writers:
                    writer.stopped.set()
                raise
            finally:
                self.measurements['capacity_checks'] += 1
                self.measurements['capacity_seconds'] += time.perf_counter() - start
        stack.callback(setattr, production_class, '_capacity', original_capacity)
        production_class._capacity = renewed_capacity
        yield


def atomic_issue(path, body, *, inject=lambda _phase: None):
    """Publish one immutable sidecar; leave unique pending evidence on interruption."""
    from tools.workflow.historical_replay.renew_sustained_active_lease_permit_v100 import atomic_issue as issue
    return issue(path, body, inject=inject)


def issue_live(args):
    recovery = _recovery_module()
    require(args.authorize_renewal, 'EXPLICIT_RENEWAL_AUTHORIZATION_REQUIRED')
    require(args.authorized_by and args.authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    require(args.parent_plan_sha256 == PARENT_PLAN_SHA and
            args.batch_plan_sha256 == BATCH_PLAN_SHA and args.lease == LEASE_ID and
            args.attempt_id == ATTEMPT_ID, 'RENEWAL_ARGUMENT_BINDING_MISMATCH')
    require(args.disposition_sha256, 'DISPOSITION_RECEIPT_ARGUMENT_REQUIRED')
    with recovery.v103.continuation.single_operator(recovery.PARENT_MANIFEST):
        context = recovery._context()
        disposition_envelope = recovery.read_json(recovery.DISPOSITION_PATH)
        disposition = recovery._verify_receipt(disposition_envelope,
                                                expected_sha=args.disposition_sha256)
        now = int(time.time())
        if RENEWAL_PATH.is_file():
            existing_envelope = read_json(RENEWAL_PATH)
            existing_body = verify_envelope(existing_envelope)
            verify_live_renewal(existing_envelope, context=context,
                disposition=disposition, disposition_sha256=args.disposition_sha256,
                now_epoch=now, expected_sha=existing_envelope['sha256'])
            require(existing_body.get('authorized_by') == args.authorized_by.strip() and
                    existing_body.get('renewed_expires_epoch') == args.expires_epoch,
                    'CONFLICTING_RENEWAL_EXISTS')
            return {'is_ready': True, 'decision': 'SUSTAIN103_BATCH0056_PUBLICATION_RENEWAL_REUSED',
                    'blocker_count': 0, 'renewal_path': str(RENEWAL_PATH),
                    'renewal_sha256': existing_envelope['sha256'],
                    'renewal_scope': SCOPE, 'date': DATE, 'lease': LEASE_ID,
                    'attempt_id': ATTEMPT_ID, 'max_attempts': 1,
                    'publication_recovery_authorized': False,
                    'sustained_production_authorized': False,
                    'worker_launched': False, 'historical_reconstruction_executed': False}
        body = build_renewal(context=context, disposition=disposition,
            disposition_sha256=args.disposition_sha256, now_epoch=now,
            renewed_expires_epoch=args.expires_epoch,
            authorized_by=args.authorized_by)
        renewal_envelope = envelope(body)
        verify_live_renewal(renewal_envelope, context=context, disposition=disposition,
                            disposition_sha256=args.disposition_sha256,
                            now_epoch=now, expected_sha=renewal_envelope['sha256'])
        recovery._verify_recovery_progress(context, disposition,
            receipt_sha=args.disposition_sha256,
            permit_renewal=(renewal_envelope, renewal_envelope['sha256']))
        sha = atomic_issue(RENEWAL_PATH, body)
    return {'is_ready': True, 'decision': 'SUSTAIN103_BATCH0056_PUBLICATION_RENEWAL_ISSUED',
            'blocker_count': 0, 'renewal_path': str(RENEWAL_PATH), 'renewal_sha256': sha,
            'renewal_scope': SCOPE, 'date': DATE, 'lease': LEASE_ID,
            'attempt_id': ATTEMPT_ID, 'max_attempts': 1,
            'publication_recovery_authorized': False,
            'sustained_production_authorized': False,
            'worker_launched': False, 'historical_reconstruction_executed': False}


def write_terminal(result):
    TERMINAL_DIR.mkdir(parents=True, exist_ok=True)
    (TERMINAL_DIR / 'compact_result.txt').write_text(
        ''.join(key + ': ' + json.dumps(value, sort_keys=True) + '\n'
                for key, value in result.items()), encoding='utf-8')
    blockers = result.get('blockers', [])
    (TERMINAL_DIR / 'errors.txt').write_text(
        json.dumps(blockers, indent=2, sort_keys=True) + '\n' if blockers else '',
        encoding='utf-8')
    (TERMINAL_DIR / 'run_console.txt').write_text(
        json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--issue-renewal', action='store_true')
    parser.add_argument('--authorize-renewal', action='store_true')
    parser.add_argument('--authorized-by')
    parser.add_argument('--expires-epoch', type=int, required=True)
    parser.add_argument('--parent-plan-sha256', required=True)
    parser.add_argument('--batch-plan-sha256', required=True)
    parser.add_argument('--lease', required=True)
    parser.add_argument('--attempt-id', required=True)
    parser.add_argument('--disposition-sha256', required=True)
    args = parser.parse_args(argv)
    try:
        require(args.issue_renewal, 'ISSUE_RENEWAL_MODE_REQUIRED')
        result = issue_live(args)
        write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        return 0
    except BaseException as error:
        result = {'is_ready': False, 'decision': 'SUSTAIN103_BATCH0056_RENEWAL_BLOCKED',
                  'blocker_count': 1, 'blocker': type(error).__name__ + ':' + str(error),
                  'worker_launched': False, 'historical_reconstruction_executed': False}
        write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
