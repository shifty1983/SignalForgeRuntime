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


def _archive_mapping_fixture(directory):
    """Build the lifecycle's 15 stage and four worker archive records."""
    import zstandard
    owned_root = Path(directory).resolve() / 'owned'
    stage = owned_root / '.work' / recovery.DATE / ('publish_' + recovery.ATTEMPT_ID)
    stage.mkdir(parents=True)
    stage_payloads = [
        ('construction.jsonl', b'{"candidate_key":"candidate-1"}\n'),
        ('pareto_dispositions.jsonl',
         b'{"candidate_key":"candidate-1","horizon_days":5,'
         b'"pareto_disposition":"RETAINED"}\n'),
    ]
    stage_payloads.extend((f'fixture_evidence_{index:02}.bin',
                           f'fixture-stage-{index}'.encode('ascii'))
                          for index in range(13))
    worker_names = (
        'execution_journal_v102.jsonl',
        'historical_stage08_input_binding_ast_v102.json',
        'progress_v102.json',
        'worker_result_production_v100.json',
    )
    payloads = [(name, raw, False) for name, raw in stage_payloads]
    payloads.extend((name, b'isolated worker evidence\n', True)
                    for name in worker_names)
    records, lease_artifacts, lifecycle_expected = [], {}, {}
    compressor = zstandard.ZstdCompressor(level=3)
    for index, (name, raw, worker) in enumerate(payloads):
        physical = ('worker__' + name if worker else name) + '.zst'
        path = stage / physical
        encoded = compressor.compress(raw)
        path.write_bytes(encoded)
        with NativeFile(path, owned_root, pin=True) as handle:
            info = handle.info
            record = {
                'artifact_id': f'{index + 1:032x}', 'path': str(path.absolute()),
                'file_id': info['file_id'], 'stored_sha256': handle.hash(),
                'raw_sha256': hashlib.sha256(raw).hexdigest(),
                'logical_bytes': info['logical_bytes'],
                'allocated_bytes': info['allocated_bytes'], 'raw_bytes': len(raw),
                'codec': 'zstd', 'hash_state': 'SEALED_EXACT',
                'storage_class': RC.REQUIRED_ACCEPTED_EVIDENCE,
            }
        records.append(record)
        lease_artifacts[record['artifact_id']] = {**record, 'deleted': False}
        logical = 'worker/' + name if worker else name
        lifecycle_expected[logical] = {
            'physical_archive': physical,
            'raw_sha256': record['raw_sha256'], 'raw_bytes': record['raw_bytes'],
            'stored_sha256': record['stored_sha256'],
            'stored_bytes': record['logical_bytes'], 'codec': 'zstd',
            'stored_to_raw_ratio': record['logical_bytes'] / max(1, record['raw_bytes']),
        }
    return {
        'owned_root': owned_root, 'stage': stage, 'records': records,
        'lease': {'artifacts': lease_artifacts}, 'lifecycle_expected': lifecycle_expected,
        'worker_names': worker_names,
    }


