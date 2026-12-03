from __future__ import annotations

from contextlib import contextmanager, nullcontext
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
MODULE_PATH = ROOT / 'tools/workflow/historical_replay/sustain103_batch0056_sustained_permit_renewal_v100.py'
spec = importlib.util.spec_from_file_location('sustain103_batch0056_sustained_renewal', MODULE_PATH)
renewal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(renewal)


@contextmanager
def fixture_dir(prefix):
    root = ROOT / '.isolated'
    root.mkdir(exist_ok=True)
    path = root / (prefix + uuid.uuid4().hex[:12])
    path.mkdir()
    try:
        yield path
    finally:
        try:
            shutil.rmtree(path)
        except PermissionError:
            pass


def fixture(path):
    import tools.workflow.historical_replay.sustain103_june26_reader_recovery_v100 as recovery
    pins = {f'source/{i:02}.py': f'{i + 1:064x}' for i in range(73)}
    pins_sha = renewal.digest(pins)
    receipts = {}
    cp_dates = {}
    lease_dates = {}
    accounting = {}
    completed = {}
    for date in renewal.ACCEPTED_PREFIX:
        raw = ('receipt:' + date).encode()
        sha = hashlib.sha256(raw).hexdigest()
        bundle = path / 'accepted' / date
        bundle.mkdir(parents=True)
        (bundle / 'acceptance_receipt.json').write_bytes(raw)
        receipts[date] = sha
        cp_dates[date] = {'state': 'COMPLETE_ACCEPTED', 'receipt_sha256': sha,
                          'bundle': str(bundle)}
        lease_dates[date] = {'state': 'COMPLETE_ACCEPTED', 'attempts': 1,
                             'attempt_id': 'accepted-' + date}
        accounting[date] = {'receipt_sha256': sha}
        completed[date] = {'receipt_sha256': sha}
    permit = {'scope': 'BOUNDED_BATCH', 'run_id': renewal.RUN_ID,
              'dates': list(renewal.BATCH_DATES), 'expires_epoch': 100,
              'max_attempts': 1, 'retry_dates': []}
    permit_sha = renewal.digest(permit)
    owned_root = str(path / 'owned')
    parent_plan = {'source_pins': pins, 'dates': list(renewal.BATCH_DATES),
                   'whole_history_authorized': False}
    parent_sha = renewal.digest(parent_plan)
    batch_plan = {'batch_id': renewal.BATCH_ID, 'dates': list(renewal.BATCH_DATES),
                  'owned_root': owned_root, 'permit': permit, 'permit_sha256': permit_sha,
                  'source_pins': pins, 'whole_history_authorized': False}
    batch_sha = renewal.digest(batch_plan)
    parent_path = path / 'run_manifest.json'
    batch_path = path / 'batch_manifest.json'
    cp = {'generation': 3, 'dates': cp_dates}
    checkpoint_path = path / 'checkpoint.json'
    checkpoint_path.write_text(json.dumps(cp, sort_keys=True), encoding='utf-8')
    stop_path = path / 'stop.json'
    stop_path.write_text('{}', encoding='utf-8')
    lease = {'lease_id': renewal.LEASE_ID, 'run_id': renewal.RUN_ID,
             'owned_root': owned_root, 'status': 'BETWEEN_DATES', 'active_date': None,
             'permit': permit, 'permit_sha256': permit_sha, 'dates': lease_dates,
             'accounting': accounting, 'owner': {'pid': 99999998, 'start': 1}, 'workers': []}
    batch = {'phase': 'RUNNING', 'active_date': None, 'lease': renewal.LEASE_ID,
             'plan': batch_plan, 'plan_sha256': batch_sha,
             'selected_dates': list(renewal.BATCH_DATES), 'completed': completed,
             'whole_history_authorized': False}
    parent = {'phase': 'RUNNING', 'active_batch': str(batch_path),
              'plan': parent_plan, 'plan_sha256': parent_sha}
    parent_path.write_text(json.dumps({'manifest': parent,
                                       'sha256': renewal.digest(parent)}, sort_keys=True),
                           encoding='utf-8')
    batch_path.write_text(json.dumps({'manifest': batch,
                                      'sha256': renewal.digest(batch)}, sort_keys=True),
                          encoding='utf-8')
    context = {'parent': parent, 'batch': batch, 'lease': lease,
               'state': {'leases': {renewal.LEASE_ID: lease}}, 'checkpoint': cp}
    return (context, pins_sha, receipts, parent_path, batch_path, checkpoint_path,
            stop_path, recovery)


