"""Bounded storage audit; no historical producer imports, execution, or deletion."""
from __future__ import annotations

import collections
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys

sys.dont_write_bytecode = True
import zstandard as zstd

ROOT = Path(__file__).resolve().parents[3]
DESIGN = ROOT / 'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
CANARY = ROOT / 'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
OUT = ROOT / 'artifacts/current_run/521_investigate_bulk_recovery_storage_lifecycle_v100'
TERMINAL = ROOT / 'artifacts/current_run/terminal_output'
GIB = 1024 ** 3
CHUNK = 1024 ** 2
SAMPLE_DATE = '2025-08-19'
TERMINAL_NAMES = ('compact_result.txt', 'errors.txt', 'run_console.txt')


def relative(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while chunk := stream.read(CHUNK):
            value.update(chunk)
    return value.hexdigest()


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def rows(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if line.strip()]


def write(name, value):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def guard(event, args):
    if event in ('os.remove', 'os.rmdir', 'os.rename', 'os.link', 'os.symlink', 'subprocess.Popen', 'os.system') or event.startswith('socket.'):
        raise RuntimeError('Audit prohibits deletion, movement, subprocesses and network: ' + event)
    if event == 'open' and not isinstance(args[0], int):
        mode, flags = args[1], args[2]
        changing = (isinstance(mode, str) and any(c in mode for c in 'wax+')) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
        if changing:
            path = Path(args[0]).resolve()
            if not path.is_relative_to(OUT) and path not in {TERMINAL / n for n in TERMINAL_NAMES}:
                raise RuntimeError('Audit write outside new evidence namespace: ' + str(path))
    if event == 'os.mkdir' and not Path(args[0]).resolve().is_relative_to(OUT):
        raise RuntimeError('Audit directory outside new evidence namespace')


def main():
    assert not OUT.exists(), 'Preserve existing audit evidence; use a new version instead.'
    available = shutil.disk_usage(ROOT).free / GIB
    assert available > 75 + 2, 'Bounded audit headroom unavailable.'
    sys.addaudithook(guard)
    OUT.mkdir()
    for name in TERMINAL_NAMES:
        (OUT / ('predecessor_' + name)).write_bytes((TERMINAL / name).read_bytes())
    predecessor = load(DESIGN / 'result_v100.json')
    assert predecessor['decision'] == 'BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100_DESIGN_ACCEPTED'
    assert predecessor['is_ready'] and predecessor['blocker_count'] == 0
    package = load(DESIGN / 'package_manifest_v100.json')
    expected_package = 'e6ad4d48022e9504ab6e52c034595acccce1d5502f430dbc6af4819b74f13346'
    package_body = dict(package)
    assert package_body.pop('package_sha256') == expected_package
    assert hashlib.sha256(json.dumps(package_body, sort_keys=True, separators=(',', ':')).encode()).hexdigest() == expected_package
    for name, expected in package['files'].items():
        assert digest(ROOT / name) == expected, name
    assert digest(ROOT / package['design_runner']['path']) == package['design_runner']['sha256']
    assert digest(DESIGN / 'bulk_recovery_manifest_v100.jsonl') == '4f0ad1185ac659e45e7648fec7887101dde68b4045a2af8cb49624e234732f8c'
    resource = load(DESIGN / 'resource_protection_and_storage_inventory_v100.json')
    design = load(DESIGN / 'bulk_recovery_execution_design_v100.json')
    estimates = rows(DESIGN / 'per_date_storage_projection_v100.jsonl')
    assert len(estimates) == 1254 and design['max_worker_count'] == 1
    protected = load(DESIGN / 'protected_authority_hashes_v100.json')
    assert protected['before'] == protected['after'] and len(protected['before']) == 11640
    physical_inputs = load(DESIGN / 'required_physical_input_sha_inventory_v100.json')
    workflow_paths = [ROOT / 'workflow/current' / n for n in ('workflow_ledger.md', 'workflow_contract.json', 'signalforge_current_workflow.json', 'signalforge_current_stage_status.json', 'signalforge_current_provenance_manifest.json', 'CURRENT_WORKFLOW.lock.json')]
    source_paths = [ROOT / p for p in (
        'tools/workflow/historical_replay/design_bulk_stage02_to_stage13_historical_recovery_v100.py',
        'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py',
        'tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py',
        'src/signalforge/runtime/historical_replay/stage14_binding_core_v100.py',
        'src/signalforge/runtime/historical_replay/single_date_pareto_retention_adapter_v100.py',
        'tools/workflow/historical_replay/convert_stage02_canonical_authority_lossless_v100.py')]
    protected_paths = {ROOT / p for p in set(protected['before']) | set(physical_inputs)} | set(DESIGN.rglob('*'))
    protected_paths = {p for p in protected_paths if p.is_file()}
    stat_before = {relative(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in protected_paths}
    hash_before = {relative(p): digest(p) for p in workflow_paths + source_paths + [DESIGN / 'result_v100.json', DESIGN / 'package_manifest_v100.json']}
    totals = collections.Counter()
    for item in estimates:
        assert sum(item['projected_bytes_by_artifact'].values()) == item['projected_permanent_raw_bytes']
        totals.update(item['projected_bytes_by_artifact'])
    permanent = sum(totals.values()) / GIB
    staging = max(x['projected_two_pass_staging_peak_bytes'] for x in estimates) / GIB
    assert abs(permanent + staging + 75 - resource['projected_launch_requirement_gib']) < 1e-10
    measured = sum(sum(v for k, v in sizes.items() if not k.startswith('historical_option_chain')) for sizes in resource['canary_observed_file_sizes'].values()) / GIB
    observed_actual = {}
    for date, sizes in resource['canary_observed_file_sizes'].items():
        observed_actual[date] = {n: (CANARY / 'replay_1' / date / n).stat().st_size for n in sizes}
        assert observed_actual[date] == sizes
    reusable = load(DESIGN / 'accepted_stage13_reuse_inventory_v100.json')
    downstream = []
    for item in reusable:
        marker = load(Path(ROOT / item['stage12_path']).parent / '14_CANDIDATE_SOURCE_BINDING.COMPLETE.json')
        construction = Path(marker['stage06_construction_path'])
        downstream.append({'decision_date': item['decision_date'], 'construction_path': relative(construction), 'exists': construction.is_file(), 'expected_raw_sha256': marker['stage06_construction_sha256'], 'hash_reverification_required_before_stage14': True})
    assert all(x['exists'] for x in downstream)
    write('existing_stage14_dependency_references_v100.json', downstream)
    print('Verified accepted520 package, counts and exact storage arithmetic; no engines loaded.', flush=True)

    sample = CANARY / 'replay_1' / SAMPLE_DATE
    accepted_checks = next(x for x in load(CANARY / 'deterministic_replay_checks_v102.json') if x['decision_date'] == SAMPLE_DATE)
    probes = {}
    for name in sorted(totals):
        if not name.endswith('.jsonl'):
            continue
        source = sample / name
        output = OUT / 'compression_probe' / (name + '.zst')
        output.parent.mkdir(exist_ok=True)
        source_hash = digest(source)
        assert source_hash == accepted_checks['payload_file_sha256_replay1'][name]
        with source.open('rb') as stream, output.open('xb') as destination:
            zstd.ZstdCompressor(level=3).copy_stream(stream, destination, read_size=CHUNK, write_size=CHUNK)
            destination.flush()
            os.fsync(destination.fileno())
        decoded_hash = hashlib.sha256()
        decoded_size = 0
        with output.open('rb') as stream, zstd.ZstdDecompressor().stream_reader(stream) as decoded:
            while chunk := decoded.read(CHUNK):
                decoded_hash.update(chunk)
                decoded_size += len(chunk)
        assert source_hash == decoded_hash.hexdigest() == digest(source)
        assert decoded_size == source.stat().st_size
        probes[name] = {'source': relative(source), 'probe': relative(output), 'raw_bytes': decoded_size, 'stored_bytes': output.stat().st_size, 'raw_sha256': source_hash, 'stored_sha256': digest(output), 'decoded_sha256': decoded_hash.hexdigest(), 'exact_raw_byte_parity': True, 'stored_to_raw_ratio': output.stat().st_size / decoded_size}
        print('Compression round-trip verified: ' + name, flush=True)
    write('lossless_compression_probe_v100.json', {'date': SAMPLE_DATE, 'codec': 'zstandard', 'codec_version': zstd.__version__, 'level': 3, 'historical_producers_executed': 0, 'scope': 'One existing accepted canary date; compression ratios are not whole-universe upper bounds.', 'artifacts': probes})
    compressed_by_file = {name: math.ceil(value * (min(1, probes[name]['stored_to_raw_ratio'] * 1.25) if name in probes else 1)) / GIB for name, value in totals.items()}
    compressed = sum(compressed_by_file.values())
    metadata_names = [n for n in totals if n.endswith('.json')]
    hybrid_names = ['construction.jsonl', 'valuation_stage08_12.jsonl', 'pareto_dispositions.jsonl'] + metadata_names
    hybrid = sum(totals[n] for n in hybrid_names) / GIB
    compressed_hybrid = sum(compressed_by_file[n] for n in hybrid_names)
    metadata = sum(totals[n] for n in metadata_names) / GIB
    # Proposed, additive bounded reserves. Existing v100 estimates already contain 25%.
    evidence_budget = 1.0
    failure_hold_budget = staging  # one stopped failed attempt; no unlimited automatic retries
    compressed_live_budget = 2 * staging  # deliberately conservative raw+archive/restore overlap
    full_raw_requirement = permanent + staging + 75
    hybrid_requirement = hybrid + staging + evidence_budget + failure_hold_budget + 75
    compressed_requirement = compressed + compressed_live_budget + evidence_budget + failure_hold_budget + 75
    compressed_hybrid_requirement = compressed_hybrid + compressed_live_budget + evidence_budget + failure_hold_budget + 75
    capacity = available - 75 - compressed_live_budget - evidence_budget - failure_hold_budget
    models = []
    for name, final, live, required, status in (
        ('A_CURRENT_FULL_RAW_RETENTION', permanent, staging, full_raw_requirement, 'Accepted v100; remains blocked on current storage.'),
        ('B_SEQUENTIAL_INTERMEDIATE_CLEANUP_RAW', hybrid, staging + failure_hold_budget, hybrid_requirement, 'Prospective only; deletion/retention obligations need amendment. Does not fit even if approved.'),
        ('C_SEQUENTIAL_LOSSLESS_FULL_CHAIN', compressed, compressed_live_budget + failure_hold_budget, compressed_requirement, 'Exact round trip proven for one sample. Whole-run size and compressed-consumer integration remain unvalidated.'),
        ('D_HYBRID_RAW_STAGE06_12_13_AND_RECEIPTS', hybrid, staging + failure_hold_budget, hybrid_requirement, 'Same raw payload floor as B; saving Stage07 evidence needs explicit approval, not authorized by current design.'),
        ('D_OPTIONAL_COMPRESSED_HYBRID', compressed_hybrid, compressed_live_budget + failure_hold_budget, compressed_hybrid_requirement, 'Conditional estimate only; combines compression integration and evidence retention amendment risks.'),
    ):
        models.append({'architecture': name, 'final_retained_gib': final, 'additional_persistent_evidence_budget_gib': 0 if name.startswith('A_') else evidence_budget, 'peak_transient_and_failed_attempt_hold_gib': live, 'peak_additional_gib': final + live + (0 if name.startswith('A_') else evidence_budget), 'floor_gib': 70, 'reserve_gib': 5, 'minimum_launch_free_gib': required, 'estimated_capacity_shortfall_gib': max(0, required - available), 'fits_numerically': required <= available, 'storage_size_is_guaranteed_upper_bound': False, 'status': status})
    breakdown = {
        'original_required_gib': full_raw_requirement, 'permanent_projection_gib': permanent, 'peak_two_pass_staging_gib': staging,
        'hard_floor_gib': 70, 'reserve_gib': 5, 'embedded_25_percent_permanent_safety_gib': permanent / 5,
        'raw_projection_before_embedded_margin_gib': permanent / 1.25,
        'per_artifact_projected_gib': {k: v / GIB for k, v in totals.items()},
        'protected_inventory_existing_gib': sum((ROOT / n).stat().st_size for n in protected['before']) / GIB,
        'required_input_inventory_existing_gib': sum((ROOT / n).stat().st_size for n in physical_inputs) / GIB,
        'existing_protected_and_input_union_gib': sum(p.stat().st_size for p in {ROOT / n for n in set(protected['before']) | set(physical_inputs)}) / GIB,
        'existing_design_metadata_gib': sum(p.stat().st_size for p in DESIGN.rglob('*') if p.is_file()) / GIB,
        'existing_six_date_first_pass_measured_retained_gib': measured,
        'measurement_definition': 'Logical file byte sizes divided by 2^30, not NTFS allocated clusters. Six accepted first-pass canary bundles excluding copied Stage02; existing protected/input inventories overlap and must not be added together.',
        'estimator_classification': 'Measured six-date file sizes -> independent per-filename maximum byte ratios -> frozen per-date counts -> 25% margin -> summed retained first-pass files. Only max(two-pass date scratch), not sum(all scratch), is added.',
        'publication_extra_copy_gib': 0, 'publication_reason': 'Same-volume directory rename changes namespace without duplicating bytes. Cross-volume transfer requires target-local staging and separate per-volume guards.',
        'manifest_log_omission': 'Projected .json files cover sampled per-date results, not all future ledger generations or logs. Original scratch includes fixed64MiB, but no independent cumulative receipt/log allocation. Proposed explicit1GiB persistent evidence budget, metered and stop-on-overrun; not a license to discard logs.',
        'staging_overlap_note': 'Full cumulative first-pass projection includes the active date while peak two-pass scratch also includes it; at most one estimated date is double counted. This conservatism is <2GiB, not the source of the 1TiB requirement.',
        'compression_sample_extrapolation_gib': compressed_by_file,
    }
    write('storage_breakdown_v100.json', breakdown)
    write('storage_category_lifecycle_matrix_v100.json', category_matrix(breakdown, physical_inputs))
    write('architecture_comparison_v100.json', {'models': models, 'compressed_full_chain_budget_available_gib': capacity, 'maximum_aggregate_stored_to_original_projected_raw_ratio_for_current_disk': capacity / permanent, '25_percent_compression_uncertainty_margin_added_to_sample_ratios': True, 'full_run_capacity_proven': False, 'minimum_additional_storage_under_accepted_design_gib': max(0, full_raw_requirement - available), 'additional_storage_under_potential_compressed_design_not_proven': True})
    lifecycle = [
        ('immutable_sources_and_oracles', 'Historical source/canonical inputs, original checkpoints/markers,514 snapshots and bindings,505/519 accepted evidence,520 design', 'Stages02-13, audits, deterministic retries and later continuation', 'Authoritative; permanently available; never delete or relocate in this gate. Hash-bind physical and logical representation. Existing bytes already reduce disk.free.'),
        ('copied_stage02', 'Stage02 working copy -> Construction/Valuation', 'Stage06 and Stage08-12; later replay reads original immutable source', 'Temporary duplicate; raw SHA and original source must remain verified. Current design allows removal only after exact comparisons; never delete original partition.'),
        ('state_diagnostic_and_metadata', 'Stage03 and per-stage execution receipts -> acceptance/checkpoint/audit', 'No replacement State producer; verifies historical input authority', 'Small permanent audit evidence. Retain producer/configuration/input hashes, counters, raw hashes and paths; not disposable.'),
        ('forecast_and_corrected_forecast', 'Stage04 exact reuse / Stage08 deterministic binding -> Opportunity/Valuation', 'Stages05/06/08-12; original Forecast authority required for retries', 'Reused or reproducible byte copies, currently retained. Compression safe on decoded parity. Prospective reference-only reduction requires provenance/read-path amendment.'),
        ('opportunity', 'Stage05 -> Stage06 Construction', 'Bounded Construction and chain provenance', 'Deterministically rematerialized with frozen inputs; currently first-pass permanent evidence. Only future amendment may classify scratch after full input/producer/raw-hash receipts and audit obligations are approved.'),
        ('construction', 'Stage06 -> Stage07 and Stage14', 'Stage14 bind_candidate_rows joins full Construction by candidate_key; Stage13 does not contain the leg payload', 'Must remain physically accessible as exact raw bytes or verified lossless archive; never retain Stage13 alone or trim Construction to a different SHA. Preserve for downstream and audits.'),
        ('stage07_eligible', 'Stage07 -> Stage08-12', 'Defines eligible candidate set; candidate identity/parity audit; historical eligible-output SHA', 'Currently permanent; reproducible from Construction+frozen surface. Hash-only retention does not automatically satisfy accepted audit obligations. Raw deletion requires amended evidence contract; full lossless retention avoids that loss.'),
        ('stage07_nonvaluatable', 'Stage07 -> disposition audit / exact oracle comparison', 'No direct Stage12/14 numerical consumer; full population partition/audit still required', 'Currently permanent; exact oracle SHA required; not disposable under520. Can archive losslessly. Prospective non-retention requires deterministic partition reproduction and durable validated receipts, approved separately.'),
        ('valuation_bindings', 'Stage08 corrected Forecast/surface and Stage10 multiplier slice -> valuation', 'Stage08-12 exact input provenance and deterministic retry', 'Reproducible frozen slices, currently permanent; preserve all via lossless compression recommendation. No separate independent Stage09/11 file streams: combined valuation adapter produces final Stage12 output.'),
        ('stage12_valuation', 'Stage08-12 -> Stage13', 'Exact full valuation row/key/order/raw-byte SHA oracle and replay/audit', 'Permanent full output; includes all historical valuation rows, not a reduced aggregation. Lossless archive with exact decoded raw SHA acceptable only after separate reader/lifecycle validation.'),
        ('stage13_dispositions', 'Stage13 -> Stage14', 'Stage14 filters RETAINED; audit compares full historical disposition SHA including dominated rows', 'Permanent FULL output, not only retained candidates. Exact raw-byte parity required. Lossless archive must decode identically; filtering/reformatting changes oracle.'),
        ('replay2_and_successful_attempt_scratch', 'Second isolated replay -> deterministic comparison', 'Acceptance equality of every payload, independent of archive codec', 'Current design permits removal only after comparisons and receipts prove first-pass payload retention. In compressed proposal also require stored+decoded raw SHA validation, durable accepted publication and ledger checkpoint. Never delete existing canary replay2.'),
        ('ledger_manifests_logs', 'Controller/worker -> restart, audits and completion', 'COMPLETE_ACCEPTED requires validated bundle+receipt+ledger generation; existence alone insufficient', 'Permanent evidence. Compact periodic ledger snapshots only with complete journal/receipts; no unbounded duplicated payloads embedded in logs. Original template is not an executed recovery ledger.'),
        ('failed_or_orphaned_attempt', 'Interrupted worker/publication -> explicit reconciliation gate', 'Resume, failure evidence and retry authorization', 'Preserve failed payloads; no automatic deletion/retry. Quarantine one bounded failed attempt and stop. More retained failures require additional reserved capacity and explicit authorization; never assume unlimited attempts fit.'),
    ]
    write('artifact_lifecycle_v100.json', {'all_jsonl_can_be_losslessly_encoded': True, 'consumer_read_paths_currently_accept_all_proposed_archives': False, 'current_design_modified': False, 'types': [{'artifact_type': a, 'producer_and_immediate_consumer': b, 'downstream_and_audit_dependency': c, 'lifetime_status_and_disposal_contract': d} for a,b,c,d in lifecycle]})
    # Reverify exact package/source/workflow hashes and inventory metadata without a broad historical re-audit.
    for name, expected in package['files'].items():
        assert digest(ROOT / name) == expected
    assert hash_before == {name: digest(ROOT / name) for name in hash_before}
    assert stat_before == {name: ((ROOT / name).stat().st_size, (ROOT / name).stat().st_mtime_ns) for name in stat_before}
    write('preservation_receipt_v100.json', {'existing_file_inventory_count': len(stat_before), 'existing_stat_inventory_unchanged': True, 'hash_verified_paths': hash_before, 'accepted520_package_verified_before_and_after': True, 'write_guard': 'Only this new audit directory and exact terminal txt trio; deletion/rename/subprocess/network prohibited.', 'full_11640_authority_hash_audit_reexecuted': False, 'prior_full_authority_verification_evidence_preserved': True, 'workflow_reconciliation': 'Later accepted520 terminal evidence/user predecessor supersedes older workflow/current501 pointers for this investigation; neither source was overwritten.'})
    result = {
        'is_ready': True, 'readiness_scope': 'Bounded investigation complete; no bulk launch or design amendment authorized.',
        'decision': 'BULK_RECOVERY_STORAGE_LIFECYCLE_INVESTIGATION_COMPLETE_AMENDMENT_VALIDATION_REQUIRED', 'blocker_count': 0,
        'current_available_gib': available, 'original_projected_required_gib': full_raw_requirement,
        'measured_retained_gib': measured, 'estimated_intermediate_gib': sum(totals[n] for n in totals if n not in ['valuation_stage08_12.jsonl','pareto_dispositions.jsonl'] and not n.endswith('.json')) / GIB,
        'estimated_temporary_gib': staging, 'peak_additional_gib': compressed + compressed_live_budget + failure_hold_budget + evidence_budget,
        'final_retained_gib': compressed + evidence_budget, 'footprint_scope': 'Recommended compressed full-chain projection; one-date ratios plus25% uncertainty, not guaranteed whole-run capacity.',
        'minimum_additional_storage_gib': max(0, full_raw_requirement - available), 'minimum_additional_storage_scope': 'Accepted unchanged raw design; compressed whole-run minimum remains unproven, numerical sample projection suggests zero.',
        'conditional_compressed_minimum_launch_free_gib': compressed_requirement, 'conditional_compressed_minimum_additional_storage_gib': max(0, compressed_requirement - available),
        'recommended_architecture': 'SEQUENTIAL_PER_DATE_LOSSLESS_FULL_CHAIN_RETENTION_WITH_VERIFIED_RAW_HASHES',
        'recovery_semantics_preserved': True, 'historical_parity_contract_preserved': True, 'stage14_readiness_preserved': True,
        'stage14_readiness_scope': 'Required Construction+full Stage13 content preserved; archive resolver/read-path and 14 existing Construction hashes require future validation before Stage14 readiness declaration.',
        'deterministic_replay_preserved': True, 'protected_authorities_unchanged': True,
        'full_run_storage_feasibility_proven': False, 'current_storage_launch_preflight_passed': False,
        'lossless_sample_artifact_count': len(probes), 'lossless_sample_all_exact_raw_sha_parities': True,
        'affected_checkpoint_count': 1268, 'stage13_only_reuse_count': 14, 'stage02_to_stage13_reconstruction_count': 1254,
        'historical_checkpoint_modified': False, 'canonical_files_changed': False, 'historical_candidate_files_changed': False,
        'production_files_changed': False, 'research_files_changed': False, 'performance_recomputed': False,
        'stage14_or_later_executed': False, 'bulk_recovery_executed': False, 'existing_evidence_deleted': False, 'accepted_design_modified': False, 'committed': False,
        'another_lifecycle_canary_required': True,
        'recommended_next_gate': 'DESIGN_AND_VALIDATE_LOSSLESS_FULL_CHAIN_STORAGE_LIFECYCLE_AMENDMENT_V100', 'recommended_next_gate_executed': False,
        'artifact_path': relative(OUT),
    }
    write('result_v100.json', result)
    write_report(result, breakdown, models, compressed_requirement, hybrid_requirement, capacity)
    compile(Path(__file__).read_text(encoding='utf-8'), str(Path(__file__)), 'exec')
    owned = {relative(p): digest(p) for p in OUT.rglob('*') if p.is_file()}
    pkg = {'gate': 'INVESTIGATE_BULK_RECOVERY_STORAGE_LIFECYCLE_V100', 'accepted_predecessor_package_sha256': expected_package, 'runner': {'path': relative(__file__), 'sha256': digest(__file__)}, 'files': owned}
    pkg['package_sha256'] = hashlib.sha256(json.dumps(pkg, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    write('package_manifest_v100.json', pkg)
    compact = '\n'.join(f'{k}: {str(v).lower() if isinstance(v,bool) else v}' for k,v in result.items()) + '\npackage_sha256: ' + pkg['package_sha256'] + '\n'
    (TERMINAL / 'compact_result.txt').write_text(compact, encoding='utf-8')
    (TERMINAL / 'errors.txt').write_text('', encoding='utf-8')
    (TERMINAL / 'run_console.txt').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2, sort_keys=True), flush=True)


def write_report(result, breakdown, models, compressed_requirement, hybrid_requirement, capacity):
    lines = [
        '# Bounded recovery storage investigation v100', '',
        'The accepted design520 is unchanged. This report does not authorize reconstruction, deletion, compression of existing authorities, or downstream execution. Investigation readiness is separate from bulk-launch readiness.', '',
        '## Root cause and evidence', '',
        f"Exact original arithmetic: {breakdown['permanent_projection_gib']:.9f} GiB retained raw outputs + {breakdown['peak_two_pass_staging_gib']:.9f} GiB maximum one-date two-pass workspace +70 GiB floor +5 GiB reserve = {breakdown['original_required_gib']:.9f} GiB.", '',
        'The estimator sums retained first-pass outputs, not all-date scratch. Sequential execution already bounds scratch. Independent per-file maxima, repeated Stage06 payloads inside both Stage07 partitions, and25% embedded margin drive the retained total. Stage07 partitions are not additional source acquisition. No separate aggregation streams exist for Stages09/11.', '',
        f"The embedded25% allowance is {breakdown['embedded_25_percent_permanent_safety_gib']:.3f} GiB of the retained projection, not another addend. Raw pre-margin extrapolation is {breakdown['raw_projection_before_embedded_margin_gib']:.3f} GiB. This is an estimate derived from six canaries, not physical bulk output measurement.", '',
        '| Artifact | Projected retained GiB | Basis |', '|---|---:|---|',
    ]
    for name, value in breakdown['per_artifact_projected_gib'].items():
        lines.append(f'| {name} | {value:.6f} | Six-date measured bytes, maximum ratio, frozen counts,25% margin |')
    lines.extend([
        '', f"Measured existing six-date first-pass chain: {breakdown['existing_six_date_first_pass_measured_retained_gib']:.6f} GiB, excluding Stage02 work copies. Existing protected/input union: {breakdown['existing_protected_and_input_union_gib']:.6f} GiB. Existing520 metadata: {breakdown['existing_design_metadata_gib']:.6f} GiB. These are already allocated and not additional launch costs. Inventories overlap; no addition of their independent totals.", '',
        'Manifests, checkpoint receipts and logs have no independent whole-run allowance in520 beyond sampled JSON and64MiB live overhead. Add an explicit1GiB persistent evidence envelope with metering; stop rather than trim evidence if exceeded. No new provider data, duplicated historical oracles, or protective-authority relocation is needed.', '',
        'The full-run sum includes the active first-pass bundle while workspace includes it again; correcting this changes only one date, under2GiB. Same-volume atomic directory rename requires zero publication-copy bytes. If the controller copies instead, separately budget that copy. Retrying indefinitely without disposing failed evidence cannot have a finite storage guarantee; stop after one failure and preserve it.', '',
        '## Artifact dependency and retention contract', '',
        'See artifact_lifecycle_v100.json for every artifact type. All first-pass artifacts coexist permanently under520. Stage02 working copies and independent replay2 are temporary under the existing verified-duplicate cleanup contract. Only future work copies in the new run-specific namespace are eligible for cleanup; all existing evidence remains protected.', '',
        'Stage14 statically consumes Construction plus full Stage13 dispositions and filters RETAINED before exact candidate_key binding. Construction supplies full structure/leg payload. Stage12 remains exact valuation/audit/replay authority; full Stage13, including DOMINATED rows, is necessary for the historical raw-SHA oracle. The14 reusable dates have physical Construction references, whose hashes must be reverified before downstream continuation. No Stage14 code was called.', '',
        'Every retained JSONL can be archived losslessly while preserving original byte order, CRLF/LF, whitespace and provenance paths. Permanence applies to recoverable bytes, not raw physical encoding. Archives need immutable codec/version metadata, raw byte count/raw SHA and stored byte count/stored SHA; raw decoded SHA is the historical oracle. Current Stage13/14 plain-file readers cannot simply be pointed at .zst; resolve and decode to bounded fresh raw scratch without changing serialized historical lineage or production calls.', '',
        'Stage03 receipts and all binding/parity/configuration manifests remain permanent. Construction, Stage12 and Stage13 remain permanently accessible. Stage05/07 and bound Stage08/10 inputs are reconstructable, but520 explicitly retains them: no existing accepted artifact is disposable. Hybrid hash-only retention requires separate proof/acceptance that consumers and audit obligations are satisfied; this investigation does not provide disposal authority.', '',
        '## Architecture comparison', '',
        '| Architecture | Payload retained GiB | Peak additional GiB including evidence/failed hold | Minimum launch free GiB | Validation status |', '|---|---:|---:|---:|---|',
    ])
    for model in models:
        lines.append(f"| {model['architecture']} | {model['final_retained_gib']:.3f} | {model['peak_additional_gib']:.3f} | {model['minimum_launch_free_gib']:.3f} | {model['status']} |")
    lines.extend([
        '', 'A already uses sequential per-date workspaces and duplicate cleanup, but accumulates full accepted raw chains. B/D retain Construction, full Stage12/13 and all compact metadata as a conservative downstream core; physical intermediate removal is a future retention amendment. Their raw footprint exceeds available storage. C retains every first-pass byte and provides the safest evidence-preserving reduction. Compressed D saves more but adds audit-retention risk without a demonstrated need.', '',
        'Small batches with cleanup do not reduce persistent raw accumulation; batches can only increase workspace unless dates are processed one at a time. Preserve per-date COMPLETE_ACCEPTED receipts and restart proofs between batches. Compression does not alter deterministic producer replay: compare both raw replays against every historical oracle first, then verify archive decoding.', '',
        'Separate staging volume: move only reconstructable work copies, keep protected sources in place and guard both volumes. Removing3.467GiB workspace from C: cannot solve a~979GiB persistent raw deficit. External accepted-output storage can solve the raw deficit, but requires target-local staging and same-volume rename, durable hashes and per-volume disk checks; cross-volume moves are not atomic. Under unchanged raw policy an empty target needs at least1160.447GiB free before execution. An archive target needs the same conditional formula with measured/validated compressed budgets.', '',
        '## Peak-live formula and feasibility', '',
        'For free-space launch checking on each volume:', '',
        '`required_free = remaining_persistent_accepted_bytes + persistent_receipts/logs_budget + max_date(two_independent_raw_replays + archive/decoded_validation_overlap + publication_copy_if_any) + retained_failed_attempt_budget +70GiB +5GiB`', '',
        'All terms use upper scheduling budgets with explicit safety margins and live write guards. Existing persistent protected bytes are already deducted from disk.free; do not charge them twice. Physical total usage is existing protected/other files + new persistent accepted bytes + transient/failed overlaps. Rolling checkpoints reduce remaining projection, not total accepted evidence.', '',
        f"One-date archive ratios plus an extra25% ratio uncertainty margin applied to the original25%-inflated projections give conditional full-chain launch requirement {compressed_requirement:.3f}GiB. Conservative live overlap is twice the original staging budget; one stopped failed attempt reserves another staging budget; permanent evidence reserves1GiB. The current archive payload ceiling under these budgets is {capacity:.3f}GiB. This is numerical feasibility, not a guaranteed whole-universe size bound.", '',
        f"Current measured free space is {result['current_available_gib']:.6f}GiB (previous design snapshot181.030659GiB). Unchanged accepted design shortfall is {result['minimum_additional_storage_gib']:.6f}GiB. Raw hybrid requirement, even if separately accepted, is {hybrid_requirement:.3f}GiB. The compressed sample suggests no extra storage may be needed, but no unavoidable lower bound or zero-storage guarantee for all1254 dates is established. The most efficient architecture already accepted remains raw v100; its shortfall is the only currently actionable provisioning number.", '',
        '## Proposed bounded lifecycle (not executed)', '',
        '1. Verify frozen manifest/package, protected sources and ledger. Reserve remaining archives, largest date, one failure hold, explicit evidence budget and75GiB free. Start exactly one fresh isolated date process.',
        '2. Prepare that date only; execute the unchanged bound core twice into separate raw scratch locations; retain both until all raw historical oracles, identities, counters and every payload replay hash match.',
        '3. Stream first-pass files into target-local compressed staging. Verify stored SHA, decoded byte length and decoded SHA against the accepted raw oracles. Do not parse/reformat/filter during archiving. Record raw logical filename and physical archive locator separately.',
        '4. Write full input/producer/configuration/parity/replay/archive receipts. Flush/fsync payloads and receipt; verify protected hashes. Atomically rename target-local bundle to a fresh immutable generation; parent verifies archive/decoded raw hashes.',
        '5. Atomically persist COMPLETE_ACCEPTED ledger/checkpoint with receipt hash and generation. Reverify protected/publication hashes. On crash between promotion and ledger commit, preserve orphan and adopt only after full receipt verification.',
        '6. Only after durable acceptance remove new raw first-pass scratch, new replay2 duplicates, verified copied Stage02 input and decoded verification scratch under that exact .work/date/attempt root. The accepted archive remains permanent. Strict resolved-path/reparse-point guards prohibit deleting authorities, accepted directories or older attempts.',
        '7. Verify actual free space and75GiB policy; reconcile actual stored bytes against remaining compressed budget; publish progress and proceed. If a bound is exceeded, stop with evidence and immutable completed dates; no skip, auto retry, threshold reduction or accepted-file deletion.', '',
        'Never delete historical/canonical/checkpoint/candidate files;514/505/519/520 evidence; original source partitions/Forecast/surfaces; source snapshots/configuration bindings/oracles; accepted archives; ledger/receipt/hash evidence; or failed/orphan payloads without explicit bounded reconciliation authorization. Existing raw canaries are not part of prospective cleanup.', '',
        '## Amendment controls and risks', '',
        'Change only lifecycle storage encoding/locator receipts, bounded decode resolver and capacity estimator in a separately reviewed version. Keep frozen date universe, accepted core and every producer/configuration hash, raw SHA oracles, parity tests, isolation, atomic publication, checkpoint/resume, candidate identity and disk policy intact. Existing520 remains accepted unchanged.', '',
        'Risks: truncated/corrupt archives (stored and decoded raw SHA + exact sizes); wrong decoded lineage (separate logical authority/physical locator); orphaned publication (generation/receipt adoption); early scratch removal (durable COMPLETE + archive revalidation prerequisite); cross-volume non-atomic movement (target-local rename); read-only consumer mismatch (explicit bounded decode resolver tests); failed-attempt accumulation (first-failure stop and explicit extra retry capacity); optimistic ratios (capacity contract + per-write metering and stop-on-overrun). Repeated failures and unrelated disk writers are not covered by an unlimited finite guarantee.', '',
        'A separate bounded lifecycle canary is required: both accepted producer groups, large-date raw+archive overlap, every payload raw-byte round trip, candidate identity and exact Stage12/13 SHA, consumer loading from decoded scratch, crash-before/after-publication resume, missing/corrupt archive, reserve exhaustion, rejection of protected cleanup paths, unchanged authority hashes. No bulk launch follows automatically. More representative compression measurements and a validated whole-run archive budget are needed before claiming current storage can finish all dates.', '',
        'Recommended next gate: DESIGN_AND_VALIDATE_LOSSLESS_FULL_CHAIN_STORAGE_LIFECYCLE_AMENDMENT_V100. Do not execute it in this investigation. No commit.', '',
        'Detailed evidence: storage_breakdown_v100.json; architecture_comparison_v100.json; artifact_lifecycle_v100.json; lossless_compression_probe_v100.json; existing_stage14_dependency_references_v100.json; preservation_receipt_v100.json; result_v100.json.',
    ])
    text = '\n'.join(lines) + '\n'
    for old, new in (
        ('design520', 'design 520'), ('under520', 'under 520'), ('in520', 'in 520'),
        ('existing520', 'existing 520'), ('accepted520', 'accepted 520'),
        ('unchanged520', 'unchanged 520'), ('25%', '25%'),
        ('and25%', 'and 25%'), ('embedded25%', 'embedded 25%'),
        ('counts,25%', 'counts, 25%'), ('count,25%', 'count, 25%'),
        ('and64MiB', 'and 64 MiB'), ('explicit1GiB', 'explicit 1 GiB'),
        ('The14', 'The 14'), ('all1254', 'all 1254'), ('all1268', 'all 1268'),
        ('required14', 'required 14'), ('Removing3.467GiB', 'Removing 3.467 GiB'),
        ('a~979GiB', 'an approximately 979 GiB'), ('at least1160.447GiB', 'at least 1160.447 GiB'),
        ('another staging budget; permanent evidence reserves1GiB', 'another staging budget; permanent evidence reserves 1 GiB'),
        ('and75GiB', 'and 75 GiB'), ('against remaining compressed budget', 'against the remaining compressed budget'),
        ('+70 GiB', '+ 70 GiB'), ('+5 GiB', '+ 5 GiB'),
        ('+70GiB', '+ 70 GiB'), ('+5GiB', '+ 5 GiB'),
        ('policy;514/505/519/520', 'policy; 514/505/519/520'),
    ):
        text = text.replace(old, new)
    text += '\nDetailed category/coexistence/lifetime/disposal/estimator matrix: storage_category_lifecycle_matrix_v100.json.\n'
    (OUT / 'storage_footprint_report_v100.md').write_text(text, encoding='utf-8')


def category_matrix(breakdown, physical_inputs):
    """Nested categories are explicit so source/safety bytes cannot be double counted."""
    artifact = breakdown['per_artifact_projected_gib']
    stage02 = sum((ROOT / n).stat().st_size for n in physical_inputs if 'historical_option_chain' in n) / GIB
    metadata = sum(v for n, v in artifact.items() if n.endswith('.json'))
    entries = [
        ('protected_source_authority', breakdown['existing_protected_and_input_union_gib'], 0, 'Measured existing inventory union; includes reused Stage02 and physical input references.', 'Persistent and read-only throughout all dates.', 'Authoritative; never delete.', 'No', 'No deletion permitted', False),
        ('stage02_reused_inputs', stage02, 0, 'Measured existing Stage02 source partitions; subset of protected/input union.', 'Original persistent; per-date copies included in staging.', 'Authoritative original; duplicate scratch reproducible.', 'Only verified new working copies, not originals', 'Verified duplicate working copies removed under current design', False),
        ('stage03_to_stage11_payloads', sum(v for n,v in artifact.items() if n.endswith('.jsonl') and n not in ('valuation_stage08_12.jsonl','pareto_dispositions.jsonl')), sum(v for n,v in artifact.items() if n.endswith('.jsonl') and n not in ('valuation_stage08_12.jsonl','pareto_dispositions.jsonl')), 'Extrapolated six-date file maxima/frozen counts, including25% margin.', 'First-pass permanently coexists under520; Stage07 scratch consumed before Stage12.', 'Reconstructed exact evidence; Construction permanently needed by Stage14.', 'No accepted first-pass deletion under520; archive bytes in proposed C', 'Only replay2 duplicates currently cleaned', False),
        ('stage12_valuation_and_aggregation', artifact['valuation_stage08_12.jsonl'], artifact['valuation_stage08_12.jsonl'], 'Extrapolated bytes per frozen valuation row; no separate aggregation artifact.', 'Persistent alongside Construction and full Stage13.', 'Exact historical raw-SHA authority after recovery acceptance.', 'No; only new raw scratch after verified permanent lossless archive under future amendment', 'Retained raw by520', False),
        ('stage13_full_dispositions', artifact['pareto_dispositions.jsonl'], artifact['pareto_dispositions.jsonl'], 'Extrapolated bytes per full valuation key; includes RETAINED and DOMINATED.', 'Persistent for Stage14 and exact historical audit.', 'Exact historical full-byte oracle; retained-only projection prohibited.', 'No accepted payload deletion; archive-preserving scratch cleanup only after future amendment', 'Retained raw by520', False),
        ('per_date_checkpoint_results', metadata, metadata, 'Extrapolated measured small per-date JSON files; does not include every future controller receipt.', 'Persistent evidence, plus atomic next snapshot until committed.', 'Audit/checkpoint authority, not expendable logs.', 'No; publish permanent receipts/results', 'Kept; verified temporary snapshot copies may be redundant after commit', False),
        ('temporary_execution_and_date_staging', breakdown['peak_two_pass_staging_gib'], breakdown['peak_two_pass_staging_gib'], 'Conservative maximum one date: two generated chains+two Stage02 copies+64MiB; not all-date accumulation.', 'Only active date; first-pass already also counted in cumulative retained projection.', 'Reconstructable replay2/working copies; first-pass permanent evidence until promoted.', 'Verified replay2 and copied Stage02 after comparisons; raw replay1 only if fully preserved in accepted archive in future C', 'Yes, verified duplicate cleanup already designed', False),
        ('duplicated_forecast_source_payload', artifact['forecast.jsonl'], 0, 'Subset of Stage03-11 retained payload projection, not another addend.', 'Persistent reused copies under520.', 'Exact duplicate of immutable original Forecast; logical provenance retained.', 'Prospective reference-only amendment possible, not currently authorized', 'No first-pass removal; C instead preserves compressed bytes', False),
        ('historical_oracles_and_comparison_files', 0, 0, 'No newly generated oracle copies in estimate; existing markers/proof inventories already counted in measured existing authority/design.', 'Permanent exact historical acceptance authority.', 'Authoritative and immutable; replay does not replace oracle.', 'Never', 'Never', False),
        ('recovery_manifests_ledgers', breakdown['existing_design_metadata_gib'], 0, 'Measured existing520 design package. Future run ledger size not independently projected in original formula.', 'Permanent metadata; compact receipts and complete audit journal survive restarts.', 'Authority and evidence; proposed extra1GiB metered envelope for controller evidence.', 'Never delete authoritative manifests/receipts; no speculative disposal', 'Current design keeps them', False),
        ('logs_evidence_future', None, 0, 'Original omission: sampled result JSON and64MiB temporary overhead are not a complete cumulative log-size bound.', 'Persistent compact diagnostic/progress/receipt evidence.', 'Audit obligation; proposed1GiB bounded envelope; block on growth rather than discard.', 'No deletion to meet an optimistic estimate', 'No automatic evidence purge', False),
        ('atomic_publication_duplicate', 0, 0, 'Same-volume directory rename has zero duplicate payload bytes; copy-based/cross-volume publication would need a separate budget.', 'Rename transient only; no all-date publication-copy accumulation.', 'Accepted bundle remains immutable.', 'No accepted bundle removal; only receipt-proven redundant staging', 'Same-volume atomic rename designed', False),
        ('retry_resume_material', breakdown['peak_two_pass_staging_gib'], 0, 'Replay2 already inside staging; not another original addend. Failed-attempt accumulation omitted from original projection.', 'Failed attempt retained; stop on first failure. Proposed separate one-failure-hold budget equals staging.', 'Failure evidence retained; retry requires explicit authorization.', 'Not without explicit bounded disposal authorization', 'Failed payloads not automatically cleaned', False),
        ('hard_floor', 70, 70, 'Established policy, not physical data bytes.', 'Must remain available at every write and before each date.', 'Safety boundary.', 'Never lower', 'Enforced by write guard', False),
        ('free_space_reserve', 5, 5, 'Established additional reserve; preserved.', 'Must coexist with hard floor and all active/storage budgets.', 'Safety boundary.', 'Never lower', 'Enforced by write guard', False),
        ('embedded_conservative_margin', breakdown['embedded_25_percent_permanent_safety_gib'], 0, 'Nested within retained artifact estimates, not an extra additive category.', 'Cumulative scheduling margin; independent per-file maxima may represent different sample extremes.', 'Conservative estimate, not a measured artifact.', 'Not deletion; change only through separate validated estimator amendment', 'Not applicable', False),
    ]
    output = []
    for category, estimated, additive, basis, lifetime, status, safe_delete, cleanup, worst_accumulation in entries:
        output.append({'category': category, 'estimated_or_measured_gib': estimated, 'original_additive_launch_gib': additive, 'basis_and_nested_counting': basis, 'coexistence_and_lifetime': lifetime, 'authority_and_reproducibility': status, 'safe_deletion_after_successful_publication': safe_delete, 'current_cleanup': cleanup, 'estimator_unnecessarily_sums_all_date_temporary_accumulation': worst_accumulation})
    assert abs(sum(x['original_additive_launch_gib'] for x in output) - breakdown['original_required_gib']) < 1e-8
    return {'categories': output, 'cumulative_vs_peak_rule': 'Only persistent first-pass artifacts sum across1254 dates. Temporary space is one date maximum. Nested source, duplicate, retry and margin categories must not be added twice.'}


if __name__ == '__main__':
    main()
