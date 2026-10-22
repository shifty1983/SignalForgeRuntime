"""Governed reuse and publication recovery for sustain103's June 26 reader stop.

This adapter is pinned to one existing continuation, batch, lease, attempt,
failed-state image, stop record, and checkpoint. It never launches a worker or
reconstruction. Disposition, publication recovery, and sustained continuation
are separate operator authorizations.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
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

from signalforge.runtime.storage_governance_v100 import (
    NativeFile, RetentionClass as RC, StorageBlocked, process_identity, require, sha,
)
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch_api
from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
from tools.workflow.historical_replay import production_storage_governed_recovery_lifecycle_v100 as lifecycle_api
from tools.workflow.historical_replay import validate_two_group_storage_governed_recovery_canary_v100 as readers


PARENT_PLAN_SHA = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
PARENT_FAILED_DIGEST = '15e2688ad609d52120686f19ebd3a449d9a32810922893ce174b4462d1a28e3b'
BATCH_ID = 'sustain103_0056'
BATCH_PLAN_SHA = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
BATCH_FAILED_DIGEST = '7c6b25f349ce06e88098f721e931d2bd3274777e33944535a91f4258280aa463'
LEASE_ID = '2b50fecb297b4d40bceb468eda1d5284'
LEASE_FAILED_DIGEST = 'b353da131ec0262c3c23bddf9c6e2172df8081b8862a60b740ac1aa5ad193b32'
DATE = '2023-06-26'
ATTEMPT_ID = '124e79d3ffdd48beb90312c70f454d54'
STOP_SHA256 = '3b857342ce6cdae50ca55b88d85619bc9529c4d4e59e757fda6d7edfc20eeea8'
CHECKPOINT_SHA256 = '2773b3511e751f445297a0f6a2817438fd9dcfe7b94a166a374182d343638149'
CHECKPOINT_FILE_SHA256 = '00712f8868c65597fb691fdfd78b7bddb6aded681cd1a8e3a13582cf3213748d'
CHECKPOINT_GENERATION = 2
JUNE21_RECEIPT = '9c4f3a06dd619c9e0d5b103d536d76477add480a2b340c219add2610578c0e57'
JUNE23_RECEIPT = '639b1337f9225538ea887632177c52ec3feb998988df38cbb44a9bba0a5eb054'
WORKER_RESULT_SHA256 = '5ed5807bf2659886ed17f19530573264ac7044e24d0d3e7d4bc798a94de6b179'
WORKER_RESULT_ARTIFACT_ID = 'e2b2fb0933214193972452c72aa01312'
PARTIAL_READER_ARTIFACT_ID = 'f559027b86b643aeb73c555f0959aab5'
PARTIAL_READER_FILE_ID = '3638523009:19421773393165121'
PARTIAL_READER_BYTES = 98_435_072
PARTIAL_READER_PHYSICAL_BYTES = 99_483_648
PARTIAL_READER_ALLOCATED = 100_663_296
PARTIAL_READER_NATIVE_ALLOCATED = 99_483_648
PARTIAL_READER_SHA256 = '52a817a1b3adcc97ed7fdcc937cb6088f29a1dc122ba29bb36558473d88f52a2'
ARCHIVE_COUNT = 19
ARCHIVE_INVENTORY_SHA256 = '21b552440575a417d85567c6b3a930712d6fa553a9c4341431f7484ce6dd75f9'
SOURCE_COUNT = 73
CONTROL_BUDGET = 2 * 1024 * 1024
MAX_PENDING = 8
EVENT = 'SUSTAIN103_BATCH0056_JUNE26_READER_FAILURE_DISPOSITIONED'
FORMAT = 'SUSTAIN103_JUNE26_READER_FAILURE_DISPOSITION_V100'
# The immutable live disposition was issued by this adapter build. Keep this
# exact predecessor hash valid while requiring all other evidence to match.
PRE_BASELINE_GUARD_ADAPTER_SHA256 = \
    '16bb25879464f020b1cbc5554d0718e1db95f3a80a70d4a0d3fd75ce30da9d61'

OUT = ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100'
PARENT_MANIFEST = OUT / 'continuations/sustain103/run_manifest.json'
BATCH_MANIFEST = OUT / 'batches/sustain103_0056/batch_manifest.json'
STATE_ROOT = ROOT / 'artifacts/storage_governance/3638523009'
STATE_FILE = STATE_ROOT / 'admission_state_v100.json'
STOP_PATH = STATE_ROOT / 'stop_2b50fecb_f39b5761.json'
CHECKPOINT = ROOT / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0056/recovery_ledger_v100.json'
DISPOSITION_DIR = STATE_ROOT / 'reader_recovery_dispositions'
DISPOSITION_PATH = DISPOSITION_DIR / f'sustain103_0056_{DATE}_{ATTEMPT_ID}.json'
GENERATION_DIR = STATE_ROOT / 'reader_recovery_generations'
TERMINAL_DIR = ROOT / 'artifacts/current_run/terminal_output'


RecoveryBlocked = StorageBlocked
recovery_batch = v103.batch


def _verify_retirement_reader_binding(permit):
    require(recovery_batch.ProductionVolumeGovernance is v103.DispositionVolumeGovernance and
            permit.get('failed_lease_disposition_sha256') == batch_api.sha(Path(v103.ADDON)) and
            permit.get('failed_lease_guard_amendment_sha256') == batch_api.sha(Path(v103.CORE)),
            'FAILED_RETIREMENT_READER_BINDING_MISMATCH')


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


def _source_bindings(parent, child, *, verify_files=True):
    parent_pins = parent.get('plan', {}).get('source_pins')
    child_pins = child.get('plan', {}).get('source_pins')
    require(isinstance(parent_pins, dict) and parent_pins == child_pins and
            len(parent_pins) == SOURCE_COUNT, 'SOURCE_PIN_MAP_MISMATCH')
    if verify_files:
        for relative, expected in parent_pins.items():
            path = ROOT / relative.replace('\\', '/')
            require(path.is_file() and file_sha(path) == expected,
                    'SOURCE_BINDING_CHANGED:' + relative)
    return digest(parent_pins), parent_pins


def _owned_paths(lease):
    root = Path(lease['owned_root']).resolve()
    stage = root / '.work' / DATE / ('publish_' + ATTEMPT_ID)
    attempt = root / '.work' / DATE / ATTEMPT_ID
    return root, stage, attempt


def _archive_inventory(lease):
    _, stage, _ = _owned_paths(lease)
    rows = []
    for aid, artifact in lease.get('artifacts', {}).items():
        if Path(artifact['path']).parent == stage:
            rows.append({k: artifact.get(k) for k in (
                'artifact_id', 'path', 'file_id', 'stored_sha256', 'raw_sha256',
                'logical_bytes', 'allocated_bytes', 'raw_bytes', 'codec',
                'hash_state', 'storage_class')})
    rows.sort(key=lambda row: row['path'])
    require(len(rows) == ARCHIVE_COUNT and digest(rows) == ARCHIVE_INVENTORY_SHA256,
            'SEALED_ARCHIVE_INVENTORY_CHANGED')
    require(all(row['hash_state'] == 'SEALED_EXACT' and
                row['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE and
                row['codec'] == 'zstd' for row in rows), 'SEALED_ARCHIVE_REGISTRY_INVALID')
    return rows


def _context(state=None):
    parent = _read_manifest(PARENT_MANIFEST)
    child = _read_manifest(BATCH_MANIFEST)
    live_state = _read_state() if state is None else state
    lease = live_state.get('leases', {}).get(LEASE_ID)
    require(isinstance(lease, dict), 'LEASE0056_MISSING')
    checkpoint = read_json(CHECKPOINT)
    stop = read_json(STOP_PATH)
    return {'parent': parent, 'batch': child, 'state': live_state,
            'lease': lease, 'checkpoint': checkpoint, 'stop': stop}


def _verify_identity(context):
    parent, child, lease = (context[key] for key in ('parent', 'batch', 'lease'))
    require(digest(parent) == PARENT_FAILED_DIGEST and parent.get('phase') == 'FAILED_BLOCKED' and
            parent.get('plan_sha256') == PARENT_PLAN_SHA == digest(parent.get('plan')),
            'FAILED_PARENT_IDENTITY_MISMATCH')
    require(Path(parent.get('active_batch', '')).resolve() == BATCH_MANIFEST.resolve(),
            'PARENT_ACTIVE_BATCH_MISMATCH')
    require(digest(child) == BATCH_FAILED_DIGEST and child.get('phase') == 'FAILED_BLOCKED' and
            child.get('active_date') == DATE and child.get('lease') == LEASE_ID and
            child.get('plan_sha256') == BATCH_PLAN_SHA == digest(child.get('plan')),
            'BATCH0056_FAILURE_IDENTITY_MISMATCH')
    require(digest(lease) == LEASE_FAILED_DIGEST and lease.get('status') == 'FAILED_BLOCKED' and
            lease.get('active_date') is None and lease.get('run_id') ==
            'capacity_capped_v100_sustain103_0056', 'LEASE0056_FAILURE_IDENTITY_MISMATCH')
    attempt = lease.get('dates', {}).get(DATE, {})
    require(attempt.get('state') == 'FAILED_BLOCKED' and attempt.get('attempts') == 1 and
            attempt.get('attempt_id') == ATTEMPT_ID and
            attempt.get('start_allocated') == 60_555_264, 'JUNE26_ATTEMPT_IDENTITY_MISMATCH')
    require(child['plan'].get('batch_id') == BATCH_ID and
            child['plan'].get('owned_root') == lease['owned_root'] and
            Path(parent['active_batch']).resolve() == BATCH_MANIFEST.resolve(),
            'PLAN_OR_BATCH_BINDING_MISMATCH')
    require(child['plan']['permit'] == lease['permit'] and
            child['plan']['permit_sha256'] == lease['permit_sha256'] == digest(lease['permit']) and
            lease['permit'].get('scope') == 'BOUNDED_BATCH' and
            lease['permit'].get('run_id') == 'capacity_capped_v100_sustain103_0056' and
            lease['permit'].get('max_attempts') == 1 and
            lease['permit'].get('retry_dates') == [] and DATE in lease['permit'].get('dates', []) and
            lease['permit'].get('controller_sha256') == batch_api.sha(Path(v103.__file__)) and
            lease['permit'].get('production_lifecycle_sha256') ==
            batch_api.sha(Path(lifecycle_api.__file__)), 'BOUNDED_BATCH_PERMIT_BINDING_MISMATCH')
    _verify_retirement_reader_binding(lease['permit'])
    require(lease['permit'].get('expires_epoch', 0) > time.time(), 'BOUNDED_BATCH_PERMIT_EXPIRED')
    require(digest(context['checkpoint']) == CHECKPOINT_SHA256 and
            context['checkpoint'].get('generation') == CHECKPOINT_GENERATION and
            set(context['checkpoint'].get('dates', {})) == {'2023-06-21', '2023-06-23'},
            'ACCEPTED_CHECKPOINT_CHANGED')
    for date, receipt_sha in (('2023-06-21', JUNE21_RECEIPT), ('2023-06-23', JUNE23_RECEIPT)):
        entry = context['checkpoint']['dates'][date]
        receipt = Path(entry['bundle']) / 'acceptance_receipt.json'
        require(entry.get('state') == 'COMPLETE_ACCEPTED' and
                entry.get('receipt_sha256') == receipt_sha and
                receipt.is_file() and file_sha(receipt) == receipt_sha and
                child.get('completed', {}).get(date, {}).get('receipt_sha256') == receipt_sha,
                'PREVIOUS_ACCEPTANCE_CHANGED:' + date)
    require(STOP_PATH.is_file() and file_sha(STOP_PATH) == STOP_SHA256 and
            context['stop'].get('status') == 'FAILED_BLOCKED' and
            context['stop'].get('run_id') == lease['run_id'] and
            context['stop'].get('owner') == lease.get('owner') and
            context['stop'].get('reason', {}).get('detail') == '[WinError 5] Access is denied.',
            'ORIGINAL_STOP_RECORD_CHANGED')
    pins_sha, pins = _source_bindings(parent, child)
    require(context['state'].get('policy_sha256') == lease['permit'].get('policy_sha256'),
            'STORAGE_POLICY_BINDING_CHANGED')

    root, stage, attempt_root = _owned_paths(lease)
    worker_path = attempt_root / 'worker_result_production_v100.json'
    worker = lease['artifacts'].get(WORKER_RESULT_ARTIFACT_ID)
    require(worker and Path(worker['path']) == worker_path and worker_path.is_file() and
            worker['hash_state'] == 'SEALED_EXACT' and worker['stored_sha256'] == WORKER_RESULT_SHA256 and
            file_sha(worker_path) == WORKER_RESULT_SHA256,
            'SEALED_WORKER_RESULT_CHANGED')
    record = read_json(worker_path)
    require(record.get('decision_date') == DATE and record.get('second_replay_executed') is False and
            record.get('execution_mode') == lifecycle_api.MODE and
            record.get('manifest_sha256') == lease['permit']['manifest_sha256'] and
            record.get('core_sha256') == lifecycle_api.CORE_SHA and
            record.get('result', {}).get('decision_date') == DATE and
            record.get('result', {}).get('replay') == 1,
            'WORKER_RESULT_CONTRACT_CHANGED')
    require(stage.is_dir() and not (stage / 'acceptance_receipt.json').exists() and
            not (root / 'accepted' / DATE / ATTEMPT_ID).exists() and
            lease.get('publication') is None and DATE not in lease.get('accounting', {}) and
            DATE not in lease.get('accepted_dates', {}) and
            DATE not in context['checkpoint'].get('dates', {}) and
            DATE not in parent.get('completed', {}) and DATE not in child.get('completed', {}),
            'JUNE26_PUBLICATION_OR_ACCEPTANCE_ALREADY_PRESENT')
    partial_path = root / '.work' / DATE / 'reader' / 'construction.jsonl'
    partial = lease['artifacts'].get(PARTIAL_READER_ARTIFACT_ID)
    require(partial and Path(partial['path']) == partial_path and partial_path.is_file() and
            partial['hash_state'] == 'PENDING_NO_AUTHORITY' and
            partial['file_id'] == PARTIAL_READER_FILE_ID and
            partial['logical_bytes'] == PARTIAL_READER_BYTES and
            partial['allocated_bytes'] == PARTIAL_READER_ALLOCATED and
            partial_path.stat().st_size == PARTIAL_READER_PHYSICAL_BYTES,
            'ORIGINAL_PARTIAL_READER_CHANGED')
    partial_proof = _verify_original_partial_file(partial_path, root)
    archives = _archive_inventory(lease)
    require(not (root / '.work' / DATE / 'reader_recovery').exists(),
            'UNRECONCILED_PRIOR_READER_RECOVERY_NAMESPACE')
    require(not (root / 'accepted' / DATE).exists() and
            not (root / 'publication_intent' / DATE).exists(),
            'JUNE26_ACCEPTED_OR_PUBLICATION_PATH_PRESENT')
    date_root = root / '.work' / DATE
    declared = {row['path'] for row in lease['artifacts'].values()
                if row.get('date') == DATE and not row.get('deleted')}
    actual = {str(path.absolute()) for path in date_root.rglob('*') if path.is_file()}
    require(actual == declared, 'JUNE26_UNREGISTERED_OR_MISSING_SCRATCH_FILE')
    return {'source_bindings_sha256': pins_sha, 'source_binding_count': len(pins),
            'worker_result': {'artifact_id': WORKER_RESULT_ARTIFACT_ID,
                              'sha256': WORKER_RESULT_SHA256,
                              'file_id': worker['file_id'], 'path': str(worker_path)},
            'partial_reader': {**partial_proof, 'artifact_id': PARTIAL_READER_ARTIFACT_ID,
                               'path': str(partial_path), 'logical_bytes': PARTIAL_READER_BYTES,
                               'allocated_bytes': PARTIAL_READER_ALLOCATED,
                               'observed_file_bytes': PARTIAL_READER_PHYSICAL_BYTES,
                               'native_allocated_bytes': PARTIAL_READER_NATIVE_ALLOCATED,
                               'semantic_authority': False},
            'archive_inventory_sha256': digest(archives), 'archive_count': len(archives),
            'archives': archives,
            'accepted_checkpoint': {'generation': CHECKPOINT_GENERATION,
                'sha256': CHECKPOINT_SHA256, 'accepted_receipts': {
                    '2023-06-21': JUNE21_RECEIPT, '2023-06-23': JUNE23_RECEIPT}}}


def _native_file_proof(path, root, *, expected_file_id=None):
    with NativeFile(path, root, pin=True) as handle:
        require(handle.info['link_count'] == 1 and
                (expected_file_id is None or handle.info['file_id'] == expected_file_id),
                'NATIVE_FILE_IDENTITY_OR_LINK_CONFLICT')
        return {'file_id': handle.info['file_id'], 'logical_bytes': handle.info['logical_bytes'],
                'allocated_bytes': handle.info['allocated_bytes'],
                'stored_sha256': handle.hash(), 'link_count': handle.info['link_count']}


def _verify_original_partial_file(path, root):
    proof = _native_file_proof(path, root, expected_file_id=PARTIAL_READER_FILE_ID)
    require(proof['stored_sha256'] == PARTIAL_READER_SHA256 and
            proof['logical_bytes'] == PARTIAL_READER_PHYSICAL_BYTES and
            proof['allocated_bytes'] == PARTIAL_READER_NATIVE_ALLOCATED,
            'ORIGINAL_PARTIAL_READER_CONTENT_CHANGED')
    return proof


def _verify_archive_payloads(inventory, root):
    """Prove stored identity and bounded decoded bytes before archive reuse."""
    import zstandard
    root = Path(root).resolve()
    expected_stage = root / '.work' / DATE / ('publish_' + ATTEMPT_ID)
    expected_accepted = root / 'accepted' / DATE / ATTEMPT_ID
    require(len(inventory) == ARCHIVE_COUNT and
            digest(inventory) == ARCHIVE_INVENTORY_SHA256,
            'SEALED_ARCHIVE_INVENTORY_CHANGED')
    verified = []
    for record in inventory:
        recorded_path = Path(record['path']).absolute()
        require(recorded_path.parent == expected_stage,
                'SEALED_ARCHIVE_ORIGINAL_PATH_CHANGED')
        path = recorded_path
        if not path.is_file() and (expected_accepted / recorded_path.name).is_file():
            path = expected_accepted / recorded_path.name
        require(path.is_relative_to(root) and path.is_file() and
                record.get('codec') == 'zstd' and
                isinstance(record.get('raw_bytes'), int) and record['raw_bytes'] >= 0 and
                isinstance(record.get('raw_sha256'), str) and
                len(record['raw_sha256']) == 64,
                'SEALED_ARCHIVE_RECORD_INVALID')
        with NativeFile(path, root, pin=True) as handle:
            require(handle.info['file_id'] == record['file_id'] and
                    handle.info['link_count'] == 1 and
                    handle.hash() == record['stored_sha256'],
                    'SEALED_ARCHIVE_NATIVE_IDENTITY_CHANGED')
        observed = hashlib.sha256()
        decoded_bytes = 0
        with path.open('rb') as source, zstandard.ZstdDecompressor().stream_reader(source) as reader:
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                decoded_bytes += len(chunk)
                require(decoded_bytes <= record['raw_bytes'],
                        'SEALED_ARCHIVE_DECODED_SIZE_EXCEEDED')
                observed.update(chunk)
        require(decoded_bytes == record['raw_bytes'] and
                observed.hexdigest() == record['raw_sha256'],
                'SEALED_ARCHIVE_DECODED_HASH_MISMATCH')
        verified.append({'artifact_id': record['artifact_id'],
                         'stored_sha256': record['stored_sha256'],
                         'raw_sha256': record['raw_sha256'],
                         'decoded_bytes': decoded_bytes})
    return verified


def _target_parent(original, receipt_sha):
    target = json.loads(canonical(original))
    history = list(target.get('recovery_history', []))
    event = {'event': EVENT, 'date': DATE, 'attempt_id': ATTEMPT_ID,
             'receipt_sha256': receipt_sha, 'attempt_limit_changed': False}
    matches = [item for item in history if item.get('event') == EVENT and
               item.get('date') == DATE and item.get('attempt_id') == ATTEMPT_ID]
    require(not matches or matches == [event], 'CONFLICTING_PARENT_RECOVERY_HISTORY')
    if not matches:
        history.append(event)
    target['recovery_history'] = history
    target['phase'] = 'RUNNING'
    target['blockers'] = []
    target.pop('failure', None)
    return target


def _target_batch(original, receipt_sha):
    target = json.loads(canonical(original))
    history = list(target.get('recovery_history', []))
    event = {'event': EVENT, 'date': DATE, 'attempt_id': ATTEMPT_ID,
             'receipt_sha256': receipt_sha, 'attempt_limit_changed': False}
    matches = [item for item in history if item.get('event') == EVENT and
               item.get('date') == DATE and item.get('attempt_id') == ATTEMPT_ID]
    require(not matches or matches == [event], 'CONFLICTING_BATCH_RECOVERY_HISTORY')
    if not matches:
        history.append(event)
    target['recovery_history'] = history
    target['phase'] = 'RUNNING'
    target['active_date'] = DATE
    target.pop('failure', None)
    return target


def _target_lease(original, receipt_sha):
    target = json.loads(canonical(original))
    history = list(target.get('recovery_history', []))
    event = {'event': EVENT, 'date': DATE, 'attempt_id': ATTEMPT_ID,
             'receipt_sha256': receipt_sha, 'attempt_limit_changed': False}
    matches = [item for item in history if item.get('event') == EVENT and
               item.get('date') == DATE and item.get('attempt_id') == ATTEMPT_ID]
    require(not matches or matches == [event], 'CONFLICTING_LEASE_RECOVERY_HISTORY')
    if not matches:
        history.append(event)
    target['recovery_history'] = history
    target['status'] = 'RUNNING'
    target['active_date'] = DATE
    target['dates'][DATE]['state'] = 'RUNNING'
    target['error'] = None
    return target


def _verify_artifact_release_baseline(artifact_id, before, now, *, publication, checkpoint):
    """Keep disposition-baseline tombstones exact; gate any new release normally."""
    if before.get('deleted') is True:
        require(now == before, 'PREEXISTING_RELEASED_ARTIFACT_CHANGED:' + artifact_id)
        return
    if now.get('deleted'):
        require(publication and publication.get('state') == 'PUBLISHED' and
                DATE in checkpoint.get('dates', {}) and
                before['storage_class'] == RC.TEMPORARY_EXECUTION_ARTIFACT,
                'PREPUBLICATION_SCRATCH_RELEASED')


def _verify_original_artifact_registration(artifact_id, before, current_artifacts,
                                          *, publication, checkpoint):
    now = current_artifacts.get(artifact_id)
    require(now is not None, 'ORIGINAL_ARTIFACT_REGISTRATION_MISSING:' + artifact_id)
    _verify_artifact_release_baseline(
        artifact_id, before, now, publication=publication, checkpoint=checkpoint)
    return now


def _verify_metadata_publication_baseline(original_lease, lease, metadata_key):
    """Retain immutable prior metadata records and allow only this receipt key."""
    original = original_lease.get('metadata_publications', {})
    current = lease.get('metadata_publications', {})
    require(isinstance(original, dict) and isinstance(current, dict),
            'METADATA_PUBLICATION_REGISTRY_INVALID')
    require(all(key in current and current[key] == value
                for key, value in original.items()),
            'PREEXISTING_METADATA_PUBLICATION_CHANGED')
    require(set(current) - set(original) <= {metadata_key},
            'UNBOUND_METADATA_PUBLICATION_INTENT')


def _envelope(body):
    return {'disposition': body, 'sha256': digest(body)}


def _write_immutable(path, body, *, inject=lambda _: None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = _envelope(body)
    if path.exists():
        require(read_json(path) == expected, 'CONFLICTING_IMMUTABLE_RECOVERY_RECEIPT')
        return expected['sha256']
    pending = list(path.parent.glob(path.name + '.pending.*'))
    require(len(pending) < MAX_PENDING, 'PENDING_RECOVERY_RECEIPT_LIMIT')
    temporary = path.with_name(path.name + '.pending.' + uuid.uuid4().hex)
    payload = (canonical(expected) + '\n').encode('utf-8')
    require(len(payload) <= CONTROL_BUDGET, 'RECOVERY_RECEIPT_CONTROL_CAP')
    with temporary.open('xb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    inject('after_receipt_temp')
    try:
        os.link(temporary, path)
    except FileExistsError:
        require(read_json(path) == expected, 'CONFLICTING_IMMUTABLE_RECOVERY_RECEIPT')
    inject('after_receipt_publish')
    return expected['sha256']


def _receipt_body(context, proof, *, authorized_by):
    protected = {str(CHECKPOINT): file_sha(CHECKPOINT), str(STOP_PATH): STOP_SHA256}
    for entry in context['checkpoint']['dates'].values():
        receipt = Path(entry['bundle']) / 'acceptance_receipt.json'
        protected[str(receipt)] = entry['receipt_sha256']
    return {
        'format': FORMAT, 'event': EVENT, 'continuation': 'sustain103',
        'batch_id': BATCH_ID, 'batch_plan_sha256': BATCH_PLAN_SHA,
        'lease_id': LEASE_ID, 'parent_plan_sha256': PARENT_PLAN_SHA,
        'date': DATE, 'attempt_id': ATTEMPT_ID,
        'failure': {'classification': 'PermissionError',
                    'detail': '[WinError 5] Access is denied.',
                    'phase': 'PREPUBLICATION_READER_VALIDATION'},
        'authorized_by': authorized_by.strip(), 'authorized_utc_epoch': int(time.time()),
        'authorization': {'failed_state_disposition_authorized': True,
                          'publication_recovery_authorized': False,
                          'sustained_production_authorized': False},
        'preserved_policy': {'attempt_limit_changed': False, 'retry_policy_changed': False,
                             'attempt_count_incremented': False, 'attempt_id_changed': False,
                             'plan_changed': False, 'lease_identity_changed': False,
                             'source_bindings_changed': False, 'worker_launched': False,
                             'reconstruction_executed': False},
        'original_parent': context['parent'], 'original_batch': context['batch'],
        'original_lease': context['lease'], 'original_stop': context['stop'],
        'original_parent_digest': digest(context['parent']),
        'original_batch_digest': digest(context['batch']),
        'original_lease_digest': digest(context['lease']),
        'stop_record_sha256': STOP_SHA256,
        'source_bindings': {'sha256': proof['source_bindings_sha256'],
                            'count': proof['source_binding_count']},
        'accepted_checkpoint': proof['accepted_checkpoint'],
        'original_checkpoint': context['checkpoint'],
        'original_checkpoint_sha256': CHECKPOINT_SHA256,
        'worker_result': proof['worker_result'],
        'partial_reader_evidence': proof['partial_reader'],
        'partial_reader_semantic_authority': False,
        'archive_inventory': {'sha256': proof['archive_inventory_sha256'],
                              'count': proof['archive_count'], 'records': proof['archives']},
        'protected_files': protected,
        'permit_authority': {'source': 'batch0056.plan.permit', 'scope': 'BOUNDED_BATCH',
                             'permit_sha256': context['lease']['permit_sha256'],
                             'expires_epoch': context['lease']['permit']['expires_epoch']},
        'adapter_sha256': file_sha(Path(__file__)),
        'controller_sha256': batch_api.sha(Path(batch_api.__file__)),
        'lifecycle_sha256': batch_api.sha(Path(lifecycle_api.__file__)),
    }


def _verify_receipt(envelope, *, expected_sha=None):
    require(isinstance(envelope, dict) and set(envelope) == {'disposition', 'sha256'} and
            envelope['sha256'] == digest(envelope['disposition']), 'RECOVERY_RECEIPT_CORRUPT')
    if expected_sha is not None:
        require(envelope['sha256'] == expected_sha, 'RECOVERY_RECEIPT_HASH_MISMATCH')
    body = envelope['disposition']
    require(body.get('format') == FORMAT and body.get('event') == EVENT and
            body.get('continuation') == 'sustain103' and body.get('batch_id') == BATCH_ID and
            body.get('batch_plan_sha256') == BATCH_PLAN_SHA and body.get('lease_id') == LEASE_ID and
            body.get('parent_plan_sha256') == PARENT_PLAN_SHA and body.get('date') == DATE and
            body.get('attempt_id') == ATTEMPT_ID and body.get('stop_record_sha256') == STOP_SHA256,
            'RECOVERY_RECEIPT_IDENTITY_CHANGED')
    require(body.get('authorization') == {'failed_state_disposition_authorized': True,
            'publication_recovery_authorized': False, 'sustained_production_authorized': False} and
            body.get('partial_reader_semantic_authority') is False and
            body.get('failure') == {'classification': 'PermissionError',
                'detail': '[WinError 5] Access is denied.',
                'phase': 'PREPUBLICATION_READER_VALIDATION'} and
            body.get('preserved_policy') == {
                'attempt_limit_changed': False, 'retry_policy_changed': False,
                'attempt_count_incremented': False, 'attempt_id_changed': False,
                'plan_changed': False, 'lease_identity_changed': False,
                'source_bindings_changed': False, 'worker_launched': False,
                'reconstruction_executed': False} and
            body.get('adapter_sha256') in {
                file_sha(Path(__file__)), PRE_BASELINE_GUARD_ADAPTER_SHA256} and
            body.get('controller_sha256') == batch_api.sha(Path(batch_api.__file__)) and
            body.get('lifecycle_sha256') == batch_api.sha(Path(lifecycle_api.__file__)),
            'RECOVERY_RECEIPT_AUTHORITY_OR_CODE_BINDING_CHANGED')
    require(digest(body.get('original_parent')) == PARENT_FAILED_DIGEST and
            digest(body.get('original_batch')) == BATCH_FAILED_DIGEST and
            digest(body.get('original_lease')) == LEASE_FAILED_DIGEST and
            digest(body.get('original_stop')) == STOP_SHA256 and
            body.get('original_parent_digest') == PARENT_FAILED_DIGEST and
            body.get('original_batch_digest') == BATCH_FAILED_DIGEST and
            body.get('original_lease_digest') == LEASE_FAILED_DIGEST,
            'RECOVERY_ORIGINAL_FAILURE_EVIDENCE_CHANGED')
    checkpoint = body.get('original_checkpoint')
    require(isinstance(checkpoint, dict) and
            digest(checkpoint) == body.get('original_checkpoint_sha256') == CHECKPOINT_SHA256 and
            checkpoint.get('generation') == CHECKPOINT_GENERATION and
            set(checkpoint.get('dates', {})) == {'2023-06-21', '2023-06-23'} and
            body.get('accepted_checkpoint') == {
                'generation': CHECKPOINT_GENERATION,
                'sha256': CHECKPOINT_SHA256,
                'accepted_receipts': {
                    '2023-06-21': JUNE21_RECEIPT,
                    '2023-06-23': JUNE23_RECEIPT}},
            'RECOVERY_ORIGINAL_CHECKPOINT_EVIDENCE_CHANGED')
    for date, expected_receipt in (('2023-06-21', JUNE21_RECEIPT),
                                   ('2023-06-23', JUNE23_RECEIPT)):
        entry = checkpoint['dates'][date]
        require(entry.get('state') == 'COMPLETE_ACCEPTED' and
                entry.get('receipt_sha256') == expected_receipt,
                'RECOVERY_ORIGINAL_ACCEPTED_DATE_CHANGED:' + date)
    require(body.get('source_bindings') == {
                'sha256': digest(body['original_parent']['plan']['source_pins']),
                'count': SOURCE_COUNT} and
            body['original_parent']['plan'].get('source_pins') ==
                body['original_batch']['plan'].get('source_pins'),
            'RECOVERY_ORIGINAL_SOURCE_BINDINGS_CHANGED')
    original_lease = body['original_lease']
    original_attempt = original_lease.get('dates', {}).get(DATE, {})
    permit = original_lease.get('permit', {})
    require(original_lease.get('lease_id') in (None, LEASE_ID) and
            original_lease.get('status') == 'FAILED_BLOCKED' and
            original_attempt.get('state') == 'FAILED_BLOCKED' and
            original_attempt.get('attempt_id') == ATTEMPT_ID and
            original_attempt.get('attempts') == 1 and
            original_lease.get('permit_sha256') == digest(permit) and
            permit.get('scope') == 'BOUNDED_BATCH' and
            permit.get('run_id') == original_lease.get('run_id') and
            permit.get('max_attempts') == 1 and permit.get('retry_dates') == [] and
            DATE in permit.get('dates', []),
            'RECOVERY_ORIGINAL_PERMIT_OR_ATTEMPT_CHANGED')
    _verify_retirement_reader_binding(permit)
    original_checkpoint = checkpoint
    expected_protected = {str(CHECKPOINT): CHECKPOINT_FILE_SHA256,
                          str(STOP_PATH): STOP_SHA256}
    for date, entry in original_checkpoint['dates'].items():
        expected_protected[str(Path(entry['bundle']) / 'acceptance_receipt.json')] = \
            entry['receipt_sha256']
    require(body.get('protected_files') == expected_protected,
            'RECOVERY_PROTECTED_FILE_BINDINGS_CHANGED')
    require(body.get('partial_reader_semantic_authority') is False and
            body.get('partial_reader_evidence', {}).get('artifact_id') ==
                PARTIAL_READER_ARTIFACT_ID and
            body['partial_reader_evidence'].get('file_id') == PARTIAL_READER_FILE_ID and
            body['partial_reader_evidence'].get('stored_sha256') == PARTIAL_READER_SHA256 and
            body['partial_reader_evidence'].get('logical_bytes') == PARTIAL_READER_BYTES and
            body['partial_reader_evidence'].get('observed_file_bytes') ==
                PARTIAL_READER_PHYSICAL_BYTES and
            body['partial_reader_evidence'].get('allocated_bytes') ==
                PARTIAL_READER_ALLOCATED and
            body['partial_reader_evidence'].get('native_allocated_bytes') ==
                PARTIAL_READER_NATIVE_ALLOCATED,
            'RECOVERY_PARTIAL_READER_EVIDENCE_CHANGED')
    worker = body.get('worker_result', {})
    worker_artifact = body['original_lease'].get('artifacts', {}).get(
        WORKER_RESULT_ARTIFACT_ID, {})
    require(worker == {
                'artifact_id': WORKER_RESULT_ARTIFACT_ID,
                'sha256': WORKER_RESULT_SHA256,
                'file_id': worker_artifact.get('file_id'),
                'path': worker_artifact.get('path')} and
            isinstance(worker.get('file_id'), str) and
            worker.get('file_id') and Path(worker.get('path', '')).is_absolute(),
            'RECOVERY_WORKER_RESULT_BINDING_CHANGED')
    archive_inventory = body.get('archive_inventory', {})
    require(archive_inventory.get('count') == ARCHIVE_COUNT and
            archive_inventory.get('sha256') == ARCHIVE_INVENTORY_SHA256 and
            len(archive_inventory.get('records', [])) == ARCHIVE_COUNT and
            digest(archive_inventory['records']) == ARCHIVE_INVENTORY_SHA256 and
            body.get('permit_authority') == {
                'source': 'batch0056.plan.permit', 'scope': 'BOUNDED_BATCH',
                'permit_sha256': body['original_lease'].get('permit_sha256'),
                'expires_epoch': body['original_lease'].get('permit', {}).get('expires_epoch')},
            'RECOVERY_ARCHIVE_OR_PERMIT_BINDING_CHANGED')
    require(isinstance(body.get('authorized_by'), str) and body['authorized_by'].strip(),
            'RECOVERY_AUTHORIZER_MISSING')
    return body


def _verify_protected(body, *, allow_checkpoint_advance=False):
    protected = body.get('protected_files')
    require(isinstance(protected, dict) and protected, 'PROTECTED_EVIDENCE_MISSING')
    for raw_path, expected in protected.items():
        path = Path(raw_path)
        if allow_checkpoint_advance and path == CHECKPOINT:
            continue
        require(path.is_file() and file_sha(path) == expected,
                'PROTECTED_ACCEPTED_EVIDENCE_CHANGED:' + str(path))


def _target_variants(context, body, receipt_sha):
    originals = {'parent': body['original_parent'], 'batch': body['original_batch'],
                 'lease': body['original_lease']}
    targets = {'parent': _target_parent(originals['parent'], receipt_sha),
               'batch': _target_batch(originals['batch'], receipt_sha),
               'lease': _target_lease(originals['lease'], receipt_sha)}
    require(context['parent'] in (originals['parent'], targets['parent']),
            'PARENT_STATE_OUTSIDE_DISPOSITION')
    require(context['batch'] in (originals['batch'], targets['batch']),
            'BATCH_STATE_OUTSIDE_DISPOSITION')
    current_lease = json.loads(canonical(context['lease']))
    original_owner = originals['lease']['owner']
    current_owner = current_lease.get('owner')
    current_lease['owner'] = original_owner
    require(current_lease in (originals['lease'], targets['lease']),
            'LEASE_STATE_OUTSIDE_DISPOSITION')
    if current_owner != original_owner:
        require(isinstance(current_owner, dict) and
                (process_identity(current_owner.get('pid')) is None or
                 current_owner == process_identity()), 'LIVE_OR_REUSED_CONTROLLER_OWNER')
    for worker in context['lease'].get('workers', []):
        require(process_identity(worker.get('pid')) is None, 'LIVE_OLD_WORKER_CONFLICT')
    if context['parent'] == targets['parent']:
        require(context['batch'] == targets['batch'] and current_lease == targets['lease'],
                'PARENT_PROMOTED_BEFORE_CHILD_AND_LEASE')
    if context['batch'] == targets['batch']:
        require(current_lease == targets['lease'], 'BATCH_PROMOTED_BEFORE_LEASE')
    return targets


def _capacity_check(governance, state):
    governance._capacity(state, extra=CONTROL_BUDGET)


def execute_disposition(governance, *, authorized_by, owner_identity=process_identity,
                        now_epoch=None, inject=lambda _: None):
    require(isinstance(authorized_by, str) and authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    now_epoch = int(time.time()) if now_epoch is None else int(now_epoch)
    already_published = False
    with governance.transaction() as state:
        context = _context(state=state)
        _capacity_check(governance, state)
        if DISPOSITION_PATH.exists():
            envelope = read_json(DISPOSITION_PATH)
            body = _verify_receipt(envelope)
            require(body.get('authorized_by') == authorized_by.strip(),
                    'DISPOSITION_AUTHORIZER_CONFLICT')
            receipt_sha = envelope['sha256']
            if context['lease'].get('dates', {}).get(DATE, {}).get('state') == 'COMPLETE_ACCEPTED':
                _verify_post_publication(context, body, receipt_sha)
                already_published = True
                targets = None
            else:
                targets = _target_variants(context, body, receipt_sha)
                _verify_resumable_snapshot(context, body, now_epoch=now_epoch,
                                           owner_identity=owner_identity)
        else:
            proof = _verify_identity(context)
            owner = context['lease'].get('owner', {})
            require(owner_identity(owner.get('pid')) is None, 'LIVE_OR_REUSED_CONTROLLER_OWNER')
            for worker in context['lease'].get('workers', []):
                require(owner_identity(worker.get('pid')) is None, 'LIVE_OR_REUSED_WORKER_OWNER')
            require(context['lease']['permit']['expires_epoch'] > now_epoch,
                    'BOUNDED_BATCH_PERMIT_EXPIRED')
            require(digest(context['parent']) == PARENT_FAILED_DIGEST and
                    digest(context['batch']) == BATCH_FAILED_DIGEST and
                    digest(context['lease']) == LEASE_FAILED_DIGEST,
                    'INITIAL_FAILURE_IMAGE_REQUIRED')
            body = _receipt_body(context, proof, authorized_by=authorized_by)
            receipt_sha = _write_immutable(DISPOSITION_PATH, body, inject=inject)
            _verify_receipt(read_json(DISPOSITION_PATH), expected_sha=receipt_sha)
            targets = _target_variants(context, body, receipt_sha)
        _verify_protected(body, allow_checkpoint_advance=already_published)
        _capacity_check(governance, state)

    if already_published:
        return {'is_ready': True, 'decision': 'SUSTAIN103_JUNE26_ALREADY_PUBLISHED',
                'blocker_count': 0, 'receipt_path': str(DISPOSITION_PATH),
                'receipt_sha256': receipt_sha, 'checkpoint_generation':
                    context['checkpoint'].get('generation'), 'attempt_id': ATTEMPT_ID,
                'attempt_count': 1, 'worker_launched': False,
                'historical_reconstruction_executed': False,
                'publication_authorized_previously': True,
                'sustained_production_authorized': False}

    with governance.transaction() as state:
        current = state['leases'].get(LEASE_ID)
        original = body['original_lease']
        target = targets['lease']
        normalized = json.loads(canonical(current))
        normalized['owner'] = original['owner']
        require(normalized in (original, target), 'LEASE_CHANGED_DURING_DISPOSITION')
        _capacity_check(governance, state)
        if normalized == original:
            state['leases'][LEASE_ID] = target
    inject('after_lease_promotion')

    # Existing governance owns stale-PID detection and owner rebinding.
    current_lease = governance.snapshot()['leases'][LEASE_ID]
    governance.resume_reconcile(LEASE_ID, owner_identity=current_lease['owner'],
        manifest_sha256=recovery_batch.base.MANIFEST_SHA, policy_sha256=governance.policy.sha256)
    context = _context(state=governance.snapshot())
    targets = _target_variants(context, body, receipt_sha)
    _promote_manifest(BATCH_MANIFEST, body['original_batch'], targets['batch'],
                      governance=governance, inject=inject, label='batch')
    context = _context(state=governance.snapshot())
    targets = _target_variants(context, body, receipt_sha)
    require(context['batch'] == targets['batch'], 'BATCH_PROMOTION_REQUIRED')
    _promote_manifest(PARENT_MANIFEST, body['original_parent'], targets['parent'],
                      governance=governance, inject=inject, label='parent')
    return {'is_ready': True, 'decision': 'SUSTAIN103_JUNE26_READER_FAILURE_DISPOSITIONED',
            'blocker_count': 0, 'receipt_path': str(DISPOSITION_PATH),
            'receipt_sha256': receipt_sha, 'parent_phase': 'RUNNING', 'batch_phase': 'RUNNING',
            'lease_status': 'RUNNING', 'active_date': DATE, 'attempt_id': ATTEMPT_ID,
            'attempt_count': 1, 'attempt_limit_changed': False,
            'worker_launched': False, 'reconstruction_executed': False,
            'publication_authorized': False, 'sustained_production_authorized': False}


def _promote_manifest(path, original, target, *, governance, inject, label):
    current = _read_manifest(path)
    require(current in (original, target), 'MANIFEST_CHANGED_DURING_DISPOSITION:' + label)
    if current == target:
        inject('after_' + label + '_promotion')
        return
    pending = list(path.parent.glob(path.name + '.reader_recovery.*'))
    require(len(pending) < MAX_PENDING, 'PENDING_MANIFEST_LIMIT_REQUIRES_REVIEW:' + label)
    staging = path.with_name(path.name + '.reader_recovery.' + uuid.uuid4().hex)
    recovery_batch.save_manifest(staging, target, free_provider=governance._free)
    require(_read_manifest(staging) == target, 'STAGED_MANIFEST_CORRUPT:' + label)
    inject('after_' + label + '_stage')
    batch_api.durable_replace(staging, path)
    require(_read_manifest(path) == target, 'PROMOTED_MANIFEST_CORRUPT:' + label)
    inject('after_' + label + '_promotion')


def _verify_resumable_snapshot(context, body, *, now_epoch, owner_identity):
    """Recheck immutable bindings while allowing only this disposition's transitions."""
    permit = body['original_lease']['permit']
    require(permit.get('expires_epoch', 0) > now_epoch and
            context['lease'].get('permit') == permit and
            context['lease'].get('permit_sha256') == body['original_lease']['permit_sha256'],
            'BOUNDED_BATCH_PERMIT_EXPIRED_OR_CHANGED')
    pins_sha, pins = _source_bindings(body['original_parent'], body['original_batch'])
    require(body.get('source_bindings') == {'sha256': pins_sha, 'count': len(pins)},
            'SOURCE_BINDINGS_CHANGED_AFTER_DISPOSITION')
    require(context.get('checkpoint') == body.get('original_checkpoint') and
            file_sha(CHECKPOINT) == CHECKPOINT_FILE_SHA256,
            'DISPOSITION_RECHECK_CHECKPOINT_CHANGED')
    _verify_protected(body)
    owner = context['lease'].get('owner', {})
    observed = owner_identity(owner.get('pid'))
    require(observed is None or owner == process_identity(), 'LIVE_OR_REUSED_CONTROLLER_OWNER')
    for worker in context['lease'].get('workers', []):
        observed = owner_identity(worker.get('pid'))
        require(observed is None, 'LIVE_OLD_WORKER_CONFLICT')
    require(digest(body.get('archive_inventory', {}).get('records', [])) ==
            body.get('archive_inventory', {}).get('sha256') and
            len(body['archive_inventory']['records']) == ARCHIVE_COUNT,
            'RECORDED_ARCHIVE_INVENTORY_CORRUPT')
    require(digest(_archive_inventory(context['lease'])) ==
            body['archive_inventory']['sha256'], 'SEALED_ARCHIVE_INVENTORY_CHANGED')
    root = Path(context['lease']['owned_root'])
    partial_path = root / '.work' / DATE / 'reader' / 'construction.jsonl'
    partial = context['lease']['artifacts'].get(PARTIAL_READER_ARTIFACT_ID)
    require(partial and Path(partial['path']) == partial_path and partial_path.is_file() and
            partial.get('file_id') == PARTIAL_READER_FILE_ID,
            'PARTIAL_READER_REGISTRY_CHANGED')
    proof = _verify_original_partial_file(partial_path, root)
    require(proof['stored_sha256'] == body['partial_reader_evidence']['stored_sha256'] and
            proof['logical_bytes'] == PARTIAL_READER_PHYSICAL_BYTES and
            proof['allocated_bytes'] == PARTIAL_READER_NATIVE_ALLOCATED,
            'PARTIAL_READER_BYTES_CHANGED')


