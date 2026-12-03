"""Focused date ownership and interruption regressions over accepted fixtures."""
import argparse, importlib.util, json, unittest
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
spec=importlib.util.spec_from_file_location('accepted_production_tests',ROOT/'tests/test_production_recovery_execution_v100.py')
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
from signalforge.runtime.storage_governance_v100 import digest, sha
from tools.workflow.historical_replay.production_date_owned_scratch_release_v100 import DateOwnedScratchRecoveryLifecycle
ADAPTER=ROOT/'tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py'

class ScratchTests(old.ProductionTests):
    def setUp(self):
        original=old.ProductionVolumeGovernance.admit_batch
        def admit(g,p,**kw):
            p['dates'].append('2025-08-15');p['date_caps']['2025-08-15']=32*1024**2
            p['scratch_release_adapter_sha256']=sha(ADAPTER)
            kw['accepted_permit_sha256']=digest(p)
            return original(g,p,**kw)
        old.ProductionVolumeGovernance.admit_batch=admit
        try:super().setUp()
        finally:old.ProductionVolumeGovernance.admit_batch=original
        self.new_life()

    def new_life(self):
        self.life=DateOwnedScratchRecoveryLifecycle(self.g,self.lease,old.PRODUCER,fixture_mode=True,
            selection=self.selection,batch_inventory=self.reference)

    def accepted_scratch(self):
        staging,receipt,scratch=self.prepared();accepted=self.life.root/'accepted'/self.date/self.attempt
        self.life.publish(staging,accepted,self.date)
        for aid in scratch:
            a=self.g.artifact(self.lease,aid)
            self.g.record_dependency_release(self.lease,aid,'archive_and_reader_validation',owner=self.p['run_id'],
                evidence_sha256=sha(accepted/'acceptance_receipt.json'),consumed_raw_sha256=a['raw_sha256'])
        return scratch

    def next_date(self):
        self.g.finish_date(self.lease,self.date)
        self.date='2025-08-15';self.attempt=self.g.reserve_date(self.lease,self.date)
        self.selection={'decision_date':self.date,'binding':{'producer_configuration_group':'fixture'}}
        self.new_life()

    def test_scratch_sequential_dates(self):
        first=self.accepted_scratch();j1=self.life.cleanup_journal_root(first)
        self.life.cleanup(first);hashes={str(p):sha(p) for p in j1.glob('*.jsonl')}
        self.next_date();second=self.accepted_scratch();j2=self.life.cleanup_journal_root(second)
        self.assertNotEqual(j1,j2);self.life.cleanup(second)
        self.assertEqual(hashes,{str(p):sha(p) for p in j1.glob('*.jsonl')})
        self.assertTrue(all(self.g.artifact(self.lease,a)['deleted'] for a in first+second))
        self.g.finish_date(self.lease,self.date);self.g.close_lease(self.lease)

    def interrupted(self,phase):
        scratch=self.accepted_scratch();journal=self.life.cleanup_journal_root(scratch)
        def fault(where):
            if where==phase:raise RuntimeError('injected_'+phase)
        self.blocked(lambda:self.life.cleanup(scratch,inject=fault))
        self.new_life();self.assertEqual(journal,self.life.cleanup_journal_root(scratch))
        self.life.cleanup(scratch);self.life.cleanup(scratch)
        self.assertTrue(all(self.g.artifact(self.lease,a)['deleted'] for a in scratch))
        self.life.validate_receipt(self.g.snapshot()['leases'][self.lease]['publication']['accepted'],self.date)

    def test_scratch_resume_after_intent(self):self.interrupted('after_intent')
    def test_scratch_resume_after_delete(self):self.interrupted('after_delete')
    def test_scratch_resume_after_completed_release(self):self.interrupted('all_proofs')

    def test_scratch_foreign_date_rejected(self):
        first=self.accepted_scratch();self.life.cleanup(first);self.next_date();second=self.accepted_scratch()
        self.blocked(lambda:self.life.cleanup(second+[first[0]]))
        self.assertTrue(all(Path(self.g.artifact(self.lease,a)['path']).exists() for a in second))

    def test_scratch_wrong_attempt_rejected(self):
        scratch=self.accepted_scratch()
        with self.g.transaction() as s:s['leases'][self.lease]['artifacts'][scratch[0]]['attempt_id']='foreign'
        self.blocked(lambda:self.life.cleanup(scratch))
        self.assertTrue(all(Path(self.g.artifact(self.lease,a)['path']).exists() for a in scratch))

    def test_scratch_missing_dependency_rejected(self):
        staging,receipt,scratch=self.prepared();self.life.publish(staging,self.life.root/'accepted'/self.date/self.attempt,self.date)
        self.blocked(lambda:self.life.cleanup(scratch))
        self.assertTrue(all(Path(self.g.artifact(self.lease,a)['path']).exists() for a in scratch))

    def test_scratch_corrupt_journal_rejected(self):
        scratch=self.accepted_scratch()
        def fault(phase):
            if phase=='after_intent':raise RuntimeError('intent_interrupt')
        self.blocked(lambda:self.life.cleanup(scratch,inject=fault))
        journal=self.life.cleanup_journal_root(scratch);p=next(journal.glob('*.jsonl'))
        record=json.loads(p.read_text().splitlines()[0]);record['original_sha256']='0'*64
        p.write_text(json.dumps(record)+'\n',encoding='utf-8')
        self.blocked(lambda:self.life.cleanup(scratch))
        self.assertTrue(all(Path(self.g.artifact(self.lease,a)['path']).exists() for a in scratch))

    def test_scratch_floor_and_reserve_preserved(self):
        scratch=self.accepted_scratch();self.free[0]=self.g._required(self.g.snapshot())-1
        self.blocked(lambda:self.life.cleanup(scratch))
        self.assertTrue(all(Path(self.g.artifact(self.lease,a)['path']).exists() for a in scratch))

    def test_scratch_reduced_allowed_set_rejected(self):
        scratch=self.accepted_scratch()
        def fault(phase):
            if phase=='after_intent':raise RuntimeError('intent_interrupt')
        self.blocked(lambda:self.life.cleanup(scratch,inject=fault))
        self.assertEqual(self.life.cleanup_journal_root(scratch),self.life.cleanup_journal_root(scratch[1:]))
        self.blocked(lambda:self.life.cleanup(scratch[1:]))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--evidence-root',required=True);args=p.parse_args()
    old.EVIDENCE=Path(args.evidence_root).absolute();old.EVIDENCE.mkdir(parents=True,exist_ok=True)
    names=sorted(n for n in dir(ScratchTests) if n.startswith('test_scratch_'))
    r=unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(ScratchTests(n) for n in names))
    (old.EVIDENCE/'scratch_release_tests.json').write_text(json.dumps({'tests_run':r.testsRun,'failures':len(r.failures),
        'errors':len(r.errors),'passed':r.testsRun-len(r.failures)-len(r.errors),'adapter_sha256':sha(ADAPTER),
        'tests':names,'details':[str(t)+': '+e for t,e in r.failures+r.errors]},indent=2)+'\n',encoding='utf-8')
    raise SystemExit(0 if r.wasSuccessful() else 1)
