"""Explicit continuation of accepted528 controller with accepted529 Stage05 seam.

No new reconstruction pipeline, calculation, bulk entrypoint or guard exemption.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True
from signalforge.runtime.storage_governance_v100 import sha,require,digest

GATE='VALIDATE_BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V101'
OLD_GATE='VALIDATE_BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V100'
OUT=ROOT/'artifacts/current_run/530_validate_two_group_storage_governed_recovery_canary_v101'
RUN=ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g530'
PRIOR=ROOT/'artifacts/current_run/528_validate_two_group_storage_governed_recovery_canary_v100'
REPAIR=ROOT/'artifacts/current_run/529_repair_governed_stage05_atomic_replacement_compatibility_v100'
CONTROLLER=ROOT/'tools/workflow/historical_replay/validate_two_group_storage_governed_recovery_canary_v100.py'
CONTROLLER_SHA='5b00d0f6798b51f80926477259a2424e47830f014e627e980e8621e6f5535892'
REPAIR_SHA='27a7b5d2eafce2066e678bfc53dc805ccec8366a473e54df630cb6bb0672ceb1'
PRIOR_SHA='b3e4cbfc96afa32f93b4ff14b9f9d92b04ede56122befc0d3ca25885d601b810'


def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def bind_controller():
    require(sha(CONTROLLER)==CONTROLLER_SHA,'ACCEPTED_CANARY_CONTROLLER_CHANGED')
    spec=importlib.util.spec_from_file_location('gate530_existing_controller',CONTROLLER)
    base=importlib.util.module_from_spec(spec);sys.modules[spec.name]=base;spec.loader.exec_module(base)
    original_baseline=base.baseline;OriginalObservation=base.Observation;original_execute_worker=base.execute_worker
    base.GATE=GATE;base.OUT=OUT;base.RUN=RUN
    # The same finite controller launches this versioned binder in fresh workers.
    base.__file__=__file__
    def verified_adapter():
        package=read(REPAIR/'package_manifest.json')
        require(sha(REPAIR/'package_manifest.json')==REPAIR_SHA,'ACCEPTED_REPAIR_PACKAGE_CHANGED')
        for rec in package['sources']:require(sha(ROOT/rec['path'])==rec['sha256'],'REPAIR_IMPLEMENTATION_CHANGED:'+rec['path'])
        from tools.workflow.historical_replay.storage_governed_stage05_atomic_compatibility_v100 import Stage05AtomicReplacementLifecycle
        from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as accepted
        require(sha(accepted.CORE)==accepted.CORE_SHA and sha(base.ADAPTER)==base.ADAPTER_SHA,'ACCEPTED_CORE_OR_GOVERNANCE_CHANGED')
        return SimpleNamespace(GovernedRecoveryLifecycle=Stage05AtomicReplacementLifecycle,
            CORE=accepted.CORE,CORE_SHA=accepted.CORE_SHA,MANIFEST_SHA=accepted.MANIFEST_SHA,CALLS_SHA=accepted.CALLS_SHA)
    base.adapter=verified_adapter
    def baseline():
        extra={}
        def check(path,value):
            path=Path(path);path=path if path.is_absolute() else ROOT/path
            require(sha(path)==value,'CONTINUATION_PREDECESSOR_CHANGED:'+str(path))
            extra[str(path.relative_to(ROOT))]=value
        for folder,pin in [(PRIOR,PRIOR_SHA),(REPAIR,REPAIR_SHA)]:
            check(folder/'package_manifest.json',pin);package=read(folder/'package_manifest.json')
            for name,value in package['evidence'].items():check(name,value)
            if folder==REPAIR:
                for rec in package['sources']:check(rec['path'],rec['sha256'])
            else:check(package['runner']['path'],package['runner']['sha256'])
        result=read(REPAIR/'result.json')
        require(result['is_ready'] and result['historical_sha_parity'] and result['deterministic_replay']
            and result['focused_regressions_passed']==12 and result['accepted_storage_governance_tests_passed']==18
            and result['recommended_next_gate']==GATE,'STAGE05_REPAIR_NOT_ACCEPTED')
        # Gate527 names its originalV100 successor. Verify that original assertion
        # under its original gate label, then use accepted529 to authorize V101.
        base.GATE=OLD_GATE
        try:expected=original_baseline()
        finally:base.GATE=GATE
        selections=read(PRIOR/'selected_frozen_inputs.json')
        for selection in selections:
            m=selection['metadata']['05_OPPORTUNITY.COMPLETE.json']
            check(m['state_input']['path'],m['state_input']['sha256'])
            check(m['adapter_path'],m['adapter_sha256'])
        before=read(REPAIR/'repair_final_governance_state.json')
        root=Path(read(PRIOR/'admission_evidence.json')['state_root'])
        current=read(root/'admission_state_v100.json')
        require(current['sha256']==digest(current['state']),'SHARED_VOLUME_STATE_DIGEST_CHANGED')
        held={key:l for key,l in before['leases'].items()}
        require(all(l['status']=='FAILED_BLOCKED' and current['state']['leases'].get(key)==l for key,l in held.items()),'PRIOR_HELD_LEASE_CHANGED')
        require(all(key in held or l['status']=='CLOSED' for key,l in current['state']['leases'].items()),'UNVERIFIED_CONCURRENT_WRITER_LEASE')
        for l in held.values():
            for artifact in l['artifacts'].values():
                if not artifact['deleted']:check(artifact['path'],artifact['stored_sha256'])
        base.write(OUT/'prior_held_lease_preservation_contract.json',{'state_root':str(root),'leases':held,
            'old_workspaces_adopted':False,'old_reservations_released':False,'old_scratch_reused':False,
            'admission_must_include_all_held_reservations':True})
        expected.update(extra)
        base.write(OUT/'continuation_binding.json',{'gate':GATE,'existing_controller_sha256':CONTROLLER_SHA,'repair_package_sha256':REPAIR_SHA,
            'lifecycle':'Stage05AtomicReplacementLifecycle; inherited accepted Stage02-13 reconstruct_two_pass and acceptance lifecycle',
            'dates':list(base.DATES),'fresh_run_root':str(RUN),'fresh_worker_per_date':True,'pipeline_semantics_changed':False,
            'capacity_overhead_metric':'time inside unchanged capacity check plus in-memory observation wrapper; not total governance overhead',
            'workflow_reconciliation':'Accepted529 repair advances the original527/528 canary contract to V101. Older501 pointers preserved.'})
        return expected
    base.baseline=baseline
    class TimedObservation(OriginalObservation):
        def __init__(self,g,lease):
            super().__init__(g,lease)
            self.data.update(capacity_check_seconds=0.0,maximum_capacity_check_seconds=0.0)
            capacity=g._capacity
            def timed(state,*,extra=0):
                begin=time.perf_counter()
                try:return capacity(state,extra=extra)
                finally:
                    elapsed=time.perf_counter()-begin
                    self.data['capacity_check_seconds']+=elapsed
                    self.data['maximum_capacity_check_seconds']=max(elapsed,self.data['maximum_capacity_check_seconds'])
            g._capacity=timed
    base.Observation=TimedObservation
    def execute_worker(state,lease,date):
        begin=time.perf_counter();status,metrics=original_execute_worker(state,lease,date)
        metrics['worker_wall_seconds']=time.perf_counter()-begin
        metrics['capacity_check_wall_fraction']=metrics['capacity_check_seconds']/metrics['worker_wall_seconds']
        base.write(OUT/(date+'_worker_storage_metrics.json'),metrics)
        return status,metrics
    base.execute_worker=execute_worker
    return base


def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');p.add_argument('--static-check',action='store_true')
    p.add_argument('--worker',action='store_true');p.add_argument('--state');p.add_argument('--lease');p.add_argument('--date',choices=['2021-08-12','2025-08-15'])
    args=p.parse_args();base=bind_controller()
    if args.static_check:
        compile(Path(__file__).read_text(encoding='utf-8'),str(Path(__file__)),'exec')
        require(base.DATES==('2021-08-12','2025-08-15'),'DATE_SCOPE_DRIFT')
        require(base.adapter().GovernedRecoveryLifecycle.__name__=='Stage05AtomicReplacementLifecycle','REPAIRED_LIFECYCLE_NOT_BOUND')
        print('static_compile_and_repaired_binding_passed; no historical execution');return 0
    status=base.main(args)
    if not args.worker:
        r=read(OUT/'result.json')
        r['decision']='BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V101_ACCEPTED' if r['is_ready'] else 'BOUNDED_TWO_GROUP_STORAGE_GOVERNED_RECOVERY_CANARY_V101_BLOCKED'
        r['workflow_reconciliation']='Accepted527/519 reconstruction and accepted529 exact Stage05 repair govern V101; older501 pointers preserved.'
        r['accepted_stage05_repair_package_sha256']=REPAIR_SHA
        base.write(OUT/'result.json',r)
        # Final package/compact documentation is produced after inspecting this
        # finite run's existing outcomes; do not automatically execute another gate.
    return status


if __name__=='__main__':raise SystemExit(main())
