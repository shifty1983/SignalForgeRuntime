from __future__ import annotations

from contextlib import ExitStack, contextmanager
import ast
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from signalforge.runtime.storage_governance_v100 import NativeFile, RetentionClass as RC
from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as recovery


@contextmanager
def fixture_temp_directory(prefix):
    isolated = ROOT / '.isolated'
    isolated.mkdir(exist_ok=True)
    path = isolated / (prefix + uuid.uuid4().hex[:12])
    path.mkdir()
    try:
        yield str(path)
    finally:
        try:
            shutil.rmtree(path)
        except PermissionError:
            # Windows scanners can briefly hold an isolated fixture open.
            # Leave that uniquely named test directory for normal OS cleanup.
            pass


def winerror5():
    return ctypes.WinError(5) if hasattr(ctypes, 'WinError') else PermissionError(5, 'Access is denied')


def _valid_receipt_fixture(temp_root, *, max_attempts=1):
    pins = {f'source/{index:02}.py': f'{index + 1:064x}' for index in range(73)}
    parent = {'plan': {'source_pins': pins}}
    batch = {'plan': {'source_pins': pins}}
    cp = {'generation': 2, 'dates': {
        '2023-06-21': {'state': 'COMPLETE_ACCEPTED',
                       'receipt_sha256': recovery.JUNE21_RECEIPT,
                       'bundle': str(temp_root / 'accepted/2023-06-21/a')},
        '2023-06-23': {'state': 'COMPLETE_ACCEPTED',
                       'receipt_sha256': recovery.JUNE23_RECEIPT,
                       'bundle': str(temp_root / 'accepted/2023-06-23/a')},
    }}
    worker_path = str((temp_root / 'worker_result_production_v100.json').absolute())
    permit = {'scope': 'BOUNDED_BATCH', 'run_id': 'fixture-run',
              'dates': [recovery.DATE], 'max_attempts': max_attempts,
              'retry_dates': [], 'expires_epoch': 4_000_000_000,
              'failed_lease_disposition_sha256':
                  recovery.batch_api.sha(Path(recovery.v103.ADDON)),
              'failed_lease_guard_amendment_sha256':
                  recovery.batch_api.sha(Path(recovery.v103.CORE))}
    lease = {'run_id': 'fixture-run', 'status': 'FAILED_BLOCKED',
             'permit': permit, 'permit_sha256': recovery.digest(permit),
             'dates': {recovery.DATE: {'state': 'FAILED_BLOCKED', 'attempts': 1,
                                       'attempt_id': recovery.ATTEMPT_ID}},
             'artifacts': {recovery.WORKER_RESULT_ARTIFACT_ID: {
                 'file_id': 'fixture-volume:worker', 'path': worker_path}}}
    stop = {'status': 'FAILED_BLOCKED'}
    archive_records = [{'artifact_id': f'{index:032x}', 'path': str(temp_root / f'{index}.zst'),
                        'file_id': f'fixture-volume:{index}', 'stored_sha256': f'{index + 1:064x}',
                        'raw_sha256': f'{index + 101:064x}', 'logical_bytes': index + 1,
                        'allocated_bytes': 4096, 'raw_bytes': index + 10, 'codec': 'zstd',
                        'hash_state': 'SEALED_EXACT',
                        'storage_class': RC.REQUIRED_ACCEPTED_EVIDENCE}
                       for index in range(19)]
    patches = {
        'PARENT_FAILED_DIGEST': recovery.digest(parent),
        'BATCH_FAILED_DIGEST': recovery.digest(batch),
        'LEASE_FAILED_DIGEST': recovery.digest(lease),
        'STOP_SHA256': recovery.digest(stop),
        'CHECKPOINT_SHA256': recovery.digest(cp),
        'CHECKPOINT_FILE_SHA256': 'f' * 64,
        'ARCHIVE_INVENTORY_SHA256': recovery.digest(archive_records),
        'CHECKPOINT': temp_root / 'checkpoint.json',
        'STOP_PATH': temp_root / 'stop.json',
    }
    stack = ExitStack()
    for name, value in patches.items():
        stack.enter_context(patch.object(recovery, name, value))
    body = {
        'format': recovery.FORMAT, 'event': recovery.EVENT,
        'continuation': 'sustain103', 'batch_id': recovery.BATCH_ID,
        'batch_plan_sha256': recovery.BATCH_PLAN_SHA, 'lease_id': recovery.LEASE_ID,
        'parent_plan_sha256': recovery.PARENT_PLAN_SHA, 'date': recovery.DATE,
        'attempt_id': recovery.ATTEMPT_ID, 'stop_record_sha256': recovery.STOP_SHA256,
        'failure': {'classification': 'PermissionError',
                    'detail': '[WinError 5] Access is denied.',
                    'phase': 'PREPUBLICATION_READER_VALIDATION'},
        'authorized_by': 'isolated-test-operator',
        'authorization': {'failed_state_disposition_authorized': True,
                          'publication_recovery_authorized': False,
                          'sustained_production_authorized': False},
        'preserved_policy': {'attempt_limit_changed': False, 'retry_policy_changed': False,
            'attempt_count_incremented': False, 'attempt_id_changed': False, 'plan_changed': False,
            'lease_identity_changed': False, 'source_bindings_changed': False,
            'worker_launched': False, 'reconstruction_executed': False},
        'original_parent': parent, 'original_batch': batch, 'original_lease': lease,
        'original_stop': stop, 'original_parent_digest': recovery.digest(parent),
        'original_batch_digest': recovery.digest(batch),
        'original_lease_digest': recovery.digest(lease),
        'source_bindings': {'sha256': recovery.digest(pins), 'count': 73},
        'accepted_checkpoint': {'generation': 2, 'sha256': recovery.CHECKPOINT_SHA256,
            'accepted_receipts': {'2023-06-21': recovery.JUNE21_RECEIPT,
                                  '2023-06-23': recovery.JUNE23_RECEIPT}},
        'original_checkpoint': cp, 'original_checkpoint_sha256': recovery.CHECKPOINT_SHA256,
        'worker_result': {'artifact_id': recovery.WORKER_RESULT_ARTIFACT_ID,
                          'sha256': recovery.WORKER_RESULT_SHA256,
                          'file_id': lease['artifacts'][recovery.WORKER_RESULT_ARTIFACT_ID]['file_id'],
                          'path': worker_path},
        'partial_reader_evidence': {
            'artifact_id': recovery.PARTIAL_READER_ARTIFACT_ID,
            'file_id': recovery.PARTIAL_READER_FILE_ID,
            'stored_sha256': recovery.PARTIAL_READER_SHA256,
            'logical_bytes': recovery.PARTIAL_READER_BYTES,
            'observed_file_bytes': recovery.PARTIAL_READER_PHYSICAL_BYTES,
            'allocated_bytes': recovery.PARTIAL_READER_ALLOCATED,
            'native_allocated_bytes': recovery.PARTIAL_READER_NATIVE_ALLOCATED},
        'partial_reader_semantic_authority': False,
        'archive_inventory': {'sha256': recovery.ARCHIVE_INVENTORY_SHA256,
                              'count': 19, 'records': archive_records},
        'protected_files': {
            str(recovery.CHECKPOINT): recovery.CHECKPOINT_FILE_SHA256,
            str(recovery.STOP_PATH): recovery.STOP_SHA256,
            **{str(Path(row['bundle']) / 'acceptance_receipt.json'): row['receipt_sha256']
               for row in cp['dates'].values()}},
        'permit_authority': {'source': 'batch0056.plan.permit', 'scope': 'BOUNDED_BATCH',
                             'permit_sha256': lease['permit_sha256'],
                             'expires_epoch': permit['expires_epoch']},
        'adapter_sha256': recovery.file_sha(Path(recovery.__file__)),
        'controller_sha256': recovery.batch_api.sha(Path(recovery.batch_api.__file__)),
        'lifecycle_sha256': recovery.batch_api.sha(Path(recovery.lifecycle_api.__file__)),
    }
    envelope = {'disposition': body, 'sha256': recovery.digest(body)}
    return stack, envelope