def _reader_boundary_worker(directory):
    temp_root = Path(directory).resolve()
    recovery.TERMINAL_DIR = temp_root / 'terminal'
    def isolated_recover_live(**kwargs):
        assert kwargs == {
            'authorized': True,
            'run_path': str(recovery.PARENT_MANIFEST),
            'batch_path': str(recovery.BATCH_MANIFEST),
            'plan_sha256': recovery.PARENT_PLAN_SHA,
            'batch_plan_sha256': recovery.BATCH_PLAN_SHA,
            'lease_id': recovery.LEASE_ID,
            'attempt_id': recovery.ATTEMPT_ID,
            'disposition_sha256': 'd' * 64,
            'renewal_path': None,
            'renewal_sha256': None,
        }
        fixture = _archive_mapping_fixture(temp_root)
        artifacts = recovery._acceptance_artifacts_from_stage(
            fixture['stage'], fixture['lease'], fixture['records'])
        assert len(artifacts) == 19
        assert artifacts == fixture['lifecycle_expected']
        selection = {'decision_date': recovery.DATE,
                     'historical_manifest_record': {'expected_stage13_row_count': 1}}
        generation = (fixture['owned_root'] / '.work' / recovery.DATE /
                      'reader_recovery' / recovery.ATTEMPT_ID / 'g0002')
        class Governance:
            @staticmethod
            def find_artifact(_lease, _destination):
                raise recovery.StorageBlocked('isolated output is not registered')
        class Life:
            root = fixture['owned_root']
            lease = 'isolated-lease'
            g = Governance()
            def decode_verified_record(self, staging, _logical, record, destination):
                import zstandard
                archive = Path(staging) / record['physical_archive']
                with archive.open('rb') as source, \
                        zstandard.ZstdDecompressor().stream_reader(source) as reader:
                    payload = reader.read()
                destination = Path(destination)
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(payload)
                return destination, 'isolated-reader-output'
        capture = {}
        validator = recovery._make_reader_validator(
            Life(), artifacts, selection, capture, generation, reusable=False)
        assert validator(fixture['stage'], artifacts, selection, None) is True
        assert capture['retained_candidate_horizon_count'] == 1
        assert capture['all_retained_keys_have_exact_source'] is True
        assert capture['stage14_calculation_executed'] is False
        assert capture['stage14_orchestrator_executed'] is False
        return {'is_ready': True, 'decision': 'ISOLATED_READER_VALIDATION_BOUNDARY_REACHED',
                'blocker_count': 0, 'worker_launched': False,
                'historical_reconstruction_executed': False}
    recovery.recover_live = isolated_recover_live
    result = recovery.main([
        '--recover-publication', '--authorize-publication-recovery',
        '--run', str(recovery.PARENT_MANIFEST), '--batch', str(recovery.BATCH_MANIFEST),
        '--plan-sha256', recovery.PARENT_PLAN_SHA,
        '--batch-plan-sha256', recovery.BATCH_PLAN_SHA,
        '--lease', recovery.LEASE_ID, '--attempt-id', recovery.ATTEMPT_ID,
        '--disposition-sha256', 'd' * 64,
    ])
    assert result == 0
    terminal = json.loads((recovery.TERMINAL_DIR / 'run_console.txt').read_text(
        encoding='utf-8'))
    assert terminal['decision'] == 'ISOLATED_READER_VALIDATION_BOUNDARY_REACHED'
    assert terminal['worker_launched'] is False
    assert terminal['historical_reconstruction_executed'] is False
    print('adapter_cli=PASS archive_map=PASS records=19 worker_keys=4 '
          'original_reader_validation=PASS generation=g0002 publication=NOT_CALLED')


