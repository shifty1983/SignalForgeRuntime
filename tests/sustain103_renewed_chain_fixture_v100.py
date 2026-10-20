"""Isolated subprocess probe: real adapter/parser/launcher and batch worker gates.

Only fixture governance and the engine-entry boundary are substituted. This is
not a production runner. It requires an explicitly supplied fixture config.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from tools.workflow.historical_replay import renew_sustained_active_lease_permit_v100 as r
from tools.workflow.historical_replay import continuous_production_recovery_v103 as v103
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as original
from signalforge.runtime.storage_governance_v100 import process_identity


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--fixture', required=True)
    setup, argv = parser.parse_known_args()
    config_path = Path(setup.fixture).resolve()
    config = json.loads(config_path.read_text(encoding='utf-8'))
    fixture_root = Path(config['root']).resolve()
    assert fixture_root.is_relative_to(ROOT / '.isolated')
    for name, value in config['r_paths'].items():
        path = Path(value).resolve()
        assert path.is_relative_to(fixture_root), 'Fixture path escapes isolated root'
        setattr(r, name, path)
    r.PARENT_PLAN_SHA = config['parent_plan_sha']
    r.EXPECTED_RECEIPT = config['accepted_receipt_sha']

    class FixtureGovernance:
        policy = SimpleNamespace(sha256='fixture-policy')
        def __init__(self, state_root=None):
            assert state_root is None or Path(state_root) == r.STATE_ROOT
        def snapshot(self):
            return r.read_json(r.STATE_FILE)['state']
        def _free(self): return 200 * 1024**3
        def _required(self, state): return 100 * 1024**3
        def attach_worker(self, lease):
            # No production engine or real worker registry is ever reached.
            raise AdmissionReached()

    class AdmissionReached(Exception):
        pass

    v103.batch.ProductionVolumeGovernance = FixtureGovernance
    v103.batch.state_governance = lambda: FixtureGovernance()
    v103.batch.OUT = r.BATCH_MANIFEST.parents[2]
    actual_worker = v103.rebind(original.worker, v103.batch.__dict__)

    def worker(args):
        try:
            actual_worker(args)
        except AdmissionReached:
            metric = {'batch': args.batch, 'lease': args.lease, 'date': args.date,
                      'state': args.state, 'original_worker_gate_reached': True,
                      'historical_reconstruction_executed': False, 'argv': sys.argv[1:]}
            (fixture_root / 'worker_boundary.json').write_text(json.dumps(metric), encoding='utf-8')
            print('BATCH_WORKER_RESULT ' + json.dumps(metric), flush=True)
            return 0
        raise AssertionError('Fixture crossed the engine-entry boundary')
    v103.batch.worker = worker

    def advance(parent, path, governance, **kwargs):
        assert kwargs == {'resume': True, 'authorize_sustained': True}
        state = governance.snapshot()
        state['leases'][r.LEASE_ID]['owner'] = process_identity()
        r.STATE_FILE.write_text(r.canonical({'state': state, 'sha256': r.digest(state)}), encoding='utf-8')
        metric = v103.batch.fresh_worker(governance, r.LEASE_ID, '2023-05-31', r.BATCH_MANIFEST)
        assert metric['batch'] == str(r.BATCH_MANIFEST.resolve())
    v103.continuation.advance = advance
    v103.continuation.terminal = lambda parent: {'is_ready': True, 'fixture_only': True}

    actual_popen = subprocess.Popen
    def fixture_popen(command, **kwargs):
        # Capture the real launch argv, then substitute only this isolated
        # infrastructure driver for the child entry file. All flags survive.
        assert command[2] == str(Path(r.__file__))
        assert command[command.index('--batch') + 1] == str(r.BATCH_MANIFEST.resolve())
        (fixture_root / 'launcher_argv.json').write_text(json.dumps(command), encoding='utf-8')
        child = command[:2] + [str(Path(__file__).resolve()), '--fixture', str(config_path)] + command[3:]
        return actual_popen(child, **kwargs)
    subprocess.Popen = fixture_popen
    return r.main(argv)


if __name__ == '__main__':
    raise SystemExit(main())