def _owner_reconcile(governance):
    lease = governance.snapshot()['leases'][LEASE_ID]
    owner = lease['owner']
    observed = process_identity(owner.get('pid'))
    require(observed is None or owner == process_identity(), 'LIVE_OR_REUSED_CONTROLLER_OWNER')
    for worker in lease.get('workers', []):
        observed = process_identity(worker.get('pid'))
        require(observed is None, 'LIVE_OLD_WORKER_CONFLICT')
    governance.resume_reconcile(LEASE_ID, owner_identity=owner,
        manifest_sha256=recovery_batch.base.MANIFEST_SHA, policy_sha256=governance.policy.sha256)


def _verify_dispositioned(context, envelope, *, receipt_sha):
    body = _verify_receipt(envelope, expected_sha=receipt_sha)
    _verify_protected(body)
    require(context['parent'] == _target_parent(body['original_parent'], receipt_sha),
            'DISPOSITIONED_PARENT_MISMATCH')
    require(context['batch'] == _target_batch(body['original_batch'], receipt_sha),
            'DISPOSITIONED_BATCH_MISMATCH')
    lease = context['lease']
    expected = _target_lease(body['original_lease'], receipt_sha)
    normalized = json.loads(canonical(lease)); normalized['owner'] = body['original_lease']['owner']
    require(normalized == expected and lease['active_date'] == DATE and
            lease['dates'][DATE]['attempts'] == 1 and
            lease['dates'][DATE]['attempt_id'] == ATTEMPT_ID,
            'DISPOSITIONED_LEASE_MISMATCH')
    require(body.get('source_bindings') == {'sha256': digest(body['original_parent']['plan']['source_pins']),
            'count': SOURCE_COUNT} and body.get('accepted_checkpoint', {}).get('sha256') == CHECKPOINT_SHA256,
            'DISPOSITION_RECEIPT_SOURCE_OR_CHECKPOINT_MISMATCH')
    return body


