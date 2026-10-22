from __future__ import annotations

from contextlib import ExitStack, nullcontext
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import threading
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from tools.workflow.historical_replay import sustain103_batch0056_publication_permit_renewal_v100 as renewal
from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery


def _new_temp_root():
    parent = ROOT / '.isolated'
    parent.mkdir(exist_ok=True)
    path = parent / ('s103renew_' + uuid.uuid4().hex[:12])
    path.mkdir()
    return path


def _cleanup_temp_root(path):
    try:
        shutil.rmtree(path)
    except PermissionError:
        pass


def _fixture(directory):
    root = Path(directory).resolve()
    stack = ExitStack()
    pins = {'source/one.py': 'a' * 64, 'source/two.py': 'b' * 64}
    parent_plan = {'source_pins': pins}
    parent_sha = renewal.digest(parent_plan)
    permit = {'scope': 'BOUNDED_BATCH',
              'run_id': 'capacity_capped_v100_sustain103_0056',
              'dates': [renewal.DATE], 'max_attempts': 1, 'retry_dates': [],
              'expires_epoch': int(__import__('time').time()) - 30,
              'manifest_sha256': 'c' * 64}
    permit_sha = renewal.digest(permit)
    batch_plan = {'source_pins': pins, 'permit': permit,
                  'permit_sha256': permit_sha, 'dates': [renewal.DATE],
                  'whole_history_authorized': False}
    batch_sha = renewal.digest(batch_plan)
    parent_manifest = root / 'run_manifest.json'
    batch_manifest = root / 'batch_manifest.json'
    parent_manifest.write_text('{}\n', encoding='ascii')
    batch_manifest.write_text('{}\n', encoding='ascii')
    for module, name, value in (
        (recovery, 'PARENT_PLAN_SHA', parent_sha),
        (recovery, 'BATCH_PLAN_SHA', batch_sha),
        (recovery, 'PARENT_MANIFEST', parent_manifest),
        (recovery, 'BATCH_MANIFEST', batch_manifest),
        (renewal, 'PARENT_PLAN_SHA', parent_sha),
        (renewal, 'BATCH_PLAN_SHA', batch_sha),
        (renewal, 'RENEWAL_PATH', root / 'renewal.json'),
        (renewal, 'TERMINAL_DIR', root / 'issuer_terminal'),
    ):
        stack.enter_context(patch.object(module, name, value))

    checkpoint = {'generation': 2, 'dates': {
        '2023-06-21': {'state': 'COMPLETE_ACCEPTED',
                       'receipt_sha256': recovery.JUNE21_RECEIPT},
        '2023-06-23': {'state': 'COMPLETE_ACCEPTED',
                       'receipt_sha256': recovery.JUNE23_RECEIPT}}}
    checkpoint_path = root / 'checkpoint.json'
    checkpoint_path.write_text(json.dumps(checkpoint, sort_keys=True) + '\n', encoding='ascii')
    stack.enter_context(patch.object(recovery, 'CHECKPOINT', checkpoint_path))
    stack.enter_context(patch.object(recovery, 'CHECKPOINT_SHA256', renewal.digest(checkpoint)))
    stack.enter_context(patch.object(recovery, 'CHECKPOINT_FILE_SHA256',
                                     hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()))

    records = [{'artifact_id': f'{index:032x}', 'stored_sha256': f'{index + 1:064x}',
                'raw_sha256': f'{index + 101:064x}', 'path': str(root / f'{index}.zst')}
               for index in range(19)]
    archive_sha = renewal.digest(records)
    stack.enter_context(patch.object(recovery, 'ARCHIVE_INVENTORY_SHA256', archive_sha))
    parent = {'phase': 'RUNNING', 'active_batch': str(batch_manifest),
              'plan': parent_plan, 'plan_sha256': parent_sha}
    batch = {'phase': 'RUNNING', 'active_date': renewal.DATE,
             'lease': renewal.LEASE_ID, 'plan': batch_plan,
             'plan_sha256': batch_sha, 'selected_dates': [renewal.DATE]}
    lease = {'run_id': permit['run_id'], 'status': 'RUNNING',
             'active_date': renewal.DATE, 'permit': permit,
             'permit_sha256': permit_sha, 'owned_root': str(root / 'owned'),
             'peak_cap': 1024**3, 'allocated_bytes': 1024,
             'stop_remaining': 64 * 1024**2,
             'owner': {'pid': 2_000_000_000, 'start': 1}, 'workers': [],
             'dates': {renewal.DATE: {'state': 'RUNNING', 'attempts': 1,
                                      'attempt_id': renewal.ATTEMPT_ID,
                                      'start_allocated': 512}},
             'accounting': {}, 'publication': None, 'artifacts': {}}
    state = {'leases': {renewal.LEASE_ID: lease}}
    disposition = {'format': recovery.FORMAT, 'date': renewal.DATE,
        'attempt_id': renewal.ATTEMPT_ID, 'lease_id': renewal.LEASE_ID,
        'parent_plan_sha256': parent_sha, 'batch_plan_sha256': batch_sha,
        'authorization': {'failed_state_disposition_authorized': True,
                          'publication_recovery_authorized': False,
                          'sustained_production_authorized': False},
        'source_bindings': {'sha256': renewal.digest(pins), 'count': len(pins)},
        'archive_inventory': {'count': 19, 'sha256': archive_sha, 'records': records}}
    context = {'parent': parent, 'batch': batch, 'lease': lease,
               'state': state, 'checkpoint': checkpoint}
    source_patch = patch.object(recovery, '_source_bindings',
        side_effect=lambda p, b, *, verify_files=True:
            (renewal.digest(p['plan']['source_pins']), p['plan']['source_pins']))
    stack.enter_context(source_patch)
    stack.enter_context(patch.object(recovery, 'process_identity', lambda _pid=None: None))
    return stack, context, disposition, renewal.digest(disposition), permit_sha


