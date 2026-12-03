"""Refine only the new gate's budget: frozen partition counts and empty frames."""
from __future__ import annotations
import collections
import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as store

OUT = ROOT / 'artifacts/current_run/522_validate_lossless_full_chain_storage_amendment_v100'
DESIGN = ROOT / 'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
CP = ROOT / 'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'
GIB = 1024 ** 3


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def counts(selection):
    seven = selection['metadata']['07_SURFACE_ELIGIBILITY.COMPLETE.json']
    record = selection['historical_manifest_record']
    answer = {'construction.jsonl': seven['construction_count'], 'surface_valuation_eligible.jsonl': seven['valuation_eligible_count'], 'surface_non_valuatable.jsonl': seven['valid_non_valuatable_count'], 'valuation_stage08_12.jsonl': record['expected_stage12_row_count'], 'pareto_dispositions.jsonl': record['expected_stage13_total_disposition_count']}
    assert answer['construction.jsonl'] == answer['surface_valuation_eligible.jsonl'] + answer['surface_non_valuatable.jsonl']
    assert answer['surface_valuation_eligible.jsonl'] == record['expected_stage12_candidate_count']
    return answer


def main():
    result = load(OUT / 'result_v100.json')
    assert result['validated_date_count'] == 8 and result['protected_authorities_unchanged']
    assert not result['bulk_recovery_authorized']
    original_result = OUT / 'unrefined_validation_result_v100.json'
    assert not original_result.exists(), 'Preserve completed refinement; do not overwrite'
    shutil.copyfile(OUT / 'result_v100.json', original_result)
    shutil.copyfile(OUT / 'conservative_storage_budget_v100.json', OUT / 'unrefined_storage_budget_v100.json')
    raw_samples = load(OUT / 'representative_physical_sizes_pre_cleanup_v100.json')
    measurements = load(OUT / 'artifact_class_compression_inventory_v100.json')
    by_class = collections.defaultdict(list)
    for record in measurements:
        by_class[record['artifact_class']].append(record)
    distributions = {}
    for name, records in by_class.items():
        nonempty = [r['stored_bytes'] / r['raw_bytes'] for r in records if r['raw_bytes']]
        empty = [r['stored_bytes'] for r in records if not r['raw_bytes']]
        distributions[name] = {'sample_count': len(records), 'nonempty_count': len(nonempty), 'empty_count': len(empty), 'min': min(nonempty) if nonempty else None, 'median': statistics.median(nonempty) if nonempty else None, 'max': max(nonempty) if nonempty else None, 'empty_frame_max_bytes': max(empty, default=0)}
    manifest = {x['decision_date']: x for x in (json.loads(l) for l in (DESIGN / 'bulk_recovery_manifest_v100.jsonl').read_text().splitlines())}
    max_unit_bytes = collections.defaultdict(float)
    for sample in raw_samples:
        date = sample['date']
        seven = load(CP / date / '07_SURFACE_ELIGIBILITY.COMPLETE.json')
        entry = manifest[date]
        sample_counts = {'construction.jsonl': seven['construction_count'], 'surface_valuation_eligible.jsonl': seven['valuation_eligible_count'], 'surface_non_valuatable.jsonl': seven['valid_non_valuatable_count'], 'valuation_stage08_12.jsonl': entry['expected_stage12_oracle']['row_count'], 'pareto_dispositions.jsonl': entry['expected_stage13_oracle']['full_disposition_count']}
        for name, size in sample['sizes'].items():
            divisor = sample_counts.get(name, 1)
            if divisor:
                max_unit_bytes[name] = max(max_unit_bytes[name], size / divisor)
            else:
                assert size == 0
    raw_projected, encoded_projected, per_date = collections.Counter(), collections.Counter(), []
    with (DESIGN / 'frozen_reconstruction_call_inputs_v100.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            selection = json.loads(line)
            population = counts(selection)
            raw, encoded = {}, {}
            for name, unit_size in max_unit_bytes.items():
                raw[name] = math.ceil(unit_size * population.get(name, 1) * 1.25)
                # Keep small JSON at raw-sized budgets. Nonempty JSONL ratios
                # receive2x measured-max allowance. Empty-frame overhead stays
                # additive; it is never multiplied into large nonempty files.
                ratio = distributions[name]['max']
                encoded[name] = math.ceil(raw[name] * min(1, 2 * ratio)) if name.endswith('.jsonl') and ratio is not None else raw[name]
            #64KiB per date for archive/frame/container overhead, independently
            # of the1GiB receipt/log envelope. Large safety margin over13B empty frame.
            encoded_total = sum(encoded.values()) + 65536
            raw_projected.update(raw)
            encoded_projected.update(encoded)
            per_date.append({'decision_date': selection['decision_date'], 'raw_payload_budget_bytes': sum(raw.values()), 'compressed_payload_budget_bytes': encoded_total, 'stage07_eligible_count': population['surface_valuation_eligible.jsonl'], 'stage07_nonvaluatable_count': population['surface_non_valuatable.jsonl']})
    assert len(per_date) == 1254
    available = shutil.disk_usage(ROOT).free / GIB
    projected_payload = sum(x['compressed_payload_budget_bytes'] for x in per_date) / GIB
    retained = projected_payload + 1.0
    # A strictly metered proposed lifecycle admits at most4GiB two-pass raw,
    #2GiB decoded-reader scratch,1GiB compressed staging for the single active
    # date. Keep one complete stopped4GiB failed attempt, separately reserved.
    transient, failure_hold = 7.0, 4.0
    required = retained + transient + failure_hold + 70 + 5
    assert max(x['raw_payload_budget_bytes'] for x in per_date) <= 2 * GIB, 'Planned2GiB decode envelope too small'
    assert max(x['compressed_payload_budget_bytes'] for x in per_date) <= GIB, 'Planned1GiB staging envelope too small'
    blockers = [{'code': 'WHOLE_RUN_COMPRESSED_SIZE_ENVELOPE_UNPROVEN', 'detail': 'Eight exact controls and doubled per-class maxima support this conservative scheduling projection. They do not prove each of1254 absent outputs fits the declared archive allowance. Byte caps guarantee stop-before-overrun, not completion. No bulk authority.'}]
    if required > available:
        blockers.append({'code': 'CONSERVATIVE_STORAGE_PROJECTION_EXCEEDS_AVAILABLE', 'required_gib': required, 'available_gib': available, 'shortfall_gib': required - available})
    budget = {'per_artifact_raw_projection_gib': {k:v/GIB for k,v in raw_projected.items()}, 'per_artifact_encoded_projection_gib': {k:v/GIB for k,v in encoded_projected.items()}, 'projected_final_payload_gib': projected_payload, 'extra_frame_container_allowance_gib': len(per_date)*65536/GIB, 'additional_evidence_budget_gib': 1, 'live_raw_two_pass_byte_cap_gib': 4, 'live_decoded_byte_cap_gib': 2, 'live_archive_staging_byte_cap_gib': 1, 'maximum_live_transient_gib': transient, 'one_stopped_failed_attempt_byte_cap_gib': failure_hold, 'hard_floor_gib': 70, 'reserve_gib': 5, 'required_free_gib': required, 'available_free_gib': available, 'sample_margin': '25% on measured per-population raw bytes;2x largest nonempty per-class encoded/raw ratio; JSON budgeted at raw size.', 'empty_file_rule': 'Zero raw bytes have no compression ratio. Reserve observed frame overhead additively and64KiB total frame allowance per date.', 'partition_rule': 'Frozen Stage07 eligible and nonvaluatable counts applied independently; sum exactly equals frozen Construction count.', 'whole_run_upper_bound_proven': False, 'existing_original_canary_evidence_and_new_validation_bundles_already_deducted_from_free_space': True, 'largest_projected_raw_single_date_gib': max(x['raw_payload_budget_bytes'] for x in per_date)/GIB, 'largest_projected_encoded_single_date_gib': max(x['compressed_payload_budget_bytes'] for x in per_date)/GIB, 'observed_validation_live_peak_gib': load(OUT/'conservative_storage_budget_v100.json')['observed_validation_live_peak_gib'], 'validated_namespace_hard_upper_bound_gib': 16}
    store.atomic_json(OUT / 'conservative_storage_budget_v100.json', budget)
    store.atomic_json(OUT / 'refined_per_date_storage_budget_v100.json', per_date)
    store.atomic_json(OUT / 'blockers_v100.json', blockers)
    result.update(compression_ratio_distribution=distributions, worst_case_compression_ratio=max(x['max'] for x in distributions.values() if x['max'] is not None), worst_jsonl_payload_compression_ratio=max(x['max'] for k,x in distributions.items() if k.endswith('.jsonl') and x['max'] is not None), projected_final_retained_gib=retained, projected_peak_additional_gib=retained+transient+failure_hold, required_free_space_gib=required, available_free_space_gib=available, blocker_count=len(blockers), empty_compression_ratio_excluded=True, stage07_partition_count_budget_corrected=True, minimum_additional_storage_for_conservative_projection_gib=max(0,required-available), capacity_proven_for_complete1254_date_universe=False)
    store.atomic_json(OUT / 'result_v100.json', result)
    for source in (Path(__file__), ROOT/'tools/workflow/historical_replay/lossless_full_chain_storage_v100.py', ROOT/'tools/workflow/historical_replay/design_and_validate_lossless_full_chain_storage_lifecycle_amendment_v100.py', ROOT/'tools/workflow/historical_replay/validate_lossless_storage_reconstruction_worker_v100.py'):
        compile(source.read_text(), str(source), 'exec')
    summary = f'''# Lossless full-chain lifecycle amendment validation v100

Eight representative dates cover both frozen groups, earliest/first producer transitions, the2022 surviving authority control, mid-period2024-02-15, the2025-08-15 representation exception, the2025-08-19 generic Forecast exception, and maximum-volume2026-08-21. Six accepted exact two-pass canaries are reused; only the two explicitly selected new dates were reconstructed, each twice, with unchanged accepted core/producers/configuration/oracles.

All8 Stage12/13 raw oracle checks and replay checks passed. Every primary retained class was compressed, decoded byte-identically and compared through unchanged plain-file JSON/JSONL readers. Stage14 current-owner kernel output on raw and decoded Construction/Pareto matched each other AND the exact historical Stage14 serialization SHA. No downstream replay/checkpoint or candidate publication was executed.

Each date's reader evidence is inside the fsynced immutable acceptance receipt before atomic target-local directory rename and checkpoint commit. Every scratch file required a matching durable raw archive hash or an explicitly verified source/replay duplicate reference. New decoded/fresh successful scratch was removed only after those proofs. Old canaries,14 accepted recovery outputs, the real failed initial2024 attempt, canonical data, historical checkpoints/candidates and workflow pointers remain unchanged.

Negative controls cover incomplete publication, cleanup before publication/checkpoint, orphan promotion adoption, idempotent resume, immutable generation overwrite, wrong date/manifest, corruption, unexpected scratch, protected/reparse cleanup boundaries,75GiB reserve exhaustion, and fresh authorized retry retaining both failed and previously accepted generations. Full before/after protected hashes were checked; see protected_authority_final_verification_v100.json.

Refined capacity arithmetic: {retained:.6f}GiB projected retained payload+evidence +7GiB live date envelope +4GiB preserved failed attempt +70GiB floor +5GiB reserve = {required:.6f}GiB required free. Actual available: {available:.6f}GiB. Existing canary/validation bytes are already deducted. Largest projected raw date: {budget['largest_projected_raw_single_date_gib']:.6f}GiB; encoded date: {budget['largest_projected_encoded_single_date_gib']:.6f}GiB. These are projections, not guaranteed missing-output size bounds.

The budget uses exact frozen Stage07 partition populations; an empty file contributes its archive frame bytes rather than an undefined ratio. Every nonempty class uses its observed maximum ratio with2x allowance, atop25% raw-size margin; small JSON remains raw-sized. The unrefined preliminary calculation is preserved separately. Whole-universe compression capacity remains unproven, so is_ready:false and bulk_recovery_authorized:false. Safe byte admission protects the disk if an estimate fails; it does not prove that all1254 dates can finish within available capacity.

Existing consumers are unchanged. The additive resolver materializes a verified original-name raw file into explicit bounded scratch before calling them; raw and stored SHA roles are separate, and serialized historical provenance labels remain bound to the original authority. Future integration must explicitly wire the resolver and enforced aggregate4/2/1GiB date budgets; no silent .zst path substitution is authorized. Receipt/log budget growth and failed attempts stop rather than deleting evidence or lowering disk policy.

Specific blockers: {json.dumps(blockers,sort_keys=True)}

Recommended next gate: ESTABLISH_FROZEN_WHOLE_RUN_LOSSLESS_STORAGE_CAPACITY_ENVELOPE_V100. Reconcile only encoded-size guarantees/capacity admission; do not rerun historical stages or authorize bulk on sample ratios. No recommended gate executed; no commit.
'''
    (OUT / 'validation_report_v100.md').write_text(summary, encoding='utf-8')
    pkg = load(OUT / 'package_manifest_v100.json')
    pkg['source_hashes'][str(Path(__file__).relative_to(ROOT)).replace('\\','/')] = store.sha(__file__)
    pkg['files'] = {str(p.relative_to(ROOT)).replace('\\','/'):store.sha(p) for p in OUT.rglob('*') if p.is_file() and p.name!='package_manifest_v100.json'}
    pkg.pop('package_sha256')
    pkg['package_sha256'] = hashlib.sha256(json.dumps(pkg,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    store.atomic_json(OUT / 'package_manifest_v100.json', pkg)
    terminal = ROOT / 'artifacts/current_run/terminal_output'
    compact='\n'.join(f'{k}: {json.dumps(v,sort_keys=True)}' for k,v in result.items())+'\npackage_sha256: '+pkg['package_sha256']+'\n'
    (terminal / 'compact_result.txt').write_text(compact,encoding='utf-8')
    (terminal / 'errors.txt').write_text('\n'.join(x['code']+': '+x.get('detail',json.dumps(x)) for x in blockers)+'\n',encoding='utf-8')
    (terminal / 'run_console.txt').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='compression_ratio_distribution'},sort_keys=True,indent=2))
    print('package_sha256',pkg['package_sha256'])


if __name__ == '__main__':
    main()
