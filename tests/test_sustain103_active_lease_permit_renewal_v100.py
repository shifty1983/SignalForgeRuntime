from __future__ import annotations

import copy
from contextlib import ExitStack, nullcontext
import importlib.util
import json
import subprocess
import sys
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / 'tools/workflow/historical_replay/renew_sustained_active_lease_permit_v100.py'
spec = importlib.util.spec_from_file_location('sustain103_renewal', MODULE_PATH)
renewal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renewal)


def fixture():
    pins = {'source.py': 'a' * 64}
    permit = {'run_id': 'capacity_capped_v100_sustain103_0054',
              'expires_epoch': 90, 'dates': ['2023-05-26', '2023-05-30', '2023-05-31']}
    child_plan = {'source_pins': pins, 'permit': permit,
                  'permit_sha256': renewal.digest(permit),
                  'dates': permit['dates'], 'whole_history_authorized': False}
    batch = {'phase': 'RUNNING', 'active_date': '2023-05-30',
             'lease': renewal.LEASE_ID, 'plan': child_plan,
             'selected_dates': permit['dates'], 'whole_history_authorized': False,
             'plan_sha256': renewal.digest(child_plan)}
    parent_plan = {'source_pins': pins}
    parent = {'phase': 'RUNNING', 'active_batch': str(renewal.BATCH_MANIFEST),
              'plan_sha256': renewal.digest(parent_plan), 'plan': parent_plan}
    lease = {'run_id': permit['run_id'], 'status': 'RUNNING', 'active_date': '2023-05-30',
             'permit': copy.deepcopy(permit), 'permit_sha256': renewal.digest(permit),
             'owned_root': 'test-root',
             'dates': {'2023-05-26': {'state': 'COMPLETE_ACCEPTED'},
                       '2023-05-30': {'state': 'RUNNING', 'attempt_id': renewal.ATTEMPT_ID}},
             'publication': {'date': '2023-05-30', 'state': 'PUBLISHED',
                             'receipt_sha256': renewal.EXPECTED_RECEIPT},
             'accounting': {'2023-05-30': {'checkpoint_generation': 2,
                                           'receipt_sha256': renewal.EXPECTED_RECEIPT}},
             'owner': {'pid': 10, 'start': 100}, 'workers': []}
    state = {'leases': {renewal.LEASE_ID: lease}, '_observed_free_bytes': 1000,
             '_observed_required_bytes': 900}
    ledger = {'generation': 2, 'dates': {'2023-05-30': {'state': 'COMPLETE_ACCEPTED',
              'receipt_sha256': renewal.EXPECTED_RECEIPT}}}
    return parent, batch, state, ledger