def _verify_generation_event(artifact_id, row, body, receipt_sha):
    path = Path(row['path'])
    generation_dir = next((parent for parent in path.parents
        if parent.name.startswith('generation_') or
        (len(parent.name) == 5 and parent.name.startswith('g'))), None)
    require(generation_dir is not None,
            'READER_GENERATION_EVIDENCE_PATH_INVALID')
    generation = _generation_number(generation_dir)
    expected_parent = (Path(body['original_lease']['owned_root']) / '.work' / DATE /
                       'reader_recovery' / ATTEMPT_ID)
    require(generation_dir.parent == expected_parent,
            'READER_GENERATION_EVIDENCE_PATH_INVALID')
    event_path = _generation_event_path(generation)
    envelope = read_json(event_path)
    require(isinstance(envelope, dict) and set(envelope) == {'disposition', 'sha256'} and
            envelope['sha256'] == digest(envelope['disposition']),
            'READER_GENERATION_EVIDENCE_CORRUPT')
    event = envelope['disposition']
    require(event.get('format') == 'SUSTAIN103_JUNE26_READER_GENERATION_EVIDENCE_V100' and
            event.get('disposition_sha256') == receipt_sha and
            event.get('attempt_id') == ATTEMPT_ID and
            event.get('generation') == generation and event.get('semantic_authority') is False and
            any(item.get('artifact_id') == artifact_id and
                item.get('path') == row.get('path') for item in event.get('files', [])),
            'READER_GENERATION_EVIDENCE_BINDING_CHANGED')
    return event_path, envelope['sha256']


