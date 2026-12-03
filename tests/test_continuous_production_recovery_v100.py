"""Outer-loop regression fixtures use existing signed control manifests only."""
import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from tools.workflow.historical_replay import continuous_production_recovery_v100 as c
b=c.b
EVIDENCE=ROOT/'artifacts/current_run/541_continuous_production_recovery_v100/unit_fixtures'


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.root=EVIDENCE/uuid.uuid4().hex[:10];self.root.mkdir(parents=True)
        self.id='t'+uuid.uuid4().hex[:8];self.dates=['2021-08-09','2021-08-10','2021-08-11']
        self.plan={'run_id':self.id,'max_dates':3,'batch_size':1,'dates':self.dates,
            'manifest_sha256':b.base.MANIFEST_SHA,'call_inputs_sha256':b.base.CALLS_SHA,
            'policy_sha256':'policy','source_pins':{str(Path(c.__file__).relative_to(ROOT)):b.sha(Path(c.__file__))},'whole_history_authorized':False}
        self.s={'plan':self.plan,'plan_sha256':b.digest(self.plan),'phase':'PREFLIGHT_READY','completed':{},
            'blockers':[],'batches':[],'active_batch':None,'elapsed_seconds':0.0}
        self.path=self.root/'run_manifest.json';self.accepted={};self.leases={};self.executed=[];self.prepared=[]
        self.g=SimpleNamespace(policy=SimpleNamespace(sha256='policy'),snapshot=lambda:{'leases':self.leases})
        self.patch=patch.object(b,'OUT',self.root);self.patch.start();self.addCleanup(self.patch.stop)

    def prepare(self,identity,limit,g):
        self.prepared.append((identity,limit));dates=[d for d in self.dates if d not in self.accepted][:limit]
        plan={'batch_id':identity,'permit':{'controller_sha256':b.sha(Path(b.__file__))}}
        return {'plan':plan,'plan_sha256':b.digest(plan),'selected_dates':dates,'accepted_evidence':copy.deepcopy(self.accepted),
            'phase':'PREFLIGHT_READY','completed':{},'lease':None,'blockers':[]}

    def execute(self,m,path,resume):
        if m['phase']=='COMPLETE':return
        lease=uuid.uuid4().hex;m['lease']=lease
        self.leases[lease]={'status':'CLOSED','dates':{},'artifacts':{}}
        for date in m['selected_dates']:
            self.executed.append(date);self.accepted[date]={'kind':'verified_fixture','receipt_sha256':'a'*64}
            m['completed'][date]={'receipt_sha256':'a'*64,'actual_retained_bytes':100,'wall_seconds':1,
                'worker':{'allocation':{'peak_allocated_bytes':200}}}
            self.leases[lease]['dates'][date]={'state':'COMPLETE_ACCEPTED'}
        m['phase']='COMPLETE';b.save_manifest(path,m)

    def run_loop(self,**kw):
        return c.advance(self.s,self.path,self.g,prepare=self.prepare,execute=self.execute,authorize_sustained=True,**kw)

    def test_automatic_sequential_dates_and_finite_stop(self):
        self.run_loop();self.assertEqual(self.executed,self.dates);self.assertEqual(len(self.prepared),3)
        self.assertEqual(self.s['phase'],'COMPLETE');self.assertEqual(len(self.s['completed']),3)

    def test_existing_multi_date_batches_reused(self):
        self.plan['batch_size']=2;self.s['plan_sha256']=b.digest(self.plan)
        self.run_loop();self.assertEqual([n for _,n in self.prepared],[2,1]);self.assertEqual(self.executed,self.dates)

    def test_accepted_external_date_skipped(self):
        self.accepted[self.dates[0]]={'kind':'verified_fixture'};self.run_loop()
        self.assertEqual(self.executed,self.dates[1:]);self.assertTrue(self.s['completed'][self.dates[0]]['externally_accepted'])

    def test_sustained_execution_requires_explicit_authorization(self):
        with self.assertRaisesRegex(RuntimeError,'EXPLICIT_SUSTAINED_SCOPE_AUTHORIZATION_REQUIRED'):
            c.advance(self.s,self.path,self.g,prepare=self.prepare,execute=self.execute)
        self.assertEqual(self.executed,[])

    def test_integrity_or_qualification_failure_stops_next_date(self):
        original=self.prepare
        def fail(*args):
            m=original(*args)
            if self.executed:m.update(phase='PREFLIGHT_BLOCKED',blockers=[{'classification':'PRODUCER_CONFIGURATION_QUALIFICATION_REQUIRED'}])
            return m
        self.prepare=fail;self.run_loop();self.assertEqual(self.executed,self.dates[:1]);self.assertEqual(self.s['phase'],'FAILED_BLOCKED')

    def test_capacity_stop_before_execution(self):
        original=self.prepare
        def denied(*args):
            m=original(*args);m.update(phase='PREFLIGHT_BLOCKED',blockers=[{'classification':'STORAGE_ADMISSION_DENIED'}]);return m
        self.prepare=denied;self.run_loop();self.assertEqual(self.s['phase'],'CAPACITY_STOPPED');self.assertEqual(self.executed,[])
        self.prepare=original;self.run_loop(resume=True);self.assertEqual(self.executed,self.dates)

    def test_resume_closed_child_does_not_reconstruct(self):
        path=self.root/'batches'/f'{self.id}_0001'/'batch_manifest.json';path.parent.mkdir(parents=True)
        m=self.prepare(self.id+'_0001',1,self.g);self.execute(m,path,False)
        self.s.update(phase='RUNNING',active_batch=str(path),batches=[str(path)])
        self.run_loop(resume=True);self.assertEqual(self.executed,self.dates)

    def test_unlinked_prepared_child_adopted_on_explicit_resume(self):
        path=self.root/'batches'/f'{self.id}_0001'/'batch_manifest.json';path.parent.mkdir(parents=True)
        b.save_manifest(path,self.prepare(self.id+'_0001',1,self.g));self.run_loop(resume=True)
        self.assertEqual(self.executed,self.dates)

    def test_failed_child_and_forensics_preserved(self):
        path=self.root/'batches'/f'{self.id}_0001'/'batch_manifest.json';path.parent.mkdir(parents=True)
        m=self.prepare(self.id+'_0001',1,self.g);m.update(phase='FAILED_BLOCKED',lease='failed');b.save_manifest(path,m);before=path.read_bytes()
        self.s.update(phase='RUNNING',active_batch=str(path),batches=[str(path)])
        with self.assertRaisesRegex(RuntimeError,'FAILED_BATCH_REQUIRES_SEPARATE_DISPOSITION'):self.run_loop(resume=True)
        self.assertEqual(before,path.read_bytes());self.assertEqual(self.executed,[])

    def test_out_of_scope_date_rejected(self):
        original=self.prepare
        def wrong(*args):m=original(*args);m['selected_dates']=['2026-01-01'];return m
        self.prepare=wrong
        with self.assertRaisesRegex(RuntimeError,'BATCH_OUTSIDE_AUTHORIZED_SCOPE'):self.run_loop()
        self.assertEqual(self.executed,[])

    def test_resumed_child_cannot_expand_scope(self):
        path=self.root/'batches'/f'{self.id}_0001'/'batch_manifest.json';path.parent.mkdir(parents=True)
        m=self.prepare(self.id+'_0001',1,self.g);m['selected_dates']=['2026-01-01'];b.save_manifest(path,m)
        self.s.update(phase='RUNNING',active_batch=str(path),batches=[str(path)])
        with self.assertRaisesRegex(RuntimeError,'CHILD_BATCH_SCOPE_CHANGED'):self.run_loop(resume=True)
        self.assertEqual(self.executed,[])

    def test_changed_source_binding_rejected(self):
        self.plan['source_pins'][str(Path(c.__file__).relative_to(ROOT))]='0'*64;self.s['plan_sha256']=b.digest(self.plan)
        with self.assertRaisesRegex(RuntimeError,'CONTINUATION_SOURCE_CHANGED'):self.run_loop()

    def test_incomplete_or_unclosed_child_cannot_advance(self):
        original=self.execute
        def unclosed(m,p,r):original(m,p,r);self.leases[m['lease']]['status']='RUNNING'
        self.execute=unclosed
        with self.assertRaisesRegex(RuntimeError,'BATCH_LIFECYCLE_NOT_CLOSED'):self.run_loop()
        self.assertEqual(self.executed,self.dates[:1])

    def test_complete_resume_is_idempotent(self):
        self.run_loop();self.run_loop(resume=True);self.assertEqual(self.executed,self.dates)


if __name__=='__main__':unittest.main(verbosity=2)
