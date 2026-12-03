"""Fresh publication-only fixtures. No reconstruction or old scratch cleanup."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from signalforge.runtime.storage_governance_v100 import VolumeGovernance, StorageBlocked, digest, sha, GIB, NativeFile
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import MANIFEST_SHA,CALLS_SHA
from tools.workflow.historical_replay.storage_governed_publication_boundaries_v100 import StageOwnedPublicationLifecycle,CONSTRUCTION,STAGE05

EVIDENCE=None
DATA=b'{"candidate_key":"fixture","horizon_days":5}\r\n'
PRODUCER={'path':'synthetic','version':'v100','sha256':'1'*64,'configuration_sha256':'2'*64}


class Interrupted(Exception):pass


def publication_statement(path,line,source,target):
    """Execute the producer's exact unchanged call site, not its calculations."""
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.Expr) and n.lineno==line)
    assert ast.unparse(node)=='temporary_path.replace(output_path)'
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),'exec'),
         {'temporary_path':source,'output_path':target})


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.root=ROOT/'artifacts/sg531'/EVIDENCE.name/uuid.uuid4().hex[:8]
        self.root.mkdir(parents=True)
        self.free=[200*GIB]
        self.g=VolumeGovernance(self.root/'volume',fixture_mode=True,free_provider=lambda:self.free[0])
        self.date='2021-08-12'
        self.p={'run_id':uuid.uuid4().hex,'scope':'BOUNDED_BATCH','dates':[self.date],
            'manifest_sha256':MANIFEST_SHA,'call_inputs_sha256':CALLS_SHA,'binding_sha256':'3'*64,
            'policy_sha256':self.g.policy.sha256,'retained_cap':8*1024**2,'date_caps':{self.date:16*1024**2},
            'max_attempts':1,'retry_dates':[],'expires_epoch':time.time()+3600,'known_writers':True}
        self.lease=self.g.admit_batch(self.p,accepted_permit_sha256=digest(self.p),owned_root=self.root/'run',peak_cap=24*1024**2)
        self.attempt=self.g.reserve_date(self.lease,self.date)
        h=hashlib.sha256(DATA).hexdigest();producer_sha=list(CONSTRUCTION)[1]
        self.selection={'decision_date':self.date,'binding':{'stage06_source_sha256':producer_sha},
            'metadata':{'05_OPPORTUNITY.COMPLETE.json':{'output':{'sha256':h,'path':'historical/opportunity.jsonl'}},
                        '06_CONSTRUCTION.COMPLETE.json':{'implementation_hash':producer_sha,'output_sha256':h,'output_path':'historical/construction.jsonl'}}}
        self.life=StageOwnedPublicationLifecycle(self.g,self.lease,PRODUCER,fixture_mode=True,selection=self.selection)
        self.work=self.life.root/'.work'/self.date/self.attempt/'replay_1'/self.date

    def target(self,stage):return self.work/('opportunity.jsonl' if stage=='Stage05' else 'construction.jsonl')

    def prepare(self,stage='Stage06'):
        target=self.target(stage);source=target.with_suffix('.jsonl.tmp')
        with self.life.io_scope():
            source.parent.mkdir(parents=True,exist_ok=True);source.write_bytes(DATA)
        return source,target

    def receipt(self):
        source,aid=self.raw('payload.jsonl')
        staging=self.life.root/'.work'/self.date/('publish_'+self.attempt)
        record,keeper=self.life.archive(source,staging/'payload.jsonl.zst',1024**2)
        value={'decision_date':self.date,'manifest_sha256':MANIFEST_SHA,'storage_policy_sha256':self.g.policy.sha256,
            'required_checks':{k:True for k in ['stage12_exact_parity','stage13_exact_parity','candidate_identity','deterministic_replay','reader_compatibility']},
            'artifacts':{'payload.jsonl':record}}
        return value,staging,source,aid,keeper

    def raw(self,name):
        path=self.work/name
        with self.life.io_scope():path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(DATA)
        return path,self.g.find_artifact(self.lease,path)

    def test_exact_stage05_and_three_construction_call_sites(self):
        for stage,version in [('Stage05',None),*[('Stage06',v) for v in CONSTRUCTION]]:
            if stage=='Stage06':
                self.selection['binding']['stage06_source_sha256']=version
                self.selection['metadata']['06_CONSTRUCTION.COMPLETE.json']['implementation_hash']=version
            # Fresh replay paths and namespace per subcase, not overwrites.
            self.work=self.life.root/'.work'/self.date/self.attempt/'replay_1'/self.date
            source,target=self.prepare(stage)
            before=self.g.snapshot()['leases'][self.lease]['allocated_bytes']
            _,auth,line=self.life.publication_binding(stage,target)
            with self.life.io_scope():publication_statement(Path(auth['producer_path']),line,source,target)
            self.assertEqual(sha(target),hashlib.sha256(DATA).hexdigest())
            self.assertEqual(self.g.snapshot()['leases'][self.lease]['allocated_bytes'],before)
            with self.g.transaction() as state:
                # Fixture-only new attempt to isolate each distinct historical version.
                state['leases'][self.lease]['dates'][self.date]['attempt_id']=uuid.uuid4().hex
            self.attempt=self.g.snapshot()['leases'][self.lease]['dates'][self.date]['attempt_id']

    def test_cross_stage_caller_rejected(self):
        source,target=self.prepare()
        with self.life.io_scope():
            with self.assertRaisesRegex(StorageBlocked,'CROSS_STAGE_OR_UNKNOWN_PUBLICATION_CALLER'):
                publication_statement(STAGE05,259,source,target)
        self.assertTrue(source.exists());self.assertFalse(target.exists())

    def test_unknown_direct_replace_and_unbound_operations_rejected(self):
        source,target=self.prepare()
        with self.life.io_scope():
            for call in [lambda:source.replace(target),lambda:source.rename(target),lambda:os.rename(source,target),
                         lambda:os.replace(source,target),lambda:shutil.move(source,target)]:
                with self.assertRaises(StorageBlocked):call()
        self.assertTrue(source.exists());self.assertFalse(target.exists())

    def test_exact_pair_boundary_oracle_and_producer_rejections(self):
        source,target=self.prepare()
        for stage,t in [('Stage05',target),('Stage06',target.with_name('other.jsonl')),
                        ('Stage06',self.root/'outside'/'construction.jsonl'),('Stage06',self.work/'..'/'construction.jsonl')]:
            with self.assertRaises(StorageBlocked):self.life.promote_producer(stage,source,t)
        with self.assertRaises(StorageBlocked):self.life.promote_producer('Stage06',target.with_name('wrong.tmp'),target)
        self.selection['metadata']['06_CONSTRUCTION.COMPLETE.json']['output_sha256']='0'*64
        with self.assertRaises(StorageBlocked):self.life.promote_producer('Stage06',source,target)
        self.selection['binding']['stage06_source_sha256']='0'*64
        with self.assertRaises(StorageBlocked):self.life.promote_producer('Stage06',source,target)

    def test_existing_and_racing_destination_rejected(self):
        source,target=self.prepare()
        def race(phase):
            if phase=='after_intent':target.write_bytes(b'protected')
        with self.assertRaises(StorageBlocked):self.life.promote_producer('Stage06',source,target,inject=race)
        self.assertEqual(target.read_bytes(),b'protected');self.assertTrue(source.exists())

    def test_capacity_before_and_after_intent(self):
        source,target=self.prepare();self.free[0]=self.g._required(self.g.snapshot())-1
        with self.assertRaises(StorageBlocked):self.life.promote_producer('Stage06',source,target)
        self.free[0]=200*GIB
        def pressure(phase):
            if phase=='after_intent':self.free[0]=self.g._required(self.g.snapshot())-1
        with self.assertRaises(StorageBlocked):self.life.promote_producer('Stage06',source,target,inject=pressure)
        self.assertTrue(source.exists());self.assertFalse(target.exists())
        self.free[0]=200*GIB
        self.assertEqual(self.life.promote_producer('Stage06',source,target)['state'],'COMPLETE')

    def test_intent_and_rename_resume(self):
        source,target=self.prepare()
        for point in ['after_intent','after_rename']:
            def fault(phase):
                if phase==point:raise Interrupted(point)
            with self.assertRaises(Interrupted):self.life.promote_producer('Stage06',source,target,inject=fault)
        p=self.life.promote_producer('Stage06',source,target)
        before=sha(self.g.state_path)
        self.assertEqual(self.life.promote_producer('Stage06',source,target),p)
        self.assertEqual(sha(self.g.state_path),before);self.assertEqual(p['allocation_delta_bytes'],0)

    def test_unknown_thread_rejected(self):
        source,target=self.prepare();errors=[]
        with self.life.io_scope():
            def other():
                try:source.replace(target)
                except StorageBlocked as e:errors.append(str(e))
            thread=threading.Thread(target=other);thread.start();thread.join(5)
        self.assertEqual(errors,['UNKNOWN_PUBLICATION_THREAD'])

    def test_native_rename_alignment_lengths_within_supported_path_boundary(self):
        for length in [1,2,3,4,20]:
            self.setUp()
            # Change the fixture run path, not any frozen historical output name.
            old=self.life.root;new=old.parent/('r'*length)
            with self.g.transaction() as state:state['leases'][self.lease]['owned_root']=str(new)
            self.life.root=new;self.life.ledger=new/'recovery_ledger_v100.json'
            self.work=new/'.work'/self.date/self.attempt/'replay_1'/self.date
            source,target=self.prepare()
            self.assertEqual(self.life.promote_producer('Stage06',source,target)['state'],'COMPLETE')
            self.assertEqual(target.read_bytes(),DATA)

    def test_metered_copy_direct_text_and_archive_decode(self):
        path,aid=self.raw('original.jsonl');copy=self.work/'forecast.jsonl'
        with self.life.io_scope():
            shutil.copyfile(path,copy)
            (self.work/'surface.jsonl').write_text('a\nb\n',encoding='utf-8',newline=None)
            with (self.work/'progress_v102.json').open('w',encoding='utf-8') as f:f.write('{"n":1}')
            with (self.work/'progress_v102.json').open('w',encoding='utf-8') as f:f.write('{"n":2}')
            with (self.work/'execution_journal_v102.jsonl').open('a',encoding='utf-8') as f:f.write('{}\n')
        self.assertEqual(path.read_bytes(),copy.read_bytes())
        value,staging,_,_,_=self.receipt()
        rec=value['artifacts']['payload.jsonl'];decoded=self.work/'decoded'/'payload.jsonl'
        actual,_=self.life.decode_verified_record(staging,'payload.jsonl',rec,decoded)
        self.assertEqual(actual.read_bytes(),DATA)
        with self.assertRaises((FileExistsError,StorageBlocked)):self.life.archive(path,staging/'payload.jsonl.zst',1024**2)

    def test_metadata_intent_rename_and_registry_resume(self):
        value,staging,_,_,_=self.receipt();path=staging/'acceptance_receipt.json'
        for point in ['after_metadata_intent','after_metadata_rename','after_metadata_registry_commit']:
            def fault(phase):
                if phase==point:raise Interrupted(point)
            with self.assertRaises(Interrupted):self.life.atomic_json(path,value,inject=fault)
        before=sha(self.g.state_path)
        self.life.atomic_json(path,value)
        self.assertEqual(sha(self.g.state_path),before)
        changed=dict(value,unexpected=True)
        with self.assertRaises(StorageBlocked):self.life.atomic_json(path,changed)
        self.assertEqual(json.loads(path.read_text()),value)

    def test_metadata_insufficient_capacity_changed_payload_and_unbound_target(self):
        value,staging,_,_,_=self.receipt();path=staging/'acceptance_receipt.json'
        def stop(phase):
            if phase=='after_metadata_intent':raise Interrupted(phase)
        with self.assertRaises(Interrupted):self.life.atomic_json(path,value,inject=stop)
        with self.assertRaises(StorageBlocked):self.life.atomic_json(path,dict(value,changed=True))
        self.free[0]=self.g._required(self.g.snapshot())-1
        with self.assertRaises(StorageBlocked):self.life.atomic_json(path,value)
        self.assertFalse(path.exists());self.free[0]=200*GIB
        self.life.atomic_json(path,value)
        for p in [self.work/'unknown.json',self.root/'protected.json']:
            with self.assertRaises(StorageBlocked):self.life.atomic_json(p,value)

    def test_directory_publication_checkpoint_accounting_and_resume(self):
        value,staging,_,_,_=self.receipt();self.life.atomic_json(staging/'acceptance_receipt.json',value)
        accepted=self.life.root/'accepted'/self.date/self.attempt
        before=self.g.snapshot()['leases'][self.lease]['allocated_bytes']
        def stop(phase):
            if phase=='after_rename':raise Interrupted(phase)
        with self.assertRaises(Interrupted):self.life.publish(staging,accepted,self.date,inject=stop)
        self.assertFalse(staging.exists());self.assertTrue(accepted.exists());self.assertFalse(self.life.ledger.exists())
        checkpoint,accounting=self.life.resume_publication(self.date)
        saved=self.life.ledger.read_bytes()
        self.assertEqual(self.life.resume_publication(self.date)[0],checkpoint)
        self.assertEqual(self.life.ledger.read_bytes(),saved)
        self.assertGreater(accounting['actual_retained_bytes'],0)
        self.assertGreaterEqual(self.g.snapshot()['leases'][self.lease]['allocated_bytes'],before)
        with self.assertRaises((AssertionError,StorageBlocked)):self.life.publish(accepted,accepted,self.date)

    def test_checkpoint_mutable_generation_interruption(self):
        value,staging,_,_,_=self.receipt();self.life.atomic_json(staging/'acceptance_receipt.json',value)
        accepted=self.life.root/'accepted'/self.date/self.attempt
        cp,_=self.life.publish(staging,accepted,self.date)
        changed=json.loads(json.dumps(cp));changed['generation']+=1
        before=self.g.snapshot()['leases'][self.lease]['allocated_bytes']
        def stop(phase):
            if phase=='after_metadata_rename':raise Interrupted(phase)
        with self.assertRaises(Interrupted):self.life.atomic_json(self.life.ledger,changed,inject=stop)
        self.life.atomic_json(self.life.ledger,changed)
        self.assertEqual(json.loads(self.life.ledger.read_text()),changed)
        self.assertLessEqual(abs(self.g.snapshot()['leases'][self.lease]['allocated_bytes']-before),4096)

    def test_directory_intent_before_native_rename_retry(self):
        value,staging,_,_,_=self.receipt();self.life.atomic_json(staging/'acceptance_receipt.json',value)
        accepted=self.life.root/'accepted'/self.date/self.attempt
        original=self.life.store.promote
        def fail(*args):raise Interrupted('before directory rename')
        self.life.store.promote=fail
        with self.assertRaises(Interrupted):self.life.publish(staging,accepted,self.date)
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['publication']['state'],'PROMOTION_PENDING')
        self.assertTrue(staging.exists());self.assertFalse(accepted.exists())
        self.life.store.promote=original
        cp,_=self.life.publish(staging,accepted,self.date)
        self.assertEqual(cp['dates'][self.date]['state'],'COMPLETE_ACCEPTED')

    def test_metadata_resume_rejects_tampered_identity_and_unexpected_destination(self):
        value,staging,_,_,_=self.receipt();path=staging/'acceptance_receipt.json'
        def fault(phase):
            if phase=='after_metadata_intent':raise Interrupted(phase)
        with self.assertRaises(Interrupted):self.life.atomic_json(path,value,inject=fault)
        intent=self.g.snapshot()['leases'][self.lease]['metadata_publications'][str(path)]
        path.write_bytes(b'foreign destination')  # intentional new-fixture fault only
        with self.assertRaises(StorageBlocked):self.life.atomic_json(path,value)
        self.assertEqual(path.read_bytes(),b'foreign destination')
        self.setUp();value,staging,_,_,_=self.receipt();path=staging/'acceptance_receipt.json'
        with self.assertRaises(Interrupted):self.life.atomic_json(path,value,inject=fault)
        intent=self.g.snapshot()['leases'][self.lease]['metadata_publications'][str(path)]
        Path(intent['source']).write_bytes(b'tampered source')
        with self.assertRaises(StorageBlocked):self.life.atomic_json(path,value)
        self.assertFalse(path.exists())

    def test_partial_archive_failure_preserves_scratch_and_blocks_publication(self):
        path,aid=self.raw('source.jsonl');target=self.work/'archive.jsonl.zst'
        original=self.life.store.BudgetWriter.write
        def fail(writer,data):
            original(writer,data)
            raise Interrupted('archive write')
        self.life.store.BudgetWriter.write=fail
        with self.assertRaises(Interrupted):self.life.archive(path,target,1024**2)
        self.assertTrue(path.exists());self.assertTrue(target.exists())
        self.assertEqual(self.g.snapshot()['leases'][self.lease]['status'],'FAILED_BLOCKED')
        self.assertFalse(self.life.ledger.exists())
        with self.assertRaises(StorageBlocked):self.g.reserve_date(self.lease,self.date)

    def test_actual_process_exit_promotion_metadata_and_bundle(self):
        # Each native publication has a real abrupt process termination, followed
        # by owner resume. All payloads are newly created synthetic fixtures.
        for mechanism in ['producer','metadata','bundle']:
            self.setUp()  # fresh lease and namespace for each child; one worker/lease
            source,target=self.prepare();value,staging,_,_,_=self.receipt()
            if mechanism=='bundle':self.life.atomic_json(staging/'acceptance_receipt.json',value)
            config={'volume':str(self.g.root),'lease':self.lease,'selection':self.selection,'mechanism':mechanism,
                    'source':str(source),'target':str(target),'staging':str(staging),'value':value,
                    'accepted':str(self.life.root/'accepted'/self.date/self.attempt),'date':self.date}
            script='''import json,os,sys
from pathlib import Path
sys.path[:0]=[str(Path.cwd()),str(Path.cwd()/'src')]
from signalforge.runtime.storage_governance_v100 import VolumeGovernance
from tools.workflow.historical_replay.storage_governed_publication_boundaries_v100 import StageOwnedPublicationLifecycle
c=json.loads(sys.argv[1]);g=VolumeGovernance(c['volume'],fixture_mode=True);g.attach_worker(c['lease'])
life=StageOwnedPublicationLifecycle(g,c['lease'],{'path':'synthetic','version':'v100','sha256':'1'*64,'configuration_sha256':'2'*64},fixture_mode=True,selection=c['selection'])
def fault(phase):
 if phase in ('after_rename','after_metadata_rename'):os._exit(73)
if c['mechanism']=='producer':life.promote_producer('Stage06',c['source'],c['target'],inject=fault)
elif c['mechanism']=='metadata':life.atomic_json(Path(c['staging'])/'acceptance_receipt.json',c['value'],inject=fault)
else:life.publish(c['staging'],c['accepted'],c['date'],inject=fault)
'''
            p=subprocess.run([sys.executable,'-B','-c',script,json.dumps(config)],cwd=ROOT,capture_output=True,timeout=30)
            self.assertEqual(p.returncode,73,p.stderr.decode(errors='replace'))
            owner=self.g.snapshot()['leases'][self.lease]['owner']
            self.g.resume_reconcile(self.lease,owner_identity=owner,manifest_sha256=MANIFEST_SHA,policy_sha256=self.g.policy.sha256)
            if mechanism=='producer':self.life.promote_producer('Stage06',source,target)
            elif mechanism=='metadata':self.life.atomic_json(staging/'acceptance_receipt.json',value)
            else:self.life.resume_publication(self.date)


