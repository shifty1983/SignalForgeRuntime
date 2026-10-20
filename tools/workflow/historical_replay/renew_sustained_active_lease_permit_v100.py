"""Explicit, sidecar permit renewal for the existing sustain103 batch.

The expired permit and its plan are immutable.  This adapter issues an immutable
renewal record bound to the current lease/checkpoint, then delegates resume to
the original v103 controller with narrowly scoped runtime expiry guards.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import site
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
sys.dont_write_bytecode = True
# The venv's Windows python.exe is a redirector. Add its packages explicitly
# when a worker is launched with the direct base interpreter below.
_VENV_SITE = ROOT / '.venv' / 'Lib' / 'site-packages'
if _VENV_SITE.is_dir() and os.path.normcase(str(_VENV_SITE)) not in {
        os.path.normcase(str(entry)) for entry in sys.path}:
    site.addsitedir(str(_VENV_SITE))

PARENT_PLAN_SHA = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
LEASE_ID = 'a8375546b0cb4b1ba570b099c33abd65'
ACTIVE_DATE = '2023-05-30'
ATTEMPT_ID = '25c3110a557743a1ac2d3401d5740630'
PARENT_MANIFEST = ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json'
BATCH_MANIFEST = ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/sustain103_0054/batch_manifest.json'
LEDGER = ROOT / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0054/recovery_ledger_v100.json'
STATE_ROOT = ROOT / 'artifacts/storage_governance/3638523009'
STATE_FILE = STATE_ROOT / 'admission_state_v100.json'
EXPECTED_RECEIPT = '377348d3fa1682cbf832fd7030378a8d9fdd05283dd065f51273f5b86f1e4e9e'
RENEWAL_DIR = STATE_ROOT / 'permit_renewals'
FORMAT = 'SUSTAIN103_ACTIVE_LEASE_PERMIT_RENEWAL_V100'
MAX_RENEWAL_SECONDS = 30 * 24 * 60 * 60
# The already issued immutable renewal pins this exact adapter version. Accept
# it during the bounded repair so that renewal remains reusable; new renewals
# pin the current adapter bytes.
ACCEPTED_PRE_REPAIR_ADAPTER_SHA256 = '2a8e2c0a5976b599766117a3a65f85c5e1ee3d4523269ddae0c634e15656dd47'
# The already issued sustain103 renewal pins the adapter immediately before
# the narrowly scoped pre-worker disposition integration was added.
ACCEPTED_DISPOSITION_PREDECESSOR_SHA256 = '76fb7a47f69f977d2cc36d72ba465f425577958153a97213434e673732503f25'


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
    return json.loads(Path(path).read_text(encoding='utf-8'))


def envelope(value):
    return {'renewal': value, 'sha256': digest(value)}


def verify_envelope(value, expected_sha=None):
    require(isinstance(value, dict) and set(value) == {'renewal', 'sha256'}, 'RENEWAL_ENVELOPE_INVALID')
    require(value['sha256'] == digest(value['renewal']), 'RENEWAL_ENVELOPE_CORRUPT')
    if expected_sha is not None:
        require(expected_sha == value['sha256'], 'RENEWAL_SHA_MISMATCH')
    body = dict(value['renewal'])
    renewal_id = body.pop('renewal_id', None)
    require(renewal_id == digest(body), 'RENEWAL_ID_MISMATCH')
    return value['renewal']


def _verify_source_bindings(plan):
    pins = plan.get('source_pins')
    require(isinstance(pins, dict) and pins, 'SOURCE_BINDINGS_MISSING')
    for relative, expected in pins.items():
        path = ROOT / relative.replace('\\', '/')
        require(path.is_file(), 'SOURCE_BINDING_FILE_MISSING:' + relative)
        require(file_sha(path) == expected, 'SOURCE_BINDING_CHANGED:' + relative)
    return digest(pins), pins


def build_renewal(*, parent, batch, state, ledger, now_epoch, renewed_expires_epoch, authorized_by):
    """Validate the sole authorized target and return immutable renewal payload."""
    require(parent.get('plan_sha256') == PARENT_PLAN_SHA, 'PARENT_PLAN_MISMATCH')
    require(digest(parent.get('plan')) == parent.get('plan_sha256'), 'PARENT_PLAN_DIGEST_MISMATCH')
    require(parent.get('phase') == 'RUNNING', 'PARENT_NOT_RUNNING')
    require(Path(parent.get('active_batch', '')).resolve() == BATCH_MANIFEST.resolve(), 'ACTIVE_BATCH_MISMATCH')
    require(batch.get('phase') == 'RUNNING' and batch.get('active_date') == ACTIVE_DATE, 'ACTIVE_BATCH_STATE_MISMATCH')
    require(batch.get('lease') == LEASE_ID, 'BATCH_LEASE_MISMATCH')
    require(batch.get('plan_sha256') == digest(batch.get('plan')), 'BATCH_PLAN_DIGEST_MISMATCH')
    require(batch['plan'].get('permit', {}).get('run_id') == 'capacity_capped_v100_sustain103_0054',
            'BATCH_RUN_BINDING_MISMATCH')

    lease = state.get('leases', {}).get(LEASE_ID)
    require(lease is not None and lease.get('run_id') == 'capacity_capped_v100_sustain103_0054', 'LEASE_MISSING')
    require(lease.get('status') == 'RUNNING' and lease.get('active_date') == ACTIVE_DATE, 'LEASE_NOT_RESUMABLE')
    require(lease.get('permit') == batch['plan'].get('permit'), 'LEASE_PERMIT_BINDING_MISMATCH')
    require(lease.get('permit_sha256') == digest(lease['permit']), 'LIVE_PERMIT_DIGEST_MISMATCH')
    require(batch['plan'].get('permit_sha256') == lease['permit_sha256'], 'BATCH_PERMIT_DIGEST_MISMATCH')
    require(lease['dates'].get(ACTIVE_DATE, {}).get('attempt_id') == ATTEMPT_ID, 'ATTEMPT_MISMATCH')
    require(lease['dates'][ACTIVE_DATE].get('state') == 'RUNNING', 'ACTIVE_DATE_STATE_MISMATCH')
    require(lease.get('publication', {}).get('state') == 'PUBLISHED' and
            lease['publication'].get('date') == ACTIVE_DATE and
            lease['publication'].get('receipt_sha256') == EXPECTED_RECEIPT, 'PUBLICATION_NOT_PROVEN')
    account = lease.get('accounting', {}).get(ACTIVE_DATE, {})
    require(account.get('receipt_sha256') == EXPECTED_RECEIPT and account.get('checkpoint_generation') == 2,
            'ACCOUNTING_CHECKPOINT_MISMATCH')
    entry = ledger.get('dates', {}).get(ACTIVE_DATE, {})
    require(ledger.get('generation') == 2 and entry.get('state') == 'COMPLETE_ACCEPTED' and
            entry.get('receipt_sha256') == EXPECTED_RECEIPT, 'ACCEPTED_CHECKPOINT_MISMATCH')

    permit = lease['permit']
    require(batch.get('selected_dates') == permit.get('dates') == batch['plan'].get('dates') and
            not batch.get('whole_history_authorized') and
            not batch['plan'].get('whole_history_authorized'), 'BATCH_DATE_SCOPE_CHANGED')
    require(permit.get('expires_epoch', 0) <= now_epoch, 'ORIGINAL_PERMIT_NOT_EXPIRED')
    require(isinstance(authorized_by, str) and authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    require(now_epoch < renewed_expires_epoch <= now_epoch + MAX_RENEWAL_SECONDS, 'RENEWAL_WINDOW_INVALID')
    source_sha, pins = _verify_source_bindings(parent['plan'])
    batch_source_sha, batch_pins = _verify_source_bindings(batch['plan'])
    free_bytes = int(state['_observed_free_bytes'])
    required_bytes = int(state['_observed_required_bytes'])
    require(free_bytes >= required_bytes, 'CURRENT_CAPACITY_DENIED')

    remaining_dates = [d for d in permit['dates'] if d >= ACTIVE_DATE and
                       lease.get('dates', {}).get(d, {}).get('state') != 'COMPLETE_ACCEPTED']
    require(ACTIVE_DATE in remaining_dates, 'RENEWAL_SCOPE_EMPTY')
    payload = {
        'format': FORMAT,
        'adapter_sha256': file_sha(Path(__file__)),
        'parent_plan_sha256': PARENT_PLAN_SHA,
        'parent_manifest_sha256': file_sha(PARENT_MANIFEST),
        'parent_source_bindings_sha256': source_sha,
        'parent_source_bindings': pins,
        'batch_manifest_sha256': file_sha(BATCH_MANIFEST),
        'batch_plan_sha256': batch['plan_sha256'],
        'batch_source_bindings_sha256': batch_source_sha,
        'batch_source_bindings': batch_pins,
        'original_permit_sha256': lease['permit_sha256'],
        'original_permit_expires_epoch': permit['expires_epoch'],
        'lease_id': LEASE_ID,
        'run_id': lease['run_id'],
        'owned_root': lease['owned_root'],
        'authorized_dates': remaining_dates,
        'active_date': ACTIVE_DATE,
        'attempt_id': ATTEMPT_ID,
        'checkpoint_generation': 2,
        'accepted_receipt_sha256': EXPECTED_RECEIPT,
        'renewed_expires_epoch': int(renewed_expires_epoch),
        'authorization': 'EXPLICIT_OPERATOR_RENEWAL',
        'authorized_by': authorized_by.strip(),
    }
    payload['renewal_id'] = digest(payload)
    return payload


def verify_live_binding(renewal, *, parent, batch, lease, ledger, now_epoch, expected_sha=None):
    """Fail closed unless sidecar still names the unchanged live continuation."""
    require(renewal.get('format') == FORMAT, 'RENEWAL_FORMAT_INVALID')
    require(renewal.get('adapter_sha256') in {
        file_sha(Path(__file__)), ACCEPTED_PRE_REPAIR_ADAPTER_SHA256,
        ACCEPTED_DISPOSITION_PREDECESSOR_SHA256
    }, 'RENEWAL_ADAPTER_CHANGED')
    if expected_sha is not None:
        require(digest(renewal) == expected_sha, 'RENEWAL_SHA_MISMATCH')
    require(renewal.get('parent_plan_sha256') == PARENT_PLAN_SHA == parent.get('plan_sha256'), 'RENEWAL_PARENT_PLAN_MISMATCH')
    require(digest(parent.get('plan')) == parent.get('plan_sha256'), 'RENEWAL_PARENT_PLAN_DIGEST_MISMATCH')
    require(Path(parent.get('active_batch', '')).resolve() == BATCH_MANIFEST.resolve(), 'RENEWAL_ACTIVE_BATCH_CHANGED')
    require(renewal.get('lease_id') == LEASE_ID == lease.get('lease_id', LEASE_ID), 'RENEWAL_LEASE_MISMATCH')
    require(lease.get('status') in ('RUNNING', 'BETWEEN_DATES'), 'RENEWAL_LEASE_STATE_CHANGED')
    require(lease.get('permit_sha256') == renewal.get('original_permit_sha256'), 'RENEWAL_ORIGINAL_PERMIT_CHANGED')
    require(lease.get('permit') == batch.get('plan', {}).get('permit') and
            lease.get('permit_sha256') == digest(lease.get('permit')), 'RENEWAL_PERMIT_PLAN_BINDING_CHANGED')
    require(batch['plan'].get('permit_sha256') == lease.get('permit_sha256'),
            'RENEWAL_BATCH_PERMIT_DIGEST_CHANGED')
    require(lease['permit'].get('expires_epoch') == renewal.get('original_permit_expires_epoch') and
            renewal.get('renewed_expires_epoch', 0) > lease['permit'].get('expires_epoch', 0),
            'RENEWAL_EXPIRY_BINDING_CHANGED')
    require(batch.get('plan_sha256') == renewal.get('batch_plan_sha256') and
            digest(batch.get('plan')) == batch.get('plan_sha256'), 'RENEWAL_BATCH_PLAN_CHANGED')
    require(batch.get('phase') == 'RUNNING' and batch.get('lease') == LEASE_ID,
            'RENEWAL_BATCH_STATE_CHANGED')
    require(batch.get('selected_dates') == lease['permit'].get('dates') ==
            batch.get('plan', {}).get('dates') and not batch.get('whole_history_authorized') and
            not batch['plan'].get('whole_history_authorized'), 'RENEWAL_BATCH_SCOPE_CHANGED')
    require(digest(parent.get('plan', {}).get('source_pins', {})) == renewal.get('parent_source_bindings_sha256'),
            'RENEWAL_PARENT_SOURCE_BINDINGS_CHANGED')
    require(digest(batch.get('plan', {}).get('source_pins', {})) == renewal.get('batch_source_bindings_sha256'),
            'RENEWAL_BATCH_SOURCE_BINDINGS_CHANGED')
    require(ledger.get('generation', 0) >= renewal.get('checkpoint_generation', 0) and
            ledger.get('dates', {}).get(ACTIVE_DATE, {}).get('receipt_sha256') == renewal.get('accepted_receipt_sha256'),
            'RENEWAL_CHECKPOINT_CHANGED')
    require(now_epoch < renewal.get('renewed_expires_epoch', 0), 'RENEWAL_EXPIRED')
    dates = renewal.get('authorized_dates', [])
    require(dates == sorted(set(dates)) and ACTIVE_DATE in dates and
            set(dates) <= set(lease['permit'].get('dates', [])), 'RENEWAL_DATE_SCOPE_INVALID')
    active_date = lease.get('active_date')
    require((active_date is None or active_date in renewal.get('authorized_dates', [])) and
            (batch.get('active_date') is None or batch.get('active_date') in renewal.get('authorized_dates', [])),
            'RENEWAL_DATE_SCOPE_INVALID')
    if active_date == ACTIVE_DATE:
        require(lease.get('dates', {}).get(ACTIVE_DATE, {}).get('attempt_id') == renewal.get('attempt_id'),
                'RENEWAL_ATTEMPT_CHANGED')
    return True


def assert_lease_quiescent(lease, process_identity, *, worker=False, parent_pid=None):
    """Reject any live old owner/worker; worker child accepts only its own parent."""
    owner = process_identity(lease['owner']['pid'])
    if worker:
        require(owner is None or
                (lease['owner']['pid'] == parent_pid and owner == lease['owner']),
                'CONTROLLER_STILL_OWNED')
    else:
        require(owner is None, 'CONTROLLER_STILL_OWNED')
    require(all(process_identity(row['pid']) is None for row in lease.get('workers', [])),
            'WORKER_STILL_OWNED')


def atomic_issue(path, value, *, inject=lambda phase: None):
    """Create immutable envelope; preserve torn unique temps and retry safely."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (canonical(envelope(value)) + '\n').encode('utf-8')
    if path.exists():
        existing = read_json(path)
        require(existing == json.loads(data), 'CONFLICTING_RENEWAL_EXISTS')
        return existing['sha256']
    temp = path.with_name(path.name + '.pending.' + uuid.uuid4().hex)
    try:
        with temp.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        inject('AFTER_DURABLE_TEMP')
        try:
            os.link(temp, path)
        except FileExistsError:
            existing = read_json(path)
            require(existing == json.loads(data), 'CONFLICTING_RENEWAL_EXISTS')
            return existing['sha256']
        inject('AFTER_IMMUTABLE_PUBLISH')
        return digest(value)
    finally:
        # Pending evidence is intentionally preserved after interruption.
        pass


