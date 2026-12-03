"""Isolated native retirement tests; no historical execution or live disposition."""
import argparse
import copy
import json
import importlib.util
from pathlib import Path
import sys
import unittest
import uuid
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from signalforge.runtime import storage_governance_v100 as original
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import (
    DispositionVolumeGovernance, held,
)
from signalforge.runtime.storage_governance_closed_lease_archive_v100 import ArchiveVolumeGovernance
from signalforge.runtime.storage_governance_v100 import GIB,digest,sha,canonical
from tools.workflow.historical_replay import continuous_production_recovery_v103 as runner
from tools.workflow.historical_replay.failed_lease_source_compatibility_v100 import source_matches,verify_amendment,OLD_SHA,CORE
spec=importlib.util.spec_from_file_location('archive_fixtures_547',ROOT/'tests/test_closed_lease_archive_v100.py')
archive_fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(archive_fixtures)


class RetirementTests(unittest.TestCase):
    def setUp(self):
        self.root=ROOT/'artifacts/sr547'/uuid.uuid4().hex[:8]
        self.free=[200*GIB]
        self.g=DispositionVolumeGovernance(self.root,fixture_mode=True,free_provider=lambda:self.free[0])
        self.key=uuid.uuid4().hex
        self.original={'status':'FAILED_BLOCKED','run_id':'failed_source','active_date':None,
            'owner':{'pid':2147483647,'start':1},'workers':[],
            'permit':{'dates':['2021-08-04','2021-08-05']},'accounting':{},'publication':None,
            'peak_cap':12*GIB,'allocated_bytes':GIB,'stop_remaining':64*1024**2,
            'retained_bytes':GIB,'artifacts':{},'dates':{'2021-08-04':{'state':'FAILED'}},
            'owned_root':str(self.root/'source'),'immutable_forensic':'x'*8192}
        with self.g.transaction() as state:state['leases'][self.key]=copy.deepcopy(self.original)
        self.plan={'lease_id':self.key,'original_lease_sha256':digest(self.original),
            'released_logical_bytes':held(self.original),'volume_id':self.g.volume_id,
            'policy_sha256':self.g.policy.sha256,'implementation_sha256':sha(runner.ADDON),
            'replacement_coverage':{d:{'accepted':True,'identity_match':True,'raw_hash_reader_verification':True}
                for d in self.original['permit']['dates']},'forensic_evidence_verified':True,
            'no_active_recovery_reference':True,'allocation_intents_settled':True}
        self.original_state=sha(self.g.state_path)

    def retire(self,**kw):
        return self.g.retire_failed(self.key,self.plan,plan_sha256=digest(self.plan),authorize=True,
                                  verify_eligibility=lambda key:copy.deepcopy(self.plan),**kw)

    def test_terminal_disposition_preserves_original_and_releases_only_hold(self):
        before=self.g._required(self.g.index_snapshot());ref=self.retire()
        self.assertEqual(self.g.snapshot()['leases'][self.key],self.original)
        self.assertEqual(before-self.g._required(self.g.index_snapshot()),held(self.original))
        self.assertEqual(self.g.policy.hard_floor,70*GIB);self.assertEqual(self.g.policy.reserve,5*GIB)
        self.assertGreater(ref['allocated_bytes'],0)
        self.assertEqual(self.g._free(),200*GIB)

    def test_idempotent_reopen_no_double_release_or_receipt_overwrite(self):
        ref=self.retire();before=sha(self.g.state_path);required=self.g._required(self.g.index_snapshot())
        self.g=DispositionVolumeGovernance(self.root,fixture_mode=True,free_provider=lambda:self.free[0])
        self.assertEqual(self.retire(),ref);self.assertEqual(sha(self.g.state_path),before)
        self.assertEqual(self.g._required(self.g.index_snapshot()),required)
        self.assertEqual(len(list((self.root/'failed_retirements').iterdir())),1)

    def test_explicit_authorization_and_exact_plan_required(self):
        for authorized,claim in ((False,digest(self.plan)),(True,'f'*64)):
            with self.assertRaisesRegex(RuntimeError,'EXPLICIT_RETIREMENT_PLAN'):
                self.g.retire_failed(self.key,self.plan,plan_sha256=claim,authorize=authorized,
                                    verify_eligibility=lambda key:self.plan)
        self.assertEqual(sha(self.g.state_path),self.original_state)

    def test_changed_eligibility_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'ELIGIBILITY_CHANGED'):
            self.g.retire_failed(self.key,self.plan,plan_sha256=digest(self.plan),authorize=True,
                                verify_eligibility=lambda key:dict(self.plan,no_active_recovery_reference=False))
        self.assertEqual(sha(self.g.state_path),self.original_state)

    def test_missing_date_coverage_rejected(self):
        del self.plan['replacement_coverage']['2021-08-05']
        with self.assertRaisesRegex(RuntimeError,'COVERAGE_UNPROVEN'):self.retire()

    def test_mismatched_producer_identity_rejected(self):
        self.plan['replacement_coverage']['2021-08-04']['identity_match']=False
        with self.assertRaisesRegex(RuntimeError,'COVERAGE_UNPROVEN'):self.retire()

    def test_hash_reader_verification_required(self):
        self.plan['replacement_coverage']['2021-08-04']['raw_hash_reader_verification']=False
        with self.assertRaisesRegex(RuntimeError,'COVERAGE_UNPROVEN'):self.retire()

    def test_live_owner_and_worker_rejected(self):
        with patch('signalforge.runtime.storage_governance_failed_lease_disposition_v100.process_identity',
                   return_value=self.original['owner']):
            with self.assertRaisesRegex(RuntimeError,'OWNER_OR_WORKER_ACTIVE'):self.retire()

    def test_process_query_failure_fails_closed(self):
        with patch('signalforge.runtime.storage_governance_failed_lease_disposition_v100.process_identity',
                   side_effect=PermissionError('process_unproven')):
            with self.assertRaises(PermissionError):self.retire()

    def test_unsettled_allocation_and_active_recovery_rejected(self):
        for field in ('allocation_intents_settled','no_active_recovery_reference','forensic_evidence_verified'):
            self.plan[field]=False
            with self.assertRaisesRegex(RuntimeError,'STATE_UNPROVEN'):self.retire()
            self.plan[field]=True

    def test_insufficient_precommit_capacity_no_release(self):
        self.free[0]=self.g._required(self.g.index_snapshot())
        with self.assertRaisesRegex(RuntimeError,'STORAGE_ADMISSION_DENIED'):self.retire()
        self.assertEqual(sha(self.g.state_path),self.original_state)

    def test_interrupted_receipt_and_index_resume(self):
        for phase in ('after_staging','after_receipt','before_index','after_index'):
            self.setUp()
            def fault(p):
                if p==phase:raise RuntimeError('fault_'+phase)
            with self.assertRaisesRegex(RuntimeError,'fault_'):self.retire(inject=fault)
            index=self.g.index_snapshot()
            self.assertEqual(self.key in index.get('failed_lease_retirements',{}),phase=='after_index')
            self.assertEqual(self.g.snapshot()['leases'][self.key],self.original)
            self.retire()
            self.assertEqual(len(list((self.root/'failed_retirements').iterdir())),1)

    def test_atomic_index_failure_preserves_original_and_reuses_orphan(self):
        with patch.object(original,'durable_replace',side_effect=RuntimeError('index_fault')):
            with self.assertRaisesRegex(RuntimeError,'index_fault'):self.retire()
        self.assertEqual(sha(self.g.state_path),self.original_state)
        self.assertFalse(getattr(self.g.local,'retirement_commit',False))
        self.assertNotIn(self.key,self.g.index_snapshot().get('failed_lease_retirements',{}))
        self.retire()

    def test_partial_pending_preserved_and_rejected(self):
        directory=self.root/'failed_retirements';directory.mkdir()
        pending=directory/f'{self.key}_{digest(self.plan)}.json.pending';pending.write_bytes(b'partial')
        with self.assertRaisesRegex(RuntimeError,'PENDING_HASH_CONFLICT'):self.retire()
        self.assertEqual(pending.read_bytes(),b'partial');self.assertEqual(sha(self.g.state_path),self.original_state)

    def test_missing_or_tampered_receipt_blocks_admission(self):
        ref=self.retire();p=Path(ref['path']);p.write_bytes(p.read_bytes()+b'wrong')
        with self.assertRaisesRegex(RuntimeError,'RECEIPT_HASH_CONFLICT'):self.g.index_snapshot()

    def test_missing_receipt_fails_closed(self):
        ref=self.retire();p=Path(ref['path'])
        # Rename only this newly created fixture receipt to model a missing shard.
        preserved=p.with_suffix('.missing');p.rename(preserved)
        with self.assertRaises(OSError):self.g.index_snapshot()
        self.assertTrue(preserved.exists())

    def test_production_scope_cannot_expand_to_other_failed_lease(self):
        with patch.object(self.g,'fixture_mode',False):
            with self.assertRaisesRegex(RuntimeError,'ONLY_QUALIFIED_002_RETIREMENT_AUTHORIZED'):
                self.g.validate_plan(self.key,self.original,self.plan)

    def test_legacy_writer_reader_fails_closed_after_retirement(self):
        legacy=ArchiveVolumeGovernance(self.root,fixture_mode=True,free_provider=lambda:self.free[0])
        self.retire()
        with self.assertRaisesRegex(RuntimeError,'READER_UPGRADE_REQUIRED'):legacy.snapshot()
        with self.assertRaisesRegex(RuntimeError,'READER_UPGRADE_REQUIRED'):legacy.reserve_date(self.key,'2021-08-05',retry=True)
        with self.assertRaisesRegex(RuntimeError,'READER_UPGRADE_REQUIRED'):
            original.VolumeGovernance(self.root,fixture_mode=True,free_provider=lambda:self.free[0])

    def test_retired_reserve_resume_worker_and_mutations_rejected(self):
        self.retire();before=sha(self.g.state_path)
        calls=(lambda:self.g.reserve_date(self.key,'2021-08-05',retry=True),
               lambda:self.g.resume_reconcile(self.key,owner_identity={},manifest_sha256='a'*64,policy_sha256=self.g.policy.sha256),
               lambda:self.g.attach_worker(self.key),lambda:self.g.mark_failed(self.key,'reclassify'),
               lambda:self.g.safe_stop(self.key,'reclassify'),lambda:self.g.governed_mkdir(self.key,self.root/'new'),
               lambda:self.g.record_dependency_release(self.key,'missing','consumer',owner='x',evidence_sha256='a'*64,consumed_raw_sha256='b'*64))
        for operation in calls:
            with self.assertRaisesRegex(RuntimeError,'RETIRED_LEASE_OPERATION_DENIED'):operation()
        self.assertEqual(sha(self.g.state_path),before)

    def test_index_or_values_mutation_is_rejected(self):
        self.retire();before=sha(self.g.state_path)
        with self.assertRaisesRegex(RuntimeError,'ORIGINAL_LEASE_MUTATION_DENIED'):
            with self.g.transaction() as state:
                for lease in state['leases'].values():lease['status']='RUNNING'
        with self.assertRaisesRegex(RuntimeError,'INDEX_MUTATION_DENIED'):
            with self.g.transaction() as state:state['failed_lease_retirements'].clear()
        self.assertEqual(sha(self.g.state_path),before)

    def test_other_failed_hold_unaffected(self):
        with self.g.transaction() as state:state['leases']['other']=dict(self.original,run_id='other')
        baseline=self.g._required(self.g.index_snapshot());self.retire()
        self.assertEqual(baseline-self.g._required(self.g.index_snapshot()),held(self.original))
        self.assertEqual(self.g.snapshot()['leases']['other']['status'],'FAILED_BLOCKED')

    def test_receipt_physical_accounting_includes_pending(self):
        ref=self.retire();orphan=self.root/'failed_retirements/orphan.pending';orphan.write_bytes(b'forensic')
        accounting=self.g.metadata_accounting()
        self.assertEqual(accounting['retired_failed_lease_count'],1)
        self.assertEqual(accounting['retirement_file_count_including_pending'],2)
        self.assertGreater(accounting['retirement_receipt_physical_bytes'],ref['allocated_bytes'])

    def test_different_second_retirement_plan_rejected(self):
        self.retire();self.plan['note']='different_authorization'
        with self.assertRaisesRegex(RuntimeError,'DIFFERENT_PLAN'):self.retire()


