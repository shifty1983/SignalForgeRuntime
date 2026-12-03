"""Focused promotion regressions, only fresh synthetic fixture files."""
import argparse
import json
import os
from pathlib import Path
import sys
import subprocess
import threading
import time
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from signalforge.runtime.storage_governance_v100 import VolumeGovernance, StorageBlocked, digest, sha, GIB, NativeFile
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import MANIFEST_SHA,CALLS_SHA
from tools.workflow.historical_replay.storage_governed_stage05_atomic_compatibility_v100 import Stage05AtomicReplacementLifecycle

EVIDENCE=None
DATA=b'{"candidate_key":"synthetic","decision_date":"2021-08-12"}\n'


class Interruption(Exception):pass


class Promotion(unittest.TestCase):
    def setUp(self):
        self.root=ROOT/'artifacts/sg529'/EVIDENCE.name/uuid.uuid4().hex[:8]
        self.root.mkdir(parents=True)
        self.free=[200*GIB]
        self.g=VolumeGovernance(self.root/'volume',fixture_mode=True,free_provider=lambda:self.free[0])
        self.date='2021-08-12'
        self.p={'run_id':uuid.uuid4().hex,'scope':'BOUNDED_BATCH','dates':[self.date],
            'manifest_sha256':MANIFEST_SHA,'call_inputs_sha256':CALLS_SHA,'binding_sha256':'3'*64,
            'policy_sha256':self.g.policy.sha256,'retained_cap':1024**2,'date_caps':{self.date:1024**2},
            'max_attempts':1,'retry_dates':[],'expires_epoch':time.time()+3600,'known_writers':True}
        self.lease=self.g.admit_batch(self.p,accepted_permit_sha256=digest(self.p),owned_root=self.root/'run',peak_cap=2*1024**2)
        self.attempt=self.g.reserve_date(self.lease,self.date)
        producer={'path':'synthetic','version':'v100','sha256':'1'*64,'configuration_sha256':'2'*64}
        selection={'decision_date':self.date,'metadata':{'05_OPPORTUNITY.COMPLETE.json':{'output':{'sha256':__import__('hashlib').sha256(DATA).hexdigest()}}}}
        self.life=Stage05AtomicReplacementLifecycle(self.g,self.lease,producer,fixture_mode=True,selection=selection)
        self.target=self.life.root/'.work'/self.date/self.attempt/'replay_1'/self.date/'opportunity.jsonl'
        self.source=self.target.with_suffix('.jsonl.tmp')

    def prepare(self):
        with self.life.io_scope():
            self.source.parent.mkdir(parents=True)
            self.source.write_bytes(DATA)
        return self.g.find_artifact(self.lease,self.source)

    def test_permitted_stage05_path_replace(self):
        aid=self.prepare();before=self.g.snapshot()['leases'][self.lease]['allocated_bytes']
        with NativeFile(self.source,self.life.root) as h:identity=h.info['file_id']
        with self.life.io_scope():returned=self.source.replace(self.target)
        self.assertEqual(returned,self.target);self.assertFalse(self.source.exists())
        self.assertEqual(self.target.read_bytes(),DATA)
        a=self.g.artifact(self.lease,aid)
        self.assertEqual(a['file_id'],identity);self.assertEqual(a['path'],str(self.target))
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['allocated_bytes'],before)
        self.assertEqual(a['stored_sha256'],sha(self.target))

    def test_existing_destination_forbidden(self):
        self.prepare()
        with self.life.io_scope():self.target.write_bytes(b'protected target')
        with self.assertRaises(StorageBlocked):self.life.promote_stage05(self.source,self.target)
        self.assertEqual(self.target.read_bytes(),b'protected target');self.assertTrue(self.source.exists())

    def test_cross_boundary_and_unbound_target_forbidden(self):
        self.prepare()
        for target in [self.root/'outside.jsonl',self.target.with_name('other.jsonl'),self.target.parent/'..'/'opportunity.jsonl']:
            with self.assertRaises(StorageBlocked):self.life.promote_stage05(self.source,target)
        self.assertFalse((self.root/'outside.jsonl').exists())

    def test_direct_os_replace_still_forbidden(self):
        self.prepare()
        with self.life.io_scope():
            with self.assertRaises(StorageBlocked):os.replace(self.source,self.target)
            with self.assertRaises(StorageBlocked):os.rename(self.source,self.target)
            with self.assertRaises(StorageBlocked):self.source.rename(self.target)
        self.assertTrue(self.source.exists());self.assertFalse(self.target.exists())

    def test_insufficient_capacity_before_intent(self):
        self.prepare();self.free[0]=self.g._required(self.g.snapshot())-1
        with self.assertRaises(StorageBlocked):self.life.promote_stage05(self.source,self.target)
        self.assertTrue(self.source.exists());self.assertFalse(self.target.exists())
        self.assertFalse(self.g.snapshot()['leases'][self.lease].get('file_promotions'))

    def test_interrupted_intent_resume(self):
        self.prepare()
        def fault(stage):
            if stage=='after_intent':raise Interruption(stage)
        with self.assertRaises(Interruption):self.life.promote_stage05(self.source,self.target,inject=fault)
        self.assertTrue(self.source.exists());self.assertFalse(self.target.exists())
        p=self.life.promote_stage05(self.source,self.target)
        self.assertEqual(p['state'],'COMPLETE');self.assertEqual(p['allocation_delta_bytes'],0)

    def test_interrupted_rename_resume_and_idempotence(self):
        aid=self.prepare()
        def fault(stage):
            if stage=='after_rename':raise Interruption(stage)
        with self.assertRaises(Interruption):self.life.promote_stage05(self.source,self.target,inject=fault)
        self.assertFalse(self.source.exists());self.assertTrue(self.target.exists())
        self.assertEqual(self.g.artifact(self.lease,aid)['path'],str(self.source))
        p=self.life.promote_stage05(self.source,self.target)
        before=sha(self.g.state_path);p2=self.life.promote_stage05(self.source,self.target)
        self.assertEqual(p,p2);self.assertEqual(sha(self.g.state_path),before)
        self.assertEqual(self.g.artifact(self.lease,aid)['path'],str(self.target))

    def test_insufficient_capacity_after_intent(self):
        self.prepare()
        def reduce(stage):
            if stage=='after_intent':self.free[0]=self.g._required(self.g.snapshot())-1
        with self.assertRaises(StorageBlocked):self.life.promote_stage05(self.source,self.target,inject=reduce)
        self.assertTrue(self.source.exists());self.assertFalse(self.target.exists())
        self.free[0]=200*GIB
        self.assertEqual(self.life.promote_stage05(self.source,self.target)['state'],'COMPLETE')

    def test_both_paths_on_resume_forbidden(self):
        self.prepare()
        def fault(stage):
            if stage=='after_intent':raise Interruption(stage)
        with self.assertRaises(Interruption):self.life.promote_stage05(self.source,self.target,inject=fault)
        with self.life.io_scope():self.target.write_bytes(DATA)
        with self.assertRaises(StorageBlocked):self.life.promote_stage05(self.source,self.target)
        self.assertTrue(self.source.exists());self.assertTrue(self.target.exists())

    def test_oracle_or_source_identity_change_forbidden(self):
        self.prepare();self.source.write_bytes(b'tampered')
        with self.assertRaises(StorageBlocked):self.life.promote_stage05(self.source,self.target)
        self.assertFalse(self.target.exists())

    def test_unknown_replacement_thread_forbidden(self):
        self.prepare();errors=[]
        with self.life.io_scope():
            def replace():
                try:self.source.replace(self.target)
                except StorageBlocked as e:errors.append(str(e))
            t=threading.Thread(target=replace);t.start();t.join(timeout=5)
        self.assertEqual(errors,['STAGE05_UNKNOWN_REPLACEMENT_THREAD'])

    def test_actual_process_exit_after_rename_resume(self):
        aid=self.prepare()
        script='''import sys,os,json
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/'src')]
from signalforge.runtime.storage_governance_v100 import VolumeGovernance
from tools.workflow.historical_replay.storage_governed_stage05_atomic_compatibility_v100 import Stage05AtomicReplacementLifecycle
g=VolumeGovernance(sys.argv[1],fixture_mode=True);lease=sys.argv[2];g.attach_worker(lease)
life=Stage05AtomicReplacementLifecycle(g,lease,json.loads(sys.argv[3]),fixture_mode=True,selection=json.loads(sys.argv[4]))
def crash(stage):
 if stage=='after_rename':os._exit(73)
life.promote_stage05(Path(sys.argv[5]),Path(sys.argv[6]),inject=crash)
'''
        p=subprocess.run([sys.executable,'-B','-c',script,str(self.g.root),self.lease,json.dumps(self.life.producer),json.dumps(self.life.selection),str(self.source),str(self.target)],cwd=ROOT,capture_output=True,timeout=30)
        self.assertEqual(p.returncode,73,p.stderr.decode(errors='replace'))
        self.assertFalse(self.source.exists());self.assertTrue(self.target.exists())
        self.assertEqual(self.g.artifact(self.lease,aid)['path'],str(self.source))
        owner=self.g.snapshot()['leases'][self.lease]['owner']
        self.g.resume_reconcile(self.lease,owner_identity=owner,manifest_sha256=MANIFEST_SHA,policy_sha256=self.g.policy.sha256)
        self.assertEqual(self.life.promote_stage05(self.source,self.target)['state'],'COMPLETE')
        self.assertEqual(self.g.artifact(self.lease,aid)['path'],str(self.target))


