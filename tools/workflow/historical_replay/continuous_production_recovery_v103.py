"""Retirement-aware binding of the accepted v102 production lifecycle.

No new reconstruction or orchestration. New permits pin the guard amendment and
disposition reader; historical certificate and receipt identities are preserved.
"""
from pathlib import Path
import sys
import types
ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT),str(ROOT/'src')]
sys.dont_write_bytecode = True
from tools.workflow.historical_replay import continuous_production_recovery_v102 as accepted
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as original
from tools.workflow.historical_replay import production_configuration_qualification_v100 as q
from tools.workflow.historical_replay import sealed_failed_worker_reuse_v100 as sealed
from tools.workflow.historical_replay.production_immutable_reference_receipt_v100 import ImmutableReferenceQualifiedLifecycle
from tools.workflow.historical_replay.failed_lease_source_compatibility_v100 import (
    verify_amendment, infrastructure_checks, source_matches, CORE,
)
from signalforge.runtime.storage_governance_failed_lease_disposition_v100 import DispositionVolumeGovernance

require,sha,rebind = accepted.require,accepted.sha,accepted.rebind
ADDON = ROOT/'src/signalforge/runtime/storage_governance_failed_lease_disposition_v100.py'
COMPAT = ROOT/'tools/workflow/historical_replay/failed_lease_source_compatibility_v100.py'
_predecessor = infrastructure_checks(original.verify_predecessor, 2)
_qualification = infrastructure_checks(q._qualification, 1)
_qualification = rebind(_qualification,dict(_qualification.__globals__,resolve=accepted.accepted.resolve))
qualification = rebind(q.qualification,dict(q.__dict__,_qualification=_qualification))


class RetirementReceiptLifecycle(ImmutableReferenceQualifiedLifecycle):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        permit = self.g.snapshot()['leases'][self.lease]['permit']
        if not self.fixture and 'certificate_discovery_adapter_sha256' in permit:
            require(permit['certificate_discovery_adapter_sha256'] == sha(Path(accepted.accepted.__file__)),
                    'CERTIFICATE_DISCOVERY_ADAPTER_NOT_BOUND')


for name in ('reconstruct_once','accept_production_date','validate_receipt'):
    method = getattr(ImmutableReferenceQualifiedLifecycle,name)
    setattr(RetirementReceiptLifecycle,name,rebind(method,dict(method.__globals__,qualification=qualification)))


def receipt_lifecycle(g,lease,*args,**kwargs):
    permit = g.snapshot()['leases'][lease]['permit']
    if 'closed_lease_archive_sha256' in permit:
        require(permit['closed_lease_archive_sha256']==sha(accepted.ARCHIVE), 'CLOSED_ARCHIVE_ADAPTER_NOT_BOUND')
    if 'failed_lease_disposition_sha256' in permit:
        require(isinstance(g,DispositionVolumeGovernance) and permit['failed_lease_disposition_sha256']==sha(ADDON),
                'FAILED_DISPOSITION_ADAPTER_NOT_BOUND')
    if permit.get('immutable_receipt_adapter_sha256'):
        return RetirementReceiptLifecycle(g,lease,*args,**kwargs)
    return accepted.receipt_lifecycle(g,lease,*args,**kwargs)


batch = types.ModuleType('signalforge_retirement_batch_v103')
batch.__dict__.update(accepted.batch.__dict__)
batch.__dict__.update(__file__=__file__,ProductionVolumeGovernance=DispositionVolumeGovernance,
                      DateOwnedScratchRecoveryLifecycle=receipt_lifecycle,qualification=qualification,
                      verify_failed_source=rebind(infrastructure_checks(sealed.verify_failed_source,1),
                          dict(sealed.__dict__,source_matches=source_matches,qualification=qualification)))
for name,value in accepted.batch.__dict__.items():
    if isinstance(value,types.FunctionType) and value.__globals__ is accepted.batch.__dict__:
        setattr(batch,name,rebind(value,batch.__dict__))
methods = {name:rebind(value,batch.__dict__) for name,value in accepted.batch.BatchController.__dict__.items()
           if isinstance(value,types.FunctionType)}
methods['execute'] = rebind(accepted.execute,dict(accepted.__dict__,
    _execute=rebind(accepted._execute,batch.__dict__)))
batch.BatchController = type('BatchController',(accepted.batch.BatchController,),methods)


def verify_predecessor():
    accepted.verify_sources(); verify_amendment()
    require(sha(Path(accepted.__file__))=='bef9f43e8e6b0282fe1526ce251a4445092008609db022f12e9aee49a610741d',
            'ACCEPTED_ARCHIVE_RUNNER_CHANGED')
    reference,pins = _predecessor()
    pins.update(accepted.accepted.SOURCE_PINS)
    # Every new runtime binding records the actual amended/source hashes.
    for path in (CORE,ADDON,COMPAT,Path(__file__),accepted.ARCHIVE,Path(accepted.__file__),
                 Path(accepted.accepted.__file__),ROOT/'artifacts/current_run/547_failed_lease_disposition_v100/source_amendment.json',
                 ROOT/'artifacts/current_run/547_failed_lease_disposition_v100/storage_governance_before.py'):
        pins[path.relative_to(ROOT).as_posix()] = sha(path)
    pins[CORE.relative_to(ROOT).as_posix().replace('/','\\')] = sha(CORE)
    return reference,pins


def preflight(*args,**kwargs):
    manifest = rebind(accepted.accepted.original_preflight,batch.__dict__)(*args,**kwargs)
    plan = manifest['plan']
    plan['permit'].update(certificate_discovery_adapter_sha256=sha(Path(accepted.accepted.__file__)),
                         closed_lease_archive_sha256=sha(accepted.ARCHIVE),
                         failed_lease_disposition_sha256=sha(ADDON),
                         failed_lease_guard_amendment_sha256=sha(CORE))
    plan['permit_sha256'] = batch.digest(plan['permit']); manifest['plan_sha256'] = batch.digest(plan)
    return manifest


def worker(args):
    verify_predecessor()
    return rebind(accepted.accepted.original_worker,batch.__dict__)(args)


batch.verify_predecessor,batch.preflight,batch.worker = verify_predecessor,preflight,worker
continuation = types.ModuleType('signalforge_retirement_continuation_v103')
continuation.__dict__.update(accepted.continuation.__dict__)
continuation.__dict__.update(__file__=__file__,b=batch)
for name,value in accepted.continuation.__dict__.items():
    if isinstance(value,types.FunctionType) and value.__globals__ is accepted.continuation.__dict__:
        setattr(continuation,name,rebind(value,continuation.__dict__))


if __name__=='__main__':
    raise SystemExit(batch.main() if '--worker' in sys.argv[1:] else continuation.main())