def load_verified_renewal(path, expected_sha):
    expected_path = RENEWAL_DIR / ('sustain103_' + LEASE_ID + '.json')
    require(Path(path).resolve() == expected_path.resolve(), 'RENEWAL_PATH_NOT_GOVERNED')
    value = read_json(path)
    renewal = verify_envelope(value, expected_sha)
    return renewal


def validated_batch_path(value):
    """Require the original batch manifest before ownership or worker launch."""
    require(isinstance(value, (str, os.PathLike)) and
            isinstance(os.fspath(value), str) and bool(os.fspath(value)),
            'EXPLICIT_BATCH_MANIFEST_REQUIRED')
    path = Path(value).resolve()
    require(path == BATCH_MANIFEST.resolve(), 'BATCH_MANIFEST_PATH_MISMATCH')
    require(path.is_file(), 'BATCH_MANIFEST_MISSING')
    return path


def _load_live(*, worker=False):
    parent_envelope = read_json(PARENT_MANIFEST)
    batch_envelope = read_json(BATCH_MANIFEST)
    require(parent_envelope.get('sha256') == digest(parent_envelope.get('manifest')),
            'PARENT_MANIFEST_ENVELOPE_CORRUPT')
    require(batch_envelope.get('sha256') == digest(batch_envelope.get('manifest')),
            'BATCH_MANIFEST_ENVELOPE_CORRUPT')
    state_envelope = read_json(STATE_FILE)
    require(state_envelope.get('sha256') == digest(state_envelope.get('state')), 'GOVERNANCE_STATE_CORRUPT')
    state = state_envelope['state']
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    governance = v103.batch.ProductionVolumeGovernance(STATE_ROOT)
    live = governance.snapshot()
    require(live == state, 'GOVERNANCE_SNAPSHOT_CHANGED')
    lease = live['leases'].get(LEASE_ID)
    require(lease is not None, 'LEASE_MISSING')
    from signalforge.runtime.storage_governance_v100 import process_identity
    assert_lease_quiescent(lease, process_identity, worker=worker, parent_pid=os.getppid())
    free = governance._free()
    required = governance._required(live)
    live['_observed_free_bytes'] = free
    live['_observed_required_bytes'] = required
    ledger = read_json(LEDGER)
    require(ledger.get('generation') == lease.get('ledger_generation'), 'LEASE_LEDGER_GENERATION_MISMATCH')
    return parent_envelope['manifest'], batch_envelope['manifest'], live, ledger, governance


