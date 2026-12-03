"""Isolated native fixtures; never instantiate live governance or run engines."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'src')]
sys.dont_write_bytecode = True
from tools.workflow.historical_replay import recover_nov28_failed_continuation_v100 as recovery
from tools.workflow.historical_replay.production_date_owned_scratch_release_v100 import DateOwnedScratchRecoveryLifecycle
from signalforge.runtime.storage_governance_v100 import canonical, digest, sha, process_identity, RetentionClass as RC

spec = importlib.util.spec_from_file_location('nov28_native_fixtures', ROOT/'tests/test_production_recovery_execution_v100.py')
fixtures = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixtures)
OUT = recovery.OUT/'focused_tests'


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        OUT.mkdir(parents=True, exist_ok=True)
        fixtures.EVIDENCE = OUT
        self.f = fixtures.ProductionTests(); self.f.setUp()
        self.g = self.f.g
        # The shared fixture creates a native production-mode lease, tiny
        # archives and real governed metadata; it never calls reconstruction.
        self.prefix = getattr(self, 'PREFIX', [self.f.date])
        self.date, self.next_date = getattr(self, 'DATES', ('2021-08-13', '2021-08-16'))
        with self.g.transaction() as state:
            l = state['leases'][self.f.lease]
            l['permit']['dates'] = self.prefix+[self.date, self.next_date]
            l['permit']['date_caps'].update({d: 32*1024**2 for d in self.prefix+[self.date, self.next_date]})
            l['permit']['scratch_release_adapter_sha256'] = sha(ROOT/'tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py')
            l['permit_sha256'] = digest(l['permit'])
        for index, date in enumerate(self.prefix):
            if index:
                self.f.attempt = self.g.reserve_date(self.f.lease, date)
            self.f.date = date
            self.f.selection = {'decision_date': date, 'binding': {'producer_configuration_group': 'fixture'}}
            self.f.life = DateOwnedScratchRecoveryLifecycle(self.g, self.f.lease, fixtures.PRODUCER, fixture_mode=True,
                selection=self.f.selection, batch_inventory=self.f.reference)
            staging, _, scratch = self.mini_prepared()
            accepted = self.f.life.root/'accepted'/date/self.f.attempt
            for attempt in range(8):
                try:
                    if staging.exists(): self.f.life.publish(staging, accepted, date)
                    else: self.f.life.resume_publication(date)
                    break
                except PermissionError as error:
                    if error.winerror not in (5,32,33) or attempt == 7: raise
                    time.sleep(0.05*(attempt+1))
            self.release_prefix(self.f.life, date, scratch)
            self.g.finish_date(self.f.lease, date)
        self.attempt = self.g.reserve_date(self.f.lease, self.date)
        self.f.date, self.f.attempt = self.date, self.attempt
        self.f.selection = {'decision_date': self.date, 'binding': {'producer_configuration_group': 'fixture'}}
        self.f.life = DateOwnedScratchRecoveryLifecycle(self.g, self.f.lease, fixtures.PRODUCER, fixture_mode=True,
            selection=self.f.selection, batch_inventory=self.f.reference)
        self.life = self.f.life
        self.qualified = {'fixture_payload': '4'*64}
        self.worker = self.life.root/'.work'/self.date/self.attempt/'worker_result_production_v100.json'
        self.g.governed_mkdir(self.f.lease, self.worker.parent)
        aid = self.life.declare(self.worker, phase_role='EVIDENCE')
        worker = {'decision_date': self.date, 'manifest_sha256': self.f.p['manifest_sha256'],
                  'execution_mode': self.f.p['execution_mode'], 'second_replay_executed': False,
                  'qualified_determinism_revalidated': True, 'payload_hashes': self.qualified,
                  'result': {'decision_date': self.date, 'classification': 'EXACT_HISTORICAL_PARITY',
                    **{k: True for k in ('stage12_exact_parity', 'stage13_exact_parity', 'candidate_identity_parity',
                        'historical_ordering_parity', 'stage12_semantic_parity', 'stage13_semantic_parity')}}}
        with self.g.governed_open(self.f.lease, aid) as stream:
            stream.write(canonical(worker))
        self.staging, _, self.scratch = self.mini_prepared()
        self.g.safe_stop(self.f.lease, {'detail': 'PARTIAL_DATE_REQUIRES_EXPLICIT_RETRY_GATE'})
        with self.g.transaction() as state:
            state['leases'][self.f.lease]['owner'] = {'pid': 99999999, 'start': 1}
        self.root = self.f.root/'control'; self.root.mkdir()
        source = self.root/'source.py'; source.write_text('# fixture source\n', encoding='utf-8')
        pins = {str(source.relative_to(ROOT)): sha(source)}
        self.parent_path, self.child_path = self.root/'parent.json', self.root/'child.json'
        l = self.g.snapshot()['leases'][self.f.lease]
        cp = recovery.b.read(self.life.ledger)
        plan = {'source_pins': pins, 'permit': l['permit'], 'permit_sha256': l['permit_sha256']}
        completed = {d: {'receipt_sha256': e['receipt_sha256'], 'bundle': e['bundle']} for d,e in cp['dates'].items()}
        self.child = {'plan': plan, 'plan_sha256': digest(plan), 'phase': 'FAILED_BLOCKED', 'blockers': [],
                      'active_date': self.date, 'lease': self.f.lease, 'completed': completed,
                      'failure': {'type': 'StorageBlocked', 'detail': 'PARTIAL_DATE_REQUIRES_EXPLICIT_RETRY_GATE'}}
        parent_plan = {'source_pins': pins, 'run_id': 'fixture', 'dates': [self.date, self.next_date]}
        self.parent = {'plan': parent_plan, 'plan_sha256': digest(parent_plan), 'phase': 'FAILED_BLOCKED',
                       'active_batch': str(self.child_path), 'completed': {}, 'batches': [str(self.child_path)],
                       'blockers': [{'classification': 'StorageBlocked', 'detail': 'PARTIAL_DATE_REQUIRES_EXPLICIT_RETRY_GATE'}]}
        recovery.b.save_manifest(self.parent_path, self.parent)
        recovery.b.save_manifest(self.child_path, self.child)
        stop = next(self.g.root.glob('stop_*'))
        self.spec = {'date': self.date, 'lease': self.f.lease, 'attempt': self.attempt,
                     'parent_plan': self.parent['plan_sha256'], 'child_plan': self.child['plan_sha256'],
                     'parent_file': sha(self.parent_path), 'child_file': sha(self.child_path),
                     'failed_lease': digest(l), 'worker': sha(self.worker),
                     'receipt': sha(self.staging/'acceptance_receipt.json'), 'checkpoint': sha(self.life.ledger),
                     'stop_name': stop.name, 'stop_sha256': sha(stop), 'prefix': self.prefix,
                     'generation': len(self.prefix), 'file_count': sum(a['date'] == self.date for a in l['artifacts'].values())}
        self.ctx = recovery.Context(self.g, self.life, self.parent_path, self.child_path,
                                    self.root/'evidence', self.spec, self.qualified)
        self.baseline_state = sha(self.g.state_path)
        self.prefix_entry = copy.deepcopy(cp['dates'])

    def mini_prepared(self):
        """One native archive supplies identical synthetic logical fixture rows.

        The accepted receipt verifier still checks every FULL_CHAIN key. Only
        duplicate tiny physical fixtures are removed; no production code is
        patched, and publication/accounting still operate on real native files.
        """
        life = self.f.life
        p, aid, stream = self.f.writer('construction.jsonl')
        with stream: stream.write(b'{"candidate_key":"fixture"}\n')
        staging = life.root/'.work'/self.f.date/('publish_'+self.f.attempt)
        record, keeper = life.archive(p, staging/'fixture.jsonl.zst', 1024**2)
        self.g.bind_keeper(self.f.lease, aid, keeper)
        registry = self.g.snapshot()['leases'][self.f.lease]['artifacts']
        archives = {name: record for name in fixtures.FULL_CHAIN}
        metadata = {name: registry[keeper] for name in fixtures.FULL_CHAIN}
        worker = life.root/'.work'/self.f.date/self.f.attempt/'worker_result_production_v100.json'
        if worker.exists():
            worker_record, worker_keeper = life.archive(worker, staging/'worker.json.zst', 1024**2)
            self.g.bind_keeper(self.f.lease, self.g.find_artifact(self.f.lease, worker), worker_keeper)
            archives['worker/worker_result_production_v100.json'] = worker_record
            metadata['worker/worker_result_production_v100.json'] = self.g.artifact(self.f.lease, worker_keeper)
        receipt = {'receipt_version': 'production_single_pass_v100', 'execution_mode': fixtures.MODE,
            'second_replay_executed': False, 'qualification_package_sha256': fixtures.QUALIFICATION_SHA,
            'batch_inventory': self.f.reference, 'decision_date': self.f.date,
            'manifest_sha256': fixtures.MANIFEST_SHA, 'storage_policy_sha256': self.g.policy.sha256,
            'core_sha256': recovery.b.base.CORE_SHA, 'producer_configuration_group': 'fixture',
            'required_checks': {k: True for k in ('stage12_exact_parity', 'stage13_exact_parity',
                'candidate_identity', 'qualified_determinism', 'reader_compatibility', 'full_chain_retained')},
            'artifacts': archives, 'storage_artifacts': metadata}
        life.atomic_json(staging/'acceptance_receipt.json', receipt)
        return staging, receipt, [aid]

    def release_prefix(self, life, date, scratch):
        l = self.g.snapshot()['leases'][self.f.lease]
        for aid in scratch:
            a = l['artifacts'][aid]
            self.g.record_dependency_release(self.f.lease, aid, 'archive_and_reader_validation',
                owner=l['run_id'], evidence_sha256=l['publication']['receipt_sha256'], consumed_raw_sha256=a['raw_sha256'])
        life.cleanup(scratch)

    def run_recovery(self, inject=lambda phase: None, **kwargs):
        with patch.object(self.life, 'reconstruct_once', side_effect=AssertionError('RECONSTRUCTION_FORBIDDEN')), \
             patch.object(self.life, 'archive', side_effect=AssertionError('RECOMPRESSION_FORBIDDEN')), \
             patch.object(self.life, 'cleanup', side_effect=AssertionError('CLEANUP_FORBIDDEN')), \
             patch.object(self.g, 'reserve_date', side_effect=AssertionError('RETRY_FORBIDDEN')), \
             patch.object(self.g, 'finish_date', side_effect=AssertionError('ADVANCE_FORBIDDEN')):
            for attempt in range(8):
                try:
                    return recovery.recover(self.ctx, plan_sha256=self.spec['parent_plan'], authorize_disposition=True,
                                            authorize_publication=True, inject=inject, **kwargs)
                except PermissionError as error:
                    if error.winerror not in (5,32,33) or attempt == 7: raise
                    time.sleep(0.05*(attempt+1))

    def blocked(self, reason, fn=None):
        with self.assertRaisesRegex((RuntimeError, OSError, AssertionError), reason):
            (fn or self.run_recovery)()

    def test_success_preserves_plan_prefix_scratch_and_reservation(self):
        result = self.run_recovery(); l = self.g.snapshot()['leases'][self.f.lease]
        self.assertEqual(result['checkpoint_generation'], len(self.prefix)+1)
        self.assertTrue(result['is_ready']); self.assertFalse(result['scratch_release_executed'])
        self.assertEqual(l['status'], 'RUNNING'); self.assertEqual(l['active_date'], self.date)
        self.assertEqual(l['dates'][self.date]['attempts'], 1)
        self.assertNotIn(self.next_date, l['dates'])
        self.assertEqual(l['peak_cap'], 48*1024**2)
        self.assertEqual(recovery.b.read(self.life.ledger)['dates'][self.prefix[0]], self.prefix_entry[self.prefix[0]])
        for path, expected in [(self.parent_path, self.spec['parent_plan']), (self.child_path, self.spec['child_plan'])]:
            m = recovery.b.load_manifest(path)
            self.assertEqual(m['phase'], 'RUNNING'); self.assertEqual(m['plan_sha256'], expected)
        self.assertTrue(all(Path(a['path']).exists() and not a['deleted'] for a in l['artifacts'].values()
                            if a['date'] == self.date and a['storage_class'] == RC.TEMPORARY_EXECUTION_ARTIFACT))
        evidence = recovery.read_evidence(self.ctx.out/'failed_state_evidence.json')
        self.assertEqual(evidence['lease']['status'], 'FAILED_BLOCKED')
        self.assertEqual(evidence['parent'], self.parent); self.assertEqual(evidence['child'], self.child)
        self.assertEqual(digest(evidence['lease']), self.spec['failed_lease'])

    def test_idempotent_recovery(self):
        self.run_recovery(); ledger = sha(self.life.ledger)
        snapshots = {p.name: sha(p) for p in self.ctx.out.glob('*.json')}
        parent, child = sha(self.parent_path), sha(self.child_path)
        self.run_recovery()
        self.assertEqual(sha(self.life.ledger), ledger)
        self.assertEqual((sha(self.parent_path), sha(self.child_path)), (parent, child))
        self.assertEqual({p.name: sha(p) for p in self.ctx.out.glob('*.json')}, snapshots)

    def test_authorization_before_state_access(self):
        with patch.object(recovery, 'binding', side_effect=AssertionError('STATE_ACCESS_FORBIDDEN')):
            for d,p in [(False,False), (True,False), (False,True)]:
                self.blocked('AUTHORIZATION_REQUIRED', lambda: recovery.recover(self.ctx,
                    plan_sha256=self.spec['parent_plan'], authorize_disposition=d, authorize_publication=p))

    def test_wrong_plan_hash_before_state_access(self):
        with patch.object(recovery, 'binding', side_effect=AssertionError('STATE_ACCESS_FORBIDDEN')):
            self.blocked('EXPLICIT_ORIGINAL_PLAN_HASH_REQUIRED', lambda: recovery.recover(self.ctx,
                plan_sha256='0'*64, authorize_disposition=True, authorize_publication=True))

    def test_wrong_lease_identity(self):
        self.spec['attempt'] = 'wrong'
        self.blocked('LEASE_BINDING_CONFLICT')
        self.assertEqual(sha(self.g.state_path), self.baseline_state)

    def test_wrong_child_binding(self):
        self.parent['active_batch'] = str(self.root/'other.json')
        recovery.b.save_manifest(self.parent_path, self.parent)
        self.blocked('CHILD_IDENTITY_CONFLICT')

    def test_corrupted_artifact(self):
        p = next(self.staging.glob('*.zst')); p.write_bytes(b'corrupt')
        self.blocked('')
        self.assertEqual(sha(self.g.state_path), self.baseline_state)
        self.assertFalse((self.ctx.out/'failed_state_evidence.json').exists())

    def test_missing_artifact(self):
        p = next(self.staging.glob('*.zst')); p.rename(p.with_suffix('.missing'))
        self.blocked('')
        self.assertEqual(sha(self.g.state_path), self.baseline_state)

    def test_stale_permit(self):
        with self.g.transaction() as state:
            state['leases'][self.f.lease]['permit']['expires_epoch'] = time.time()-1
        self.blocked('LEASE_BINDING_CONFLICT|PERMIT_EXPIRED')

    def test_stale_consistently_bound_permit(self):
        # Rebind the fixture's child permit so expiry itself is the failing seam.
        with self.g.transaction() as state:
            l = state['leases'][self.f.lease]; l['permit']['expires_epoch'] = time.time()-1
            l['permit_sha256'] = digest(l['permit'])
            self.child['plan']['permit'] = copy.deepcopy(l['permit'])
            self.child['plan']['permit_sha256'] = l['permit_sha256']
        self.child['plan_sha256'] = digest(self.child['plan']); self.spec['child_plan'] = self.child['plan_sha256']
        recovery.b.save_manifest(self.child_path, self.child)
        self.blocked('ORIGINAL_PERMIT_EXPIRED')

    def test_source_binding_changed(self):
        source = next(iter(self.parent['plan']['source_pins']))
        (ROOT/source).write_text('# changed\n', encoding='utf-8')
        self.blocked('BOUND_SOURCE_CHANGED')

    def test_accepted_prefix_receipt_changed(self):
        entry = self.prefix_entry[self.prefix[0]]
        p = Path(entry['bundle'])/'acceptance_receipt.json'; p.write_bytes(p.read_bytes()+b' ')
        self.blocked('ACCEPTED_PREFIX_CHANGED')
        self.assertEqual(sha(self.g.state_path), self.baseline_state)

    def test_checkpoint_prefix_changed(self):
        cp = recovery.b.read(self.life.ledger); cp['dates'][self.prefix[0]]['checks']['candidate_identity'] = False
        self.life.ledger.write_text(json.dumps(cp), encoding='utf-8')
        self.blocked('EXACT_FAILED_SNAPSHOT_REQUIRED')

    def test_rehashed_failed_evidence_tampering_rejected(self):
        def fault(phase):
            if phase == 'after_evidence': raise InterruptedError('injected')
        self.blocked('injected', lambda: self.run_recovery(fault))
        path = self.ctx.out/'failed_state_evidence.json'
        baseline = recovery.read_evidence(path)
        baseline['parent_raw'] += ' '
        path.write_bytes(canonical({'evidence': baseline, 'sha256': digest(baseline)}))
        self.blocked('FAILED_EVIDENCE_BYTES_CHANGED')
        self.assertEqual(sha(self.g.state_path), self.baseline_state)

    def test_lease_capacity_reservation_tampering_rejected(self):
        def fault(phase):
            if phase == 'after_lease': raise InterruptedError('injected')
        self.blocked('injected', lambda: self.run_recovery(fault))
        with self.g.transaction() as state: state['leases'][self.f.lease]['peak_cap'] += 4096
        self.blocked('LEASE_INVARIANT_CHANGED:peak_cap')

    def test_expiry_after_disposition_does_not_activate_parent(self):
        expiry = self.g.snapshot()['leases'][self.f.lease]['permit']['expires_epoch']
        def fault(phase):
            if phase == 'after_lease':
                with patch.object(recovery.time, 'time', return_value=expiry+1):
                    recovery.commit_manifest(self.ctx, self.child_path, self.child, self.child)
        self.blocked('ORIGINAL_PERMIT_EXPIRED', lambda: self.run_recovery(fault))
        self.assertEqual(recovery.b.load_manifest(self.parent_path)['phase'], 'FAILED_BLOCKED')
        self.assertIsNone(self.g.snapshot()['leases'][self.f.lease]['publication'])
        self.run_recovery()

    def test_surviving_owner(self):
        with self.g.transaction() as state: state['leases'][self.f.lease]['owner'] = process_identity()
        self.blocked('SURVIVING_OWNER_OR_WORKER')

    def test_surviving_worker(self):
        with self.g.transaction() as state: state['leases'][self.f.lease]['workers'] = [process_identity()]
        self.blocked('SURVIVING_OWNER_OR_WORKER')

    def test_insufficient_capacity(self):
        self.f.free[0] = self.g._required(self.g.snapshot())-1
        self.blocked('CAPACITY_INSUFFICIENT')
        self.assertEqual(sha(self.g.state_path), self.baseline_state)

    def crash_and_resume(self, phase):
        def fault(observed):
            if observed == phase: raise InterruptedError('injected '+phase)
        self.blocked('injected', lambda: self.run_recovery(fault))
        if phase not in ('after_parent',):
            self.assertEqual(recovery.b.load_manifest(self.parent_path)['phase'], 'FAILED_BLOCKED')
        self.run_recovery()
        self.assertEqual(recovery.b.read(self.life.ledger)['generation'], 2)
        self.assertEqual(recovery.b.load_manifest(self.parent_path)['phase'], 'RUNNING')

    def test_interruption_evidence_pending(self): self.crash_and_resume('after_evidence_pending')
    def test_interruption_after_evidence(self): self.crash_and_resume('after_evidence')
    def test_interruption_after_lease(self): self.crash_and_resume('after_lease')
    def test_interruption_after_child(self): self.crash_and_resume('after_child')
    def test_interruption_after_receipt(self): self.crash_and_resume('after_receipt')
    def test_interruption_after_rename(self): self.crash_and_resume('after_rename')
    def test_interruption_after_checkpoint(self): self.crash_and_resume('after_checkpoint')
    def test_interruption_after_accounting(self): self.crash_and_resume('after_accounting')
    def test_interruption_after_publication(self): self.crash_and_resume('after_publication')
    def test_interruption_before_parent(self): self.crash_and_resume('before_parent')
    def test_interruption_after_parent(self): self.crash_and_resume('after_parent')
    def test_interruption_after_child_staging(self): self.crash_and_resume('after_child_staging')
    def test_interruption_after_parent_staging(self): self.crash_and_resume('after_parent_staging')

    def test_torn_control_staging_preserved_and_resumed(self):
        original = recovery.b.save_manifest
        torn = []
        def interrupt(path, value, **kwargs):
            if '.nov28_' in Path(path).name:
                temporary = Path(path).with_name(Path(path).name+'.tmp_torn')
                temporary.write_bytes(b'{"manifest":')
                torn.append(temporary)
                raise InterruptedError('injected torn control')
            return original(path, value, **kwargs)
        with patch.object(recovery.b, 'save_manifest', side_effect=interrupt):
            self.blocked('injected torn control', self.run_recovery)
        self.run_recovery()
        self.assertTrue(torn and all(p.read_bytes() == b'{"manifest":' for p in torn))

    def test_interruption_after_durable_promotion_intent(self):
        with patch.object(self.life.store, 'promote', side_effect=InterruptedError('injected promote')):
            self.blocked('injected', self.run_recovery)
        self.assertEqual(self.g.snapshot()['leases'][self.f.lease]['publication']['state'], 'PROMOTION_PENDING')
        self.run_recovery()

    def metadata_interruption(self, phase):
        def fault(observed):
            if phase == observed: raise InterruptedError('injected '+phase)
        with patch.object(self.life.store, 'atomic_json',
                          side_effect=lambda p,v: self.life.atomic_json(p,v,inject=fault)):
            self.blocked('injected', self.run_recovery)
        self.assertEqual(recovery.b.load_manifest(self.parent_path)['phase'], 'FAILED_BLOCKED')
        self.run_recovery()
        self.assertEqual(recovery.b.read(self.life.ledger)['generation'], 2)

    def test_checkpoint_metadata_intent_interruption(self):
        self.metadata_interruption('after_metadata_intent')

    def test_checkpoint_metadata_rename_interruption(self):
        self.metadata_interruption('after_metadata_rename')

    def test_checkpoint_metadata_registry_interruption(self):
        self.metadata_interruption('after_metadata_registry_commit')

    def test_retries_reject_new_failure_after_disposition(self):
        def fault(phase):
            if phase == 'after_lease': raise InterruptedError('injected')
        self.blocked('injected', lambda: self.run_recovery(fault))
        self.g.safe_stop(self.f.lease, 'different failure')
        self.blocked('LEASE_DISPOSITION_CONFLICT')

    def test_controller_publication_handoff_without_worker(self):
        self.run_recovery()
        from tools.workflow.historical_replay.capacity_capped_production_recovery_batch_v100 import BatchController
        controller = BatchController(self.g, {}, self.root/'unused.json',
            selection_loader=lambda date,permit: self.f.selection,
            lifecycle_factory=lambda *a,**kw: self.life)
        controller.resume_published(self.f.lease, self.date)
        self.assertEqual(self.g.snapshot()['leases'][self.f.lease]['dates'][self.date]['state'], 'COMPLETE_ACCEPTED')


class EntryGuardTests(unittest.TestCase):
    def test_no_live_access_without_both_authorizations(self):
        with patch.object(recovery.runner, 'verify_predecessor', side_effect=AssertionError('LIVE_ACCESS_FORBIDDEN')):
            for d,p in [(False,False), (True,False), (False,True)]:
                with self.assertRaisesRegex(RuntimeError, 'AUTHORIZATION_REQUIRED'):
                    recovery.execute(recovery.SPEC['parent_plan'], authorize_disposition=d, authorize_publication=p)

    def test_no_live_access_with_wrong_hash(self):
        with patch.object(recovery.runner, 'verify_predecessor', side_effect=AssertionError('LIVE_ACCESS_FORBIDDEN')):
            with self.assertRaisesRegex(RuntimeError, 'EXPLICIT_ORIGINAL_PLAN_HASH_REQUIRED'):
                recovery.execute('0'*64, authorize_disposition=True, authorize_publication=True)


class SixDatePrefixTests(RecoveryTests):
    PREFIX = ['2021-08-12', '2021-08-13', '2021-08-16', '2021-08-17', '2021-08-18', '2021-08-19']
    DATES = ('2021-08-20', '2021-08-23')

    def test_generation_seven_with_six_native_accepted_dates(self):
        self.test_success_preserves_plan_prefix_scratch_and_reservation()
        self.assertEqual(recovery.b.read(self.life.ledger)['generation'], 7)


def main():
    class Result(unittest.TextTestResult):
        def __init__(self, *args): super().__init__(*args); self.records = []
        def addSuccess(self, test): super().addSuccess(test); self.records.append({'test': test.id(), 'status': 'PASS'})
        def addFailure(self, test, error):
            super().addFailure(test,error); self.records.append({'test': test.id(), 'status': 'FAIL', 'detail': self._exc_info_to_string(error,test)})
        def addError(self, test, error):
            super().addError(test,error); self.records.append({'test': test.id(), 'status': 'ERROR', 'detail': self._exc_info_to_string(error,test)})
    suite = unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (RecoveryTests, EntryGuardTests)])
    suite.addTest(SixDatePrefixTests('test_generation_seven_with_six_native_accepted_dates'))
    with patch.object(recovery.b, 'state_governance', side_effect=AssertionError('LIVE_GOVERNANCE_FORBIDDEN')):
        result = unittest.TextTestRunner(verbosity=2, resultclass=Result).run(suite)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/'test_results.json').write_text(json.dumps({'tests_run': result.testsRun, 'failures': len(result.failures),
        'errors': len(result.errors), 'tests': result.records, 'live_recovery_executed': False,
        'adapter_sha256': sha(Path(recovery.__file__)), 'test_source_sha256': sha(Path(__file__))}, indent=2)+'\n', encoding='utf-8')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__': raise SystemExit(main())