def _set_up_cli(context, disposition, disposition_sha, root, *,
                patch_receipt=True, patch_progress=True):
    """Bind the real CLI entry points to an isolated in-memory production image."""
    root = Path(root)
    recovery.DISPOSITION_PATH = root / 'disposition.json'
    recovery.DISPOSITION_PATH.write_text(json.dumps(
        {'disposition': disposition, 'sha256': disposition_sha}), encoding='utf-8')
    recovery.TERMINAL_DIR = root / 'recovery_terminal'
    renewal.TERMINAL_DIR = root / 'issuer_terminal'
    renewal.RENEWAL_PATH = root / 'renewal.json'
    recovery._context = lambda state=None: context
    if patch_receipt:
        recovery._verify_receipt = lambda envelope, expected_sha=None: (
            disposition if envelope.get('sha256') == disposition_sha and
            (expected_sha is None or expected_sha == disposition_sha)
            else (_ for _ in ()).throw(recovery.StorageBlocked('FIXTURE_RECEIPT_MISMATCH')))

    def validate_progress(ctx, body, *, receipt_sha, permit_renewal=None):
        if permit_renewal is None:
            raise recovery.StorageBlocked('FIXTURE_RENEWAL_REQUIRED')
        envelope, expected_sha = permit_renewal
        renewal.verify_live_renewal(envelope, context=ctx, disposition=body,
            disposition_sha256=receipt_sha, expected_sha=expected_sha)
        return True

    if patch_progress:
        recovery._verify_recovery_progress = validate_progress
    class Governance:
        def transaction(self):
            return nullcontext(context['state'])
        def snapshot(self):
            return context['state']
    governance = Governance()
    recovery.recovery_batch.state_governance = lambda: governance
    recovery.v103.continuation.single_operator = lambda _path: nullcontext()
    recovery._capacity_check = lambda *_args, **_kwargs: None
    recovery._verify_archive_payloads = lambda *_args, **_kwargs: (
        (_ for _ in ()).throw(recovery.StorageBlocked('ISOLATED_ARCHIVE_BOUNDARY')))
    return governance