def main():
    global EVIDENCE
    parser=argparse.ArgumentParser();parser.add_argument('--evidence-root',required=True);args=parser.parse_args()
    EVIDENCE=Path(args.evidence_root).absolute();assert not EVIDENCE.exists();EVIDENCE.mkdir(parents=True)
    class Result(unittest.TextTestResult):
        def __init__(self,*args):super().__init__(*args);self.records=[]
        def addSuccess(self,test):super().addSuccess(test);self.records.append({'test':test._testMethodName,'status':'PASS'})
        def addError(self,test,err):super().addError(test,err);self.records.append({'test':test._testMethodName,'status':'ERROR','detail':self._exc_info_to_string(err,test)})
        def addFailure(self,test,err):super().addFailure(test,err);self.records.append({'test':test._testMethodName,'status':'FAIL','detail':self._exc_info_to_string(err,test)})
    result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.defaultTestLoader.loadTestsFromTestCase(Boundaries))
    (EVIDENCE/'publication_test_results.json').write_text(json.dumps({'tests_run':result.testsRun,'passed':sum(t['status']=='PASS' for t in result.records),
        'failures':len(result.failures),'errors':len(result.errors),'tests':result.records,'reconstruction_executed':False,'old_artifacts_deleted':False},indent=2)+'\n',encoding='utf-8')
    return 0 if result.wasSuccessful() else 1


if __name__=='__main__':raise SystemExit(main())
