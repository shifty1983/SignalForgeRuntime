from __future__ import annotations

from contextlib import contextmanager
import copy
import importlib.util
import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / 'tools/workflow/historical_replay/sustain103_failed_attempt_disposition_v100.py'
spec = importlib.util.spec_from_file_location('sustain103_disposition', MODULE_PATH)
disposition = importlib.util.module_from_spec(spec)
spec.loader.exec_module(disposition)
sys.modules['tools.workflow.historical_replay.sustain103_failed_attempt_disposition_v100'] = disposition


class FakeGovernance:
    def __init__(self, lease):
        self.state = {'leases': {disposition.LEASE_ID: copy.deepcopy(lease)}}

    @contextmanager
    def transaction(self):
        yield self.state

    def _free(self):
        return 10**12

    def _required(self, state):
        return 10**9


def fixture():
    parent = {'phase': 'FAILED_BLOCKED', 'blockers': [{'classification': 'RenewalBlocked'}],
              'plan_sha256': disposition.PARENT_PLAN_SHA}
    batch = {'phase': 'FAILED_BLOCKED', 'active_date': disposition.DATE,
             'failure': {'detail': 'RenewalBlocked:CONTROLLER_STILL_OWNED'}}
    lease = {'status': 'FAILED_BLOCKED', 'active_date': None, 'error': {'failed': True},
             'owner': {'pid': 99, 'start': 100}, 'workers': [],
             'dates': {disposition.DATE: {'state': 'FAILED_BLOCKED', 'attempts': 1,
                       'attempt_id': disposition.ATTEMPT_ID, 'start_allocated': 10},
                       '2023-05-30': {'state': 'COMPLETE_ACCEPTED', 'attempts': 1,
                       'attempt_id': 'accepted-attempt'}},
             'accounting': {'2023-05-30': {'checkpoint_generation': 2,
                           'receipt_sha256': disposition.renewal.EXPECTED_RECEIPT}}}
    body = {'format': disposition.FORMAT, 'lease_id': disposition.LEASE_ID,
            'plan_sha256': disposition.PARENT_PLAN_SHA, 'attempt_id': disposition.ATTEMPT_ID,
            'failed_lease_sha256': disposition.renewal.digest(lease)}
    body['disposition_id'] = disposition.renewal.digest({
        'format': body['format'], 'lease_id': body['lease_id'],
        'plan_sha256': body['plan_sha256'], 'attempt_id': body['attempt_id'],
        'failed_lease_sha256': body['failed_lease_sha256']})
    return parent, batch, lease, body


