"""Inventory and design only. Never invoke a historical stage."""
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CP = ROOT / 'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'
OUT = ROOT / 'artifacts/current_run/508_design_bounded_stage02_to_stage13_recovery_v100'

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def sha(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def main():
    current = ROOT / 'workflow/current'
    workflow = {n: read(current / n) for n in ['workflow_contract.json', 'signalforge_current_workflow.json', 'signalforge_current_stage_status.json', 'signalforge_current_provenance_manifest.json', 'CURRENT_WORKFLOW.lock.json']}
    ledger = (current / 'workflow_ledger.md').read_text(encoding='utf-8-sig')
    reference = ROOT / 'artifacts/current_run/507_prove_stage02_to_stage12_historical_reconstruction_canary_v100/result_v100.json'
    proof = read(reference)
    assert proof['stage12_sha256_parity'] and proof['stage13_sha256_parity']
    storage_path = ROOT / 'artifacts/current_run/260_convert_stage02_canonical_authority_lossless_v100/stage02_physical_storage_manifest_v100.jsonl'
    storage = {r['decision_date']: r for r in (json.loads(l) for l in storage_path.read_text().splitlines() if l.strip())}
    shared = {
        'historical_state': ROOT / 'artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl',
        'drawdown_overlay': ROOT / 'artifacts/current_run/191_historical_forecast_drawdown_overlay_v100/drawdown_overlay.jsonl',
        'multiplier_registry': ROOT / 'artifacts/current_run/284_repair_2021_08_11_emb_multiplier_authority_v100/merged_registry_with_emb_continuity_v100.jsonl',
        'historical_market_prices': ROOT / 'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/market_price/signalforge_qc_replay_market_price_behavior_input.json',
    }
    shared_records = {k: {'path': str(p.relative_to(ROOT)), 'exists': p.exists(), 'sha256': sha(p) if p.exists() else None} for k, p in shared.items()}
    chain_paths = sorted(CP.glob('*/historical_option_chain.jsonl.zst'))
    with ThreadPoolExecutor(max_workers=8) as executor:
        chain_hashes = dict(zip(chain_paths, executor.map(sha, chain_paths)))
    dates = []; controls = []; verified = 0
    for p in sorted(CP.iterdir()):
        if not p.is_dir() or not (p / '13_PARETO_RETENTION.COMPLETE.json').exists():
            continue
        if (p / 'pareto_dispositions.jsonl').exists():
            controls.append({'decision_date': p.name, 'sha256': sha(p / 'pareto_dispositions.jsonl')}); continue
        d = p.name; reasons = []; s = storage.get(d, {}); chain = p / 'historical_option_chain.jsonl.zst'
        chainmeta = read(p / '02_HISTORICAL_OPTION_CHAIN.COMPLETE.json')
        chainhash = chain_hashes.get(chain)
        chain_ok = bool(chainhash and chainhash == s.get('stored_sha256') and s.get('original_uncompressed_sha256') == chainmeta.get('output_sha256') and chainmeta.get('decision_date') == d)
        if not chain_ok: reasons.append('STAGE02_STORAGE_OR_PROVENANCE_MISMATCH')
        else: verified += 1
        forecast = ROOT / f'artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/decision_date={d}/signalforge_calibrated_forecast_replay_v148.jsonl'
        surface = ROOT / f'artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions/{d}.jsonl'
        dependencies = {}
        for name, source in [('accepted_forecast', forecast), ('historical_surface', surface)]:
            dependencies[name] = {'path': str(source.relative_to(ROOT)), 'exists': source.exists(), 'sha256': sha(source) if source.exists() else None}
            if not source.exists(): reasons.append(name.upper() + '_MISSING')
        for name, v in shared_records.items():
            if not v['exists']: reasons.append(name.upper() + '_MISSING')
        meta12 = read(p / '08_12_VALUATION.COMPLETE.json'); meta13 = read(p / '13_PARETO_RETENTION.COMPLETE.json'); meta14 = read(p / '14_CANDIDATE_SOURCE_BINDING.COMPLETE.json')
        if not meta12.get('valuation_output_sha256') or not meta13.get('pareto_output_sha256'): reasons.append('HISTORICAL_ORACLE_MISSING')
        dates.append({'decision_date': d, 'state': 'BLOCKED' if reasons else 'PENDING', 'blocked_reasons': reasons, 'stage02_authority_verified': chain_ok, 'stage02_path': str(chain.relative_to(ROOT)), 'stage02_stored_sha256': chainhash, 'dependencies': dependencies, 'stage12_expected_sha256': meta12.get('valuation_output_sha256'), 'stage12_expected_rows': meta12.get('required_candidate_horizon_units'), 'stage12_expected_candidates': meta12.get('valuation_result', {}).get('candidate_count'), 'stage13_expected_sha256': meta13.get('pareto_output_sha256'), 'stage13_expected_total_rows': meta13.get('result', {}).get('disposition_total'), 'stage13_expected_retained_rows': meta13.get('result', {}).get('retained_count'), 'stage14_expected_sha256': meta14.get('output_sha256'), 'stage14_expected_retained_candidate_count': meta14.get('distinct_retained_candidate_keys')})
    blocked = [r for r in dates if r['blocked_reasons']]
    durable = ['construction.jsonl', 'valuation_stage08_12.jsonl', 'pareto_dispositions.jsonl', 'all stage checkpoints', 'input/implementation hash manifest', 'candidate identity digests', 'parity result']
    design = {
        'gate': 'DESIGN_BOUNDED_RECOVERY_FOR_MISSING_STAGE02_TO_STAGE13_ARTIFACT_CHAIN_V100',
        'is_ready': not blocked, 'decision': 'BOUNDED_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_DESIGN_BLOCKED' if blocked else 'BOUNDED_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_DESIGN_ACCEPTED', 'blocker_count': len(blocked),
        'affected_date_count': len(dates), 'recoverable_date_count': len(dates)-len(blocked), 'blocked_date_count': len(blocked), 'surviving_control_date_count': len(controls), 'stage02_authority_verified_count': verified,
        'reconstruction_reference_date': '2022-06-27', 'reconstruction_reference_result': str(reference.relative_to(ROOT)), 'reference_result_sha256': sha(reference),
        'reference_entrypoint': 'canonical_full_range_historical_decision_data_orchestrator_v100.run_historical_decision_date(execute=True,max_stage=12), then single_date_pareto_retention_adapter_v100.transform',
        'workflow_reconciliation': 'Current workflow and ledger retain gate 501. Accepted user predecessor and gate 507 terminal evidence govern this design; older pointers preserved, no replay authorization inferred.',
        'shared_input_authorities': shared_records, 'storage_manifest_sha256': sha(storage_path),
        'per_date_recovery_state_model': ['PENDING','PREFLIGHT_VERIFIED','RUNNING_ISOLATED','OUTPUT_WRITTEN','PARITY_VERIFIED','COMPLETE','BLOCKED','MISMATCH'],
        'artifact_write_verification_protocol': 'Copy exact verified Stage02 bytes/metadata into isolated date.attempt staging. Run reference call with max_stage=12 only. Verify historical Stage12 SHA/counts before Stage13. Verify historical Stage13 full-disposition SHA, total and retained counts. Flush/fsync outputs and manifest; rename same-volume directory atomically; write COMPLETE marker last. Never install into historical checkpoints in execution gate.',
        'restart_protocol': 'A COMPLETE date is skipped only after input hashes, implementation hashes, output hashes, count and candidate identity digests are revalidated. Incomplete staging cannot become authority. Retain failed attempts and mismatches; retry only unfinished dates explicitly. No post_date_cleanup or full-range wrapper.',
        'deterministic_parity_requirements': 'Exact historical Stage12 and Stage13 SHA required per date. Compare Stage06 construction SHA and count to recorded Stage06 metadata before valuation; preserve Stage07 filtering and compare its oracle. Existing controls remain immutable. Any mismatch blocks that date and all installation.',
        'candidate_identity_requirements': 'Retain exact candidate_key and decision_date; validate uniqueness of candidate_key x horizon; Stage12 keys must belong to the recovered eligible Construction population, retained Stage13 keys must be a subset. Record ordered/key-set digests. Match historical construction SHA; retained population differs from full valuation population.',
        'date_availability_requirements': 'Use only frozen date-specific Forecast, State, surface and market-price records and accepted multiplier evidence. No fallback to current state, another date, or newly acquired data. Freeze implementation/dependency hashes before batch. Installed reference is unchanged.',
        'stage14_handoff_contract': 'Subsequent separately authorized gate consumes recovered Construction plus Stage13 dispositions with bind_candidate_rows, retaining RETAINED rows in order, exact candidate_key join and construction_source; verify Stage14 original SHA/count oracle before installation. Stage14 not invoked here.',
        'minimum_durable_artifact_set': durable,
        'intermediate_artifact_policy': 'Keep all reference-produced intermediates in isolated staging until parity passes. Persist construction, valuation, Pareto and checkpoint/input lineage durably; other intermediates may be compressed losslessly with original-byte SHA before cleanup, preserving divergence evidence. Never delete surviving historical files.',
        'regenerated_products': ['State checkpoint','Forecast artifact copied from accepted authority','Opportunity','Construction','surface eligible/nonvaluatable','corrected Forecast','surface for valuation','multiplier slice','valuation Stage08_12','Pareto dispositions'],
        'prohibited_downstream_actions': ['Stage14+','expectancy','ranking','portfolio/performance','predictor activation','canonical/history installation','surviving artifact overwrite'],
        'proposed_bounded_execution_batches': {'first_batch_dates': [r['decision_date'] for r in dates[:5]], 'subsequent_batch_size': 5, 'workers': 1, 'explicit_date_list_required': True, 'stop_batch_on_mismatch': True, 'full_range_execution': False},
        'storage_estimate': {'reference_stage12_bytes': (ROOT/'artifacts/current_run/507_prove_stage02_to_stage12_historical_reconstruction_canary_v100/2022-06-27/valuation_stage08_12.jsonl').stat().st_size, 'method': 'Reference byte scale only; candidate counts differ by date. Measure per-date staging peak and durable bytes, require disk-space check before each batch; no exact full-range estimate asserted.'},
        'blocked_dates': blocked, 'controls': controls, 'bulk_execution_performed': False, 'historical_checkpoints_modified': False,
        'recommended_next_gate': 'RECONCILE_BLOCKED_STAGE02_TO_STAGE13_RECOVERY_INPUTS_V100' if blocked else 'EXECUTE_BOUNDED_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100'
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/'recovery_manifest_v100.jsonl').write_text(''.join(json.dumps(r, sort_keys=True)+'\n' for r in dates), encoding='utf-8')
    (OUT/'recovery_design_v100.json').write_text(json.dumps(design, indent=2)+'\n', encoding='utf-8')
    compact = {k: design[k] for k in ['is_ready','decision','blocker_count','affected_date_count','recoverable_date_count','blocked_date_count','surviving_control_date_count','stage02_authority_verified_count','bulk_execution_performed','historical_checkpoints_modified','recommended_next_gate']}
    compact['design_artifact'] = str((OUT/'recovery_design_v100.json').relative_to(ROOT)); compact['design_sha256'] = sha(OUT/'recovery_design_v100.json')
    term = ROOT/'artifacts/current_run/terminal_output'
    (term/'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v)}' for k,v in compact.items())+'\n',encoding='utf-8')
    (term/'errors.txt').write_text(json.dumps(blocked,indent=2)+'\n' if blocked else '',encoding='utf-8')
    (term/'run_console.txt').write_text(json.dumps(compact,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(compact))

if __name__ == '__main__': main()