def _issue(args):
    require(args.authorize_renewal, 'EXPLICIT_RENEWAL_AUTHORIZATION_REQUIRED')
    require(isinstance(args.authorized_by, str) and args.authorized_by.strip(), 'OPERATOR_ID_REQUIRED')
    require(args.parent_plan_sha256 == PARENT_PLAN_SHA, 'PARENT_PLAN_ARGUMENT_MISMATCH')
    require(args.lease == LEASE_ID, 'LEASE_ARGUMENT_MISMATCH')
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    with v103.continuation.single_operator(PARENT_MANIFEST):
        parent, batch, state, ledger, governance = _load_live()
        with governance.transaction() as current:
            live_lease = current.get('leases', {}).get(LEASE_ID)
            require(live_lease == state['leases'][LEASE_ID], 'LEASE_CHANGED_DURING_RENEWAL')
            from signalforge.runtime.storage_governance_v100 import process_identity
            assert_lease_quiescent(live_lease, process_identity)
            state['_observed_free_bytes'] = governance._free()
            state['_observed_required_bytes'] = governance._required(current)
            require(state['_observed_free_bytes'] >= state['_observed_required_bytes'], 'CURRENT_CAPACITY_DENIED')
            path = RENEWAL_DIR / ('sustain103_' + LEASE_ID + '.json')
            now_epoch = int(time.time())
            if path.exists():
                existing = read_json(path)
                renewal = verify_envelope(existing)
                require(renewal.get('authorized_by') == args.authorized_by.strip(),
                        'EXISTING_RENEWAL_AUTHORIZER_CONFLICT')
                verify_live_binding(renewal, parent=parent, batch=batch,
                    lease=live_lease, ledger=ledger, now_epoch=now_epoch,
                    expected_sha=existing['sha256'])
                sha = existing['sha256']
            else:
                renewal = build_renewal(parent=parent, batch=batch, state=state,
                    ledger=ledger, now_epoch=now_epoch, renewed_expires_epoch=args.expires_epoch,
                    authorized_by=args.authorized_by)
                RENEWAL_DIR.mkdir(parents=True, exist_ok=True)
                require(RENEWAL_DIR.resolve().is_relative_to(STATE_ROOT.resolve()), 'RENEWAL_PATH_ESCAPE')
                sha = atomic_issue(path, renewal)
    result = {'is_ready': True, 'decision': 'SUSTAIN103_ACTIVE_LEASE_RENEWAL_ISSUED',
              'blocker_count': 0, 'renewal_path': str(path), 'renewal_sha256': sha,
              'parent_plan_sha256': PARENT_PLAN_SHA, 'lease': LEASE_ID,
              'active_date': ACTIVE_DATE, 'attempt_id': ATTEMPT_ID,
              'checkpoint_generation': 2, 'authorized_dates': renewal['authorized_dates'],
              'renewed_expires_epoch': renewal['renewed_expires_epoch'],
              'production_executed': False}
    return result


