"""Native metadata fault tests plus accepted publication/cleanup fixtures.

No historical producer execution. All mutations are isolated test evidence.
"""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'src')]
sys.dont_write_bytecode = True
from signalforge.runtime.storage_governance_closed_lease_archive_v100 import (
    ArchiveVolumeGovernance, INDEX_ENTRY_LIMIT,
)
from signalforge.runtime import storage_governance_v100 as original_governance
from signalforge.runtime.storage_governance_v100 import GIB, STATE_LIMIT, canonical, digest, sha
from tools.workflow.historical_replay import continuous_production_recovery_v102 as runner

spec = importlib.util.spec_from_file_location('accepted_batch_fixtures', ROOT/'tests/test_capacity_capped_production_batch_v100.py')
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)
EVIDENCE = None


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        # Keep native archive + full SHA filenames below Windows MAX_PATH.
        self.root = ROOT/'artifacts/sa543'/uuid.uuid4().hex[:8]
        self.free = [200*GIB]
        self.g = ArchiveVolumeGovernance(self.root, fixture_mode=True, free_provider=lambda: self.free[0])
        self.lease = uuid.uuid4().hex
        self.record = {'status': 'CLOSED', 'run_id': 'unique_run', 'active_date': None, 'workers': [],
            'permit': {'dates': ['2021-08-09']}, 'dates': {'2021-08-09': {'state': 'COMPLETE_ACCEPTED'}},
            'accounting': {'2021-08-09': {'receipt_sha256': 'a'*64, 'actual_retained_bytes': 4096}},
            'retained_bytes': 4096, 'publication': {'state': 'PUBLISHED'}, 'artifacts': {},
            'peak_cap': 12*GIB, 'allocated_bytes': 4096, 'stop_remaining': 64*1024**2,
            'unchanged_provenance': 'x'*16000}
        with self.g.transaction() as state: state['leases'][self.lease] = copy.deepcopy(self.record)

    def proof(self, lease, date):
        self.assertEqual(lease, self.lease)
        return self.record['accounting'][date]

    def archive(self, **kwargs):
        return self.g.archive_closed(self.lease, verify_complete=self.proof, **kwargs)

    def test_exact_record_lazy_lookup_and_bounded_index(self):
        before = digest(self.record)
        ref = self.archive()
        self.assertEqual(digest(self.g.snapshot()['leases'][self.lease]), before)
        self.assertEqual(sha(ref['path']), ref['file_sha256'])
        index = self.g.index_snapshot()['leases'][self.lease]
        self.assertNotIn('artifacts', index)
        self.assertLessEqual(len(canonical(index)), INDEX_ENTRY_LIMIT)
        self.assertNotIn('unchanged_provenance', self.g.state_path.read_text())
        expanded = json.loads(canonical(self.g.snapshot()))
        self.assertEqual(expanded['leases'][self.lease], self.record)
        self.assertEqual(self.g.snapshot()['leases'].copy()[self.lease],self.record)

    def test_idempotent_reopen_and_no_archive_overwrite(self):
        ref = self.archive(); state = self.g.state_path.read_bytes()
        g = ArchiveVolumeGovernance(self.root, fixture_mode=True, free_provider=lambda: self.free[0])
        self.assertEqual(g.archive_closed(self.lease, verify_complete=self.proof), ref)
        self.assertEqual(self.g.state_path.read_bytes(), state)
        self.assertEqual(g.snapshot()['leases'][self.lease], self.record)
        self.assertEqual(len(list((self.root/'closed_leases').iterdir())), 1)

    def test_duplicate_run_id_stays_visible_without_loading_history(self):
        self.archive()
        with self.g.transaction() as state:
            self.assertEqual([x['run_id'] for x in state['leases'].values()], ['unique_run'])
            self.assertEqual(state['leases'][self.lease], self.record)
        permit = {'run_id':'unique_run','scope':'BOUNDED_BATCH','dates':['2021-08-09'],
            'manifest_sha256':'a'*64,'call_inputs_sha256':'b'*64,'binding_sha256':'c'*64,
            'policy_sha256':self.g.policy.sha256,'retained_cap':4096,'date_caps':{'2021-08-09':8192},
            'max_attempts':2,'retry_dates':[],'expires_epoch':time.time()+60,'known_writers':True}
        with self.assertRaisesRegex(RuntimeError,'RUN_ID_ALREADY_EXISTS'):
            self.g.admit_batch(permit,accepted_permit_sha256=digest(permit),
                               owned_root=self.root/'duplicate',peak_cap=16384)

    def test_archived_mutation_rejected(self):
        self.archive(); before = sha(self.g.state_path)
        with self.assertRaisesRegex(RuntimeError, 'ARCHIVED_LEASE_MUTATION_DENIED'):
            with self.g.transaction() as state: state['leases'][self.lease]['status'] = 'FAILED_BLOCKED'
        self.assertEqual(sha(self.g.state_path), before)
        with self.assertRaisesRegex(RuntimeError, 'ARCHIVED_INDEX_MUTATION_DENIED'):
            with self.g.transaction() as state: del state['leases'][self.lease]

    def test_interruption_staging_shard_index_and_postcommit(self):
        for phase in ('after_staging', 'after_shard', 'before_index', 'after_index'):
            self.setUp()
            def fault(p):
                if p == phase: raise RuntimeError('injected_'+phase)
            with self.assertRaisesRegex(RuntimeError, 'injected_'): self.archive(inject=fault)
            index = self.g.index_snapshot()['leases'][self.lease]
            self.assertEqual('closed_archive' in index, phase == 'after_index')
            self.assertEqual(self.g.snapshot()['leases'][self.lease], self.record)
            self.archive()
            self.assertEqual(len(list((self.root/'closed_leases').iterdir())), 1)

    def test_interrupted_atomic_index_replace_reuses_verified_orphan(self):
        before = sha(self.g.state_path)
        with patch.object(original_governance,'durable_replace',side_effect=RuntimeError('index_interrupted')):
            with self.assertRaisesRegex(RuntimeError,'index_interrupted'): self.archive()
        self.assertEqual(sha(self.g.state_path),before)
        self.assertNotIn('closed_archive',self.g.index_snapshot()['leases'][self.lease])
        self.assertTrue(self.g.state_path.with_suffix('.json.tmp').exists())
        self.archive()
        self.assertEqual(len(list((self.root/'closed_leases').iterdir())),1)

    def test_partial_pending_is_preserved_and_rejected(self):
        ref = self.archive()
        # Isolated restore models interruption before promotion/index commit.
        final = Path(ref['path']); pending = final.with_suffix('.json.pending')
        pending.write_bytes(b'partial')
        with self.g.transaction() as state: state['leases']['new'] = copy.deepcopy(self.record)
        pending2 = final.with_name('new_'+digest(self.record)+'.json.pending')
        pending2.write_bytes(b'partial')
        with self.assertRaisesRegex(RuntimeError, 'PENDING_HASH_CONFLICT'):
            self.g.archive_closed('new', verify_complete=lambda *args:self.record['accounting']['2021-08-09'])
        self.assertEqual(pending2.read_bytes(), b'partial')
        self.assertNotIn('closed_archive', self.g.index_snapshot()['leases']['new'])

    def test_missing_tampered_and_wrong_volume_archives_rejected(self):
        ref = self.archive(); path = Path(ref['path']); raw = path.read_bytes()
        path.write_bytes(raw+b'bad')
        with self.assertRaisesRegex(RuntimeError, 'FILE_HASH_CONFLICT'): self.g.snapshot()['leases'][self.lease]
        path.write_bytes(raw)
        entry = copy.deepcopy(self.g.index_snapshot()['leases'][self.lease])
        entry['closed_archive']['volume_id'] = 'wrong'
        with self.assertRaisesRegex(RuntimeError, 'IDENTITY_CONFLICT'): self.g.load_closed(self.lease, entry)
        entry['closed_archive']['volume_id'] = self.g.volume_id
        entry['closed_archive']['path'] = str(ROOT/'outside.json')
        with self.assertRaisesRegex(RuntimeError, 'PATH_CONFLICT'): self.g.load_closed(self.lease, entry)
        missing_id = '0'*32
        entry['closed_archive']['path'] = str(path.with_name(missing_id+'_'+ref['lease_sha256']+'.json'))
        with self.assertRaises(OSError): self.g.load_closed(missing_id,entry)

    def test_open_failed_and_unreleased_scratch_cannot_archive(self):
        for status in ('RUNNING', 'FAILED_BLOCKED', 'ADMITTED'):
            with self.g.transaction() as state: state['leases'][self.lease]['status'] = status
            with self.assertRaisesRegex(RuntimeError, 'QUIESCENT_CLOSED'): self.archive()
        with self.g.transaction() as state:
            l = state['leases'][self.lease]; l['status'] = 'CLOSED'
            l['artifacts']['scratch'] = {'storage_class':'TEMPORARY_EXECUTION_ARTIFACT', 'deleted':False}
        with self.assertRaisesRegex(RuntimeError, 'SCRATCH_UNRELEASED'): self.archive()

    def test_callback_and_checkpoint_failure_propagate_without_publication(self):
        with self.assertRaisesRegex(RuntimeError, 'ACCOUNTING_CONFLICT'):
            self.g.archive_closed(self.lease, verify_complete=lambda *args:{'receipt_sha256':'b'*64,'actual_retained_bytes':4096})
        self.assertFalse((self.root/'closed_leases').exists())
        def failure(*args): raise RuntimeError('receipt_invalid')
        with self.assertRaisesRegex(RuntimeError, 'receipt_invalid'):
            self.g.archive_closed(self.lease, verify_complete=failure)

    def test_insufficient_capacity_keeps_original_and_reservations(self):
        with self.g.transaction() as state:
            failed = copy.deepcopy(self.record); failed['status'] = 'FAILED_BLOCKED'
            state['leases']['failed'] = failed
        before = self.g._required(self.g.index_snapshot())
        self.free[0] = before
        with self.assertRaisesRegex(RuntimeError, 'STORAGE_ADMISSION_DENIED'): self.archive()
        self.assertNotIn('closed_archive', self.g.index_snapshot()['leases'][self.lease])
        self.free[0] = 200*GIB; self.archive()
        self.assertEqual(self.g._required(self.g.index_snapshot()), before)
        self.assertEqual(self.g.snapshot()['leases']['failed'], failed)

    def test_physical_archive_accounting_includes_orphans(self):
        ref = self.archive()
        orphan = self.root/'closed_leases/orphan.pending'; orphan.write_bytes(b'forensic')
        accounting = self.g.metadata_accounting()
        self.assertEqual(accounting['archived_lease_count'], 1)
        self.assertEqual(accounting['archive_file_count_including_pending'], 2)
        self.assertGreater(accounting['archive_physical_bytes'], ref['allocated_bytes'])

    def test_full_calendar_index_budget_is_bounded(self):
        self.archive()
        entry = self.g.index_snapshot()['leases'][self.lease]
        entries = {f'{i:032x}': dict(entry, run_id=f'bounded_{i}') for i in range(1268)}
        bound = len(canonical(entries))
        self.assertLessEqual(bound, 1268*(INDEX_ENTRY_LIMIT+36))
        # Budget retains 1 MiB failed metadata, 2 MiB active batch, and 1 MiB
        # state/envelope safety. Original 8 MiB cap remains enforced.
        self.assertLess(1268*(INDEX_ENTRY_LIMIT+36)+4*1024**2, STATE_LIMIT)


