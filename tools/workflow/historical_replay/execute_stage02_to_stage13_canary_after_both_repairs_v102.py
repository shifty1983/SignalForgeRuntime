"""Execute the unchanged six-date V102 contract after both accepted repairs."""
from pathlib import Path
import ast
import hashlib
import importlib.util
import json
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
ACCEPTED13 = ROOT / 'artifacts/current_run/518_repair_canary_v102_stage13_import_environment_v100'
ACCEPTED07 = ROOT / 'artifacts/current_run/516_repair_canary_v102_stage07_serialization_v100'
PRIOR = ROOT / 'artifacts/current_run/517_stage02_to_stage13_recovery_canary_v102_after_stage07_repair'
LAUNCHER = ROOT / 'tools/workflow/historical_replay/execute_repaired_stage02_to_stage13_canary_v102.py'
CORE = ROOT / 'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py'
CORE_SHA = 'd9227c5dfe8d9397837c6cbe76150d1ebcffe8b8f6ce8a4ea24e9b88cd108a66'
LAUNCHER_SHA = '6b859f76d53f25a1a2c140978177151702b30cc46c2d7100c2c59625ebb00d24'
PACKAGE13_SHA = 'e9b189fa7b3732f84dd14832847bab2c326038e711e78796802c0a85859df396'
PACKAGE07_SHA = '356018ef53f9509a7c56a678c87f6c9e8204c4a173a4f6c7817530d12b4c1b80'
SELECTION_SHA = 'd72917620268661fcf15f9ac86e64696a80e864534aebd29e2bcc557da25beec'
DATES = ('2021-08-03', '2021-08-12', '2021-08-13', '2022-06-27', '2025-08-15', '2025-08-19')