class FailedAttemptDispositionTests(unittest.TestCase):
    def test_direct_script_bootstrap_imports_without_pythonpath(self):
        env = os.environ.copy()
        env.pop('PYTHONPATH', None)
        completed = subprocess.run(
            [sys.executable, '-B', str(MODULE_PATH), '--help'],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn('--attempt-id', completed.stdout)

    def test_wrong_lease_and_plan_rejected(self):
        with self.assertRaisesRegex(disposition.renewal.RenewalBlocked, 'LEASE_ARGUMENT_MISMATCH'):
            disposition.validate_authorization(authorized=True, authorized_by='operator',
                plan_sha256=disposition.PARENT_PLAN_SHA, lease_id='f' * 32,
                attempt_id=disposition.ATTEMPT_ID)
        with self.assertRaisesRegex(disposition.renewal.RenewalBlocked, 'PARENT_PLAN_ARGUMENT_MISMATCH'):
            disposition.validate_authorization(authorized=True, authorized_by='operator',
                plan_sha256='0' * 64, lease_id=disposition.LEASE_ID,
                attempt_id=disposition.ATTEMPT_ID)

    def test_live_owner_rejected_and_stale_owner_allowed(self):
        lease = {'owner': {'pid': 99, 'start': 100}, 'workers': []}
        with self.assertRaisesRegex(disposition.renewal.RenewalBlocked, 'FAILED_OWNER_STILL_ACTIVE'):
            disposition.require_stale_owner(lease,
                process_identity=lambda pid: {'pid': pid, 'start': 100})
        self.assertTrue(disposition.require_stale_owner(lease, process_identity=lambda pid: None))

    def test_corrupt_disposition_evidence_rejected(self):
        _, _, _, body = fixture()
        with self.assertRaisesRegex(disposition.renewal.RenewalBlocked, 'DISPOSITION_EVIDENCE_CORRUPT'):
            disposition.verify_envelope({'disposition': body, 'sha256': '0' * 64})

    def test_unauthorized_execution_rejected(self):
        with self.assertRaisesRegex(disposition.renewal.RenewalBlocked,
                                    'EXPLICIT_DISPOSITION_AUTHORIZATION_REQUIRED'):
            disposition.validate_authorization(authorized=False, authorized_by='operator',
                plan_sha256=disposition.PARENT_PLAN_SHA, lease_id=disposition.LEASE_ID,
                attempt_id=disposition.ATTEMPT_ID)

    def test_resume_renewed_starts_same_dispositioned_attempt_once(self):
        class FakeGovernance:
            policy = SimpleNamespace(sha256='policy')
            def __init__(self): self.reconciled = []
            def resume_reconcile(self, lease_id, **kwargs): self.reconciled.append((lease_id, kwargs))

        gov = FakeGovernance()
        controller = SimpleNamespace(g=gov, path=ROOT / 'run_manifest.json')
        lease = {'status': 'RUNNING', 'active_date': disposition.DATE,
                 'owner': {'pid': 99, 'start': 100}, 'workers': [],
                 'owned_root': str(ROOT / 'artifacts/current_run/nonexistent_disposition_test'),
                 'dates': {disposition.DATE: {'state': 'RUNNING', 'attempts': 1,
                           'attempt_id': disposition.ATTEMPT_ID}}}
        started = []
        runner = lambda *args: started.append(args)
        with patch.object(disposition, 'verify_active_disposition', return_value={}):
            with patch.object(disposition.renewal, 'validated_batch_path', return_value=controller.path):
                result = disposition.renewal.start_dispositioned_unstarted_worker(
                    controller, lease, lease_id=disposition.LEASE_ID, resume=True,
                    worker_runner=runner, manifest_sha256='manifest')
        self.assertTrue(result)
        self.assertEqual(len(gov.reconciled), 1)
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0][2], disposition.DATE)
        with patch.object(disposition, 'verify_active_disposition', return_value={}):
            with self.assertRaisesRegex(disposition.renewal.RenewalBlocked,
                                        'DISPOSITIONED_ATTEMPT_REQUIRES_RESUME'):
                disposition.renewal.start_dispositioned_unstarted_worker(
                    controller, lease, lease_id=disposition.LEASE_ID, resume=False,
                    worker_runner=runner, manifest_sha256='manifest')

    def test_existing_partial_scratch_is_never_restarted(self):
        class FakeGovernance:
            policy = SimpleNamespace(sha256='policy')
            def resume_reconcile(self, *args, **kwargs): self.fail_if_called = True

        gov = FakeGovernance()
        controller = SimpleNamespace(g=gov, path=ROOT / 'run_manifest.json')
        lease = {'status': 'RUNNING', 'active_date': disposition.DATE,
                 'owner': {'pid': 99, 'start': 100}, 'workers': [],
                 'owned_root': str(ROOT),
                 'dates': {disposition.DATE: {'state': 'RUNNING', 'attempts': 1,
                           'attempt_id': disposition.ATTEMPT_ID}}}
        started = []
        runner = lambda *args: started.append(args)
        exists = lambda path: path.name == disposition.ATTEMPT_ID
        with patch.object(disposition, 'verify_active_disposition', return_value={}), \
             patch.object(Path, 'exists', exists):
            result = disposition.renewal.start_dispositioned_unstarted_worker(
                controller, lease, lease_id=disposition.LEASE_ID, resume=True,
                worker_runner=runner, manifest_sha256='manifest')
        self.assertFalse(result)
        self.assertEqual(started, [])

    def test_interrupted_disposition_resumes_idempotently(self):
        parent, batch, lease, body = fixture()
        original_may30 = copy.deepcopy(lease['dates']['2023-05-30'])
        gov = FakeGovernance(lease)
        docs = {'parent': {'manifest': parent, 'sha256': disposition.renewal.digest(parent)},
                'batch': {'manifest': batch, 'sha256': disposition.renewal.digest(batch)}}
        paths = {'parent': Path('parent.json'), 'batch': Path('batch.json')}
        def read_manifest(path):
            return copy.deepcopy(docs[path.stem])
        def write_manifest(path, value):
            docs[path.stem] = {'manifest': copy.deepcopy(value),
                               'sha256': disposition.renewal.digest(value)}

            def interrupt(stage):
                if stage == 'after_lease':
                    raise RuntimeError('simulated interruption')

            with self.assertRaisesRegex(RuntimeError, 'simulated interruption'):
                disposition._apply_body(body, 'a' * 64, governance=gov,
                    parent_path=paths['parent'], batch_path=paths['batch'], inject=interrupt,
                    read_manifest=read_manifest, write_manifest=write_manifest)
            self.assertEqual(gov.state['leases'][disposition.LEASE_ID]['status'], 'RUNNING')
            result = disposition._apply_body(body, 'a' * 64, governance=gov,
                parent_path=paths['parent'], batch_path=paths['batch'],
                read_manifest=read_manifest, write_manifest=write_manifest)
            self.assertEqual(result['attempt_limit_changed'], False)
            restored = gov.state['leases'][disposition.LEASE_ID]
            self.assertEqual(restored['active_date'], disposition.DATE)
            self.assertEqual(restored['dates'][disposition.DATE]['state'], 'RUNNING')
            self.assertEqual(restored['dates'][disposition.DATE]['attempts'], 1)
            self.assertEqual(restored['dates'][disposition.DATE]['attempt_id'], disposition.ATTEMPT_ID)
            self.assertEqual(restored['dates']['2023-05-30'], original_may30)
            self.assertEqual(restored['accounting']['2023-05-30']['checkpoint_generation'], 2)
            self.assertEqual(docs['parent']['manifest']['phase'], 'RUNNING')
            self.assertEqual(docs['batch']['manifest']['phase'], 'RUNNING')

            before = copy.deepcopy(gov.state)
            again = disposition._apply_body(body, 'a' * 64, governance=gov,
                parent_path=paths['parent'], batch_path=paths['batch'],
                read_manifest=read_manifest, write_manifest=write_manifest)
            self.assertEqual(again, result)
            self.assertEqual(gov.state, before)


if __name__ == '__main__':
    unittest.main()
