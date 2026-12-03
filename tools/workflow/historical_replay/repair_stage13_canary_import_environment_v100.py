"""Repair only the isolated launcher bootstrap; retest one Stage13 twice."""
from __future__ import annotations
import argparse
import ast
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'artifacts/current_run/518_repair_canary_v102_stage13_import_environment_v100'
FAILED = ROOT / 'artifacts/current_run/517_stage02_to_stage13_recovery_canary_v102_after_stage07_repair'
REPAIR07 = ROOT / 'artifacts/current_run/516_repair_canary_v102_stage07_serialization_v100'
AUTH = ROOT / 'artifacts/current_run/514_audit_stage02_to_stage13_missing_historical_producer_binding_evidence_v100'
TERM = ROOT / 'artifacts/current_run/terminal_output'
LAUNCHER = ROOT / 'tools/workflow/historical_replay/execute_repaired_stage02_to_stage13_canary_v102.py'
CORE = ROOT / 'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py'
PRODUCER = ROOT / 'src/signalforge/runtime/historical_replay/single_date_pareto_retention_adapter_v100.py'
DEPENDENCY = ROOT / 'tools/workflow/historical_replay/current_owner_dynamic_shard_executor_v100.py'
BOOTSTRAP_REFERENCE = ROOT / 'tools/workflow/historical_replay/repair_corrected_d_plus_1_stage15_replay_tools_import_v101.py'
INPUT = FAILED / 'replay_1/2021-08-12/valuation_stage08_12.jsonl'
DATE = '2021-08-12'
PRODUCER_SHA = '5ccb10b087f47e22935609af8f3428b5d888ebee8b9b4160a910a5d540a6fba6'
CORE_SHA = 'd9227c5dfe8d9397837c6cbe76150d1ebcffe8b8f6ce8a4ea24e9b88cd108a66'
LAUNCHER_BEFORE_SHA = '98ea560259cb522165c8df19212f9037251a028751e9ba452fa7a2fd6507a428'
BOOTSTRAP = 'if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))\n'
BEFORE = {}
EDIT_ALLOWED = False


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def rel(path): return str(path.relative_to(ROOT)).replace('\\', '/')


def write(name, value):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def protect(path, expected=None):
    actual = sha(path)
    if expected is not None: assert actual == expected, (rel(path), actual, expected)
    BEFORE[rel(path)] = actual


def io_guard(name, args):
    if name in ('socket.connect', 'socket.getaddrinfo'): raise RuntimeError('network_prohibited')
    targets = []
    if name == 'open':
        path, mode, flags = args
        if isinstance(path, int): return
        if (mode and any(c in mode for c in 'wax+')) or (flags and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)): targets = [path]
    elif name in ('os.rename', 'os.replace'): targets = list(args[:2])
    elif name in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.utime', 'os.link', 'os.symlink'): targets = [args[0]]
    for value in targets:
        path = Path(value).absolute()
        if path == OUT or OUT in path.parents: continue
        if path in {TERM / n for n in ('compact_result.txt', 'errors.txt', 'run_console.txt')}: continue
        if EDIT_ALLOWED and path == LAUNCHER: continue
        raise RuntimeError('write_outside_repair_boundary:' + str(path))


def selection():
    return next(x for x in read(FAILED / 'canary_selection_and_bound_inputs_v102.json') if x['decision_date'] == DATE)


