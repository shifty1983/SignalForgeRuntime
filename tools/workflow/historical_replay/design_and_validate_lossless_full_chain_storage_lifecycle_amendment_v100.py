"""Eight-date archive/lifecycle controls; no bulk entrypoint or pointer mutation."""
from __future__ import annotations
import argparse
import collections
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import sys
import traceback
import itertools
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'src'))
from tools.workflow.historical_replay import lossless_full_chain_storage_v100 as store
from signalforge.runtime.historical_replay.stage14_binding_core_v100 import bind_candidate_rows

OUT = ROOT / 'artifacts/current_run/522_validate_lossless_full_chain_storage_amendment_v100'
DESIGN = ROOT / 'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
PREDECESSOR = ROOT / 'artifacts/current_run/521_investigate_bulk_recovery_storage_lifecycle_v100'
CANARY = ROOT / 'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
TERM = ROOT / 'artifacts/current_run/terminal_output'
MANIFEST_SHA = '4f0ad1185ac659e45e7648fec7887101dde68b4045a2af8cb49624e234732f8c'
DATES = ('2021-08-03', '2021-08-12', '2021-08-13', '2022-06-27', '2024-02-15', '2025-08-15', '2025-08-19', '2026-08-21')
GIB = 1024 ** 3


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save(name, value):
    store.atomic_json(OUT / name, value)


def rel(path):
    return Path(path).resolve().relative_to(ROOT).as_posix()


def stream_rows(path):
    with Path(path).open(encoding='utf-8-sig') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def stage14_signature(construction, dispositions, date):
    # Exact current-owner reader shapes and production binding kernel, without
    # orchestrator invocation or downstream checkpoint/candidate publication.
    index = {str(row['candidate_key']): row for row in stream_rows(construction)}
    pareto = list(stream_rows(dispositions))
    bound, counters = bind_candidate_rows(pareto, index, date)
    assert not any(counters.values())
    identities = [(str(row['candidate_key']), int(row['horizon_days'])) for row in bound]
    assert len(set(identities)) == len(identities)
    value = hashlib.sha256()
    for row in bound:
        # Historical Windows write_text default newline semantics.
        value.update((json.dumps(row, sort_keys=True) + '\r\n').encode('utf-8'))
    return {'output_raw_sha256': value.hexdigest(), 'row_count': len(bound), 'ordered_identity_sha256': hashlib.sha256(json.dumps(identities, separators=(',', ':')).encode()).hexdigest(), 'counters': counters}


def blocked(function):
    try:
        function()
    except (AssertionError, RuntimeError, KeyError, FileNotFoundError):
        return True
    raise AssertionError('Negative lifecycle control failed to block')


def consumer_read_equivalence(source, decoded, artifact):
    from signalforge.runtime.historical_replay.single_date_opportunity_adapter_v100 import _read_jsonl
    from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import _load_jsonl
    from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import _iter_rows
    reader = _read_jsonl if artifact == 'forecast.jsonl' else _load_jsonl if artifact in ('surface_valuation_eligible.jsonl','corrected_forecast.jsonl','surface_for_valuation.jsonl','multiplier_authority_slice.jsonl') else _iter_rows if artifact == 'valuation_stage08_12.jsonl' else stream_rows
    if artifact.endswith('.json'):
        assert load(source) == load(decoded)
        return {'artifact': artifact, 'reader': 'unchanged json.load', 'exact_parsed_equivalence': True}
    count = 0
    missing = object()
    for original, recovered in itertools.zip_longest(reader(source), reader(decoded), fillvalue=missing):
        assert original == recovered and original is not missing
        count += 1
    return {'artifact': artifact, 'reader': reader.__module__ + '.' + reader.__name__, 'rows': count, 'exact_parsed_equivalence': True, 'row_order_preserved': True}


