"""Focused controller tests using accepted Gate535 native storage fixtures.

No historical calculations, provider calls or historical batch execution.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
spec=importlib.util.spec_from_file_location('accepted_scratch_tests',ROOT/'tests/test_date_owned_scratch_release_v100.py')
f=importlib.util.module_from_spec(spec);spec.loader.exec_module(f)
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b
from signalforge.runtime.storage_governance_v100 import canonical,digest,sha,process_identity

EVIDENCE=None

class SelectionTests(unittest.TestCase):
    def test_ordered_selection_excludes_accepted(self):
        rows=[{'decision_date':d} for d in ['2025-08-15','2021-08-13','2021-08-12']]
        self.assertEqual(b.choose_dates(rows,{'2021-08-12'},2),['2021-08-13','2025-08-15'])
    def test_invalid_limits_and_duplicate_dates(self):
        for limit in (0,9,1254,True):
            with self.assertRaises(RuntimeError):b.choose_dates([{'decision_date':'2021-08-12'}],{},limit)
        with self.assertRaises(RuntimeError):b.choose_dates([{'decision_date':'x'}]*2,{},1)
    def test_frozen_configuration_qualification_august_4_and_5(self):
        for date in ('2021-08-04','2021-08-05'):
            self.assertIn('valuation_stage08_12.jsonl',b.qualification(date))
    def test_reader_code_reused_without_audit_file(self):
        proof={};callback=b.reader_callback(proof)
        self.assertIs(callback.__code__,b.readers.reader_validation.__code__)
        callback.__globals__['write'](None,{'reader':True});self.assertEqual(proof,{'reader':True})

class ControllerTests(unittest.TestCase):
    def setUp(self):
        f.old.EVIDENCE=EVIDENCE
        original=f.old.ProductionVolumeGovernance.admit_batch
        def admit(g,p,**kw):
            p.update(retained_cap=b.RETAINED_CAP,date_caps={d:b.DATE_CAP for d in p['dates']},phase_caps=b.PHASE_CAPS,
                     controller_sha256=sha(Path(b.__file__)))
            kw.update(accepted_permit_sha256=digest(p),peak_cap=b.PEAK_CAP)
            return original(g,p,**kw)
        with patch.object(f.old.ProductionVolumeGovernance,'admit_batch',admit):
            self.fx=f.ScratchTests('test_scratch_sequential_dates');self.fx.setUp()
        self.g=self.fx.g;self.lease=self.fx.lease
        with self.g.transaction() as state:
            l=state['leases'][self.lease];l.update(active_date=None,status='ADMITTED',dates={})
        permit=self.g.snapshot()['leases'][self.lease]['permit']
        plan={'permit':permit,'permit_sha256':digest(permit),'dates':permit['dates'],'whole_history_authorized':False,
              'source_pins':{},'owned_root':str(self.fx.life.root)}
        self.m={'plan':plan,'plan_sha256':digest(plan),'lease':self.lease,'phase':'PREFLIGHT_READY',
                'blockers':[],'completed':{},'recovery_executed':False}
        self.path=self.fx.root/'batch_manifest.json';self.calls=[]
        self.controller=b.BatchController(self.g,self.m,self.path,selection_loader=self.selection,
            lifecycle_factory=self.life,worker_runner=self.worker,save=lambda m:b.save_manifest(self.path,m,free_provider=lambda:self.fx.free[0]))

    def selection(self,date,permit):return {'decision_date':date,'binding':{'producer_configuration_group':'fixture'}}
    def life(self,g,lease,producer,**kw):
        life=b.DateOwnedScratchRecoveryLifecycle(g,lease,f.old.PRODUCER,fixture_mode=True,**kw)
        def accept(result,attempt,*,reader_validator,inject):
            self.assertIs(inject,b.ProductionRecoveryLifecycle.accept_production_date.__kwdefaults__['inject'])
            self.fx.date=life.selection['decision_date'];self.fx.attempt=g.snapshot()['leases'][lease]['dates'][self.fx.date]['attempt_id']
            self.fx.selection=life.selection;self.fx.life=life
            marker=attempt/'worker_result_production_v100.json';aid=g.find_artifact(lease,marker)
            staging=life.root/'.work'/self.fx.date/('publish_'+self.fx.attempt)
            rec,keeper=life.archive(marker,staging/'worker__result.zst',1024**2);g.bind_keeper(lease,aid,keeper)
            original=life.atomic_json
            def with_marker(path,value):
                if Path(path).name=='acceptance_receipt.json':
                    value['artifacts']['worker/result.json']=rec
                    value['storage_artifacts']['worker/result.json']=g.artifact(lease,keeper)
                return original(path,value)
            life.atomic_json=with_marker
            scratch=self.fx.accepted_scratch();accepted=life.root/'accepted'/self.fx.date/self.fx.attempt
            a=g.artifact(lease,aid)
            g.record_dependency_release(lease,aid,'archive_and_reader_validation',owner=self.fx.p['run_id'],
                evidence_sha256=sha(accepted/'acceptance_receipt.json'),consumed_raw_sha256=a['raw_sha256'])
            life.cleanup(scratch+[aid]);g.finish_date(lease,self.fx.date)
            return {'fixture_publication':True}
        life.accept_production_date=accept
        return life

    def worker(self,g,lease,date,path):
        self.calls.append(date);l=g.snapshot()['leases'][lease]
        self.assertEqual(l['active_date'],date)
        life=self.life(g,lease,None,selection=self.selection(date,l['permit']),batch_inventory=self.fx.reference)
        marker=life.root/'.work'/date/l['dates'][date]['attempt_id']/'worker_result_production_v100.json'
        g.governed_mkdir(lease,marker.parent);aid=life.declare(marker,cap=1024**2,phase_role='EVIDENCE')
        value={'decision_date':date,'execution_mode':b.MODE,'core_sha256':b.base.CORE_SHA,'manifest_sha256':b.base.MANIFEST_SHA,
               'second_replay_executed':False,'batch_inventory':self.fx.reference,'result':{'fixture':True}}
        with g.governed_open(lease,aid) as w:w.write(canonical(value))
        return {'fixture_worker':True}

    def prepare_published(self,phase=None):
        self.fx.date='2021-08-12';self.fx.attempt=self.g.reserve_date(self.lease,self.fx.date)
        self.fx.selection=self.selection(self.fx.date,self.fx.p);self.fx.new_life()
        if phase=='after_rename':
            staging,receipt,scratch=self.fx.prepared()
            def fault(p):
                if p==phase:raise RuntimeError('injected')
            with self.assertRaises(RuntimeError):self.fx.life.publish(staging,self.fx.life.root/'accepted'/self.fx.date/self.fx.attempt,self.fx.date,inject=fault)
            return scratch
        scratch=self.fx.accepted_scratch()
        if phase=='after_delete':
            def fault(p):
                if p==phase:raise RuntimeError('injected')
            with self.assertRaises(RuntimeError):self.fx.life.cleanup(scratch,inject=fault)
        else:
            self.fx.life.cleanup(scratch);self.g.finish_date(self.lease,self.fx.date)
        return scratch

    def test_two_dates_and_idempotent_complete_resume(self):
        self.controller.execute(self.m['plan_sha256'])
        self.assertEqual(self.calls,['2021-08-12','2025-08-15']);self.assertEqual(self.m['phase'],'COMPLETE')
        before=self.path.read_bytes();ledger=sha(self.fx.life.ledger)
        self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,['2021-08-12','2025-08-15']);self.assertEqual(sha(self.fx.life.ledger),ledger)
        self.assertEqual(self.path.read_bytes(),before)
    def test_skip_existing_complete_partition(self):
        self.prepare_published();self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,['2025-08-15'])
    def test_resume_interrupted_atomic_publication(self):
        self.prepare_published('after_rename');self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,['2025-08-15']);self.assertEqual(self.m['phase'],'COMPLETE')
    def test_resume_interrupted_cleanup_after_native_delete(self):
        self.prepare_published('after_delete');self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,['2025-08-15']);self.assertEqual(self.m['phase'],'COMPLETE')
    def test_partial_date_preserved_without_reconstruction(self):
        self.g.reserve_date(self.lease,'2021-08-12')
        with self.assertRaisesRegex(RuntimeError,'PARTIAL_DATE_REQUIRES_EXPLICIT_RETRY_GATE'):
            self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,[]);self.assertEqual(self.g.snapshot()['leases'][self.lease]['status'],'FAILED_BLOCKED')
    def test_no_execution_without_matching_plan_hash(self):
        before=self.g.snapshot()
        with self.assertRaisesRegex(RuntimeError,'EXPLICIT_PLAN_HASH_REQUIRED'):self.controller.execute('0'*64)
        self.assertEqual(before,self.g.snapshot());self.assertEqual(self.calls,[])
    def test_admission_recovery_requires_explicit_resume(self):
        self.m['lease']=None
        with self.assertRaisesRegex(RuntimeError,'EXPLICIT_ADMISSION_RESUME_REQUIRED'):self.controller.execute(self.m['plan_sha256'])
        self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(self.calls,['2021-08-12','2025-08-15'])
    def test_insufficient_space_before_worker(self):
        self.fx.free[0]=self.g._required(self.g.snapshot())-1
        with self.assertRaisesRegex(RuntimeError,'STORAGE_ADMISSION_DENIED'):self.controller.execute(self.m['plan_sha256'])
        self.assertEqual(self.calls,[])
    def test_concurrent_reservations_and_floor(self):
        c=b.capacity_evidence(self.g)
        self.assertEqual(c['hard_floor_bytes'],70*b.GIB);self.assertEqual(c['reserve_bytes'],5*b.GIB)
        self.assertEqual(c['required_free_bytes'],self.g._required(self.g.snapshot(),extra=b.PEAK_CAP+self.g.policy.stop_budget))
        self.assertGreater(c['required_free_bytes'],88*b.GIB)
    def test_bad_worker_result_preserves_failure(self):
        original=self.controller.worker_runner
        def bad(g,lease,date,path):
            original(g,lease,date,path)
            l=g.snapshot()['leases'][lease];marker=self.fx.life.root/'.work'/date/l['dates'][date]['attempt_id']/'worker_result_production_v100.json'
            marker.write_bytes(b'{}')
            return {'fixture_worker':True}
        self.controller.worker_runner=bad
        with self.assertRaisesRegex(RuntimeError,'WORKER_RESULT_HASH_CONFLICT'):self.controller.execute(self.m['plan_sha256'])
        self.assertEqual(self.m['phase'],'FAILED_BLOCKED');self.assertEqual(len(self.calls),1)
    def test_single_worker_guard_preserved(self):
        self.g.reserve_date(self.lease,'2021-08-12');self.g.attach_worker(self.lease)
        with self.assertRaisesRegex(RuntimeError,'SINGLE_WORKER_REQUIRED'):self.g.attach_worker(self.lease)
    def test_manifest_integrity_and_stale_control_temp(self):
        b.save_manifest(self.path,self.m,free_provider=lambda:self.fx.free[0]);self.assertEqual(b.load_manifest(self.path),self.m)
        data=json.loads(self.path.read_text());data['manifest']['phase']='FORGED';self.path.write_text(json.dumps(data))
        with self.assertRaisesRegex(RuntimeError,'BATCH_MANIFEST_HASH_CONFLICT'):b.load_manifest(self.path)
    def test_failed_reservations_not_automatically_released(self):
        self.g.safe_stop(self.lease,'fixture_failure');before=self.g.snapshot()
        with self.assertRaisesRegex(RuntimeError,'FAILED_EVIDENCE_REQUIRES_SEPARATE_DISPOSITION'):
            self.controller.execute(self.m['plan_sha256'],resume=True)
        self.assertEqual(before,self.g.snapshot());self.assertEqual(self.calls,[])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--evidence-root',required=True);args=p.parse_args()
    EVIDENCE=Path(args.evidence_root).absolute();EVIDENCE.mkdir(parents=True,exist_ok=True)
    suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (SelectionTests,ControllerTests)])
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    (EVIDENCE/'controller_tests.json').write_text(json.dumps({'tests_run':result.testsRun,'passed':result.testsRun-len(result.errors)-len(result.failures),
        'errors':len(result.errors),'failures':len(result.failures),'historical_reconstruction_executed':False,
        'controller_sha256':sha(Path(b.__file__)),'details':[str(t)+': '+s for t,s in result.errors+result.failures]},indent=2)+'\n',encoding='utf-8')
    raise SystemExit(0 if result.wasSuccessful() else 1)
