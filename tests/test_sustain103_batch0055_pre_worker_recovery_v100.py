from __future__ import annotations

from contextlib import contextmanager
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from tools.workflow.historical_replay import sustain103_batch0055_pre_worker_recovery_v100 as recovery
from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103


class WorkerBoundary(Exception):
    pass


class FixtureGovernance:
    def __init__(self, state_root, state_file, policy_sha='fixture-policy', *, child=False):
        self.root = Path(state_root)
        self.state_file = Path(state_file)
        self.policy = SimpleNamespace(sha256=policy_sha)
        self.free = 200 * 1024**3
        self.required = 10 * 1024**3
        self.child = child
        self.state = json.loads(self.state_file.read_text(encoding='utf-8'))['state']

    def snapshot(self):
        return copy.deepcopy(self.state)

    @contextmanager
    def transaction(self):
        working = copy.deepcopy(self.state)
        yield working
        self.state = working
        self._save()

    def _save(self):
        envelope = {'state': self.state, 'sha256': recovery.digest(self.state)}
        self.state_file.write_text(recovery.canonical(envelope), encoding='utf-8')

    def _free(self):
        return self.free

    def _required(self, state):
        return self.required

    def resume_reconcile(self, lease_id, *, owner_identity, manifest_sha256, policy_sha256):
        lease = self.state['leases'][lease_id]
        if lease['owner'] != owner_identity:
            raise RuntimeError('fixture owner identity changed')
        lease['owner'] = recovery.process_identity()
        self._save()
        return copy.deepcopy(lease)

    def attach_worker(self, lease_id):
        raise WorkerBoundary('fixture stopped immediately before worker registration')

    def find_artifact(self, lease_id, marker):
        raise RuntimeError('fixture worker produced no result marker')

    def safe_stop(self, lease_id, reason):
        lease = self.state['leases'][lease_id]
        lease['status'] = 'FAILED_BLOCKED'
        lease['error'] = reason
        if lease.get('active_date'):
            lease['dates'][lease['active_date']]['state'] = 'FAILED_BLOCKED'
            lease['active_date'] = None
        self._save()