def _upgrade_full_recovery_fixture(root, stack):
    fixture_path = ROOT / 'tests' / 'test_sustain103_june26_reader_recovery_v100.py'
    spec = importlib.util.spec_from_file_location('sustain103_reader_recovery_fixture',
                                                   fixture_path)
    fixture_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture_module)
    _fixture_stack, disposition_envelope, context, state, _stage = \
        fixture_module._recovery_progress_fixture(root)
    stack.enter_context(_fixture_stack)
    body = disposition_envelope['disposition']
    original_parent = body['original_parent']
    original_batch = body['original_batch']
    original_lease = body['original_lease']
    permit = original_lease['permit']
    permit['expires_epoch'] = int(__import__('time').time()) - 60
    permit['scope'] = 'BOUNDED_BATCH'
    permit['run_id'] = 'capacity_capped_v100_sustain103_0056'
    permit['dates'] = [renewal.DATE]
    permit['max_attempts'] = 1
    permit['retry_dates'] = []
    original_lease['permit_sha256'] = renewal.digest(permit)

    parent_manifest = Path(root) / 'run_manifest.json'
    batch_manifest = Path(root) / 'batch_manifest.json'
    parent_manifest.write_text('{}\n', encoding='ascii')
    batch_manifest.write_text('{}\n', encoding='ascii')
    stack.enter_context(patch.object(recovery, 'PARENT_MANIFEST', parent_manifest))
    stack.enter_context(patch.object(recovery, 'BATCH_MANIFEST', batch_manifest))
    parent_plan = original_parent['plan']
    parent_plan_sha = renewal.digest(parent_plan)
    original_parent.update(phase='FAILED_BLOCKED', active_batch=str(batch_manifest),
                           plan_sha256=parent_plan_sha)
    batch_plan = {'source_pins': parent_plan['source_pins'], 'permit': permit,
                  'permit_sha256': original_lease['permit_sha256'],
                  'dates': [renewal.DATE], 'whole_history_authorized': False}
    batch_plan_sha = renewal.digest(batch_plan)
    original_batch.update(phase='FAILED_BLOCKED', active_date=renewal.DATE,
                          lease=renewal.LEASE_ID, plan=batch_plan,
                          plan_sha256=batch_plan_sha, selected_dates=[renewal.DATE])
    original_lease['active_date'] = None
    original_lease['status'] = 'FAILED_BLOCKED'
    original_lease['run_id'] = permit['run_id']
    original_lease.setdefault('allocated_bytes', 0)
    original_lease.setdefault('peak_cap', 10**9)
    original_lease.setdefault('stop_remaining', 64 * 1024**2)
    original_lease['error'] = {'fixture': True}
    original_lease['dates'][renewal.DATE].update(state='FAILED_BLOCKED', attempts=1,
                                                attempt_id=renewal.ATTEMPT_ID)
    body.update(parent_plan_sha256=parent_plan_sha,
                batch_plan_sha256=batch_plan_sha)
    body['permit_authority'].update(scope='BOUNDED_BATCH',
        permit_sha256=original_lease['permit_sha256'], expires_epoch=permit['expires_epoch'])
    body['original_parent_digest'] = renewal.digest(original_parent)
    body['original_batch_digest'] = renewal.digest(original_batch)
    body['original_lease_digest'] = renewal.digest(original_lease)
    new_hashes = {
        'PARENT_PLAN_SHA': parent_plan_sha,
        'BATCH_PLAN_SHA': batch_plan_sha,
        'PARENT_FAILED_DIGEST': body['original_parent_digest'],
        'BATCH_FAILED_DIGEST': body['original_batch_digest'],
        'LEASE_FAILED_DIGEST': body['original_lease_digest'],
    }
    for module in (recovery, renewal):
        for name, value in new_hashes.items():
            if hasattr(module, name):
                stack.enter_context(patch.object(module, name, value))
    disposition_envelope['sha256'] = recovery.digest(body)
    receipt_sha = disposition_envelope['sha256']
    context['parent'] = recovery._target_parent(original_parent, receipt_sha)
    context['batch'] = recovery._target_batch(original_batch, receipt_sha)
    context['lease'] = recovery._target_lease(original_lease, receipt_sha)
    state['leases'][renewal.LEASE_ID] = context['lease']
    return disposition_envelope, context, state