def probe(mode, replay):
    """Fresh interpreter, same script directory and SRC bootstrap as failed launch."""
    sys.addaudithook(io_guard)
    assert sha(PRODUCER) == PRODUCER_SHA
    assert sha(CORE) == CORE_SHA
    sys.path.insert(0, str(ROOT / 'src'))
    initial = list(sys.path)
    assert str(ROOT) not in initial, 'root_already_present_cannot_reproduce_original_environment'
    evidence = {'invocation': list(sys.argv), 'cwd': str(Path.cwd()), 'python_executable': sys.executable,
        'effective_sys_path_before_repair': initial, 'root_present_before': False,
        'stage13_semantic_execution_started': False, 'producer_sha256': sha(PRODUCER)}
    module_name = 'signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100'
    if mode == 'before':
        try: importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            assert exc.name == 'tools'
            evidence['observed_missing_module'] = exc.name
            evidence['observed_exception'] = str(exc)
            evidence['failure_traceback'] = traceback.format_exc()
        else: raise AssertionError('original_failure_not_reproduced')
        # Only the established process-local root insertion differs.
        sys.path.insert(0, str(ROOT))
    else:
        assert BOOTSTRAP in LAUNCHER.read_text()
        spec = importlib.util.spec_from_file_location('repaired_launcher_bootstrap_probe', LAUNCHER)
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)  # main() is never invoked.
    producer = importlib.import_module(module_name)
    assert Path(producer.__file__).resolve() == PRODUCER
    assert sha(PRODUCER) == PRODUCER_SHA
    evidence.update(effective_sys_path_after_repair=list(sys.path), root_present_after=str(ROOT) in sys.path,
        stage13_import_resolution_success=True, loaded_producer_path=str(Path(producer.__file__).resolve()),
        resolved_tools_package_paths=list(sys.modules['tools'].__path__), only_root_insertion_required=True)
    if mode == 'retest':
        assert replay in (1, 2)
        s = selection()
        assert sha(INPUT) == s['historical_manifest_record']['expected_stage12_sha256'] == s['metadata']['13_PARETO_RETENTION.COMPLETE.json']['stage12_input_sha256']
        location = OUT / f'stage13_retest_{replay}'
        assert not location.exists()
        location.mkdir()
        payload = location / 'pareto_dispositions.jsonl'
        evidence['stage13_semantic_execution_started'] = True
        result = producer.transform(decision_date=DATE, valuation_path=INPUT, output_path=payload)
        evidence.update(stage13_execution_success=True, output_sha256=sha(payload), producer_result=result)
        write(f'stage13_retest_{replay}/invocation_result_v100.json', evidence)
    print(json.dumps(evidence), flush=True)


def subprocess_probe(mode, replay=0):
    cmd = [sys.executable, '-B', str(Path(__file__).resolve()), '--probe', mode]
    if replay: cmd.extend(['--replay', str(replay)])
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)
    if proc.returncode: raise RuntimeError(f'bounded_probe_failed:{mode}:{proc.stderr}')
    return json.loads(proc.stdout)


