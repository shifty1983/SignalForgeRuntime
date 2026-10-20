"""Archive-aware binding of the accepted finite continuous recovery runner.

Calculation, qualification, publication, receipts and cleanup bodies remain
unchanged. Archival follows successful CLOSED batch acceptance, not date work.
"""
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT/'src')]
sys.dont_write_bytecode = True
from tools.workflow.historical_replay import continuous_production_recovery_v101 as accepted
from signalforge.runtime.storage_governance_closed_lease_archive_v100 import ArchiveVolumeGovernance

ARCHIVE = ROOT/'src/signalforge/runtime/storage_governance_closed_lease_archive_v100.py'
ACCEPTED_SHA = '4e56767eb54cc73001aded500ca49ed57d406b28f1eb1ce1a7c7561f266b5c67'
require, sha, rebind = accepted.require, accepted.sha, accepted.rebind


def verify_sources():
    accepted.verify_sources()
    require(sha(Path(accepted.__file__)) == ACCEPTED_SHA, 'ACCEPTED_DISCOVERY_SOURCE_CHANGED')


def receipt_lifecycle(g, lease, *args, **kwargs):
    permit = g.snapshot()['leases'][lease]['permit']
    if 'closed_lease_archive_sha256' in permit:
        require(isinstance(g, ArchiveVolumeGovernance) and
                permit['closed_lease_archive_sha256'] == sha(ARCHIVE), 'CLOSED_ARCHIVE_ADAPTER_NOT_BOUND')
    # Match the existing verified_accepted_dates reader dispatch. Early
    # accepted single-pass canaries predate the configuration/receipt adapters.
    # Their original validators, not a later permit schema, remain authority.
    if permit.get('immutable_receipt_adapter_sha256'):
        return accepted.receipt_lifecycle(g, lease, *args, **kwargs)
    lifecycle = (accepted.batch.QualifiedRecoveryLifecycle if permit.get('qualification_resolver_sha256')
                 else accepted.batch.ProductionRecoveryLifecycle)
    return lifecycle(g, lease, *args, **kwargs)


batch = types.ModuleType('signalforge_archive_batch_v102')
batch.__dict__.update(accepted.batch.__dict__)
batch.__dict__.update(__file__=__file__, ProductionVolumeGovernance=ArchiveVolumeGovernance,
                      DateOwnedScratchRecoveryLifecycle=receipt_lifecycle)
for name, value in accepted.batch.__dict__.items():
    if isinstance(value, types.FunctionType) and value.__globals__ is accepted.batch.__dict__:
        setattr(batch, name, rebind(value, batch.__dict__))

_methods = {name: rebind(value, batch.__dict__)
            for name, value in accepted.batch.BatchController.__dict__.items()
            if isinstance(value, types.FunctionType)}
_execute = _methods['execute']


def execute(self, *args, **kwargs):
    result = _execute(self, *args, **kwargs)
    # COMPLETE resume still performs the original receipt validation, without
    # reconstructing a date. Archival itself is independently idempotent.
    require(self.m['phase'] == 'COMPLETE', 'ARCHIVE_REQUIRES_ACCEPTED_BATCH')
    self.g.archive_closed(self.m['lease'], verify_complete=self.verify_complete)
    return result


_methods['execute'] = execute
batch.BatchController = type('BatchController', (accepted.batch.BatchController,), _methods)


def verify_predecessor():
    verify_sources()
    reference, pins = accepted.verify_predecessor()
    pins[Path(__file__).relative_to(ROOT).as_posix()] = sha(Path(__file__))
    pins[ARCHIVE.relative_to(ROOT).as_posix()] = sha(ARCHIVE)
    return reference, pins


def preflight(*args, **kwargs):
    # Same accepted controller code; only the explicit adapter bindings differ.
    manifest = rebind(accepted.original_preflight, batch.__dict__)(*args, **kwargs)
    plan = manifest['plan']
    plan['permit'].update(certificate_discovery_adapter_sha256=ACCEPTED_SHA,
                          closed_lease_archive_sha256=sha(ARCHIVE))
    plan['permit_sha256'] = batch.digest(plan['permit'])
    manifest['plan_sha256'] = batch.digest(plan)
    return manifest


def worker(args):
    verify_sources()
    return rebind(accepted.original_worker, batch.__dict__)(args)


batch.verify_predecessor, batch.preflight, batch.worker = verify_predecessor, preflight, worker
continuation = types.ModuleType('signalforge_archive_continuation_v102')
continuation.__dict__.update(accepted.continuation.__dict__)
continuation.__dict__.update(__file__=__file__, b=batch)
for name, value in accepted.continuation.__dict__.items():
    if isinstance(value, types.FunctionType) and value.__globals__ is accepted.continuation.__dict__:
        setattr(continuation, name, rebind(value, continuation.__dict__))


if __name__ == '__main__':
    raise SystemExit(batch.main() if '--worker' in sys.argv[1:] else continuation.main())
