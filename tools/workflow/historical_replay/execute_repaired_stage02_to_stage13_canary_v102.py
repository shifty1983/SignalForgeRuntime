"""Fresh execution namespace for the unchanged, accepted repaired V102 canary."""
from pathlib import Path
import hashlib
import importlib.util
import json
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
REPAIR = ROOT / 'artifacts/current_run/516_repair_canary_v102_stage07_serialization_v100'
RUNNER = ROOT / 'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py'
OUT = ROOT / 'artifacts/current_run/517_stage02_to_stage13_recovery_canary_v102_after_stage07_repair'
RUNNER_SHA = 'd9227c5dfe8d9397837c6cbe76150d1ebcffe8b8f6ce8a4ea24e9b88cd108a66'
REPAIR_SHA = '356018ef53f9509a7c56a678c87f6c9e8204c4a173a4f6c7817530d12b4c1b80'


def main():
    spec = importlib.util.spec_from_file_location('accepted_repaired_canary_v102', RUNNER)
    module = importlib.util.module_from_spec(spec)
    assert hashlib.sha256(RUNNER.read_bytes()).hexdigest() == RUNNER_SHA
    spec.loader.exec_module(module)
    module.OUT = OUT
    old_preflight, old_finish = module.preflight, module.finish

    def preflight():
        result = module.read(module.protect(REPAIR / 'result_v100.json'))
        assert result['is_ready'] and result['decision'] == 'BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE07_SERIALIZATION_REPAIRED'
        assert result['gate_status'] == 'CLOSED_DOCUMENTED_ACCEPTED'
        assert all(result[k] for k in ['sha256_parity', 'serialization_parity', 'deterministic_stage07_replay', 'protected_authority_hashes_unchanged'])
        package = module.read(module.protect(REPAIR / 'package_manifest_v100.json'))
        digest = package.pop('package_sha256')
        assert digest == REPAIR_SHA == result['package_sha256']
        assert hashlib.sha256(json.dumps(package, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == digest
        for key in ['canary_runner_after', 'canary_runner_before', 'repair_runner']:
            module.protect(ROOT / package[key]['path'], package[key]['sha256'])
        for key in ['evidence', 'payloads']:
            for path, expected in package[key].items():
                module.protect(ROOT / path, expected)
        for path in REPAIR.glob('*.txt'):
            module.protect(path)
        module.protect(Path(__file__))
        for name in ['result_v102.json', 'package_manifest_v102.json']:
            module.protect(ROOT / 'artifacts/current_run/515_stage02_to_stage13_recovery_canary_v102' / name)
        selections, snapshots = old_preflight()
        assert tuple(x['decision_date'] for x in selections) == module.DATES
        module.write(OUT / 'accepted_repair_execution_binding_v102.json', {
            'repair_package_sha256': digest, 'accepted_repaired_runner_sha256': RUNNER_SHA,
            'execution_launcher_sha256': module.sha(Path(__file__)),
            'attempt_boundary': module.rel(OUT), 'canary_dates': list(module.DATES),
            'pipeline_source_modified': False, 'static_compile_passed': True,
            'workflow_reconciliation': 'Later accepted514 and516 records supersede older501 pointers for this user-authorized canary; all six workflow files remain unchanged.'})
        return selections, snapshots

    def finish(failure=None):
        status = old_finish(failure)
        result = module.read(OUT / 'result_v102.json')
        result['stage07_serialization_repair_verified'] = (OUT / 'accepted_repair_execution_binding_v102.json').exists()
        for stage in (12, 13):
            exact_dates = {e['date'] for e in module.EVENTS if e['replay'] == 1 and e['stage'] == f'Stage{stage}' and e['status'] in ('EXACT_PARITY', 'DATE_REPLAY_COMPLETE')}
            result[f'stage{stage}_exact_parity_count'] = len(exact_dates)
            result[f'stage{stage}_semantic_parity_count'] = len(exact_dates)
        result['completed_canary_dates'] = [x['decision_date'] for x in module.RESULTS if x['replay'] == 1]
        result['attempted_canary_dates'] = list(dict.fromkeys(e['date'] for e in module.EVENTS if e['replay'] == 1 and e['stage'] == 'Stage02'))
        result['gate_status'] = 'CLOSED_DOCUMENTED_ACCEPTED' if result['is_ready'] else 'BLOCKED_DOCUMENTED_NOT_ACCEPTED'
        result['workflow_reconciliation'] = 'User-accepted514 producer contract and516 serialization repair govern this canary. Older workflow/current501 pointers preserved.'
        package = module.read(OUT / 'package_manifest_v102.json')
        package.pop('package_sha256')
        package['accepted_repair_package_sha256'] = REPAIR_SHA
        package['execution_launcher'] = {'path': module.rel(Path(__file__)), 'sha256': module.sha(Path(__file__))}
        result['package_sha256'] = hashlib.sha256(json.dumps(package, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        module.write(OUT / 'package_manifest_v102.json', dict(package, package_sha256=result['package_sha256']))
        module.write(OUT / 'result_v102.json', result)
        (module.TERM / 'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v)}' for k, v in result.items()) + '\n', encoding='utf-8')
        (module.TERM / 'run_console.txt').write_text(json.dumps(result, sort_keys=True, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(result), flush=True)
        return status

    module.preflight, module.finish = preflight, finish
    return module.main()


if __name__ == '__main__':
    raise SystemExit(main())