def _verify_recovery_progress(context, body, *, receipt_sha, permit_renewal=None):
    """Allow only reader-validation and original publisher interruption points."""
    require(context['parent'] == _target_parent(body['original_parent'], receipt_sha),
            'RECOVERY_PARENT_STATE_CHANGED')
    require(context['batch'] == _target_batch(body['original_batch'], receipt_sha),
            'RECOVERY_BATCH_STATE_CHANGED')
    original = body['original_lease']
    lease = context['lease']
    require(lease.get('run_id') == original['run_id'] and
            lease.get('owned_root') == original['owned_root'] and
            lease.get('permit') == original['permit'] and
            lease.get('permit_sha256') == original['permit_sha256'] and
            lease.get('peak_cap') == original['peak_cap'] and
            context['state'].get('policy_sha256') == lease['permit'].get('policy_sha256') and
            lease.get('status') in ('RUNNING', 'BETWEEN_DATES') and
            lease.get('error') is None, 'RECOVERY_LEASE_CONTROL_BINDING_CHANGED')
    owner = lease.get('owner', {})
    observed = process_identity(owner.get('pid'))
    require(observed is None or owner == process_identity(), 'LIVE_OR_REUSED_CONTROLLER_OWNER')
    for worker in lease.get('workers', []):
        observed = process_identity(worker.get('pid'))
        require(observed is None or worker == process_identity(), 'LIVE_OLD_WORKER_CONFLICT')
    attempt = lease.get('dates', {}).get(DATE, {})
    original_attempt = original['dates'][DATE]
    require(attempt.get('attempt_id') == ATTEMPT_ID and attempt.get('attempts') == 1 and
            attempt.get('start_allocated') == original_attempt.get('start_allocated') and
            attempt.get('state') in ('RUNNING', 'COMPLETE_ACCEPTED'),
            'RECOVERY_ATTEMPT_IDENTITY_CHANGED')
    require((lease.get('active_date') == DATE and lease['status'] == 'RUNNING' and
             attempt['state'] == 'RUNNING') or
            (lease.get('active_date') is None and lease['status'] == 'BETWEEN_DATES' and
             attempt['state'] == 'COMPLETE_ACCEPTED'), 'RECOVERY_DATE_LIFECYCLE_CONFLICT')
    if permit_renewal is None:
        require(lease['permit'].get('expires_epoch', 0) > time.time(),
                'BOUNDED_BATCH_PERMIT_EXPIRED_OR_CHANGED')
    else:
        from tools.workflow.historical_replay import \
            sustain103_batch0056_publication_permit_renewal_v100 as renewal_api
        renewal_envelope, renewal_sha256 = permit_renewal
        renewal_api.verify_live_renewal(
            renewal_envelope, context=context, disposition=body,
            disposition_sha256=receipt_sha, expected_sha=renewal_sha256)
    require(lease['permit'].get('max_attempts') == 1 and
            lease['permit'].get('retry_dates') == [], 'BOUNDED_BATCH_RETRY_POLICY_CHANGED')
    require({date: value for date, value in lease.get('dates', {}).items() if date != DATE} ==
            {date: value for date, value in original.get('dates', {}).items() if date != DATE},
            'OTHER_DATE_ATTEMPT_STATE_CHANGED')
    original_accounting = original.get('accounting', {})
    current_accounting = lease.get('accounting', {})
    require(all(current_accounting.get(date) == value for date, value in original_accounting.items()) and
            set(current_accounting) in (set(original_accounting), set(original_accounting) | {DATE}),
            'OTHER_DATE_ACCOUNTING_CHANGED')
    require(lease.get('workers', []) in (original.get('workers', []), []),
            'RECOVERY_WORKER_REGISTRATION_CHANGED')

    publication = lease.get('publication')
    root, staging, _ = _owned_paths(lease)
    accepted = root / 'accepted' / DATE / ATTEMPT_ID
    if publication is None:
        require(not accepted.exists(), 'ACCEPTED_BUNDLE_WITHOUT_PUBLICATION_INTENT')
    else:
        require(publication.get('date') == DATE and
                Path(publication.get('staging', '')).resolve() == staging.resolve() and
                Path(publication.get('accepted', '')).resolve() == accepted.resolve() and
                publication.get('state') in ('PROMOTION_PENDING', 'PUBLISHED') and
                isinstance(publication.get('receipt_sha256'), str) and
                len(publication['receipt_sha256']) == 64,
                'PUBLICATION_INTENT_OUTSIDE_RECOVERY_BOUNDARY')
        if publication['state'] == 'PUBLISHED':
            require(accepted.is_dir() and not staging.exists(),
                    'PUBLISHED_FILESYSTEM_BOUNDARY_CONFLICT')
        elif staging.exists() and accepted.exists():
            require(False, 'PUBLICATION_PROMOTION_FILESYSTEM_CONFLICT')

    original_checkpoint = body['original_checkpoint']
    baseline_dates = original_checkpoint['dates']
    checkpoint = context['checkpoint']
    expected_dates = {'2023-06-21', '2023-06-23'}
    require(set(checkpoint.get('dates', {})) in (expected_dates, expected_dates | {DATE}) and
            checkpoint.get('generation') in (CHECKPOINT_GENERATION, CHECKPOINT_GENERATION + 1),
            'RECOVERY_CHECKPOINT_BOUNDARY_CHANGED')
    require(body.get('original_checkpoint_sha256') == CHECKPOINT_SHA256 and
            digest(original_checkpoint) == CHECKPOINT_SHA256 and
            body.get('accepted_checkpoint', {}).get('accepted_receipts') == {
                date: baseline_dates[date]['receipt_sha256'] for date in expected_dates},
            'ORIGINAL_CHECKPOINT_RECEIPT_BINDING_CHANGED')
    for date, original_entry in baseline_dates.items():
        entry = checkpoint['dates'][date]
        require(entry == original_entry and entry.get('state') == 'COMPLETE_ACCEPTED' and
                entry.get('receipt_sha256') == body['accepted_checkpoint']['accepted_receipts'][date],
                'PREVIOUS_ACCEPTED_DATE_CHANGED:' + date)
    if DATE in checkpoint['dates']:
        entry = checkpoint['dates'][DATE]
        require(entry.get('state') == 'COMPLETE_ACCEPTED' and publication and
                publication.get('state') == 'PUBLISHED' and
                publication.get('receipt_sha256') == entry.get('receipt_sha256') and
                Path(entry.get('bundle', '')).resolve() == accepted.resolve(),
                'JUNE26_CHECKPOINT_PUBLICATION_CONFLICT')
        date_accounting = current_accounting.get(DATE)
        require(date_accounting is None or
                date_accounting.get('receipt_sha256') == entry.get('receipt_sha256') and
                date_accounting.get('checkpoint_generation') == checkpoint.get('generation'),
                'JUNE26_ACCOUNTING_RECEIPT_CONFLICT')
        if lease['status'] == 'BETWEEN_DATES':
            require(lease['active_date'] is None and attempt['state'] == 'COMPLETE_ACCEPTED' and
                    date_accounting is not None,
                    'JUNE26_FINAL_DATE_STATE_INCOMPLETE')
        else:
            require(lease['status'] == 'RUNNING' and lease['active_date'] == DATE and
                    attempt['state'] == 'RUNNING', 'JUNE26_RECOVERY_DATE_STATE_CONFLICT')
    else:
        require(checkpoint == original_checkpoint and
                file_sha(CHECKPOINT) == CHECKPOINT_FILE_SHA256 and
                checkpoint.get('generation') == CHECKPOINT_GENERATION and
                DATE not in current_accounting, 'CHECKPOINT_ADVANCED_WITHOUT_ACCEPTANCE')
    if DATE in checkpoint.get('dates', {}):
        require(read_json(CHECKPOINT) == checkpoint,
                'JUNE26_CHECKPOINT_CHANGED_DURING_RECOVERY')

    pins_sha, pins = _source_bindings(body['original_parent'], body['original_batch'])
    require(body.get('source_bindings') == {'sha256': pins_sha, 'count': len(pins)},
            'SOURCE_BINDINGS_CHANGED_AFTER_DISPOSITION')
    _verify_protected(body, allow_checkpoint_advance=DATE in context['checkpoint'].get('dates', {}))
    archive_records = body['archive_inventory']['records']
    require(len(archive_records) == ARCHIVE_COUNT and
            digest(archive_records) == body['archive_inventory']['sha256'],
            'RECOVERY_ARCHIVE_RECEIPT_CORRUPT')
    archive_ids = {row['artifact_id'] for row in archive_records}
    original_artifacts = original.get('artifacts', {})
    for artifact_id, before in original_artifacts.items():
        now = _verify_original_artifact_registration(
            artifact_id, before, lease.get('artifacts', {}),
            publication=publication, checkpoint=checkpoint)
        if artifact_id == PARTIAL_READER_ARTIFACT_ID:
            path = Path(now['path'])
            proof = _verify_original_partial_file(path, root)
            require(Path(now['path']) == Path(before['path']) and
                    now.get('date') == DATE and now.get('attempt_id') == ATTEMPT_ID and
                    now.get('file_id') == before.get('file_id') == PARTIAL_READER_FILE_ID and
                    proof['stored_sha256'] == PARTIAL_READER_SHA256 and
                    proof['logical_bytes'] == PARTIAL_READER_PHYSICAL_BYTES and
                    proof['allocated_bytes'] == PARTIAL_READER_NATIVE_ALLOCATED,
                    'ORIGINAL_PARTIAL_READER_CHANGED')
            mutable_fields = ('hash_state', 'stored_sha256', 'raw_sha256', 'raw_bytes',
                              'logical_bytes', 'allocated_bytes', 'storage_class',
                              'phase_role', 'logical_name', 'representation_of', 'mutable',
                              'preservation_reason')
            before_authority = {key: value for key, value in before.items()
                                if key not in mutable_fields}
            now_authority = {key: value for key, value in now.items()
                             if key not in mutable_fields}
            require(now_authority == before_authority, 'ORIGINAL_PARTIAL_READER_BINDING_CHANGED')
            pending = (now.get('hash_state') == 'PENDING_NO_AUTHORITY' and
                       now.get('storage_class') == RC.TEMPORARY_EXECUTION_ARTIFACT and
                       now.get('phase_role') == before.get('phase_role') and
                       now.get('logical_bytes') == before.get('logical_bytes') == PARTIAL_READER_BYTES and
                       now.get('allocated_bytes') == before.get('allocated_bytes') == PARTIAL_READER_ALLOCATED and
                       now.get('stored_sha256') is None and now.get('raw_sha256') is None and
                       now.get('raw_bytes') in (None, 0))
            sealed_temporary = (now.get('hash_state') == 'SEALED_EXACT' and
                       now.get('storage_class') == RC.TEMPORARY_EXECUTION_ARTIFACT and
                       now.get('logical_bytes') == PARTIAL_READER_PHYSICAL_BYTES and
                       now.get('allocated_bytes') == PARTIAL_READER_NATIVE_ALLOCATED and
                       now.get('raw_bytes') == PARTIAL_READER_PHYSICAL_BYTES and
                       now.get('stored_sha256') == PARTIAL_READER_SHA256 and
                       now.get('raw_sha256') == PARTIAL_READER_SHA256 and
                       now.get('phase_role') == before.get('phase_role'))
            quarantined = (now.get('hash_state') == 'SEALED_EXACT' and
                       now.get('storage_class') == RC.REQUIRED_ACCEPTED_EVIDENCE and
                       now.get('logical_bytes') == PARTIAL_READER_PHYSICAL_BYTES and
                       now.get('allocated_bytes') == PARTIAL_READER_NATIVE_ALLOCATED and
                       now.get('raw_bytes') == PARTIAL_READER_PHYSICAL_BYTES and
                       now.get('stored_sha256') == PARTIAL_READER_SHA256 and
                       now.get('raw_sha256') == PARTIAL_READER_SHA256 and
                       now.get('phase_role') == 'EVIDENCE' and
                       now.get('logical_name') ==
                           'reader_recovery_quarantined_partial_construction.jsonl' and
                       now.get('representation_of') ==
                           'untrusted_partial_reader_materialization' and
                       now.get('mutable') is False and
                       now.get('preservation_reason') ==
                           'BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY')
            require(pending or sealed_temporary or quarantined,
                    'ORIGINAL_PARTIAL_READER_AUTHORITY_CHANGED')
            continue
        normalized_before = json.loads(canonical(before))
        normalized_now = json.loads(canonical(now))
        published_path = None
        if artifact_id in archive_ids:
            record = next(row for row in archive_records if row['artifact_id'] == artifact_id)
            stage_path = Path(record['path'])
            accepted_path = accepted / stage_path.relative_to(staging) if stage_path.is_relative_to(staging) else None
            require(Path(now['path']) in (stage_path, accepted_path),
                    'SEALED_ARCHIVE_PATH_CHANGED')
            published_path = accepted_path
            normalized_before.pop('path', None); normalized_now.pop('path', None)
        # Existing publisher semantics may attach keepers, release consumers,
        # freeze worker metadata, or record an exact cleanup. Other fields stay pinned.
        for row in (normalized_before, normalized_now):
            for key in ('path', 'keeper', 'reference_keeper', 'consumers', 'mutable', 'deleted'):
                row.pop(key, None)
        require(normalized_now == normalized_before,
                'ORIGINAL_ARTIFACT_BINDING_CHANGED:' + artifact_id)
        if not now.get('deleted'):
            physical = Path(now['path'])
            if not physical.is_file() and published_path is not None and published_path.is_file():
                physical = published_path
            require(physical.is_file(), 'ORIGINAL_ARTIFACT_FILE_MISSING:' + artifact_id)

    metadata_path = staging / 'acceptance_receipt.json'
    metadata_key = str(metadata_path)
    _verify_metadata_publication_baseline(original, lease, metadata_key)
    metadata_publications = lease.get('metadata_publications', {})
    metadata_intent = metadata_publications.get(metadata_key)
    if metadata_intent:
        require(metadata_intent.get('target') == str(metadata_path) and
                metadata_intent.get('state') in ('INTENT', 'COMPLETE') and
                metadata_intent.get('attempt_id') == ATTEMPT_ID and
                metadata_intent.get('permit_sha256') == lease.get('permit_sha256') and
                metadata_intent.get('policy_sha256') == context['state'].get('policy_sha256') and
                metadata_intent.get('manifest_sha256') == lease['permit'].get('manifest_sha256') and
                metadata_intent.get('old') is None,
                'ACCEPTANCE_METADATA_INTENT_BINDING_CHANGED')
        if metadata_intent['state'] == 'INTENT':
            source = Path(metadata_intent.get('source', ''))
            artifact_id = metadata_intent.get('artifact_id')
            artifact = lease.get('artifacts', {}).get(artifact_id, {})
            require(source.parent == staging and
                    source.name.startswith('acceptance_receipt.json.tmp.') and
                    artifact.get('path') == str(source) and
                    ((source.exists() and not metadata_path.exists()) or
                     (not source.exists() and metadata_path.is_file())),
                    'ACCEPTANCE_METADATA_SOURCE_BINDING_CHANGED')
        else:
            artifact_id = metadata_intent.get('artifact_id')
            artifact = lease.get('artifacts', {}).get(artifact_id, {})
            artifact_path = Path(artifact.get('path', ''))
            allowed_metadata_paths = {metadata_path, accepted / 'acceptance_receipt.json'}
            physical_metadata = next((path for path in allowed_metadata_paths if path.is_file()), None)
            require(metadata_intent.get('source') and artifact_path in allowed_metadata_paths and
                    physical_metadata is not None and
                    artifact.get('stored_sha256') == metadata_intent.get('stored_sha256') and
                    artifact.get('file_id') == metadata_intent.get('file_id') and
                    file_sha(physical_metadata) == metadata_intent.get('stored_sha256'),
                    'ACCEPTANCE_METADATA_COMPLETION_BINDING_CHANGED')
    else:
        require(not metadata_path.exists() and not (accepted / 'acceptance_receipt.json').exists(),
                'ACCEPTANCE_METADATA_EXISTS_WITHOUT_INTENT')

    missing_empty_generation_intents = set()
    generation_parent = root / '.work' / DATE / 'reader_recovery' / ATTEMPT_ID
    for artifact_id, row in lease.get('artifacts', {}).items():
        if artifact_id in original_artifacts:
            continue
        path = Path(row.get('path', '')).absolute()
        require(row.get('date') == DATE and row.get('attempt_id') == ATTEMPT_ID,
                'UNBOUND_RECOVERY_ARTIFACT_IDENTITY')
        generation_root = root / '.work' / DATE / 'reader_recovery' / ATTEMPT_ID
        if path.is_relative_to(generation_root):
            if row.get('preservation_reason') == \
                    'BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY':
                event_path, event_sha = _verify_generation_event(
                    artifact_id, row, body, receipt_sha)
                require(not row.get('deleted') and
                        row.get('storage_class') == RC.REQUIRED_ACCEPTED_EVIDENCE and
                        row.get('phase_role') == 'EVIDENCE' and
                        row.get('hash_state') == 'SEALED_EXACT' and
                        row.get('preservation_event_sha256') == event_sha and
                        path.is_file() and file_sha(path) == row.get('stored_sha256'),
                        'PRESERVED_READER_GENERATION_EVIDENCE_CHANGED')
            elif row.get('cancelled_empty_intent'):
                event_path, event_sha = _verify_generation_event(
                    artifact_id, row, body, receipt_sha)
                require(row.get('deleted') is True and not path.exists() and
                        row.get('hash_state') == 'PENDING_NO_AUTHORITY' and
                        row.get('file_id') is None and row.get('allocated_bytes') == 0 and
                        row.get('cancellation_evidence_sha256') == event_sha and
                        event_path.is_file(), 'EMPTY_READER_INTENT_CANCELLATION_CHANGED')
            elif row.get('deleted'):
                require(DATE in checkpoint.get('dates', {}) and publication and
                        publication.get('state') == 'PUBLISHED' and
                        row.get('storage_class') == RC.TEMPORARY_EXECUTION_ARTIFACT and
                        row.get('hash_state') == 'SEALED_EXACT' and row.get('keeper'),
                        'READER_OUTPUT_RELEASED_BEFORE_ACCEPTANCE')
            else:
                require(row.get('phase_role') == 'DECODED' and
                        row.get('storage_class') == RC.TEMPORARY_EXECUTION_ARTIFACT and
                        row.get('hash_state') in ('PENDING_NO_AUTHORITY', 'SEALED_EXACT'),
                        'READER_OUTPUT_REGISTRY_STATE_INVALID')
                if row.get('hash_state') == 'SEALED_EXACT':
                    require(path.is_file() and file_sha(path) == row.get('stored_sha256') and
                            row.get('raw_sha256') == row.get('stored_sha256') and
                            row.get('keeper') in archive_ids,
                            'READER_OUTPUT_SEAL_OR_KEEPER_CHANGED')
                else:
                    require(row.get('file_id') is None and row.get('allocated_bytes', 0) == 0 and
                            (not path.exists() or path.is_file()),
                            'PENDING_READER_OUTPUT_HAS_UNBOUND_BYTES')
                    if not path.exists() and path.is_relative_to(generation_parent):
                        generation_dir = next((parent for parent in path.parents
                            if parent.parent == generation_parent), None)
                        require(generation_dir is not None and
                                path.parent == generation_dir / '.work' / DATE / 'reader' and
                                row.get('logical_name') == path.name and
                                path.name in lifecycle_api.FULL_CHAIN,
                                'UNBOUND_EMPTY_READER_GENERATION_INTENT')
                        _generation_number(generation_dir)
                        require(str(path) not in missing_empty_generation_intents,
                                'DUPLICATE_EMPTY_READER_GENERATION_INTENT')
                        missing_empty_generation_intents.add(str(path))
        elif path == metadata_path or (metadata_intent and
                path == Path(metadata_intent.get('source', ''))):
            require(metadata_intent is not None and
                    row.get('phase_role') == 'EVIDENCE' and
                    row.get('storage_class') == RC.REQUIRED_ACCEPTED_EVIDENCE and
                    row.get('hash_state') == 'SEALED_EXACT' and
                    row.get('stored_sha256') == metadata_intent.get('stored_sha256') and
                    row.get('file_id') == metadata_intent.get('file_id') and
                    artifact_id == metadata_intent.get('artifact_id'),
                    'ACCEPTANCE_METADATA_ARTIFACT_CHANGED')
        elif path == accepted / 'acceptance_receipt.json':
            require(DATE in checkpoint.get('dates', {}) and metadata_intent and
                    metadata_intent.get('state') == 'COMPLETE' and
                    metadata_intent.get('artifact_id') == artifact_id and
                    row.get('hash_state') == 'SEALED_EXACT' and path.is_file(),
                    'PUBLISHED_ACCEPTANCE_RECEIPT_ARTIFACT_CHANGED')
        else:
            require(False, 'UNBOUND_RECOVERY_ARTIFACT_PATH')
    date_root = root / '.work' / DATE
    date_files = {str(path.absolute()) for path in date_root.rglob('*') if path.is_file()}
    date_registered = set()
    accepted_registered = set()
    for row in lease.get('artifacts', {}).values():
        if row.get('deleted'):
            continue
        registered_path = Path(row['path'])
        if registered_path.is_relative_to(date_root):
            if (not staging.exists() and accepted.exists() and
                    registered_path.is_relative_to(staging)):
                accepted_registered.add(str(accepted / registered_path.relative_to(staging)))
            else:
                date_registered.add(str(registered_path))
        elif registered_path.is_relative_to(accepted):
            accepted_registered.add(str(registered_path))
    if (metadata_intent and metadata_intent['state'] == 'INTENT' and
            not Path(metadata_intent['source']).exists() and metadata_path.exists()):
        date_registered.discard(metadata_intent['source'])
        date_registered.add(str(metadata_path))
    require(date_files == date_registered - missing_empty_generation_intents,
            'UNREGISTERED_OR_MISSING_DATE_SCRATCH')
    accepted_files = ({str(path.absolute()) for path in accepted.rglob('*') if path.is_file()}
                      if accepted.exists() else set())
    require(accepted_files == accepted_registered,
            'UNREGISTERED_OR_MISSING_ACCEPTED_FILES')
    return True


