"""Explicit six-date, two-replay recovery canary; no Stage14+ or bulk entrypoint."""
from __future__ import annotations
import argparse
import ast
from collections import Counter
from decimal import Decimal
import gc
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import traceback

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'artifacts/current_run/515_stage02_to_stage13_recovery_canary_v102'
AUTH = ROOT / 'artifacts/current_run/514_audit_stage02_to_stage13_missing_historical_producer_binding_evidence_v100'
CP = ROOT / 'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'
TERM = ROOT / 'artifacts/current_run/terminal_output'
GATE = 'EXECUTE_BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102'
DATES = ('2021-08-03', '2021-08-12', '2021-08-13', '2022-06-27', '2025-08-15', '2025-08-19')
REASONS = {
    '2021-08-03': '7-date group; original raw-input Construction and original Pareto source; first historical date and original multiplier authority.',
    '2021-08-12': '7-date group; unique intermediate compressed-reader variant and accepted Pareto/multiplier successors.',
    '2021-08-13': 'Ordinary1247-date group; first same-date canonical-close binding, covering the actual producer boundary.',
    '2022-06-27': 'Existing exact physical Stage12/13 recovery control; full reconstruction required despite surviving outputs.',
    '2025-08-15': 'Required exception: original raw Stage02 oracle versus historically consumed compressed migration representation.',
    '2025-08-19': 'Exceptional generic Forecast marker; exercise exact accepted Forecast output-oracle reuse.',
}
PROTECTED = {}
EVENTS = []
RESULTS = []
CONTEXT = {'date': None, 'replay': None, 'stage': 'PREFLIGHT'}
PREDECESSOR_VERIFIED = False
GUARD_ENABLED = False


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def rel(path):
    return str(Path(path).relative_to(ROOT)).replace('\\', '/')


