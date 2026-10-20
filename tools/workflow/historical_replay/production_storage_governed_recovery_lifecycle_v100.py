"""Single-pass oracle-qualified adapter over the unchanged historical core.

The V100 exhaustive receipt validator and runner are deliberately unchanged.
"""
from __future__ import annotations
import json
from contextlib import nullcontext
from pathlib import Path
import time
import uuid

from signalforge.runtime.storage_governance_v100 import (
    require, sha, digest, RetentionClass as RC, process_identity,
)
from signalforge.runtime.storage_governed_extent_writer_v100 import MODE
from tools.workflow.historical_replay.storage_governed_publication_boundaries_v100 import StageOwnedPublicationLifecycle
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import (
    ROOT, CORE, CORE_SHA, DESIGN, FULL_CHAIN, load_bound,
)

QUALIFICATION = ROOT/'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
QUALIFICATION_SHA = 'ca32a3f520c473011c2314faef1af26ccc7dbf5e04bcfe2b1ef1801266bc87f4'
REPLAY_SHA = 'e58fa927b91be441e9075cdb5bc7e4372973fbf10d30542d96728af4c1f5fb34'


def qualification(date):
    path = QUALIFICATION/'package_manifest_v102.json'
    p = json.loads(path.read_text(encoding='utf-8-sig'))
    claimed = p.pop('package_sha256')
    require(digest(p) == claimed == QUALIFICATION_SHA, 'DETERMINISM_PACKAGE_CHANGED')
    require(sha(QUALIFICATION/'deterministic_replay_checks_v102.json') == REPLAY_SHA,
            'DETERMINISM_EVIDENCE_CHANGED')
    rows = json.loads((QUALIFICATION/'deterministic_replay_checks_v102.json').read_text(encoding='utf-8'))
    row = next((r for r in rows if r['decision_date'] == date), None)
    require(row and row['deterministic'] is True and
            row['payload_file_sha256_replay1'] == row['payload_file_sha256_replay2'],
            'DATE_NOT_DETERMINISM_QUALIFIED')
    return row['payload_file_sha256_replay1']


