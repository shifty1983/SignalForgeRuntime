"""Exercise the real acceptance bodies with tiny, isolated synthetic artifacts."""
import contextlib
import inspect
import json
from pathlib import Path
import sys
import types
import unittest
import uuid
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from signalforge.runtime.storage_governance_v100 import sha, RetentionClass as RC
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b
from tools.workflow.historical_replay.production_configuration_qualification_v100 import ConfigurationQualifiedRecoveryLifecycle as Q
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import ProductionRecoveryLifecycle as P

EVIDENCE=ROOT/'artifacts/current_run/538_repair_batch_lifecycle_inject_v100/unit_fixtures'
PHASES=('before_receipt','after_receipt','after_rename','after_checkpoint','before_accounting','after_accounting')


class Fixture:
    def __init__(self,lifecycle):
        EVIDENCE.mkdir(parents=True,exist_ok=True)
        self.root=EVIDENCE/('accept_'+uuid.uuid4().hex[:8]);self.root.mkdir()
        self.date='2021-08-04';self.lease='synthetic';self.attempt=self.root/'.work'/self.date/'attempt'
        self.first=self.attempt/'replay_1'/self.date;self.first.mkdir(parents=True)
        for name in b.base.FULL_CHAIN:(self.first/name).write_bytes(b'fixture\n')
        self.registry={};self.producer={'owner':'synthetic'}
        self.batch_inventory={'path':'synthetic','sha256':'synthetic'}
        self.selection={'decision_date':self.date,'binding':{'producer_configuration_group':'synthetic'},
                        'historical_manifest_record':{'stage02_path':'unused_reference'}}
        self.fixture=False;self.finished=False;self.released=False;self.phases=[]
        self.manifest=b.base.MANIFEST_SHA
        self.g=self
        self.policy=types.SimpleNamespace(sha256='synthetic')
        for p in self.first.iterdir():self.register(p)
        result={'decision_date':self.date,'replay':1,'classification':'EXACT_HISTORICAL_PARITY',
                **{k:True for k in ('stage12_exact_parity','stage13_exact_parity','candidate_identity_parity','historical_ordering_parity')}}
        record={'decision_date':self.date,'execution_mode':b.MODE,'core_sha256':b.base.CORE_SHA,
                'manifest_sha256':b.base.MANIFEST_SHA,'second_replay_executed':False,
                'batch_inventory':self.batch_inventory,'result':result}
        self.marker=self.attempt/'worker_result_production_v100.json'
        self.marker.write_text(json.dumps(record),encoding='utf-8');self.register(self.marker)
        self.record=record
        self.accept_production_date=types.MethodType(lifecycle.accept_production_date,self)
        self.method=lifecycle.accept_production_date

    def register(self,path):
        aid=str(path);self.registry[aid]={'date':self.date,'deleted':False,
            'storage_class':RC.TEMPORARY_EXECUTION_ARTIFACT,'producer':self.producer,
            'retention_owner':'synthetic','run_id':'synthetic','manifest_sha256':self.manifest,
            'policy_sha256':'synthetic','stored_sha256':sha(path),'raw_sha256':sha(path),
            'logical_bytes':path.stat().st_size,'allocated_bytes':path.stat().st_size,'hash_state':'SEALED_EXACT'}
        return aid

    def snapshot(self):
        return {'leases':{self.lease:{'active_date':self.date,'dates':{self.date:{'attempt_id':'attempt'}},
                                     'run_id':'synthetic','artifacts':self.registry}}}

    @contextlib.contextmanager
    def transaction(self):yield self.snapshot()

    def artifact(self,lease,aid):return self.registry[aid]
    def find_artifact(self,lease,path):return str(path)
    def bind_keeper(self,*args):pass
    def record_dependency_release(self,*args,**kwargs):pass
    def finish_date(self,*args):self.finished=True
    def verify_inventory_reference(self,value):assert value==self.batch_inventory
    def verify_bound_authorities(self):pass
    def archive(self,path,target,cap):
        self.registry[str(path)]['storage_class']=RC.REQUIRED_ACCEPTED_EVIDENCE
        return {'raw_sha256':sha(path),'stored_sha256':sha(path)},str(path)
    def atomic_json(self,path,value):
        path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value),encoding='utf-8')
        self.receipt=value
    def publish(self,staging,accepted,date,*,inject):
        for stage in PHASES:
            self.phases.append(stage);inject(stage)
        accepted.mkdir(parents=True)
        (accepted/'acceptance_receipt.json').write_bytes((staging/'acceptance_receipt.json').read_bytes())
        return {'fixture_checkpoint':True},{'fixture_accounting':True}
    def cleanup(self,aids):self.released=True;return [],{}
    def qualification(self,date):
        assert date==self.date
        return {p.name:sha(p) for p in self.first.iterdir() if p.suffix=='.jsonl'}
    def controller(self):
        c=b.BatchController(self,{'plan':{'permit':{'batch_inventory':self.batch_inventory}}},self.root/'unused_manifest')
        c.life=lambda lease,date:self
        return c
    def reader_callback(self,proof):
        def reader(staging,artifacts,selection,life):
            assert selection==self.selection and life is self
            proof['synthetic_reader']=True
            return True
        return reader


