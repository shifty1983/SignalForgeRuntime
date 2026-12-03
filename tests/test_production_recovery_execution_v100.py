"""Production-mode failures use fresh fixtures only; existing evidence survives."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'src')]
sys.dont_write_bytecode = True
from signalforge.runtime.storage_governance_v100 import NativeFile, digest, sha, GIB, RetentionClass as RC
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance, MODE, EXTENT
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import MANIFEST_SHA, CALLS_SHA, FULL_CHAIN, GovernedRecoveryLifecycle
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import ProductionRecoveryLifecycle, QUALIFICATION_SHA

EVIDENCE = None
PRODUCER = {'path':'synthetic/accepted','version':'v100','sha256':'1'*64,'configuration_sha256':'2'*64}


class ProductionTests(unittest.TestCase):
    def setUp(self):
        global EVIDENCE
        # The package runner supplies an evidence root. Direct pytest imports do
        # not run main(), so give isolated tests a package-owned fixture root.
        if EVIDENCE is None:
            EVIDENCE = ROOT/'artifacts/sg534'/('pytest_evidence_'+uuid.uuid4().hex[:12])
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        self.root = ROOT/'artifacts/sg534'/uuid.uuid4().hex[:12]
        self.root.mkdir(parents=True)
        self.free = [200*GIB]
        self.g = ProductionVolumeGovernance(self.root/'volume',fixture_mode=True,free_provider=lambda:self.free[0])
        self.date = '2021-08-12'
        inventory = EVIDENCE/(uuid.uuid4().hex+'.json')
        inventory.write_text(json.dumps({'manifest_sha256':MANIFEST_SHA,'execution_mode':MODE,'protected_hashes':{'fixture':'1'*64}}),encoding='utf-8')
        self.reference = {'path':str(inventory),'sha256':sha(inventory)}
        self.p = {'run_id':uuid.uuid4().hex,'scope':'BOUNDED_BATCH','dates':[self.date],
            'manifest_sha256':MANIFEST_SHA,'call_inputs_sha256':CALLS_SHA,'binding_sha256':'3'*64,
            'policy_sha256':self.g.policy.sha256,'retained_cap':16*1024**2,'date_caps':{self.date:32*1024**2},
            'max_attempts':1,'retry_dates':[],'expires_epoch':time.time()+3600,'known_writers':True,
            'execution_mode':MODE,'extent_bytes':EXTENT,'determinism_qualification_sha256':QUALIFICATION_SHA,
            'extent_writer_sha256':sha(ROOT/'src/signalforge/runtime/storage_governed_extent_writer_v100.py'),
            'production_lifecycle_sha256':sha(ROOT/'tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py'),
            'batch_inventory':self.reference}
        self.lease = self.g.admit_batch(self.p,accepted_permit_sha256=digest(self.p),owned_root=self.root/'run',peak_cap=48*1024**2)
        self.attempt = self.g.reserve_date(self.lease,self.date)
        self.selection = {'decision_date':self.date,'binding':{'producer_configuration_group':'fixture'}}
        self.life = ProductionRecoveryLifecycle(self.g,self.lease,PRODUCER,fixture_mode=True,
            selection=self.selection,batch_inventory=self.reference)

    def blocked(self, fn):
        with self.assertRaises((RuntimeError,OSError,ValueError,TypeError,AssertionError)):
            fn()

    def writer(self,name='test.jsonl',cap=16*1024**2,mode='xb',newline=None):
        p = self.life.root/'.work'/self.date/name
        self.g.governed_mkdir(self.lease,p.parent)
        aid = self.life.declare(p,cap=cap)
        w = self.g.governed_open(self.lease,aid,mode,encoding='utf-8' if 'b' not in mode else None,newline=newline)
        return p,aid,w

    def prepared(self):
        staging = self.life.root/'.work'/self.date/('publish_'+self.attempt)
        artifacts,keepers,scratch = {},{},[]
        for name in sorted(FULL_CHAIN):
            p,aid,w = self.writer(name)
            with w:w.write(b'{"candidate_key":"fixture"}\n')
            record,k = self.life.archive(p,staging/(name+'.zst'),1024**2)
            self.g.bind_keeper(self.lease,aid,k)
            artifacts[name],keepers[name] = record,k;scratch.append(aid)
        registry = self.g.snapshot()['leases'][self.lease]['artifacts']
        receipt = {'receipt_version':'production_single_pass_v100','execution_mode':MODE,'second_replay_executed':False,
            'qualification_package_sha256':QUALIFICATION_SHA,'batch_inventory':self.reference,
            'decision_date':self.date,'manifest_sha256':MANIFEST_SHA,'storage_policy_sha256':self.g.policy.sha256,
            'core_sha256':__import__('tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100',fromlist=['CORE_SHA']).CORE_SHA,
            'producer_configuration_group':'fixture','required_checks':{k:True for k in
                ('stage12_exact_parity','stage13_exact_parity','candidate_identity','qualified_determinism','reader_compatibility','full_chain_retained')},
            'artifacts':artifacts,'storage_artifacts':{name:registry[k] for name,k in keepers.items()}}
        self.life.atomic_json(staging/'acceptance_receipt.json',receipt)
        return staging,receipt,scratch

    def test_01_implicit_mode_rejected(self):
        with self.g.transaction() as s:s['leases'][self.lease]['permit'].pop('execution_mode')
        self.blocked(lambda:self.writer())

    def test_02_exact_utf8_newlines_and_cross_extent(self):
        for index,newline in enumerate((None,'','\n','\r\n','\r')):
            p,aid,w = self.writer(str(index)+'.jsonl',mode='w',newline=newline)
            text = ('{"unicode":"é雪","row":1}\n' * 90000)
            with w:
                w.write(text);w.write(text)
            expected = (text+text).replace('\n',os.linesep if newline is None else newline or '\n').encode('utf-8')
            self.assertEqual(p.read_bytes(),expected)
            self.assertEqual(self.g.artifact(self.lease,aid)['stored_sha256'],hashlib.sha256(expected).hexdigest())
            self.assertEqual(w._size,len(expected))

    def test_03_empty_and_binary_large_write(self):
        p,aid,w = self.writer();w.close();self.assertEqual(p.read_bytes(),b'')
        p,aid,w = self.writer('large.bin');data=b'abc\x00\xff'*(EXTENT//5+4000)
        with w:w.write(data)
        self.assertEqual(p.read_bytes(),data)

    def test_04_physical_tail_trim_preserves_eof(self):
        p,aid,w = self.writer();w.write(b'a'*1777)
        self.assertGreaterEqual(self.g.artifact(self.lease,aid)['allocated_bytes'],EXTENT)
        w.close()
        with NativeFile(p,self.life.root) as h:
            self.assertLessEqual(h.info['allocated_bytes'],self.g.allocation_unit)
            self.assertEqual(h.info['logical_bytes'],1777)
            self.assertEqual(h.hash(),hashlib.sha256(b'a'*1777).hexdigest())

    def test_05_capacity_before_extension(self):
        p,aid,w=self.writer();w.write(b'a')
        before=self.g.artifact(self.lease,aid)['allocated_bytes']
        self.free[0]=self.g._required(self.g.snapshot())-1
        self.blocked(lambda:w.write(b'a'*EXTENT))
        self.assertEqual(self.g.artifact(self.lease,aid)['allocated_bytes'],before)
        self.assertNotEqual(self.g.artifact(self.lease,aid)['hash_state'],'SEALED_EXACT')
        w._stream.close()

    def test_06_artifact_cap_before_write(self):
        p,aid,w=self.writer(cap=4096)
        self.blocked(lambda:w.write(b'a'*4097))
        self.assertEqual(p.stat().st_size,0);w.close(seal=False)

    def test_07_owner_thread_and_raw_descriptor_rejected(self):
        p,aid,w=self.writer();errors=[]
        def other():
            try:w.write(b'bad')
            except RuntimeError as e:errors.append(str(e))
        t=threading.Thread(target=other);t.start();t.join()
        self.assertTrue(errors);self.blocked(w.fileno);self.blocked(lambda:w.truncate(0));w.close()

    def test_08_revocation_inside_extent(self):
        p,aid,w=self.writer();w.write(b'a')
        self.g.safe_stop(self.lease,'fixture_revocation')
        self.blocked(lambda:w.write(b'b'));self.blocked(w.flush)
        self.assertNotEqual(self.g.artifact(self.lease,aid)['hash_state'],'SEALED_EXACT');w._stream.close()

    def test_09_failed_claim_no_authority_or_release(self):
        p,aid,w=self.writer()
        def inject(phase):
            if phase=='after_claim':raise RuntimeError('injected')
        self.g.extent_inject=inject
        self.blocked(lambda:w.write(b'a'))
        a=self.g.artifact(self.lease,aid)
        self.assertEqual(a['extent_intent']['state'],'PENDING');self.assertEqual(a['pending_allocation'],EXTENT)
        self.assertEqual(a['allocated_bytes'],0);w._stream.close()
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['peak_cap'],48*1024**2)

    def test_10_native_allocation_crash_and_resume(self):
        p = self.life.root/'.work'/self.date/'crash.bin';self.g.governed_mkdir(self.lease,p.parent)
        aid=self.life.declare(p)
        config={'state':str(self.g.root),'lease':self.lease,'aid':aid}
        script="""import json,os,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/'src')]
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance
c=json.loads(sys.argv[1]);g=ProductionVolumeGovernance(c['state'],fixture_mode=True);g.attach_worker(c['lease'])
g.extent_inject=lambda phase:os._exit(73) if phase=='after_allocation' else None
w=g.governed_open(c['lease'],c['aid']);w.write(b'a')
"""
        child=subprocess.run([sys.executable,'-B','-c',script,json.dumps(config)],cwd=ROOT,capture_output=True,timeout=30)
        self.assertEqual(child.returncode,73,child.stderr.decode(errors='replace'))
        a=self.g.artifact(self.lease,aid)
        self.assertEqual(a['extent_intent']['state'],'PENDING');self.assertGreaterEqual(a['allocated_bytes'],EXTENT)
        self.assertEqual(a['hash_state'],'PENDING_NO_AUTHORITY')
        l=self.g.snapshot()['leases'][self.lease]
        self.g.resume_reconcile(self.lease,owner_identity=l['owner'],manifest_sha256=MANIFEST_SHA,policy_sha256=self.g.policy.sha256)
        self.assertEqual(self.g.artifact(self.lease,aid)['allocated_bytes'],a['allocated_bytes'])
        self.blocked(lambda:self.g.reserve_date(self.lease,self.date,retry=True))

    def test_11_publication_interruption_and_resume(self):
        staging,receipt,scratch=self.prepared();accepted=self.life.root/'accepted'/self.date/self.attempt
        def fault(phase):
            if phase=='after_rename':raise RuntimeError('interrupted')
        self.blocked(lambda:self.life.publish(staging,accepted,self.date,inject=fault))
        cp,a=self.life.resume_publication(self.date);before=sha(self.life.ledger)
        cp2,a2=self.life.resume_publication(self.date)
        self.assertEqual(cp,cp2);self.assertEqual(before,sha(self.life.ledger));self.assertEqual(a,a2)
        self.blocked(lambda:self.life.publish(staging,accepted,self.date))

    def test_12_receipt_not_two_pass_proof(self):
        staging,receipt,scratch=self.prepared()
        old=GovernedRecoveryLifecycle(self.g,self.lease,PRODUCER,fixture_mode=True)
        self.blocked(lambda:old.validate_receipt(staging,self.date))
        self.assertFalse(receipt['second_replay_executed']);self.assertNotIn('deterministic_replay',receipt['required_checks'])

    def test_13_inventory_corruption_rejected(self):
        staging,receipt,scratch=self.prepared()
        Path(self.reference['path']).write_bytes(b'{}')
        self.blocked(lambda:self.life.validate_receipt(staging,self.date))

    def test_14_cleanup_requires_dependency_release(self):
        staging,receipt,scratch=self.prepared();accepted=self.life.root/'accepted'/self.date/self.attempt
        self.blocked(lambda:self.life.cleanup(scratch))
        self.life.publish(staging,accepted,self.date)
        self.blocked(lambda:self.life.cleanup(scratch))
        for aid in scratch:
            a=self.g.artifact(self.lease,aid)
            self.g.record_dependency_release(self.lease,aid,'archive_and_reader_validation',owner=self.p['run_id'],
                evidence_sha256=sha(accepted/'acceptance_receipt.json'),consumed_raw_sha256=a['raw_sha256'])
        records,account=self.life.cleanup(scratch)
        self.assertTrue(records);self.assertTrue(all(self.g.artifact(self.lease,a)['deleted'] for a in scratch))
        self.life.validate_receipt(accepted,self.date);self.g.finish_date(self.lease,self.date);self.g.close_lease(self.lease)

    def test_15_protected_paths_and_rename_remain_denied(self):
        protected=self.root/'protected.json';protected.write_bytes(b'immutable');h=sha(protected)
        with self.life.io_scope():
            self.blocked(lambda:protected.write_bytes(b'changed'))
            self.blocked(protected.unlink)
            self.blocked(lambda:os.rename(protected,protected.with_suffix('.moved')))
        self.assertEqual(sha(protected),h)

    def test_16_no_per_record_capacity_transactions(self):
        p,aid,w=self.writer();before=dict(self.g.measurements)
        for i in range(1000):w.write(b'{"row":1}\n')
        w.close();m=self.g.measurements
        self.assertEqual(m['write_count']-before['write_count'],1000)
        self.assertLess(m['capacity_checks']-before['capacity_checks'],30)

    def test_17_unsettled_claim_crash_before_allocation(self):
        p,aid,w=self.writer()
        self.g.extent_inject=lambda phase:(_ for _ in ()).throw(RuntimeError('claim')) if phase=='after_claim' else None
        self.blocked(lambda:w.write(b'a'));w._stream.close()
        before=self.g._required(self.g.snapshot())
        a=self.g.artifact(self.lease,aid)
        self.assertEqual(a['pending_allocation'],EXTENT)
        self.assertEqual(before,70*GIB+5*GIB+self.g.policy.margin+self.g.policy.control_allowance+48*1024**2+self.g.policy.stop_budget)

    def test_18_expired_permit_and_qualification_rejected(self):
        p,aid,w=self.writer();w.expires=time.time()-1
        self.blocked(lambda:w.write(b'a'));w._stream.close()
        with self.g.transaction() as s:s['leases'][self.lease]['permit']['determinism_qualification_sha256']='0'*64
        self.blocked(lambda:self.writer('other'))

    def test_19_production_receipt_actual_exit_resume(self):
        staging,receipt,scratch=self.prepared();accepted=self.life.root/'accepted'/self.date/self.attempt
        config={'state':str(self.g.root),'lease':self.lease,'selection':self.selection,'reference':self.reference,
                'staging':str(staging),'accepted':str(accepted),'date':self.date}
        script="""import json,os,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/'src')]