def lifecycle_controls():
    root = OUT / '.work' / 'controls'
    root.mkdir(parents=True)
    raw = root / 'raw'
    raw.mkdir()
    source = raw / 'payload.jsonl'
    source.write_bytes(b'{"candidate_key":"canary","horizon_days":5}\r\n')
    expected = store.sha(source)
    stage = root / 'staging'
    stage.mkdir()
    record = store.archive(source, stage / 'payload.jsonl.zst', expected, 1024 ** 2)
    receipt = {'decision_date': 'synthetic', 'manifest_sha256': MANIFEST_SHA, 'required_checks': {'raw_oracle': True, 'two_pass': True, 'candidate_identity': True}, 'artifacts': {'payload.jsonl': record}, 'verified_reference_hashes': []}
    store.atomic_json(stage / 'acceptance_receipt.json', receipt)
    published_parent = OUT / 'mechanical_accepted'
    published_parent.mkdir()
    published = published_parent / 'generation_1'
    ledger = OUT / 'mechanical_checkpoint_v100.json'
    controls = {}
    controls['cleanup_before_publication_rejected'] = blocked(lambda: store.cleanup_verified_scratch(raw, OUT, ledger, published, MANIFEST_SHA, 'synthetic', {'payload.jsonl': expected}))
    assert source.exists()
    controls['partial_date_has_no_complete_checkpoint'] = not ledger.exists()
    store.promote(stage, published, MANIFEST_SHA, 'synthetic')
    controls['interruption_after_promotion_before_ledger_preserves_source'] = source.exists() and not ledger.exists()
    controls['cleanup_before_checkpoint_rejected'] = blocked(lambda: store.cleanup_verified_scratch(raw, OUT, ledger, published, MANIFEST_SHA, 'synthetic', {'payload.jsonl': expected}))
    store.commit_checkpoint(ledger, published, MANIFEST_SHA, 'synthetic')
    controls['orphan_publication_resume_adoption_verified'] = load(ledger)['dates']['synthetic']['state'] == 'COMPLETE_ACCEPTED'
    prior = ledger.read_bytes()
    store.commit_checkpoint(ledger, published, MANIFEST_SHA, 'synthetic')
    controls['idempotent_resume_no_generation_change'] = prior == ledger.read_bytes()
    controls['immutable_generation_overwrite_rejected'] = blocked(lambda: store.promote(published, published, MANIFEST_SHA, 'synthetic'))
    controls['wrong_manifest_rejected'] = blocked(lambda: store.verify_bundle(published, 'incorrect', 'synthetic'))
    controls['wrong_date_rejected'] = blocked(lambda: store.verify_bundle(published, MANIFEST_SHA, 'wrong-date'))
    controls['protected_cleanup_path_rejected'] = blocked(lambda: store.cleanup_verified_scratch(DESIGN, OUT, ledger, published, MANIFEST_SHA, 'synthetic', {}))
    controls['floor_and_reserve_exhaustion_rejected'] = blocked(lambda: store.check_space(root, 1, free_override=75 * GIB))
    with source.open('ab') as writer:
        controls['oversized_write_rejected'] = blocked(lambda: store.BudgetWriter(writer, root, 0).write(b'x'))
    corrupted = root / 'corrupt.zst'
    corrupted.write_bytes(b'not-zstandard')
    controls['corrupt_archive_rejected'] = False
    try:
        store.decoded_digest(corrupted, 1024)
    except Exception:
        controls['corrupt_archive_rejected'] = True
    controls['unaccounted_scratch_file_rejected'] = blocked(lambda: store.cleanup_verified_scratch(raw, OUT, ledger, published, MANIFEST_SHA, 'synthetic', {}))
    assert source.exists() and store.sha(source) == expected
    store.cleanup_verified_scratch(raw, OUT, ledger, published, MANIFEST_SHA, 'synthetic', {'payload.jsonl': expected})
    controls['verified_cleanup_only_after_durable_acceptance'] = not raw.exists()
    retry_source = store.materialize(published, 'payload.jsonl', root / 'retry_source' / 'payload.jsonl', MANIFEST_SHA, 'synthetic')
    failed = root / 'partial_attempt_1'
    failed.mkdir()
    store.archive(retry_source, failed / 'payload.jsonl.zst', expected, 1024 ** 2)
    controls['partial_publication_without_receipt_rejected'] = blocked(lambda: store.promote(failed, published_parent / 'partial_generation', MANIFEST_SHA, 'synthetic_retry'))
    assert failed.exists() and not (published_parent / 'partial_generation').exists()
    retry = root / 'authorized_retry_attempt_2'
    retry.mkdir()
    retry_record = store.archive(retry_source, retry / 'payload.jsonl.zst', expected, 1024 ** 2)
    retry_receipt = dict(receipt, decision_date='synthetic_retry', artifacts={'payload.jsonl': retry_record})
    store.atomic_json(retry / 'acceptance_receipt.json', retry_receipt)
    retry_published = published_parent / 'retry_generation_2'
    store.promote(retry, retry_published, MANIFEST_SHA, 'synthetic_retry')
    store.commit_checkpoint(ledger, retry_published, MANIFEST_SHA, 'synthetic_retry')
    controls['retry_same_raw_hash_and_manifest_distinct_namespace'] = retry_record['raw_sha256'] == expected and load(ledger)['dates']['synthetic_retry']['manifest_sha256'] == MANIFEST_SHA
    controls['retry_preserves_prior_accepted_and_failed_attempt'] = (published / 'payload.jsonl.zst').exists() and (failed / 'payload.jsonl.zst').exists()
    assert all(controls.values())
    return controls


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--validate', action='store_true')
    args = parser.parse_args()
    assert args.validate, 'Explicit bounded validation required'
    assert not (OUT / 'result_v100.json').exists(), 'Never overwrite a completed gate'
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ('compact_result.txt', 'errors.txt', 'run_console.txt'):
        shutil.copyfile(TERM / name, OUT / ('predecessor_' + name))
    def io_guard(event, arguments):
        if event.startswith('socket.') or event in ('subprocess.Popen', 'os.system'):
            raise RuntimeError('No network or process launches in archive validation')
        targets = []
        if event == 'open' and not isinstance(arguments[0], int):
            mode, flags = arguments[1:]
            if (mode and any(c in mode for c in 'wax+')) or (flags and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
                targets = [arguments[0]]
        elif event == 'os.rename':
            targets = arguments[:2]
        elif event in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.utime'):
            targets = [arguments[0]]
        for target in targets:
            path = Path(target).resolve()
            assert path.is_relative_to(OUT) or path in {TERM / name for name in ('compact_result.txt','errors.txt','run_console.txt')}, 'Write outside amendment boundary'
            if event in ('os.remove','os.rmdir'):
                assert path.is_relative_to(OUT / '.work'), 'Only verified new scratch may be removed'
    sys.addaudithook(io_guard)
    available = shutil.disk_usage(ROOT).free / GIB
    store.check_space(OUT, 16 * GIB)
    # Reserve4GiB for the separately running, bounded final worker. The parent
    # never admits a write above12GiB live; combined cap remains16GiB.
    store.LIVE_BUDGET_ROOT, store.LIVE_BUDGET_BYTES = OUT, 12 * GIB
    previous = load(PREDECESSOR / 'result_v100.json')
    assert previous['decision'] == 'BULK_RECOVERY_STORAGE_LIFECYCLE_INVESTIGATION_COMPLETE_AMENDMENT_VALIDATION_REQUIRED'
    ppackage = load(PREDECESSOR / 'package_manifest_v100.json')
    assert ppackage['package_sha256'] == '7ea0d403c4ede1aa251cac9113defa08447c21abf4d1683bc86e264f44d4f960'
    for name, digest in ppackage['files'].items():
        assert store.sha(ROOT / name) == digest
    design_package = load(DESIGN / 'package_manifest_v100.json')
    for name, digest in design_package['files'].items():
        assert store.sha(ROOT / name) == digest
    assert store.sha(DESIGN / 'bulk_recovery_manifest_v100.jsonl') == MANIFEST_SHA
    manifest = {x['decision_date']: x for x in (json.loads(line) for line in (DESIGN / 'bulk_recovery_manifest_v100.jsonl').read_text().splitlines())}
    assert len(manifest) == 1268
    protected = load(DESIGN / 'protected_authority_hashes_v100.json')['before']
    protected.update(load(DESIGN / 'required_physical_input_sha_inventory_v100.json'))
    for name in ('workflow_ledger.md', 'workflow_contract.json', 'signalforge_current_workflow.json', 'signalforge_current_stage_status.json', 'signalforge_current_provenance_manifest.json', 'CURRENT_WORKFLOW.lock.json'):
        path = ROOT / 'workflow/current' / name
        protected[rel(path)] = store.sha(path)
    for date in DATES:
        if date in ('2024-02-15', '2026-08-21'):
            continue
        for replay in (1, 2):
            for path in (CANARY / f'replay_{replay}' / date).iterdir():
                protected[rel(path)] = store.sha(path)
    for verified_count, (name, expected) in enumerate(protected.items(), 1):
        assert store.sha(ROOT / name) == expected, name
        if verified_count % 1000 == 0:
            print(f'Protected/input verification {verified_count}/{len(protected)}', flush=True)
    save('protected_authority_baseline_v100.json', protected)
    print('All protected authorities and frozen physical inputs hash-verified; starting bounded lifecycle controls.', flush=True)
    controls = lifecycle_controls()
    save('failure_resume_cleanup_controls_v100.json', controls)
    candidates = load(CANARY / 'per_date_results_v102.json')
    old_checks = load(CANARY / 'deterministic_replay_checks_v102.json')
    raw_results, consumer_results, archives, measured = [], [], {}, []
    ledger = OUT / 'validation_checkpoint_v100.json'
    accepted_parent = OUT / 'validation_accepted'
    accepted_parent.mkdir()
    for date in DATES:
        entry = manifest[date]
        fresh = date in ('2024-02-15', '2026-08-21')
        if fresh:
            attempt = OUT / '.work' / date / ('attempt_2' if date == '2024-02-15' else 'attempt_1')
            deadline, announced = time.monotonic() + 600, 0
            while not (attempt / 'worker_result_v100.json').exists():
                assert time.monotonic() < deadline, 'Existing bounded worker terminal receipt unavailable; stop, never launch another worker'
                if time.monotonic() - announced > 25:
                    print('Waiting only for existing bounded worker receipt: ' + date, flush=True)
                    announced = time.monotonic()
                time.sleep(2)
            worker = load(attempt / 'worker_result_v100.json')
            assert worker['is_ready'] and worker['deterministic_replay']
            directory = attempt / 'replay_1' / date
            hashes = worker['payload_hashes']
            date_results = worker['results']
        else:
            directory = CANARY / 'replay_1' / date
            check = next(x for x in old_checks if x['decision_date'] == date)
            assert check['deterministic'] and check['payload_file_sha256_replay1'] == check['payload_file_sha256_replay2']
            hashes = check['payload_file_sha256_replay1']
            date_results = [x for x in candidates if x['decision_date'] == date]
        assert len(date_results) == 2 and all(x['stage12_exact_parity'] and x['stage13_exact_parity'] and x['candidate_identity_parity'] for x in date_results)
        assert store.sha(directory / 'valuation_stage08_12.jsonl') == entry['expected_stage12_oracle']['raw_sha256']
        assert store.sha(directory / 'pareto_dispositions.jsonl') == entry['expected_stage13_oracle']['raw_sha256']
        raw_results.append({'date': date, 'fresh_reconstruction': fresh, 'producer_group': date_results[0]['producer_configuration_group'], 'results': date_results})
        staging = OUT / '.work' / 'publication' / date
        staging.mkdir(parents=True)
        store.register_namespace_budget(staging, GIB)
        records = {}
        for source in sorted(directory.iterdir()):
            if source.name.startswith('historical_option_chain'):
                continue
            raw_hash = store.sha(source)
            if source.suffix == '.jsonl':
                assert raw_hash == hashes[source.name]
            record = store.archive(source, staging / (source.name + '.zst'), raw_hash, 2 * GIB)
            records[source.name] = record
            measured.append({'date': date, 'artifact_class': source.name, **record})
        # Preserve fresh execution journals, diagnostics and all second-pass JSON
        # metadata before any scratch removal. Replay2 raw payloads are exact
        # duplicates; copied Stage02 is a verified immutable source reference.
        reference_hashes = set(hashes.values())
        if fresh:
            for source in attempt.rglob('*'):
                if not source.is_file() or source.is_relative_to(directory):
                    continue
                if source.suffix != '.jsonl' and not source.name.endswith('.jsonl.zst') or source.name == 'execution_journal_v102.jsonl':
                    key = 'diagnostic__' + '__'.join(source.relative_to(attempt).parts)
                    records[key] = store.archive(source, staging / (key + '.zst'), store.sha(source), 2 * GIB)
                else:
                    assert store.sha(source) in reference_hashes
        receipt = {'decision_date': date, 'manifest_sha256': MANIFEST_SHA, 'original_design_package_sha256': design_package['package_sha256'], 'required_checks': {'stage12_exact_parity': True, 'stage13_exact_parity': True, 'candidate_identity': True, 'deterministic_two_pass': True, 'all_archives_decoded_raw_sha_verified': True, 'stage14_reader_compatibility': False}, 'artifacts': records, 'verified_reference_hashes': sorted(reference_hashes), 'producer_configuration_group': date_results[0]['producer_configuration_group']}
        store.atomic_json(staging / 'acceptance_receipt.json', receipt)
        published = accepted_parent / date
        raw_signature = stage14_signature(directory / 'construction.jsonl', directory / 'pareto_dispositions.jsonl', date)
        decoded_root = OUT / '.work' / 'decoded' / date
        store.register_namespace_budget(decoded_root, 2 * GIB)
        reader_controls = []
        for name in records:
            if name.startswith('diagnostic__'):
                continue
            decoded = store.materialize(staging, name, decoded_root / name, MANIFEST_SHA, date)
            reader_controls.append(consumer_read_equivalence(directory / name, decoded, name))
        construction = decoded_root / 'construction.jsonl'
        dispositions = decoded_root / 'pareto_dispositions.jsonl'
        decoded_signature = stage14_signature(construction, dispositions, date)
        assert raw_signature == decoded_signature
        stage14_marker = load(ROOT / entry['expected_stage13_oracle']['retained_identity_count_metadata_path'])
        assert raw_signature['row_count'] == stage14_marker['retained_horizon_rows']
        assert raw_signature['output_raw_sha256'] == stage14_marker['output_sha256'], 'Stage14 historical serialization mismatch'
        consumer_evidence = {'decision_date': date, 'raw': raw_signature, 'decoded': decoded_signature, 'historical_stage14_output_raw_sha256': stage14_marker['output_sha256'], 'exact_parity': True, 'all_retained_class_reader_controls': reader_controls}
        consumer_results.append(consumer_evidence)
        receipt['required_checks']['stage14_reader_compatibility'] = True
        receipt['reader_compatibility_evidence'] = consumer_evidence
        store.atomic_json(staging / 'acceptance_receipt.json', receipt)
        store.promote(staging, published, MANIFEST_SHA, date)
        store.commit_checkpoint(ledger, published, MANIFEST_SHA, date)
        removed = store.cleanup_verified_scratch(decoded_root, OUT, ledger, published, MANIFEST_SHA, date, {str(p.relative_to(decoded_root)): store.sha(p) for p in decoded_root.iterdir()})
        if fresh:
            evidence = {str(p.relative_to(attempt)): store.sha(p) for p in attempt.rglob('*') if p.is_file()}
            removed += store.cleanup_verified_scratch(attempt, OUT, ledger, published, MANIFEST_SHA, date, evidence)
        archives[date] = {'bundle': rel(published), 'archive_stored_bytes': sum(x['stored_bytes'] for x in records.values()), 'scratch_cleanup_count': len(removed), 'checkpoint_verified': True, 'old_canary_deleted': False}
        save('validation_progress_v100.json', {'completed': len(archives), 'expected': len(DATES), 'last_date': date, 'available_gib': shutil.disk_usage(ROOT).free / GIB})
        print('Exact archive, Stage14 historical reader output, atomic checkpoint and guarded cleanup verified: ' + date, flush=True)
    save('per_date_exact_parity_and_replay_v100.json', raw_results)
    save('stage14_reader_compatibility_v100.json', consumer_results)
    save('artifact_class_compression_inventory_v100.json', measured)
    save('published_validation_bundles_v100.json', archives)
    ratios = collections.defaultdict(list)
    for record in measured:
        ratios[record['artifact_class']].append(record['stored_to_raw_ratio'])
    distributions = {name: {'count': len(values), 'min': min(values), 'median': statistics.median(values), 'max': max(values)} for name, values in ratios.items()}
    projected = collections.Counter()
    for line in (DESIGN / 'per_date_storage_projection_v100.jsonl').read_text().splitlines():
        projected.update(json.loads(line)['projected_bytes_by_artifact'])
    # Conservative scheduling estimate: original raw projection includes25%;
    # use twice the largest per-class observed ratio, keep small JSON raw-sized.
    contributions = {name: value * (min(1, 2 * max(ratios[name])) if name.endswith('.jsonl') else 1) / GIB for name, value in projected.items()}
    final_payload = sum(contributions.values())
    resource = load(DESIGN / 'resource_protection_and_storage_inventory_v100.json')
    transient = 2 * resource['projected_peak_two_pass_staging_gib']
    failure_hold = resource['projected_peak_two_pass_staging_gib']
    evidence_budget = 1.0
    remaining_available = shutil.disk_usage(ROOT).free / GIB
    required = final_payload + transient + failure_hold + evidence_budget + 75
    # Multi-date observations cannot establish a universal encoded size bound
    # for1254 absent outputs. Preserve a distinct blocker rather than treating
    # write-stop controls as proof that the complete universe will fit.
    blockers = [{'code': 'WHOLE_RUN_COMPRESSED_SIZE_ENVELOPE_UNPROVEN', 'detail': 'Observed per-class maxima with2x margin are a conservative projection, not a verified upper bound for every missing date. Live guards prove safe stopping, not whole-run completion. No bulk authorization.'}]
    if required > remaining_available:
        blockers.append({'code': 'CONSERVATIVE_STORAGE_PROJECTION_EXCEEDS_AVAILABLE', 'required_gib': required, 'available_gib': remaining_available, 'shortfall_gib': required - remaining_available})
    changed = []
    for verified_count, (name, expected) in enumerate(protected.items(), 1):
        if store.sha(ROOT / name) != expected:
            changed.append(name)
        if verified_count % 1000 == 0:
            print(f'Final protected/input verification {verified_count}/{len(protected)}', flush=True)
    assert not changed, changed
    reuse = load(DESIGN / 'accepted_stage13_reuse_inventory_v100.json')
    assert len(reuse) == 14
    for x in reuse:
        assert store.sha(ROOT / x['stage13_path']) == x['stage13_sha256']
        assert store.sha(ROOT / x['stage12_path']) == x['stage12_sha256']
    save('conservative_storage_budget_v100.json', {'per_artifact_projected_gib': contributions, 'projected_final_payload_gib': final_payload, 'additional_evidence_budget_gib': evidence_budget, 'maximum_live_raw_and_archive_or_decode_overlap_gib': transient, 'retained_one_failed_attempt_gib': failure_hold, 'hard_floor_gib': 70, 'reserve_gib': 5, 'required_free_gib': required, 'current_remaining_free_gib': remaining_available, 'sample_class_margin_multiplier': 2, 'embedded_raw_projection_margin': 1.25, 'all1254_encoded_size_upper_bounds_verified': False, 'current_existing_canaries_already_deducted_from_free_space': True, 'existing_new_validation_archives_already_deducted_from_remaining_free_space': True, 'validation_namespace_live_upper_bound_gib': 16, 'observed_validation_live_peak_gib': store.OBSERVED_LIVE_PEAK_BYTES / GIB, 'fresh_worker_individual_upper_bound_gib': 4})
    save('compressed_reader_change_contract_v100.json', {'existing_readers_modified': False, 'required_explicit_compatibility_change': 'Resolve archive -> new bounded decoded file with original logical filename; supply that physical path to unchanged prospective reader, and retain the original logical authority for provenance serialization. Validate both stored and decoded raw hashes before any consumer.', 'readers': {'Stage05': 'single_date_opportunity_adapter_v100 reading Forecast', 'Stage06': 'Frozen Construction source reading Opportunity', 'Stage07': 'core.rows on Construction', 'Stage08_12': 'prepare input JSONL bindings and valuation adapter loader', 'Stage13': 'single_date_pareto_retention_adapter_v100 _iter_rows plain UTF8', 'Stage14': 'canonical orchestrator Path.open utf8-sig plus unchanged bind_candidate_rows kernel'}, 'stage14_raw_decoded_and_historical_output_parity': True, 'other_reader_equivalence': 'Every retained class decoded raw SHA is exact; raw file format/ordering/newline/provenance bytes stay unchanged. Archive receipt must not replace plain-path arguments silently.'})
    save('amendment_design_v100.json', {'status': 'DESIGNED_AND_MECHANICALLY_VALIDATED_NOT_ACCEPTED_FOR_BULK', 'full_chain_retained': True, 'accepted520_replaced': False, 'frozen_manifest_sha256': MANIFEST_SHA, 'max_worker_count': 1, 'execution_mode': 'SEQUENTIAL_PER_DATE_FRESH_PROCESS', 'immutable_logical_raw_sha_oracles': True, 'stored_sha_is_not_historical_oracle': True, 'compression_after_two_exact_raw_replays': True, 'atomic_target_volume_publication': True, 'cleanup_only_after_verified_durable_checkpoint': True, 'failed_attempt_policy': 'Stop and preserve payload; explicit fresh attempt authorization and additional reserved capacity. Never auto overwrite, auto retry or skip.', 'resource_budget_path': 'conservative_storage_budget_v100.json', 'required_write_meter': 'Bound every output chunk<=1MiB; preserve75GiB free and declared date envelope. Guard archive encoding, bounded decoding and unchanged producer file-writer boundaries.', 'protected_authorities_verified_before_after_count': len(protected), 'reuse14_reconstructed': False, 'bulk_authorized': False})
    save('protected_authority_final_verification_v100.json', {'count': len(protected), 'hash_mismatches': changed, 'original_canaries_and14_recoveries_preserved': True, 'accepted_workflow_pointers_unchanged': True, 'workflow_reconciliation': 'Explicit accepted521 predecessor and520 frozen contract govern bounded amendment. Older501 current pointers and lock remain unchanged.'})
    result = {'is_ready': False, 'decision': 'LOSSLESS_FULL_CHAIN_STORAGE_AMENDMENT_VALIDATED_BLOCKED_ON_WHOLE_RUN_CAPACITY_PROOF', 'blocker_count': len(blockers), 'validated_date_count': len(DATES), 'validated_dates': list(DATES), 'fresh_reconstructed_date_count': 2, 'accepted_two_pass_canary_dates_reused': 6, 'producer_configuration_groups_covered': sorted({x['producer_group'] for x in raw_results}), 'compression_ratio_distribution': distributions, 'worst_case_compression_ratio': max(x['stored_to_raw_ratio'] for x in measured), 'worst_jsonl_payload_compression_ratio': max(x['stored_to_raw_ratio'] for x in measured if x['artifact_class'].endswith('.jsonl')), 'projected_final_retained_gib': final_payload + evidence_budget, 'projected_peak_additional_gib': final_payload + evidence_budget + transient + failure_hold, 'required_free_space_gib': required, 'available_free_space_gib': remaining_available, 'available_free_space_before_validation_gib': available, 'stage12_exact_parity': True, 'stage13_exact_parity': True, 'stage14_reader_compatibility': True, 'deterministic_replay': True, 'atomic_publication_verified': True, 'resume_recovery_verified': True, 'protected_authorities_unchanged': True, 'bulk_recovery_authorized': False, 'bulk_recovery_executed': False, 'stage14_full_replay_executed': False, 'stage14_pure_reader_kernel_controls_executed': True, 'stage15_or_later_executed': False, 'performance_recomputed': False, 'historical_checkpoints_changed': False, 'canonical_files_changed': False, 'historical_candidate_files_changed': False, 'accepted_workflow_pointers_changed': False, 'old_evidence_deleted': False, 'recommended_next_gate': 'ESTABLISH_FROZEN_WHOLE_RUN_LOSSLESS_STORAGE_CAPACITY_ENVELOPE_V100', 'recommended_next_gate_executed': False}
    save('blockers_v100.json', blockers)
    save('result_v100.json', result)
    compile(Path(__file__).read_text(), str(Path(__file__)), 'exec')
    pkg = {'gate': 'DESIGN_AND_VALIDATE_LOSSLESS_FULL_CHAIN_STORAGE_LIFECYCLE_AMENDMENT_V100', 'source_hashes': {rel(p): store.sha(p) for p in (Path(__file__), ROOT / 'tools/workflow/historical_replay/lossless_full_chain_storage_v100.py', ROOT / 'tools/workflow/historical_replay/validate_lossless_storage_reconstruction_worker_v100.py')}, 'files': {rel(p): store.sha(p) for p in OUT.rglob('*') if p.is_file()}}
    pkg['package_sha256'] = hashlib.sha256(json.dumps(pkg, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    save('package_manifest_v100.json', pkg)
    compact = '\n'.join(f'{key}: {json.dumps(value,sort_keys=True)}' for key,value in result.items()) + '\npackage_sha256: '+pkg['package_sha256']+'\n'
    (TERM / 'compact_result.txt').write_text(compact, encoding='utf-8')
    (TERM / 'errors.txt').write_text('\n'.join(x['code']+': '+x.get('detail',json.dumps(x)) for x in blockers)+'\n', encoding='utf-8')
    (TERM / 'run_console.txt').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n', encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='compression_ratio_distribution'},indent=2,sort_keys=True), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        if OUT.exists():
            (OUT / 'validation_failure_traceback_v100.txt').write_text(traceback.format_exc(), encoding='utf-8')
        raise