class PermitRenewalTests(unittest.TestCase):
    def setUp(self):
        self.parent, self.batch, self.state, self.ledger = fixture()
        self.parent_sha_patcher = patch.object(renewal, 'PARENT_PLAN_SHA', self.parent['plan_sha256'])
        self.parent_sha_patcher.start()
        self.addCleanup(self.parent_sha_patcher.stop)
        self.lease = self.state['leases'][renewal.LEASE_ID]
        self.pins = {'source.py': 'a' * 64}
        self.patcher = patch.object(renewal, '_verify_source_bindings',
                                    return_value=(renewal.digest(self.pins), self.pins))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.payload = renewal.build_renewal(parent=self.parent, batch=self.batch,
            state=self.state, ledger=self.ledger, now_epoch=100,
            renewed_expires_epoch=1000, authorized_by='operator')

    def test_wrong_lease_rejected(self):
        bad = copy.deepcopy(self.batch)
        bad['lease'] = 'f' * 32
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'BATCH_LEASE_MISMATCH'):
            renewal.build_renewal(parent=self.parent, batch=bad, state=self.state,
                ledger=self.ledger, now_epoch=100, renewed_expires_epoch=1000,
                authorized_by='operator')

    def test_wrong_parent_plan_rejected(self):
        bad = copy.deepcopy(self.parent)
        bad['plan_sha256'] = '0' * 64
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'PARENT_PLAN_MISMATCH'):
            renewal.build_renewal(parent=bad, batch=self.batch, state=self.state,
                ledger=self.ledger, now_epoch=100, renewed_expires_epoch=1000,
                authorized_by='operator')

    def test_corrupted_original_permit_rejected(self):
        self.lease['permit_sha256'] = '0' * 64
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'LIVE_PERMIT_DIGEST_MISMATCH'):
            renewal.build_renewal(parent=self.parent, batch=self.batch, state=self.state,
                ledger=self.ledger, now_epoch=100, renewed_expires_epoch=1000,
                authorized_by='operator')

    def test_expired_renewal_rejected(self):
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'RENEWAL_EXPIRED'):
            renewal.verify_live_binding(self.payload, parent=self.parent, batch=self.batch,
                lease=self.lease, ledger=self.ledger, now_epoch=1000,
                expected_sha=renewal.digest(self.payload))

    def test_live_concurrent_owner_or_worker_rejected(self):
        alive = lambda pid: {'pid': pid, 'start': 100} if pid == 10 else None
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'CONTROLLER_STILL_OWNED'):
            renewal.assert_lease_quiescent(self.lease, alive)
        dead_owner = copy.deepcopy(self.lease)
        dead_owner['workers'] = [{'pid': 11, 'start': 200}]
        owner_dead_worker_live = lambda pid: {'pid': pid, 'start': 200} if pid == 11 else None
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'WORKER_STILL_OWNED'):
            renewal.assert_lease_quiescent(dead_owner, owner_dead_worker_live)

    def test_stale_owner_and_reused_pid_are_distinguished(self):
        stale = {'owner': {'pid': 2147483647, 'start': 1}, 'workers': []}
        renewal.assert_lease_quiescent(stale, lambda pid: None, worker=True, parent_pid=2)
        current = {'pid': 10, 'start': 100}
        reused = {'owner': {'pid': 10, 'start': 99}, 'workers': []}
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'CONTROLLER_STILL_OWNED'):
            renewal.assert_lease_quiescent(reused, lambda pid: current, worker=True, parent_pid=10)

    def test_worker_uses_direct_interpreter_parent_identity(self):
        from signalforge.runtime.storage_governance_v100 import process_identity
        owner = process_identity()
        child = (
            "import json,os,sys; sys.path[:0]=[r'" + str(ROOT) + "',r'" + str(ROOT / 'src') + "']; "
            "from tools.workflow.historical_replay.renew_sustained_active_lease_permit_v100 "
            "import assert_lease_quiescent; from tools.workflow.historical_replay "
            "import continuous_production_recovery_v103 as v103; "
            "assert hasattr(v103,'batch'); from signalforge.runtime.storage_governance_v100 "
            "import process_identity; assert_lease_quiescent({'owner':json.loads(sys.argv[1]),'workers':[]}, "
            "process_identity,worker=True,parent_pid=os.getppid()); print('PARENT_IDENTITY_ACCEPTED')"
        )
        worker_python = getattr(sys, '_base_executable', None) or sys.executable
        result = subprocess.run([worker_python, '-B', '-c', child, json.dumps(owner)],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('PARENT_IDENTITY_ACCEPTED', result.stdout)

    def test_single_operator_blocks_concurrent_entry_and_recovers_after_exit(self):
        from tools.workflow.historical_replay import continuous_production_recovery_v100 as continuation
        lock_target = ROOT / 'tests' / ('.sustain103_lock_' + uuid.uuid4().hex + '.json')
        lock_file = lock_target.with_suffix('.lock')
        worker_python = getattr(sys, '_base_executable', None) or sys.executable
        try:
            code = (
                "import sys; sys.path[:0]=[r'" + str(ROOT) + "',r'" + str(ROOT / 'src') + "']; "
                "from pathlib import Path; from tools.workflow.historical_replay.continuous_production_recovery_v100 "
                "import single_operator; "
                "\ntry:\n with single_operator(Path(sys.argv[1])): print('UNEXPECTED_ACQUIRE')"
                "\nexcept OSError: print('LOCK_HELD')"
            )
            with continuation.single_operator(lock_target):
                blocked = subprocess.run([worker_python, '-B', '-c', code, str(lock_target)],
                    capture_output=True, text=True, check=False)
            self.assertEqual(blocked.returncode, 0, blocked.stderr)
            self.assertIn('LOCK_HELD', blocked.stdout)

            crash = (
                "import os,sys; sys.path[:0]=[r'" + str(ROOT) + "',r'" + str(ROOT / 'src') + "']; "
                "from pathlib import Path; from tools.workflow.historical_replay.continuous_production_recovery_v100 "
                "import single_operator; "
                "\nwith single_operator(Path(sys.argv[1])): os._exit(0)"
            )
            interrupted = subprocess.run([worker_python, '-B', '-c', crash, str(lock_target)],
                capture_output=True, text=True, check=False)
            self.assertEqual(interrupted.returncode, 0, interrupted.stderr)
            with continuation.single_operator(lock_target):
                pass
        finally:
            lock_file.unlink(missing_ok=True)

    def test_published_date_resume_validates_without_reconstruction(self):
        from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as batch
        date = renewal.ACTIVE_DATE
        lease = 'fixture-lease'
        receipt = renewal.EXPECTED_RECEIPT
        accepted = Path(__file__).resolve()

        class Life:
            ledger = accepted
            def __init__(self):
                self.validated = []
                self.replayed = []
                self.cleaned = []
            def validate_receipt(self, path, actual_date):
                self.validated.append((str(path), actual_date))
            def resume_publication(self, actual_date):
                self.replayed.append(actual_date)
            def cleanup(self, artifacts):
                self.cleaned.append(list(artifacts))

        class Governance:
            def __init__(self):
                self.finished = []
                self.row = {'publication': {'state': 'PUBLISHED', 'date': date,
                    'accepted': str(accepted), 'receipt_sha256': receipt},
                    'artifacts': {}, 'accounting': {date: {'receipt_sha256': receipt}}}
            def snapshot(self):
                return {'leases': {lease: self.row}}
            def finish_date(self, actual_lease, actual_date):
                self.finished.append((actual_lease, actual_date))

        class Controller:
            def __init__(self):
                self.g = Governance()
                self.lifecycle = Life()
            def life(self, actual_lease, actual_date):
                return self.lifecycle

        controller = Controller()
        checkpoint = {'generation': 2, 'dates': {date: {'state': 'COMPLETE_ACCEPTED',
            'receipt_sha256': receipt}}}
        with patch.object(batch, 'read', return_value=checkpoint):
            batch.BatchController.resume_published(controller, lease, date)
        self.assertEqual(controller.lifecycle.validated, [(str(accepted), date)])
        self.assertEqual(controller.lifecycle.replayed, [])
        self.assertEqual(controller.lifecycle.cleaned, [[]])
        self.assertEqual(controller.g.finished, [(lease, date)])

    def test_interrupted_publication_preserves_pending_and_retry_is_idempotent(self):
        target = ROOT / 'tests' / ('.renewal_atomic_' + uuid.uuid4().hex + '.json')
        try:
            def interrupt(phase):
                if phase == 'AFTER_DURABLE_TEMP':
                    raise RuntimeError('simulated interruption')
            with self.assertRaisesRegex(RuntimeError, 'simulated interruption'):
                renewal.atomic_issue(target, self.payload, inject=interrupt)
            self.assertFalse(target.exists())
            pending = list(target.parent.glob(target.name + '.pending.*'))
            self.assertEqual(len(pending), 1)
            expected = renewal.digest(self.payload)
            self.assertEqual(renewal.atomic_issue(target, self.payload), expected)
            self.assertEqual(renewal.atomic_issue(target, self.payload), expected)
            self.assertEqual(renewal.verify_envelope(renewal.read_json(target)), self.payload)
        finally:
            target.unlink(missing_ok=True)
            for pending in target.parent.glob(target.name + '.pending.*'):
                pending.unlink(missing_ok=True)

    def test_interruption_after_publish_reuses_the_published_renewal(self):
        target = ROOT / 'tests' / ('.renewal_published_' + uuid.uuid4().hex + '.json')
        try:
            def interrupt(phase):
                if phase == 'AFTER_IMMUTABLE_PUBLISH':
                    raise RuntimeError('simulated post-publish interruption')
            with self.assertRaisesRegex(RuntimeError, 'post-publish interruption'):
                renewal.atomic_issue(target, self.payload, inject=interrupt)
            expected = renewal.digest(self.payload)
            self.assertEqual(renewal.atomic_issue(target, self.payload), expected)
            self.assertEqual(renewal.verify_envelope(renewal.read_json(target)), self.payload)
        finally:
            target.unlink(missing_ok=True)
            for pending in target.parent.glob(target.name + '.pending.*'):
                pending.unlink(missing_ok=True)

    def test_expired_permit_guard_requires_valid_renewal(self):
        original = lambda condition, reason: self.assertTrue(condition, reason)
        active = {**self.payload, 'renewed_expires_epoch': int(time.time()) + 1000}
        guarded = renewal._renewal_require(original, active)
        guarded(False, 'PERMIT_EXPIRED')
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'RENEWAL_NOT_AUTHORIZED'):
            renewal._renewal_require(original, {**active, 'renewed_expires_epoch': 99})(
                False, 'PERMIT_EXPIRED')
        with self.assertRaisesRegex(AssertionError, 'UNRELATED_GUARD'):
            guarded(False, 'UNRELATED_GUARD')

    def test_corrupted_envelope_rejected(self):
        bad = renewal.envelope(self.payload)
        bad['renewal']['lease_id'] = 'f' * 32
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'RENEWAL_ENVELOPE_CORRUPT'):
            renewal.verify_envelope(bad)

    def test_resume_renewed_cli_integration_valid_and_rejections(self):
        """Exercise CLI -> _resume with the production validation path and isolated records."""
        from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
        from signalforge.runtime import storage_governance_v100 as gov
        from signalforge.runtime import storage_governed_extent_writer_v100 as extent
        from signalforge.runtime import storage_atomic_promotion_v100 as promo100
        from signalforge.runtime import storage_atomic_promotion_v101 as promo101
        from tools.workflow.historical_replay import storage_governed_publication_boundaries_v100 as publication

        parent, batch, state, ledger = fixture()
        now = int(time.time())
        issued = renewal.build_renewal(parent=parent, batch=batch, state=state, ledger=ledger,
            now_epoch=now, renewed_expires_epoch=now + 3600, authorized_by='operator')
        renewal_path = renewal.RENEWAL_DIR / ('sustain103_' + renewal.LEASE_ID + '.json')
        parent_path = renewal.PARENT_MANIFEST
        modules = (v103.batch, gov, extent, promo100, promo101, publication)
        saved_advance = v103.continuation.advance
        saved_terminal = v103.continuation.terminal
        saved_load_manifest = v103.continuation.b.load_manifest
        saved_governance = v103.batch.state_governance
        saved_single_operator = v103.continuation.single_operator

        def invoke(body, *, authorize=True, plan_sha=None):
            advance_calls = []
            envelope_value = renewal.envelope(body)
            with ExitStack() as stack:
                stack.enter_context(patch.object(renewal, 'PARENT_PLAN_SHA', parent['plan_sha256']))
                for module in modules:
                    stack.enter_context(patch.object(module, 'require', module.require))
                stack.enter_context(patch.object(extent.ExtentWriter, '__init__', extent.ExtentWriter.__init__))
                stack.enter_context(patch.object(extent.ProductionVolumeGovernance, '_capacity',
                                                 extent.ProductionVolumeGovernance._capacity))
                stack.enter_context(patch.object(v103.batch, 'fresh_worker', v103.batch.fresh_worker))
                stack.enter_context(patch.object(v103.continuation, 'advance',
                    lambda *args, **kwargs: advance_calls.append((args, kwargs))))
                stack.enter_context(patch.object(v103.continuation, 'terminal', lambda state: {'ok': True}))
                stack.enter_context(patch.object(v103.continuation.b, 'load_manifest', lambda path: parent))
                stack.enter_context(patch.object(v103.batch, 'state_governance', lambda: object()))
                stack.enter_context(patch.object(v103.continuation, 'single_operator',
                                                 lambda path: nullcontext()))
                stack.enter_context(patch.object(renewal, '_load_live',
                    lambda **kwargs: (parent, batch, state, ledger, object())))
                stack.enter_context(patch.object(renewal, 'read_json', lambda path: envelope_value))
                stack.enter_context(patch.object(renewal, 'write_terminal', lambda result: None))
                args = ['--resume-renewed', '--run', str(parent_path), '--plan-sha256',
                        plan_sha or parent['plan_sha256'], '--lease', renewal.LEASE_ID,
                        '--renewal', str(renewal_path),
                        '--renewal-sha256', renewal.digest(body)]
                if authorize:
                    args.append('--authorize-sustained')
                result = renewal.main(args)
            return result, advance_calls

        result, calls = invoke(issued)
        self.assertEqual(result, 0)
        self.assertEqual(len(calls), 1)

        expired = copy.deepcopy(issued)
        expired['renewed_expires_epoch'] = int(time.time()) - 1
        expired.pop('renewal_id')
        expired['renewal_id'] = renewal.digest(expired)
        result, calls = invoke(expired)
        self.assertEqual(result, 1)
        self.assertEqual(calls, [])

        wrong_lease = copy.deepcopy(issued)
        wrong_lease['lease_id'] = 'f' * 32
        wrong_lease.pop('renewal_id')
        wrong_lease['renewal_id'] = renewal.digest(wrong_lease)
        result, calls = invoke(wrong_lease)
        self.assertEqual(result, 1)
        self.assertEqual(calls, [])

        result, calls = invoke(issued, plan_sha='0' * 64)
        self.assertEqual(result, 1)
        self.assertEqual(calls, [])

        result, calls = invoke(issued, authorize=False)
        self.assertEqual(result, 1)
        self.assertEqual(calls, [])

        self.assertIs(v103.continuation.advance, saved_advance)
        self.assertIs(v103.continuation.terminal, saved_terminal)
        self.assertIs(v103.continuation.b.load_manifest, saved_load_manifest)
        self.assertIs(v103.batch.state_governance, saved_governance)
        self.assertIs(v103.continuation.single_operator, saved_single_operator)


if __name__ == '__main__':
    unittest.main()
