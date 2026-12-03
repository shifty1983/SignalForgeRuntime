"""Finite V102 continuation: accepted controller/core and stage-owned publication.

No calculation change, bulk entrypoint, retry, old-scratch reuse or guard exemption.
"""
import argparse
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from signalforge.runtime.storage_governance_v100 import sha,require,digest,NativeFile

GATE='VALIDATE_BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V102'
OLD_GATE='VALIDATE_BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V100'
OUT=ROOT/'artifacts/current_run/532_validate_two_group_storage_governed_recovery_canary_v102'
RUN=ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g532'
REPAIR=ROOT/'artifacts/current_run/531_reconcile_stage02_to_stage13_governed_publication_boundaries_v100'
REPAIR_SHA='f0b771a79a3321cb6db901244995f1fe9cef0033fc2ecef6ec313de0738f0857'
CONTROLLER=ROOT/'tools/workflow/historical_replay/validate_two_group_storage_governed_recovery_canary_v100.py'
CONTROLLER_SHA='5b00d0f6798b51f80926477259a2424e47830f014e627e980e8621e6f5535892'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def bind_controller():
    require(sha(CONTROLLER)==CONTROLLER_SHA,'ACCEPTED_CANARY_CONTROLLER_CHANGED')
    spec=importlib.util.spec_from_file_location('gate532_existing_controller',CONTROLLER)
    base=importlib.util.module_from_spec(spec);sys.modules[spec.name]=base;spec.loader.exec_module(base)
    original_baseline=base.baseline;OriginalObservation=base.Observation;execute_worker=base.execute_worker
    base.GATE=GATE;base.OUT=OUT;base.RUN=RUN;base.__file__=__file__
    def adapter():
        require(sha(REPAIR/'package_manifest.json')==REPAIR_SHA,'ACCEPTED_PUBLICATION_PACKAGE_CHANGED')
        for path,value in read(REPAIR/'package_manifest.json')['source_files'].items():
            require(sha(ROOT/path)==value,'PUBLICATION_IMPLEMENTATION_CHANGED:'+path)
        from tools.workflow.historical_replay.storage_governed_publication_boundaries_v100 import StageOwnedPublicationLifecycle
        from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as accepted
        require(sha(accepted.CORE)==accepted.CORE_SHA and sha(base.ADAPTER)==base.ADAPTER_SHA,'ACCEPTED_CORE_OR_GOVERNANCE_CHANGED')
        return SimpleNamespace(GovernedRecoveryLifecycle=StageOwnedPublicationLifecycle,
            CORE=accepted.CORE,CORE_SHA=accepted.CORE_SHA,MANIFEST_SHA=accepted.MANIFEST_SHA,CALLS_SHA=accepted.CALLS_SHA)
    base.adapter=adapter
    def baseline():
        extra={}
        def check(path,value):
            path=Path(path);path=path if path.is_absolute() else ROOT/path
            require(sha(path)==value,'CONTINUATION_PREDECESSOR_CHANGED:'+str(path))
            extra[str(path.relative_to(ROOT))]=value
        check(REPAIR/'package_manifest.json',REPAIR_SHA)
        p=read(REPAIR/'package_manifest.json')
        for group in ('source_files','evidence'):
            for path,value in p[group].items():check(path,value)
        r=read(REPAIR/'result.json')
        require(r['is_ready'] and r['gate_status']=='CLOSED_DOCUMENTED_ACCEPTED_FOR_PUBLICATION_COMPATIBILITY'
            and r['focused_publication_tests_passed']==18 and r['original_governance_tests_passed']==18
            and r['accepted_stage05_regressions_passed']==12 and not r['remaining_unvalidated_distinct_publication_mechanisms']
            and r['recommended_next_gate']==GATE,'PUBLICATION_RECONCILIATION_NOT_ACCEPTED')
        base.GATE=OLD_GATE
        try:expected=original_baseline()
        finally:base.GATE=GATE
        # Gate531's accepted baseline also protects failed528/530, accepted529,
        # source authorities and workflow pointers. Never adopt their workspaces.
        for path,value in read(REPAIR/'protected_baseline.json').items():
            if path in expected:require(expected[path]==value,'PREDECESSOR_BASELINE_DISAGREEMENT:'+path)
            elif path not in extra:check(path,value)
        prior=read(REPAIR/'publication_validation_final_state.json')
        root=ROOT/'artifacts/storage_governance'/prior['volume_id']
        current=read(root/'admission_state_v100.json')
        require(current['sha256']==digest(current['state']),'VOLUME_STATE_DIGEST_CHANGED')
        held=prior['leases']
        require(len(held)==6 and all(l['status']=='FAILED_BLOCKED' and current['state']['leases'].get(k)==l
            for k,l in held.items()),'PRIOR_HELD_LEASE_CHANGED')
        require(all(k in held or l['status']=='CLOSED' for k,l in current['state']['leases'].items()),'UNVERIFIED_CONCURRENT_WRITER_LEASE')
        partial=read(ROOT/'artifacts/current_run/530_validate_two_group_storage_governed_recovery_canary_v101/post_stop_preservation_verification.json')['partial_stage06']
        prior_scratch={}
        for l in held.values():
            for artifact in l['artifacts'].values():
                if artifact['deleted']:continue
                path=Path(artifact['path'])
                if artifact['hash_state']=='SEALED_EXACT':value=artifact['stored_sha256']
                else:
                    require(str(path)==partial['path'] and not partial['authoritative'],'UNVERIFIED_UNSEALED_OLD_SCRATCH')
                    value=partial['sha256']
                check(path,value)
                with NativeFile(path,l['owned_root']) as h:
                    require(h.info['file_id']==artifact['file_id'] and h.info['allocated_bytes']==artifact['allocated_bytes']
                        and h.info['logical_bytes']==artifact['logical_bytes'] and h.info['link_count']==1,'OLD_SCRATCH_NATIVE_IDENTITY_CHANGED')
                    prior_scratch[str(path)]={'sha256':value,'native':h.info,'hash_state':artifact['hash_state'],
                        'historical_authority':False,'reused':False}
        base.write(OUT/'prior_held_lease_preservation_contract.json',{'state_root':str(root),'leases':held,
            'scratch':prior_scratch,'old_workspaces_adopted':False,'old_reservations_released':False,
            'old_scratch_reused':False,'admission_must_include_all_held_reservations':True})
        expected.update(extra)
        expected[str(Path(__file__).relative_to(ROOT))]=sha(Path(__file__))
        base.write(OUT/'continuation_binding.json',{'gate':GATE,'existing_controller_sha256':CONTROLLER_SHA,
            'publication_package_sha256':REPAIR_SHA,'lifecycle':'StageOwnedPublicationLifecycle',
            'reconstruction':'Inherited accepted reconstruct_two_pass and accept_reconstructed_date; same producers/oracles',
            'dates':list(base.DATES),'fresh_run_root':str(RUN),'fresh_worker_per_date':True,
            'pipeline_semantics_changed':False,'whole_history_authorized':False,
            'workflow_reconciliation':'Accepted531 publication contract and527/519 reconstruction govern V102; older501 pointers preserved.'})
        return expected
    base.baseline=baseline
    class TimedObservation(OriginalObservation):
        def __init__(self,g,lease):
            # Parent observations must not stack across dates and mutate the
            # earlier date's metrics. Restore the unchanged underlying methods.
            if hasattr(g,'_gate532_original_methods'):
                g.settle_write,g._capacity,g.transaction,g.governed_open=g._gate532_original_methods
            else:g._gate532_original_methods=(g.settle_write,g._capacity,g.transaction,g.governed_open)
            super().__init__(g,lease)
            self.data.update(capacity_check_seconds=0.0,maximum_capacity_check_seconds=0.0,
                governed_io_main_seconds=0.0,governed_io_background_seconds=0.0,
                transaction_entry_count=0,governed_writer_call_count=0)
            capacity,transaction,opened=g._capacity,g.transaction,g.governed_open
            local=threading.local();owner=threading.get_ident()
            @contextmanager
            def observe_io():
                depth=getattr(local,'depth',0);local.depth=depth+1;begin=time.perf_counter()
                try:yield
                finally:
                    local.depth=depth
                    if depth==0:
                        field='governed_io_main_seconds' if threading.get_ident()==owner else 'governed_io_background_seconds'
                        self.data[field]+=time.perf_counter()-begin
            def timed_capacity(state,*,extra=0):
                begin=time.perf_counter()
                try:return capacity(state,extra=extra)
                finally:
                    elapsed=time.perf_counter()-begin
                    self.data['capacity_check_seconds']+=elapsed
                    self.data['maximum_capacity_check_seconds']=max(elapsed,self.data['maximum_capacity_check_seconds'])
            @contextmanager
            def timed_transaction():
                self.data['transaction_entry_count']+=1
                with observe_io(),transaction() as state:yield state
            def timed_open(*args,**kwargs):
                with observe_io():writer=opened(*args,**kwargs)
                for name in ('write','flush','close'):
                    original=getattr(writer,name)
                    def call(*a,_original=original,**k):
                        self.data['governed_writer_call_count']+=1
                        with observe_io():return _original(*a,**k)
                    setattr(writer,name,call)
                return writer
            g._capacity=timed_capacity;g.transaction=timed_transaction;g.governed_open=timed_open
    base.Observation=TimedObservation
    def observed_worker(state,lease,date):
        begin=time.perf_counter();status,metrics=execute_worker(state,lease,date)
        metrics['worker_wall_seconds']=time.perf_counter()-begin
        metrics['capacity_check_wall_fraction']=metrics['capacity_check_seconds']/metrics['worker_wall_seconds']
        metrics['governed_io_main_wall_fraction']=metrics['governed_io_main_seconds']/metrics['worker_wall_seconds']
        metrics['timing_scope']='Union of outermost governed writer calls and volume transactions, including durable I/O and validation; instrumentation included, engine calculations outside these scopes excluded. Capacity timing overlaps and must not be added.'
        base.write(OUT/(date+'_worker_storage_metrics.json'),metrics)
        return status,metrics
    base.execute_worker=observed_worker
    return base