def check_output(replay, s):
    path = OUT / f'stage13_retest_{replay}/pareto_dispositions.jsonl'
    expected = s['metadata']['13_PARETO_RETENTION.COMPLETE.json']
    actual = sha(path)
    assert actual == expected['pareto_output_sha256'], ('Stage13_EXACT_ORACLE', expected['pareto_output_sha256'], actual)
    invocation = read(OUT / f'stage13_retest_{replay}/invocation_result_v100.json')
    assert invocation['producer_result'] == expected['result'], 'historical_result_field_divergence'
    inputs = {}; cohorts = {}
    with INPUT.open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line); key = (row['candidate_key'], int(row['horizon_days']))
            assert key not in inputs
            assert row['provenance']['forecast_key'].split('|')[0] == DATE
            inputs[key] = row
            cohorts.setdefault((row['symbol'], key[1]), []).append(key)
    expected_order = [key for keys in cohorts.values() for key in sorted(keys)]
    observed_order = []; retained_keys = set(); retained_rows = 0
    with path.open('rb') as stream:
        for encoded in stream:
            row = json.loads(encoded)
            assert encoded == (json.dumps(row, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode('utf-8'), 'serialization_divergence'
            key = (row['candidate_key'], int(row['horizon_days']))
            source = inputs[key]; observed_order.append(key)
            assert row['decision_date'] == DATE and row['symbol'] == source['symbol'] and row['operator_id'] == source['operator_id']
            assert row['objectives'] == {name: float(source['metrics'][name]) for name in ('expected_pnl', 'p05_pnl', 'probability_profit')}
            if row['pareto_disposition'] == 'RETAINED': retained_keys.add(key[0]); retained_rows += 1
    assert set(observed_order) == set(inputs) and len(observed_order) == len(inputs)
    assert observed_order == expected_order, 'contractual_order_divergence'
    assert retained_rows == expected['result']['retained_count']
    assert len(retained_keys) == s['metadata']['14_CANDIDATE_SOURCE_BINDING.COMPLETE.json']['distinct_retained_candidate_keys']
    return {'output_sha256': actual, 'expected_output_sha256': expected['pareto_output_sha256'],
        'row_count': len(observed_order), 'expected_row_count': expected['result']['disposition_total'],
        'retained_row_count': retained_rows, 'distinct_retained_candidate_count': len(retained_keys),
        'row_count_parity': True, 'candidate_identity_parity': True, 'semantic_parity': True,
        'ordering_parity': True, 'serialization_parity': True, 'sha256_parity': True,
        'retained_identity_proof': 'Exact historical full-output SHA establishes the retained identity population; full candidate/horizon keys are also conserved against verified Stage12 input.',
        'ordered_key_sha256': hashlib.sha256(json.dumps(observed_order, separators=(',', ':')).encode()).hexdigest(),
        'retained_candidate_identity_sha256': hashlib.sha256(json.dumps(sorted(retained_keys), separators=(',', ':')).encode()).hexdigest()}


def execute():
    global EDIT_ALLOWED
    assert not OUT.exists(), 'preserve_existing_repair_attempt'
    OUT.mkdir(parents=True)
    for name in ('compact_result.txt', 'errors.txt', 'run_console.txt'): shutil.copyfile(TERM / name, OUT / ('predecessor_' + name))
    sys.addaudithook(io_guard)
    evidence = {}; checks = []; failure = None; repair_performed = False
    try:
        prior = read(FAILED / 'result_v102.json')
        assert prior['decision'] == 'BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102_BLOCKED'
        assert prior['recommended_next_gate'] == 'REPAIR_BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE13_IMPORT_ENVIRONMENT_V100'
        assert prior['earliest_divergence']['decision_date'] == DATE and prior['stage12_exact_parity_count'] == 2
        package = read(FAILED / 'package_manifest_v102.json'); digest = package.pop('package_sha256')
        assert digest == prior['package_sha256'] == '45154cc042e60743e0ee698eb403e6c68d73f04e19153b9dd037b08a9544763c'
        assert hashlib.sha256(json.dumps(package, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == digest
        assert read(REPAIR07 / 'result_v100.json')['decision'] == 'BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE07_SERIALIZATION_REPAIRED'
        assert read(AUTH / 'result_v100.json')['decision'] == 'STAGE02_TO_STAGE13_HISTORICAL_PRODUCER_BINDING_EVIDENCE_PROVEN'
        for name, expected in read(FAILED / 'protected_authority_hashes_v102.json')['before'].items():
            assert sha(ROOT / name) == expected
            if ROOT / name != LAUNCHER: protect(ROOT / name, expected)
        for directory in (FAILED, REPAIR07):
            for path in directory.rglob('*'):
                if path.is_file(): protect(path)
        for path in (PRODUCER, DEPENDENCY, CORE, INPUT, BOOTSTRAP_REFERENCE, Path(__file__).resolve()): protect(path)
        assert sha(PRODUCER) == PRODUCER_SHA and sha(CORE) == CORE_SHA and sha(LAUNCHER) == LAUNCHER_BEFORE_SHA
        s = selection()
        assert s['binding']['stage13_source_sha256'] == PRODUCER_SHA
        assert sha(INPUT) == s['binding']['stage12_sha256']
        source = LAUNCHER.read_bytes()
        (OUT / 'original_execution_launcher_v102.py.txt').write_bytes(source)
        assert 'if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))' in BOOTSTRAP_REFERENCE.read_text()
        print('Verifying only the failed Stage13 import in a fresh interpreter.', flush=True)
        evidence = subprocess_probe('before')
        assert evidence['observed_missing_module'] == 'tools' and evidence['stage13_import_resolution_success']
        write('environment_root_cause_proof_v100.json', evidence)
        assert not evidence['stage13_semantic_execution_started']
        original = source.decode('utf-8')
        anchor = 'ROOT = Path(__file__).resolve().parents[3]\n'
        assert original.count(anchor) == 1 and BOOTSTRAP not in original
        repaired = original.replace(anchor, anchor + BOOTSTRAP, 1)
        assert repaired.replace(BOOTSTRAP, '', 1) == original
        compile(repaired, str(LAUNCHER), 'exec')
        EDIT_ALLOWED = True
        LAUNCHER.write_bytes(repaired.encode('utf-8'))
        EDIT_ALLOWED = False; repair_performed = True
        print('Import root cause proven; one bootstrap line added to the isolated launcher.', flush=True)
        for replay in (1, 2):
            subprocess_probe('retest', replay)
            check = check_output(replay, s); checks.append(check)
            write('stage13_oracle_comparisons_v100.json', checks)
            print(json.dumps({'stage': 'Stage13', 'decision_date': DATE, 'replay': replay, 'status': 'EXACT_PARITY', 'sha256': check['output_sha256']}), flush=True)
        assert checks[0] == checks[1]
        files1 = {p.name: sha(p) for p in (OUT/'stage13_retest_1').glob('*.jsonl')}
        files2 = {p.name: sha(p) for p in (OUT/'stage13_retest_2').glob('*.jsonl')}
        assert files1 == files2
        write('deterministic_replay_checks_v100.json', {'payloads_replay1': files1, 'payloads_replay2': files2, 'identical': True, 'only_metadata_paths_differ_by_separate_output_location': True})
    except Exception as exc:
        EDIT_ALLOWED = False
        failure = {'error_type': type(exc).__name__, 'detail': str(exc)}
        (OUT/'failure_traceback_v100.txt').write_text(traceback.format_exc(), encoding='utf-8')
    after = {path: sha(ROOT/path) for path in BEFORE}
    unchanged = after == BEFORE
    if not unchanged and failure is None: failure = {'error_type': 'PROTECTED_AUTHORITY_CHANGED'}
    accepted = failure is None and len(checks) == 2 and unchanged
    write('protected_authority_hashes_v100.json', {'before': BEFORE, 'after': after, 'all_equal': unchanged,
        'authorized_runner_change': {'path': rel(LAUNCHER), 'before_sha256': LAUNCHER_BEFORE_SHA, 'after_sha256': sha(LAUNCHER), 'historical_authority': False, 'before_source_snapshot': rel(OUT/'original_execution_launcher_v102.py.txt')}})
    result = {'gate': 'REPAIR_BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE13_IMPORT_ENVIRONMENT_V100',
        'is_ready': accepted, 'decision': 'BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE13_IMPORT_ENVIRONMENT_REPAIRED' if accepted else 'BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE13_IMPORT_ENVIRONMENT_REPAIR_BLOCKED',
        'blocker_count': 0 if accepted else 1, 'failed_canary_date': DATE, 'producer_configuration_group': 'VENDOR_SPOT_ONLY',
        'failure_classification': 'ENVIRONMENT_MODULE_SEARCH_PATH_CONFIGURATION', 'failure_stage': 'Stage13_MODULE_IMPORT_BEFORE_TRANSFORM',
        'failure_before_semantic_execution': True, 'accepted_stage13_producer': rel(PRODUCER),
        'accepted_stage13_producer_sha256': PRODUCER_SHA, 'observed_stage13_producer_sha256': sha(PRODUCER),
        'producer_sha_match': sha(PRODUCER) == PRODUCER_SHA, 'missing_module': 'tools.workflow.historical_replay.current_owner_dynamic_shard_executor_v100 (missing top-level tools)',
        'repository_root': str(ROOT), 'repository_root_present_before_repair': evidence.get('root_present_before'),
        'repository_root_present_after_repair': evidence.get('root_present_after', False),
        'effective_sys_path_at_failure': evidence.get('effective_sys_path_before_repair'),
        'effective_sys_path_evidence_method': 'Fresh direct-script reproduction in the same tools/workflow/historical_replay directory with the failed runner SRC insertion; original traceback did not record sys.path.',
        'expected_module_search_path': evidence.get('effective_sys_path_after_repair'),
        'invocation_method': '.venv\\Scripts\\python.exe -B tools/workflow/historical_replay/execute_repaired_stage02_to_stage13_canary_v102.py --execute',
        'authoritative_repository_root_import_succeeded': evidence.get('stage13_import_resolution_success', False),
        'root_cause_proven': bool(evidence.get('only_root_insertion_required')),
        'repair_required': True, 'repair_performed': repair_performed,
        'repair_scope': 'One process-local repository-root sys.path insertion at the isolated launcher boundary; same convention as the established repository import repair. No producer, dependency, global environment, input, oracle, or Stage07 writer change.',
        'stage13_import_resolution_success': all(read(OUT/f'stage13_retest_{i}/invocation_result_v100.json')['stage13_import_resolution_success'] for i in (1,2)) if len(checks)==2 else False,
        'stage13_execution_success': len(checks)==2, 'stage13_retest_execution_count': len(checks),
        'producer_binding_match': sha(PRODUCER)==PRODUCER_SHA, 'configuration_binding_match': accepted,
        'row_count_parity': accepted, 'candidate_identity_parity': accepted, 'semantic_parity': accepted,
        'ordering_parity': accepted, 'serialization_parity': accepted, 'sha256_parity': accepted,
        'deterministic_stage13_replay': accepted, 'recovered_stage13_row_count': checks[0]['row_count'] if checks else None,
        'retained_row_count': checks[0]['retained_row_count'] if checks else None,
        'distinct_retained_candidate_count': checks[0]['distinct_retained_candidate_count'] if checks else None,
        'expected_stage13_sha256': selection()['binding']['stage13_sha256'],
        'retest_sha256': [x['output_sha256'] for x in checks], 'protected_authority_count': len(BEFORE),
        'protected_authority_hashes_unchanged': unchanged, 'historical_checkpoints_modified': not unchanged,
        'canonical_files_changed': False, 'historical_candidate_files_changed': False, 'performance_recomputed': False,
        'stage14_executed': False, 'historical_expectancy_executed': False, 'selection_or_ranking_executed': False,
        'bulk_recovery_executed': False, 'full_canary_rerun_executed': False, 'other_canary_dates_executed': False,
        'stage02_to_stage12_reexecuted': False, 'stage07_serialization_repair_preserved': sha(CORE)==CORE_SHA,
        'stage13_producer_modified': False, 'dependency_copied_or_modified': False, 'global_python_environment_modified': False,
        'launcher_sha256_before': LAUNCHER_BEFORE_SHA, 'launcher_sha256_after': sha(LAUNCHER),
        'gate_status': 'CLOSED_DOCUMENTED_ACCEPTED' if accepted else 'BLOCKED_DOCUMENTED_NOT_ACCEPTED',
        'earliest_new_divergence': failure,
        'recommended_next_gate': 'EXECUTE_BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102' if accepted else 'DIAGNOSE_BOUNDED_STAGE13_IMPORT_OR_ORACLE_DIVERGENCE_V100',
        'recommended_next_gate_executed': False, 'static_compile_passed': True,
        'workflow_reconciliation': 'User-authorized narrow repair follows blocked517 and preserves accepted514 and516 contracts. Older workflow/current501 pointers and lock remain unchanged; blocked517 source bytes are retained in an immutable snapshot.'}
    package = {'repair_runner': {'path': rel(Path(__file__).resolve()), 'sha256': sha(Path(__file__).resolve())},
        'launcher_before': {'path': rel(OUT/'original_execution_launcher_v102.py.txt'), 'sha256': sha(OUT/'original_execution_launcher_v102.py.txt')},
        'launcher_after': {'path': rel(LAUNCHER), 'sha256': sha(LAUNCHER)}, 'core_runner_sha256': sha(CORE),
        'producer_sha256': sha(PRODUCER), 'dependency_sha256': sha(DEPENDENCY),
        'files': {rel(p): sha(p) for p in OUT.rglob('*') if p.is_file()}}
    result['package_sha256'] = hashlib.sha256(json.dumps(package, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    write('package_manifest_v100.json', dict(package, package_sha256=result['package_sha256']))
    result['result_artifact'] = rel(OUT/'result_v100.json')
    write('result_v100.json', result)
    (TERM/'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v)}' for k,v in result.items())+'\n', encoding='utf-8')
    (TERM/'errors.txt').write_text(json.dumps(failure, indent=2)+'\n' if failure else '', encoding='utf-8')
    (TERM/'run_console.txt').write_text(json.dumps(result, sort_keys=True, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(result), flush=True)
    return 0 if accepted else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--execute', action='store_true'); parser.add_argument('--static-check', action='store_true')
    parser.add_argument('--probe', choices=('before', 'retest')); parser.add_argument('--replay', type=int, default=0)
    args = parser.parse_args()
    if args.static_check:
        compile(Path(__file__).read_text(), str(Path(__file__)), 'exec')
        compile(LAUNCHER.read_text(), str(LAUNCHER), 'exec')
        assert 'newline=None' in CORE.read_text()
        print('static_compile_passed; no stage execution'); return 0
    if args.probe: probe(args.probe, args.replay); return 0
    if not args.execute: parser.error('Explicit --execute required')
    return execute()


if __name__ == '__main__': raise SystemExit(main())