def _renewal_require(original_require, renewal):
    allowed = {'BATCH_PLAN_EXPIRED', 'PERMIT_EXPIRED', 'WRITER_PERMIT_EXPIRED',
               'PROMOTION_PERMIT_EXPIRED', 'METADATA_PERMIT_EXPIRED'}
    def guarded(condition, reason):
        if not condition and reason in allowed:
            require(renewal.get('authorization') == 'EXPLICIT_OPERATOR_RENEWAL' and
                    renewal.get('lease_id') == LEASE_ID and
                    int(time.time()) < renewal.get('renewed_expires_epoch', 0), 'RENEWAL_NOT_AUTHORIZED')
            return
        return original_require(condition, reason)
    return guarded


def start_dispositioned_unstarted_worker(controller, lease, *, lease_id, resume,
                                         worker_runner, manifest_sha256):
    """Start only the worker for the exact dispositioned, untouched attempt."""
    from tools.workflow.historical_replay.sustain103_failed_attempt_disposition_v100 import (
        DATE as disposition_date, ATTEMPT_ID as disposition_attempt, LEASE_ID as disposition_lease,
        verify_active_disposition,
    )
    if lease_id != disposition_lease:
        return False
    if lease.get('active_date') != disposition_date:
        return False
    attempt = lease.get('dates', {}).get(disposition_date, {})
    if attempt.get('attempt_id') != disposition_attempt:
        return False
    require(resume, 'DISPOSITIONED_ATTEMPT_REQUIRES_RESUME')
    verify_active_disposition(lease)
    attempt_root = Path(lease['owned_root']) / '.work' / disposition_date / disposition_attempt
    marker = attempt_root / 'worker_result_production_v100.json'
    if marker.exists() or attempt_root.exists():
        return False
    require(not lease.get('workers'), 'DISPOSITIONED_WORKER_HISTORY_PRESENT')
    validated_batch_path(controller.path)
    controller.g.resume_reconcile(lease_id, owner_identity=lease['owner'],
        manifest_sha256=manifest_sha256, policy_sha256=controller.g.policy.sha256)
    worker_runner(controller.g, lease_id, disposition_date, controller.path)
    return True