def main():
    global EVIDENCE
    p=argparse.ArgumentParser();p.add_argument('--evidence-root',required=True);args=p.parse_args()
    EVIDENCE=Path(args.evidence_root).absolute();assert not EVIDENCE.exists();EVIDENCE.mkdir(parents=True)
    class Result(unittest.TextTestResult):
        def __init__(self,*args):super().__init__(*args);self.records=[]
        def addSuccess(self,test):super().addSuccess(test);self.records.append({'test':test._testMethodName,'status':'PASS'})
        def addError(self,test,err):super().addError(test,err);self.records.append({'test':test._testMethodName,'status':'ERROR','detail':self._exc_info_to_string(err,test)})
        def addFailure(self,test,err):super().addFailure(test,err);self.records.append({'test':test._testMethodName,'status':'FAIL','detail':self._exc_info_to_string(err,test)})
    result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.defaultTestLoader.loadTestsFromTestCase(Promotion))
    (EVIDENCE/'regression_results.json').write_text(json.dumps({'tests_run':result.testsRun,'passed':sum(r['status']=='PASS' for r in result.records),'failures':len(result.failures),'errors':len(result.errors),'tests':result.records},indent=2)+'\n',encoding='utf-8')
    return 0 if result.wasSuccessful() else 1


if __name__=='__main__':raise SystemExit(main())