class Fixture:
    """Small, isolated records with the production scope's exact identities."""
    def __init__(self):
        self.root = ROOT / '.isolated' / ('s10355_' + uuid.uuid4().hex[:10])
        self.root.mkdir(parents=True)
        self.out = self.root / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100'
        self.parent_path = self.out / 'continuations/sustain103/run_manifest.json'
        self.batch_path = self.out / 'batches/sustain103_0055/batch_manifest.json'
        self.batch54_path = self.out / 'batches/sustain103_0054/batch_manifest.json'
        self.state_root = self.root / 'artifacts/storage_governance/3638523009'
        self.state_file = self.state_root / 'admission_state_v100.json'
        self.stop_path = self.state_root / 'stop_623ce0c0_0d25a3d7.json'
        self.checkpoint54_path = self.root / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0054/recovery_ledger_v100.json'
        self.checkpoint55_path = self.root / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0055/recovery_ledger_v100.json'
        self.disposition_dir = self.state_root / 'failed_continuation_dispositions'
        self.disposition_path = self.disposition_dir / ('sustain103_0055_2023-06-08_' + recovery.ATTEMPT_ID + '.json')
        self.terminal_dir = self.root / 'artifacts/current_run/terminal_output'
        self.owned_root = self.root / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0055'
        self.owned54 = self.root / 'artifacts/historical_recovery/stage02_to_stage13_v100/g536/sustain103_0054'
        self.renewal_path = self.state_root / 'permit_renewals/sustain103_a8375546b0cb4b1ba570b099c33abd65.json'
        source_rel = 'tools/workflow/historical_replay/continuous_production_recovery_v103.py'
        self.source_rel = source_rel
        source_bytes = Path(v103.__file__).read_bytes()
        (self.root / source_rel).parent.mkdir(parents=True, exist_ok=True)
        (self.root / source_rel).write_bytes(source_bytes)
        source_sha = hashlib.sha256(source_bytes).hexdigest()
        pins = {source_rel: source_sha}
        policy_sha = 'fixture-policy'
        now = int(time.time())

        self.receipts = {}
        checkpoint_dates = {}
        for index, date in enumerate(('2023-05-26', '2023-05-30', '2023-05-31',
                                      '2023-06-01', '2023-06-02', '2023-06-05',
                                      '2023-06-06', '2023-06-07')):
            if date in ('2023-06-06', '2023-06-07'):
                bundle = self.owned54 / 'accepted' / date / ('attempt_' + str(index))
                bundle.mkdir(parents=True)
                receipt_path = bundle / 'acceptance_receipt.json'
                receipt_path.write_text(json.dumps({'date': date, 'fixture': True}), encoding='utf-8')
                receipt_sha = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
                self.receipts[date] = receipt_sha
            else:
                bundle = self.owned54 / 'accepted' / date / ('attempt_' + str(index))
                receipt_sha = recovery.digest({'date': date, 'fixture': True})
            checkpoint_dates[date] = {'state': 'COMPLETE_ACCEPTED',
                                      'receipt_sha256': receipt_sha, 'bundle': str(bundle)}
        self.checkpoint = {'generation': 8, 'dates': checkpoint_dates}
        self.checkpoint54_path.parent.mkdir(parents=True, exist_ok=True)
        self._write(self.checkpoint54_path, self.checkpoint)

        permit = {
            'run_id': 'capacity_capped_v100_sustain103_0055', 'scope': 'BOUNDED_BATCH',
            'dates': [recovery.DATE], 'expires_epoch': now + 7200,
            'max_attempts': 1, 'retry_dates': [], 'known_writers': True,
            'retained_cap': recovery.batch_api.RETAINED_CAP,
            'phase_caps': recovery.batch_api.PHASE_CAPS,
            'date_caps': {recovery.DATE: recovery.batch_api.DATE_CAP},
            'policy_sha256': policy_sha,
            'manifest_sha256': v103.batch.base.MANIFEST_SHA,
            'call_inputs_sha256': v103.batch.base.CALLS_SHA,
            'controller_sha256': recovery.batch_api.sha(Path(v103.__file__)),
        }
        self.permit = permit
        child_plan = {'batch_id': recovery.BATCH_ID, 'dates': [recovery.DATE],
                      'source_pins': pins, 'permit': permit,
                      'permit_sha256': recovery.digest(permit),
                      'owned_root': str(self.owned_root), 'limit': 1,
                      'whole_history_authorized': False}
        parent_plan = {'run_id': 'sustain103', 'max_dates': 1,
                       'dates': [recovery.DATE], 'batch_size': 1,
                       'manifest_sha256': v103.batch.base.MANIFEST_SHA,
                       'call_inputs_sha256': v103.batch.base.CALLS_SHA,
                       'policy_sha256': policy_sha, 'source_pins': pins,
                       'whole_history_authorized': False}
        self.parent_plan = parent_plan
        self.child_plan = child_plan
        self.parent = {
            'phase': 'FAILED_BLOCKED', 'plan': parent_plan,
            'plan_sha256': recovery.digest(parent_plan),
            'active_batch': str(self.batch_path), 'completed': {
                '2023-06-06': {'receipt_sha256': self.receipts['2023-06-06']},
                '2023-06-07': {'receipt_sha256': self.receipts['2023-06-07']},
            }, 'blockers': [{'classification': 'RenewalBlocked',
                             'detail': 'BATCH_MANIFEST_PATH_MISMATCH'}],
            'batches': [], 'elapsed_seconds': 0.0,
        }
        self.child = {
            'phase': 'FAILED_BLOCKED', 'plan': child_plan,
            'plan_sha256': recovery.digest(child_plan), 'lease': recovery.LEASE_ID,
            'active_date': recovery.DATE, 'selected_dates': [recovery.DATE],
            'completed': {}, 'blockers': [],
            'failure': {'type': 'RenewalBlocked', 'detail': 'BATCH_MANIFEST_PATH_MISMATCH'},
        }
        self.batch54 = {
            'phase': 'COMPLETE',
            'plan_sha256': '9fef88b3579e2219465eef6e1db1d9c56214afc87433baeb331441826e9e2edc',
            'completed': {
                date: {'receipt_sha256': self.receipts[date]}
                for date in ('2023-06-06', '2023-06-07')
            },
        }
        self.lease = {
            'run_id': permit['run_id'], 'status': 'FAILED_BLOCKED', 'active_date': None,
            'owner': {'pid': 2147483647, 'start': 134369466558008481},
            'permit': permit, 'permit_sha256': recovery.digest(permit),
            'owned_root': str(self.owned_root), 'workers': [], 'artifacts': {},
            'directory_claims': {}, 'publication': None, 'accounting': {},
            'accepted_dates': {}, 'allocated_bytes': 0, 'retained_bytes': 0,
            'peak_cap': 12 * 1024**3, 'stop_remaining': 64 * 1024**2,
            'dates': {recovery.DATE: {'state': 'FAILED_BLOCKED', 'attempts': 1,
                'attempt_id': recovery.ATTEMPT_ID, 'start_allocated': 0}},
            'error': {'detail': 'BATCH_MANIFEST_PATH_MISMATCH',
                      'gate': recovery.batch_api.GATE},
        }
        self.stop = {'status': 'FAILED_BLOCKED', 'run_id': permit['run_id'],
                     'owner': copy.deepcopy(self.lease['owner']),
                     'reason': {'detail': 'BATCH_MANIFEST_PATH_MISMATCH',
                                'gate': recovery.batch_api.GATE}}
        self.state = {'generation': 1, 'policy_sha256': policy_sha,
                      'leases': {recovery.LEASE_ID: self.lease}}
        self._write(self.parent_path, {'manifest': self.parent,
                                       'sha256': recovery.digest(self.parent)})
        self._write(self.batch_path, {'manifest': self.child,
                                      'sha256': recovery.digest(self.child)})
        self._write(self.batch54_path, {'manifest': self.batch54,
                                        'sha256': recovery.digest(self.batch54)})
        self._write(self.stop_path, self.stop)
        self._save_state()
        self.authorized_by = 'test-operator-02011715'
        self.governance = FixtureGovernance(self.state_root, self.state_file, policy_sha)
        self._pin_scope()

    @staticmethod
    def _write(path, value):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(recovery.canonical(value), encoding='utf-8')

    def _save_state(self):
        self._write(self.state_file, {'state': self.state,
                                      'sha256': recovery.digest(self.state)})

    def _pin_scope(self):
        pairs = {
            'ROOT': self.root,
            'OUT': self.out,
            'PARENT_MANIFEST': self.parent_path,
            'BATCH_MANIFEST': self.batch_path,
            'BATCH54_MANIFEST': self.batch54_path,
            'STATE_ROOT': self.state_root,
            'STATE_FILE': self.state_file,
            'STOP_PATH': self.stop_path,
            'CHECKPOINT54': self.checkpoint54_path,
            'CHECKPOINT55': self.checkpoint55_path,
            'DISPOSITION_DIR': self.disposition_dir,
            'DISPOSITION_PATH': self.disposition_path,
            'TERMINAL_DIR': self.terminal_dir,
        }
        strings = {
            'PARENT_PLAN_SHA': self.parent['plan_sha256'],
            'BATCH_PLAN_SHA': self.child['plan_sha256'],
            'PARENT_FAILED_DIGEST': recovery.digest(self.parent),
            'BATCH_FAILED_DIGEST': recovery.digest(self.child),
            'LEASE_FAILED_DIGEST': recovery.digest(self.lease),
            'BATCH54_DIGEST': recovery.digest(self.batch54),
            'CHECKPOINT54_DIGEST': recovery.digest(self.checkpoint),
            'STOP_SHA256': recovery.file_sha(self.stop_path),
            'JUNE6_RECEIPT': self.receipts['2023-06-06'],
            'JUNE7_RECEIPT': self.receipts['2023-06-07'],
            'SOURCE_COUNT': 1,
        }
        self.scope_config = {**{k: str(v) for k, v in pairs.items()}, **strings}
        self.patch = patch.multiple(recovery, **pairs, **strings)
        self.patch.start()

    def close(self):
        self.patch.stop()

    def apply(self, *, inject=lambda _: None, owner_identity=lambda _pid: None):
        return recovery.execute_disposition(self.governance,
            authorized_by=self.authorized_by, owner_identity=owner_identity,
            inject=inject)

    def repin_mutated_failure(self):
        self.child['plan_sha256'] = recovery.digest(self.child['plan'])
        self.lease['permit'] = copy.deepcopy(self.child['plan']['permit'])
        self.lease['permit_sha256'] = recovery.digest(self.lease['permit'])
        self._write(self.batch_path, {'manifest': self.child,
                                      'sha256': recovery.digest(self.child)})
        self._write(self.state_file, {'state': self.state,
                                      'sha256': recovery.digest(self.state)})
        recovery.BATCH_PLAN_SHA = self.child['plan_sha256']
        recovery.BATCH_FAILED_DIGEST = recovery.digest(self.child)
        recovery.LEASE_FAILED_DIGEST = recovery.digest(self.lease)
        self.governance.state = copy.deepcopy(self.state)

    def integration_config(self):
        return {
            'root': str(self.root), 'scope': self.scope_config,
            'state_root': str(self.state_root), 'state_file': str(self.state_file),
            'policy_sha': 'fixture-policy', 'out': str(self.out),
            'continuation_out': str(self.out / 'continuations'),
            'parent_path': str(self.parent_path), 'batch_path': str(self.batch_path),
            'batch54_path': str(self.batch54_path),
            'disposition_sha256': recovery.read_json(self.disposition_path)['sha256'],
            'run_path': str(self.parent_path), 'plan_sha256': recovery.PARENT_PLAN_SHA,
            'batch_plan_sha256': recovery.BATCH_PLAN_SHA,
            'lease_id': recovery.LEASE_ID, 'attempt_id': recovery.ATTEMPT_ID,
        }