def _renewal_to_recovery_worker(directory):
    root = Path(directory).resolve()
    stack = ExitStack()
    try:
        disposition_envelope, context, state = _upgrade_full_recovery_fixture(root, stack)
        disposition = disposition_envelope['disposition']
        disposition_sha = disposition_envelope['sha256']
        original_permit_sha = context['lease']['permit_sha256']
        _set_up_cli(context, disposition, disposition_sha, root,
                    patch_receipt=False, patch_progress=False)
        recovery.DISPOSITION_PATH.write_text(json.dumps(disposition_envelope), encoding='utf-8')
        now = int(__import__('time').time())
        expires = now + 3600
        args = ['--issue-renewal', '--authorize-renewal',
                '--authorized-by', 'isolated-operator', '--expires-epoch', str(expires),
                '--parent-plan-sha256', renewal.PARENT_PLAN_SHA,
                '--batch-plan-sha256', renewal.BATCH_PLAN_SHA,
                '--lease', renewal.LEASE_ID, '--attempt-id', renewal.ATTEMPT_ID,
                '--disposition-sha256', disposition_sha]
        assert renewal.main(args) == 0
        issued = json.loads(renewal.RENEWAL_PATH.read_text(encoding='utf-8'))
        issued_bytes = renewal.RENEWAL_PATH.read_bytes()
        assert issued['renewal']['scope'] == renewal.SCOPE
        assert issued['renewal']['authorization']['publication_recovery_authorized'] is False
        assert issued['renewal']['authorization']['sustained_production_authorized'] is False
        assert context['lease']['permit_sha256'] == original_permit_sha
        assert renewal.main(args) == 0
        reused = json.loads((renewal.TERMINAL_DIR / 'run_console.txt').read_text(
            encoding='utf-8'))
        assert reused['decision'] == 'SUSTAIN103_BATCH0056_PUBLICATION_RENEWAL_REUSED'
        assert renewal.RENEWAL_PATH.read_bytes() == issued_bytes
        conflict_args = list(args)
        conflict_args[conflict_args.index('--expires-epoch') + 1] = str(expires + 1)
        assert renewal.main(conflict_args) == 2
        assert renewal.RENEWAL_PATH.read_bytes() == issued_bytes

        recovery.TERMINAL_DIR = root / 'recovery_terminal'
        cmd = ['--recover-publication', '--authorize-publication-recovery',
               '--run', str(recovery.PARENT_MANIFEST), '--batch', str(recovery.BATCH_MANIFEST),
               '--plan-sha256', renewal.PARENT_PLAN_SHA,
               '--batch-plan-sha256', renewal.BATCH_PLAN_SHA,
               '--lease', renewal.LEASE_ID, '--attempt-id', renewal.ATTEMPT_ID,
               '--disposition-sha256', disposition_sha,
               '--renewal', str(renewal.RENEWAL_PATH),
               '--renewal-sha256', issued['sha256']]
        assert recovery.main(cmd) == 2
        result = json.loads((recovery.TERMINAL_DIR / 'run_console.txt').read_text(
            encoding='utf-8'))
        assert 'ISOLATED_ARCHIVE_BOUNDARY' in result['blockers'][0], result
        assert result['worker_launched'] is False
        assert result['historical_reconstruction_executed'] is False
        assert context['lease']['permit_sha256'] == original_permit_sha
        print('windows_cli_renewal_to_recovery=PASS next_boundary=archive_integrity '
              'publication=NOT_EXECUTED')
    finally:
        stack.close()