def _quarantine_original_partial(governance, body):
    lease = governance.snapshot()['leases'][LEASE_ID]
    original = body['original_lease']['artifacts'][PARTIAL_READER_ARTIFACT_ID]
    current = lease['artifacts'].get(PARTIAL_READER_ARTIFACT_ID)
    require(current is not None and current['path'] == original['path'] and
            current['file_id'] == PARTIAL_READER_FILE_ID and
            current['date'] == DATE and current['attempt_id'] == ATTEMPT_ID,
            'PARTIAL_READER_REGISTRY_CHANGED')
    path = Path(current['path']); root = Path(lease['owned_root'])
    proof = _verify_original_partial_file(path, root)
    require(proof['stored_sha256'] == body['partial_reader_evidence']['stored_sha256'] and
            proof['logical_bytes'] == PARTIAL_READER_PHYSICAL_BYTES and
            proof['allocated_bytes'] == PARTIAL_READER_NATIVE_ALLOCATED,
            'PARTIAL_READER_BYTES_CHANGED')
    current_required = sum(row['allocated_bytes'] for row in lease['artifacts'].values()
        if not row['deleted'] and row['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE)
    if current['storage_class'] != RC.REQUIRED_ACCEPTED_EVIDENCE:
        require(current_required + current['allocated_bytes'] <= lease['permit']['retained_cap'],
                'PARTIAL_READER_RETENTION_CAP_DENIED')
    governance._capacity(governance.snapshot())
    if current['hash_state'] == 'PENDING_NO_AUTHORITY':
        governance.seal_artifact(LEASE_ID, PARTIAL_READER_ARTIFACT_ID)
        current = governance.artifact(LEASE_ID, PARTIAL_READER_ARTIFACT_ID)
    require(current['hash_state'] == 'SEALED_EXACT' and
            current['stored_sha256'] == proof['stored_sha256'] and
            current['raw_sha256'] == proof['stored_sha256'] and
            current['file_id'] == PARTIAL_READER_FILE_ID,
            'PARTIAL_READER_BYTE_SEAL_CONFLICT')
    with governance.transaction() as state:
        lease = state['leases'][LEASE_ID]
        row = lease['artifacts'][PARTIAL_READER_ARTIFACT_ID]
        require(row['stored_sha256'] == proof['stored_sha256'] and
                row['file_id'] == PARTIAL_READER_FILE_ID and
                row['hash_state'] == 'SEALED_EXACT', 'PARTIAL_READER_CHANGED_DURING_QUARANTINE')
        if row['storage_class'] == RC.TEMPORARY_EXECUTION_ARTIFACT:
            row['storage_class'] = RC.REQUIRED_ACCEPTED_EVIDENCE
            row['phase_role'] = 'EVIDENCE'
            row['logical_name'] = 'reader_recovery_quarantined_partial_construction.jsonl'
            row['representation_of'] = 'untrusted_partial_reader_materialization'
            row['mutable'] = False
            row['preservation_reason'] = 'BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY'
        require(row['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE and
                row['phase_role'] == 'EVIDENCE' and
                row.get('preservation_reason') ==
                'BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY',
                'PARTIAL_READER_QUARANTINE_STATE_CONFLICT')
        governance._capacity(state)
    return {'artifact_id': PARTIAL_READER_ARTIFACT_ID, 'path': str(path),
            'file_id': proof['file_id'], 'stored_sha256': proof['stored_sha256'],
            'logical_bytes': proof['logical_bytes'], 'allocated_bytes': proof['allocated_bytes'],
            'storage_class': RC.REQUIRED_ACCEPTED_EVIDENCE,
            'phase_role': 'EVIDENCE', 'reader_semantic_authority': False,
            'used_as_reader_output': False}


def _generation_event_path(generation):
    return GENERATION_DIR / f'{ATTEMPT_ID}_generation_{generation:04}.json'


WINDOWS_LEGACY_MAX_PATH_CHARS = 259


def _generation_number(generation_dir):
    name = Path(generation_dir).name
    if name.startswith('generation_'):
        suffix = name[len('generation_'):]
    elif len(name) == 5 and name.startswith('g'):
        suffix = name[1:]
    else:
        require(False, 'READER_GENERATION_EVIDENCE_PATH_INVALID')
    require(len(suffix) == 4 and suffix.isascii() and suffix.isdigit(),
            'READER_GENERATION_EVIDENCE_PATH_INVALID')
    return int(suffix)


def _generation_directories(parent):
    if not parent.exists():
        return []
    generations = []
    for path in sorted(parent.iterdir()):
        require(path.is_dir(), 'UNKNOWN_READER_RECOVERY_ENTRY_PRESERVED')
        _generation_number(path)
        generations.append(path)
    return sorted(generations, key=_generation_number)


def _quarantine_abandoned_generations(governance, body, artifacts, *, inject=lambda _: None):
    """Seal exact bytes from interrupted reader work as evidence; never overwrite it."""
    root = Path(governance.snapshot()['leases'][LEASE_ID]['owned_root'])
    parent = root / '.work' / DATE / 'reader_recovery' / ATTEMPT_ID
    if not parent.exists():
        return
    registered = governance.snapshot()['leases'][LEASE_ID]['artifacts']
    for generation_dir in _generation_directories(parent):
        rows = [(aid, row) for aid, row in registered.items() if
                Path(row['path']).is_relative_to(generation_dir) and not row['deleted']]
        output_dir = generation_dir / '.work' / DATE / 'reader'
        actual_files = {str(p.absolute()) for p in output_dir.iterdir() if p.is_file()} if output_dir.exists() else set()
        registered_files = {row['path'] for _, row in rows if Path(row['path']).exists()}
        require(actual_files == registered_files, 'UNREGISTERED_READER_RECOVERY_FILE')
        if not rows:
            continue
        expected_by_name = {Path(name).name: record for name, record in artifacts.items()
                            if not name.startswith(('replay2/', 'worker/'))}
        complete_and_bound = (
            {Path(row['path']).name for _, row in rows} == set(expected_by_name) and
            all(Path(row['path']).is_file() and row['hash_state'] == 'SEALED_EXACT' and
                row['raw_sha256'] == expected_by_name[Path(row['path']).name]['raw_sha256'] and
                row['logical_bytes'] == expected_by_name[Path(row['path']).name]['raw_bytes'] and
                file_sha(row['path']) == expected_by_name[Path(row['path']).name]['raw_sha256'] and
                row.get('keeper') in registered and
                registered[row['keeper']]['hash_state'] == 'SEALED_EXACT' and
                registered[row['keeper']]['raw_sha256'] ==
                    expected_by_name[Path(row['path']).name]['raw_sha256'] and
                registered[row['keeper']]['stored_sha256'] ==
                    expected_by_name[Path(row['path']).name]['stored_sha256'] and
                Path(registered[row['keeper']]['path']).is_file() and
                file_sha(registered[row['keeper']]['path']) ==
                    expected_by_name[Path(row['path']).name]['stored_sha256']
                for _, row in rows))
        if complete_and_bound:
            continue
        row_evidence = []
        for aid, row in rows:
            path = Path(row['path'])
            if path.exists():
                proof = _native_file_proof(path, root, expected_file_id=row.get('file_id'))
                if row['hash_state'] == 'SEALED_EXACT':
                    require(proof['stored_sha256'] == row['stored_sha256'] and
                            proof['logical_bytes'] == row['logical_bytes'],
                            'ALTERED_SEALED_READER_EVIDENCE')
                row_evidence.append({'artifact_id': aid, 'path': str(path), **proof,
                                     'prior_hash_state': row['hash_state']})
            else:
                require(row['hash_state'] == 'PENDING_NO_AUTHORITY' and
                        row.get('file_id') is None and row.get('allocated_bytes', 0) == 0,
                        'MISSING_READER_RECOVERY_FILE_HAS_ALLOCATION')
                row_evidence.append({'artifact_id': aid, 'path': row['path'],
                                     'file_exists': False, 'prior_hash_state': row['hash_state']})
        generation = int(generation_dir.name.removeprefix('generation_'))
        path = _generation_event_path(generation)
        _capacity_check(governance, governance.snapshot())
        if path.exists():
            envelope = read_json(path)
            require(isinstance(envelope, dict) and set(envelope) == {'disposition', 'sha256'} and
                    envelope['sha256'] == digest(envelope['disposition']),
                    'READER_GENERATION_EVIDENCE_CORRUPT')
            event = envelope['disposition']
            require(event.get('format') == 'SUSTAIN103_JUNE26_READER_GENERATION_EVIDENCE_V100' and
                    event.get('disposition_sha256') == digest(body) and
                    event.get('attempt_id') == ATTEMPT_ID and
                    event.get('generation') == generation and
                    event.get('semantic_authority') is False,
                    'READER_GENERATION_EVIDENCE_BINDING_CHANGED')
            event_sha = envelope['sha256']
        else:
            event = {'format': 'SUSTAIN103_JUNE26_READER_GENERATION_EVIDENCE_V100',
                     'disposition_sha256': digest(body), 'attempt_id': ATTEMPT_ID,
                     'generation': generation, 'files': row_evidence,
                     'semantic_authority': False,
                     'meaning': 'Preserved interrupted reader materialization evidence only.'}
            event_sha = _write_immutable(path, event, inject=inject)
        inject('after_generation_evidence')
        for aid, prior in rows:
            current = governance.artifact(LEASE_ID, aid)
            target = Path(current['path'])
            if (current['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE and
                    current.get('preservation_event_sha256') == event_sha):
                require(target.is_file() and current['hash_state'] == 'SEALED_EXACT' and
                        file_sha(target) == current['stored_sha256'],
                        'PRESERVED_READER_GENERATION_EVIDENCE_CHANGED')
                continue
            if target.exists() and current['hash_state'] == 'PENDING_NO_AUTHORITY':
                governance.seal_artifact(LEASE_ID, aid)
                current = governance.artifact(LEASE_ID, aid)
            if not target.exists():
                with governance.transaction() as state:
                    row = state['leases'][LEASE_ID]['artifacts'][aid]
                    require(not Path(row['path']).exists() and row['hash_state'] == 'PENDING_NO_AUTHORITY' and
                            row.get('file_id') is None and row.get('allocated_bytes', 0) == 0,
                            'EMPTY_READER_INTENT_CHANGED')
                    row['deleted'] = True
                    row['cancelled_empty_intent'] = True
                    row['cancellation_evidence_sha256'] = event_sha
                continue
            current = governance.artifact(LEASE_ID, aid)
            with governance.transaction() as state:
                row = state['leases'][LEASE_ID]['artifacts'][aid]
                require(row['hash_state'] == 'SEALED_EXACT' and
                        row['file_id'] == current['file_id'] and
                        row['stored_sha256'] == current['stored_sha256'],
                        'READER_EVIDENCE_CHANGED_DURING_QUARANTINE')
                row['storage_class'] = RC.REQUIRED_ACCEPTED_EVIDENCE
                row['phase_role'] = 'EVIDENCE'
                row['logical_name'] = f'abandoned_reader_generation_{generation}_{target.name}'
                row['representation_of'] = 'untrusted_partial_reader_materialization'
                row['mutable'] = False
                row['preservation_reason'] = 'BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY'
                row['preservation_event_sha256'] = event_sha
                governance._capacity(state)


def _reader_generation(governance, artifacts, root):
    date_root = root / '.work' / DATE / 'reader_recovery' / ATTEMPT_ID
    expected = {logical: rec for logical, rec in artifacts.items()
                if not logical.startswith(('replay2/', 'worker/'))}
    require(expected and 'construction.jsonl' in expected and
            'pareto_dispositions.jsonl' in expected, 'READER_ARCHIVE_SET_INCOMPLETE')
    generations = _generation_directories(date_root)
    for generation_dir in generations:
        generation_rows = [row for row in governance.snapshot()['leases'][LEASE_ID]['artifacts'].values()
                           if Path(row['path']).is_relative_to(generation_dir) and not row['deleted']]
        if any(row.get('preservation_reason') ==
               'BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY' for row in generation_rows):
            continue
        matches = []
        for logical, rec in expected.items():
            destination = generation_dir / '.work' / DATE / 'reader' / Path(logical).name
            aid = next((aid for aid, row in governance.snapshot()['leases'][LEASE_ID]['artifacts'].items()
                        if row['path'] == str(destination.absolute()) and not row['deleted']), None)
            if aid is None or not destination.is_file():
                matches = []
                break
            row = governance.artifact(LEASE_ID, aid)
            require(row['hash_state'] == 'SEALED_EXACT' and
                    row['raw_sha256'] == rec['raw_sha256'] and
                    row['logical_bytes'] == rec['raw_bytes'] and
                    file_sha(destination) == rec['raw_sha256'],
                    'ALTERED_READER_RECOVERY_OUTPUT')
            with NativeFile(destination, root, pin=True) as handle:
                require(handle.info['file_id'] == row['file_id'] and
                        handle.info['link_count'] == 1, 'READER_RECOVERY_NATIVE_IDENTITY_CHANGED')
            keeper = governance.artifact(LEASE_ID, row['keeper']) if row.get('keeper') else None
            require(keeper and keeper['hash_state'] == 'SEALED_EXACT' and
                    keeper['raw_sha256'] == rec['raw_sha256'] and
                    keeper['stored_sha256'] == rec['stored_sha256'] and
                    file_sha(keeper['path']) == rec['stored_sha256'],
                    'READER_RECOVERY_KEEPER_MISSING_OR_CHANGED')
            matches.append((destination, aid))
        if len(matches) == len(expected):
            output_dir = generation_dir / '.work' / DATE / 'reader'
            require({p.name for p in output_dir.iterdir() if p.is_file()} ==
                    {Path(k).name for k in expected}, 'EXTRA_READER_RECOVERY_OUTPUT')
            return generation_dir, True
    next_generation = max([_generation_number(p) for p in generations] + [0]) + 1
    generation_dir = date_root / f'g{next_generation:04}'
    destinations = [generation_dir / '.work' / DATE / 'reader' / Path(name).name
                    for name in expected]
    require(all(len(str(path.absolute())) <= WINDOWS_LEGACY_MAX_PATH_CHARS
                for path in destinations),
            'READER_GENERATION_PATH_EXCEEDS_WINDOWS_LEGACY_LIMIT')
    return generation_dir, False


class _ReaderLife:
    def __init__(self, life, root, artifacts):
        self._life, self.root, self._artifacts = life, root, artifacts

    def __getattr__(self, name):
        return getattr(self._life, name)

    def decode_verified_record(self, staging, logical, record, destination):
        destination = Path(destination).absolute()
        root = Path(self._life.root).resolve()
        require(destination.is_relative_to(root) and destination.name == Path(logical).name,
                'RECOVERY_READER_DESTINATION_OUTSIDE_RUN')
        aid = None
        try:
            aid = self._life.g.find_artifact(self._life.lease, destination)
        except StorageBlocked:
            require(not destination.exists(), 'UNREGISTERED_READER_DESTINATION_PRESERVED')
        if aid:
            row = self._life.g.artifact(self._life.lease, aid)
            require(row['hash_state'] == 'SEALED_EXACT' and
                    row['raw_sha256'] == record['raw_sha256'] and
                    row['logical_bytes'] == record['raw_bytes'] and
                    file_sha(destination) == record['raw_sha256'],
                    'ALTERED_READER_RECOVERY_OUTPUT')
            require(row.get('keeper') is not None, 'READER_RECOVERY_KEEPER_MISSING')
            return destination, aid
        return self._life.decode_verified_record(staging, logical, record, destination)


def _capacity_for_reader(governance, artifacts, generation_dir, *, reusable=False):
    state = governance.snapshot()
    lease = state['leases'][LEASE_ID]
    unit = governance.allocation_unit
    rows = [rec for logical, rec in artifacts.items()
            if not logical.startswith(('replay2/', 'worker/'))]
    required = 0 if reusable else sum(((rec['raw_bytes'] + unit - 1) // unit) * unit for rec in rows)
    decoded_used = sum(row['allocated_bytes'] + row.get('pending_allocation', 0)
        for row in lease['artifacts'].values() if not row['deleted'] and row['date'] == DATE and
        row['phase_role'] == 'DECODED')
    phase_cap = lease['permit']['phase_caps']['DECODED']
    require(decoded_used + required <= phase_cap, 'DECODED_PHASE_CAPACITY_DENIED')
    current_date = lease['allocated_bytes'] - lease['dates'][DATE]['start_allocated']
    output_dir = Path(generation_dir) / '.work' / DATE / 'reader'
    missing_directories = 0
    for candidate in (output_dir, *output_dir.parents):
        if candidate.exists():
            break
        require(candidate.is_relative_to(Path(lease['owned_root'])),
                'READER_DIRECTORY_OUTSIDE_OWNED_ROOT')
        missing_directories += 1
    directory_extra = unit * missing_directories
    require(current_date + required + directory_extra <= lease['permit']['date_caps'][DATE],
            'DATE_CAPACITY_DENIED')
    require(lease['allocated_bytes'] + required + directory_extra <= lease['peak_cap'],
            'LEASE_PEAK_CAPACITY_DENIED')
    retained = sum(row['allocated_bytes'] for row in lease['artifacts'].values()
        if not row['deleted'] and row['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE)
    partial = lease['artifacts'][PARTIAL_READER_ARTIFACT_ID]
    future_retained = retained + (0 if partial['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE
                                  else partial['allocated_bytes'])
    require(future_retained <= lease['permit']['retained_cap'], 'RETAINED_CAPACITY_DENIED')
    governance._capacity(state, extra=directory_extra)
    return {'decoded_required_bytes': required, 'decoded_used_bytes': decoded_used,
            'date_required_bytes': current_date + required + directory_extra,
            'date_cap_bytes': lease['permit']['date_caps'][DATE],
            'retained_bytes_after_quarantine': future_retained,
            'retained_cap_bytes': lease['permit']['retained_cap'],
            'directory_metadata_bytes': directory_extra}


def _make_reader_validator(life, artifacts, selection, capture, generation_dir, reusable):
    proxy = _ReaderLife(life, generation_dir, artifacts)
    environment = dict(readers.reader_validation.__globals__)
    environment['write'] = lambda path, value: capture.update(value)
    validator = type(readers.reader_validation)(
        readers.reader_validation.__code__, environment,
        readers.reader_validation.__name__, readers.reader_validation.__defaults__)
    def run(staging, records, frozen_selection, ignored_life):
        require(records == artifacts and frozen_selection == selection,
                'READER_VALIDATOR_BINDING_CHANGED')
        capture['reader_generation'] = str(generation_dir)
        capture['reader_generation_reused'] = reusable
        return validator(staging, records, frozen_selection, proxy)
    return run


def _reuse_archive_method(life, archive_records):
    original_archive = life.archive
    expected_by_path = {str(Path(record['path']).absolute()): record
                        for record in archive_records}
    def existing_archive(source, target, cap):
        source, target = Path(source).absolute(), Path(target).absolute()
        record = expected_by_path.get(str(target))
        require(record is not None, 'UNBOUND_EXISTING_ARCHIVE_TARGET')
        aid = life.g.find_artifact(life.lease, target)
        row = life.g.artifact(life.lease, aid)
        require(row['hash_state'] == 'SEALED_EXACT' and
                row['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE and
                row['codec'] == 'zstd' and not row['deleted'] and
                row['date'] == DATE and row['attempt_id'] == ATTEMPT_ID and
                target.exists() and row['file_id'] == record['file_id'] and
                row['stored_sha256'] == record['stored_sha256'] and
                row['raw_sha256'] == record['raw_sha256'] and
                row['raw_bytes'] == record['raw_bytes'] and
                row['logical_bytes'] == record['logical_bytes'],
                'EXISTING_SEALED_ARCHIVE_NOT_REUSABLE')
        with NativeFile(target, life.root, pin=True) as handle:
            require(handle.info['file_id'] == row['file_id'] and handle.info['link_count'] == 1 and
                    handle.hash() == row['stored_sha256'], 'EXISTING_ARCHIVE_NATIVE_IDENTITY_CHANGED')
        require(source.is_file() and file_sha(source) == row['raw_sha256'] and
                source.stat().st_size == row.get('raw_bytes'),
                'ORIGINAL_WORKER_OR_STAGE_OUTPUT_CHANGED')
        acceptance_record = {'raw_sha256': row['raw_sha256'], 'raw_bytes': row['raw_bytes'],
                  'stored_sha256': row['stored_sha256'], 'stored_bytes': row['logical_bytes'],
                  'codec': 'zstd', 'stored_to_raw_ratio': row['logical_bytes'] / max(1, row['raw_bytes']),
                  'physical_archive': target.name}
        return acceptance_record, aid
    life.archive = existing_archive
    return original_archive


def _append_recovery_to_acceptance(life, body, disposition_sha, quarantine, reader_capture):
    original_atomic = life.atomic_json
    original_validate = life.validate_receipt
    def atomic(path, value, *, inject=lambda _: None):
        path = Path(path).absolute()
        if path.name == 'acceptance_receipt.json':
            require(path.parent.name == 'publish_' + ATTEMPT_ID,
                    'ACCEPTANCE_RECEIPT_TARGET_CHANGED')
            value = dict(value)
            reader_evidence = {key: item for key, item in reader_capture.items()
                               if key != 'reader_generation_reused'}
            value['sustain103_reader_recovery'] = {
                'adapter_sha256': file_sha(Path(__file__)),
                'disposition_receipt_sha256': disposition_sha,
                'reader_generation': reader_capture.get('reader_generation'),
                'reader_evidence': reader_evidence,
                'quarantined_partial_reader': quarantine,
                'partial_reader_semantic_authority': False,
                'worker_launched': False, 'reconstruction_executed': False}
        return original_atomic(path, value, inject=inject)
    def validate(bundle, date):
        receipt = original_validate(bundle, date)
        ext = receipt.get('sustain103_reader_recovery', {})
        require(ext.get('adapter_sha256') == file_sha(Path(__file__)) and
                ext.get('disposition_receipt_sha256') == disposition_sha and
                ext.get('partial_reader_semantic_authority') is False and
                ext.get('quarantined_partial_reader') == quarantine and
                ext.get('worker_launched') is False and
                ext.get('reconstruction_executed') is False,
                'ACCEPTANCE_RECOVERY_EXTENSION_INVALID')
        return receipt
    life.atomic_json = atomic
    life.validate_receipt = validate
    return original_atomic, original_validate


def _complete_after_existing_intent(life, *, inject=lambda _: None):
    lease = life.g.snapshot()['leases'][LEASE_ID]
    date_state = lease['dates'][DATE]['state']
    staging = Path(life.root) / '.work' / DATE / ('publish_' + ATTEMPT_ID)
    accepted = Path(life.root) / 'accepted' / DATE / ATTEMPT_ID
    publication = lease.get('publication')
    if publication:
        require(publication.get('date') == DATE and
                Path(publication.get('accepted', '')).resolve() == accepted.resolve(),
                'PUBLICATION_INTENT_OUTSIDE_RECOVERY_SCOPE')
        if staging.exists() and not accepted.exists():
            life.publish(staging, accepted, DATE, inject=inject)
        elif accepted.exists() and not staging.exists():
            if publication.get('state') != 'PUBLISHED' or DATE not in lease.get('accounting', {}):
                life.resume_publication(DATE, inject=inject)
            else:
                life.validate_receipt(accepted, DATE)
        else:
            require(False, 'PUBLICATION_PROMOTION_FILESYSTEM_CONFLICT')
    else:
        require(not accepted.exists() and staging.is_dir(),
                'PUBLICATION_STATE_WITHOUT_MATCHING_STAGING')
        receipt_path = staging / 'acceptance_receipt.json'
        require(receipt_path.is_file(), 'ACCEPTANCE_RECEIPT_NOT_YET_CREATED')
        life.validate_receipt(staging, DATE)
        life.publish(staging, accepted, DATE, inject=inject)
    lease = life.g.snapshot()['leases'][LEASE_ID]
    if lease['dates'][DATE]['state'] != 'COMPLETE_ACCEPTED':
        require(lease['publication'] and lease['publication']['state'] == 'PUBLISHED' and
                DATE in lease.get('accounting', {}), 'PUBLISHED_ACCOUNTING_REQUIRED')
        checkpoint = read_json(life.ledger)
        receipt_sha = file_sha(Path(lease['publication']['accepted']) / 'acceptance_receipt.json')
        scratch = [aid for aid, row in lease['artifacts'].items() if row['date'] == DATE and
                   not row['deleted'] and row['storage_class'] == RC.TEMPORARY_EXECUTION_ARTIFACT]
        for aid in scratch:
            row = life.g.artifact(LEASE_ID, aid)
            edge = row.get('consumers', {}).get('archive_and_reader_validation')
            if edge and edge.get('state') == 'ACTIVE':
                life.g.record_dependency_release(LEASE_ID, aid, 'archive_and_reader_validation',
                    owner=lease['run_id'], evidence_sha256=receipt_sha,
                    consumed_raw_sha256=row['raw_sha256'])
        life.cleanup(scratch, inject=inject)
        lease = life.g.snapshot()['leases'][LEASE_ID]
        if lease['active_date'] == DATE:
            life.g.finish_date(LEASE_ID, DATE)
    else:
        require(lease['active_date'] is None and lease['publication'] and
                lease['publication']['state'] == 'PUBLISHED' and
                DATE in lease.get('accounting', {}), 'ACCEPTED_DATE_STATE_CONFLICT')
        life.validate_receipt(accepted, DATE)
    return read_json(life.ledger)


def _save_completed_child(governance, *, receipt_sha, checkpoint):
    child = _read_manifest(BATCH_MANIFEST)
    require(child['phase'] == 'RUNNING' and child.get('lease') == LEASE_ID and
            child.get('plan_sha256') == BATCH_PLAN_SHA,
            'BATCH_MANIFEST_NOT_RECOVERY_READY')
    lease = governance.snapshot()['leases'][LEASE_ID]
    require(lease['dates'][DATE]['state'] == 'COMPLETE_ACCEPTED' and
            checkpoint.get('dates', {}).get(DATE, {}).get('receipt_sha256') == receipt_sha,
            'BATCH_ACCEPTANCE_UPDATE_CONFLICT')
    controller = recovery_batch.BatchController(governance, child, BATCH_MANIFEST)
    result = controller.verify_complete(LEASE_ID, DATE)
    if DATE in child.get('completed', {}):
        previous = child['completed'][DATE]
        require(previous.get('receipt_sha256') == receipt_sha and
                previous.get('reader_recovery_receipt_sha256') ==
                read_json(DISPOSITION_PATH)['sha256'] and child.get('active_date') is None,
                'BATCH_ACCEPTANCE_RECONCILIATION_CONFLICT')
        return result
    child['completed'][DATE] = {**result, 'reader_recovery_receipt_sha256':
                               read_json(DISPOSITION_PATH)['sha256'],
                               'historical_reconstruction_executed': False}
    child['active_date'] = None
    child['recovery_executed'] = True
    child['latest_capacity'] = recovery_batch.capacity_evidence(governance, admitting=False)
    recovery_batch.save_manifest(BATCH_MANIFEST, child, free_provider=governance._free)
    require(_read_manifest(BATCH_MANIFEST) == child, 'BATCH_ACCEPTANCE_MANIFEST_WRITE_FAILED')
    return result


def recover_publication(governance, *, disposition_sha256, permit_renewal=None,
                        inject=lambda _: None, owner_identity=process_identity):
    require(DISPOSITION_PATH.is_file(), 'GOVERNED_DISPOSITION_REQUIRED')
    envelope = read_json(DISPOSITION_PATH)
    body = _verify_receipt(envelope, expected_sha=disposition_sha256)
    already_published = False
    renewal_body = None
    with governance.transaction() as state:
        _capacity_check(governance, state)
        context = _context(state=state)
        if context['lease']['dates'][DATE]['state'] == 'COMPLETE_ACCEPTED':
            _verify_post_publication(context, body, disposition_sha256)
            checkpoint = context['checkpoint']
            receipt_sha = checkpoint['dates'][DATE]['receipt_sha256']
            already_published = True
        else:
            if permit_renewal is not None:
                from tools.workflow.historical_replay import \
                    sustain103_batch0056_publication_permit_renewal_v100 as renewal_api
                renewal_envelope, renewal_sha256 = permit_renewal
                renewal_api.verify_live_renewal(
                    renewal_envelope, context=context, disposition=body,
                    disposition_sha256=disposition_sha256,
                    expected_sha=renewal_sha256)
                renewal_body = renewal_envelope['renewal']
            else:
                require(context['lease']['permit']['expires_epoch'] > time.time(),
                        'BOUNDED_BATCH_PERMIT_EXPIRED')
            _verify_recovery_progress(context, body, receipt_sha=disposition_sha256,
                                      permit_renewal=permit_renewal)
            pins_sha, pins = _source_bindings(context['parent'], context['batch'], verify_files=True)
            require(body['source_bindings'] == {'sha256': pins_sha, 'count': len(pins)},
                    'SOURCE_BINDINGS_CHANGED_AFTER_DISPOSITION')
            _verify_archive_payloads(body['archive_inventory']['records'],
                                     context['lease']['owned_root'])
            _owner_reconcile(governance)
            _capacity_check(governance, governance.snapshot())

    if already_published:
        result = _save_completed_child(governance, receipt_sha=receipt_sha,
                                       checkpoint=context['checkpoint'])
        return {'is_ready': True, 'decision': 'SUSTAIN103_JUNE26_ALREADY_PUBLISHED',
                'blocker_count': 0, 'receipt_sha256': receipt_sha,
                'checkpoint_generation': context['checkpoint']['generation'],
                'accepted_date_verified': result, 'worker_launched': False,
                'historical_reconstruction_executed': False}

    if renewal_body is not None:
        from tools.workflow.historical_replay import \
            sustain103_batch0056_publication_permit_renewal_v100 as renewal_api
        with renewal_api.publication_expiry_guards(renewal_body):
            return _publish_existing_outputs(governance, context, body,
                disposition_sha256, inject=inject)
    return _publish_existing_outputs(governance, context, body,
        disposition_sha256, inject=inject)


def _publish_existing_outputs(governance, context, body, disposition_sha256, *, inject):

    _verify_protected(body, allow_checkpoint_advance=DATE in context['checkpoint'].get('dates', {}))
    quarantined = _quarantine_original_partial(governance, body)
    life = recovery_batch.BatchController(governance, _read_manifest(BATCH_MANIFEST),
                                     BATCH_MANIFEST).life(LEASE_ID, DATE)
    result_record = read_json(Path(body['worker_result']['path']))
    require(file_sha(body['worker_result']['path']) == WORKER_RESULT_SHA256 and
            result_record['decision_date'] == DATE and
            result_record.get('second_replay_executed') is False,
            'WORKER_RESULT_CHANGED_BEFORE_PUBLICATION')
    stage = Path(life.root) / '.work' / DATE / ('publish_' + ATTEMPT_ID)
    accepted = Path(life.root) / 'accepted' / DATE / ATTEMPT_ID
    current_lease = governance.snapshot()['leases'][LEASE_ID]
    capture = {}
    archive_records = body['archive_inventory']['records']
    artifacts = _acceptance_artifacts_from_stage(stage, current_lease, archive_records)
    _reuse_archive_method(life, archive_records)
    original_atomic, _ = _append_recovery_to_acceptance(
        life, body, disposition_sha256, quarantined, capture)
    receipt_path = stage / 'acceptance_receipt.json'
    publication = current_lease.get('publication')
    if receipt_path.exists() or publication:
        if receipt_path.exists():
            intent = current_lease.get('metadata_publications', {}).get(str(receipt_path))
            require(intent is not None, 'ACCEPTANCE_METADATA_INTENT_MISSING')
            if intent.get('state') == 'INTENT':
                original_atomic(receipt_path, read_json(receipt_path), inject=inject)
            else:
                require(intent.get('state') == 'COMPLETE',
                        'ACCEPTANCE_METADATA_STATE_INVALID')
        life.validate_receipt(accepted if accepted.exists() else stage, DATE)
        checkpoint = _complete_after_existing_intent(life, inject=inject)
    else:
        _quarantine_abandoned_generations(governance, body, artifacts, inject=inject)
        generation_dir, reusable = _reader_generation(governance, artifacts, Path(life.root))
        _capacity_for_reader(governance, artifacts, generation_dir, reusable=reusable)
        selection = recovery_batch.base.GovernedRecoveryLifecycle.frozen_selection(
            DATE, current_lease['permit'])
        validator = _make_reader_validator(life, artifacts, selection, capture,
                                           generation_dir, reusable)
        life.accept_production_date(result_record['result'], Path(body['worker_result']['path']).parent,
                                    reader_validator=validator, inject=inject)
        checkpoint = read_json(life.ledger)
    acceptance = checkpoint['dates'][DATE]
    receipt_sha = acceptance['receipt_sha256']
    require(acceptance['state'] == 'COMPLETE_ACCEPTED' and
            governance.snapshot()['leases'][LEASE_ID]['dates'][DATE]['state'] == 'COMPLETE_ACCEPTED',
            'JUNE26_ACCEPTANCE_NOT_DURABLE')
    result = _save_completed_child(governance, receipt_sha=receipt_sha, checkpoint=checkpoint)
    return {'is_ready': True, 'decision': 'SUSTAIN103_JUNE26_PUBLISHED_FROM_SEALED_OUTPUTS',
            'blocker_count': 0, 'acceptance_receipt_sha256': receipt_sha,
            'checkpoint_generation': checkpoint['generation'], 'date': DATE,
            'reader_recovery_receipt_sha256': disposition_sha256,
            'worker_launched': False, 'historical_reconstruction_executed': False,
            'accepted_date_verified': result}


def _acceptance_artifacts_from_stage(stage, lease, archive_records):
    expected_by_id = {record['artifact_id']: record for record in archive_records}
    result = {}
    for artifact_id, record in expected_by_id.items():
        artifact = lease['artifacts'].get(artifact_id)
        require(artifact is not None and not artifact['deleted'],
                'SEALED_ARCHIVE_REGISTRATION_MISSING')
        path = Path(artifact['path']).absolute()
        require(path.parent == Path(stage).absolute() and path == Path(record['path']).absolute() and
                artifact.get('file_id') == record.get('file_id') and
                artifact.get('hash_state') == 'SEALED_EXACT' and
                artifact.get('stored_sha256') == record.get('stored_sha256') and
                artifact.get('raw_sha256') == record.get('raw_sha256') and
                artifact.get('raw_bytes') == record.get('raw_bytes') and
                artifact.get('logical_bytes') == record.get('logical_bytes') and
                artifact.get('storage_class') == RC.REQUIRED_ACCEPTED_EVIDENCE,
                'SEALED_ARCHIVE_REGISTRATION_CHANGED')
        physical = path.name
        if physical.startswith('worker__'):
            worker_name = physical[len('worker__'):]
            if worker_name.endswith('.zst'):
                worker_name = worker_name[:-4]
            logical = 'worker/' + worker_name
        else:
            logical = physical[:-4] if physical.endswith('.zst') else physical
        require(logical not in result, 'SEALED_ARCHIVE_LOGICAL_MAP_CONFLICT')
        result[logical] = {'physical_archive': physical,
            'raw_sha256': artifact['raw_sha256'], 'raw_bytes': artifact.get('raw_bytes'),
            'stored_sha256': artifact['stored_sha256'], 'stored_bytes': artifact['logical_bytes'],
            'codec': 'zstd',
            'stored_to_raw_ratio': artifact['logical_bytes'] / max(1, artifact.get('raw_bytes', 0))}
    require(len(result) == ARCHIVE_COUNT and set(expected_by_id) ==
            {record['artifact_id'] for record in archive_records},
            'SEALED_ARCHIVE_LOGICAL_MAP_CONFLICT')
    return result


def _verify_post_publication(context, body, receipt_sha):
    lease = context['lease']
    target_parent = _target_parent(body['original_parent'], receipt_sha)
    require(context['parent'] == target_parent and
            context['batch'].get('phase') == 'RUNNING' and
            context['batch'].get('active_date') in (None, DATE) and
            context['batch'].get('lease') == LEASE_ID and
            context['batch'].get('plan_sha256') == BATCH_PLAN_SHA and
            lease.get('status') == 'BETWEEN_DATES' and lease.get('active_date') is None and
            lease['publication'] and lease['publication'].get('state') == 'PUBLISHED' and
            lease['dates'][DATE]['state'] == 'COMPLETE_ACCEPTED',
            'POST_PUBLICATION_CONTROL_STATE_CONFLICT')
    batch_base = _target_batch(body['original_batch'], receipt_sha)
    observed_batch = json.loads(canonical(context['batch']))
    target_batch_base = json.loads(canonical(batch_base))
    for row in (observed_batch, target_batch_base):
        row.pop('active_date', None)
        row.pop('completed', None)
        row.pop('recovery_executed', None)
        row.pop('latest_capacity', None)
    require(observed_batch == target_batch_base,
            'POST_PUBLICATION_BATCH_BINDING_CHANGED')
    original_completed = body['original_batch'].get('completed', {})
    current_completed = context['batch'].get('completed', {})
    require(all(current_completed.get(date) == record
                for date, record in original_completed.items()) and
            set(current_completed) in (set(original_completed), set(original_completed) | {DATE}),
            'POST_PUBLICATION_PRIOR_BATCH_ACCEPTANCE_CHANGED')
    if DATE in current_completed:
        completed = current_completed[DATE]
        require(completed.get('receipt_sha256') ==
                context['checkpoint']['dates'][DATE].get('receipt_sha256') and
                completed.get('reader_recovery_receipt_sha256') == receipt_sha and
                completed.get('historical_reconstruction_executed') is False,
                'POST_PUBLICATION_BATCH_ACCEPTANCE_BINDING_CHANGED')
    checkpoint = context['checkpoint']
    original_checkpoint = body['original_checkpoint']
    entry = checkpoint.get('dates', {}).get(DATE, {})
    require(checkpoint.get('generation') == CHECKPOINT_GENERATION + 1 and
            set(checkpoint.get('dates', {})) == set(original_checkpoint['dates']) | {DATE} and
            all(checkpoint['dates'][date] == prior
                for date, prior in original_checkpoint['dates'].items()) and
            entry.get('state') == 'COMPLETE_ACCEPTED' and
            lease.get('accounting', {}).get(DATE, {}).get('receipt_sha256') == entry.get('receipt_sha256') and
            lease.get('accounting', {}).get(DATE, {}).get('checkpoint_generation') ==
                checkpoint.get('generation') and
            {date: value for date, value in lease.get('accounting', {}).items() if date != DATE} ==
                body['original_lease'].get('accounting', {}),
            'POST_PUBLICATION_CHECKPOINT_OR_ACCOUNTING_CONFLICT')
    attempt = lease.get('dates', {}).get(DATE, {})
    original_attempt = body['original_lease']['dates'][DATE]
    require(attempt.get('state') == 'COMPLETE_ACCEPTED' and
            attempt.get('attempt_id') == ATTEMPT_ID and attempt.get('attempts') == 1 and
            attempt.get('start_allocated') == original_attempt.get('start_allocated') and
            {date: row for date, row in lease.get('dates', {}).items() if date != DATE} ==
                {date: row for date, row in body['original_lease'].get('dates', {}).items()
                 if date != DATE},
            'POST_PUBLICATION_ATTEMPT_OR_ACCEPTED_DATE_CHANGED')
    pins_sha, pins = _source_bindings(context['parent'], context['batch'])
    require(body.get('source_bindings') == {'sha256': pins_sha, 'count': len(pins)},
            'POST_PUBLICATION_SOURCE_BINDING_CHANGED')
    require(read_json(CHECKPOINT) == checkpoint,
            'POST_PUBLICATION_CHECKPOINT_FILE_CHANGED')
    _verify_protected(body, allow_checkpoint_advance=True)
    accepted = Path(entry['bundle'])
    receipt = read_json(accepted / 'acceptance_receipt.json')
    extension = receipt.get('sustain103_reader_recovery', {})
    require(file_sha(accepted / 'acceptance_receipt.json') == entry['receipt_sha256'] and
            extension.get('disposition_receipt_sha256') == receipt_sha and
            extension.get('partial_reader_semantic_authority') is False and
            extension.get('worker_launched') is False and
            extension.get('reconstruction_executed') is False,
            'POST_PUBLICATION_RECOVERY_RECEIPT_CONFLICT')


def apply_live(*, authorized, authorized_by, run_path, batch_path, plan_sha256,
               batch_plan_sha256, lease_id, attempt_id, failed_parent_sha256):
    require(authorized is True, 'EXPLICIT_READER_FAILURE_DISPOSITION_AUTHORIZATION_REQUIRED')
    require(run_path and Path(run_path).resolve() == PARENT_MANIFEST.resolve(), 'RUN_MANIFEST_MISMATCH')
    require(batch_path and Path(batch_path).resolve() == BATCH_MANIFEST.resolve(), 'BATCH_MANIFEST_MISMATCH')
    require(plan_sha256 == PARENT_PLAN_SHA and batch_plan_sha256 == BATCH_PLAN_SHA,
            'ORIGINAL_PLAN_HASH_MISMATCH')
    require(lease_id == LEASE_ID and attempt_id == ATTEMPT_ID and
            failed_parent_sha256 == PARENT_FAILED_DIGEST, 'FAILED_ATTEMPT_IDENTITY_MISMATCH')
    with v103.continuation.single_operator(PARENT_MANIFEST):
        governance = recovery_batch.state_governance()
        return execute_disposition(governance, authorized_by=authorized_by)


def recover_live(*, authorized, run_path, batch_path, plan_sha256,
                 batch_plan_sha256, lease_id, attempt_id, disposition_sha256,
                 renewal_path=None, renewal_sha256=None):
    require(authorized is True, 'EXPLICIT_PUBLICATION_RECOVERY_AUTHORIZATION_REQUIRED')
    require(run_path and Path(run_path).resolve() == PARENT_MANIFEST.resolve(), 'RUN_MANIFEST_MISMATCH')
    require(batch_path and Path(batch_path).resolve() == BATCH_MANIFEST.resolve(), 'BATCH_MANIFEST_MISMATCH')
    require(plan_sha256 == PARENT_PLAN_SHA and batch_plan_sha256 == BATCH_PLAN_SHA,
            'ORIGINAL_PLAN_HASH_MISMATCH')
    require(lease_id == LEASE_ID and attempt_id == ATTEMPT_ID,
            'FAILED_ATTEMPT_IDENTITY_MISMATCH')
    with v103.continuation.single_operator(PARENT_MANIFEST):
        permit_renewal = None
        if renewal_path is not None or renewal_sha256 is not None:
            require(renewal_path and renewal_sha256, 'RENEWAL_PATH_AND_SHA_REQUIRED')
            from tools.workflow.historical_replay import \
                sustain103_batch0056_publication_permit_renewal_v100 as renewal_api
            renewal_api.load_verified_renewal(renewal_path, renewal_sha256)
            permit_renewal = (read_json(renewal_path), renewal_sha256)
        governance = recovery_batch.state_governance()
        return recover_publication(governance, disposition_sha256=disposition_sha256,
                                  permit_renewal=permit_renewal)


def write_terminal(result):
    TERMINAL_DIR.mkdir(parents=True, exist_ok=True)
    (TERMINAL_DIR / 'compact_result.txt').write_text(
        ''.join(key + ': ' + json.dumps(value, sort_keys=True) + '\n' for key, value in result.items()),
        encoding='utf-8')
    (TERMINAL_DIR / 'errors.txt').write_text(
        json.dumps(result.get('blockers', []), indent=2, sort_keys=True) + '\n'
        if result.get('blockers') else '', encoding='utf-8')
    (TERMINAL_DIR / 'run_console.txt').write_text(
        json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--apply-disposition', action='store_true')
    mode.add_argument('--recover-publication', action='store_true')
    parser.add_argument('--authorize-reader-disposition', action='store_true')
    parser.add_argument('--authorize-publication-recovery', action='store_true')
    parser.add_argument('--authorized-by')
    parser.add_argument('--run')
    parser.add_argument('--batch')
    parser.add_argument('--plan-sha256')
    parser.add_argument('--batch-plan-sha256')
    parser.add_argument('--failed-parent-sha256')
    parser.add_argument('--lease')
    parser.add_argument('--attempt-id')
    parser.add_argument('--disposition-sha256')
    parser.add_argument('--renewal')
    parser.add_argument('--renewal-sha256')
    args = parser.parse_args(argv)
    try:
        if args.apply_disposition:
            require(args.authorize_reader_disposition and not args.authorize_publication_recovery and
                    not args.disposition_sha256, 'SEPARATE_DISPOSITION_AUTHORIZATION_REQUIRED')
            result = apply_live(authorized=True, authorized_by=args.authorized_by,
                run_path=args.run, batch_path=args.batch, plan_sha256=args.plan_sha256,
                batch_plan_sha256=args.batch_plan_sha256, lease_id=args.lease,
                attempt_id=args.attempt_id, failed_parent_sha256=args.failed_parent_sha256)
        else:
            require(args.authorize_publication_recovery and not args.authorize_reader_disposition and
                    not args.authorized_by and args.failed_parent_sha256 is None,
                    'SEPARATE_PUBLICATION_AUTHORIZATION_REQUIRED')
            result = recover_live(authorized=True, run_path=args.run, batch_path=args.batch,
                plan_sha256=args.plan_sha256, batch_plan_sha256=args.batch_plan_sha256,
                lease_id=args.lease, attempt_id=args.attempt_id,
                disposition_sha256=args.disposition_sha256,
                renewal_path=args.renewal, renewal_sha256=args.renewal_sha256)
        write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        return 0
    except BaseException as error:
        result = {'is_ready': False, 'decision': 'SUSTAIN103_JUNE26_READER_RECOVERY_BLOCKED',
                  'blocker_count': 1,
                  'blockers': [type(error).__name__ + ':' + str(error)],
                  'worker_launched': False, 'historical_reconstruction_executed': False}
        write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True), flush=True)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