def _reader_materialization_cli_worker(directory):
    import zstandard
    root = Path(directory).resolve()
    recovery.TERMINAL_DIR = root / 'terminal'
    stage = root / '.work' / recovery.DATE / ('publish_' + recovery.ATTEMPT_ID)
    stage.mkdir(parents=True)
    raw_by_name = {
        'construction.jsonl': b'{"candidate_key":"c1"}\n',
        'pareto_dispositions.jsonl':
            b'{"candidate_key":"c1","horizon_days":5,"pareto_disposition":"RETAINED"}\n',
        'multiplier_authority_slice.jsonl': b'{"authority":"fixture"}\n',
    }

    class Governance:
        allocation_unit = 4096

        def __init__(self):
            self.rows = {}
            self.by_path = {}
            permit = {'manifest_sha256': 'f' * 64,
                      'date_caps': {recovery.DATE: 2**30}}
            self.lease_row = {'owned_root': str(root), 'active_date': recovery.DATE,
                              'run_id': 'isolated-reader-run', 'permit': permit,
                              'peak_cap': 2**34, 'artifacts': self.rows}

        def snapshot(self):
            return {'leases': {'isolated-reader-lease': self.lease_row}}

        def find_artifact(self, _lease, path):
            artifact_id = self.by_path.get(str(Path(path).absolute()))
            if artifact_id is None:
                raise recovery.StorageBlocked('FIXTURE_ARTIFACT_NOT_REGISTERED')
            return artifact_id

        def declare_artifact(self, _lease, path, **kwargs):
            path = Path(path).absolute()
            artifact_id = 'decoded-' + str(len(self.rows))
            row = {'artifact_id': artifact_id, 'path': str(path),
                   'date': recovery.DATE, 'attempt_id': recovery.ATTEMPT_ID,
                   'deleted': False, 'file_id': None, 'allocated_bytes': 0,
                   'storage_class': kwargs['storage_class'],
                   'phase_role': kwargs['phase_role'],
                   'hash_state': 'PENDING_NO_AUTHORITY', 'cap': kwargs['cap']}
            self.rows[artifact_id] = row
            self.by_path[str(path)] = artifact_id
            return artifact_id

        def governed_mkdir(self, _lease, path):
            Path(path).mkdir(parents=True, exist_ok=True)

        def governed_open(self, _lease, artifact_id, mode='xb', **_kwargs):
            return Path(self.rows[artifact_id]['path']).open(mode)

        def seal_artifact(self, _lease, artifact_id):
            row = self.rows[artifact_id]
            with NativeFile(row['path'], root, pin=True) as handle:
                info = dict(handle.info)
                stored_sha = handle.hash()
            row.update({key: value for key, value in info.items()
                        if key not in ('volume_id', 'link_count')})
            row.update(hash_state='SEALED_EXACT', stored_sha256=stored_sha,
                       raw_sha256=stored_sha, raw_bytes=info['logical_bytes'], codec='raw')
            return dict(row)

        def artifact(self, _lease, artifact_id):
            return self.rows[artifact_id]

        def bind_keeper(self, _lease, artifact_id, keeper_id):
            self.rows[artifact_id]['keeper'] = keeper_id

    governance = Governance()
    artifacts = {}
    for logical, raw in raw_by_name.items():
        physical = logical + '.zst'
        compressed = zstandard.ZstdCompressor(level=1).compress(raw)
        archive = stage / physical
        archive.write_bytes(compressed)
        with NativeFile(archive, root, pin=True) as handle:
            archive_info = dict(handle.info)
            stored_sha = handle.hash()
        artifact_id = 'archive-' + logical
        governance.rows[artifact_id] = {
            'artifact_id': artifact_id, 'path': str(archive), 'date': recovery.DATE,
            'attempt_id': recovery.ATTEMPT_ID, 'deleted': False,
            'storage_class': RC.REQUIRED_ACCEPTED_EVIDENCE,
            'hash_state': 'SEALED_EXACT', 'file_id': archive_info['file_id'],
            'stored_sha256': stored_sha, 'logical_bytes': archive_info['logical_bytes'],
            'allocated_bytes': archive_info['allocated_bytes']}
        governance.by_path[str(archive.absolute())] = artifact_id
        artifacts[logical] = {'physical_archive': physical, 'raw_sha256':
            hashlib.sha256(raw).hexdigest(), 'raw_bytes': len(raw),
            'stored_sha256': stored_sha, 'stored_bytes': len(compressed), 'codec': 'zstd'}

    base_lifecycle = recovery.recovery_batch.base
    life = object.__new__(base_lifecycle.GovernedRecoveryLifecycle)
    life.g = governance
    life.lease = 'isolated-reader-lease'
    life.producer = 'isolated-reader-producer'
    life.root = root
    life.store = base_lifecycle.load_bound(
        base_lifecycle.STORE, base_lifecycle.STORE_SHA,
        '_isolated_reader_store_' + uuid.uuid4().hex)
    life.fixture = True
    generation, reusable = recovery._reader_generation(governance, artifacts, root)
    assert generation.name == 'g0001' and reusable is False
    assert not (generation / '.work' / recovery.DATE / 'reader').exists()
    selection = {'decision_date': recovery.DATE,
                 'historical_manifest_record': {'expected_stage13_row_count': 1}}
    capture = {}

    def isolated_recover_live(**kwargs):
        assert kwargs['authorized'] is True
        validator = recovery._make_reader_validator(
            life, artifacts, selection, capture, generation, reusable)
        assert validator(stage, artifacts, selection, None) is True
        outputs = [generation / '.work' / recovery.DATE / 'reader' / Path(name).name
                   for name in artifacts]
        assert all(path.is_file() for path in outputs)
        assert len(str(outputs[-1])) <= recovery.WINDOWS_LEGACY_MAX_PATH_CHARS
        return {'is_ready': True, 'decision': 'ISOLATED_READER_MATERIALIZATION_PASS',
                'blocker_count': 0, 'worker_launched': False,
                'historical_reconstruction_executed': False}

    recovery.recover_live = isolated_recover_live
    result = recovery.main([
        '--recover-publication', '--authorize-publication-recovery',
        '--run', str(root / 'run_manifest.json'), '--batch', str(root / 'batch_manifest.json'),
        '--plan-sha256', recovery.PARENT_PLAN_SHA,
        '--batch-plan-sha256', recovery.BATCH_PLAN_SHA,
        '--lease', recovery.LEASE_ID, '--attempt-id', recovery.ATTEMPT_ID,
        '--disposition-sha256', 'd' * 64])
    assert result == 0
    terminal = json.loads((recovery.TERMINAL_DIR / 'run_console.txt').read_text(encoding='utf-8'))
    assert terminal['decision'] == 'ISOLATED_READER_MATERIALIZATION_PASS'
    print('actual_windows_cli=PASS actual_lifecycle_decode=PASS missing_parent=PASS '
          'required_multiplier_output=PASS publication=NOT_CALLED reconstruction=NOT_CALLED')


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

    def test_archive_logical_dictionary_matches_lifecycle_exactly(self):
        with fixture_temp_directory('s103june26_archive_map_') as temp:
            fixture = _archive_mapping_fixture(temp)
            records_before = json.dumps(fixture['records'], sort_keys=True)
            lease_before = json.dumps(fixture['lease'], sort_keys=True)
            actual = recovery._acceptance_artifacts_from_stage(
                fixture['stage'], fixture['lease'], fixture['records'])
            expected_worker_keys = {
                'worker/' + name for name in fixture['worker_names']}
            self.assertEqual(len(actual), 19)
            self.assertEqual(actual, fixture['lifecycle_expected'])
            self.assertEqual({key for key in actual if key.startswith('worker/')},
                             expected_worker_keys)
            self.assertFalse(any(key.endswith('.zst') for key in expected_worker_keys))
            self.assertEqual(records_before, json.dumps(fixture['records'], sort_keys=True))
            self.assertEqual(lease_before, json.dumps(fixture['lease'], sort_keys=True))

    def test_archive_logical_dictionary_rejects_duplicates_missing_and_changed_values(self):
        with fixture_temp_directory('s103june26_archive_duplicate_') as temp:
            fixture = _archive_mapping_fixture(temp)
            duplicate = fixture['records'][-1]
            duplicate_path = fixture['stage'] / 'worker__progress_v102.json'
            duplicate['path'] = str(duplicate_path.absolute())
            fixture['lease']['artifacts'][duplicate['artifact_id']]['path'] = str(
                duplicate_path.absolute())
            with self.assertRaisesRegex(recovery.StorageBlocked,
                                        'SEALED_ARCHIVE_LOGICAL_MAP_CONFLICT'):
                recovery._acceptance_artifacts_from_stage(
                    fixture['stage'], fixture['lease'], fixture['records'])

        with fixture_temp_directory('s103june26_archive_missing_') as temp:
            fixture = _archive_mapping_fixture(temp)
            fixture['lease']['artifacts'].pop(fixture['records'][0]['artifact_id'])
            with self.assertRaisesRegex(recovery.StorageBlocked,
                                        'SEALED_ARCHIVE_REGISTRATION_MISSING'):
                recovery._acceptance_artifacts_from_stage(
                    fixture['stage'], fixture['lease'], fixture['records'])

        with fixture_temp_directory('s103june26_archive_missing_record_') as temp:
            fixture = _archive_mapping_fixture(temp)
            with self.assertRaisesRegex(recovery.StorageBlocked,
                                        'SEALED_ARCHIVE_LOGICAL_MAP_CONFLICT'):
                recovery._acceptance_artifacts_from_stage(
                    fixture['stage'], fixture['lease'], fixture['records'][:-1])

        with fixture_temp_directory('s103june26_archive_changed_') as temp:
            fixture = _archive_mapping_fixture(temp)
            fixture['records'][0]['stored_sha256'] = 'f' * 64
            with self.assertRaisesRegex(recovery.StorageBlocked,
                                        'SEALED_ARCHIVE_REGISTRATION_CHANGED'):
                recovery._acceptance_artifacts_from_stage(
                    fixture['stage'], fixture['lease'], fixture['records'])

    def test_archive_inventory_rejects_unexpected_names_and_corrupt_decoded_hashes(self):
        with fixture_temp_directory('s103june26_archive_unexpected_') as temp:
            fixture = _archive_mapping_fixture(temp)
            changed = fixture['records'][-1]
            path = fixture['stage'] / 'worker__unexpected_output.json.zst'
            changed['path'] = str(path.absolute())
            fixture['lease']['artifacts'][changed['artifact_id']]['path'] = str(
                path.absolute())
            with self.assertRaisesRegex(recovery.StorageBlocked,
                                        'SEALED_ARCHIVE_INVENTORY_CHANGED'):
                recovery._verify_archive_payloads(fixture['records'], fixture['owned_root'])

        with fixture_temp_directory('s103june26_archive_corrupt_hash_') as temp:
            fixture = _archive_mapping_fixture(temp)
            changed = fixture['records'][0]
            changed['raw_sha256'] = 'f' * 64
            fixture['lease']['artifacts'][changed['artifact_id']]['raw_sha256'] = 'f' * 64
            inventory_sha = recovery.digest(fixture['records'])
            with patch.object(recovery, 'ARCHIVE_INVENTORY_SHA256', inventory_sha):
                with self.assertRaisesRegex(recovery.StorageBlocked,
                                            'SEALED_ARCHIVE_DECODED_HASH_MISMATCH'):
                    recovery._verify_archive_payloads(
                        fixture['records'], fixture['owned_root'])

    def test_windows_subprocess_reaches_original_reader_validation_boundary(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        with fixture_temp_directory('s103june26_reader_boundary_') as temp:
            completed = subprocess.run(
                [sys.executable, '-B', str(Path(__file__)),
                 '--reader-boundary-worker', temp],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(completed.returncode, 0,
                             f'{completed.stdout}\n{completed.stderr}')
            self.assertIn('archive_map=PASS records=19 worker_keys=4', completed.stdout)
            self.assertIn('original_reader_validation=PASS', completed.stdout)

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

    def test_preflight_allows_only_empty_failed_generation_intent_for_quarantine(self):
        with fixture_temp_directory('s103june26_empty_generation_intent_') as temp:
            stack, envelope, context, _state, _stage = _recovery_progress_fixture(Path(temp))
            try:
                root = Path(context['lease']['owned_root'])
                generation = (root / '.work' / recovery.DATE / 'reader_recovery' /
                              recovery.ATTEMPT_ID / 'generation_0001')
                destination = (generation / '.work' / recovery.DATE / 'reader' /
                               'multiplier_authority_slice.jsonl')
                row = {'artifact_id': 'failed-empty-reader-intent',
                       'path': str(destination), 'date': recovery.DATE,
                       'attempt_id': recovery.ATTEMPT_ID, 'deleted': False,
                       'storage_class': RC.TEMPORARY_EXECUTION_ARTIFACT,
                       'phase_role': 'DECODED', 'logical_name': destination.name,
                       'hash_state': 'PENDING_NO_AUTHORITY', 'file_id': None,
                       'allocated_bytes': 0}
                context['lease']['artifacts'][row['artifact_id']] = row
                recovery._verify_recovery_progress(
                    context, envelope['disposition'], receipt_sha=envelope['sha256'])

                row['allocated_bytes'] = 4096
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                            'PENDING_READER_OUTPUT_HAS_UNBOUND_BYTES'):
                    recovery._verify_recovery_progress(
                        context, envelope['disposition'], receipt_sha=envelope['sha256'])
                row['allocated_bytes'] = 0
                row['path'] = str(generation / '.work' / recovery.DATE / 'wrong' /
                                  destination.name)
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                            'UNBOUND_EMPTY_READER_GENERATION_INTENT'):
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

    def test_windows_cli_materializes_reader_outputs_through_original_lifecycle(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        with fixture_temp_directory('s103june26_reader_materialize_') as temp:
            completed = subprocess.run(
                [sys.executable, '-B', str(Path(__file__)),
                 '--reader-materialization-worker', temp],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=45)
            self.assertEqual(completed.returncode, 0,
                             f'{completed.stdout}\n{completed.stderr}')
            self.assertIn('actual_windows_cli=PASS', completed.stdout)
            self.assertIn('actual_lifecycle_decode=PASS', completed.stdout)
            self.assertIn('required_multiplier_output=PASS', completed.stdout)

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

    def test_reader_generation_uses_short_windows_safe_component(self):
        with fixture_temp_directory('s103june26_generation_path_') as temp:
            root = Path(temp)
            date_root = root / '.work' / recovery.DATE / 'reader_recovery' / recovery.ATTEMPT_ID
            (date_root / 'generation_0001').mkdir(parents=True)
            artifacts = {
                'construction.jsonl': {},
                'pareto_dispositions.jsonl': {},
                'multiplier_authority_slice.jsonl': {},
            }
            class Governance:
                @staticmethod
                def snapshot():
                    return {'leases': {recovery.LEASE_ID: {'artifacts': {}}}}

            generation, reusable = recovery._reader_generation(Governance(), artifacts, root)
            self.assertEqual(generation.name, 'g0002')
            self.assertFalse(reusable)
            self.assertEqual(recovery._generation_number(date_root / 'generation_0001'), 1)
            self.assertEqual(recovery._generation_number(generation), 2)

            production_root = (ROOT / 'artifacts' / 'historical_recovery' /
                               'stage02_to_stage13_v100' / 'g536' / 'sustain103_0056')
            legacy = (production_root / '.work' / recovery.DATE / 'reader_recovery' /
                      recovery.ATTEMPT_ID / 'generation_0001' / '.work' /
                      recovery.DATE / 'reader' / 'multiplier_authority_slice.jsonl')
            compact = (production_root / '.work' / recovery.DATE / 'reader_recovery' /
                       recovery.ATTEMPT_ID / 'g0002' / '.work' /
                       recovery.DATE / 'reader' / 'multiplier_authority_slice.jsonl')
            # The test may run from a longer isolated worktree root than the
            # production checkout; preserve the boundary condition rather
            # than pinning the fixture to one absolute root length.
            self.assertGreater(len(str(legacy)),
                               recovery.WINDOWS_LEGACY_MAX_PATH_CHARS)
            self.assertLessEqual(len(str(compact)), recovery.WINDOWS_LEGACY_MAX_PATH_CHARS)

    def test_reader_generation_rejects_missing_required_archive_and_overlong_root(self):
        with fixture_temp_directory('s103june26_generation_reject_') as temp:
            root = Path(temp)
            class Governance:
                @staticmethod
                def snapshot():
                    return {'leases': {recovery.LEASE_ID: {'artifacts': {}}}}

            with self.assertRaisesRegex(recovery.RecoveryBlocked, 'READER_ARCHIVE_SET_INCOMPLETE'):
                recovery._reader_generation(Governance(), {'construction.jsonl': {}}, root)
            artifacts = {'construction.jsonl': {}, 'pareto_dispositions.jsonl': {},
                         'multiplier_authority_slice.jsonl': {}}
            too_long_root = root / ('x' * 100) / ('y' * 100)
            with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                        'READER_GENERATION_PATH_EXCEEDS_WINDOWS_LEGACY_LIMIT'):
                recovery._reader_generation(Governance(), artifacts, too_long_root)

    def test_reader_proxy_rejects_wrong_output_path_before_materializing(self):
        with fixture_temp_directory('s103june26_reader_wrong_path_') as temp:
            root = Path(temp)
            class Governance:
                @staticmethod
                def find_artifact(_lease, _destination):
                    raise recovery.StorageBlocked('fixture output not registered')
            life = type('Life', (), {})()
            life.root = root
            life.lease = 'fixture-lease'
            life.g = Governance()
            proxy = recovery._ReaderLife(life, root / 'g0001', {})
            with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                        'RECOVERY_READER_DESTINATION_OUTSIDE_RUN'):
                proxy.decode_verified_record(root / 'stage', 'construction.jsonl', {},
                                             root.parent / 'outside' / 'construction.jsonl')

    def test_compact_generation_event_path_is_bound_to_attempt_and_owned_root(self):
        with fixture_temp_directory('s103june26_generation_event_') as temp:
            root = Path(temp)
            destination = (root / '.work' / recovery.DATE / 'reader_recovery' /
                           recovery.ATTEMPT_ID / 'g0002' / '.work' / recovery.DATE /
                           'reader' / 'construction.jsonl')
            body = {'original_lease': {'owned_root': str(root)}}
            receipt_sha = 'a' * 64
            event = {'format': 'SUSTAIN103_JUNE26_READER_GENERATION_EVIDENCE_V100',
                     'disposition_sha256': receipt_sha, 'attempt_id': recovery.ATTEMPT_ID,
                     'generation': 2, 'semantic_authority': False,
                     'files': [{'artifact_id': 'fixture-reader', 'path': str(destination)}]}
            with patch.object(recovery, 'GENERATION_DIR', root / 'events'):
                path = recovery._generation_event_path(2)
                path.parent.mkdir()
                path.write_text(json.dumps({'disposition': event,
                    'sha256': recovery.digest(event)}), encoding='utf-8')
                event_path, event_sha = recovery._verify_generation_event(
                    'fixture-reader', {'path': str(destination)}, body,
                    receipt_sha=receipt_sha)
                self.assertEqual(event_path, path)
                self.assertEqual(event_sha, recovery.digest(event))

    def test_interrupted_legacy_generation_is_quarantined_idempotently_then_skipped(self):
        from contextlib import contextmanager
        with fixture_temp_directory('s103june26_generation_interrupt_') as temp:
            root = Path(temp)
            generation = (root / '.work' / recovery.DATE / 'reader_recovery' /
                          recovery.ATTEMPT_ID / 'generation_0001')
            output = generation / '.work' / recovery.DATE / 'reader' / 'construction.jsonl'
            output.parent.mkdir(parents=True)
            payload = b'{"candidate_key":"preserved"}\n'
            output.write_bytes(payload)
            with NativeFile(output, root, pin=True) as handle:
                identity = handle.info
                stored_sha = handle.hash()
            missing = generation / '.work' / recovery.DATE / 'reader' / 'pareto_dispositions.jsonl'
            state = {'leases': {recovery.LEASE_ID: {'owned_root': str(root), 'artifacts': {
                'present-reader': {'artifact_id': 'present-reader', 'path': str(output),
                    'date': recovery.DATE, 'attempt_id': recovery.ATTEMPT_ID, 'deleted': False,
                    'storage_class': RC.TEMPORARY_EXECUTION_ARTIFACT, 'phase_role': 'DECODED',
                    'hash_state': 'SEALED_EXACT', 'file_id': identity['file_id'],
                    'stored_sha256': stored_sha, 'raw_sha256': stored_sha,
                    'logical_bytes': len(payload), 'allocated_bytes': identity['allocated_bytes']},
                'empty-reader-intent': {'artifact_id': 'empty-reader-intent', 'path': str(missing),
                    'date': recovery.DATE, 'attempt_id': recovery.ATTEMPT_ID, 'deleted': False,
                    'storage_class': RC.TEMPORARY_EXECUTION_ARTIFACT, 'phase_role': 'DECODED',
                    'hash_state': 'PENDING_NO_AUTHORITY', 'file_id': None,
                    'allocated_bytes': 0},
            }}}}
            class Governance:
                def snapshot(self):
                    return self.state
                @contextmanager
                def transaction(self):
                    yield self.state
                def _capacity(self, _state, *, extra=0):
                    return None
                def artifact(self, _lease, artifact_id):
                    return self.state['leases'][recovery.LEASE_ID]['artifacts'][artifact_id]
            governance = Governance()
            governance.state = state
            body = {'original_lease': {'owned_root': str(root)}}
            artifacts = {'construction.jsonl': {'raw_sha256': stored_sha,
                                                 'raw_bytes': len(payload),
                                                 'stored_sha256': stored_sha,
                                                 'stored_bytes': len(payload)},
                         'pareto_dispositions.jsonl': {'raw_sha256': '1' * 64,
                                                       'raw_bytes': 10,
                                                       'stored_sha256': '2' * 64}}
            with patch.object(recovery, 'GENERATION_DIR', root / 'generation_events'):
                recovery._quarantine_abandoned_generations(governance, body, artifacts)
                files_after_first = output.read_bytes()
                first_state = json.loads(json.dumps(state))
                event_path, event_sha = recovery._verify_generation_event(
                    'present-reader', state['leases'][recovery.LEASE_ID]['artifacts'][
                        'present-reader'], body, receipt_sha=recovery.digest(body))
                self.assertTrue(event_path.is_file())
                event_file_sha = hashlib.sha256(event_path.read_bytes()).hexdigest()
                self.assertEqual(state['leases'][recovery.LEASE_ID]['artifacts'][
                    'empty-reader-intent']['cancelled_empty_intent'], True)
                recovery._quarantine_abandoned_generations(governance, body, artifacts)
                self.assertEqual(state, first_state)
                self.assertEqual(output.read_bytes(), files_after_first)
                self.assertEqual(hashlib.sha256(event_path.read_bytes()).hexdigest(),
                                 event_file_sha)
                next_generation, reusable = recovery._reader_generation(
                    governance, artifacts, root)
                self.assertEqual(next_generation.name, 'g0002')
                self.assertFalse(reusable)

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
            with self.assertRaisesRegex(recovery.StorageBlocked,
                                        'READER_VALIDATOR_BINDING_CHANGED'):
                validator(stage, dict(artifacts, extra=dict(artifacts['construction.jsonl'])),
                          selection, None)
            wrong_selection = dict(selection, decision_date='2023-06-27')
            with self.assertRaisesRegex(recovery.StorageBlocked,
                                        'READER_VALIDATOR_BINDING_CHANGED'):
                validator(stage, artifacts, wrong_selection, None)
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
        recovery_calls = function_calls(recovery_tree, '_publish_existing_outputs')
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
elif __name__ == '__main__' and len(sys.argv) == 3 and sys.argv[1] == '--reader-boundary-worker':
    _reader_boundary_worker(sys.argv[2])
elif __name__ == '__main__' and len(sys.argv) == 3 and sys.argv[1] == '--reader-materialization-worker':
    _reader_materialization_cli_worker(sys.argv[2])
elif __name__ == '__main__' and len(sys.argv) == 3 and sys.argv[1] == '--preflight-worker':
    _preflight_cli_worker(sys.argv[2])
elif __name__ == '__main__':
    unittest.main()