def _fault_worker(directory, phase):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if phase == 'replace':
        target = directory / 'manifest.json'
        original = {'phase': 'FAILED_BLOCKED'}
        desired = {'phase': 'RUNNING', 'recovery_history': [{'receipt': 'fixture'}]}
        target.write_text(json.dumps({'manifest': original,
                                      'sha256': recovery.digest(original)}), encoding='utf-8')
        class Governance:
            @staticmethod
            def _free():
                return 10**12
        original_save = recovery.batch_api.save_manifest
        original_replace = recovery.batch_api.durable_replace
        failed = [False]
        def save(path, manifest, *, free_provider=None):
            path = Path(path)
            envelope = {'manifest': manifest, 'sha256': recovery.digest(manifest)}
            path.write_text(json.dumps(envelope), encoding='utf-8')
        def replace_once(source, destination):
            if not failed[0]:
                failed[0] = True
                raise winerror5()
            return original_replace(source, destination)
        recovery.batch_api.save_manifest = save
        recovery.batch_api.durable_replace = replace_once
        try:
            try:
                recovery._promote_manifest(target, original, desired, governance=Governance(),
                    inject=lambda _: None, label='fixture')
            except PermissionError:
                pass
            else:
                raise AssertionError('replace boundary did not inject access denied')
        finally:
            recovery.batch_api.save_manifest = original_save
            recovery.batch_api.durable_replace = original_replace
        assert recovery._read_manifest(target) == original
        recovery._promote_manifest(target, original, desired, governance=Governance(),
                                   inject=lambda _: None, label='fixture')
        assert recovery._read_manifest(target) == desired
        assert list(directory.glob('manifest.json.reader_recovery.*'))
        return

    destination = directory / 'receipt.json'
    body = {'fixture': phase, 'attempt': 1}
    original_open = Path.open
    original_link = recovery.os.link
    failed = [False]

    class FaultStream:
        def __init__(self, stream):
            self.stream = stream
        def __getattr__(self, name):
            return getattr(self.stream, name)
        def write(self, value):
            if phase == 'write' and not failed[0]:
                failed[0] = True
                self.stream.write(value[:max(1, len(value) // 2)])
                raise winerror5()
            return self.stream.write(value)
        def flush(self):
            if phase == 'flush' and not failed[0]:
                failed[0] = True
                self.stream.flush()
                raise winerror5()
            return self.stream.flush()
        def __enter__(self):
            self.stream.__enter__()
            return self
        def __exit__(self, *args):
            result = self.stream.__exit__(*args)
            if phase == 'close' and not failed[0]:
                failed[0] = True
                raise winerror5()
            return result

    def open_with_fault(path, *args, **kwargs):
        if Path(path).name.startswith('receipt.json.pending.') and not failed[0]:
            if phase == 'create':
                failed[0] = True
                raise winerror5()
            stream = original_open(path, *args, **kwargs)
            if phase in ('write', 'flush', 'close'):
                return FaultStream(stream)
            return stream
        return original_open(path, *args, **kwargs)

    def link_with_fault(source, target):
        if phase == 'link' and not failed[0]:
            failed[0] = True
            raise winerror5()
        return original_link(source, target)

    Path.open = open_with_fault
    recovery.os.link = link_with_fault
    try:
        try:
            if phase == 'recovery':
                recovery._write_immutable(destination, body, inject=lambda label:
                    (_ for _ in ()).throw(winerror5())
                    if label == 'after_receipt_temp' else None)
            else:
                recovery._write_immutable(destination, body)
        except PermissionError:
            failed[0] = True
        else:
            raise AssertionError(f'{phase} boundary did not inject access denied')
    finally:
        Path.open = original_open
        recovery.os.link = original_link
    preserved = {path: path.read_bytes() for path in directory.glob('receipt.json.pending.*')}
    recovery._write_immutable(destination, body)
    assert recovery.read_json(destination)['disposition'] == body
    assert all(path.is_file() and path.read_bytes() == contents
               for path, contents in preserved.items())


def _recovery_progress_fixture(temp_root):
    """Build a complete prepublication snapshot without live production records."""
    temp_root = Path(temp_root)
    stack, envelope = _valid_receipt_fixture(temp_root)
    body = envelope['disposition']
    owned_root = temp_root / 'owned'
    stage = owned_root / '.work' / recovery.DATE / ('publish_' + recovery.ATTEMPT_ID)
    attempt_root = owned_root / '.work' / recovery.DATE / recovery.ATTEMPT_ID
    partial_path = owned_root / '.work' / recovery.DATE / 'reader' / 'construction.jsonl'
    stage.mkdir(parents=True)
    attempt_root.mkdir(parents=True)
    partial_path.parent.mkdir(parents=True)

    # Rebind the accepted checkpoint and its protected files to this isolated fixture.
    checkpoint = body['original_checkpoint']
    receipt_hashes = {}
    protected = {}
    for date, entry in checkpoint['dates'].items():
        bundle = owned_root / 'accepted' / date / 'fixture-attempt'
        bundle.mkdir(parents=True)
        receipt_path = bundle / 'acceptance_receipt.json'
        receipt_path.write_bytes(('accepted receipt ' + date).encode('ascii'))
        receipt_hash = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
        receipt_hashes[date] = receipt_hash
        entry.update(bundle=str(bundle), receipt_sha256=receipt_hash)
        protected[str(receipt_path)] = receipt_hash
    stack.enter_context(patch.object(recovery, 'JUNE21_RECEIPT',
                                     receipt_hashes['2023-06-21']))
    stack.enter_context(patch.object(recovery, 'JUNE23_RECEIPT',
                                     receipt_hashes['2023-06-23']))
    checkpoint_hash = recovery.digest(checkpoint)
    checkpoint_path = temp_root / 'checkpoint.json'
    checkpoint_path.write_text(json.dumps(checkpoint, sort_keys=True, indent=2) + '\n',
                               encoding='utf-8')
    checkpoint_file_hash = hashlib.sha256(checkpoint_path.read_bytes()).hexdigest()
    stack.enter_context(patch.object(recovery, 'CHECKPOINT', checkpoint_path))
    stack.enter_context(patch.object(recovery, 'CHECKPOINT_SHA256', checkpoint_hash))
    stack.enter_context(patch.object(recovery, 'CHECKPOINT_FILE_SHA256', checkpoint_file_hash))
    stack.enter_context(patch.object(recovery, 'CHECKPOINT_GENERATION', 2))
    body['original_checkpoint_sha256'] = checkpoint_hash
    body['accepted_checkpoint'] = {
        'generation': 2, 'sha256': checkpoint_hash,
        'accepted_receipts': receipt_hashes}

    stop = {'status': 'FAILED_BLOCKED', 'attempt_id': recovery.ATTEMPT_ID}
    stop_path = temp_root / 'stop.json'
    stop_path.write_text(recovery.canonical(stop), encoding='utf-8')
    stop_hash = hashlib.sha256(stop_path.read_bytes()).hexdigest()
    stack.enter_context(patch.object(recovery, 'STOP_PATH', stop_path))
    stack.enter_context(patch.object(recovery, 'STOP_SHA256', stop_hash))
    body['original_stop'] = stop
    body['stop_record_sha256'] = stop_hash
    protected[str(checkpoint_path)] = checkpoint_file_hash
    protected[str(stop_path)] = stop_hash
    body['protected_files'] = protected

    original_lease = body['original_lease']
    permit = original_lease['permit']
    permit.update(policy_sha256='fixture-policy', expires_epoch=4_000_000_000,
                  dates=[recovery.DATE], max_attempts=1, retry_dates=[],
                  manifest_sha256='3' * 64)
    original_lease.update(
        run_id='fixture-run', owned_root=str(owned_root), peak_cap=10**9,
        status='FAILED_BLOCKED', active_date=None,
        owner={'pid': 2_000_000_000, 'start': 1}, workers=[], error={'fixture': True},
        dates={recovery.DATE: {'state': 'FAILED_BLOCKED', 'attempts': 1,
            'attempt_id': recovery.ATTEMPT_ID, 'start_allocated': 60_555_264}},
        accounting={}, publication=None)

    # The exact historical tombstone and metadata records are already in the
    # immutable failed-state image. Their current copies remain unchanged.
    baseline_metadata = {}
    for label in ('2023-06-21', '2023-06-23', 'checkpoint'):
        key = str(owned_root / 'metadata' / (label + '.json'))
        baseline_metadata[key] = {'target': key, 'state': 'COMPLETE',
                                  'file_id': 'fixture:' + label,
                                  'stored_sha256': hashlib.sha256(label.encode()).hexdigest(),
                                  'permit_sha256': 'fixture-permit',
                                  'policy_sha256': 'fixture-policy',
                                  'manifest_sha256': 'fixture-manifest',
                                  'authority': {'lease': recovery.LEASE_ID}}
    original_lease['metadata_publications'] = baseline_metadata

    artifacts = {}
    archive_records = body['archive_inventory']['records']
    for index, record in enumerate(archive_records):
        path = stage / f'archive_{index:02}.zst'
        path.write_bytes(b'isolated sealed archive fixture')
        record.update(path=str(path), file_id=f'fixture-volume:archive-{index}')
        artifacts[record['artifact_id']] = {
            **record, 'date': recovery.DATE, 'attempt_id': recovery.ATTEMPT_ID,
            'phase_role': 'ARCHIVE_STAGING', 'mutable': False}

    worker_path = attempt_root / 'worker_result_production_v100.json'
    worker_path.write_text('{"fixture":true}\n', encoding='ascii')
    worker_file_id = 'fixture-volume:worker-result'
    body['worker_result'].update(path=str(worker_path), file_id=worker_file_id)
    artifacts[recovery.WORKER_RESULT_ARTIFACT_ID] = {
        'artifact_id': recovery.WORKER_RESULT_ARTIFACT_ID,
        'path': str(worker_path), 'file_id': worker_file_id, 'date': recovery.DATE,
        'attempt_id': recovery.ATTEMPT_ID, 'hash_state': 'SEALED_EXACT',
        'stored_sha256': recovery.WORKER_RESULT_SHA256,
        'storage_class': RC.TEMPORARY_EXECUTION_ARTIFACT, 'mutable': False}

    partial_path.write_bytes(b'pending reader fixture')
    artifacts[recovery.PARTIAL_READER_ARTIFACT_ID] = {
        'artifact_id': recovery.PARTIAL_READER_ARTIFACT_ID,
        'path': str(partial_path), 'file_id': recovery.PARTIAL_READER_FILE_ID,
        'date': recovery.DATE, 'attempt_id': recovery.ATTEMPT_ID,
        'hash_state': 'PENDING_NO_AUTHORITY', 'stored_sha256': None,
        'raw_sha256': None, 'raw_bytes': 0,
        'logical_bytes': recovery.PARTIAL_READER_BYTES,
        'allocated_bytes': recovery.PARTIAL_READER_ALLOCATED,
        'storage_class': RC.TEMPORARY_EXECUTION_ARTIFACT,
        'phase_role': 'DECODED', 'mutable': False}

    tombstone_id = 'fixture-preexisting-june23-tombstone'
    tombstone_path = owned_root / 'accepted' / '2023-06-23' / 'fixture-attempt' / \
        'construction_result.json'
    artifacts[tombstone_id] = {
        'artifact_id': tombstone_id, 'path': str(tombstone_path),
        'file_id': 'fixture-volume:accepted-june23-construction-result',
        'date': '2023-06-23', 'attempt_id': 'fixture-june23-attempt',
        'hash_state': 'SEALED_EXACT', 'stored_sha256': 'a' * 64,
        'raw_sha256': 'b' * 64, 'raw_bytes': 10, 'logical_bytes': 15,
        'allocated_bytes': 4096, 'storage_class': RC.TEMPORARY_EXECUTION_ARTIFACT,
        'phase_role': 'RAW_REPLAY', 'mutable': False, 'deleted': True,
        'replacement_reason': 'ACCEPTED_DATE_SCRATCH_RELEASE'}
    original_lease['artifacts'] = artifacts
    original_lease['permit_sha256'] = recovery.digest(permit)
    body['permit_authority'].update(permit_sha256=original_lease['permit_sha256'],
                                    expires_epoch=permit['expires_epoch'])
    body['archive_inventory'].update(sha256=recovery.digest(archive_records),
                                     count=len(archive_records), records=archive_records)
    archive_hash = body['archive_inventory']['sha256']
    stack.enter_context(patch.object(recovery, 'ARCHIVE_INVENTORY_SHA256', archive_hash))
    lease_hash = recovery.digest(original_lease)
    body['original_lease_digest'] = lease_hash
    stack.enter_context(patch.object(recovery, 'LEASE_FAILED_DIGEST', lease_hash))
    envelope['sha256'] = recovery.digest(body)

    stack.enter_context(patch.object(recovery, '_verify_original_partial_file',
        lambda _path, _root: {'stored_sha256': recovery.PARTIAL_READER_SHA256,
            'logical_bytes': recovery.PARTIAL_READER_PHYSICAL_BYTES,
            'allocated_bytes': recovery.PARTIAL_READER_NATIVE_ALLOCATED}))
    stack.enter_context(patch.object(recovery, 'process_identity', lambda _pid=None: None))
    stack.enter_context(patch.object(recovery, '_source_bindings',
        lambda parent, child, *, verify_files=True:
            (recovery.digest(parent['plan']['source_pins']), parent['plan']['source_pins'])))
    receipt_sha = envelope['sha256']
    current_lease = recovery._target_lease(original_lease, receipt_sha)
    state = {'policy_sha256': permit['policy_sha256'],
             'leases': {recovery.LEASE_ID: current_lease}}
    context = {'parent': recovery._target_parent(body['original_parent'], receipt_sha),
               'batch': recovery._target_batch(body['original_batch'], receipt_sha),
               'lease': current_lease, 'state': state, 'checkpoint': checkpoint,
               'stop': stop}
    return stack, envelope, context, state, stage


def _preflight_cli_worker(directory):
    """Run the real CLI/recovery preflight until isolated source validation."""
    temp_root = Path(directory).resolve()
    stack, envelope, context, state, _stage = _recovery_progress_fixture(temp_root)
    try:
        recovery.DISPOSITION_PATH = temp_root / 'disposition.json'
        recovery.DISPOSITION_PATH.write_text(json.dumps(envelope), encoding='utf-8')
        recovery.TERMINAL_DIR = temp_root / 'terminal'
        recovery.PARENT_MANIFEST = temp_root / 'run_manifest.json'
        recovery.BATCH_MANIFEST = temp_root / 'batch_manifest.json'
        recovery.PARENT_MANIFEST.write_text('{}', encoding='utf-8')
        recovery.BATCH_MANIFEST.write_text('{}', encoding='utf-8')
        class Governance:
            def snapshot(self):
                return state
            def transaction(self):
                from contextlib import nullcontext
                return nullcontext(state)
        class Lock:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
        governance = Governance()
        recovery.v103.continuation.single_operator = lambda _path: Lock()
        recovery.recovery_batch.state_governance = lambda: governance
        recovery._context = lambda state=None: context
        recovery._capacity_check = lambda *_args, **_kwargs: None
        original_source_bindings = recovery._source_bindings
        source_calls = []
        def source_boundary(parent, child, *, verify_files=True):
            source_calls.append(verify_files)
            if len(source_calls) == 1:
                return original_source_bindings(parent, child, verify_files=False)
            raise recovery.RecoveryBlocked('ISOLATED_NEXT_VALIDATION_BOUNDARY')
        recovery._source_bindings = source_boundary
        args = ['--recover-publication', '--authorize-publication-recovery',
                '--run', str(recovery.PARENT_MANIFEST),
                '--batch', str(recovery.BATCH_MANIFEST),
                '--plan-sha256', recovery.PARENT_PLAN_SHA,
                '--batch-plan-sha256', recovery.BATCH_PLAN_SHA,
                '--lease', recovery.LEASE_ID, '--attempt-id', recovery.ATTEMPT_ID,
                '--disposition-sha256', envelope['sha256']]
        result = recovery.main(args)
        assert result == 2
        terminal = (recovery.TERMINAL_DIR / 'compact_result.txt').read_text(encoding='utf-8')
        assert 'ISOLATED_NEXT_VALIDATION_BOUNDARY' in terminal, terminal
        assert source_calls == [True, True], source_calls
        assert current_lease_state(state) == 'RUNNING'
        assert not (temp_root / 'owned' / 'accepted' / recovery.DATE /
                    recovery.ATTEMPT_ID).exists()
        print('actual_recover_publication_preflight=PASS next_boundary=source_bindings')
    finally:
        stack.close()


def current_lease_state(state):
    return state['leases'][recovery.LEASE_ID]['dates'][recovery.DATE]['state']


class June26ReaderRecoveryTests(unittest.TestCase):
    def test_direct_script_bootstrap_without_pythonpath(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        completed = subprocess.run(
            [sys.executable, '-B', str(Path(recovery.__file__)), '--help'],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn('--recover-publication', completed.stdout)

    def test_unchanged_baseline_tombstones_and_metadata_are_accepted(self):
        tombstone = {'artifact_id': 'old-artifact', 'deleted': True,
                     'path': 'accepted/2023-06-23/construction_result.json',
                     'file_id': 'volume:old-artifact', 'stored_sha256': 'a' * 64,
                     'authority': {'receipt_sha256': 'b' * 64}}
        recovery._verify_original_artifact_registration(
            'old-artifact', tombstone, {'old-artifact': dict(tombstone)},
            publication=None, checkpoint={'dates': {}})
        baseline = {
            'accepted/2023-06-21/acceptance_receipt.json': {
                'state': 'COMPLETE', 'file_id': 'volume:june21',
                'stored_sha256': '1' * 64, 'authority': {'receipt': 'june21'}},
            'accepted/2023-06-23/acceptance_receipt.json': {
                'state': 'COMPLETE', 'file_id': 'volume:june23',
                'stored_sha256': '2' * 64, 'authority': {'receipt': 'june23'}},
        }
        current = json.loads(json.dumps(baseline))
        recovery._verify_metadata_publication_baseline(
            {'metadata_publications': baseline}, {'metadata_publications': current},
            'owned/.work/2023-06-26/publish_attempt/acceptance_receipt.json')

    def test_added_or_changed_tombstones_and_removed_rows_are_rejected(self):
        before = {'artifact_id': 'old-artifact', 'deleted': True,
                  'path': 'accepted/2023-06-23/construction_result.json',
                  'file_id': 'volume:old-artifact', 'stored_sha256': 'a' * 64,
                  'authority': {'receipt_sha256': 'b' * 64}}
        changed = dict(before, stored_sha256='c' * 64)
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'PREEXISTING_RELEASED_ARTIFACT_CHANGED'):
            recovery._verify_original_artifact_registration(
                'old-artifact', before, {'old-artifact': changed},
                publication=None, checkpoint={'dates': {}})
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'ORIGINAL_ARTIFACT_REGISTRATION_MISSING'):
            recovery._verify_original_artifact_registration(
                'old-artifact', before, {}, publication=None, checkpoint={'dates': {}})
        not_yet_released = dict(before, deleted=False)
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'PREPUBLICATION_SCRATCH_RELEASED'):
            recovery._verify_original_artifact_registration(
                'june26-artifact', not_yet_released,
                {'june26-artifact': dict(not_yet_released, deleted=True)},
                publication=None, checkpoint={'dates': {}})

    def test_removed_changed_or_unbound_metadata_publications_are_rejected(self):
        baseline = {
            'accepted/2023-06-21/acceptance_receipt.json': {
                'state': 'COMPLETE', 'file_id': 'volume:june21',
                'stored_sha256': '1' * 64, 'authority': {'receipt': 'june21'}},
            'accepted/2023-06-23/acceptance_receipt.json': {
                'state': 'COMPLETE', 'file_id': 'volume:june23',
                'stored_sha256': '2' * 64, 'authority': {'receipt': 'june23'}},
        }
        key = 'owned/.work/2023-06-26/publish_attempt/acceptance_receipt.json'
        changed = json.loads(json.dumps(baseline))
        changed['accepted/2023-06-23/acceptance_receipt.json']['authority']['receipt'] = 'altered'
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'PREEXISTING_METADATA_PUBLICATION_CHANGED'):
            recovery._verify_metadata_publication_baseline(
                {'metadata_publications': baseline}, {'metadata_publications': changed}, key)
        removed = dict(baseline)
        removed.pop('accepted/2023-06-21/acceptance_receipt.json')
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'PREEXISTING_METADATA_PUBLICATION_CHANGED'):
            recovery._verify_metadata_publication_baseline(
                {'metadata_publications': baseline}, {'metadata_publications': removed}, key)
        unbound = dict(baseline, **{'accepted/foreign/receipt.json': {'state': 'COMPLETE'}})
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'UNBOUND_METADATA_PUBLICATION_INTENT'):
            recovery._verify_metadata_publication_baseline(
                {'metadata_publications': baseline}, {'metadata_publications': unbound}, key)

    def test_full_preflight_rejects_new_reader_tombstone_and_bad_receipt_intent(self):
        with fixture_temp_directory('s103june26_progress_reject_') as temp:
            stack, envelope, context, _state, stage = _recovery_progress_fixture(Path(temp))
            try:
                lease = context['lease']
                generation_root = Path(lease['owned_root']) / '.work' / recovery.DATE / \
                    'reader_recovery' / recovery.ATTEMPT_ID / 'generation_0001'
                artifact_id = 'fixture-new-june26-tombstone'
                lease['artifacts'][artifact_id] = {
                    'artifact_id': artifact_id,
                    'path': str(generation_root / 'construction.jsonl'),
                    'date': recovery.DATE, 'attempt_id': recovery.ATTEMPT_ID,
                    'deleted': True,
                    'storage_class': RC.TEMPORARY_EXECUTION_ARTIFACT,
                    'hash_state': 'SEALED_EXACT', 'keeper': 'fixture-archive'}
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                            'READER_OUTPUT_RELEASED_BEFORE_ACCEPTANCE'):
                    recovery._verify_recovery_progress(
                        context, envelope['disposition'], receipt_sha=envelope['sha256'])

                del lease['artifacts'][artifact_id]
                metadata_key = str(stage / 'acceptance_receipt.json')
                lease['metadata_publications'][metadata_key] = {
                    'target': metadata_key, 'state': 'COMPLETE',
                    'attempt_id': 'wrong-attempt', 'permit_sha256': lease['permit_sha256'],
                    'policy_sha256': context['state']['policy_sha256'],
                    'manifest_sha256': lease['permit']['manifest_sha256'], 'old': None}
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                            'ACCEPTANCE_METADATA_INTENT_BINDING_CHANGED'):
                    recovery._verify_recovery_progress(
                        context, envelope['disposition'], receipt_sha=envelope['sha256'])
            finally:
                stack.close()

    def test_windows_cli_recovery_preflight_reaches_next_boundary_without_publication(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        with fixture_temp_directory('s103june26_cli_preflight_') as temp:
            completed = subprocess.run(
                [sys.executable, '-B', str(Path(__file__)), '--preflight-worker', temp],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=45)
            self.assertEqual(completed.returncode, 0,
                             f'{completed.stdout}\n{completed.stderr}')
            self.assertIn('actual_recover_publication_preflight=PASS', completed.stdout)
            self.assertIn('next_boundary=source_bindings', completed.stdout)

    def test_recovery_guide_publication_command_matches_adapter_cli(self):
        guide = ROOT / 'docs' / 'recovery' / 'sustain103_june26_reader_recovery_v100.md'
        command = next((line for line in guide.read_text(encoding='utf-8').splitlines()
                        if line.startswith('& $Python -B $Adapter --recover-publication')), None)
        self.assertIsNotNone(command)
        source = Path(recovery.__file__).read_text(encoding='utf-8')
        for flag in ('--recover-publication', '--authorize-publication-recovery', '--run',
                     '--batch', '--plan-sha256', '--batch-plan-sha256', '--lease',
                     '--attempt-id', '--disposition-sha256'):
            self.assertIn(flag, command)
            self.assertIn(f"'{flag}'", source)
        for identity in (recovery.PARENT_PLAN_SHA, recovery.BATCH_PLAN_SHA,
                         recovery.LEASE_ID, recovery.ATTEMPT_ID):
            self.assertIn(identity, guide.read_text(encoding='utf-8'))

    def test_retirement_reader_requires_the_existing_v103_pins(self):
        permit = {
            'failed_lease_disposition_sha256': recovery.batch_api.sha(
                Path(recovery.v103.ADDON)),
            'failed_lease_guard_amendment_sha256': recovery.batch_api.sha(
                Path(recovery.v103.CORE)),
        }
        self.assertIs(recovery.recovery_batch.ProductionVolumeGovernance,
                      recovery.v103.DispositionVolumeGovernance)
        recovery._verify_retirement_reader_binding(permit)
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                   'FAILED_RETIREMENT_READER_BINDING_MISMATCH'):
            recovery._verify_retirement_reader_binding({**permit,
                'failed_lease_disposition_sha256': '0' * 64})
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                   'FAILED_RETIREMENT_READER_BINDING_MISMATCH'):
            recovery._verify_retirement_reader_binding({**permit,
                'failed_lease_guard_amendment_sha256': '0' * 64})

    def test_windows_cli_apply_selects_v103_retirement_reader_in_subprocess(self):
        with fixture_temp_directory('s103june26_retirement_cli_') as temp:
            code = r'''
from pathlib import Path
import sys
from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as m
root = Path(sys.argv[1]).resolve()
m.PARENT_MANIFEST = root / 'run_manifest.json'
m.BATCH_MANIFEST = root / 'batch_manifest.json'
m.PARENT_PLAN_SHA = '1' * 64
m.BATCH_PLAN_SHA = '2' * 64
m.PARENT_FAILED_DIGEST = '3' * 64
m.LEASE_ID = 'lease-fixture'
m.ATTEMPT_ID = 'attempt-fixture'
class Lock:
    def __enter__(self):
        return self
    def __exit__(self, *_args):
        return False
marker = object()
m.v103.continuation.single_operator = lambda _path: Lock()
m.v103.batch.state_governance = lambda: marker
def legacy_reader_must_not_be_used():
    raise AssertionError('legacy governance reader selected')
m.batch_api.state_governance = legacy_reader_must_not_be_used
def disposition(governance, *, authorized_by):
    assert governance is marker
    assert authorized_by == 'isolated-operator'
    return {'is_ready': True, 'decision': 'ISOLATED_READER_SELECTION_PASS'}
m.execute_disposition = disposition
m.write_terminal = lambda _result: None
args = ['--apply-disposition', '--authorize-reader-disposition',
        '--authorized-by', 'isolated-operator', '--run', str(m.PARENT_MANIFEST),
        '--batch', str(m.BATCH_MANIFEST), '--plan-sha256', m.PARENT_PLAN_SHA,
        '--batch-plan-sha256', m.BATCH_PLAN_SHA,
        '--failed-parent-sha256', m.PARENT_FAILED_DIGEST,
        '--lease', m.LEASE_ID, '--attempt-id', m.ATTEMPT_ID]
assert m.main(args) == 0
print('compatible_v103_reader_cli_path=PASS')
'''
            env = {key: value for key, value in os.environ.items()
                   if key.upper() != 'PYTHONPATH'}
            completed = subprocess.run([sys.executable, '-B', '-c', code, temp],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(completed.returncode, 0,
                             completed.stdout + completed.stderr)
            self.assertIn('compatible_v103_reader_cli_path=PASS', completed.stdout)

    def test_publication_uses_the_v103_batch_controller(self):
        source = Path(recovery.__file__).read_text(encoding='utf-8')
        self.assertIs(recovery.recovery_batch, recovery.v103.batch)
        self.assertIn('recovery_batch.BatchController(governance, child', source)
        self.assertIn('life = recovery_batch.BatchController(', source)
        self.assertNotIn('batch_api.BatchController(', source)

    def test_subprocess_cli_rejects_missing_operator_authorization_before_apply(self):
        with fixture_temp_directory('s103june26_cli_') as temp:
            code = r'''
import sys
from pathlib import Path
from tools.workflow.historical_replay import sustain103_june26_reader_recovery_v100 as m
m.TERMINAL_DIR = Path(sys.argv[1])
m.apply_live = lambda **kwargs: (_ for _ in ()).throw(AssertionError('live apply reached'))
raise SystemExit(m.main(['--apply-disposition', '--run', 'x', '--batch', 'y']))
'''
            completed = subprocess.run([sys.executable, '-B', '-c', code, temp],
                cwd=ROOT, env={key: value for key, value in os.environ.items()
                               if key.upper() != 'PYTHONPATH'}, capture_output=True,
                text=True, timeout=30)
            self.assertEqual(completed.returncode, 2, completed.stdout + completed.stderr)
            self.assertIn('SEPARATE_DISPOSITION_AUTHORIZATION_REQUIRED',
                          completed.stdout)
            self.assertTrue((Path(temp) / 'compact_result.txt').is_file())

    def test_exact_live_scope_arguments_reject_wrong_plan_and_lease_before_lock(self):
        common = {'authorized': True, 'authorized_by': 'test-operator',
                  'run_path': recovery.PARENT_MANIFEST,
                  'batch_path': recovery.BATCH_MANIFEST,
                  'plan_sha256': recovery.PARENT_PLAN_SHA,
                  'batch_plan_sha256': recovery.BATCH_PLAN_SHA,
                  'lease_id': recovery.LEASE_ID, 'attempt_id': recovery.ATTEMPT_ID,
                  'failed_parent_sha256': recovery.PARENT_FAILED_DIGEST}
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'ORIGINAL_PLAN_HASH_MISMATCH'):
            recovery.apply_live(**{**common, 'plan_sha256': '0' * 64})
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'FAILED_ATTEMPT_IDENTITY_MISMATCH'):
            recovery.apply_live(**{**common, 'lease_id': '0' * 32})

    def test_receipt_validates_original_plan_lease_checkpoint_and_attempt(self):
        with fixture_temp_directory('s103june26_receipt_') as temp:
            stack, envelope = _valid_receipt_fixture(Path(temp))
            try:
                body = recovery._verify_receipt(envelope)
                self.assertEqual(body['attempt_id'], recovery.ATTEMPT_ID)
                self.assertFalse(body['partial_reader_semantic_authority'])
                corrupted = json.loads(json.dumps(envelope))
                corrupted['disposition']['lease_id'] = '0' * 32
                corrupted['sha256'] = recovery.digest(corrupted['disposition'])
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                           'RECOVERY_RECEIPT_IDENTITY_CHANGED'):
                    recovery._verify_receipt(corrupted)
            finally:
                stack.close()

    def test_receipt_accepts_only_current_or_exact_disposition_issuer_hash(self):
        with fixture_temp_directory('s103june26_issuer_hash_') as temp:
            stack, envelope = _valid_receipt_fixture(Path(temp))
            try:
                envelope['disposition']['adapter_sha256'] = \
                    recovery.PRE_BASELINE_GUARD_ADAPTER_SHA256
                envelope['sha256'] = recovery.digest(envelope['disposition'])
                self.assertEqual(recovery._verify_receipt(envelope)['adapter_sha256'],
                                 recovery.PRE_BASELINE_GUARD_ADAPTER_SHA256)
                envelope['disposition']['adapter_sha256'] = '0' * 64
                envelope['sha256'] = recovery.digest(envelope['disposition'])
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                           'RECOVERY_RECEIPT_AUTHORITY_OR_CODE_BINDING_CHANGED'):
                    recovery._verify_receipt(envelope)
            finally:
                stack.close()

    def test_receipt_rejects_permit_that_would_expand_attempts(self):
        with fixture_temp_directory('s103june26_permit_') as temp:
            stack, envelope = _valid_receipt_fixture(Path(temp), max_attempts=2)
            try:
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                           'RECOVERY_ORIGINAL_PERMIT_OR_ATTEMPT_CHANGED'):
                    recovery._verify_receipt(envelope)
            finally:
                stack.close()

    def test_receipt_rejects_corruption_and_source_binding_change(self):
        with fixture_temp_directory('s103june26_corrupt_') as temp:
            stack, envelope = _valid_receipt_fixture(Path(temp))
            try:
                corrupt = dict(envelope, sha256='0' * 64)
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                           'RECOVERY_RECEIPT_CORRUPT'):
                    recovery._verify_receipt(corrupt)
                changed = json.loads(json.dumps(envelope))
                changed['disposition']['original_parent']['plan']['source_pins']['source/00.py'] = 'f' * 64
                changed['sha256'] = recovery.digest(changed['disposition'])
                with self.assertRaises(recovery.RecoveryBlocked):
                    recovery._verify_receipt(changed)
            finally:
                stack.close()

    def test_stale_owner_reconciles_but_live_and_reused_pid_are_rejected(self):
        class Governance:
            def __init__(self, lease):
                self.lease = lease
                self.reconciled = False
                self.policy = type('Policy', (), {'sha256': 'fixture-policy'})()
            def snapshot(self):
                return {'leases': {recovery.LEASE_ID: self.lease}}
            def resume_reconcile(self, *args, **kwargs):
                self.reconciled = True
        current = {'pid': 200, 'start': 2}
        stale = {'pid': 100, 'start': 1}
        governance = Governance({'owner': stale, 'workers': []})
        with patch.object(recovery, 'process_identity', side_effect=lambda pid=None:
                          None if pid == 100 else current):
            recovery._owner_reconcile(governance)
        self.assertTrue(governance.reconciled)
        for observed in ({'pid': 100, 'start': 1}, {'pid': 100, 'start': 99}):
            governance = Governance({'owner': stale, 'workers': []})
            with patch.object(recovery, 'process_identity', side_effect=lambda pid=None,
                              observed=observed: observed if pid == 100 else current):
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                           'LIVE_OR_REUSED_CONTROLLER_OWNER'):
                    recovery._owner_reconcile(governance)

    def test_disposition_resumes_after_lease_commit_without_changing_attempt(self):
        from contextlib import contextmanager
        import copy
        with fixture_temp_directory('s103june26_disposition_') as temp:
            root = Path(temp)
            parent_path = root / 'run_manifest.json'
            batch_path = root / 'batch_manifest.json'
            checkpoint_path = root / 'checkpoint.json'
            stop_path = root / 'stop.json'
            disposition_path = root / 'disposition.json'
            stale_owner = {'pid': 100, 'start': 1}
            current_owner = {'pid': 999999, 'start': 99}
            pins = {'fixture.py': 'a' * 64}
            parent = {'phase': 'FAILED_BLOCKED', 'plan': {'source_pins': pins},
                      'plan_sha256': recovery.PARENT_PLAN_SHA,
                      'active_batch': str(batch_path), 'blockers': ['failed']}
            batch = {'phase': 'FAILED_BLOCKED', 'plan': {'source_pins': pins},
                     'plan_sha256': recovery.BATCH_PLAN_SHA,
                     'active_date': recovery.DATE, 'lease': recovery.LEASE_ID,
                     'completed': {}}
            permit = {'scope': 'BOUNDED_BATCH', 'run_id': 'fixture-run',
                      'policy_sha256': 'fixture-policy', 'manifest_sha256': 'fixture-manifest',
                      'expires_epoch': 4_000_000_000, 'max_attempts': 1,
                      'retry_dates': [], 'dates': [recovery.DATE]}
            lease = {'run_id': 'fixture-run', 'status': 'FAILED_BLOCKED',
                     'active_date': None, 'owner': stale_owner, 'workers': [],
                     'permit': permit, 'permit_sha256': recovery.digest(permit),
                     'dates': {recovery.DATE: {'state': 'FAILED_BLOCKED', 'attempts': 1,
                         'attempt_id': recovery.ATTEMPT_ID, 'start_allocated': 123}},
                     'artifacts': {}, 'accounting': {}, 'error': 'failed'}
            checkpoint = {'generation': 2, 'dates': {'2023-06-21': {}, '2023-06-23': {}}}
            stop = {'status': 'FAILED_BLOCKED'}
            for path, value in ((checkpoint_path, checkpoint), (stop_path, stop)):
                path.write_text(json.dumps(value), encoding='utf-8')
            def save_envelope(path, value):
                Path(path).write_text(json.dumps({'manifest': value,
                    'sha256': recovery.digest(value)}), encoding='utf-8')
            save_envelope(parent_path, parent)
            save_envelope(batch_path, batch)

            class Governance:
                policy = type('Policy', (), {'sha256': 'fixture-policy'})()
                def __init__(self):
                    self.state = {'policy_sha256': 'fixture-policy',
                                  'leases': {recovery.LEASE_ID: copy.deepcopy(lease)}}
                @contextmanager
                def transaction(self):
                    draft = copy.deepcopy(self.state)
                    yield draft
                    self.state = draft
                def snapshot(self):
                    return copy.deepcopy(self.state)
                def _free(self):
                    return 10**12
                def resume_reconcile(self, lease_id, *, owner_identity, **kwargs):
                    self.state['leases'][lease_id]['owner'] = current_owner

            governance = Governance()
            body = {'original_parent': parent, 'original_batch': batch,
                    'original_lease': lease, 'authorized_by': 'operator-fixture'}
            def fake_receipt(envelope, *, expected_sha=None):
                self.assertEqual(envelope['sha256'], recovery.digest(envelope['disposition']))
                if expected_sha is not None:
                    self.assertEqual(envelope['sha256'], expected_sha)
                return envelope['disposition']
            def save_manifest(path, value, *, free_provider=None):
                save_envelope(path, value)
            patches = [
                patch.object(recovery, 'PARENT_MANIFEST', parent_path),
                patch.object(recovery, 'BATCH_MANIFEST', batch_path),
                patch.object(recovery, 'CHECKPOINT', checkpoint_path),
                patch.object(recovery, 'STOP_PATH', stop_path),
                patch.object(recovery, 'DISPOSITION_PATH', disposition_path),
                patch.object(recovery, 'PARENT_FAILED_DIGEST', recovery.digest(parent)),
                patch.object(recovery, 'BATCH_FAILED_DIGEST', recovery.digest(batch)),
                patch.object(recovery, 'LEASE_FAILED_DIGEST', recovery.digest(lease)),
                patch.object(recovery, '_verify_identity', return_value={'fixture': True}),
                patch.object(recovery, '_receipt_body', return_value=body),
                patch.object(recovery, '_verify_receipt', side_effect=fake_receipt),
                patch.object(recovery, '_verify_resumable_snapshot', return_value=None),
                patch.object(recovery, '_verify_protected', return_value=None),
                patch.object(recovery, '_capacity_check', return_value=None),
                patch.object(recovery.batch_api, 'save_manifest', side_effect=save_manifest),
                patch.object(recovery.batch_api, 'durable_replace',
                             side_effect=lambda source, dest: os.replace(source, dest)),
                patch.object(recovery, 'process_identity', side_effect=lambda pid=None:
                    None if pid == 100 else current_owner),
            ]
            with ExitStack() as stack:
                for item in patches:
                    stack.enter_context(item)
                first = [True]
                def interrupt_after_lease(stage):
                    if stage == 'after_lease_promotion' and first[0]:
                        first[0] = False
                        raise winerror5()
                with self.assertRaises(PermissionError):
                    recovery.execute_disposition(governance, authorized_by='operator-fixture',
                        owner_identity=lambda _pid: None, inject=interrupt_after_lease)
                interrupted = governance.snapshot()['leases'][recovery.LEASE_ID]
                self.assertEqual(interrupted['dates'][recovery.DATE]['attempt_id'],
                                 recovery.ATTEMPT_ID)
                self.assertEqual(interrupted['dates'][recovery.DATE]['attempts'], 1)
                self.assertEqual(interrupted['dates'][recovery.DATE]['state'], 'RUNNING')
                resumed = recovery.execute_disposition(governance,
                    authorized_by='operator-fixture', owner_identity=lambda _pid: None)
                self.assertTrue(resumed['is_ready'])
                self.assertEqual(recovery._read_manifest(parent_path)['phase'], 'RUNNING')
                self.assertEqual(recovery._read_manifest(batch_path)['phase'], 'RUNNING')
                before_repeat = governance.snapshot()
                repeated = recovery.execute_disposition(governance,
                    authorized_by='operator-fixture', owner_identity=lambda _pid: None)
                self.assertTrue(repeated['is_ready'])
                after_repeat = governance.snapshot()
                self.assertEqual(before_repeat, after_repeat)
                final_attempt = after_repeat['leases'][recovery.LEASE_ID]['dates'][recovery.DATE]
                self.assertEqual(final_attempt['attempts'], 1)
                self.assertEqual(final_attempt['attempt_id'], recovery.ATTEMPT_ID)

    def test_expired_permit_and_capacity_failure_block_before_mutation(self):
        permit = {'expires_epoch': 10}
        body = {'original_lease': {'permit': permit, 'permit_sha256': 'fixture'}}
        context = {'lease': {'permit': permit, 'permit_sha256': 'fixture'}}
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                   'BOUNDED_BATCH_PERMIT_EXPIRED_OR_CHANGED'):
            recovery._verify_resumable_snapshot(context, body, now_epoch=11,
                                                owner_identity=lambda _pid: None)
        class Governance:
            def _capacity(self, state, *, extra=0):
                raise recovery.RecoveryBlocked('CAPACITY_FLOOR_REJECTED')
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'CAPACITY_FLOOR_REJECTED'):
            recovery._capacity_check(Governance(), {})

    def test_source_bindings_are_date_scoped_and_reject_changed_file(self):
        with fixture_temp_directory('s103june26_sources_') as temp:
            root = Path(temp)
            relative = 'source/00.py'
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture-source')
            pins = {relative: hashlib.sha256(path.read_bytes()).hexdigest()}
            parent = {'plan': {'source_pins': pins}}
            child = {'plan': {'source_pins': dict(pins)}}
            with patch.object(recovery, 'ROOT', root), patch.object(recovery, 'SOURCE_COUNT', 1):
                digest, observed = recovery._source_bindings(parent, child)
                self.assertEqual(digest, recovery.digest(pins))
                self.assertEqual(len(observed), 1)
                path.write_bytes(b'changed')
                with self.assertRaisesRegex(recovery.RecoveryBlocked, 'SOURCE_BINDING_CHANGED'):
                    recovery._source_bindings(parent, child)

    def test_archive_reuse_checks_stored_native_identity_and_decoded_hash(self):
        zstandard = __import__('zstandard')
        with fixture_temp_directory('s103june26_archives_') as temp:
            root = Path(temp)
            stage = root / '.work' / recovery.DATE / ('publish_' + recovery.ATTEMPT_ID)
            stage.mkdir(parents=True)
            raw = b'construction-row\n'
            archive = stage / 'construction.jsonl.zst'
            archive.write_bytes(zstandard.ZstdCompressor(level=3).compress(raw))
            with NativeFile(archive, root, pin=True) as handle:
                record = {'artifact_id': 'a' * 32, 'path': str(archive),
                    'file_id': handle.info['file_id'], 'stored_sha256': handle.hash(),
                    'raw_sha256': hashlib.sha256(raw).hexdigest(),
                    'logical_bytes': handle.info['logical_bytes'],
                    'allocated_bytes': handle.info['allocated_bytes'], 'raw_bytes': len(raw),
                    'codec': 'zstd', 'hash_state': 'SEALED_EXACT',
                    'storage_class': RC.REQUIRED_ACCEPTED_EVIDENCE}
            inventory_sha = recovery.digest([record])
            with patch.object(recovery, 'ARCHIVE_COUNT', 1), \
                 patch.object(recovery, 'ARCHIVE_INVENTORY_SHA256', inventory_sha):
                verified = recovery._verify_archive_payloads([record], root)
                self.assertEqual(verified[0]['raw_sha256'], record['raw_sha256'])
                wrong_raw = dict(record, raw_sha256='f' * 64)
                with patch.object(recovery, 'ARCHIVE_INVENTORY_SHA256',
                                  recovery.digest([wrong_raw])):
                    with self.assertRaisesRegex(recovery.RecoveryBlocked,
                            'SEALED_ARCHIVE_DECODED_HASH_MISMATCH'):
                        recovery._verify_archive_payloads([wrong_raw], root)
                archive.write_bytes(b'corrupt stored bytes')
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                        'SEALED_ARCHIVE_NATIVE_IDENTITY_CHANGED'):
                    recovery._verify_archive_payloads([record], root)

    def test_altered_pending_reader_file_is_rejected(self):
        with fixture_temp_directory('s103june26_partial_') as temp:
            root = Path(temp)
            path = root / '.work' / recovery.DATE / 'reader' / 'construction.jsonl'
            path.parent.mkdir(parents=True)
            original = b'partial reader bytes\n'
            path.write_bytes(original)
            with NativeFile(path, root, pin=True) as handle:
                file_id = handle.info['file_id']
                allocated = handle.info['allocated_bytes']
                logical = handle.info['logical_bytes']
            with patch.object(recovery, 'PARTIAL_READER_FILE_ID', file_id), \
                 patch.object(recovery, 'PARTIAL_READER_SHA256',
                              hashlib.sha256(original).hexdigest()), \
                 patch.object(recovery, 'PARTIAL_READER_PHYSICAL_BYTES', logical), \
                 patch.object(recovery, 'PARTIAL_READER_NATIVE_ALLOCATED', allocated):
                self.assertEqual(recovery._verify_original_partial_file(path, root)['file_id'],
                                 file_id)
                path.write_bytes(b'altered reader bytes\n')
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                           'ORIGINAL_PARTIAL_READER_CONTENT_CHANGED'):
                    recovery._verify_original_partial_file(path, root)

    def test_reuses_original_reader_validation_without_reconstruction_or_stage14(self):
        import zstandard
        with fixture_temp_directory('s103june26_reader_') as temp:
            root = Path(temp)
            stage = root / 'stage'
            stage.mkdir()
            generation = root / '.work' / recovery.DATE / 'reader_recovery' / \
                recovery.ATTEMPT_ID / 'generation_0001'
            construction = b'{"candidate_key":"c1"}\n'
            pareto = b'{"candidate_key":"c1","horizon_days":5,' \
                b'"pareto_disposition":"RETAINED"}\n'
            artifacts = {}
            for logical, raw in (('construction.jsonl', construction),
                                 ('pareto_dispositions.jsonl', pareto)):
                physical = logical + '.zst'
                compressed = zstandard.ZstdCompressor(level=3).compress(raw)
                (stage / physical).write_bytes(compressed)
                artifacts[logical] = {'physical_archive': physical,
                    'raw_sha256': hashlib.sha256(raw).hexdigest(),
                    'raw_bytes': len(raw),
                    'stored_sha256': hashlib.sha256(compressed).hexdigest(),
                    'stored_bytes': len(compressed), 'codec': 'zstd'}
            selection = {'decision_date': recovery.DATE,
                         'historical_manifest_record': {'expected_stage13_row_count': 1}}
            class Governance:
                @staticmethod
                def find_artifact(_lease, _destination):
                    raise recovery.StorageBlocked('fixture output not yet registered')
            class Life:
                def __init__(self):
                    self.root = root
                    self.lease = 'fixture-lease'
                    self.g = Governance()
                def decode_verified_record(self, bundle, logical, record, destination):
                    source = Path(bundle) / record['physical_archive']
                    with source.open('rb') as stream, \
                         zstandard.ZstdDecompressor().stream_reader(stream) as reader:
                        payload = reader.read()
                    Path(destination).parent.mkdir(parents=True, exist_ok=True)
                    Path(destination).write_bytes(payload)
                    return Path(destination), 'fixture-artifact'
            capture = {}
            validator = recovery._make_reader_validator(
                Life(), artifacts, selection, capture, generation, reusable=False)
            self.assertTrue(validator(stage, artifacts, selection, None))
            self.assertEqual(capture['reader_generation'], str(generation))
            self.assertEqual(capture['retained_candidate_horizon_count'], 1)
            self.assertTrue(capture['all_retained_keys_have_exact_source'])
            self.assertFalse(capture['stage14_calculation_executed'])
            self.assertFalse(capture['stage14_orchestrator_executed'])

    def test_publication_recovery_call_path_never_launches_reconstruction(self):
        recovery_tree = ast.parse(Path(recovery.__file__).read_text(encoding='utf-8'))
        lifecycle_tree = ast.parse(Path(recovery.lifecycle_api.__file__).read_text(encoding='utf-8'))
        def function_calls(tree, function_name):
            node = next(item for item in ast.walk(tree)
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and
                        item.name == function_name)
            result = set()
            for item in ast.walk(node):
                if isinstance(item, ast.Call):
                    if isinstance(item.func, ast.Name):
                        result.add(item.func.id)
                    elif isinstance(item.func, ast.Attribute):
                        result.add(item.func.attr)
            return result
        forbidden = {'reconstruct', 'reconstruct_once', 'reconstruct_two_pass',
                     'reconstruct_two_passes', 'worker_runner', 'execute_worker'}
        recovery_calls = function_calls(recovery_tree, 'recover_publication')
        accept_calls = function_calls(lifecycle_tree, 'accept_production_date')
        self.assertIn('accept_production_date', recovery_calls)
        self.assertFalse(forbidden & recovery_calls)
        self.assertFalse(forbidden & accept_calls)

    def test_windows_permission_denied_boundaries_and_recovery_in_subprocesses(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        for phase in ('create', 'write', 'flush', 'close', 'link', 'replace', 'recovery'):
            with self.subTest(phase=phase), fixture_temp_directory('s103june26_winerror_') as temp:
                completed = subprocess.run(
                    [sys.executable, '-B', str(Path(__file__)), '--fault-worker', temp, phase],
                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(completed.returncode, 0,
                                 f'{phase}: {completed.stdout}\n{completed.stderr}')


if __name__ == '__main__' and len(sys.argv) == 4 and sys.argv[1] == '--fault-worker':
    _fault_worker(sys.argv[2], sys.argv[3])
elif __name__ == '__main__' and len(sys.argv) == 3 and sys.argv[1] == '--preflight-worker':
    _preflight_cli_worker(sys.argv[2])
elif __name__ == '__main__':
    unittest.main()
