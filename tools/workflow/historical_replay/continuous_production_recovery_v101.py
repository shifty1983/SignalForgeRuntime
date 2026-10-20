"""Certificate-discovery compatibility for the unchanged v100 recovery runner.

Accepted v100 source files and receipts remain intact. New permits explicitly
pin this adapter; legacy receipts use their original lifecycle.
"""
from pathlib import Path
import sys
import types

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
sys.dont_write_bytecode = True
from tools.workflow.historical_replay import continuous_production_recovery_v100 as accepted_runner
from tools.workflow.historical_replay import production_configuration_qualification_v100 as accepted_qualification
from tools.workflow.historical_replay.production_immutable_reference_receipt_v100 import ImmutableReferenceQualifiedLifecycle

accepted_batch = accepted_runner.b
require, sha = accepted_batch.require, accepted_batch.sha
SOURCE_PINS = {
    'tools/workflow/historical_replay/continuous_production_recovery_v100.py': '6ad5ff83d25a0419e7f499cd8b1706119962e20bede724f8a50bb6eb16ce084a',
    'tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py': '291179ad2f9145cab900991e7dd891bdbbddb7877f5d6aea647126c018d0ca86',
    'tools/workflow/historical_replay/production_configuration_qualification_v100.py': 'a5f5a77c19eb3670afc49cf8f889bb78ff77f31eb7cfaeacb21e295d3d4486c4',
    'tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py': '0d457a3d81485a95095000ee9fd567a2fe1aeed7542da6de480321d8b7dc1647',
}


def resolve(row, selections, checks):
    # Requested-date authority is mandatory; malformed requested rows never
    # become eligible through certificate filtering.
    q = accepted_qualification
    expected, identity = q.frozen_payloads(row), q.certificate_identity(row)
    for records in (selections, checks):
        dates = [r['decision_date'] for r in records if isinstance(r, dict)
                 and isinstance(r.get('decision_date'), str)]
        require(len(dates) == len(set(dates)), 'AMBIGUOUS_QUALIFICATION_BINDING')
    matches = []
    for certificate in selections:
        if not isinstance(certificate, dict) or not isinstance(certificate.get('decision_date'), str):
            continue
        try:
            candidate_identity = q.certificate_identity(certificate)
        except (KeyError, TypeError):
            # An incomplete certificate confers no authority. It cannot be
            # selected, and cannot veto a separate complete matching proof.
            continue
        if candidate_identity == identity:
            matches.append(certificate)
    require(matches, 'UNCOVERED_PRODUCER_CONFIGURATION_REQUIRES_TWO_PASS')
    for certificate in matches:
        proof = next((p for p in checks if isinstance(p, dict)
                      and p.get('decision_date') == certificate['decision_date']), None)
        try:
            proven = (proof is not None and proof['deterministic'] is True and
                      proof['payload_file_sha256_replay1'] == proof['payload_file_sha256_replay2'] ==
                      q.frozen_payloads(certificate))
        except (KeyError, TypeError):
            proven = False
        require(proven, 'CONFIGURATION_CERTIFICATE_UNPROVEN')
    return expected


def rebind(function, namespace):
    result = types.FunctionType(function.__code__, namespace, function.__name__,
                                function.__defaults__, function.__closure__)
    # Preserve optional keyword-only controls, including injection semantics.
    result.__kwdefaults__ = function.__kwdefaults__
    return result


qualification_globals = dict(accepted_qualification.__dict__, resolve=resolve)
qualified_lookup = rebind(accepted_qualification._qualification, qualification_globals)
qualification_globals['_qualification'] = qualified_lookup
qualification = rebind(accepted_qualification.qualification, qualification_globals)


class DiscoveryQualifiedLifecycle(ImmutableReferenceQualifiedLifecycle):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.fixture:
            permit = self.g.snapshot()['leases'][self.lease]['permit']
            require(permit.get('certificate_discovery_adapter_sha256') == sha(Path(__file__)),
                    'CERTIFICATE_DISCOVERY_ADAPTER_NOT_BOUND')


for name in ('reconstruct_once', 'accept_production_date', 'validate_receipt'):
    original = getattr(ImmutableReferenceQualifiedLifecycle, name)
    setattr(DiscoveryQualifiedLifecycle, name,
            rebind(original, dict(original.__globals__, qualification=qualification)))


def receipt_lifecycle(g, lease, *args, **kwargs):
    # Old permits keep their original resolver, validator and source identity.
    permit = g.snapshot()['leases'][lease]['permit']
    lifecycle = (DiscoveryQualifiedLifecycle if 'certificate_discovery_adapter_sha256' in permit
                 else ImmutableReferenceQualifiedLifecycle)
    return lifecycle(g, lease, *args, **kwargs)


batch = types.ModuleType('signalforge_compatible_production_batch_v101')
batch.__dict__.update(accepted_batch.__dict__)
batch.__dict__.update(__file__=__file__, qualification=qualification,
                      DateOwnedScratchRecoveryLifecycle=receipt_lifecycle)
for name, value in accepted_batch.__dict__.items():
    if isinstance(value, types.FunctionType) and value.__globals__ is accepted_batch.__dict__:
        setattr(batch, name, rebind(value, batch.__dict__))
batch.BatchController = type('BatchController', (accepted_batch.BatchController,), {
    name: rebind(value, batch.__dict__) for name, value in accepted_batch.BatchController.__dict__.items()
    if isinstance(value, types.FunctionType)})
original_preflight, original_predecessor, original_worker = batch.preflight, batch.verify_predecessor, batch.worker


def verify_sources():
    for name, digest in SOURCE_PINS.items():
        require(sha(ROOT / name) == digest, 'ACCEPTED_COMPATIBILITY_SOURCE_CHANGED:' + name)


def verify_predecessor():
    verify_sources()
    reference, pins = original_predecessor()
    pins.update(SOURCE_PINS)
    pins[Path(__file__).relative_to(ROOT).as_posix()] = sha(Path(__file__))
    return reference, pins


def batch_preflight(*args, **kwargs):
    manifest = original_preflight(*args, **kwargs)
    plan = manifest['plan']
    plan['permit']['certificate_discovery_adapter_sha256'] = sha(Path(__file__))
    plan['permit_sha256'] = batch.digest(plan['permit'])
    manifest['plan_sha256'] = batch.digest(plan)
    return manifest


def worker(args):
    verify_sources()
    return original_worker(args)


batch.verify_predecessor, batch.preflight, batch.worker = verify_predecessor, batch_preflight, worker
continuation = types.ModuleType('signalforge_compatible_continuation_v101')
continuation.__dict__.update(accepted_runner.__dict__)
continuation.__dict__.update(__file__=__file__, b=batch)
for name, value in accepted_runner.__dict__.items():
    if isinstance(value, types.FunctionType) and value.__globals__ is accepted_runner.__dict__:
        setattr(continuation, name, rebind(value, continuation.__dict__))


if __name__ == '__main__':
    # The existing controller launches this same bound entry point for its
    # fresh per-date workers. Ordinary CLI remains the accepted continuation.
    raise SystemExit(batch.main() if '--worker' in sys.argv[1:] else continuation.main())