def install_renewal_guards(renewal):
    """Install expiry-only guards into the unchanged imported controller stack."""
    from signalforge.runtime import storage_governance_v100 as gov
    from signalforge.runtime import storage_governed_extent_writer_v100 as extent
    from signalforge.runtime import storage_atomic_promotion_v100 as promo100
    from signalforge.runtime import storage_atomic_promotion_v101 as promo101
    from tools.workflow.historical_replay import storage_governed_publication_boundaries_v100 as publication
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    b = v103.batch
    # Continuation delegates validation to b.require; it has no module-level
    # require symbol. Guard the actual validation owners only.
    for module in (b, gov, extent, promo100, promo101, publication):
        module.require = _renewal_require(module.require, renewal)

    # The accepted extent writer snapshots its expiry at construction. Extend
    # that in-memory deadline only for this lease; the persisted permit is intact.
    writer_cls = extent.ExtentWriter
    old_init = writer_cls.__init__
    def renewed_init(self, governance, lease, aid, stream, newline, permit):
        old_init(self, governance, lease, aid, stream, newline, permit)
        if lease == LEASE_ID:
            artifact = governance.artifact(lease, aid)
            require(artifact.get('date') in renewal['authorized_dates'], 'RENEWAL_ARTIFACT_DATE_OUT_OF_SCOPE')
            self.expires = renewal['renewed_expires_epoch']
    writer_cls.__init__ = renewed_init

    # Existing admission stops extent writers on permit expiry. Respect the
    # same exact renewal binding for this lease while retaining capacity checks.
    production_cls = extent.ProductionVolumeGovernance
    base_capacity = gov.VolumeGovernance._capacity
    def renewed_capacity(self, state, *, extra=0):
        start = time.perf_counter()
        try:
            for writer in self._writers:
                lease = state['leases'].get(writer.lease)
                valid = bool(lease and lease['status'] == 'RUNNING' and
                    (lease['permit']['expires_epoch'] > time.time() or
                     (writer.lease == LEASE_ID and writer.expires == renewal['renewed_expires_epoch'] and
                      int(time.time()) < renewal['renewed_expires_epoch'])))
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
    production_cls._capacity = renewed_capacity

    # Run workers through this adapter so each child independently validates
    # the immutable renewal before any production code starts.
    def renewed_worker_runner(governance, lease, date, manifest):
        import subprocess
        batch_path = validated_batch_path(manifest)
        # Use the real interpreter binary: on Windows, sys.executable inside a
        # venv is a launcher process, so the worker's OS parent PID is the
        # launcher rather than this lease-owning controller.
        worker_python = getattr(sys, '_base_executable', None)
        if not worker_python or not Path(worker_python).is_file():
            worker_python = sys.executable
        command = [worker_python, '-B', str(Path(__file__)), '--worker',
                   '--batch', str(batch_path),
                   '--renewal', str(RENEWAL_DIR / ('sustain103_' + LEASE_ID + '.json')),
                   '--renewal-sha256', digest(renewal), '--lease', lease, '--date', date]
        process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding='utf-8')
        tail = ''
        metric = {}
        for line in process.stdout:
            tail = (tail + line)[-65536:]
            if line.startswith('BATCH_WORKER_RESULT '):
                metric = json.loads(line.partition(' ')[2])
            else:
                print(line.rstrip(), flush=True)
        code = process.wait()
        require(code == 0 and metric, 'RENEWED_WORKER_FAILED:' + str(code) + ':' + tail)
        return metric
    b.fresh_worker = renewed_worker_runner

    # A governed disposition can restore the exact reservation that failed
    # before worker registration. Start the worker under that same attempt ID;
    # never reserve a second attempt and never reuse partial scratch.
    controller_cls = b.BatchController
    if not getattr(controller_cls, '_sustain103_disposition_resume_wrapped', False):
        original_execute = controller_cls.execute
        def disposition_aware_execute(self, plan_sha, *, resume=False):
            state = self.g.snapshot()
            lease_id = self.m.get('lease')
            lease = state.get('leases', {}).get(lease_id) if lease_id else None
            if lease:
                start_dispositioned_unstarted_worker(self, lease, lease_id=lease_id, resume=resume,
                    worker_runner=self.worker_runner, manifest_sha256=b.base.MANIFEST_SHA)
            return original_execute(self, plan_sha, resume=resume)
        controller_cls.execute = disposition_aware_execute
        controller_cls._sustain103_disposition_resume_wrapped = True
    return b


