"""Native fixture boundary tests; production acceptance success is not claimed."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from tests.test_sustain103_recovery_reconciliation_candidate_v100 import make_fixture,decision,write
from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as c
from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as runtime
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance
from signalforge.runtime.storage_governance_v100 import GIB,NativeFile
from signalforge.runtime.storage_governed_extent_writer_v100 import MODE,EXTENT
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import QUALIFICATION_SHA,ProductionRecoveryLifecycle


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root,self.registry=make_fixture()
        self.observation=runtime.capture_observation(ROOT/c.GAP_PATH,root=self.root)
        self.state_root=self.root/'state';self.state_root.mkdir()
        source=(ROOT/c.GAP_PATH).read_bytes()
        (self.root/'exact_original_state.json').write_bytes(source)
        envelope=json.loads(source);envelope['state']['fixture_mode']=True
        relocations=[]
        # Copy control receipts only. Accepted output bundles remain at their
        # original paths and are never reassigned to this fixture.
        for entry in envelope['state']['leases'].values():
            ref=entry.get('closed_archive')
            if ref:
                old=Path(ref['path']);target=self.state_root/'closed_leases'/old.name
                target.parent.mkdir(exist_ok=True);shutil.copyfile(old,target)
                self.assertEqual(c.sha(target),ref['file_sha256'])
                relocations.append({'old':str(old),'new':str(target),'sha256':c.sha(target)})
                ref['path']=str(target)
        for ref in envelope['state'].get('failed_lease_retirements',{}).values():
            old=Path(ref['path']);target=self.state_root/'failed_retirements'/old.name
            target.parent.mkdir(exist_ok=True);shutil.copyfile(old,target)
            self.assertEqual(c.sha(target),ref['file_sha256'])
            with NativeFile(target,self.state_root) as handle:ref['file_id']=handle.info['file_id']
            relocations.append({'old':str(old),'new':str(target),'sha256':c.sha(target)})
            ref['path']=str(target)
        write(self.root/'fixture_control_relocations.json',{'fixture_only':True,'relocations':relocations,
            'fixture_mode_change':True,'original_state_sha256':c.sha(self.root/'exact_original_state.json')})
        envelope['sha256']=c.digest(envelope['state'])
        write(self.state_root/'admission_state_v100.json',envelope)
        self.g=DispositionVolumeGovernance(self.state_root,fixture_mode=True,free_provider=lambda:400*GIB)
        self.scope={'dates':[c.DATE],'max_attempts':1,'retry_dates':[],'lineage_sequence':2,
                    'parent_attempt_ids':[c.OLD_ATTEMPT,c.USED_ATTEMPT],
                    'attempt_id':uuid.uuid4().hex,'batch_id':'j27_'+uuid.uuid4().hex[:10]}
        self.inventory=self.root/'inventory.json'
        write(self.inventory,{'manifest_sha256':base.MANIFEST_SHA,'execution_mode':MODE,
                              'protected_hashes':{'fixture':'1'*64}})
        self.p={'run_id':self.scope['batch_id'],'scope':'BOUNDED_BATCH','dates':[c.DATE],
                'manifest_sha256':base.MANIFEST_SHA,'call_inputs_sha256':base.CALLS_SHA,
                'binding_sha256':'3'*64,'policy_sha256':self.g.policy.sha256,
                'retained_cap':2*GIB,'date_caps':{c.DATE:10*GIB},'max_attempts':1,'retry_dates':[],
                'expires_epoch':int(time.time())+3600,'known_writers':True,'execution_mode':MODE,
                'extent_bytes':EXTENT,'determinism_qualification_sha256':QUALIFICATION_SHA,
                'production_lifecycle_sha256':c.sha(ROOT/'tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py'),
                'qualification_resolver_sha256':c.sha(ROOT/'tools/workflow/historical_replay/production_configuration_qualification_v100.py'),
                'scratch_release_adapter_sha256':c.sha(ROOT/'tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py'),
                'immutable_receipt_adapter_sha256':c.sha(ROOT/'tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py'),
                'extent_writer_sha256':c.sha(ROOT/'src/signalforge/runtime/storage_governed_extent_writer_v100.py'),
                'exception_attempt_id':self.scope['attempt_id'],'lineage_sequence':2,
                'batch_inventory':{'path':str(self.inventory),'sha256':c.sha(self.inventory)}}
        self.producer={'path':'fixture-only','version':'v100','sha256':base.CORE_SHA,'configuration_sha256':'3'*64}

    def lease(self):
        return self.g.admit_batch(self.p,accepted_permit_sha256=c.digest(self.p),
                                 owned_root=self.root/'owned',peak_cap=12*GIB)

    def test_exact_snapshot_is_observation_not_historical_recovery(self):
        self.assertEqual(c.sha(self.root/'exact_original_state.json'),
            '812dc69a6b85470f09eadf67e4daaec1943fefcef8d173f95a5888c2e291252c')
        self.assertFalse(self.observation['historical_payload_verified'])
        self.assertEqual(self.observation['historical_expected_sha256'],c.GAP_SHA)
        self.assertNotEqual(self.observation['payload_sha256'],c.GAP_SHA)

    def test_native_admission_reservation_and_stop_preserve_both_failures(self):
        before=c.sha(self.g.state_path);lease=self.lease()
        runtime.reserve_new_lineage(self.g,lease,self.scope,observation=self.observation,root=self.root)
        self.assertNotEqual(before,c.sha(self.g.state_path))
        self.g.attach_worker(lease)
        self.g.safe_stop(lease,{'fixture_only':True,'reason':'NO_HISTORICAL_EXECUTION'})
        after=runtime.verify_operational_state(self.g.state_path,self.observation,root=self.root)
        self.assertEqual(after['leases'][lease]['dates'][c.DATE]['attempts'],1)
        self.assertEqual(after['leases'][lease]['status'],'FAILED_BLOCKED')
        self.assertEqual(after['leases'][lease]['dates'][c.DATE]['exceptional_lineage']['sequence'],2)
        with self.assertRaisesRegex(RuntimeError,'RESERVATION_BINDING'):
            runtime.reserve_new_lineage(self.g,lease,self.scope,observation=self.observation,root=self.root)

    def test_protected_failure_mutation_rejected_even_with_valid_checksum(self):
        with self.g.transaction() as state:state['leases'][c.USED_LEASE]['dates'][c.DATE]['attempts']=0
        with self.assertRaisesRegex(RuntimeError,'PROTECTED_FAILURE_CHANGED'):
            runtime.verify_operational_state(self.g.state_path,self.observation,root=self.root)

    def test_fresh_namespace_and_consumed_identity_rejected(self):
        self.lease()
        with self.assertRaises(RuntimeError):self.lease()
        for attempt in (c.OLD_ATTEMPT,c.USED_ATTEMPT):
            bad={**self.scope,'attempt_id':attempt}
            with self.assertRaisesRegex(RuntimeError,'NEW_LINEAGE'):c.check_lineage(bad)

    def test_all_three_original_method_bodies_share_qualification(self):
        cls=runtime.bind_lifecycle()
        for name in ('reconstruct_once','accept_production_date','validate_receipt'):
            original=getattr(runtime.batch.DateOwnedScratchRecoveryLifecycle,name)
            method=getattr(cls,name)
            self.assertEqual(method.__code__.co_code,original.__code__.co_code)
            self.assertIs(method.__globals__['qualification'],runtime.qualification)

    def test_original_acceptance_guard_is_an_unresolved_positive_boundary(self):
        lease=self.lease()
        runtime.reserve_new_lineage(self.g,lease,self.scope,observation=self.observation,root=self.root)
        cls=runtime.bind_lifecycle()
        selection={'decision_date':c.DATE,'binding':{'producer_configuration_group':'fixture'}}
        life=cls(self.g,lease,self.producer,fixture_mode=True,selection=selection,batch_inventory=self.p['batch_inventory'])
        def must_not_run(*a):raise AssertionError('reader called before real-result guard')
        with self.assertRaisesRegex(RuntimeError,'REAL_SINGLE_PASS_RESULTS_REQUIRED'):
            life.accept_production_date({},self.root/'unused',reader_validator=must_not_run,
                inject=ProductionRecoveryLifecycle.accept_production_date.__kwdefaults__['inject'])
        with self.assertRaisesRegex(RuntimeError,'REAL_FROZEN_WORKER_REQUIRED'):
            life.reconstruct_once()
        with self.assertRaisesRegex(RuntimeError,'FIXTURE_MODE_MISMATCH'):
            cls(self.g,lease,self.producer,fixture_mode=False,selection=selection,batch_inventory=self.p['batch_inventory'])
        with self.assertRaisesRegex(RuntimeError,'SINGLE_VOLUME_STATE_ROOT_REQUIRED'):
            DispositionVolumeGovernance(self.state_root,fixture_mode=False)

    def test_worker_controller_exit_is_propagated_in_fresh_venv_process(self):
        code="from tools.workflow.historical_replay.sustain103_recovery_runtime_candidate_v100 import execution_exit_code; raise SystemExit(execution_exit_code({'returncode':7,'phase':'FAILED_BLOCKED'}))"
        r=subprocess.run([sys.executable,'-B','-c',code],cwd=ROOT,capture_output=True,text=True,timeout=60)
        self.assertEqual(r.returncode,7,r.stderr)
        with self.assertRaisesRegex(RuntimeError,'DURABLE_ACCEPTANCE_REQUIRED'):
            runtime.execution_exit_code({'returncode':0,'phase':'FAILED_BLOCKED'})

    def test_actual_read_only_june27_qualification_uses_reconciled_source_authority(self):
        inventory=json.loads((ROOT/'artifacts/srjpf/v112_final_20261030/source_inventory_v112.json').read_bytes())
        sources={row['path']:row['sha256'] for row in inventory['sources']}
        for module in (c,runtime):
            sources[Path(module.__file__).resolve().relative_to(ROOT).as_posix()]=c.sha(module.__file__)
        pp,pd=decision(self.root,c.KINDS[0],scope={'runtime_sources':sources})
        c.append_fixture_decision(self.registry,pp,root=self.root)
        sp,sd=decision(self.root,c.KINDS[1],prior=pd,scope={'runtime_sources':sources})
        c.append_fixture_decision(self.registry,sp,root=self.root)
        checked=runtime.bind_source_context(self.registry,root=self.root)
        self.assertFalse(checked['historical_payload_verified'])
        expected=runtime.qualification(c.DATE)
        self.assertEqual(len(expected),10)
        write(self.root/'read_only_qualification_result.json',{'fixture_registry_only':True,
            'real_frozen_payload_hashes':expected,'historical_payload_verified':False,
            'production_executed':False})

    def test_permit_and_live_records_bind_exact_physical_decision(self):
        prefix=self.root/'prefix.json';write(prefix,{'fixture_only':True})
        plan={'dates':[c.DATE],'limit':1,'permit':self.p}
        bindings={'dates':[c.DATE],'max_dates':1,'hard_stop_before':'2023-06-28',
                  'plan_sha256':c.digest(plan),'permit_sha256':c.digest(self.p),
                  'prefix_file_sha256':c.sha(prefix),'attempt_id':self.scope['attempt_id']}
        pp,pd=decision(self.root,'PERMIT_ISSUANCE',scope={**bindings,'permit_issuance_authorized':True})
        lp,ld=decision(self.root,'LIVE_PRODUCTION_CONTINUATION',scope={**bindings,
            'simulated_live_continuation_authorized':True,'permit_issuance_decision_path':str(pp.resolve()),
            'permit_issuance_decision_sha256':c.sha(pp)})
        result=runtime.validate_fixture_authorization_pair(pp,lp,plan=plan,prefix_file=prefix,root=self.root)
        self.assertFalse(result['production_authority_granted'])
        ld['scope']['permit_issuance_decision_sha256']='0'*64
        ld['record_sha256']=c.digest({**ld,'record_sha256':None});write(lp,ld)
        with self.assertRaisesRegex(RuntimeError,'PERMIT_TO_LIVE_PHYSICAL'):
            runtime.validate_fixture_authorization_pair(pp,lp,plan=plan,prefix_file=prefix,root=self.root)


if __name__=='__main__':unittest.main()