from signalforge.runtime.storage_governed_extent_writer_v100 import ProductionVolumeGovernance
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import ProductionRecoveryLifecycle
c=json.loads(sys.argv[1]);g=ProductionVolumeGovernance(c['state'],fixture_mode=True);g.attach_worker(c['lease'])
producer={'path':'synthetic/accepted','version':'v100','sha256':'1'*64,'configuration_sha256':'2'*64}
life=ProductionRecoveryLifecycle(g,c['lease'],producer,fixture_mode=True,selection=c['selection'],batch_inventory=c['reference'])
life.publish(c['staging'],c['accepted'],c['date'],inject=lambda phase:os._exit(73) if phase=='after_rename' else None)
"""
        child=subprocess.run([sys.executable,'-B','-c',script,json.dumps(config)],cwd=ROOT,capture_output=True,timeout=30)
        self.assertEqual(child.returncode,73,child.stderr.decode(errors='replace'))
        l=self.g.snapshot()['leases'][self.lease]
        self.g.resume_reconcile(self.lease,owner_identity=l['owner'],manifest_sha256=MANIFEST_SHA,policy_sha256=self.g.policy.sha256)
        cp,a=self.life.resume_publication(self.date);cp2,a2=self.life.resume_publication(self.date)
        self.assertEqual(cp,cp2);self.assertEqual(a,a2)

    def test_20_flush_failure_unaccepted(self):
        p,aid,w=self.writer();w.write(b'partial')
        old=os.fsync
        def failed(fd):raise OSError('injected fsync failure')
        os.fsync=failed
        try:self.blocked(w.flush)
        finally:os.fsync=old;w._stream.close()
        self.assertEqual(self.g.artifact(self.lease,aid)['hash_state'],'PENDING_NO_AUTHORITY')
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['stop_remaining'],self.g.policy.stop_budget)

    def test_21_hardlink_created_inside_extent_rejected(self):
        p,aid,w=self.writer();w.write(b'original')
        alias=self.root/'unexpected_alias';os.link(p,alias)
        self.blocked(lambda:w.write(b'mutation'))
        w._stream.close()
        self.assertEqual(p.read_bytes(),b'original')
        self.assertEqual(alias.read_bytes(),b'original')


def main():
    global EVIDENCE
    p=argparse.ArgumentParser();p.add_argument('--evidence-root',required=True);args=p.parse_args()
    EVIDENCE=Path(args.evidence_root).absolute();EVIDENCE.mkdir(parents=True)
    class Result(unittest.TextTestResult):
        def __init__(self,*args):super().__init__(*args);self.records=[]
        def addSuccess(self,test):super().addSuccess(test);self.records.append({'test':test._testMethodName,'status':'PASS'})
        def addError(self,test,err):super().addError(test,err);self.records.append({'test':test._testMethodName,'status':'ERROR','detail':self._exc_info_to_string(err,test)})
        def addFailure(self,test,err):super().addFailure(test,err);self.records.append({'test':test._testMethodName,'status':'FAIL','detail':self._exc_info_to_string(err,test)})
    r=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.defaultTestLoader.loadTestsFromTestCase(ProductionTests))
    (EVIDENCE/'production_tests.json').write_text(json.dumps({'tests_run':r.testsRun,'passed':sum(x['status']=='PASS' for x in r.records),
        'failures':len(r.failures),'errors':len(r.errors),'tests':r.records},indent=2)+'\n',encoding='utf-8')
    return 0 if r.wasSuccessful() else 1


if __name__=='__main__':raise SystemExit(main())