class ProductionRecoveryLifecycle(StageOwnedPublicationLifecycle):
    def __init__(self, *args, batch_inventory=None, profiler=None, **kwargs):
        super().__init__(*args, **kwargs)
        permit = self.g.snapshot()['leases'][self.lease]['permit']
        require(permit.get('execution_mode') == MODE and
                permit.get('determinism_qualification_sha256') == QUALIFICATION_SHA,
                'PRODUCTION_MODE_BINDING_REQUIRED')
        require(permit.get('production_lifecycle_sha256') == sha(Path(__file__)), 'PRODUCTION_LIFECYCLE_CHANGED')
        self.batch_inventory = batch_inventory
        self.profiler = profiler
        self.timings = {}

    def verify_inventory_reference(self, reference):
        require(reference and set(reference) >= {'path','sha256'}, 'BATCH_INVENTORY_REQUIRED')
        path = Path(reference['path']).absolute()
        require(path.is_relative_to(ROOT/'artifacts/current_run') and
                sha(path) == reference['sha256'], 'BATCH_INVENTORY_CHANGED')
        inventory = json.loads(path.read_text(encoding='utf-8'))
        require(inventory['manifest_sha256'] == self.manifest and
                inventory['execution_mode'] == MODE and inventory['protected_hashes'],
                'BATCH_INVENTORY_CONTRACT_CHANGED')
        permit = self.g.snapshot()['leases'][self.lease]['permit']
        require(reference == permit.get('batch_inventory'), 'UNBOUND_BATCH_INVENTORY')
        return inventory

    def reconstruct_once(self):
        require(not self.fixture and self.selection, 'REAL_FROZEN_WORKER_REQUIRED')
        l = self.g.snapshot()['leases'][self.lease]; date = l['active_date']
        require(process_identity() in l['workers'] and process_identity() != l['owner'],
                'FRESH_DATE_WORKER_PROCESS_REQUIRED')
        require(self.frozen_selection(date,l['permit']) == self.selection, 'FROZEN_SELECTION_CHANGED')
        self.verify_inventory_reference(self.batch_inventory)
        core = load_bound(CORE, CORE_SHA, '_production_recovery_'+uuid.uuid4().hex)
        core.OUT = self.root/'.work'/date/l['dates'][date]['attempt_id']
        self.g.governed_mkdir(self.lease, core.OUT)
        start = time.perf_counter()
        hash_seconds = [0.0]; original_sha = core.sha
        def timed_sha(path):
            start = time.perf_counter()
            try:
                with self.profiler.span('content_hash') if self.profiler else nullcontext():
                    return original_sha(path)
            finally: hash_seconds[0] += time.perf_counter()-start
        core.sha = timed_sha
        baseline = json.loads((DESIGN/'protected_authority_hashes_v100.json').read_text(encoding='utf-8'))['before']
        inputs = json.loads((DESIGN/'required_physical_input_sha_inventory_v100.json').read_text(encoding='utf-8'))
        for name, value in {**baseline, **inputs}.items():
            core.protect(ROOT/name, value)
        snapshots = {x['sha256']:ROOT/x['path'] for x in core.read(core.AUTH/'source_snapshots_manifest_v100.json')}
        for value, path in snapshots.items():
            core.protect(path, value)
        self.timings['protected_preflight_seconds'] = time.perf_counter()-start
        with self.io_scope():
            for module, value in (
                ('signalforge.engines.forecasting.history_from_daily_state', '9bbf1a8c0da0185e4e6249f4bab70bab2402e069e8c8848fe8179d82c92553c6'),
                ('signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100', 'fade199fee1b3ef80191b59ae4495346c8cc0c55a088e24dee88f9d7d912fe8b')):
                core.load_source(module, snapshots[value], value)
            prepare = core.prepare_function(snapshots)
            # Inclusive stage clocks preserve the original function bodies/call sites.
            def instrument(function, label):
                def measured(*args, **kwargs):
                    start = time.perf_counter()
                    try:
                        with self.profiler.span('historical_engine/'+label) if self.profiler else nullcontext():
                            return function(*args, **kwargs)
                    finally: self.timings[label] = self.timings.get(label,0.0)+time.perf_counter()-start
                return measured
            original_loader = core.load_source
            def timed_loader(name,path,expected):
                module = original_loader(name,path,expected)
                for function,label in (('run_single_date_construction','stage06_inclusive_seconds'),
                                       ('transform','stage13_inclusive_seconds')):
                    if hasattr(module,function):setattr(module,function,instrument(getattr(module,function),label))
                return module
            core.load_source = timed_loader
            from signalforge.engines.forecasting import state_stage_v100
            from signalforge.runtime.historical_replay import single_date_opportunity_adapter_v100, single_date_valuation_adapter_v100
            from signalforge.runtime.historical_replay import historical_surface_eligibility_adapter_v100
            for module,function,label in (
                (state_stage_v100,'run_state_stage','stage03_inclusive_seconds'),
                (single_date_opportunity_adapter_v100,'materialize_single_date_opportunity','stage05_inclusive_seconds'),
                (single_date_valuation_adapter_v100,'run_single_date_valuation','stage08_12_inclusive_seconds'),
                (historical_surface_eligibility_adapter_v100,'classify_construction','stage07_classification_inclusive_seconds')):
                setattr(module,function,instrument(getattr(module,function),label))
            prepare = instrument(prepare,'stage08_preparation_inclusive_seconds')
            start = time.perf_counter()
            result = core.reconstruct(self.selection, 1, snapshots, prepare)
            self.timings['reconstruction_inclusive_seconds'] = time.perf_counter()-start
            folder = core.OUT/'replay_1'/date
            payloads = {p.name:sha(p) for p in folder.iterdir() if p.suffix == '.jsonl'}
            require(payloads == qualification(date), 'QUALIFIED_PAYLOAD_DIVERGENCE')
            start = time.perf_counter()
            require(all(core.sha(ROOT/name) == value for name,value in core.PROTECTED.items()),
                    'PROTECTED_AUTHORITY_CHANGED')
            self.timings['protected_postflight_seconds'] = time.perf_counter()-start
            self.timings['core_hash_inclusive_seconds'] = hash_seconds[0]
            core.write(core.OUT/'worker_result_production_v100.json', {
                'decision_date':date, 'result':result, 'payload_hashes':payloads,
                'execution_mode':MODE, 'core_sha256':CORE_SHA, 'manifest_sha256':self.manifest,
                'second_replay_executed':False, 'qualified_determinism_revalidated':True,
                'qualification_package_sha256':QUALIFICATION_SHA,
                'batch_inventory':self.batch_inventory, 'timings':self.timings})
        return result, core.OUT

    def validate_receipt(self, bundle, date):
        receipt = self.store.verify_bundle(bundle, self.manifest, date)
        required = {'stage12_exact_parity','stage13_exact_parity','candidate_identity',
                    'qualified_determinism','reader_compatibility','full_chain_retained'}
        require(receipt.get('receipt_version') == 'production_single_pass_v100' and
                receipt.get('execution_mode') == MODE and receipt.get('second_replay_executed') is False and
                receipt.get('qualification_package_sha256') == QUALIFICATION_SHA and
                required <= set(receipt['required_checks']) and
                all(v is True for v in receipt['required_checks'].values()), 'PRODUCTION_RECEIPT_UNPROVEN')
        self.verify_inventory_reference(receipt.get('batch_inventory'))
        require(receipt['storage_policy_sha256'] == self.g.policy.sha256 and
                receipt['core_sha256'] == CORE_SHA, 'RECEIPT_BINDING_CHANGED')
        require(self.selection and self.selection['decision_date'] == date and
                receipt['producer_configuration_group'] == self.selection['binding']['producer_configuration_group'],
                'RECEIPT_SELECTION_CHANGED')
        require(FULL_CHAIN <= set(receipt['artifacts']) and
                not any(k.startswith('replay2/') for k in receipt['artifacts']), 'PRODUCTION_FULL_CHAIN_REQUIRED')
        if not self.fixture:
            require(self.frozen_selection(date,self.g.snapshot()['leases'][self.lease]['permit']) == self.selection,
                    'RECEIPT_FROZEN_SELECTION_CHANGED')
            authority = self.selection['historical_manifest_record']
            for name, stage in (('valuation_stage08_12.jsonl',12),('pareto_dispositions.jsonl',13)):
                require(receipt['artifacts'][name]['raw_sha256'] == authority[f'expected_stage{stage}_sha256'],
                        'HISTORICAL_ORACLE_MISMATCH')
            expected = qualification(date)
            require({k:receipt['artifacts'][k]['raw_sha256'] for k in expected} == expected,
                    'RECEIPT_QUALIFIED_PAYLOAD_DIVERGENCE')
        metadata = receipt['storage_artifacts']
        require(set(metadata) == set(receipt['artifacts']), 'ARCHIVE_METADATA_REQUIRED')
        for name, record in receipt['artifacts'].items():
            m = metadata[name]
            require(m['storage_class'] == RC.REQUIRED_ACCEPTED_EVIDENCE and
                    m['stored_sha256'] == record['stored_sha256'] and m['raw_sha256'] == record['raw_sha256'] and
                    m['producer'] == self.producer and m['retention_owner'] == self.g.snapshot()['leases'][self.lease]['run_id'],
                    'ARCHIVE_CLASS_HASH_OR_OWNER_MISMATCH')
        return receipt

    def accept_production_date(self, result, attempt, *, reader_validator, inject=lambda stage:None):
        require(not self.fixture and self.selection, 'REAL_SINGLE_PASS_RESULTS_REQUIRED')
        l = self.g.snapshot()['leases'][self.lease]; date = l['active_date']; attempt = Path(attempt)
        require(result['decision_date'] == date and result['replay'] == 1 and
                result['classification'] == 'EXACT_HISTORICAL_PARITY' and
                all(result[k] is True for k in ('stage12_exact_parity','stage13_exact_parity',
                    'candidate_identity_parity','historical_ordering_parity')), 'SINGLE_PASS_PARITY_UNPROVEN')
        require(attempt == self.root/'.work'/date/l['dates'][date]['attempt_id'] and
                not (attempt/'replay_2').exists(), 'SINGLE_PASS_ATTEMPT_BOUNDARY')
        first = attempt/'replay_1'/date
        require(FULL_CHAIN <= {p.name for p in first.iterdir() if p.is_file()}, 'MISSING_FULL_CHAIN_ARTIFACT')
        payloads = {p.name:sha(p) for p in first.iterdir() if p.suffix == '.jsonl'}
        require(payloads == qualification(date), 'QUALIFIED_PAYLOAD_DIVERGENCE')
        self.verify_inventory_reference(self.batch_inventory)
        staging = self.root/'.work'/date/('publish_'+l['dates'][date]['attempt_id'])
        artifacts, keepers, immutable, scratch = {}, {}, [], []
        source = ROOT/self.selection['historical_manifest_record']['stage02_path']
        binding = self.selection['binding']
        for path in sorted(first.iterdir()):
            require(path.is_file(), 'UNEXPECTED_REPLAY_DIRECTORY')
            aid = self.g.find_artifact(self.lease,path); scratch.append(aid)
            if path.name.startswith('historical_option_chain.'):
                ref = {'path':str(source.absolute()), 'authority_root':str(ROOT),
                       'stored_sha256':sha(source), 'raw_sha256':sha(path), 'raw_bytes':path.stat().st_size,
                       'codec':'zstd' if binding['stage06_chain_storage_mode']=='raw_JSONL' else 'raw'}
                self.g.bind_reference_keeper(self.lease,aid,ref); immutable.append(ref)
                continue
            rec, keeper = self.archive(path,staging/(path.name+'.zst'),1024**3)
            artifacts[path.name], keepers[path.name] = rec, keeper
            self.g.bind_keeper(self.lease,aid,keeper)
        for path in sorted(attempt.iterdir()):
            if not path.is_file(): continue
            logical = 'worker/'+path.name
            rec, keeper = self.archive(path,staging/(logical.replace('/','__')+'.zst'),1024**3)
            artifacts[logical], keepers[logical] = rec, keeper
            aid = self.g.find_artifact(self.lease,path)
            with self.g.transaction() as state:
                state['leases'][self.lease]['artifacts'][aid]['mutable'] = False
            self.g.bind_keeper(self.lease,aid,keeper); scratch.append(aid)
        require(reader_validator(staging,artifacts,self.selection,self) is True, 'READER_COMPATIBILITY_UNPROVEN')
        registry = self.g.snapshot()['leases'][self.lease]['artifacts']
        scratch = list(dict.fromkeys(scratch + [aid for aid,a in registry.items() if a['date']==date and
                       not a['deleted'] and a['storage_class']==RC.TEMPORARY_EXECUTION_ARTIFACT]))
        receipt = {'receipt_version':'production_single_pass_v100','execution_mode':MODE,
            'second_replay_executed':False,'qualification_package_sha256':QUALIFICATION_SHA,
            'batch_inventory':self.batch_inventory,'decision_date':date,'manifest_sha256':self.manifest,
            'storage_policy_sha256':self.g.policy.sha256,'core_sha256':CORE_SHA,
            'producer_configuration_group':binding['producer_configuration_group'],
            'required_checks':{k:True for k in ('stage12_exact_parity','stage13_exact_parity','candidate_identity',
                'qualified_determinism','reader_compatibility','full_chain_retained')},
            'artifacts':artifacts,'immutable_references':immutable,
            'storage_artifacts':{logical:{k:registry[aid][k] for k in ('storage_class','producer','retention_owner',
                'run_id','manifest_sha256','policy_sha256','stored_sha256','raw_sha256','logical_bytes','allocated_bytes')}
                for logical,aid in keepers.items()}}
        self.atomic_json(staging/'acceptance_receipt.json',receipt)
        self.verify_bound_authorities()
        accepted = self.root/'accepted'/date/l['dates'][date]['attempt_id']
        cp, account = self.publish(staging,accepted,date,inject=inject)
        self.verify_bound_authorities()
        for aid in scratch:
            a = self.g.artifact(self.lease,aid)
            self.g.record_dependency_release(self.lease,aid,'archive_and_reader_validation',owner=l['run_id'],
                evidence_sha256=sha(accepted/'acceptance_receipt.json'),consumed_raw_sha256=a['raw_sha256'])
        records, account = self.cleanup(scratch)
        self.g.finish_date(self.lease,date)
        return {'decision_date':date,'checkpoint':cp,'accounting':account,'cleanup_records':records,
                'second_replay_executed':False,'whole_history_authorized':False}