def _resume(args):
    require(args.authorize_sustained, 'SUSTAINED_AUTHORIZATION_REQUIRED')
    require(args.run and Path(args.run).resolve() == PARENT_MANIFEST.resolve(), 'RUN_MANIFEST_MISMATCH')
    require(args.plan_sha256 == PARENT_PLAN_SHA, 'PARENT_PLAN_ARGUMENT_MISMATCH')
    require(args.lease == LEASE_ID, 'LEASE_ARGUMENT_MISMATCH')
    validated_batch_path(args.batch if args.batch is not None else BATCH_MANIFEST)
    from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
    path = Path(args.run).resolve()
    with v103.continuation.single_operator(path):
        renewal = load_verified_renewal(args.renewal, args.renewal_sha256)
        parent, batch, state, ledger, _ = _load_live()
        lease = state['leases'][LEASE_ID]
        verify_live_binding(renewal, parent=parent, batch=batch, lease=lease,
                            ledger=ledger, now_epoch=int(time.time()), expected_sha=args.renewal_sha256)
        install_renewal_guards(renewal)
        state = v103.continuation.b.load_manifest(path)
        require(state.get('plan_sha256') == PARENT_PLAN_SHA, 'PARENT_PLAN_CHANGED')
        governance = v103.batch.state_governance()
        v103.continuation.advance(state, path, governance, resume=True, authorize_sustained=True)
        return v103.continuation.terminal(state)