class IntegrationTests(fixtures.ControllerTests):
    def setUp(self):
        fixtures.EVIDENCE = EVIDENCE
        with patch.object(fixtures.f.old, 'ProductionVolumeGovernance', ArchiveVolumeGovernance):
            super().setUp()
        with self.g.transaction() as state:
            state['leases'][self.lease]['permit']['controller_sha256'] = sha(Path(runner.__file__))
            state['leases'][self.lease]['permit_sha256'] = digest(state['leases'][self.lease]['permit'])
        permit = self.g.snapshot()['leases'][self.lease]['permit']
        self.m['plan']['permit'] = permit
        self.m['plan']['permit_sha256'] = digest(permit)
        self.m['plan_sha256'] = digest(self.m['plan'])
        self.controller = runner.batch.BatchController(self.g,self.m,self.path,selection_loader=self.selection,
            lifecycle_factory=self.life,worker_runner=self.worker,
            save=lambda m:fixtures.b.save_manifest(self.path,m,free_provider=lambda:self.fx.free[0]))

    def test_closed_resume_and_receipt_lookup_use_archived_lease(self):
        self.controller.execute(self.m['plan_sha256'])
        self.assertIn('closed_archive', self.g.index_snapshot()['leases'][self.lease])
        self.controller.execute(self.m['plan_sha256'], resume=True)
        self.assertEqual(self.calls, ['2021-08-12','2025-08-15'])
        for date in self.m['plan']['dates']: self.controller.verify_complete(self.lease,date)

    def test_archive_interruption_preserves_complete_batch_for_read_only_resume(self):
        with patch.object(self.g,'archive_closed',side_effect=RuntimeError('metadata_interruption')):
            with self.assertRaisesRegex(RuntimeError,'metadata_interruption'):
                self.controller.execute(self.m['plan_sha256'])
        self.assertEqual(self.m['phase'],'COMPLETE')
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['status'],'CLOSED')
        self.assertNotIn('closed_archive',self.g.index_snapshot()['leases'][self.lease])
        ledger_sha = sha(self.fx.life.ledger)
        self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,['2021-08-12','2025-08-15'])
        self.assertEqual(sha(self.fx.life.ledger),ledger_sha)
        self.assertIn('closed_archive',self.g.index_snapshot()['leases'][self.lease])