class Batch0056PublicationRenewalTests(unittest.TestCase):
    def setUp(self):
        self.root = _new_temp_root()
        self.stack, self.context, self.disposition, self.disposition_sha, self.permit_sha = \
            _fixture(self.root)
        self.now = int(__import__('time').time())
        self.payload = renewal.build_renewal(context=self.context,
            disposition=self.disposition, disposition_sha256=self.disposition_sha,
            now_epoch=self.now, renewed_expires_epoch=self.now + 3600,
            authorized_by='isolated-operator')
        self.envelope = renewal.envelope(self.payload)
        self.addCleanup(self.stack.close)
        self.addCleanup(_cleanup_temp_root, self.root)

    def verify(self, *, context=None, envelope=None, now=None, expected_sha=None):
        return renewal.verify_live_renewal(envelope or self.envelope,
            context=context or self.context, disposition=self.disposition,
            disposition_sha256=self.disposition_sha,
            now_epoch=self.now if now is None else now,
            expected_sha=self.envelope['sha256'] if expected_sha is None else expected_sha)

    def test_valid_renewal_is_exactly_publication_only(self):
        self.assertTrue(self.verify())
        self.assertEqual(self.payload['scope'], 'PUBLICATION_RECOVERY_ONLY')
        self.assertEqual(self.payload['date'], '2023-06-26')
        self.assertEqual(self.payload['attempt_count'], 1)
        self.assertEqual(self.payload['retry_dates'], [])
        self.assertFalse(self.payload['authorization']['publication_recovery_authorized'])
        self.assertFalse(self.payload['authorization']['sustained_production_authorized'])

    def test_wrong_lease_batch_plan_and_original_permit_rejected(self):
        context = dict(self.context)
        context['state'] = {'leases': {}}
        with self.assertRaisesRegex(RuntimeError, 'RENEWAL_LEASE_IDENTITY_MISMATCH'):
            self.verify(context=context)
        context = dict(self.context)
        context['batch'] = dict(self.context['batch'], lease='wrong-lease')
        with self.assertRaisesRegex(RuntimeError, 'BATCH0056_BINDING_CHANGED'):
            self.verify(context=context)
        context = dict(self.context)
        context['parent'] = dict(self.context['parent'], plan_sha256='0' * 64)
        with self.assertRaisesRegex(RuntimeError, 'PARENT_PLAN_BINDING_CHANGED'):
            self.verify(context=context)
        context = dict(self.context)
        context['lease'] = dict(self.context['lease'], permit_sha256='0' * 64)
        context['state'] = {'leases': {renewal.LEASE_ID: context['lease']}}
        with self.assertRaisesRegex(RuntimeError, 'ORIGINAL_PERMIT_BINDING_CHANGED'):
            self.verify(context=context)

    def test_source_checkpoint_and_disposition_binding_changes_rejected(self):
        original = recovery._source_bindings
        recovery._source_bindings = lambda *_args, **_kwargs: ('f' * 64, {'changed.py': 'f' * 64})
        try:
            with self.assertRaisesRegex(RuntimeError, 'SOURCE_BINDING_MAP_CHANGED'):
                self.verify()
        finally:
            recovery._source_bindings = original
        context = dict(self.context)
        context['checkpoint'] = dict(self.context['checkpoint'], generation=3)
        with self.assertRaisesRegex(RuntimeError, 'ACCEPTED_CHECKPOINT_BINDING_CHANGED'):
            self.verify(context=context)
        changed_disposition = dict(self.disposition, attempt_id='f' * 32)
        with self.assertRaisesRegex(RuntimeError, 'DISPOSITION_AUTHORITY_CHANGED'):
            renewal.verify_live_renewal(self.envelope, context=self.context,
                disposition=changed_disposition, disposition_sha256=self.disposition_sha,
                now_epoch=self.now, expected_sha=self.envelope['sha256'])
        with self.assertRaisesRegex(RuntimeError, 'RENEWAL_SHA_MISMATCH'):
            self.verify(expected_sha='0' * 64)

    def test_corrupt_old_batch0054_renewal_and_expired_authorization_rejected(self):
        corrupt = json.loads(json.dumps(self.envelope))
        corrupt['renewal']['lease_id'] = 'wrong'
        with self.assertRaisesRegex(RuntimeError, 'RENEWAL_ENVELOPE_CORRUPT'):
            self.verify(envelope=corrupt)
        old = {'format': 'SUSTAIN103_ACTIVE_LEASE_PERMIT_RENEWAL_V100',
               'lease_id': 'a8375546b0cb4b1ba570b099c33abd65',
               'renewed_expires_epoch': self.now + 3600}
        old['renewal_id'] = renewal.digest(old)
        old_envelope = renewal.envelope(old)
        with self.assertRaisesRegex(RuntimeError, 'RENEWAL_CODE_BINDING_CHANGED'):
            self.verify(envelope=old_envelope, expected_sha=old_envelope['sha256'])
        with self.assertRaisesRegex(RuntimeError, 'RENEWAL_EXPIRED_OR_WINDOW_INVALID'):
            self.verify(now=self.payload['renewed_expires_epoch'])

    def test_live_owner_and_capacity_failure_rejected(self):
        old_identity = recovery.process_identity
        recovery.process_identity = lambda pid=None: {'pid': pid, 'start': 1}
        try:
            with self.assertRaisesRegex(RuntimeError, 'CONTROLLER_STILL_OWNED'):
                self.verify()
        finally:
            recovery.process_identity = old_identity
        original = renewal.shutil.disk_usage
        renewal.shutil.disk_usage = lambda _path: type('Usage', (), {'free': 1})()
        try:
            with self.assertRaisesRegex(RuntimeError, 'CURRENT_CAPACITY_DENIED'):
                self.verify()
        finally:
            renewal.shutil.disk_usage = original

    def test_immutable_issue_is_idempotent_conflict_safe_and_interrupt_resumable(self):
        path = self.root / 'sidecar.json'
        def interrupt(phase):
            if phase == 'AFTER_DURABLE_TEMP':
                raise RuntimeError('simulated interruption')
        with self.assertRaisesRegex(RuntimeError, 'simulated interruption'):
            renewal.atomic_issue(path, self.payload, inject=interrupt)
        self.assertFalse(path.exists())
        self.assertEqual(len(list(self.root.glob('sidecar.json.pending.*'))), 1)
        sha = renewal.atomic_issue(path, self.payload)
        self.assertEqual(sha, self.envelope['sha256'])
        self.assertEqual(renewal.atomic_issue(path, self.payload), sha)
        changed = dict(self.payload, authorized_by='different-operator')
        changed.pop('renewal_id')
        changed['renewal_id'] = renewal.digest(changed)
        with self.assertRaisesRegex(RuntimeError, 'CONFLICTING_RENEWAL_EXISTS'):
            renewal.atomic_issue(path, changed)

    def test_concurrent_identical_issuance_is_single_immutable_record(self):
        path = self.root / 'concurrent.json'
        barrier = threading.Barrier(2)
        results, errors = [], []
        def issue():
            try:
                barrier.wait(timeout=5)
                results.append(renewal.atomic_issue(path, self.payload))
            except BaseException as error:
                errors.append(error)
        threads = [threading.Thread(target=issue) for _ in range(2)]
        for thread in threads: thread.start()
        for thread in threads: thread.join(timeout=10)
        self.assertFalse(errors, errors)
        self.assertEqual(results, [self.envelope['sha256']] * 2)
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['sha256'],
                         self.envelope['sha256'])

    def test_expiry_guard_is_scoped_and_restored(self):
        from signalforge.runtime import storage_governance_v100 as gov
        original = gov.require
        with renewal.publication_expiry_guards(self.payload):
            gov.require(False, 'PERMIT_EXPIRED')
            with self.assertRaises(Exception):
                gov.require(False, 'DATE_NOT_PERMITTED')
        self.assertIs(gov.require, original)
        with self.assertRaises(Exception):
            gov.require(False, 'PERMIT_EXPIRED')

    def test_direct_script_import_and_windows_renewal_to_recovery_cli_boundary(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        help_result = subprocess.run([sys.executable, '-B', str(renewal.Path(renewal.__file__)),
                                      '--help'], cwd=ROOT, env=env, capture_output=True,
                                      text=True, timeout=30)
        self.assertEqual(help_result.returncode, 0,
                         help_result.stdout + '\n' + help_result.stderr)
        temp = _new_temp_root()
        try:
            result = subprocess.run([sys.executable, '-B', str(Path(__file__)),
                                     '--renewal-to-recovery-worker', str(temp)],
                                    cwd=ROOT, env=env, capture_output=True, text=True,
                                    timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + '\n' + result.stderr)
            self.assertIn('windows_cli_renewal_to_recovery=PASS', result.stdout)
            self.assertIn('publication=NOT_EXECUTED', result.stdout)
        finally:
            _cleanup_temp_root(temp)


if __name__ == '__main__' and len(sys.argv) == 3 and \
        sys.argv[1] == '--renewal-to-recovery-worker':
    _renewal_to_recovery_worker(sys.argv[2])
elif __name__ == '__main__':
    unittest.main()