class InterfaceTests(unittest.TestCase):
    def test_original_default_hook_is_observation_only(self):
        hook=P.accept_production_date.__kwdefaults__['inject']
        for phase in PHASES:self.assertIsNone(hook(phase))

    def test_qualified_method_requires_explicit_keyword(self):
        self.assertEqual(inspect.signature(Q.accept_production_date).parameters['inject'].default,inspect.Parameter.empty)
        self.assertIs(Q.accept_production_date.__code__,P.accept_production_date.__code__)
        inspect.signature(Q.accept_production_date).bind(None,{},Path('fixture'),reader_validator=lambda *a:True,
                                                       inject=P.accept_production_date.__kwdefaults__['inject'])

    def accept_from_controller(self,lifecycle):
        f=Fixture(lifecycle)
        with patch.dict(f.method.__globals__,{'qualification':f.qualification}),patch.object(b,'reader_callback',f.reader_callback):
            f.controller().accept_worker(f.lease,f.date,f.marker,{})
        self.assertTrue(f.finished);self.assertTrue(f.released)
        self.assertEqual(f.phases,list(PHASES))
        self.assertIs(f.receipt['second_replay_executed'],False)
        return f

    def test_original_controller_acceptance(self):self.accept_from_controller(P)
    def test_qualified_controller_acceptance(self):self.accept_from_controller(Q)

    def test_explicit_callback_forwarded_to_publication_for_both(self):
        for lifecycle in (P,Q):
            f=Fixture(lifecycle);observed=[]
            with patch.dict(f.method.__globals__,{'qualification':f.qualification}):
                f.accept_production_date(f.record['result'],f.attempt,reader_validator=lambda *a:True,
                                         inject=lambda stage:observed.append(stage))
            self.assertEqual(observed,list(PHASES));self.assertTrue(f.finished)

    def test_injected_failure_propagates_for_both(self):
        for lifecycle in (P,Q):
            f=Fixture(lifecycle)
            def fail(stage):
                if stage=='before_receipt':raise RuntimeError('publication injection')
            with patch.dict(f.method.__globals__,{'qualification':f.qualification}):
                with self.assertRaisesRegex(RuntimeError,'publication injection'):
                    f.accept_production_date(f.record['result'],f.attempt,reader_validator=lambda *a:True,inject=fail)
            self.assertFalse(f.finished);self.assertFalse(f.released)

    def test_controller_does_not_swallow_publication_failure(self):
        f=Fixture(Q)
        def fail(*a,inject,**kw):inject('before_receipt');raise RuntimeError('publication failure')
        f.publish=fail
        with patch.dict(f.method.__globals__,{'qualification':f.qualification}),patch.object(b,'reader_callback',f.reader_callback):
            with self.assertRaisesRegex(RuntimeError,'publication failure'):
                f.controller().accept_worker(f.lease,f.date,f.marker,{})
        self.assertFalse(f.finished);self.assertFalse(f.released)

    def test_sealed_worker_hash_check_preserved(self):
        f=Fixture(Q);f.registry[str(f.marker)]['stored_sha256']='0'*64
        with self.assertRaisesRegex(RuntimeError,'WORKER_RESULT_HASH_CONFLICT'):
            f.controller().accept_worker(f.lease,f.date,f.marker,{})
        self.assertFalse(f.finished)


if __name__=='__main__':unittest.main(verbosity=2)
