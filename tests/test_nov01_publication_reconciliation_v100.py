"""Native fixtures only; production reconstruction is never invoked."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import unittest
import uuid
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from tools.workflow.historical_replay import reconcile_nov01_prepublication_boundary_v100 as recovery
from tools.workflow.historical_replay.capacity_capped_production_recovery_batch_v100 import BatchController
from signalforge.runtime.storage_governance_v100 import digest, sha

spec=importlib.util.spec_from_file_location('accepted_production_fixtures',ROOT/'tests/test_production_recovery_execution_v100.py')
fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)
OUT=recovery.OUT/'focused_tests'


class PublicationTests(unittest.TestCase):
    def setUp(self):
        OUT.mkdir(parents=True,exist_ok=True);fixtures.EVIDENCE=OUT
        self.f=fixtures.ProductionTests();self.f.setUp()
        self.g,self.lease,self.life,self.date=self.f.g,self.f.lease,self.f.life,self.f.date
        staging,receipt,self.scratch=self.f.prepared()
        l=self.g.snapshot()['leases'][self.lease]
        registry={aid:{'path':a['path'],'identity':{k:a[k] for k in recovery.FIELDS}}
                  for aid,a in l['artifacts'].items() if not a['deleted']}
        worker=Path(l['artifacts'][self.scratch[0]]['path'])
        self.plan={'date':self.date,'attempt_id':self.f.attempt,'permit_sha256':l['permit_sha256'],
            'staging':str(staging),'accepted':str(self.life.root/'accepted'/self.date/self.f.attempt),
            'receipt_sha256':sha(staging/'acceptance_receipt.json'),'worker':str(worker),
            'worker_sha256':sha(worker),'artifacts':registry,'checkpoint':{'generation':0,'dates':{}},
            'accepted_accounting':{}}
        with self.g.transaction() as state:state['leases'][self.lease]['owner']={'pid':99999999,'start':1}
        self.original_reservation=l['peak_cap']

    def recover(self,inject=lambda phase:None):
        return recovery.recover_publication(self.g,self.lease,self.life,self.plan,authorized=True,inject=inject)

    def blocked(self,fn,reason):
        with self.assertRaisesRegex((RuntimeError,AssertionError,OSError),reason):fn()

    def crash(self,phase):
        def inject(observed):
            if phase==observed:raise InterruptedError('injected '+phase)
        self.blocked(lambda:self.recover(inject),'injected')

    def test_01_publication_only_preserves_scratch_and_reservation(self):
        with patch.object(self.life,'cleanup',side_effect=AssertionError('cleanup forbidden')), \
             patch.object(self.life,'reconstruct_once',side_effect=AssertionError('reconstruction forbidden')), \
             patch.object(self.life,'archive',side_effect=AssertionError('compression forbidden')):
            result=self.recover()
        l=self.g.snapshot()['leases'][self.lease]
        self.assertTrue(result['accounting_complete']);self.assertFalse(result['scratch_release_executed'])
        self.assertEqual(l['peak_cap'],self.original_reservation)
        self.assertEqual(l['status'],'RUNNING');self.assertEqual(l['active_date'],self.date)
        self.assertTrue(all(Path(l['artifacts'][aid]['path']).exists() for aid in self.scratch))
        self.assertFalse(Path(self.plan['staging']).exists())

    def test_02_retry_idempotent_checkpoint_and_receipt(self):
        first=self.recover();checkpoint=sha(self.life.ledger)
        second=self.recover()
        self.assertEqual(first['checkpoint_generation'],second['checkpoint_generation'])
        self.assertEqual(sha(self.life.ledger),checkpoint)
        self.assertEqual(sha(Path(self.plan['accepted'])/'acceptance_receipt.json'),self.plan['receipt_sha256'])

    def test_03_explicit_authorization_required(self):
        self.blocked(lambda:recovery.recover_publication(self.g,self.lease,self.life,self.plan),'AUTHORIZATION')
        self.assertIsNone(self.g.snapshot()['leases'][self.lease]['publication'])

    def test_04_live_owner_rejected(self):
        with self.g.transaction() as s:s['leases'][self.lease]['owner']=recovery.process_identity()
        self.blocked(lambda:recovery.verify_orphan(self.g,self.lease,self.life,self.plan),'SURVIVING_OWNER')

    def test_05_live_worker_rejected(self):
        with self.g.transaction() as s:s['leases'][self.lease]['workers']=[recovery.process_identity()]
        self.blocked(self.recover,'SURVIVING_WORKER')

    def test_06_changed_receipt_rejected(self):
        p=Path(self.plan['staging'])/'acceptance_receipt.json';p.write_bytes(p.read_bytes()+b' ')
        self.blocked(self.recover,'STAGED_RECEIPT_CHANGED')

    def test_07_corrupt_archive_rejected(self):
        p=next(Path(self.plan['staging']).glob('*.zst'));p.write_bytes(b'corrupt')
        self.blocked(self.recover,'')
        self.assertIsNone(self.g.snapshot()['leases'][self.lease]['publication'])

    def test_08_missing_archive_rejected(self):
        # Fixture-only unlink; no existing production artifact is touched.
        next(Path(self.plan['staging']).glob('*.zst')).unlink()
        self.blocked(self.recover,'')

    def test_09_changed_worker_rejected(self):
        Path(self.plan['worker']).write_bytes(b'changed')
        self.blocked(self.recover,'SEALED_WORKER_CHANGED')

    def test_10_foreign_path_rejected(self):
        self.plan['accepted']=str(self.life.root/'accepted'/'wrong-date'/self.f.attempt)
        self.blocked(self.recover,'EXACT_PUBLICATION_PATH')

    def test_11_conflicting_published_directory_rejected(self):
        Path(self.plan['accepted']).mkdir(parents=True)
        self.blocked(self.recover,'CONFLICTING_STAGING')

    def test_12_conflicting_intent_rejected(self):
        with self.g.transaction() as s:
            s['leases'][self.lease]['publication']={'date':self.date,'staging':self.plan['staging'],
                'accepted':self.plan['accepted'],'receipt_sha256':'0'*64,'state':'PROMOTION_PENDING'}
        self.blocked(self.recover,'CONFLICTING_PUBLICATION_INTENT')

    def test_13_insufficient_capacity_does_not_claim_or_publish(self):
        self.f.free[0]=self.g._required(self.g.snapshot())-1
        self.blocked(self.recover,'CAPACITY_INSUFFICIENT')
        l=self.g.snapshot()['leases'][self.lease]
        self.assertEqual(l['owner']['pid'],99999999);self.assertIsNone(l['publication'])

    def test_14_ownership_interruption_resume(self):
        self.crash('after_ownership');self.recover()

    def test_15_receipt_interruption_resume(self):
        self.crash('after_receipt');self.recover()

    def test_16_durable_intent_before_promotion_resume(self):
        with patch.object(self.life.store,'promote',side_effect=InterruptedError('injected promotion')):
            self.blocked(self.recover,'injected promotion')
        l=self.g.snapshot()['leases'][self.lease]
        self.assertEqual(l['publication']['state'],'PROMOTION_PENDING')
        self.assertTrue(Path(self.plan['staging']).exists());self.recover()

    def test_17_rename_interruption_resume(self):
        self.crash('after_rename');self.recover()

    def test_18_checkpoint_interruption_resume(self):
        self.crash('after_checkpoint');checkpoint=sha(self.life.ledger);self.recover()
        self.assertEqual(sha(self.life.ledger),checkpoint)

    def test_19_accounting_interruption_resume(self):
        self.crash('after_accounting');self.recover()

    def test_20_existing_controller_resume_published_compatible(self):
        self.recover()
        controller=BatchController(self.g,{},self.f.root/'unused.json',
            selection_loader=lambda date,permit:self.f.selection,lifecycle_factory=lambda *args,**kwargs:self.life)
        controller.resume_published(self.lease,self.date)
        verified=controller.verify_complete(self.lease,self.date)
        self.assertEqual(verified['receipt_sha256'],self.plan['receipt_sha256'])
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['status'],'BETWEEN_DATES')

    def test_21_failed_lease_rejected(self):
        self.g.safe_stop(self.lease,'fixture failure')
        self.blocked(self.recover,'ORPHAN_DATE_OR_LEASE_CONFLICT')

    def test_22_changed_registry_identity_rejected(self):
        self.plan['artifacts'][self.scratch[0]]['identity']['file_id']='wrong'
        self.blocked(self.recover,'SEALED_REGISTRY_CHANGED')

    def test_23_checkpoint_conflict_rejected(self):
        self.plan['checkpoint']['generation']=2
        self.blocked(self.recover,'CHECKPOINT_GENERATION_CONFLICT')


class AuthorizationTests(unittest.TestCase):
    def test_authorization_checked_before_loading_or_claiming(self):
        with patch.object(recovery,'live_context',side_effect=AssertionError('live access forbidden')):
            with self.assertRaisesRegex(RuntimeError,'EXPLICIT_PUBLICATION_AUTHORIZATION_REQUIRED'):
                recovery.execute(OUT/'missing_plan.json','0'*64,False)

    def envelope(self,**overrides):
        OUT.mkdir(parents=True,exist_ok=True)
        plan={'adapter_sha256':sha(Path(recovery.__file__)),'lease':recovery.LEASE,'date':recovery.DATE,
              'attempt_id':recovery.ATTEMPT,'worker_sha256':recovery.WORKER_SHA,'receipt_sha256':recovery.RECEIPT_SHA,
              'parent_plan_sha256':recovery.PARENT_SHA,'child_plan_sha256':recovery.CHILD_SHA,**overrides}
        m={'plan':plan,'plan_sha256':digest(plan)};path=OUT/('guard_'+uuid.uuid4().hex+'.json')
        recovery.b.save_manifest(path,m)
        return path,m

    def test_wrong_plan_hash_rejected_before_live_access(self):
        path,m=self.envelope()
        with patch.object(recovery,'live_context',side_effect=AssertionError('live access forbidden')):
            with self.assertRaisesRegex(RuntimeError,'EXPLICIT_RECOVERY_PLAN_HASH_REQUIRED'):
                recovery.execute(path,'0'*64,True)

    def test_other_date_rejected_before_live_access(self):
        path,m=self.envelope(date='2021-11-02')
        with patch.object(recovery,'live_context',side_effect=AssertionError('live access forbidden')):
            with self.assertRaisesRegex(RuntimeError,'EXACT_NOV01_RECOVERY_SCOPE_REQUIRED'):
                recovery.execute(path,m['plan_sha256'],True)


def main():
    class Result(unittest.TextTestResult):
        def __init__(self,*args):super().__init__(*args);self.records=[]
        def addSuccess(self,test):super().addSuccess(test);self.records.append({'test':test.id(),'status':'PASS'})
        def addFailure(self,test,error):super().addFailure(test,error);self.records.append({'test':test.id(),'status':'FAIL','detail':self._exc_info_to_string(error,test)})
        def addError(self,test,error):super().addError(test,error);self.records.append({'test':test.id(),'status':'ERROR','detail':self._exc_info_to_string(error,test)})
    suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (PublicationTests,AuthorizationTests)])
    result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(suite)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'test_results.json').write_text(json.dumps({'tests_run':result.testsRun,'failures':len(result.failures),
        'errors':len(result.errors),'tests':result.records},indent=2)+'\n',encoding='utf-8')
    return 0 if result.wasSuccessful() else 1


if __name__=='__main__':raise SystemExit(main())