class CompatibilityTests(unittest.TestCase):
    def test_only_guard_amendment_accepted(self):
        record=verify_amendment();self.assertTrue(source_matches(CORE,OLD_SHA))
        self.assertEqual(record['amended_sha256'],sha(CORE))
        self.assertFalse(source_matches(runner.ADDON,OLD_SHA))

    def test_original_calculation_controller_code_bodies_reused(self):
        for name in ('accept_worker','life','verify_complete'):
            self.assertIs(getattr(runner.batch.BatchController,name).__code__,
                          getattr(runner.accepted.batch.BatchController,name).__code__)
        self.assertIs(runner.continuation.advance.__code__,runner.accepted.continuation.advance.__code__)

    def test_new_sources_and_worker_binding(self):
        _,pins=runner.verify_predecessor()
        self.assertEqual(pins[CORE.relative_to(ROOT).as_posix()],sha(CORE))
        self.assertEqual(pins[runner.ADDON.relative_to(ROOT).as_posix()],sha(runner.ADDON))
        self.assertIs(runner.batch.ProductionVolumeGovernance,DispositionVolumeGovernance)
        self.assertEqual(runner.batch.__file__,runner.__file__)


class ControllerIntegrationTests(archive_fixtures.IntegrationTests):
    def setUp(self):
        archive_fixtures.EVIDENCE=ROOT/'artifacts/current_run/547_failed_lease_disposition_v100/tests/controller'
        archive_fixtures.EVIDENCE.mkdir(parents=True,exist_ok=True)
        with patch.object(archive_fixtures,'ArchiveVolumeGovernance',DispositionVolumeGovernance):
            super().setUp()
        with self.g.transaction() as state:
            state['leases'][self.lease]['permit']['controller_sha256']=sha(Path(runner.__file__))
            state['leases'][self.lease]['permit_sha256']=digest(state['leases'][self.lease]['permit'])
        permit=self.g.snapshot()['leases'][self.lease]['permit']
        self.m['plan']['permit']=permit;self.m['plan']['permit_sha256']=digest(permit)
        self.m['plan_sha256']=digest(self.m['plan'])
        self.controller=runner.batch.BatchController(self.g,self.m,self.path,selection_loader=self.selection,
            lifecycle_factory=self.life,worker_runner=self.worker,
            save=lambda m:archive_fixtures.fixtures.b.save_manifest(self.path,m,free_provider=lambda:self.fx.free[0]))

    def test_existing_controller_acceptance_and_archival_after_retirement(self):
        dead={'pid':2147483647,'start':1}
        failed={'status':'FAILED_BLOCKED','run_id':'superseded','active_date':None,'owner':dead,'workers':[],
            'permit':{'dates':['2021-08-04']},'accounting':{},'publication':None,
            'peak_cap':4096,'allocated_bytes':0,'stop_remaining':4096,'artifacts':{}}
        key='failed_fixture'
        with self.g.transaction() as state:state['leases'][key]=failed
        plan={'lease_id':key,'original_lease_sha256':digest(failed),'released_logical_bytes':held(failed),
            'volume_id':self.g.volume_id,'policy_sha256':self.g.policy.sha256,'implementation_sha256':sha(runner.ADDON),
            'replacement_coverage':{'2021-08-04':{'accepted':True,'identity_match':True,'raw_hash_reader_verification':True}},
            'forensic_evidence_verified':True,'no_active_recovery_reference':True,'allocation_intents_settled':True}
        self.g.retire_failed(key,plan,plan_sha256=digest(plan),authorize=True,verify_eligibility=lambda key:plan)
        self.controller.execute(self.m['plan_sha256'])
        self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,['2021-08-12','2025-08-15'])
        self.assertEqual(self.g.snapshot()['leases'][key],failed)
        self.assertIn('closed_archive',self.g.index_snapshot()['leases'][self.lease])


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--evidence-root',required=True)
    out=Path(parser.parse_args().evidence_root);out.mkdir(parents=True,exist_ok=True)
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in
                            (RetirementTests,CompatibilityTests,ControllerIntegrationTests))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    (out/'retirement_tests.json').write_text(json.dumps({'tests_run':result.testsRun,'failures':len(result.failures),
        'errors':len(result.errors),'details':[str(t)+': '+s for t,s in result.failures+result.errors],
        'live_retirement_executed':False,'historical_reconstruction_executed':False},indent=2)+'\n')
    raise SystemExit(0 if result.wasSuccessful() else 1)
