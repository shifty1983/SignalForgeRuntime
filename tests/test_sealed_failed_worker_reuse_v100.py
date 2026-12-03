"""Tiny native-writer fixtures; no historical execution or evidence deletion."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from tools.workflow.historical_replay import sealed_failed_worker_reuse_v100 as reuse
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b
from signalforge.runtime.storage_governance_v100 import digest,sha,GIB
spec=importlib.util.spec_from_file_location('production_fixture',ROOT/'tests/test_production_recovery_execution_v100.py')
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
EVIDENCE=None


class FailedSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path=b.OUT/'batches/qualified_002/batch_manifest.json'
        cls.g=b.state_governance();cls.state=cls.g.snapshot();cls.lease=b.load_manifest(cls.path)['lease']
        cls.selection=next(r for r in b.frozen_rows() if r['decision_date']=='2021-08-04')

    def test_lease_not_failed_rejected(self):
        state=copy.deepcopy(self.state);state['leases'][self.lease]['status']='RUNNING'
        g=SimpleNamespace(snapshot=lambda:state)
        with self.assertRaisesRegex(RuntimeError,'FAILED_SOURCE_LEASE_CONFLICT'):reuse.verify_failed_source(self.path,g,self.selection)

    def test_wrong_date_rejected(self):
        with self.assertRaisesRegex(RuntimeError,'FAILED_SOURCE_NOT_ACCEPTANCE_INTERFACE_FAILURE'):
            reuse.verify_failed_source(self.path,self.g,{**self.selection,'decision_date':'2021-08-05'})

    def test_live_old_writer_rejected(self):
        with patch.object(reuse,'process_identity',side_effect=lambda pid:next(p for p in
            [self.state['leases'][self.lease]['owner'],*self.state['leases'][self.lease]['workers']] if p['pid']==pid)):
            with self.assertRaisesRegex(RuntimeError,'FAILED_SOURCE_WRITER_STILL_ALIVE'):reuse.verify_failed_source(self.path,self.g,self.selection)

    def test_linked_worker_never_reconstructs(self):
        m=copy.deepcopy(b.load_manifest(self.path));m.update(phase='RUNNING',active_date='2021-08-04')
        source={'manifest_path':str(self.path)};p=m['plan']['permit'];p.update(controller_sha256=sha(Path(b.__file__)),
            failed_worker_source=source,failed_worker_import_sha256=sha(b.REUSE_HELPER))
        life=SimpleNamespace(reconstruct_once=unittest.mock.Mock())
        g=SimpleNamespace(snapshot=lambda:{'leases':{self.lease:{'permit':p,'active_date':'2021-08-04'}}},
            attach_worker=lambda lease:None,measurements={})
        args=SimpleNamespace(batch=str(self.path),lease=self.lease,date='2021-08-04',state='unused')
        with patch.object(b,'load_manifest',return_value=m),patch.object(b,'ProductionVolumeGovernance',return_value=g),\
            patch.object(b.base.GovernedRecoveryLifecycle,'frozen_selection',return_value=self.selection),\
            patch.object(b,'DateOwnedScratchRecoveryLifecycle',return_value=life),patch.object(b,'verify_failed_source',return_value=source),\
            patch.object(b,'import_owned_copy') as imported:
            self.assertEqual(b.worker(args),0);imported.assert_called_once_with(life,source)
        life.reconstruct_once.assert_not_called()


class ImportTests(unittest.TestCase):
    def setUp(self):
        old.EVIDENCE=EVIDENCE
        self.fx=old.ProductionTests();self.fx.setUp();self.life=self.fx.life
        self.source_root=self.fx.root/'failed_source';self.source_root.mkdir()
        self.original=self.source_root/'worker_result_production_v100.json';self.original.write_bytes(b'{"replay":1}\n')
        self.source={'source_attempt':str(self.source_root),'decision_date':self.fx.date,
            'files':[{'relative_path':self.original.name,'sha256':sha(self.original),'bytes':self.original.stat().st_size}]}
        with self.fx.g.transaction() as state:
            l=state['leases'][self.fx.lease];l['permit']['failed_worker_source']=self.source;l['permit_sha256']=digest(l['permit'])

    def test_native_owned_copy_and_source_preservation(self):
        before=sha(self.original);attempt=reuse.import_owned_copy(self.life,self.source)
        reuse.verify_imported_copy(self.life,attempt,self.source)
        self.assertEqual(before,sha(self.original))
        l=self.fx.g.snapshot()['leases'][self.fx.lease]
        self.assertIsNone(l['publication']);self.assertNotIn(self.fx.date,l['accounting'])
        self.assertTrue(all(a['run_id']==l['run_id'] and a['hash_state']=='SEALED_EXACT' for a in l['artifacts'].values()))
        self.assertFalse(reuse.read(attempt/'failed_worker_import_provenance_v100.json')['second_replay_executed'])

    def test_partial_import_cannot_accept_without_durable_provenance(self):
        original=self.life.declare
        def interrupted(path,**kw):
            if Path(path).name=='failed_worker_import_provenance_v100.json':raise RuntimeError('interrupted')
            return original(path,**kw)
        with patch.object(self.life,'declare',side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError,'interrupted'):reuse.import_owned_copy(self.life,self.source)
        l=self.fx.g.snapshot()['leases'][self.fx.lease]
        attempt=self.life.root/'.work'/self.fx.date/l['dates'][self.fx.date]['attempt_id']
        with self.assertRaisesRegex(RuntimeError,'LINKED_IMPORT_INCOMPLETE'):reuse.verify_imported_copy(self.life,attempt,self.source)
        self.assertTrue(self.original.exists());self.assertIsNone(l['publication'])

    def test_changed_source_rejected(self):
        self.original.write_bytes(b'changed')
        with self.assertRaisesRegex(RuntimeError,'FAILED_SOURCE_CHANGED_BEFORE_COPY'):reuse.import_owned_copy(self.life,self.source)

    def test_cross_date_rejected(self):
        source={**self.source,'decision_date':'2021-08-05'}
        with self.assertRaisesRegex(RuntimeError,'LINKED_IMPORT_PERMIT_REQUIRED'):reuse.import_owned_copy(self.life,source)

    def test_multiple_dates_rejected(self):
        with self.fx.g.transaction() as s:s['leases'][self.fx.lease]['permit']['dates'].append('2021-08-05')
        with self.assertRaisesRegex(RuntimeError,'LINKED_IMPORT_PERMIT_REQUIRED'):reuse.import_owned_copy(self.life,self.source)

    def test_destination_overwrite_rejected(self):
        reuse.import_owned_copy(self.life,self.source)
        with self.assertRaises((RuntimeError,OSError)):reuse.import_owned_copy(self.life,self.source)
        self.assertTrue(self.original.exists())

    def test_insufficient_capacity_fail_closed(self):
        self.fx.free[0]=74*GIB
        with self.assertRaises(RuntimeError):reuse.import_owned_copy(self.life,self.source)
        self.assertTrue(self.original.exists())

    def test_changed_owned_hash_rejected(self):
        attempt=reuse.import_owned_copy(self.life,self.source)
        aid=self.fx.g.find_artifact(self.fx.lease,attempt/self.original.name)
        with self.fx.g.transaction() as s:s['leases'][self.fx.lease]['artifacts'][aid]['stored_sha256']='0'*64
        with self.assertRaisesRegex(RuntimeError,'LINKED_IMPORT_NOT_SEALED_OWNED_COPY'):reuse.verify_imported_copy(self.life,attempt,self.source)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--evidence-root',required=True);args=p.parse_args()
    EVIDENCE=Path(args.evidence_root).absolute();EVIDENCE.mkdir(parents=True,exist_ok=True)
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (FailedSourceTests,ImportTests))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    (EVIDENCE/'reuse_tests.json').write_text(json.dumps({'tests_run':result.testsRun,'errors':len(result.errors),
        'failures':len(result.failures),'details':[str(t)+': '+s for t,s in result.errors+result.failures]},indent=2)+'\n',encoding='utf-8')
    raise SystemExit(0 if result.wasSuccessful() else 1)