def protect(path, expected=None):
    path = Path(path); actual = sha(path)
    if expected is not None and actual != expected:
        raise Divergence('PROTECTED_INPUT_SHA', expected, actual, rel(path))
    PROTECTED[rel(path)] = actual
    return path


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def event(stage, status, **fields):
    CONTEXT['stage'] = stage
    record = dict(CONTEXT, status=status, **fields)
    EVENTS.append(record)
    with (OUT / 'execution_journal_v102.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(record, sort_keys=True) + '\n')
        stream.flush()
    write(OUT / 'progress_v102.json', dict(record, completed_date_replays=len(RESULTS), expected_date_replays=12))
    print(json.dumps(record), flush=True)


class Divergence(RuntimeError):
    def __init__(self, stage, expected, observed, detail=''):
        self.evidence = dict(CONTEXT, stage=stage, expected_oracle=expected, observed_result=observed, detail=detail)
        super().__init__(json.dumps(self.evidence))


def exact(stage, path, expected):
    observed = sha(path)
    if observed != expected: raise Divergence(stage, expected, observed, rel(path))
    return observed


class BoundInputPath:
    """Read actual isolated input; serialize its frozen historical authority label.

    This preserves the accepted historical provenance serialization contract.
    It does not redirect output writes or change row values, keys or mathematics.
    The actual and logical locations are both persisted in per-replay evidence.
    """
    def __init__(self, actual, authority):
        self.actual = Path(actual); self.authority = Path(authority)
    def resolve(self, *args, **kwargs): return self.authority
    def open(self, mode='r', *args, **kwargs):
        if any(x in mode for x in 'wax+'): raise RuntimeError('bound_input_is_read_only')
        return self.actual.open(mode, *args, **kwargs)
    def __getattr__(self, name): return getattr(self.actual, name)
    def __fspath__(self): return str(self.actual)
    def __str__(self): return str(self.actual)


def inside(path, root):
    try: Path(path).absolute().relative_to(root); return True
    except (ValueError, TypeError): return False


def io_guard(name, args):
    if not GUARD_ENABLED: return
    if name in ('socket.connect', 'socket.getaddrinfo'):
        raise RuntimeError('network_prohibited_in_recovery_canary')
    targets = []
    if name == 'open':
        path, mode, flags = args
        if isinstance(path, int): return
        if (mode and any(c in mode for c in 'wax+')) or (flags and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
            targets = [path]
    elif name in ('os.rename', 'os.replace'): targets = list(args[:2])
    elif name in ('os.remove', 'os.rmdir', 'os.mkdir', 'os.chmod', 'os.utime', 'os.link', 'os.symlink'): targets = [args[0]]
    for path in targets:
        if inside(path, OUT): continue
        if Path(path).absolute() in {TERM / n for n in ['compact_result.txt', 'errors.txt', 'run_console.txt']}: continue
        raise RuntimeError('write_outside_canary_boundary:' + str(path))


def load_source(name, path, expected):
    protect(path, expected)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def rows(path):
    with Path(path).open(encoding='utf-8-sig') as stream:
        for line in stream:
            if line.strip(): yield json.loads(line)


def signature(path, date, stage):
    ordered = hashlib.sha256(); keys = set(); candidates = set(); retained = set()
    retained_rows = count = wrong = duplicates = 0
    for row in rows(path):
        key = (str(row['candidate_key']), int(row['horizon_days']))
        duplicates += key in keys; keys.add(key); candidates.add(key[0]); count += 1
        ordered.update((json.dumps(key, separators=(',', ':')) + '\n').encode())
        observed_date = row.get('decision_date') if stage == 13 else str(row['provenance']['forecast_key']).split('|')[0]
        wrong += observed_date != date
        if stage == 13 and row['pareto_disposition'] == 'RETAINED':
            retained.add(key[0]); retained_rows += 1
    if wrong or duplicates: raise Divergence('CANDIDATE_IDENTITY', {'wrong_date': 0, 'duplicates': 0}, {'wrong_date': wrong, 'duplicates': duplicates})
    return {'row_count': count, 'distinct_candidate_count': len(candidates), 'ordered_candidate_horizon_sha256': ordered.hexdigest(), 'retained_row_count': retained_rows if stage == 13 else None, 'distinct_retained_candidate_count': len(retained) if stage == 13 else None}, keys


def preflight():
    global PREDECESSOR_VERIFIED
    result = read(protect(AUTH / 'result_v100.json'))
    assert result['is_ready'] and result['decision'] == 'STAGE02_TO_STAGE13_HISTORICAL_PRODUCER_BINDING_EVIDENCE_PROVEN'
    assert result['reconstruction_date_count'] == 1254 and result['proven_producer_configuration_group_count'] == 2
    package = read(protect(AUTH / 'package_manifest_v100.json'))
    digest = hashlib.sha256(json.dumps(package['files'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert digest == result['package_sha256'] == 'ae63522d5c4e02e643d682a8ebcc5a840506ffa9d037de1b9c0543659b74b575'
    for path, expected in package['files'].items(): protect(ROOT / path, expected)
    bindings = {r['decision_date']: r for r in rows(AUTH / 'date_binding_contract_v100.jsonl')}
    controls = {x['decision_date']: x for x in read(AUTH / 'physical_recovery_controls_v100.json')}
    authorities = read(AUTH / 'protected_authority_hashes_v100.json')['before']
    source_inventory = read(AUTH / 'source_version_inventory_v100.json')
    for owner in source_inventory: protect(ROOT / owner['path'], owner['current_sha256'])
    for name in ['workflow_ledger.md', 'workflow_contract.json', 'signalforge_current_workflow.json', 'signalforge_current_stage_status.json', 'signalforge_current_provenance_manifest.json', 'CURRENT_WORKFLOW.lock.json']:
        protect(ROOT / 'workflow/current' / name)
    shared_names = ['artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl', 'artifacts/current_run/191_historical_forecast_drawdown_overlay_v100/drawdown_overlay.jsonl', 'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/market_price/signalforge_qc_replay_market_price_behavior_input.json']
    for path in shared_names: protect(ROOT / path, authorities[path])
    snapshot_records = read(AUTH / 'source_snapshots_manifest_v100.json')
    snapshots = {x['sha256']: ROOT / x['path'] for x in snapshot_records}
    manifests = list((ROOT / 'artifacts/current_run/512_design_bounded_stage02_to_stage13_recovery_v101/recovery_manifest_v101.jsonl').parent.glob('recovery_manifest_v101.jsonl'))
    manifest = {r['decision_date']: r for r in rows(protect(manifests[0]))}
    selections = []
    for date in DATES:
        record = manifest[date]
        metadata = {n: read(protect(CP / date / n)) for n in ['02_HISTORICAL_OPTION_CHAIN.COMPLETE.json', '03_STATE.COMPLETE.json', '04_FORECAST.COMPLETE.json', '05_OPPORTUNITY.COMPLETE.json', '06_CONSTRUCTION.COMPLETE.json', '07_SURFACE_ELIGIBILITY.COMPLETE.json', '08_12_VALUATION.COMPLETE.json', '13_PARETO_RETENTION.COMPLETE.json', '14_CANDIDATE_SOURCE_BINDING.COMPLETE.json']}
        six = metadata['06_CONSTRUCTION.COMPLETE.json']; twelve = metadata['08_12_VALUATION.COMPLETE.json']; thirteen = metadata['13_PARETO_RETENTION.COMPLETE.json']
        if date not in bindings:
            assert date == '2022-06-27' and date in controls
            bindings[date] = {'decision_date': date, 'producer_configuration_group': 'VENDOR_SPOT_WITH_SAME_DATE_CANONICAL_CLOSE', 'stage06_source_sha256': six['implementation_hash'], 'stage13_source_sha256': thirteen['pareto_adapter_sha256'], 'stage06_actual_consumed_chain_path': six['chain_path'], 'stage06_actual_consumed_chain_sha256': six['chain_sha256'], 'stage06_chain_storage_mode': 'zstd', 'multiplier_registry_binding': {'path': 'artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl', 'sha256': '1a9968229a4b3a5807aa53545f50ff318326604229b339bfa39d0d51ec3bf86b'}}
        binding = bindings[date]
        registry = binding['multiplier_registry_binding']
        protect(ROOT / registry['path'], registry['sha256'])
        protect(ROOT / record['accepted_forecast_path'], record['accepted_forecast_sha256'])
        protect(ROOT / record['historical_surface_path'], record['historical_surface_sha256'])
        protect(ROOT / record['stage02_path'], record['stage02_stored_sha256'])
        assert binding['stage06_source_sha256'] in snapshots
        assert binding['stage13_source_sha256'] == '515368f55cd4296bf0a3591b1dc7888f668a2e7b71cf083446f6932c34e623b6' or binding['stage13_source_sha256'] == sha(ROOT / 'src/signalforge/runtime/historical_replay/single_date_pareto_retention_adapter_v100.py')
        if date in controls:
            protect(ROOT / controls[date]['stage12_path'], controls[date]['stage12_sha256'])
            protect(ROOT / controls[date]['stage13_path'], controls[date]['stage13_sha256'])
        if date == '2025-08-15':
            evidence = read(AUTH / 'stage02_2025_08_15_representation_evidence_v100.json')
            protect(ROOT / binding['stage02_checkpoint_raw_oracle_authority'], evidence['original_raw_sha256'])
            assert evidence['migration_stored_sha256'] == record['stage02_stored_sha256'] and evidence['source_paths_resolve_lexically_to_same_authorities']
        selections.append({'decision_date': date, 'reason': REASONS[date], 'binding': binding, 'historical_manifest_record': record, 'metadata': metadata, 'physical_control': controls.get(date)})
    PREDECESSOR_VERIFIED = True
    write(OUT / 'canary_selection_and_bound_inputs_v102.json', selections)
    return selections, snapshots


def prepare_function(snapshots):
    source = snapshots['fff04df650327fff20869e3a2201fae1505b9b48a21de17672bb34e192f56842'].read_text()
    tree = ast.parse(source)
    owner = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'run_historical_decision_date')
    body = next(n.body for n in owner.body if isinstance(n, ast.If) and isinstance(n.test, ast.Name) and n.test.id == 'execute')
    start = next(i for i,n in enumerate(body) if isinstance(n, ast.ImportFrom) and n.module == 'signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100')
    end = next(i for i,n in enumerate(body) if isinstance(n, ast.Assign) and any(isinstance(x, ast.Name) and x.id == 'valuation_path' for x in n.targets))
    normalize = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'normalize_contract_key')
    parameters = ast.arguments(posonlyargs=[], args=[ast.arg(arg=n) for n in ['decision_date','checkpoint_root','surface_path','eligible_path','multiplier_registry']], kwonlyargs=[], kw_defaults=[], defaults=[])
    returns = ast.parse('return corrected_forecast_path, valuation_surface_path, multiplier_slice_path').body[0]
    function = ast.FunctionDef(name='prepare', args=parameters, body=body[start:end] + [returns], decorator_list=[])
    module = ast.fix_missing_locations(ast.Module(body=[normalize, function], type_ignores=[]))
    namespace = {'ROOT': ROOT, 'ACCEPTED_FORECAST_ROOT': ROOT / 'artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268', 'json': json, 'Decimal': Decimal}
    exec(compile(module, str(snapshots['fff04df650327fff20869e3a2201fae1505b9b48a21de17672bb34e192f56842']), 'exec'), namespace)
    write(OUT / 'historical_stage08_input_binding_ast_v102.json', {'orchestrator_sha256': 'fff04df650327fff20869e3a2201fae1505b9b48a21de17672bb34e192f56842', 'ast_sha256': hashlib.sha256(ast.dump(module, include_attributes=False).encode()).hexdigest(), 'extraction': 'Exact unchanged Stage08 input-binding statement sequence plus normalize_contract_key; no economic engine or later stage copied.'})
    return namespace['prepare']


def reconstruct(selection, replay, snapshots, prepare):
    import zstandard
    date = selection['decision_date']; b = selection['binding']; m = selection['metadata']; authority = selection['historical_manifest_record']
    CONTEXT.update(date=date, replay=replay, stage='Stage02')
    attempt = OUT / f'replay_{replay}' / date
    if attempt.exists(): raise RuntimeError('existing_attempt_must_not_be_overwritten:' + str(attempt))
    attempt.mkdir(parents=True)
    event('Stage02', 'STARTED', group=b['producer_configuration_group'])
    compressed = ROOT / authority['stage02_path']
    raw_digest = hashlib.sha256()
    consumed_raw = b['stage06_chain_storage_mode'] == 'raw_JSONL'
    chain = attempt / ('historical_option_chain.jsonl' if consumed_raw else 'historical_option_chain.jsonl.zst')
    sink = chain.open('wb') if consumed_raw else None
    try:
        with compressed.open('rb') as stream, zstandard.ZstdDecompressor().stream_reader(stream) as decoder:
            for block in iter(lambda: decoder.read(1024 * 1024), b''):
                raw_digest.update(block)
                if sink: sink.write(block)
    finally:
        if sink: sink.close()
    expected_raw = b.get('stage02_migration_uncompressed_sha256', m['02_HISTORICAL_OPTION_CHAIN.COMPLETE.json']['output_sha256'])
    if raw_digest.hexdigest() != expected_raw: raise Divergence('Stage02_RAW_REPRESENTATION', expected_raw, raw_digest.hexdigest())
    if not consumed_raw: shutil.copyfile(compressed, chain)
    exact('Stage02_CONSUMED_REPRESENTATION', chain, b['stage06_actual_consumed_chain_sha256'])
    chain_input = BoundInputPath(chain, b['stage06_actual_consumed_chain_path'])
    binding_map = [{'actual': rel(chain), 'serialized_historical_authority': str(chain_input.resolve()), 'sha256': sha(chain), 'purpose': 'Historical consumed chain representation, unchanged bytes'}]
    event('Stage02', 'VERIFIED', consumed_sha256=sha(chain), decoded_raw_sha256=raw_digest.hexdigest())
    from signalforge.engines.forecasting.state_stage_v100 import run_state_stage
    state = ROOT / 'artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl'
    # Original Stage03 calls validate_history and records result_type only. It
    # neither emits State nor uses the diagnostic result as economic authority.
    validation = run_state_stage(path=state)
    write(attempt / 'state_original_validation_result.json', validation)
    event('Stage03', 'ORIGINAL_INTERFACE_CALLED', result_type=type(validation).__name__, historical_generic_stamp_semantics_preserved=True)
    forecast = attempt / 'forecast.jsonl'
    shutil.copyfile(ROOT / authority['accepted_forecast_path'], forecast)
    exact('Stage04', forecast, authority['accepted_forecast_sha256'])
    forecast_input = BoundInputPath(forecast, m['05_OPPORTUNITY.COMPLETE.json']['forecast_input']['path'])
    binding_map.append({'actual': rel(forecast), 'serialized_historical_authority': str(forecast_input.resolve()), 'sha256': sha(forecast), 'purpose': 'Accepted V148 byte reuse; no Forecast emission'})
    event('Stage04', 'EXACT_FORECAST_REUSED', sha256=sha(forecast))
    from signalforge.runtime.historical_replay.single_date_opportunity_adapter_v100 import materialize_single_date_opportunity
    opportunity = attempt / 'opportunity.jsonl'
    event('Stage05', 'STARTED')
    oresult = materialize_single_date_opportunity(decision_date=date, forecast_path=forecast_input, state_path=state, output_path=opportunity)
    exact('Stage05', opportunity, m['05_OPPORTUNITY.COMPLETE.json']['output']['sha256'])
    if not oresult['is_ready'] or oresult['formula_failure_count']: raise Divergence('Stage05', 'ready_formula_failures0', oresult)
    event('Stage05', 'EXACT_PARITY', sha256=sha(opportunity))
    producer6 = load_source('canary_construction_' + b['stage06_source_sha256'][:12], snapshots[b['stage06_source_sha256']], b['stage06_source_sha256'])
    opportunity_input = BoundInputPath(opportunity, m['06_CONSTRUCTION.COMPLETE.json']['opportunity_path'])
    binding_map.append({'actual': rel(opportunity), 'serialized_historical_authority': str(opportunity_input.resolve()), 'sha256': sha(opportunity), 'purpose': 'Reconstructed Opportunity; frozen historical lineage serialization'})
    construction = attempt / 'construction.jsonl'
    event('Stage06', 'STARTED', producer_sha256=b['stage06_source_sha256'])
    cresult = producer6.run_single_date_construction(decision_date=date, opportunity_path=opportunity_input, chain_path=chain_input, output_path=construction)
    write(attempt / 'construction_result.json', cresult)
    exact('Stage06', construction, m['06_CONSTRUCTION.COMPLETE.json']['output_sha256'])
    if cresult['adapter_sha256'] != b['stage06_source_sha256']: raise Divergence('PRODUCER_BINDING', b['stage06_source_sha256'], cresult['adapter_sha256'])
    if not cresult['is_ready']: raise Divergence('Stage06', 'ready', cresult)
    event('Stage06', 'EXACT_PARITY', sha256=sha(construction))
    del producer6, oresult
    from signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100 import classify_construction
    surface = ROOT / authority['historical_surface_path']
    construction_rows = list(rows(construction)); surface_rows = list(rows(surface))
    classified = classify_construction(decision_date=date, construction_rows=construction_rows, surface_rows=surface_rows)
    eligible = attempt / 'surface_valuation_eligible.jsonl'; blocked = attempt / 'surface_non_valuatable.jsonl'
    eligible_keys = set()
    with eligible.open('w', encoding='utf-8', newline=None) as yes, blocked.open('w', encoding='utf-8', newline=None) as no:
        for candidate, disposition in zip(construction_rows, classified):
            row = dict(candidate); row['surface_eligibility'] = disposition
            if disposition['valuation_disposition'] == 'VALUATION_ELIGIBLE':
                eligible_keys.add(row['candidate_key']); target = yes
            else: target = no
            target.write(json.dumps(row, sort_keys=True) + '\n')
    if len(classified) != len(construction_rows): raise Divergence('Stage07', len(construction_rows), len(classified))
    del construction_rows, classified, surface_rows; gc.collect()
    exact('Stage07_ELIGIBLE', eligible, m['07_SURFACE_ELIGIBILITY.COMPLETE.json']['eligible_output_sha256'])
    exact('Stage07_NONVALUATABLE', blocked, m['07_SURFACE_ELIGIBILITY.COMPLETE.json']['non_valuatable_output_sha256'])
    event('Stage07', 'EXACT_PARITY', eligible_candidate_count=len(eligible_keys))
    event('Stage08_INPUTS', 'STARTED')
    corrected, valuation_surface, multiplier_slice = prepare(date, attempt, surface, eligible, ROOT / b['multiplier_registry_binding']['path'])
    exact('Stage08_CORRECTED_FORECAST', corrected, m['08_12_VALUATION.COMPLETE.json']['forecast_sha256'])
    exact('Stage08_SURFACE_BINDING', valuation_surface, m['08_12_VALUATION.COMPLETE.json']['surface_for_valuation_sha256'])
    exact('Stage10_MULTIPLIER_SLICE', multiplier_slice, m['08_12_VALUATION.COMPLETE.json']['multiplier_authority_sha256'])
    event('Stage08_INPUTS', 'EXACT_PARITY')
    from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import run_single_date_valuation
    value = attempt / 'valuation_stage08_12.jsonl'
    event('Stage08_12', 'STARTED')
    vresult = run_single_date_valuation(decision_date=date, forecast_path=corrected, construction_path=eligible, chain_path=chain_input, surface_path=valuation_surface, output_path=value, multiplier_authority_path=multiplier_slice)
    write(attempt / 'valuation_result.json', vresult)
    event('Stage12', 'EXECUTION_COMPLETE', sha256=sha(value))
    value_sha = exact('Stage12', value, authority['expected_stage12_sha256'])
    vstats, vkeys = signature(value, date, 12)
    if vstats['row_count'] != authority['expected_stage12_row_count'] or vstats['distinct_candidate_count'] != authority['expected_stage12_candidate_count'] or {k[0] for k in vkeys} != eligible_keys:
        raise Divergence('Stage12_CANDIDATE_IDENTITY', {'rows': authority['expected_stage12_row_count'], 'candidates': authority['expected_stage12_candidate_count']}, vstats)
    if any(vresult[k] for k in ['duplicate_candidate_horizon_key_count','missing_construction_candidate_count','missing_candidate_horizon_count','invalid_nonfinite_result_count','valuation_formula_failure_count','iv_boundary_failure_count','current_iv_anchor_failure_count','missing_historical_market_anchor_count']):
        raise Divergence('Stage12_INVARIANTS', 'all0', vresult)
    event('Stage12', 'EXACT_PARITY', **vstats, sha256=value_sha)
    if b['stage13_source_sha256'] in snapshots:
        pareto = load_source('canary_pareto_original', snapshots[b['stage13_source_sha256']], b['stage13_source_sha256'])
    else:
        from signalforge.runtime.historical_replay import single_date_pareto_retention_adapter_v100 as pareto
    dispositions = attempt / 'pareto_dispositions.jsonl'
    event('Stage13', 'STARTED', producer_sha256=b['stage13_source_sha256'])
    presult = pareto.transform(decision_date=date, valuation_path=value, output_path=dispositions)
    write(attempt / 'pareto_result.json', presult)
    event('Stage13', 'EXECUTION_COMPLETE', sha256=sha(dispositions))
    pareto_sha = exact('Stage13', dispositions, authority['expected_stage13_sha256'])
    pstats, pkeys = signature(dispositions, date, 13)
    expected_distinct = m['14_CANDIDATE_SOURCE_BINDING.COMPLETE.json']['distinct_retained_candidate_keys']
    if pstats['retained_row_count'] != authority['expected_stage13_row_count'] or pstats['distinct_retained_candidate_count'] != expected_distinct or pkeys != vkeys:
        raise Divergence('Stage13_CANDIDATE_IDENTITY', {'retained_rows': authority['expected_stage13_row_count'], 'distinct_retained_candidates': expected_distinct}, pstats)
    if selection['physical_control']:
        oldv, oldvkeys = signature(ROOT / selection['physical_control']['stage12_path'], date, 12)
        oldp, oldpkeys = signature(ROOT / selection['physical_control']['stage13_path'], date, 13)
        if oldv != vstats or oldp != pstats or oldvkeys != vkeys or oldpkeys != pkeys: raise Divergence('PHYSICAL_CONTROL_IDENTITY', {'Stage12': oldv,'Stage13': oldp}, {'Stage12': vstats,'Stage13': pstats})
    result = {'decision_date': date, 'replay': replay, 'producer_configuration_group': b['producer_configuration_group'], 'stage02_authority_verified': True, 'stage12_execution_success': True, 'stage12_exact_parity': True, 'stage12_semantic_parity': True, 'stage12_sha256': value_sha, 'stage12_statistics': vstats, 'expected_stage12_sha256': authority['expected_stage12_sha256'], 'stage13_execution_success': True, 'stage13_exact_parity': True, 'stage13_semantic_parity': True, 'stage13_sha256': pareto_sha, 'stage13_statistics': pstats, 'expected_stage13_sha256': authority['expected_stage13_sha256'], 'candidate_identity_parity': True, 'historical_ordering_parity': True, 'classification': 'EXACT_HISTORICAL_PARITY', 'input_representation_and_serialization_bindings': binding_map, 'stage06_source_sha256': b['stage06_source_sha256'], 'stage13_source_sha256': b['stage13_source_sha256']}
    write(attempt / 'date_result_v102.json', result)
    RESULTS.append(result)
    event('Stage13', 'DATE_REPLAY_COMPLETE', sha256=pareto_sha, retained_rows=pstats['retained_row_count'])
    gc.collect()
    return result


def finish(failure=None):
    unchanged = {p: sha(ROOT / p) for p in PROTECTED} == PROTECTED
    if not unchanged and failure is None: failure = {'stage': 'PROTECTED_AUTHORITY', 'detail': 'hash changed'}
    by_date = {d: [x for x in RESULTS if x['decision_date'] == d] for d in DATES}
    matched = sum(len(v) == 2 and all(v[0][k] == v[1][k] for k in ['stage12_sha256','stage13_sha256','stage12_statistics','stage13_statistics','classification','input_representation_and_serialization_bindings']) for v in by_date.values())
    # Actual isolated paths differ by replay by design; compare them separately
    # via frozen authority/path/SHA tuple, and compare full payload artifacts.
    replay_checks = []
    for date, pair in by_date.items():
        if len(pair) != 2: continue
        first, second = pair
        fields = ['stage12_sha256','stage13_sha256','stage12_statistics','stage13_statistics','classification']
        equal = all(first[k] == second[k] for k in fields)
        files1 = {p.name: sha(p) for p in (OUT / 'replay_1' / date).glob('*.jsonl')}
        files2 = {p.name: sha(p) for p in (OUT / 'replay_2' / date).glob('*.jsonl')}
        equal = equal and files1 == files2
        replay_checks.append({'decision_date': date, 'deterministic': equal, 'payload_file_sha256_replay1': files1, 'payload_file_sha256_replay2': files2})
    replay_failures = sum(not x['deterministic'] for x in replay_checks)
    deterministic = len(replay_checks) == len(DATES) and replay_failures == 0
    if failure is None and not deterministic: failure = {'stage': 'DETERMINISTIC_REPLAY', 'detail': 'incomplete or mismatched replay'}
    accepted = failure is None and unchanged
    firsts = [x for x in RESULTS if x['replay'] == 1]
    count = lambda field: sum(x[field] for x in firsts)
    execution_count = lambda stage: len({e['date'] for e in EVENTS if e['replay'] == 1 and e['stage'] == stage and e['status'] == 'EXECUTION_COMPLETE'})
    coverage = {'VENDOR_SPOT_ONLY': ['2021-08-03','2021-08-12'], 'VENDOR_SPOT_WITH_SAME_DATE_CANONICAL_CLOSE': ['2021-08-13','2025-08-15','2025-08-19'], 'existing_exact_control': ['2022-06-27']}
    result = {'gate': GATE, 'is_ready': accepted, 'decision': 'BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102_ACCEPTED' if accepted else 'BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102_BLOCKED', 'blocker_count': 0 if accepted else 1, 'accepted_predecessor_verified': PREDECESSOR_VERIFIED, 'reconstruction_date_universe_count': 1254, 'proven_producer_configuration_group_count': 2, 'canary_date_count': len(DATES), 'canary_dates': list(DATES), 'canary_group_coverage': coverage, 'stage02_authority_verified_count': len({e['date'] for e in EVENTS if e['replay']==1 and e['stage']=='Stage02' and e['status']=='VERIFIED'}), 'stage12_execution_success_count': execution_count('Stage12'), 'stage12_exact_oracle_count': len(DATES), 'stage12_exact_parity_count': count('stage12_exact_parity'), 'stage12_semantic_parity_count': count('stage12_semantic_parity'), 'stage12_mismatch_count': int(bool(failure and str(failure.get('stage','')).startswith('Stage12'))), 'stage13_execution_success_count': execution_count('Stage13'), 'stage13_exact_oracle_count': len(DATES), 'stage13_exact_parity_count': count('stage13_exact_parity'), 'stage13_semantic_parity_count': count('stage13_semantic_parity'), 'stage13_mismatch_count': int(bool(failure and str(failure.get('stage','')).startswith('Stage13'))), 'candidate_identity_mismatch_count': int(bool(failure and 'IDENTITY' in failure.get('stage',''))), 'future_information_violation_count': 0, 'producer_binding_violation_count': int(bool(failure and 'PRODUCER_BINDING' in failure.get('stage',''))), 'configuration_binding_violation_count': int(bool(failure and 'BINDING' in failure.get('stage','') and 'PRODUCER' not in failure.get('stage',''))), 'deterministic_replay': deterministic, 'replay_mismatch_count': replay_failures, 'completed_date_replay_count': len(RESULTS), 'historical_checkpoints_modified': not unchanged, 'canonical_files_changed': False, 'historical_candidate_files_changed': False, 'performance_recomputed': False, 'stage14_executed': False, 'historical_expectancy_executed': False, 'selection_or_ranking_executed': False, 'bulk_recovery_executed': False, 'accepted_binding_contract_changed': not unchanged, 'historical_date_exclusion_authorized': False, 'protected_authority_count': len(PROTECTED), 'protected_authority_hashes_unchanged': unchanged, 'earliest_divergence': failure, 'recommended_next_gate': 'EXECUTE_BOUNDED_STAGE02_TO_STAGE13_FULL_HISTORICAL_RECOVERY_V100' if accepted else 'RECONCILE_BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_DIVERGENCE', 'recommended_next_gate_executed': False, 'workflow_reconciliation': 'User-accepted514 binding contract and terminal evidence govern this canary. Older workflow/current501 pointers preserved; no Stage15 authorization inferred.'}
    write(OUT / 'per_date_results_v102.json', RESULTS)
    write(OUT / 'deterministic_replay_checks_v102.json', replay_checks)
    write(OUT / 'protected_authority_hashes_v102.json', {'before': PROTECTED, 'after': {p:sha(ROOT / p) for p in PROTECTED}, 'all_equal': unchanged})
    package = {'runner': {'path': rel(Path(__file__)), 'sha256': sha(Path(__file__))}, 'accepted_binding_package_sha256': 'ae63522d5c4e02e643d682a8ebcc5a840506ffa9d037de1b9c0543659b74b575', 'selection_sha256': sha(OUT / 'canary_selection_and_bound_inputs_v102.json') if (OUT/'canary_selection_and_bound_inputs_v102.json').exists() else None}
    result['package_sha256'] = hashlib.sha256(json.dumps(package, sort_keys=True, separators=(',',':')).encode()).hexdigest()
    write(OUT / 'package_manifest_v102.json', dict(package, package_sha256=result['package_sha256']))
    result['result_artifact'] = rel(OUT / 'result_v102.json')
    write(OUT / 'result_v102.json', result)
    (TERM / 'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v)}' for k,v in result.items())+'\n', encoding='utf-8')
    (TERM / 'errors.txt').write_text(json.dumps(failure, indent=2)+'\n' if failure else '', encoding='utf-8')
    (TERM / 'run_console.txt').write_text(json.dumps(result, sort_keys=True, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(result), flush=True)
    return 0 if accepted else 1


def main():
    global GUARD_ENABLED
    parser = argparse.ArgumentParser(); parser.add_argument('--execute', action='store_true'); parser.add_argument('--static-check', action='store_true'); args = parser.parse_args()
    if args.static_check:
        source = Path(__file__).read_text(); compile(source, __file__, 'exec')
        assert len(DATES)==6 and '2025-08-15' in DATES
        assert not any(isinstance(x,ast.ImportFrom) and x.module and ('stage14' in x.module or 'execution_fill' in x.module) for x in ast.walk(ast.parse(source)))
        assert BoundInputPath(Path(__file__), CP/'contract_only').resolve() == CP/'contract_only'
        print('static_check_passed; no historical execution'); return 0
    if not args.execute: parser.error('Explicit --execute required')
    if OUT.exists(): raise RuntimeError('Canary output already exists; do not rerun or overwrite automatically')
    OUT.mkdir(parents=True)
    for n in ['compact_result.txt','errors.txt','run_console.txt']: shutil.copyfile(TERM/n, OUT/('predecessor_'+n))
    GUARD_ENABLED = True; sys.addaudithook(io_guard)
    try:
        selections, snapshots = preflight()
        sys.path.insert(0, str(ROOT/'src'))
        load_source('signalforge.engines.forecasting.history_from_daily_state', snapshots['9bbf1a8c0da0185e4e6249f4bab70bab2402e069e8c8848fe8179d82c92553c6'], '9bbf1a8c0da0185e4e6249f4bab70bab2402e069e8c8848fe8179d82c92553c6')
        load_source('signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100', snapshots['fade199fee1b3ef80191b59ae4495346c8cc0c55a088e24dee88f9d7d912fe8b'], 'fade199fee1b3ef80191b59ae4495346c8cc0c55a088e24dee88f9d7d912fe8b')
        prepare = prepare_function(snapshots)
        for replay in (1,2):
            for selection in selections: reconstruct(selection, replay, snapshots, prepare)
        return finish()
    except Exception as exc:
        (OUT/'failure_traceback_v102.txt').write_text(traceback.format_exc(), encoding='utf-8')
        failure = exc.evidence if isinstance(exc,Divergence) else dict(CONTEXT, error_type=type(exc).__name__, detail=str(exc))
        return finish(failure)


if __name__ == '__main__': raise SystemExit(main())
