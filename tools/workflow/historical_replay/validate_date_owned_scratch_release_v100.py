"""Finite repair validation; reuses the exact accepted two-date controller."""
import argparse, json, shutil, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'src')];sys.dont_write_bytecode=True
from tools.workflow.historical_replay import validate_production_recovery_execution_mode_v100 as accepted
from tools.workflow.historical_replay.production_date_owned_scratch_release_v100 import DateOwnedScratchRecoveryLifecycle
from signalforge.runtime.storage_governance_v100 import sha, require, digest
OLD=accepted.OUT
OUT=ROOT/'artifacts/current_run/535_repair_per_date_scratch_release_v100'
GATE='REPAIR_GOVERNED_PER_DATE_SCRATCH_RELEASE_JOURNAL_COMPATIBILITY_V100'
ADAPTER=ROOT/'tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py'
TEST=ROOT/'tests/test_date_owned_scratch_release_v100.py'
PACKAGE_SHA='6fde32a0646079135084e360c9a912d147c012c7bdb3800d858d27a5cce92a6b'
original_baseline=accepted.predecessor_baseline
original_write=accepted.write
original_child=accepted.child
original_gate=accepted.GATE


def predecessor():
    require(sha(OLD/'package_manifest_reconciled_v100.json')==PACKAGE_SHA,'GATE534_PACKAGE_CHANGED')
    package=accepted.read(OLD/'package_manifest_reconciled_v100.json')
    refs={}
    for group in ('sources','evidence'):
        for name,value in package[group].items():
            require(sha(ROOT/name)==value,'GATE534_BINDING_CHANGED:'+name);refs[name]=value
    result=accepted.read(OLD/'result_reconciled_v100.json')
    require(result['recommended_next_gate']==GATE and result['stage12_exact_parity'] and result['stage13_exact_parity'],
            'REPAIR_PREDECESSOR_NOT_VERIFIED')
    accepted.GATE=original_gate
    try:refs.update(original_baseline())
    finally:accepted.GATE=GATE
    previous=accepted.read(OLD/'final_governance_state.json')
    for lease in previous['leases'].values():
        if lease['permit']['run_id']==original_gate:
            for a in lease['artifacts'].values():
                if not a['deleted']:
                    require(sha(a['path'])==a['stored_sha256'],'FAILED_EVIDENCE_CHANGED')
                    refs[str(Path(a['path']).relative_to(ROOT))]=a['stored_sha256']
    diagnostic=accepted.read(OLD/'cleanup_boundary_diagnosis_v100.json')
    for name,value in diagnostic['journal_segments'].items():
        require(sha(name)==value,'FAILED_JOURNAL_CHANGED');refs[str(Path(name).relative_to(ROOT))]=value
    tests=accepted.read(OUT/'tests/scratch_release_verified/scratch_release_tests.json')
    require(tests['passed']==10 and tests['errors']==tests['failures']==0 and tests['adapter_sha256']==sha(ADAPTER),
            'SCRATCH_RELEASE_REGRESSIONS_FAILED')
    for path in (ADAPTER,TEST,Path(__file__)):
        compile(path.read_text(encoding='utf-8'),str(path),'exec')
        refs[str(path.relative_to(ROOT))]=sha(path)
    return refs


def write(path,value):
    if Path(path).name=='execution_contract.json':
        value['permit']['scratch_release_adapter_sha256']=sha(ADAPTER)
        value['permit_sha256']=digest(value['permit'])
        value['predecessor_package_sha256']=PACKAGE_SHA
        value['scratch_release_scope']='LEASE_DATE_ATTEMPT_RECEIPT'
    elif Path(path).name=='result.json':
        value['decision']='GOVERNED_PER_DATE_SCRATCH_RELEASE_JOURNAL_COMPATIBILITY_V100_VALIDATED' if value['is_ready'] else 'GOVERNED_PER_DATE_SCRATCH_RELEASE_JOURNAL_COMPATIBILITY_V100_BLOCKED'
        value['accepted_tests_reused']=69;value['focused_regression_tests_passed']=10
        value['benchmarks_reused_from_gate534']=True
        value['workflow_reconciliation']='Gate501 pointers preserved; verified Gate534 evidence and explicit bounded repair authorization govern.'
    elif Path(path).name=='package_manifest.json':
        for p in (ADAPTER,TEST):value['sources'][str(p.relative_to(ROOT))]=sha(p)
        value['predecessor_package_sha256']=PACKAGE_SHA
    return original_write(path,value)


def child(command,label):
    if label.startswith('benchmark_'):
        source=OLD/(label+'.json')
        package=accepted.read(OLD/'package_manifest_reconciled_v100.json')
        require(sha(source)==package['evidence'][str(source.relative_to(ROOT))],'REUSED_BENCHMARK_CHANGED')
        shutil.copyfile(source,OUT/source.name)
        print(json.dumps({'phase':label,'reused_accepted_writer_benchmark':True}),flush=True)
        return 0,None,0.0
    return original_child(command,label)


def main():
    p=argparse.ArgumentParser();p.add_argument('--execute',action='store_true');p.add_argument('--worker',action='store_true')
    p.add_argument('--state');p.add_argument('--lease');p.add_argument('--date',choices=accepted.DATES)
    p.add_argument('--benchmark-mode',choices=('legacy','production'));args=p.parse_args()
    require(not args.benchmark_mode,'NO_NEW_BENCHMARK_AUTHORIZED')
    if not args.worker:
        require(args.execute,'EXPLICIT_BOUNDED_VALIDATION_REQUIRED')
        require(sha(OLD/'package_manifest_reconciled_v100.json')==PACKAGE_SHA,'GATE534_PACKAGE_CHANGED')
        package=accepted.read(OLD/'package_manifest_reconciled_v100.json')
        for name in ('original_governance/acceptance_test_results.json','stage05/regression_results.json',
                     'publication/publication_test_results.json','production_release/production_tests.json'):
            source=OLD/'tests'/name
            require(sha(source)==package['evidence'][str(source.relative_to(ROOT))],'ACCEPTED_TEST_EVIDENCE_CHANGED')
            dest=OUT/'tests'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
    accepted.OUT=OUT;accepted.RUN=ROOT/'artifacts/historical_recovery/stage02_to_stage13_v100/g535'
    accepted.GATE=GATE;accepted.__file__=__file__
    accepted.ProductionRecoveryLifecycle=DateOwnedScratchRecoveryLifecycle
    accepted.predecessor_baseline=predecessor;accepted.write=write;accepted.child=child
    return accepted.main(args)

if __name__=='__main__':raise SystemExit(main())