class PreWorkerDispositionTests(unittest.TestCase):
    def fixture(self):
        f = Fixture()
        self.addCleanup(f.close)
        return f

    def test_exact_same_attempt_disposition_and_idempotence(self):
        f = self.fixture()
        protected = {str(p): recovery.file_sha(p) for p in
                     (f.batch54_path, f.checkpoint54_path, f.stop_path,
                     Path(f.checkpoint['dates']['2023-06-06']['bundle']) / 'acceptance_receipt.json',
                     Path(f.checkpoint['dates']['2023-06-07']['bundle']) / 'acceptance_receipt.json')}
        result = f.apply()
        receipt_sha = result['receipt_sha256']
        self.assertTrue(result['is_ready'])
        self.assertEqual(f.governance.state['leases'][recovery.LEASE_ID]['status'], 'RUNNING')
        self.assertEqual(f.governance.state['leases'][recovery.LEASE_ID]['active_date'], recovery.DATE)
        attempt = f.governance.state['leases'][recovery.LEASE_ID]['dates'][recovery.DATE]
        self.assertEqual((attempt['attempt_id'], attempt['attempts'], attempt['state']),
                         (recovery.ATTEMPT_ID, 1, 'RUNNING'))
        self.assertEqual(f.governance.state['leases'][recovery.LEASE_ID]['permit']['max_attempts'], 1)
        self.assertEqual(f.governance.state['leases'][recovery.LEASE_ID]['permit']['retry_dates'], [])
        parent = recovery._read_manifest(f.parent_path)
        child = recovery._read_manifest(f.batch_path)
        self.assertEqual(parent['phase'], 'RUNNING')
        self.assertEqual(parent['plan_sha256'], recovery.PARENT_PLAN_SHA)
        self.assertEqual(child['phase'], 'RUNNING')
        self.assertEqual(child['plan_sha256'], recovery.BATCH_PLAN_SHA)
        self.assertEqual(child['completed'], {})
        body = recovery._verify_receipt(recovery.read_json(f.disposition_path),
                                        expected_sha=receipt_sha)
        self.assertFalse(body['authorization']['sustained_production_authorized'])
        self.assertFalse(body['permit_authority']['batch0054_renewal_used'])
        self.assertEqual(body['permit_authority']['run_id'], f.permit['run_id'])
        self.assertEqual(body['permit_authority']['permit_sha256'], recovery.digest(f.permit))
        self.assertEqual(protected, {p: recovery.file_sha(Path(p)) for p in protected})
        self.assertFalse(f.checkpoint55_path.exists())
        repeated = f.apply()
        self.assertEqual(repeated['receipt_sha256'], receipt_sha)
        self.assertEqual(repeated['attempt_count'], 1)

    def test_interruption_boundaries_are_idempotently_reconciled(self):
        for boundary in ('after_receipt_temp', 'after_receipt_publish',
                         'after_lease_promotion', 'after_batch_stage',
                         'after_batch_promotion', 'after_parent_stage',
                         'after_parent_promotion'):
            with self.subTest(boundary=boundary):
                f = self.fixture()
                class InjectedInterruption(RuntimeError):
                    pass
                def interrupt(point):
                    if point == boundary:
                        raise InjectedInterruption(point)
                with self.assertRaises(InjectedInterruption):
                    f.apply(inject=interrupt)
                result = f.apply()
                self.assertTrue(result['is_ready'])
                self.assertEqual(recovery._read_manifest(f.parent_path)['phase'], 'RUNNING')
                self.assertEqual(recovery._read_manifest(f.batch_path)['phase'], 'RUNNING')
                self.assertEqual(f.governance.snapshot()['leases'][recovery.LEASE_ID]['status'], 'RUNNING')
                self.assertEqual(f.governance.snapshot()['leases'][recovery.LEASE_ID]['dates'][recovery.DATE]['attempts'], 1)
                f.close()

    def test_wrong_lease_plan_attempt_and_missing_authorization_rejected(self):
        f = self.fixture()
        common = {'authorized': True, 'authorized_by': f.authorized_by,
            'run_path': f.parent_path, 'batch_path': f.batch_path,
            'plan_sha256': recovery.PARENT_PLAN_SHA,
            'batch_plan_sha256': recovery.BATCH_PLAN_SHA,
            'lease_id': recovery.LEASE_ID, 'attempt_id': recovery.ATTEMPT_ID,
            'failed_parent_sha256': recovery.PARENT_FAILED_DIGEST}
        for change, expected in (({'lease_id': 'wrong'}, 'LEASE_ARGUMENT_MISMATCH'),
                                 ({'plan_sha256': '0' * 64}, 'PARENT_PLAN_ARGUMENT_MISMATCH'),
                                 ({'attempt_id': 'wrong'}, 'ATTEMPT_ARGUMENT_MISMATCH'),
                                 ({'authorized': False}, 'EXPLICIT_PREWORKER_DISPOSITION_AUTHORIZATION_REQUIRED')):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(recovery.RecoveryBlocked, expected):
                    recovery.apply_live(**{**common, **change})
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'SUSTAINED_PRODUCTION_AUTHORIZATION_REQUIRED'):
            recovery.resume_live(authorized_sustained=False, run_path=f.parent_path,
                batch_path=f.batch_path, plan_sha256=recovery.PARENT_PLAN_SHA,
                lease_id=recovery.LEASE_ID, attempt_id=recovery.ATTEMPT_ID,
                disposition_sha256='0' * 64)
        self.assertFalse(f.disposition_path.exists())

    def test_live_and_pid_reuse_owner_rejected(self):
        for observed in ({'pid': 2147483647, 'start': 134369466558008481},
                         {'pid': 2147483647, 'start': 999}):
            with self.subTest(observed=observed):
                f = self.fixture()
                with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                            'LIVE_OR_REUSED_CONTROLLER_OWNER'):
                    f.apply(owner_identity=lambda _pid, value=observed: value)
                self.assertFalse(f.disposition_path.exists())
                self.assertEqual(f.lease['status'], 'FAILED_BLOCKED')
                f.close()

    def test_corrupt_stop_receipt_and_protected_acceptance_fail_closed(self):
        f = self.fixture()
        f.stop_path.write_text('{"corrupt":true}', encoding='utf-8')
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'ORIGINAL_STOP_RECORD_CHANGED'):
            f.apply()
        f.close()

        f = self.fixture()
        f.apply()
        receipt = recovery.read_json(f.disposition_path)
        receipt['sha256'] = '0' * 64
        f._write(f.disposition_path, receipt)
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'DISPOSITION_RECEIPT_CORRUPT'):
            f.apply()
        f.close()

        f = self.fixture()
        f.apply()
        receipt_path = Path(f.checkpoint['dates']['2023-06-07']['bundle']) / 'acceptance_receipt.json'
        receipt_path.write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'ACCEPTED_PHYSICAL_RECEIPT_CHANGED'):
            f.apply()
        f.close()

    def test_permit_expiry_and_batch0054_renewal_cannot_authorize_batch0055(self):
        f = self.fixture()
        f.child['plan']['permit']['expires_epoch'] = int(time.time()) - 1
        f.repin_mutated_failure()
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'BATCH0055_PERMIT_INVALID_OR_EXPIRED'):
            f.apply()
        f.close()

        f = self.fixture()
        # Simulate passing the old 0054 renewal in place of the new batch permit.
        old_renewal = {'lease_id': 'a8375546b0cb4b1ba570b099c33abd65',
                       'run_id': 'capacity_capped_v100_sustain103_0054',
                       'authorized_dates': ['2023-06-06', '2023-06-07'],
                       'authorization': 'EXPLICIT_OPERATOR_RENEWAL'}
        f.renewal_path.parent.mkdir(parents=True, exist_ok=True)
        f._write(f.renewal_path, old_renewal)
        before = recovery.file_sha(f.renewal_path)
        f.child['plan']['permit'] = old_renewal
        f.child['plan']['permit_sha256'] = recovery.digest(old_renewal)
        f.repin_mutated_failure()
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'BATCH0055_PERMIT_INVALID_OR_EXPIRED'):
            f.apply()
        self.assertEqual(recovery.file_sha(f.renewal_path), before)
        self.assertFalse(f.disposition_path.exists())
        f.close()

    def test_capacity_source_binding_and_physical_output_rejections(self):
        f = self.fixture()
        f.governance.free = 1
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'CURRENT_CAPACITY_DENIED'):
            f.apply()
        self.assertFalse(f.disposition_path.exists())
        f.close()

        f = self.fixture()
        (f.root / f.source_rel).write_text('changed source binding', encoding='utf-8')
        with self.assertRaisesRegex(recovery.RecoveryBlocked, 'SOURCE_BINDING_CHANGED'):
            f.apply()
        self.assertFalse(f.disposition_path.exists())
        f.close()

        f = self.fixture()
        attempt_root = f.owned_root / '.work' / recovery.DATE / recovery.ATTEMPT_ID
        attempt_root.mkdir(parents=True)
        with self.assertRaisesRegex(recovery.RecoveryBlocked,
                                    'JUNE08_SCRATCH_OR_PUBLICATION_PRESENT'):
            f.apply()
        self.assertFalse(f.disposition_path.exists())
        f.close()

    def test_direct_script_imports_and_help_without_pythonpath(self):
        python = ROOT / '.venv/Scripts/python.exe'
        result = subprocess.run([str(python), '-B', str(Path(recovery.__file__)), '--help'],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
            env={k: v for k, v in os.environ.items() if k.upper() != 'PYTHONPATH'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--apply-disposition', result.stdout)
        self.assertIn('--resume-after-disposition', result.stdout)

    def test_windows_powershell_v103_controller_and_batch0055_worker_chain(self):
        f = self.fixture()
        result = f.apply()
        self.assertTrue(result['is_ready'])
        config_path = f.root / 'chain_config.json'
        config = f.integration_config()
        f._write(config_path, config)
        python = ROOT / '.venv/Scripts/python.exe'
        test_driver = Path(__file__).resolve()
        ps = shutil.which('powershell.exe') or shutil.which('powershell')
        self.assertIsNotNone(ps, 'Windows PowerShell is required for this subprocess boundary test')
        q = lambda value: "'" + str(value).replace("'", "''") + "'"
        command = ('& ' + q(python) + ' -B ' + q(test_driver) +
            ' --chain-fixture ' + q(config_path) +
            ' --resume-after-disposition --authorize-sustained' +
            ' --run ' + q(f.parent_path) +
            ' --batch ' + q(f.batch_path) +
            ' --plan-sha256 ' + q(recovery.PARENT_PLAN_SHA) +
            ' --lease ' + q(recovery.LEASE_ID) +
            ' --attempt-id ' + q(recovery.ATTEMPT_ID) +
            ' --disposition-sha256 ' + q(config['disposition_sha256']) +
            '; exit $LASTEXITCODE')
        completed = subprocess.run([ps, '-NoProfile', '-NonInteractive', '-Command', command],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(completed.returncode, 0, completed.stdout + '\n' + completed.stderr)
        self.assertTrue((f.root / 'controller_terminal.json').is_file(),
                        completed.stdout + '\n' + completed.stderr)
        launch = json.loads((f.root / 'worker_launcher_argv.json').read_text(encoding='utf-8'))
        boundary = json.loads((f.root / 'worker_boundary.json').read_text(encoding='utf-8'))
        self.assertEqual(launch['batch'], str(f.batch_path.resolve()))
        self.assertEqual(launch['lease'], recovery.LEASE_ID)
        self.assertEqual(launch['date'], recovery.DATE)
        self.assertNotIn('--renewal', launch['argv'])
        self.assertEqual(boundary['batch'], str(f.batch_path.resolve()))
        self.assertEqual(boundary['lease'], recovery.LEASE_ID)
        self.assertEqual(boundary['date'], recovery.DATE)
        self.assertTrue(boundary['batch_worker_admission_reached'])
        self.assertFalse(boundary['worker_registered'])
        self.assertFalse(boundary['historical_reconstruction_executed'])
        self.assertFalse((f.owned_root / '.work' / recovery.DATE).exists())
        self.assertFalse(f.checkpoint55_path.exists())


def _apply_scope(config):
    scope = config['scope']
    path_keys = {'ROOT', 'OUT', 'PARENT_MANIFEST', 'BATCH_MANIFEST', 'BATCH54_MANIFEST',
                 'STATE_ROOT', 'STATE_FILE', 'STOP_PATH', 'CHECKPOINT54', 'CHECKPOINT55',
                 'DISPOSITION_DIR', 'DISPOSITION_PATH', 'TERMINAL_DIR'}
    for key, value in scope.items():
        setattr(recovery, key, Path(value) if key in path_keys else value)


def _powershell_chain_fixture(config_path, argv):
    config_path = Path(config_path).resolve()
    config = json.loads(config_path.read_text(encoding='utf-8'))
    fixture_root = Path(config['root']).resolve()
    if not fixture_root.is_relative_to(ROOT / '.isolated'):
        raise RuntimeError('fixture path is outside .isolated')
    _apply_scope(config)
    v103.batch.OUT = Path(config['out'])
    v103.continuation.OUT = Path(config['continuation_out'])
    v103.batch.state_governance = lambda: FixtureGovernance(
        config['state_root'], config['state_file'], config['policy_sha'])
    v103.batch.qualification = lambda _date: None
    def fixture_terminal(state):
        (fixture_root / 'controller_terminal.json').write_text(json.dumps({
            'phase': state.get('phase'), 'blockers': state.get('blockers'),
            'active_batch': state.get('active_batch'), 'completed': sorted(state.get('completed', {})),
        }), encoding='utf-8')
        return 0
    v103.continuation.terminal = fixture_terminal

    real_popen = subprocess.Popen
    def fixture_popen(command, **kwargs):
        command = [str(part) for part in command]
        if len(command) < 3 or Path(command[2]).resolve() != Path(v103.__file__).resolve():
            return real_popen(command, **kwargs)
        batch_value = command[command.index('--batch') + 1]
        lease_value = command[command.index('--lease') + 1]
        date_value = command[command.index('--date') + 1]
        if (Path(batch_value).resolve() != Path(config['batch_path']).resolve() or
                lease_value != recovery.LEASE_ID or date_value != recovery.DATE):
            raise RuntimeError('v103 worker launcher forwarded an incorrect identity')
        (fixture_root / 'worker_launcher_argv.json').write_text(json.dumps({
            'argv': command, 'batch': batch_value, 'lease': lease_value, 'date': date_value,
        }), encoding='utf-8')
        child = command[:2] + [str(Path(__file__).resolve()), '--worker-fixture', str(config_path)] + command[3:]
        return real_popen(child, **kwargs)
    subprocess.Popen = fixture_popen
    try:
        return recovery.main(argv)
    finally:
        subprocess.Popen = real_popen


def _worker_chain_fixture(config_path, argv):
    config_path = Path(config_path).resolve()
    config = json.loads(config_path.read_text(encoding='utf-8'))
    fixture_root = Path(config['root']).resolve()
    if not fixture_root.is_relative_to(ROOT / '.isolated'):
        raise RuntimeError('worker fixture path is outside .isolated')
    v103.batch.OUT = Path(config['out'])
    v103.batch.ProductionVolumeGovernance = lambda state_root: FixtureGovernance(
        state_root, config['state_file'], config['policy_sha'], child=True)
    v103.batch.verify_predecessor = lambda: None
    old_argv = sys.argv
    try:
        worker_args = argv
        sys.argv = [str(Path(v103.__file__)), *worker_args]
        try:
            return v103.batch.main()
        except WorkerBoundary:
            parsed = {key: worker_args[worker_args.index(key) + 1]
                      for key in ('--batch', '--state', '--lease', '--date')}
            boundary = {
                'batch': str(Path(parsed['--batch']).resolve()),
                'lease': parsed['--lease'], 'date': parsed['--date'],
                'batch_worker_admission_reached': True,
                'worker_registered': False,
                'historical_reconstruction_executed': False,
            }
            (fixture_root / 'worker_boundary.json').write_text(json.dumps(boundary), encoding='utf-8')
            print('BATCH_WORKER_RESULT ' + json.dumps({'fixture_boundary': True,
                'historical_reconstruction_executed': False}), flush=True)
            return 0
    finally:
        sys.argv = old_argv


if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == '--chain-fixture':
        raise SystemExit(_powershell_chain_fixture(sys.argv[2], sys.argv[3:]))
    if len(sys.argv) >= 3 and sys.argv[1] == '--worker-fixture':
        raise SystemExit(_worker_chain_fixture(sys.argv[2], sys.argv[3:]))
    unittest.main()