class Batch0056SustainedPermitRenewalTests(unittest.TestCase):
    def setUp(self):
        self.dir_ctx = fixture_dir('sustain103_0056_sustained_')
        self.root = self.dir_ctx.__enter__()
        (self.context, pins_sha, receipts, self.parent_path, self.batch_path,
         self.checkpoint_path, self.stop_path, self.recovery) = fixture(self.root)
        self.receipts = receipts
        self.pins = self.context['parent']['plan']['source_pins']
        batch_sha = self.context['batch']['plan_sha256']
        permit_sha = self.context['lease']['permit_sha256']
        patchers = [
            patch.object(renewal, 'PARENT_PLAN_SHA', self.context['parent']['plan_sha256']),
            patch.object(renewal, 'BATCH_PLAN_SHA', batch_sha),
            patch.object(renewal, 'ORIGINAL_PERMIT_SHA256', permit_sha),
            patch.object(renewal, 'ORIGINAL_PERMIT_EXPIRY', 100),
            patch.object(renewal, 'SOURCE_BINDINGS_SHA256', pins_sha),
            patch.object(renewal, 'ACCEPTED_RECEIPTS', receipts),
            patch.object(renewal, 'RENEWAL_PATH', self.root / 'permit_renewal.json'),
            patch.object(renewal, 'TERMINAL_DIR', self.root / 'terminal'),
            patch.object(renewal, '_source_bindings', return_value=(pins_sha, self.pins)),
        ]
        import tools.workflow.historical_replay.sustain103_batch0056_publication_permit_renewal_v100 as pub
        self.pub_module = pub
        patchers.extend([
            patch.object(pub, 'capacity_evidence', return_value={
                'free_bytes': 1000, 'required_bytes': 900,
                'hard_floor_bytes': 700, 'reserve_bytes': 100}),
            patch.object(self.recovery, 'PARENT_MANIFEST', self.parent_path),
            patch.object(self.recovery, 'BATCH_MANIFEST', self.batch_path),
            patch.object(self.recovery, 'CHECKPOINT', self.checkpoint_path),
            patch.object(self.recovery, 'STOP_PATH', self.stop_path),
        ])
        from signalforge.runtime import storage_governance_v100 as gov
        self.real_process_identity = gov.process_identity
        patchers.append(patch.object(gov, 'process_identity', return_value=None))
        self.patchers = patchers
        for item in self.patchers:
            item.start()
            self.addCleanup(item.stop)
        self.body = renewal.build_renewal(context=self.context, now_epoch=200,
            renewed_expires_epoch=1000, authorized_by='operator-test')
        self.record = renewal.envelope(self.body)

    def tearDown(self):
        self.dir_ctx.__exit__(None, None, None)

    def test_renewal_authorizes_only_remaining_dates_with_fixed_attempt_policy(self):
        self.assertEqual(self.body['authorized_dates'], list(renewal.BATCH_DATES[3:]))
        self.assertEqual(self.body['scope'], 'SUSTAINED_BATCH_CONTINUATION')
        self.assertEqual(self.body['authorization'], {
            'permit_renewal_authorized': True,
            'publication_recovery_authorized': False,
            'sustained_production_authorized': True})
        self.assertEqual(self.body['attempt_policy'], {'max_attempts': 1, 'retry_dates': []})
        self.assertTrue(renewal.verify_live_renewal(self.record, context=self.context,
            now_epoch=200, expected_sha=self.record['sha256']))

    def test_wrong_lease_batch_parent_plan_permit_or_source_binding_rejected(self):
        changed = copy.deepcopy(self.context); changed['batch']['lease'] = 'f' * 32
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'BATCH0056_PLAN_BINDING_CHANGED'):
            renewal.build_renewal(context=changed, now_epoch=200,
                                  renewed_expires_epoch=1000, authorized_by='op')
        changed = copy.deepcopy(self.context); changed['parent']['plan']['dates'].append('2099-01-01')
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'PARENT_CONTINUATION_BINDING_CHANGED'):
            renewal.build_renewal(context=changed, now_epoch=200,
                                  renewed_expires_epoch=1000, authorized_by='op')
        changed = copy.deepcopy(self.context); changed['lease']['permit_sha256'] = '0' * 64
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'ACTIVE_LEASE_OR_PERMIT_BINDING_CHANGED'):
            renewal.build_renewal(context=changed, now_epoch=200,
                                  renewed_expires_epoch=1000, authorized_by='op')
        with patch.object(renewal, '_source_bindings', return_value=('f' * 64, self.pins)):
            with self.assertRaisesRegex(renewal.RenewalBlocked, 'SOURCE_BINDING_COUNT_CHANGED'):
                renewal.build_renewal(context=self.context, now_epoch=200,
                                      renewed_expires_epoch=1000, authorized_by='op')

    def test_publication_only_and_batch0054_renewals_rejected(self):
        for scope in ('PUBLICATION_RECOVERY_ONLY', 'BATCH0054_SUSTAINED'):
            altered = dict(self.body, scope=scope)
            altered['renewal_id'] = renewal.digest({k: v for k, v in altered.items()
                                                     if k != 'renewal_id'})
            with self.assertRaisesRegex(renewal.RenewalBlocked,
                                        'RENEWAL_SCOPE_OR_AUTHORITY_CHANGED'):
                renewal.verify_live_renewal(renewal.envelope(altered), context=self.context,
                    now_epoch=200)

    def test_corrupt_envelope_expired_renewal_and_wrong_checkpoint_rejected(self):
        corrupt = dict(self.record); corrupt['sha256'] = 'f' * 64
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'RENEWAL_ENVELOPE_CORRUPT'):
            renewal.verify_live_renewal(corrupt, context=self.context, now_epoch=200)
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'RENEWAL_EXPIRED_OR_WINDOW_INVALID'):
            renewal.verify_live_renewal(self.record, context=self.context, now_epoch=1000)
        changed = copy.deepcopy(self.context)
        changed['checkpoint']['dates']['2023-06-26']['receipt_sha256'] = '0' * 64
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'ACCEPTED_DATE_EVIDENCE_CHANGED'):
            renewal.verify_live_renewal(self.record, context=changed, now_epoch=200)

    def test_attempt_limit_retry_policy_and_pre_reserved_date_rejected(self):
        changed = copy.deepcopy(self.context)
        changed['lease']['permit']['max_attempts'] = 2
        changed['lease']['permit_sha256'] = renewal.digest(changed['lease']['permit'])
        changed['batch']['plan']['permit'] = copy.deepcopy(changed['lease']['permit'])
        changed['batch']['plan']['permit_sha256'] = changed['lease']['permit_sha256']
        changed['batch']['plan_sha256'] = renewal.digest(changed['batch']['plan'])
        with patch.object(renewal, 'BATCH_PLAN_SHA', changed['batch']['plan_sha256']), \
             patch.object(renewal, 'ORIGINAL_PERMIT_SHA256', changed['lease']['permit_sha256']):
            with self.assertRaisesRegex(renewal.RenewalBlocked, 'ACTIVE_LEASE_OR_PERMIT_BINDING_CHANGED'):
                renewal.build_renewal(context=changed, now_epoch=200,
                                      renewed_expires_epoch=1000, authorized_by='op')
        changed = copy.deepcopy(self.context)
        changed['lease']['dates']['2023-06-27'] = {'state': 'RUNNING', 'attempts': 1,
                                                    'attempt_id': 'reserved-attempt'}
        changed['lease']['active_date'] = '2023-06-27'
        changed['batch']['active_date'] = '2023-06-27'
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'ACTIVE_DATE_OUTSIDE_RENEWAL_SCOPE|UNACCEPTED_ATTEMPT_ALREADY_RESERVED'):
            renewal.build_renewal(context=changed, now_epoch=200,
                                  renewed_expires_epoch=1000, authorized_by='op')

    def test_live_owner_and_worker_conflict_rejected(self):
        from signalforge.runtime import storage_governance_v100 as gov
        with patch.object(gov, 'process_identity', return_value={'pid': 99999998, 'start': 1}):
            with self.assertRaisesRegex(renewal.RenewalBlocked, 'CONTROLLER_STILL_OWNED'):
                renewal.build_renewal(context=self.context, now_epoch=200,
                                      renewed_expires_epoch=1000, authorized_by='op')
        changed = copy.deepcopy(self.context)
        changed['lease']['workers'] = [{'pid': 99999997}]
        with patch.object(gov, 'process_identity', side_effect=lambda pid: {'pid': pid} if pid == 99999997 else None):
            with self.assertRaisesRegex(renewal.RenewalBlocked, 'WORKER_STILL_OWNED'):
                renewal.build_renewal(context=changed, now_epoch=200,
                                      renewed_expires_epoch=1000, authorized_by='op')

    def test_worker_owner_identity_requires_exact_reported_parent_and_process_start(self):
        identity = {'pid': 99999998, 'start': 123}
        renewal._verify_worker_parent_identity(identity, identity['pid'],
            lambda pid: identity if pid == identity['pid'] else None)
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'CONTROLLER_STILL_OWNED'):
            renewal._verify_worker_parent_identity(identity, identity['pid'] + 1,
                lambda _pid: identity)
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'CONTROLLER_STILL_OWNED'):
            renewal._verify_worker_parent_identity(identity, identity['pid'],
                lambda _pid: {'pid': identity['pid'], 'start': 124})

    def test_insufficient_capacity_and_storage_floor_rejected(self):
        with patch.object(self.pub_module, 'capacity_evidence', side_effect=
                          renewal.RenewalBlocked('CURRENT_CAPACITY_DENIED')):
            with self.assertRaisesRegex(renewal.RenewalBlocked, 'CURRENT_CAPACITY_DENIED'):
                renewal.build_renewal(context=self.context, now_epoch=200,
                                      renewed_expires_epoch=1000, authorized_by='op')

    def test_valid_prefix_progress_is_append_only_and_accepted_dates_are_not_authorized(self):
        body = self.body
        date = '2023-06-27'
        raw = b'accepted after renewal'
        sha = hashlib.sha256(raw).hexdigest()
        bundle = self.root / 'accepted' / date
        bundle.mkdir()
        (bundle / 'acceptance_receipt.json').write_bytes(raw)
        self.context['checkpoint']['generation'] = 4
        self.context['checkpoint']['dates'][date] = {
            'state': 'COMPLETE_ACCEPTED', 'receipt_sha256': sha, 'bundle': str(bundle)}
        self.context['lease']['dates'][date] = {
            'state': 'COMPLETE_ACCEPTED', 'attempts': 1, 'attempt_id': 'attempt-27'}
        self.context['lease']['accounting'][date] = {'receipt_sha256': sha}
        self.context['batch']['completed'][date] = {'receipt_sha256': sha}
        cp_path = self.checkpoint_path
        cp_path.write_text(json.dumps(self.context['checkpoint'], sort_keys=True), encoding='utf-8')
        self.assertTrue(renewal.verify_live_renewal(self.record, context=self.context,
            now_epoch=200, expected_sha=self.record['sha256']))
        self.assertNotIn(date, body['accepted_receipts'])

    def test_expiry_override_requires_exact_batch_scope_and_does_not_leak(self):
        guarded = renewal._expiry_require(lambda ok, reason: (_ for _ in ()).throw(
            RuntimeError(reason)) if not ok else None)
        scope = {'lease_id': renewal.LEASE_ID,
                 'batch_path': str(self.batch_path.resolve()),
                 'dates': list(renewal.BATCH_DATES[3:]), 'renewal_id': self.body['renewal_id'],
                 'expires_epoch': int(time.time()) + 1000}
        token = renewal._ACTIVE_SCOPE.set(scope)
        try:
            self.assertIsNone(guarded(False, 'PERMIT_EXPIRED'))
        finally:
            renewal._ACTIVE_SCOPE.reset(token)
        with self.assertRaisesRegex(renewal.RenewalBlocked,
                                    'RENEWAL_NOT_AUTHORIZED_FOR_CURRENT_BATCH'):
            guarded(False, 'PERMIT_EXPIRED')
        token = renewal._ACTIVE_SCOPE.set({**scope, 'lease_id': 'other'})
        try:
            with self.assertRaisesRegex(renewal.RenewalBlocked,
                                        'RENEWAL_NOT_AUTHORIZED_FOR_CURRENT_BATCH'):
                guarded(False, 'PERMIT_EXPIRED')
        finally:
            renewal._ACTIVE_SCOPE.reset(token)

    def test_immutable_sidecar_interruption_idempotence_and_conflict(self):
        from tools.workflow.historical_replay.renew_sustained_active_lease_permit_v100 import atomic_issue
        target = self.root / 'renewal.json'
        def interrupt(phase):
            if phase == 'AFTER_DURABLE_TEMP':
                raise RuntimeError('interrupted')
        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
            atomic_issue(target, self.body, inject=interrupt)
        self.assertFalse(target.exists())
        self.assertEqual(len(list(self.root.glob('renewal.json.pending.*'))), 1)
        sha = atomic_issue(target, self.body)
        self.assertEqual(atomic_issue(target, self.body), sha)
        conflict = dict(self.body, authorized_by='different-operator')
        conflict['renewal_id'] = renewal.digest({k: v for k, v in conflict.items()
                                                  if k != 'renewal_id'})
        with self.assertRaisesRegex(RuntimeError, 'CONFLICTING_RENEWAL_EXISTS'):
            atomic_issue(target, conflict)

    def test_issuer_cli_is_idempotent_and_leaves_original_permit_unchanged(self):
        from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
        original_lease = copy.deepcopy(self.context['lease'])
        context_states = []
        original_context = self.recovery._context
        def transaction_context(state=None):
            context_states.append(state)
            return original_context(state=state)
        now = int(time.time())
        args = ['--issue-renewal', '--authorize-renewal', '--authorized-by',
                'operator-test', '--expires-epoch', str(now + 3600),
                '--parent-plan-sha256', renewal.PARENT_PLAN_SHA,
                '--batch-plan-sha256', renewal.BATCH_PLAN_SHA,
                '--lease', renewal.LEASE_ID]
        class IsolatedGovernance:
            @contextmanager
            def transaction(_self):
                yield self.context['state']

        with patch.object(v103.continuation, 'single_operator',
                          side_effect=lambda _path: nullcontext()), \
             patch.object(v103.batch, 'state_governance', return_value=IsolatedGovernance()), \
             patch.object(self.recovery, '_context', side_effect=transaction_context):
            self.assertEqual(renewal.main(args), 0)
            first = renewal.read_json(renewal.RENEWAL_PATH)
            self.assertEqual(renewal.main(args), 0)
            conflict_operator = list(args)
            conflict_operator[conflict_operator.index('--authorized-by') + 1] = 'different-operator'
            self.assertEqual(renewal.main(conflict_operator), 2)
            conflict_expiry = list(args)
            conflict_expiry[conflict_expiry.index('--expires-epoch') + 1] = str(now + 7200)
            self.assertEqual(renewal.main(conflict_expiry), 2)
        self.assertEqual(len(context_states), 4)
        self.assertTrue(all(state is self.context['state'] for state in context_states))
        self.assertEqual(original_lease['permit'], self.context['lease']['permit'])
        self.assertEqual(first['renewal']['scope'], 'SUSTAINED_BATCH_CONTINUATION')
        self.assertEqual(first['renewal']['authorization']['sustained_production_authorized'], True)
        self.assertEqual(first['renewal']['authorization']['publication_recovery_authorized'], False)
        self.assertIn('CONFLICTING_RENEWAL_EXISTS',
            (renewal.TERMINAL_DIR / 'compact_result.txt').read_text(encoding='utf-8'))

    def test_actual_issuer_cli_rejects_wrong_plan_and_lease_before_transaction(self):
        from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
        now = int(time.time())
        base = ['--issue-renewal', '--authorize-renewal', '--authorized-by', 'operator-test',
                '--expires-epoch', str(now + 3600), '--parent-plan-sha256', renewal.PARENT_PLAN_SHA,
                '--batch-plan-sha256', renewal.BATCH_PLAN_SHA, '--lease', renewal.LEASE_ID]
        cases = [('--parent-plan-sha256', 'f' * 64), ('--lease', 'f' * 32)]
        with patch.object(v103.continuation, 'single_operator',
                          side_effect=lambda _path: nullcontext()), \
             patch.object(v103.batch, 'state_governance', side_effect=AssertionError('transaction must not open')):
            for key, wrong in cases:
                args = list(base)
                args[args.index(key) + 1] = wrong
                self.assertEqual(renewal.main(args), 2)
                self.assertIn('RENEWAL_ARGUMENT_BINDING_MISMATCH',
                    (renewal.TERMINAL_DIR / 'compact_result.txt').read_text(encoding='utf-8'))
        self.assertFalse(renewal.RENEWAL_PATH.exists())

    def test_actual_issuer_rejects_corrupted_existing_sidecar(self):
        from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
        renewal.RENEWAL_PATH.write_text('{"renewal":', encoding='utf-8')
        args = ['--issue-renewal', '--authorize-renewal', '--authorized-by', 'operator-test',
                '--expires-epoch', str(int(time.time()) + 3600),
                '--parent-plan-sha256', renewal.PARENT_PLAN_SHA,
                '--batch-plan-sha256', renewal.BATCH_PLAN_SHA, '--lease', renewal.LEASE_ID]
        class IsolatedGovernance:
            @contextmanager
            def transaction(_self):
                yield self.context['state']
        with patch.object(v103.continuation, 'single_operator',
                          side_effect=lambda _path: nullcontext()), \
             patch.object(v103.batch, 'state_governance', return_value=IsolatedGovernance()):
            self.assertEqual(renewal.main(args), 2)
        self.assertIn('JSONDecodeError',
            (renewal.TERMINAL_DIR / 'compact_result.txt').read_text(encoding='utf-8'))
        self.assertEqual(renewal.RENEWAL_PATH.read_text(encoding='utf-8'), '{"renewal":')

    def test_actual_issuer_transaction_snapshot_interruption_writes_no_sidecar(self):
        from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
        now = int(time.time())
        args = ['--issue-renewal', '--authorize-renewal', '--authorized-by', 'operator-test',
                '--expires-epoch', str(now + 3600),
                '--parent-plan-sha256', renewal.PARENT_PLAN_SHA,
                '--batch-plan-sha256', renewal.BATCH_PLAN_SHA, '--lease', renewal.LEASE_ID]
        class IsolatedGovernance:
            @contextmanager
            def transaction(_self):
                yield self.context['state']
        with patch.object(v103.continuation, 'single_operator',
                          side_effect=lambda _path: nullcontext()), \
             patch.object(v103.batch, 'state_governance', return_value=IsolatedGovernance()), \
             patch.object(self.recovery, '_context', side_effect=RuntimeError('snapshot interrupted')):
            self.assertEqual(renewal.main(args), 2)
        self.assertFalse(renewal.RENEWAL_PATH.exists())
        self.assertIn('snapshot interrupted',
            (renewal.TERMINAL_DIR / 'compact_result.txt').read_text(encoding='utf-8'))

    def test_cli_requires_distinct_renewal_and_continuation_authorizations(self):
        issue_args = ['--issue-renewal', '--authorized-by', 'operator-test',
            '--expires-epoch', str(int(time.time()) + 3600),
            '--parent-plan-sha256', renewal.PARENT_PLAN_SHA,
            '--batch-plan-sha256', renewal.BATCH_PLAN_SHA, '--lease', renewal.LEASE_ID]
        resume_args = ['--resume-renewed', '--run', str(self.parent_path),
            '--plan-sha256', renewal.PARENT_PLAN_SHA,
            '--batch-plan-sha256', renewal.BATCH_PLAN_SHA,
            '--batch', str(self.batch_path), '--lease', renewal.LEASE_ID,
            '--renewal', str(self.root / 'permit_renewal.json'),
            '--renewal-sha256', 'a' * 64]
        with patch.object(renewal, '_live_context', side_effect=AssertionError('must stop before live state')):
            self.assertEqual(renewal.main(issue_args), 2)
            output = (renewal.TERMINAL_DIR / 'compact_result.txt').read_text(encoding='utf-8')
            self.assertIn('EXPLICIT_RENEWAL_AUTHORIZATION_REQUIRED', output)
            self.assertEqual(renewal.main(resume_args), 2)
        self.assertFalse(renewal.RENEWAL_PATH.exists())
        output = (renewal.TERMINAL_DIR / 'compact_result.txt').read_text(encoding='utf-8')
        self.assertIn('EXPLICIT_SUSTAINED_AUTHORIZATION_REQUIRED', output)

    def test_recovery_guide_commands_match_renewal_cli(self):
        guide = (ROOT / 'docs/recovery/sustain103_june26_reader_recovery_v100.md').read_text(
            encoding='utf-8')
        for token in ('--issue-renewal --authorize-renewal --authorized-by $OperatorIdentity',
                      '--resume-renewed --authorize-sustained',
                      '--plan-sha256 $ParentPlanSha256',
                      '--batch-plan-sha256 $BatchPlanSha256',
                      '--renewal-sha256 $RenewalSha256'):
            self.assertIn(token, guide)
        self.assertIn('publication_recovery_authorized` is false', guide)
        self.assertIn('2023-06-27', guide)
        self.assertIn('2023-07-03', guide)

    def test_worker_command_pins_original_batch_path_and_date(self):
        command = renewal.worker_command(self.batch_path, renewal.LEASE_ID,
            '2023-06-27', self.body)
        self.assertEqual(Path(command[0]).resolve(), Path(sys.executable).resolve())
        self.assertEqual(command[command.index('--batch') + 1], str(self.batch_path.resolve()))
        self.assertEqual(command[command.index('--date') + 1], '2023-06-27')
        self.assertEqual(command[command.index('--lease') + 1], renewal.LEASE_ID)
        base_python = getattr(sys, '_base_executable', None)
        if base_python and Path(base_python).resolve() != Path(sys.executable).resolve():
            with self.assertRaisesRegex(renewal.RenewalBlocked,
                                        'WORKER_INTERPRETER_MISMATCH'):
                renewal.worker_command(self.batch_path, renewal.LEASE_ID, '2023-06-27',
                                       self.body, worker_python=base_python)
        with self.assertRaisesRegex(renewal.RenewalBlocked, 'BATCH_MANIFEST_PATH_MISMATCH'):
            renewal.worker_command(self.root / 'wrong_batch.json', renewal.LEASE_ID,
                                   '2023-06-27', self.body, worker_python=sys.executable)

    @unittest.skipUnless(os.name == 'nt', 'Windows process identity contract')
    def test_windows_venv_worker_subprocess_imports_zstandard_and_reports_parent_identity(self):
        command = renewal.worker_command(self.batch_path, renewal.LEASE_ID,
            '2023-06-27', self.body)
        expected_parent = self.real_process_identity()
        probe = (
            'import json,os,sys; sys.path.insert(0,' + repr(str(ROOT / 'src')) + '); '
            'import zstandard; '
            'from signalforge.runtime.storage_governance_v100 import process_identity; '
            'print(json.dumps({"executable":sys.executable,"zstandard":zstandard.__version__,'
            '"parent_pid":os.getppid(),"parent_identity":process_identity(os.getppid())}))'
        )
        child = subprocess.Popen([command[0], '-B', '-c', probe], cwd=ROOT,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8')
        output, _ = child.communicate(timeout=30)
        self.assertEqual(child.returncode, 0, output)
        observed = json.loads(output.strip().splitlines()[-1])
        self.assertEqual(Path(observed['executable']).resolve(), Path(sys.executable).resolve())
        self.assertEqual(observed['zstandard'], '0.25.0')
        reported_parent = observed['parent_identity']
        if reported_parent is not None:
            self.assertEqual(reported_parent['pid'], observed['parent_pid'])
        # Some managed Windows test hosts reparent spawned processes to their
        # supervisor. In that case the persisted controller identity must not
        # be silently accepted as the child-reported parent.
        if observed['parent_pid'] != expected_parent['pid']:
            with self.assertRaisesRegex(renewal.RenewalBlocked, 'CONTROLLER_STILL_OWNED'):
                renewal._verify_worker_parent_identity(expected_parent,
                    observed['parent_pid'], lambda pid: expected_parent
                    if pid == expected_parent['pid'] else None)
        else:
            renewal._verify_worker_parent_identity(expected_parent,
                observed['parent_pid'], self.real_process_identity)

    @unittest.skipUnless(os.name == 'nt', 'Windows base-interpreter failure contract')
    def test_base_interpreter_import_failure_is_preserved_as_renewed_worker_failure(self):
        base_python = getattr(sys, '_base_executable', None)
        if not base_python or Path(base_python).resolve() == Path(sys.executable).resolve():
            self.skipTest('Base interpreter is not distinct from the venv interpreter')
        failed = subprocess.run([base_python, '-B', '-c', 'import zstandard'], cwd=ROOT,
            capture_output=True, text=True, timeout=30)
        self.assertNotEqual(failed.returncode, 0)
        detail = failed.stdout + failed.stderr
        self.assertIn('No module named', detail)
        with self.assertRaisesRegex(renewal.RenewalBlocked,
                                    'RENEWED_WORKER_FAILED:' + str(failed.returncode)):
            renewal.worker_result(failed.returncode, {}, detail[-65536:])

    def test_v103_batch_controller_to_worker_subprocess_boundary_is_exact_and_scoped(self):
        from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
        from signalforge.runtime import storage_governance_v100 as gov
        identity = {'pid': os.getpid(), 'start': 1}
        self.context['lease']['owner'] = identity
        launched = []

        class Child:
            stdout = ['BATCH_WORKER_RESULT {"allocation": 0}\n']
            def wait(self):
                return 0

        class FakeGovernance:
            def __init__(fake_self):
                fake_self.state = self.context['state']
                fake_self.policy = type('Policy', (), {'sha256': 'fixture-policy'})()
            def snapshot(fake_self):
                return fake_self.state
            def resume_reconcile(fake_self, lease, **_kwargs):
                fake_self.state['leases'][lease]['status'] = 'RUNNING'
            def reserve_date(fake_self, lease, date):
                record = fake_self.state['leases'][lease]
                record['status'] = 'RUNNING'; record['active_date'] = date
                record['dates'][date] = {'state': 'RUNNING', 'attempts': 1,
                                         'attempt_id': 'attempt-' + date}
                self.context['batch']['active_date'] = date
            def close_lease(fake_self, lease):
                fake_self.state['leases'][lease]['status'] = 'CLOSED'
            def archive_closed(fake_self, _lease, *, verify_complete):
                self.assertTrue(verify_complete(renewal.LEASE_ID, '2023-06-27'))

        permit = self.context['lease']['permit']
        permit.update({'controller_sha256': renewal.file_sha(Path(v103.__file__)),
                       'retained_cap': v103.batch.RETAINED_CAP,
                       'phase_caps': v103.batch.PHASE_CAPS,
                       'date_caps': {d: v103.batch.DATE_CAP for d in renewal.BATCH_DATES},
                       'batch_inventory': {'fixture': True}})
        self.context['batch']['plan'].update(permit=permit, permit_sha256=renewal.digest(permit))
        self.context['batch']['plan_sha256'] = renewal.digest(self.context['batch']['plan'])
        self.context['batch']['active_date'] = None
        self.context['lease']['permit'] = permit
        self.context['lease']['permit_sha256'] = renewal.digest(permit)
        self.context['batch']['plan']['permit_sha256'] = self.context['lease']['permit_sha256']
        # The controller's own source-pin loop stays empty in this isolated
        # fixture; the renewal path separately checks the pinned 73-entry map.
        self.context['batch']['plan']['source_pins'] = {}
        self.context['batch']['plan_sha256'] = renewal.digest(self.context['batch']['plan'])
        self.enterContext(patch.object(renewal, 'BATCH_PLAN_SHA',
                                       self.context['batch']['plan_sha256']))
        self.enterContext(patch.object(renewal, 'ORIGINAL_PERMIT_SHA256',
                                       self.context['lease']['permit_sha256']))
        live_now = int(time.time())
        body = renewal.build_renewal(context=self.context, now_epoch=live_now,
            renewed_expires_epoch=live_now + 3600, authorized_by='operator-test')
        plan = self.context['batch']['plan']
        controller_manifest = {'plan': plan, 'plan_sha256': self.context['batch']['plan_sha256'],
            'blockers': [], 'phase': 'RUNNING', 'lease': renewal.LEASE_ID,
            'completed': {}, 'active_date': None}
        governance = FakeGovernance()
        delegated = {}
        def original_worker(_governance, lease, date, manifest):
            delegated['args'] = (lease, date, str(manifest))
            return 'standard-v103-worker'
        with patch.object(v103.batch, 'fresh_worker', original_worker), \
             patch.object(v103.batch, 'qualification', lambda _date: None), \
             patch.object(v103.batch, 'capacity_evidence', lambda *_a, **_k: {'fixture': True}), \
             patch.object(renewal, '_live_context', return_value=self.context), \
             patch.object(gov, 'process_identity', return_value=identity), \
             patch.object(renewal.subprocess, 'Popen', side_effect=lambda command, **_kw:
                          (launched.append(command), Child())[1]):
            with renewal.runtime_guards(body):
                controller = v103.batch.BatchController(governance, controller_manifest,
                    self.batch_path, save=lambda _manifest: None)
                def accept_worker(_lease, date, _marker, _proof):
                    receipt = ('fixture-receipt:' + date).encode('utf-8')
                    receipt_sha = hashlib.sha256(receipt).hexdigest()
                    bundle = self.root / 'accepted' / date
                    bundle.mkdir(parents=True, exist_ok=True)
                    (bundle / 'acceptance_receipt.json').write_bytes(receipt)
                    lease = governance.state['leases'][renewal.LEASE_ID]
                    lease['active_date'] = None
                    lease['dates'][date].update(state='COMPLETE_ACCEPTED')
                    lease.setdefault('accounting', {})[date] = {'receipt_sha256': receipt_sha}
                    self.context['batch']['active_date'] = None
                    self.context['batch'].setdefault('completed', {})[date] = {
                        'receipt_sha256': receipt_sha}
                    self.context['checkpoint']['generation'] += 1
                    self.context['checkpoint']['dates'][date] = {
                        'state': 'COMPLETE_ACCEPTED', 'receipt_sha256': receipt_sha,
                        'bundle': str(bundle)}
                controller.verify_complete = lambda _lease, date: {
                    'receipt_sha256': self.context['checkpoint']['dates'][date]['receipt_sha256'],
                    'bundle': str(self.root / 'accepted' / date),
                    'actual_retained_bytes': 1, 'actual_owned_allocated_bytes': 1}
                controller.accept_worker = accept_worker
                result = controller.execute(self.context['batch']['plan_sha256'], resume=True)
                self.assertIsNone(renewal._ACTIVE_SCOPE.get())
                later_path = self.root / 'sustain103_0057' / 'batch_manifest.json'
                later_result = v103.batch.fresh_worker(object(), 'later-batch-lease',
                                                        '2023-07-04', later_path)
        self.assertEqual(result['phase'], 'COMPLETE')
        self.assertEqual(later_result, 'standard-v103-worker')
        self.assertEqual(delegated['args'], ('later-batch-lease', '2023-07-04',
                                             str(later_path)))
        self.assertEqual([command[command.index('--date') + 1] for command in launched],
                         list(renewal.BATCH_DATES[3:]))
        for command in launched:
            self.assertEqual(command[command.index('--batch') + 1], str(self.batch_path.resolve()))
            self.assertEqual(command[command.index('--lease') + 1], renewal.LEASE_ID)
            self.assertEqual(command[command.index('--renewal-sha256') + 1], renewal.digest(body))

    def test_windows_subprocess_cli_rejects_wrong_lease_and_wrong_worker_batch(self):
        env = os.environ.copy(); env.pop('PYTHONPATH', None)
        wrong_lease = subprocess.run([sys.executable, '-B', str(MODULE_PATH),
            '--resume-renewed', '--authorize-sustained', '--run',
            str(ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json'),
            '--plan-sha256', 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c',
            '--batch-plan-sha256', 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903',
            '--batch', str(ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/sustain103_0056/batch_manifest.json'), '--lease', 'f' * 32,
            '--renewal', str(self.root / 'x.json'), '--renewal-sha256', 'f' * 64],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(wrong_lease.returncode, 2, wrong_lease.stdout + wrong_lease.stderr)
        self.assertIn('CONTINUATION_ARGUMENT_BINDING_MISMATCH', wrong_lease.stdout)
        wrong_batch = subprocess.run([sys.executable, '-B', str(MODULE_PATH),
            '--worker', '--batch', str(self.root / 'wrong_batch.json'), '--lease', renewal.LEASE_ID,
            '--date', '2023-06-27', '--renewal', str(self.root / 'x.json'),
            '--renewal-sha256', 'f' * 64], cwd=ROOT, env=env,
            capture_output=True, text=True, timeout=30)
        self.assertEqual(wrong_batch.returncode, 2, wrong_batch.stdout + wrong_batch.stderr)
        self.assertIn('BATCH_MANIFEST_PATH_MISMATCH', wrong_batch.stdout)

    def test_windows_powershell_cli_reaches_guarded_v103_argument_boundary(self):
        powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / \
            'System32/WindowsPowerShell/v1.0/powershell.exe'
        if not powershell.is_file():
            self.skipTest('Windows PowerShell executable unavailable')
        script = str(MODULE_PATH)
        run_path = ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json'
        batch_path = ROOT / 'artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/batches/sustain103_0056/batch_manifest.json'
        command = ("$Python='" + sys.executable + "'; $Adapter='" + script + "'; "
            "$Run='" + str(run_path) + "'; $Batch='" + str(batch_path) + "'; "
            "& $Python -B $Adapter --resume-renewed --authorize-sustained "
            "--run $Run --plan-sha256 b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c "
            "--batch-plan-sha256 a63169aac14ecf4146b7ed6ba2079681d89d652a8b7810740e93abd442903 "
            "--batch $Batch --lease " + ('f' * 32) + " --renewal x.json --renewal-sha256 " + ('f' * 64) + "; "
            "$Code=$LASTEXITCODE; Write-Output ('ADAPTER_EXIT='+$Code); exit 0")
        result = subprocess.run([str(powershell), '-NoProfile', '-Command', command],
            cwd=ROOT, capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('ADAPTER_EXIT=2', result.stdout)
        self.assertIn('CONTINUATION_ARGUMENT_BINDING_MISMATCH', result.stdout)

        # Exercise the real renewal issuance CLI from PowerShell while keeping
        # its three terminal outputs inside an isolated fixture root. The bad
        # lease must be rejected before opening a governance transaction.
        with fixture_dir('sustain103_0056_issuer_cli_') as isolated:
            isolated_script = isolated / 'tools/workflow/historical_replay' / MODULE_PATH.name
            isolated_script.parent.mkdir(parents=True)
            shutil.copyfile(MODULE_PATH, isolated_script)
            command = ("$Python='" + sys.executable + "'; $Adapter='" + str(isolated_script) + "'; "
                "& $Python -B $Adapter --issue-renewal --authorize-renewal "
                "--authorized-by isolated-test-operator --expires-epoch " + str(int(time.time()) + 3600) + " "
                "--parent-plan-sha256 b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c "
                "--batch-plan-sha256 a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903 "
                "--lease " + ('f' * 32) + "; $Code=$LASTEXITCODE; Write-Output ('ISSUER_EXIT='+$Code); exit 0")
            issued = subprocess.run([str(powershell), '-NoProfile', '-Command', command],
                cwd=isolated, capture_output=True, text=True, timeout=45)
            self.assertEqual(issued.returncode, 0, issued.stdout + issued.stderr)
            self.assertIn('ISSUER_EXIT=2', issued.stdout)
            self.assertIn('RENEWAL_ARGUMENT_BINDING_MISMATCH', issued.stdout)
            self.assertTrue((isolated / 'artifacts/current_run/terminal_output/compact_result.txt').is_file())


if __name__ == '__main__':
    unittest.main()