class AdapterTests(unittest.TestCase):
    def test_legacy_reader_dispatch_preserves_original_permit_contract(self):
        for permit, target in (({},'ProductionRecoveryLifecycle'),
                               ({'qualification_resolver_sha256':'fixture'},'QualifiedRecoveryLifecycle')):
            g = SimpleNamespace(snapshot=lambda:{'leases':{'legacy':{'permit':permit}}})
            with patch.object(runner.accepted.batch,target,return_value='original_validator') as factory:
                self.assertEqual(runner.receipt_lifecycle(g,'legacy','producer'),'original_validator')
                factory.assert_called_once_with(g,'legacy','producer')

    def test_accepted_sources_and_calculation_bodies_preserved(self):
        runner.verify_sources()
        for name in ('accept_worker','life','verify_complete'):
            self.assertIs(getattr(runner.batch.BatchController,name).__code__,
                          getattr(runner.accepted.batch.BatchController,name).__code__)
        self.assertIs(runner.continuation.advance.__code__, runner.accepted.continuation.advance.__code__)

    def test_worker_entry_and_governance_binding(self):
        self.assertIs(runner.batch.ProductionVolumeGovernance,ArchiveVolumeGovernance)
        self.assertEqual(runner.batch.__file__,runner.__file__)
        self.assertEqual(runner._execute.__kwdefaults__,runner.accepted.batch.BatchController.execute.__kwdefaults__)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--evidence-root',required=True)
    EVIDENCE = Path(parser.parse_args().evidence_root).absolute(); EVIDENCE.mkdir(parents=True,exist_ok=True)
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c)
                              for c in (ArchiveTests,IntegrationTests,AdapterTests))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    (EVIDENCE/'archive_tests.json').write_text(json.dumps({'tests_run':result.testsRun,
        'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),
        'historical_reconstruction_executed':False,
        'details':[str(t)+': '+s for t,s in result.errors+result.failures]},indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
