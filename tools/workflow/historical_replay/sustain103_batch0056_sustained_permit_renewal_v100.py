"""Governed sustained-processing renewal for the remaining dates in batch 0056.

The immutable original BOUNDED_BATCH permit is not edited. This renewal is
scoped to the exact remaining dates and lease in sustain103_0056. Its runtime
expiry guard is active only while that exact batch controller runs; v103's
subsequent batches continue through their normal admission and permits.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
sys.dont_write_bytecode = True

PARENT_PLAN_SHA = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
BATCH_ID = 'sustain103_0056'
BATCH_PLAN_SHA = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
LEASE_ID = '2b50fecb297b4d40bceb468eda1d5284'
RUN_ID = 'capacity_capped_v100_sustain103_0056'
ACCEPTED_PREFIX = ('2023-06-21', '2023-06-23', '2023-06-26')
ACCEPTED_RECEIPTS = {
    '2023-06-21': '9c4f3a06dd619c9e0d5b103d536d76477add480a2b340c219add2610578c0e57',
    '2023-06-23': '639b1337f9225538ea887632177c52ec3feb998988df38cbb44a9bba0a5eb054',
    '2023-06-26': 'ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a',
}
SOURCE_BINDINGS_SHA256 = 'ff268c60785520caf0ad1089590ff6c593a50ccfb4bf7eb7e8a44edab85ff457'
ORIGINAL_PERMIT_SHA256 = '031b584e5cb402b339cd316c9786a89270b5dd88e5a8f28726c805f891baaf8c'
ORIGINAL_PERMIT_EXPIRY = 1792639876
BATCH_DATES = ('2023-06-21', '2023-06-23', '2023-06-26', '2023-06-27',
               '2023-06-28', '2023-06-29', '2023-06-30', '2023-07-03')
MAX_RENEWAL_SECONDS = 30 * 24 * 60 * 60
FORMAT = 'SUSTAIN103_BATCH0056_SUSTAINED_PERMIT_RENEWAL_V100'
SCOPE = 'SUSTAINED_BATCH_CONTINUATION'
STATE_ROOT = ROOT / 'artifacts/storage_governance/3638523009'
RENEWAL_PATH = STATE_ROOT / 'permit_renewals' / (
    'sustain103_batch0056_sustained_' + LEASE_ID + '.json')
TERMINAL_DIR = ROOT / 'artifacts/current_run/terminal_output'
_ACTIVE_SCOPE = ContextVar('sustain103_batch0056_renewal_scope', default=None)


class RenewalBlocked(RuntimeError):
    pass


def require(ok, reason):
    if not ok:
        raise RenewalBlocked(reason)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def digest(value):
    import hashlib
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def file_sha(path):
    import hashlib
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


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


def _modules():
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery
    from signalforge.runtime import storage_governance_v100 as gov
    from signalforge.runtime import storage_governed_extent_writer_v100 as extent
    from signalforge.runtime import storage_atomic_promotion_v100 as promo100
    from signalforge.runtime import storage_atomic_promotion_v101 as promo101
    from tools.workflow.historical_replay import storage_governed_publication_boundaries_v100 as publication
    return v103, recovery, gov, extent, promo100, promo101, publication


def validated_batch_path(value):
    from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery
    require(isinstance(value, (str, os.PathLike)) and bool(os.fspath(value)),
            'EXPLICIT_BATCH_MANIFEST_REQUIRED')
    path = Path(value).resolve()
    require(path == recovery.BATCH_MANIFEST.resolve(), 'BATCH_MANIFEST_PATH_MISMATCH')
    require(path.is_file(), 'BATCH_MANIFEST_MISSING')
    return path


def _live_context(state=None):
    from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery
    # Preserve the governance transaction's verified snapshot.  The recovery
    # context reader accepts this state explicitly so it does not reopen the
    # admission file outside the transaction lock.
    return recovery._context(state=state)


def _source_bindings(context, *, verify_files=True):
    from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery
    return recovery._source_bindings(context['parent'], context['batch'],
                                     verify_files=verify_files)


def _verify_worker_parent_identity(owner, parent_pid, identity_reader):
    require(owner.get('pid') is None or
            (owner.get('pid') == parent_pid and identity_reader(owner['pid']) == owner),
            'CONTROLLER_STILL_OWNED')


def _accepted_prefix(context):
    lease, batch, checkpoint = (context[k] for k in ('lease', 'batch', 'checkpoint'))
    dates = checkpoint.get('dates', {})
    require(set(dates) <= set(BATCH_DATES), 'CHECKPOINT_DATE_OUTSIDE_BATCH_SCOPE')
    require(tuple(d for d in BATCH_DATES if d in dates)[:len(ACCEPTED_PREFIX)] ==
            ACCEPTED_PREFIX, 'ACCEPTED_DATE_PREFIX_CHANGED')
    require(tuple(d for d in BATCH_DATES if d in dates) ==
            tuple(BATCH_DATES[:len([d for d in BATCH_DATES if d in dates])]),
            'ACCEPTED_DATE_ORDER_CHANGED')
    for date in BATCH_DATES:
        entry = dates.get(date)
        lease_entry = lease.get('dates', {}).get(date)
        completed = batch.get('completed', {}).get(date)
        if entry is None:
            require(lease_entry is None or lease_entry.get('state') == 'RUNNING',
                    'UNACCEPTED_DATE_STATE_CHANGED:' + date)
            if lease_entry:
                require(lease_entry.get('attempts') == 1 and lease_entry.get('attempt_id'),
                        'UNACCEPTED_ATTEMPT_POLICY_CHANGED:' + date)
            continue
        receipt_sha = entry.get('receipt_sha256')
        require(entry.get('state') == 'COMPLETE_ACCEPTED' and lease_entry is not None and
                lease_entry.get('state') == 'COMPLETE_ACCEPTED' and
                lease_entry.get('attempts') == 1 and receipt_sha and
                lease.get('accounting', {}).get(date, {}).get('receipt_sha256') == receipt_sha and
                completed is not None and completed.get('receipt_sha256') == receipt_sha,
                'ACCEPTED_DATE_EVIDENCE_CHANGED:' + date)
        if date in ACCEPTED_RECEIPTS:
            require(receipt_sha == ACCEPTED_RECEIPTS[date],
                    'ACCEPTED_BASELINE_RECEIPT_CHANGED:' + date)
        receipt_path = Path(entry['bundle']) / 'acceptance_receipt.json'
        require(receipt_path.is_file() and file_sha(receipt_path) == receipt_sha,
                'ACCEPTED_DATE_RECEIPT_CHANGED:' + date)
    return {date: dates[date]['receipt_sha256'] for date in ACCEPTED_PREFIX}


def _check_context(context, *, now_epoch, worker=False, parent_pid=None, controller=False):
    from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery
    parent, batch, lease = (context[k] for k in ('parent', 'batch', 'lease'))
    permit = lease.get('permit', {})
    require(parent.get('phase') == 'RUNNING' and
            parent.get('plan_sha256') == PARENT_PLAN_SHA and
            digest(parent.get('plan')) == PARENT_PLAN_SHA and
            Path(parent.get('active_batch', '')).resolve() == recovery.BATCH_MANIFEST.resolve(),
            'PARENT_CONTINUATION_BINDING_CHANGED')
    require(batch.get('phase') == 'RUNNING' and batch.get('lease') == LEASE_ID and
            batch.get('plan_sha256') == BATCH_PLAN_SHA and
            digest(batch.get('plan')) == BATCH_PLAN_SHA and
            batch.get('plan', {}).get('batch_id') == BATCH_ID and
            batch.get('selected_dates') == list(BATCH_DATES) and
            batch.get('plan', {}).get('dates') == list(BATCH_DATES) and
            not batch.get('whole_history_authorized') and
            not batch.get('plan', {}).get('whole_history_authorized'),
            'BATCH0056_PLAN_BINDING_CHANGED')
    require(lease.get('run_id') == RUN_ID and lease.get('owned_root') == batch['plan']['owned_root'] and
            lease.get('status') in ('BETWEEN_DATES', 'RUNNING') and
            lease.get('permit_sha256') == digest(permit) and
            batch['plan'].get('permit') == permit and
            batch['plan'].get('permit_sha256') == lease.get('permit_sha256') and
            permit.get('scope') == 'BOUNDED_BATCH' and permit.get('run_id') == RUN_ID and
            permit.get('dates') == list(BATCH_DATES) and permit.get('max_attempts') == 1 and
            permit.get('retry_dates') == [] and
            lease.get('permit_sha256') == ORIGINAL_PERMIT_SHA256 and
            permit.get('expires_epoch') == ORIGINAL_PERMIT_EXPIRY,
            'ACTIVE_LEASE_OR_PERMIT_BINDING_CHANGED')
    require(permit.get('expires_epoch') <= now_epoch, 'ORIGINAL_PERMIT_NOT_EXPIRED')
    active_date = lease.get('active_date')
    batch_active = batch.get('active_date')
    require((active_date is None and batch_active is None) or
            (active_date in BATCH_DATES[3:] and batch_active == active_date),
            'ACTIVE_DATE_OUTSIDE_RENEWAL_SCOPE')
    running_dates = [date for date in BATCH_DATES
                     if lease.get('dates', {}).get(date, {}).get('state') == 'RUNNING']
    require(running_dates == ([active_date] if active_date else []),
            'RUNNING_ATTEMPT_OWNERSHIP_CHANGED')
    prefix_receipts = _accepted_prefix(context)
    checkpoint = context['checkpoint']
    accepted_count = sum(1 for date in BATCH_DATES if date in checkpoint.get('dates', {}))
    require(checkpoint.get('generation') == 3 + accepted_count - len(ACCEPTED_PREFIX),
            'CHECKPOINT_GENERATION_NOT_APPEND_ONLY')
    pins_sha, pins = _source_bindings(context, verify_files=True)
    require(len(pins) == 73 and pins_sha == SOURCE_BINDINGS_SHA256,
            'SOURCE_BINDING_COUNT_CHANGED')
    owner = lease.get('owner') or {}
    from signalforge.runtime.storage_governance_v100 import process_identity
    if worker:
        _verify_worker_parent_identity(owner, parent_pid, process_identity)
    elif controller:
        require(owner.get('pid') is not None and process_identity(owner['pid']) == owner,
                'CONTROLLER_OWNERSHIP_CHANGED')
    else:
        require(not owner.get('pid') or process_identity(owner['pid']) is None,
                'CONTROLLER_STILL_OWNED')
    require(all(not w.get('pid') or process_identity(w['pid']) is None
                for w in lease.get('workers', [])), 'WORKER_STILL_OWNED')
    from tools.workflow.historical_replay import sustain103_batch0056_publication_permit_renewal_v100 as publication_renewal
    capacity = publication_renewal.capacity_evidence(context['state'])
    return {'source_bindings_sha256': pins_sha, 'source_binding_count': len(pins),
            'accepted_receipts': prefix_receipts, 'capacity': capacity,
            'remaining_dates': [d for d in BATCH_DATES if d not in checkpoint.get('dates', {})]}


def build_renewal(*, context, now_epoch, renewed_expires_epoch, authorized_by):
    require(isinstance(authorized_by, str) and authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    require(isinstance(now_epoch, int) and isinstance(renewed_expires_epoch, int) and
            now_epoch < renewed_expires_epoch <= now_epoch + MAX_RENEWAL_SECONDS,
            'RENEWAL_WINDOW_INVALID')
    evidence = _check_context(context, now_epoch=now_epoch)
    remaining = evidence['remaining_dates']
    require(remaining and remaining[0] == '2023-06-27' and
            remaining == list(BATCH_DATES[3:]), 'RENEWAL_DATE_SCOPE_INVALID')
    require(all(date not in context['lease'].get('dates', {}) for date in remaining),
            'UNACCEPTED_ATTEMPT_ALREADY_RESERVED')
    lease, batch = context['lease'], context['batch']
    body = {
        'format': FORMAT, 'issuer': Path(__file__).name,
        'issuer_sha256': file_sha(Path(__file__)),
        'recovery_adapter_sha256': file_sha(Path(_modules()[1].__file__)),
        'controller_sha256': file_sha(Path(_modules()[0].__file__)),
        'continuation': 'sustain103', 'scope': SCOPE,
        'parent_plan_sha256': PARENT_PLAN_SHA,
        'batch_id': BATCH_ID, 'batch_manifest_path': str(_modules()[1].BATCH_MANIFEST.resolve()),
        'batch_plan_sha256': BATCH_PLAN_SHA, 'batch_dates': list(BATCH_DATES),
        'lease_id': LEASE_ID, 'run_id': RUN_ID,
        'owned_root': lease['owned_root'], 'original_permit_sha256': lease['permit_sha256'],
        'original_permit_expires_epoch': lease['permit']['expires_epoch'],
        'source_bindings_sha256': evidence['source_bindings_sha256'],
        'source_binding_count': evidence['source_binding_count'],
        'checkpoint_generation': context['checkpoint']['generation'],
        'checkpoint_sha256': digest(context['checkpoint']),
        'checkpoint_file_sha256': file_sha(_modules()[1].CHECKPOINT),
        'accepted_receipts': evidence['accepted_receipts'],
        'authorized_dates': remaining,
        'attempt_policy': {'max_attempts': 1, 'retry_dates': []},
        'capacity_at_issue': evidence['capacity'],
        'issued_epoch': now_epoch, 'renewed_expires_epoch': renewed_expires_epoch,
        'authorization': {'permit_renewal_authorized': True,
                          'publication_recovery_authorized': False,
                          'sustained_production_authorized': True},
        'authorized_by': authorized_by.strip(),
    }
    body['renewal_id'] = digest(body)
    return body


def verify_live_renewal(value, *, context, now_epoch=None, expected_sha=None, worker=False,
                        parent_pid=None, controller=False):
    now_epoch = int(time.time()) if now_epoch is None else int(now_epoch)
    renewal = verify_envelope(value, expected_sha)
    from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery
    require(renewal.get('format') == FORMAT and renewal.get('issuer') == Path(__file__).name and
            renewal.get('issuer_sha256') == file_sha(Path(__file__)) and
            renewal.get('recovery_adapter_sha256') == file_sha(Path(recovery.__file__)) and
            renewal.get('controller_sha256') == file_sha(Path(_modules()[0].__file__)),
            'RENEWAL_CODE_BINDING_CHANGED')
    require(renewal.get('scope') == SCOPE and renewal.get('batch_id') == BATCH_ID and
            renewal.get('authorization') == {'permit_renewal_authorized': True,
                'publication_recovery_authorized': False,
                'sustained_production_authorized': True}, 'RENEWAL_SCOPE_OR_AUTHORITY_CHANGED')
    if controller:
        evidence = _check_context(context, now_epoch=now_epoch, controller=True)
    else:
        evidence = _check_context(context, now_epoch=now_epoch, worker=worker,
                                  parent_pid=parent_pid)
    require(renewal.get('parent_plan_sha256') == PARENT_PLAN_SHA and
            renewal.get('batch_plan_sha256') == BATCH_PLAN_SHA and
            renewal.get('batch_dates') == list(BATCH_DATES) and
            renewal.get('batch_manifest_path') == str(recovery.BATCH_MANIFEST.resolve()),
            'RENEWAL_PLAN_BINDING_CHANGED')
    lease = context['lease']
    require(renewal.get('lease_id') == LEASE_ID and renewal.get('run_id') == RUN_ID and
            renewal.get('owned_root') == lease.get('owned_root') and
            renewal.get('original_permit_sha256') == lease.get('permit_sha256') and
            renewal.get('original_permit_expires_epoch') == lease.get('permit', {}).get('expires_epoch'),
            'RENEWAL_LEASE_OR_PERMIT_CHANGED')
    require(renewal.get('source_bindings_sha256') == evidence['source_bindings_sha256'] and
            renewal.get('source_binding_count') == evidence['source_binding_count'] and
            renewal.get('accepted_receipts') == evidence['accepted_receipts'] and
            renewal.get('authorized_dates') == list(BATCH_DATES[3:]) and
            renewal.get('attempt_policy') == {'max_attempts': 1, 'retry_dates': []},
            'RENEWAL_EVIDENCE_OR_SCOPE_CHANGED')
    checkpoint = context['checkpoint']
    require(checkpoint.get('generation') >= renewal.get('checkpoint_generation', 0),
            'RENEWAL_CHECKPOINT_CHANGED')
    if checkpoint.get('generation') == renewal.get('checkpoint_generation'):
        require(digest(checkpoint) == renewal.get('checkpoint_sha256') and
                file_sha(recovery.CHECKPOINT) == renewal.get('checkpoint_file_sha256'),
                'RENEWAL_INITIAL_CHECKPOINT_CHANGED')
    initial_receipts = renewal.get('accepted_receipts', {})
    require(all(checkpoint.get('dates', {}).get(d, {}).get('receipt_sha256') == sha
                for d, sha in initial_receipts.items()), 'RENEWAL_ACCEPTED_PREFIX_CHANGED')
    issued = renewal.get('issued_epoch', 0)
    expiry = renewal.get('renewed_expires_epoch', 0)
    require(lease['permit']['expires_epoch'] <= issued <= now_epoch and
            issued < expiry <= issued + MAX_RENEWAL_SECONDS and now_epoch < expiry,
            'RENEWAL_EXPIRED_OR_WINDOW_INVALID')
    return True


def load_verified_renewal(path, expected_sha):
    require(Path(path).resolve() == RENEWAL_PATH.resolve(), 'RENEWAL_PATH_NOT_GOVERNED')
    require(RENEWAL_PATH.is_file(), 'RENEWAL_ARTIFACT_MISSING')
    return verify_envelope(read_json(RENEWAL_PATH), expected_sha)


def worker_command(batch_path, lease, date, renewal, worker_python=None):
    path = validated_batch_path(batch_path)
    require(lease == LEASE_ID and date in renewal.get('authorized_dates', []),
            'RENEWAL_WORKER_OUTSIDE_BATCH_SCOPE')
    # Match v103.fresh_worker: launch the current controller interpreter as a
    # direct child.  In a venv, _base_executable omits installed venv packages
    # such as zstandard and is not the controller's intended worker runtime.
    worker_python = worker_python or sys.executable
    require(Path(worker_python).is_file() and
            Path(worker_python).resolve() == Path(sys.executable).resolve(),
            'WORKER_INTERPRETER_MISMATCH')
    return [worker_python, '-B', str(Path(__file__)), '--worker',
            '--batch', str(path), '--renewal', str(RENEWAL_PATH),
            '--renewal-sha256', digest(renewal), '--lease', lease, '--date', date]


def worker_result(code, metric, tail):
    require(code == 0 and metric,
            'RENEWED_WORKER_FAILED:' + str(code) + ':' + tail)
    return metric


def _expiry_require(original):
    allowed = {'BATCH_PLAN_EXPIRED', 'PERMIT_EXPIRED', 'WRITER_PERMIT_EXPIRED',
               'PROMOTION_PERMIT_EXPIRED', 'METADATA_PERMIT_EXPIRED'}
    def guarded(condition, reason):
        if not condition and reason in allowed:
            scope = _ACTIVE_SCOPE.get()
            require(scope is not None and scope.get('lease_id') == LEASE_ID and
                    Path(scope.get('batch_path', '')).resolve() == _modules()[1].BATCH_MANIFEST.resolve() and
                    scope.get('renewal_id') and scope.get('expires_epoch', 0) > int(time.time()) and
                    set(scope.get('dates', [])) == set(BATCH_DATES[3:]),
                    'RENEWAL_NOT_AUTHORIZED_FOR_CURRENT_BATCH')
            return None
        return original(condition, reason)
    return guarded


@contextmanager
def runtime_guards(renewal):
    """Apply expiry relief only inside the exact 0056 execute/worker scope."""
    v103, recovery, gov, extent, promo100, promo101, publication = _modules()
    body = renewal
    expiry_body = dict(body); renewal_id = expiry_body.pop('renewal_id', None)
    require(renewal_id == digest(expiry_body) and body.get('scope') == SCOPE and
            body.get('lease_id') == LEASE_ID and body.get('renewed_expires_epoch', 0) > int(time.time()),
            'RENEWAL_NOT_AUTHORIZED')
    modules = (v103.batch, gov, extent, promo100, promo101, publication)
    with ExitStack() as stack:
        for module in dict.fromkeys(modules):
            original = module.require
            stack.callback(setattr, module, 'require', original)
            module.require = _expiry_require(original)
        writer_cls = extent.ExtentWriter
        original_init = writer_cls.__init__
        def renewed_init(self, governance, lease, aid, stream, newline, permit):
            original_init(self, governance, lease, aid, stream, newline, permit)
            if lease == LEASE_ID:
                artifact = governance.artifact(lease, aid)
                require(artifact.get('date') in body['authorized_dates'],
                        'RENEWAL_ARTIFACT_DATE_OUT_OF_SCOPE')
                self.expires = body['renewed_expires_epoch']
        writer_cls.__init__ = renewed_init
        stack.callback(setattr, writer_cls, '__init__', original_init)
        production_cls = extent.ProductionVolumeGovernance
        original_capacity = production_cls._capacity
        base_capacity = gov.VolumeGovernance._capacity
        def renewed_capacity(self, state, *, extra=0):
            started = time.perf_counter()
            try:
                for writer in self._writers:
                    lease = state['leases'].get(writer.lease)
                    scoped = (_ACTIVE_SCOPE.get() is not None and writer.lease == LEASE_ID and
                              writer.expires == body['renewed_expires_epoch'] and
                              int(time.time()) < body['renewed_expires_epoch'])
                    if not (lease and lease['status'] == 'RUNNING' and
                            (lease['permit']['expires_epoch'] > time.time() or scoped)):
                        writer.stopped.set()
                return base_capacity(self, state, extra=extra)
            except BaseException:
                for writer in self._writers:
                    writer.stopped.set()
                raise
            finally:
                self.measurements['capacity_checks'] += 1
                self.measurements['capacity_seconds'] += time.perf_counter() - started
        production_cls._capacity = renewed_capacity
        stack.callback(setattr, production_cls, '_capacity', original_capacity)

        original_fresh = v103.batch.fresh_worker
        def renewed_worker(governance, lease, date, manifest):
            if lease != LEASE_ID:
                return original_fresh(governance, lease, date, manifest)
            path = validated_batch_path(manifest)
            scope = _ACTIVE_SCOPE.get()
            require(scope is not None and date in body['authorized_dates'] and
                    scope.get('lease_id') == lease and
                    Path(scope.get('batch_path', '')).resolve() == path,
                    'RENEWAL_WORKER_OUTSIDE_BATCH_SCOPE')
            live = _live_context()
            verify_live_renewal(envelope(body), context=live, expected_sha=digest(body),
                                controller=True)
            command = worker_command(path, lease, date, body)
            process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding='utf-8')
            tail = ''; metric = {}
            for line in process.stdout:
                tail = (tail + line)[-65536:]
                if line.startswith('BATCH_WORKER_RESULT '):
                    metric = json.loads(line.partition(' ')[2])
                else:
                    print(line.rstrip(), flush=True)
            code = process.wait()
            return worker_result(code, metric, tail)
        v103.batch.fresh_worker = renewed_worker
        stack.callback(setattr, v103.batch, 'fresh_worker', original_fresh)

        controller = v103.batch.BatchController
        original_execute = controller.execute
        def scoped_execute(self, *args, **kwargs):
            if (self.m.get('lease') != LEASE_ID or
                    Path(self.path).resolve() != recovery.BATCH_MANIFEST.resolve()):
                return original_execute(self, *args, **kwargs)
            require(self.m.get('plan_sha256') == BATCH_PLAN_SHA and
                    self.m.get('plan', {}).get('dates') == list(BATCH_DATES),
                    'RENEWAL_CONTROLLER_BATCH_CHANGED')
            scope = {'lease_id': LEASE_ID, 'batch_path': str(recovery.BATCH_MANIFEST.resolve()),
                     'dates': list(body['authorized_dates']), 'renewal_id': body['renewal_id'],
                     'expires_epoch': body['renewed_expires_epoch']}
            token = _ACTIVE_SCOPE.set(scope)
            try:
                return original_execute(self, *args, **kwargs)
            finally:
                _ACTIVE_SCOPE.reset(token)
        controller.execute = scoped_execute
        stack.callback(setattr, controller, 'execute', original_execute)
        yield


def _issue_live(args):
    require(args.authorize_renewal, 'EXPLICIT_RENEWAL_AUTHORIZATION_REQUIRED')
    require(args.authorized_by and args.authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    require(args.parent_plan_sha256 == PARENT_PLAN_SHA and
            args.batch_plan_sha256 == BATCH_PLAN_SHA and args.lease == LEASE_ID,
            'RENEWAL_ARGUMENT_BINDING_MISMATCH')
    v103, recovery, *_ = _modules()
    with v103.continuation.single_operator(recovery.PARENT_MANIFEST):
        governance = v103.batch.state_governance()
        with governance.transaction() as live_state:
            context = _live_context(state=live_state)
            now = int(time.time())
            if RENEWAL_PATH.is_file():
                existing = read_json(RENEWAL_PATH)
                body = verify_envelope(existing)
                verify_live_renewal(existing, context=context, now_epoch=now,
                                    expected_sha=existing['sha256'])
                require(body.get('authorized_by') == args.authorized_by.strip() and
                        body.get('renewed_expires_epoch') == args.expires_epoch,
                        'CONFLICTING_RENEWAL_EXISTS')
                return {'is_ready': True,
                        'decision': 'SUSTAIN103_BATCH0056_SUSTAINED_RENEWAL_REUSED',
                        'renewal_path': str(RENEWAL_PATH),
                        'renewal_sha256': existing['sha256'],
                        'authorized_dates': body['authorized_dates'], 'scope': SCOPE,
                        'worker_launched': False, 'production_executed': False}
            body = build_renewal(context=context, now_epoch=now,
                renewed_expires_epoch=args.expires_epoch, authorized_by=args.authorized_by)
            record = envelope(body)
            verify_live_renewal(record, context=context, now_epoch=now,
                                expected_sha=record['sha256'])
            # Reuse the existing immutable publication primitive while the
            # capacity/state lock is held; the old permit and lease stay intact.
            from tools.workflow.historical_replay.renew_sustained_active_lease_permit_v100 import atomic_issue
            sha = atomic_issue(RENEWAL_PATH, body)
    return {'is_ready': True, 'decision': 'SUSTAIN103_BATCH0056_SUSTAINED_RENEWAL_ISSUED',
            'renewal_path': str(RENEWAL_PATH), 'renewal_sha256': sha,
            'authorized_dates': body['authorized_dates'], 'scope': SCOPE,
            'publication_recovery_authorized': False, 'sustained_production_authorized': True,
            'worker_launched': False, 'production_executed': False}


def _resume_live(args):
    require(args.authorize_sustained, 'EXPLICIT_SUSTAINED_AUTHORIZATION_REQUIRED')
    require(args.run and Path(args.run).resolve() == _modules()[1].PARENT_MANIFEST.resolve(),
            'RUN_MANIFEST_MISMATCH')
    require(args.plan_sha256 == PARENT_PLAN_SHA and args.batch_plan_sha256 == BATCH_PLAN_SHA and
            args.lease == LEASE_ID, 'CONTINUATION_ARGUMENT_BINDING_MISMATCH')
    validated_batch_path(args.batch)
    require(args.renewal and args.renewal_sha256, 'RENEWAL_EVIDENCE_REQUIRED')
    v103, recovery, *_ = _modules()
    with v103.continuation.single_operator(Path(args.run).resolve()):
        body = load_verified_renewal(args.renewal, args.renewal_sha256)
        context = _live_context()
        verify_live_renewal(envelope(body), context=context,
                            expected_sha=args.renewal_sha256)
        state = v103.continuation.b.load_manifest(Path(args.run).resolve())
        require(state.get('plan_sha256') == PARENT_PLAN_SHA and
                digest(state.get('plan')) == PARENT_PLAN_SHA,
                'PARENT_CONTINUATION_PLAN_CHANGED')
        governance = v103.batch.state_governance()
        with runtime_guards(body):
            v103.continuation.advance(state, Path(args.run).resolve(), governance,
                                      resume=True, authorize_sustained=True)
        return v103.continuation.terminal(state)


def _worker_live(args):
    require(args.lease == LEASE_ID and args.date in BATCH_DATES[3:],
            'WORKER_ARGUMENT_BINDING_MISMATCH')
    batch_path = validated_batch_path(args.batch)
    require(args.renewal and args.renewal_sha256, 'RENEWAL_EVIDENCE_REQUIRED')
    body = load_verified_renewal(args.renewal, args.renewal_sha256)
    context = _live_context()
    verify_live_renewal(envelope(body), context=context, expected_sha=args.renewal_sha256,
                        worker=True, parent_pid=os.getppid())
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    scope = {'lease_id': LEASE_ID, 'batch_path': str(batch_path),
             'dates': list(body['authorized_dates']), 'renewal_id': body['renewal_id'],
             'expires_epoch': body['renewed_expires_epoch'], 'date': args.date}
    token = _ACTIVE_SCOPE.set(scope)
    try:
        with runtime_guards(body):
            sys.argv = [str(Path(v103.__file__)), '--worker', '--state', str(STATE_ROOT),
                        '--batch', str(batch_path), '--lease', LEASE_ID, '--date', args.date]
            return v103.batch.main()
    finally:
        _ACTIVE_SCOPE.reset(token)


def write_terminal(result):
    TERMINAL_DIR.mkdir(parents=True, exist_ok=True)
    (TERMINAL_DIR / 'compact_result.txt').write_text(
        ''.join(k + ': ' + json.dumps(v, sort_keys=True) + '\n' for k, v in result.items()),
        encoding='utf-8')
    blockers = result.get('blockers', [])
    (TERMINAL_DIR / 'errors.txt').write_text(
        json.dumps(blockers, indent=2, sort_keys=True) + '\n' if blockers else '', encoding='utf-8')
    (TERMINAL_DIR / 'run_console.txt').write_text(
        json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--issue-renewal', action='store_true')
    modes.add_argument('--resume-renewed', action='store_true')
    modes.add_argument('--worker', action='store_true')
    parser.add_argument('--authorize-renewal', action='store_true')
    parser.add_argument('--authorize-sustained', action='store_true')
    parser.add_argument('--authorized-by')
    parser.add_argument('--expires-epoch', type=int)
    parser.add_argument('--parent-plan-sha256')
    parser.add_argument('--plan-sha256')
    parser.add_argument('--batch-plan-sha256')
    parser.add_argument('--run')
    parser.add_argument('--batch')
    parser.add_argument('--lease')
    parser.add_argument('--date')
    parser.add_argument('--renewal')
    parser.add_argument('--renewal-sha256')
    args = parser.parse_args(argv)
    try:
        if args.issue_renewal:
            require(args.expires_epoch is not None, 'EXPLICIT_RENEWAL_EXPIRY_REQUIRED')
            result = _issue_live(args)
        elif args.worker:
            return _worker_live(args)
        else:
            result = _resume_live(args)
        write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        return 0
    except BaseException as error:
        result = {'is_ready': False, 'decision': 'SUSTAIN103_BATCH0056_RENEWAL_BLOCKED',
                  'blocker_count': 1, 'blocker': type(error).__name__ + ':' + str(error),
                  'worker_launched': False, 'production_executed': False}
        if not args.worker:
            write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