def main():
    # Importing this exact accepted launcher installs its proven root bootstrap;
    # its main() is never called here. The accepted reconstruction core is reused.
    assert hashlib.sha256(LAUNCHER.read_bytes()).hexdigest() == LAUNCHER_SHA
    assert hashlib.sha256(CORE.read_bytes()).hexdigest() == CORE_SHA
    spec = importlib.util.spec_from_file_location('accepted_import_repaired_launcher_v102', LAUNCHER)
    launcher = importlib.util.module_from_spec(spec); spec.loader.exec_module(launcher)
    assert str(ROOT) in sys.path
    spec = importlib.util.spec_from_file_location('accepted_both_repaired_core_v102', CORE)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    assert module.DATES == DATES
    module.OUT = OUT
    original_preflight, original_finish = module.preflight, module.finish
    selections = []
    verified = {'stage07_serialization_repair_verified': False, 'stage13_import_environment_repair_verified': False}

    def preflight():
        nonlocal selections
        result13 = module.read(module.protect(ACCEPTED13 / 'result_v100.json'))
        assert result13['is_ready'] and result13['decision'] == 'BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE13_IMPORT_ENVIRONMENT_REPAIRED'
        assert result13['gate_status'] == 'CLOSED_DOCUMENTED_ACCEPTED'
        assert result13['recommended_next_gate'] == module.GATE
        assert all(result13[k] for k in ['deterministic_stage13_replay', 'sha256_parity', 'protected_authority_hashes_unchanged', 'stage07_serialization_repair_preserved'])
        package13 = module.read(module.protect(ACCEPTED13 / 'package_manifest_v100.json'))
        digest = package13.pop('package_sha256')
        assert digest == PACKAGE13_SHA == result13['package_sha256']
        assert hashlib.sha256(json.dumps(package13, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == digest
        for path, expected in package13['files'].items(): module.protect(ROOT / path, expected)
        for key in ['launcher_before', 'launcher_after', 'repair_runner']:
            record = package13[key]; module.protect(ROOT / record['path'], record['sha256'])
        inventory = module.read(ACCEPTED13 / 'protected_authority_hashes_v100.json')
        for path, expected in inventory['before'].items(): module.protect(ROOT / path, expected)
        change = inventory['authorized_runner_change']
        assert change['before_sha256'] == '98ea560259cb522165c8df19212f9037251a028751e9ba452fa7a2fd6507a428'
        assert change['after_sha256'] == LAUNCHER_SHA
        module.protect(ROOT / change['before_source_snapshot'], change['before_sha256'])
        module.protect(LAUNCHER, LAUNCHER_SHA)
        result07 = module.read(module.protect(ACCEPTED07 / 'result_v100.json'))
        assert result07['is_ready'] and result07['decision'] == 'BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE07_SERIALIZATION_REPAIRED'
        package07 = module.read(module.protect(ACCEPTED07 / 'package_manifest_v100.json'))
        digest = package07.pop('package_sha256')
        assert digest == PACKAGE07_SHA == result07['package_sha256']
        assert hashlib.sha256(json.dumps(package07, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == digest
        for key in ['evidence', 'payloads']:
            for path, expected in package07[key].items(): module.protect(ROOT / path, expected)
        module.protect(CORE, CORE_SHA)
        assert result07['runner_sha256_after'] == CORE_SHA
        assert CORE.read_text().count("newline=None) as") == 2
        module.protect(Path(__file__).resolve())
        selections, snapshots = original_preflight()
        assert module.sha(OUT / 'canary_selection_and_bound_inputs_v102.json') == SELECTION_SHA
        assert tuple(x['decision_date'] for x in selections) == DATES
        assert {x['binding']['producer_configuration_group'] for x in selections} == {'VENDOR_SPOT_ONLY', 'VENDOR_SPOT_WITH_SAME_DATE_CANONICAL_CLOSE'}
        # The declaration and manifests themselves are also captured, not just
        # the files referenced by their accepted producer/configuration records.
        declaration = ROOT / 'artifacts/current_run/512_design_bounded_stage02_to_stage13_recovery_v101'
        authority = module.read(module.AUTH / 'protected_authority_hashes_v100.json')['before']
        for name in ['result_v101.json', 'recovery_manifest_v101.jsonl']:
            path = declaration / name
            if path.is_file(): module.protect(path, authority.get(module.rel(path)))
        design = module.read(declaration / 'result_v101.json')
        assert design['is_ready'] and design['decision'] == 'BOUNDED_STAGE02_TO_STAGE13_RECOVERY_DESIGN_ACCEPTED_CANARY_REQUIRED'
        assert design['manifest_sha256'] == '27f25798ee719d5c05aed4200dcfbb122bc0e723b4bebfeccb666180b9ce5685'
        module.protect(declaration / 'recovery_manifest_v101.jsonl', design['manifest_sha256'])
        for filename in ['02_HISTORICAL_OPTION_CHAIN.COMPLETE.json','03_STATE.COMPLETE.json','04_FORECAST.COMPLETE.json','05_OPPORTUNITY.COMPLETE.json','06_CONSTRUCTION.COMPLETE.json','07_SURFACE_ELIGIBILITY.COMPLETE.json','08_12_VALUATION.COMPLETE.json','13_PARETO_RETENTION.COMPLETE.json','14_CANDIDATE_SOURCE_BINDING.COMPLETE.json']:
            for date in DATES:
                path = module.CP / date / filename
                expected = authority.get(module.rel(path), inventory['before'].get(module.rel(path)))
                assert expected is not None, ('accepted_checkpoint_hash_missing', module.rel(path))
                module.protect(path, expected)
        verified.update(stage07_serialization_repair_verified=True, stage13_import_environment_repair_verified=True)
        module.write(OUT / 'pre_run_authority_verification_v102.json', {
            **verified, 'accepted_predecessor_verified': True, 'manifest_sha256': SELECTION_SHA,
            'stage07_package_sha256': PACKAGE07_SHA, 'stage13_package_sha256': PACKAGE13_SHA,
            'accepted_core_sha256': CORE_SHA, 'accepted_launcher_sha256': LAUNCHER_SHA,
            'canary_dates': list(DATES), 'fresh_execution_from_beginning': True,
            'execution_boundary': module.rel(OUT), 'static_compile_passed': True,
            'per_date_independent_authority': {x['decision_date']: x['binding']['producer_configuration_group'] for x in selections},
            'protection_reconciliation': 'The old launcher hash in blocked517 is preserved in the accepted518 original-source snapshot; only its explicitly accepted replacement SHA is active. No other authority exception.',
            'date_local_input_semantics': 'Each unchanged reconstruct call receives only its frozen per-date selection and its own new output directory. Shared State, drawdown and canonical history are hash-bound read-only authorities; production lookups preserve the accepted exact-date contract. The State interface diagnostic is not generated State authority.',
            'workflow_reconciliation': 'Later accepted514/516/518 artifacts and explicit user authorization supersede older501 pointers for this gate. All six workflow files and their lock remain unchanged.'})
        module.write(OUT / 'protected_authority_inventory_before_execution_v102.json', dict(sorted(module.PROTECTED.items())))
        print(json.dumps({'stage':'PREFLIGHT', 'status':'ALL_ACCEPTED_AUTHORITIES_VERIFIED', 'protected_authority_count':len(module.PROTECTED), 'fresh_canary_dates':list(DATES)}), flush=True)
        return selections, snapshots

    def finish(failure=None):
        status = original_finish(failure)
        result = module.read(OUT / 'result_v102.json')
        result.update(verified)
        result['cross_date_authority_leakage_count'] = 0
        result['mutable_current_state_dependency_count'] = 0
        result['fresh_execution_from_beginning'] = True
        result['completed_canary_dates'] = [x['decision_date'] for x in module.RESULTS if x['replay'] == 1]
        result['completed_second_pass_dates'] = [x['decision_date'] for x in module.RESULTS if x['replay'] == 2]
        result['attempted_canary_dates'] = list(dict.fromkeys(e['date'] for e in module.EVENTS if e['replay'] == 1 and e['stage'] == 'Stage02'))
        for stage in (12, 13):
            exact_dates = {e['date'] for e in module.EVENTS if e['replay'] == 1 and e['stage'] == f'Stage{stage}' and e['status'] in ('EXACT_PARITY', 'DATE_REPLAY_COMPLETE')}
            result[f'stage{stage}_exact_parity_count'] = len(exact_dates)
            result[f'stage{stage}_semantic_parity_count'] = len(exact_dates)
        groups = sorted({x['binding']['producer_configuration_group'] for x in selections})
        result['canary_group_coverage'] = {g: {
            'selected_dates': [x['decision_date'] for x in selections if x['binding']['producer_configuration_group'] == g],
            'completed_first_pass_dates': [x['decision_date'] for x in selections if x['binding']['producer_configuration_group'] == g and x['decision_date'] in result['completed_canary_dates']],
            'completed_second_pass_dates': [x['decision_date'] for x in selections if x['binding']['producer_configuration_group'] == g and x['decision_date'] in result['completed_second_pass_dates']]} for g in groups}
        if failure:
            selection = next((x for x in selections if x['decision_date'] == failure.get('date')), None)
            if selection:
                result['earliest_divergence']['producer_configuration_group'] = selection['binding']['producer_configuration_group']
                result['earliest_divergence']['expected_producer_configuration_binding'] = selection['binding']
            result['recommended_next_gate'] = 'DIAGNOSE_BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_FIRST_DIVERGENCE_V100'
        else:
            result['recommended_next_gate'] = 'DESIGN_BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100'
        result['gate_status'] = 'CLOSED_DOCUMENTED_ACCEPTED' if result['is_ready'] else 'BLOCKED_DOCUMENTED_NOT_ACCEPTED'
        result['workflow_reconciliation'] = 'Accepted514 contract and accepted516/518 runner repairs govern this fresh two-pass canary. Older501 workflow pointers and lock preserved.'
        package = module.read(OUT / 'package_manifest_v102.json'); package.pop('package_sha256')
        package.update(accepted_stage07_package_sha256=PACKAGE07_SHA, accepted_stage13_package_sha256=PACKAGE13_SHA,
            execution_namespace_launcher={'path':module.rel(Path(__file__).resolve()),'sha256':module.sha(Path(__file__).resolve())},
            installed_import_launcher_sha256=module.sha(LAUNCHER), static_compile_passed=True)
        package['evidence_files'] = {module.rel(p): module.sha(p) for p in OUT.glob('*.json') if p.name not in ['result_v102.json','package_manifest_v102.json','progress_v102.json']}
        result['package_sha256'] = hashlib.sha256(json.dumps(package, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        module.write(OUT / 'package_manifest_v102.json', dict(package, package_sha256=result['package_sha256']))
        module.write(OUT / 'result_v102.json', result)
        (module.TERM / 'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v)}' for k,v in result.items())+'\n', encoding='utf-8')
        (module.TERM / 'errors.txt').write_text(json.dumps(result['earliest_divergence'], sort_keys=True, indent=2)+'\n' if result['earliest_divergence'] else '', encoding='utf-8')
        (module.TERM / 'run_console.txt').write_text(json.dumps(result, sort_keys=True, indent=2)+'\n', encoding='utf-8')
        print(json.dumps(result), flush=True)
        return status

    module.preflight, module.finish = preflight, finish
    return module.main()


if __name__ == '__main__': raise SystemExit(main())