def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');p.add_argument('--static-check',action='store_true')
    p.add_argument('--worker',action='store_true');p.add_argument('--state');p.add_argument('--lease');p.add_argument('--date',choices=['2021-08-12','2025-08-15'])
    args=p.parse_args();base=bind_controller()
    if args.static_check:
        compile(Path(__file__).read_text(encoding='utf-8'),str(Path(__file__)),'exec')
        require(base.DATES==('2021-08-12','2025-08-15'),'DATE_SCOPE_DRIFT')
        require(base.adapter().GovernedRecoveryLifecycle.__name__=='StageOwnedPublicationLifecycle','STAGE_OWNED_PUBLICATION_NOT_BOUND')
        print('static_compile_and_stage_owned_binding_passed; no historical execution');return 0
    status=base.main(args)
    if not args.worker:
        r=read(OUT/'result.json')
        r['decision']='BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V102_ACCEPTED' if r['is_ready'] else 'BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V102_BLOCKED'
        r['accepted_publication_package_sha256']=REPAIR_SHA
        r['workflow_reconciliation']='Accepted531 publication contracts and527/519 reconstruction govern V102; older501 pointers preserved.'
        base.write(OUT/'result.json',r)
        # Package and three terminal files are finalized from inspected outcomes.
    return status


if __name__=='__main__':raise SystemExit(main())