def write_terminal(result):
    terminal = ROOT / 'artifacts/current_run/terminal_output'
    terminal.mkdir(parents=True, exist_ok=True)
    compact = ''.join(key + ': ' + json.dumps(value, sort_keys=True) + '\n'
                      for key, value in result.items())
    blockers = result.get('blockers', [])
    errors = json.dumps(blockers, indent=2, sort_keys=True) + '\n' if blockers else ''
    (terminal / 'compact_result.txt').write_text(compact, encoding='utf-8')
    (terminal / 'errors.txt').write_text(errors, encoding='utf-8')
    (terminal / 'run_console.txt').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n',
                                             encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--issue-renewal', action='store_true')
    mode.add_argument('--resume-renewed', action='store_true')
    mode.add_argument('--worker', action='store_true')
    parser.add_argument('--authorize-renewal', action='store_true')
    parser.add_argument('--authorize-sustained', action='store_true')
    parser.add_argument('--authorized-by')
    parser.add_argument('--expires-epoch', type=int)
    parser.add_argument('--parent-plan-sha256')
    parser.add_argument('--plan-sha256')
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
            result = _issue(args)
        elif args.worker:
            batch_path = validated_batch_path(args.batch)
            require(args.renewal and args.renewal_sha256 and args.lease == LEASE_ID and args.date,
                    'RENEWED_WORKER_BINDING_REQUIRED')
            renewal = load_verified_renewal(args.renewal, args.renewal_sha256)
            parent, batch, state, ledger, _ = _load_live(worker=True)
            verify_live_binding(renewal, parent=parent, batch=batch,
                lease=state['leases'][LEASE_ID], ledger=ledger, now_epoch=int(time.time()),
                expected_sha=args.renewal_sha256)
            install_renewal_guards(renewal)
            from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
            sys.argv = [str(Path(v103.__file__)), '--worker', '--state', str(STATE_ROOT),
                        '--batch', str(batch_path),
                        '--lease', args.lease, '--date', args.date]
            return v103.batch.main()
        else:
            require(args.renewal and args.renewal_sha256, 'RENEWAL_ARTIFACT_REQUIRED')
            result = _resume(args)
        if not args.worker:
            write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except BaseException as error:
        result = {'is_ready': False, 'decision': 'SUSTAIN103_RENEWAL_BLOCKED',
                  'blocker_count': 1, 'blocker': type(error).__name__ + ':' + str(error)}
        if 'args' in locals() and not args.worker:
            write_terminal(result)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
