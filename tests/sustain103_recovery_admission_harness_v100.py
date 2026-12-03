"""Test-only fresh-process launcher. Original reconstruction guards stay active."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode=True

from tools.workflow.governance import sustain103_evidence_reconciliation_candidate_v100 as c
from tools.workflow.historical_replay import sustain103_recovery_runtime_candidate_v100 as runtime
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v101 as batch
from tools.workflow.historical_replay import sustain103_exceptional_successor_interfaces_v101 as prefix
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance
from signalforge.runtime.storage_governance_v100 import GIB,process_identity
import zstandard


def log(config,kind,**extra):
    path=Path(config['case_root'])/'processes.jsonl'
    row={'kind':kind,'identity':process_identity(),'parent_identity':process_identity(os.getppid()),
         'interpreter':sys.executable,'zstandard':zstandard.__version__,'fixture_only':True,**extra}
    with path.open('a',encoding='utf-8',newline='\n') as stream:
        stream.write(json.dumps(row,sort_keys=True)+'\n');stream.flush();os.fsync(stream.fileno())


def context(config_path,*,allowed_phases):
    config_path=Path(config_path).resolve();config=c.read(config_path)
    root=c.fixture_root(config['fixture_root'])
    c.confined(config_path,root)
    case=c.confined(config['case_root'],root)
    c.require(config_path==case/'config.json','CASE_CONFIG_LOCATION_INVALID')
    c.require(config['state_root']==str(case/'state') and config['mode'] in
              ('before_attach','after_attach','interrupt_after_reservation'),'FIXTURE_MODE_OR_STATE_INVALID')
    c.require(Path(sys.executable).resolve()==ROOT/'.venv/Scripts/python.exe','VENV_REQUIRED')
    manifest_path=c.confined(config['manifest_path'],root)
    m=batch.load_manifest(manifest_path);plan=m['plan'];permit=plan['permit']
    c.require(m['phase'] in allowed_phases and plan['dates']==[c.DATE] and plan['limit']==1 and
              plan['plan_scope']=='FIXTURE_ENGINEERING_ONLY' and not plan['whole_history_authorized'] and
              m['plan_sha256']==c.digest(plan) and plan['permit_sha256']==c.digest(permit),
              'FIXTURE_MANIFEST_INVALID')
    c.require(Path(plan['owned_root']).resolve()==case/'owned','OWNED_ROOT_OUTSIDE_FIXTURE')
    verified=runtime.bind_source_context(config['registry_path'],root=root)
    c.require(verified['new_attempt_authorized'],'FIXTURE_EXCEPTION_REQUIRED')
    scope=verified['decisions'][2]['scope'];c.check_lineage(scope)
    c.require(permit['exception_attempt_id']==scope['attempt_id'] and plan['batch_id']==scope['batch_id'] and
              permit['lineage_sequence']==scope['lineage_sequence'],'FIXTURE_LINEAGE_MISMATCH')
    c.require(permit['controller_sha256']==c.sha(__file__),'FIXTURE_LAUNCHER_SOURCE_CHANGED')
    runtime.validate_fixture_authorization_pair(config['permit_record'],config['live_record'],
        plan=plan,prefix_file=config['prefix_path'],root=root)
    reference=prefix.verify_prefix_reference(Path(config['prefix_path']),
        source_pins=permit['historical_source_bindings'])['prefix_reference']
    c.require(reference['accepted_date_count']==443 and not reference['successor_lease_owns_prefix'] and
              not reference['successor_accounting_includes_prefix'] and
              not reference['successor_checkpoint_contains_prefix'],'PREFIX_OWNERSHIP_CHANGED')
    observation=c.read(root/'observation/receipt.json')
    runtime.verify_operational_state(Path(config['state_root'])/'admission_state_v100.json',
                                     observation,root=root)
    log(config,'CONTEXT_VERIFIED',registry_sequence=verified['event_count'],
        registry_head=verified['head_sha256'],attempt_id=scope['attempt_id'])
    return config,m,scope,observation


def configure(config,scope,observation):
    root=Path(config['fixture_root']);state=Path(config['state_root'])
    def governance(requested=None,**kwargs):
        requested=state if requested is None else Path(requested).resolve()
        c.require(requested==state,'FIXTURE_STORAGE_LOCATOR_CHANGED')
        obj=DispositionVolumeGovernance(requested,fixture_mode=True,free_provider=lambda:400*GIB)
        log(config,'NATIVE_GOVERNANCE_CONSTRUCTED')
        return obj
    batch.__file__=str(Path(__file__).resolve())
    batch.OUT=Path(config['case_root'])/'out'
    batch.DispositionVolumeGovernance=governance
    batch.release_qualification=runtime.qualification
    original_class=runtime.bind_lifecycle()
    def lifecycle(*args,**kwargs):
        kwargs['fixture_mode']=True
        obj=original_class(*args,**kwargs)
        lease=obj.g.snapshot()['leases'][obj.lease]
        log(config,'ORIGINAL_LIFECYCLE_CONSTRUCTED',lease=obj.lease,
            registered_workers=lease['workers'],controller_identity=lease['owner'],
            reconstruction_method='original code with qualified lookup; fixture guard retained')
        return obj
    batch.DateOwnedScratchRecoveryLifecycle=lifecycle
    return governance


def main(argv=None):
    parser=argparse.ArgumentParser(description='Fixture-only admission rehearsal; reconstruction cannot pass')
    parser.add_argument('operation',nargs='?',choices=('execute','controller'))
    parser.add_argument('--worker',action='store_true')
    parser.add_argument('--config',type=Path)
    parser.add_argument('--batch',type=Path)
    parser.add_argument('--state',type=Path)
    parser.add_argument('--lease')
    parser.add_argument('--date')
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args(argv)
    config=None
    try:
        if args.worker:
            c.require(args.operation is None and all((args.batch,args.state,args.lease,args.date)),
                      'WORKER_ARGUMENTS_REQUIRED')
            raw=list(sys.argv[1:] if argv is None else argv)
            for option in ('--batch','--state','--lease','--date'):
                c.require(sum(x==option or x.startswith(option+'=') for x in raw)==1,
                          'DUPLICATE_WORKER_ARGUMENT')
            c.require(args.date==c.DATE and c.UUID.fullmatch(args.lease),'WORKER_SCOPE_INVALID')
            config_path=args.batch.parent.parent.parent.parent/'config.json'
            # Manifest is case/out/batches/<id>/batch.json.
            config,m,scope,observation=context(config_path,allowed_phases=('RUNNING',))
            c.require(Path(config['manifest_path'])==args.batch.resolve() and
                      Path(config['state_root'])==args.state.resolve() and m['lease']==args.lease,
                      'WORKER_LOCATOR_CHANGED')
            configure(config,scope,observation)
            log(config,'WORKER_CLI_VALIDATED',lease=args.lease,date=args.date)
            if config['mode']=='before_attach':
                raise RuntimeError('FIXTURE_STOP_BEFORE_ATTACH')
            return batch.worker(args)
        c.require(args.config is not None,'FIXTURE_CONFIG_REQUIRED')
        phases=('PREFLIGHT_READY','RUNNING','FAILED_BLOCKED') if args.resume else ('PREFLIGHT_READY',)
        config,m,scope,observation=context(args.config,allowed_phases=phases)
        if args.operation=='execute':
            command=[sys.executable,'-B',str(Path(__file__).resolve()),'controller','--config',str(args.config)]
            if args.resume:command.append('--resume')
            child=subprocess.run(command,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=240)
            after=batch.load_manifest(Path(config['manifest_path']))
            result={'returncode':child.returncode,'phase':after['phase'],'completed_dates':sorted(after['completed'])}
            print(child.stdout,end='');print('FIXTURE_OUTER_RESULT '+json.dumps(result,sort_keys=True))
            return runtime.execution_exit_code(result)
        c.require(args.operation=='controller','CONTROLLER_OPERATION_REQUIRED')
        governance=configure(config,scope,observation)
        g=governance()
        def reserve(lease,date,*,retry=False):
            c.require(date==c.DATE and not retry,'RETRY_OR_DATE_FORBIDDEN')
            return runtime.reserve_new_lineage(g,lease,scope,observation=observation,root=config['fixture_root'])
        g.reserve_date=reserve
        worker=batch.fresh_worker
        if config['mode']=='interrupt_after_reservation':
            def worker(*unused):
                log(config,'INTERRUPTED_AFTER_RESERVATION');os._exit(73)
        log(config,'ORIGINAL_CONTROLLER_ENTERED')
        controller=batch.BatchController(g,m,Path(config['manifest_path']),worker_runner=worker)
        controller.execute(m['plan_sha256'],resume=args.resume)
        return 0
    except BaseException as error:
        if isinstance(error,SystemExit):raise
        if config:
            log(config,'STOPPED',error=str(error),type=type(error).__name__,
                reconstruction_executed=False)
        print(json.dumps({'decision':'FIXTURE_BLOCKED','error':type(error).__name__+':'+str(error)}))
        return 7 if args.worker and config and config['mode']=='before_attach' else (8 if args.worker else 1)


if __name__=='__main__':raise SystemExit(main())
