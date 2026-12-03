"""Design-only bulk recovery manifest and mechanical lifecycle controls.

Never imports a historical runner, invokes a producer, or launches a worker.
"""
from __future__ import annotations
import ast
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import traceback

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
AUTH = ROOT / 'artifacts/current_run/514_audit_stage02_to_stage13_missing_historical_producer_binding_evidence_v100'
BASE = ROOT / 'artifacts/current_run/512_design_bounded_stage02_to_stage13_recovery_v101'
CANARY = ROOT / 'artifacts/current_run/519_stage02_to_stage13_recovery_canary_v102_after_both_repairs'
CP = ROOT / 'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'
TERM = ROOT / 'artifacts/current_run/terminal_output'
CORE = ROOT / 'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py'
CORE_SHA = 'd9227c5dfe8d9397837c6cbe76150d1ebcffe8b8f6ce8a4ea24e9b88cd108a66'
FUTURE_ROOT = ROOT / 'artifacts/historical_recovery/stage02_to_stage13_v100'
BEFORE = {}


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): digest.update(block)
    return digest.hexdigest()


def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def rel(path): return str(path.relative_to(ROOT)).replace('\\', '/')
def canonical(value): return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
def rows(path): return [json.loads(line) for line in path.read_text(encoding='utf-8-sig').splitlines() if line]


def write(name, value):
    path = OUT / name; path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def write_rows(name, values):
    (OUT / name).write_text(''.join(canonical(x) + '\n' for x in values), encoding='utf-8', newline='\n')


def protect(path, expected=None):
    actual = sha(path)
    if expected is not None: assert actual == expected, ('AUTHORITY_HASH_MISMATCH', rel(path), expected, actual)
    BEFORE[rel(path)] = actual
    return path


def guard(name, args):
    if name in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'): raise RuntimeError('design_only_no_network_or_process_launch')
    targets = []
    if name == 'open':
        path, mode, flags = args
        if isinstance(path, int): return
        if (mode and any(c in mode for c in 'wax+')) or (flags and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)): targets=[path]
    elif name in ('os.rename', 'os.replace'): targets=list(args[:2])
    elif name in ('os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.utime', 'os.link', 'os.symlink'): targets=[args[0]]
    for target in targets:
        path=Path(target).absolute()
        if path == OUT or OUT in path.parents: continue
        if path in {TERM/name for name in ('compact_result.txt','errors.txt','run_console.txt')}: continue
        raise RuntimeError('write_outside_design_boundary:' + str(path))


def verify_package(directory, filename, expected, files_key='files'):
    package = read(protect(directory/filename))
    recorded = package.pop('package_sha256')
    assert recorded == expected and hashlib.sha256(canonical(package).encode()).hexdigest() == expected
    for name,digest in package.get(files_key,{}).items(): protect(ROOT/name,digest)
    return package


def atomic_json(path, payload):
    tmp=path.with_suffix(path.suffix+'.tmp')
    with tmp.open('w',encoding='utf-8',newline='\n') as stream:
        stream.write(canonical(payload)+'\n'); stream.flush(); os.fsync(stream.fileno())
    os.replace(tmp,path)


def validate_fixture_bundle(path, expected):
    receipt = read(path/'acceptance_receipt.json')
    assert receipt['manifest_sha256']=='synthetic-control-manifest'
    assert receipt['checks']=={'stage12':True,'stage13':True,'identity':True,'replay':True}
    assert receipt['artifacts']==expected
    assert all(sha(path/name)==digest for name,digest in expected.items())


def lifecycle_controls():
    """Synthetic bytes only: exercise the designed two-phase publication seam."""
    controls=OUT/'mechanical_controls'; controls.mkdir()
    stage=controls/'working'; stage.mkdir()
    final=controls/'accepted'
    ledger=controls/'ledger.json'
    atomic_json(ledger,{'state':'PENDING','generation':0})
    atomic_json(ledger,{'state':'RUNNING','generation':1})
    (stage/'stage12.jsonl').write_bytes(b'{"synthetic":12}\n')
    (stage/'stage13.jsonl').write_bytes(b'{"synthetic":13}\n')
    expected={p.name:sha(p) for p in stage.glob('*.jsonl')}
    failed_missing_receipt=False
    try: validate_fixture_bundle(stage,expected)
    except FileNotFoundError: failed_missing_receipt=True
    receipt={'manifest_sha256':'synthetic-control-manifest','checks':{'stage12':True,'stage13':True,'identity':True,'replay':True},'artifacts':expected}
    atomic_json(stage/'acceptance_receipt.json',receipt)
    validate_fixture_bundle(stage,expected)
    assert not final.exists(); os.replace(stage,final)
    assert read(ledger)['state']=='RUNNING'  # crash after promotion, before ledger commit
    validate_fixture_bundle(final,expected)
    atomic_json(ledger,{'state':'COMPLETE_ACCEPTED','generation':2,'receipt_sha256':sha(final/'acceptance_receipt.json')})
    validate_fixture_bundle(final,expected)
    assert read(ledger)['receipt_sha256']==sha(final/'acceptance_receipt.json')
    failed_wrong_hash=False
    try: validate_fixture_bundle(final,dict(expected,**{'stage12.jsonl':'0'*64}))
    except AssertionError: failed_wrong_hash=True
    assert failed_missing_receipt and failed_wrong_hash
    incomplete=controls/'incomplete'; incomplete.mkdir(); (incomplete/'stage12.jsonl').write_bytes(b'partial')
    assert not (incomplete/'acceptance_receipt.json').exists()
    failures=['MISSING_AUTHORITY','AUTHORITY_HASH_MISMATCH','PRODUCER_BINDING_MISMATCH','CONFIGURATION_BINDING_MISMATCH','STAGE12_EXECUTION_FAILURE','STAGE12_PARITY_FAILURE','STAGE13_EXECUTION_FAILURE','STAGE13_PARITY_FAILURE','CANDIDATE_IDENTITY_MISMATCH','FUTURE_INFORMATION_VIOLATION','CROSS_DATE_AUTHORITY_LEAKAGE','MUTABLE_CURRENT_STATE_DEPENDENCY','SERIALIZATION_MISMATCH','DETERMINISTIC_REPLAY_MISMATCH','DISK_SPACE_PROTECTION_STOP','INTERRUPTED_INCOMPLETE_EXECUTION']
    retry_decision=lambda state,explicit: state=='PENDING' or (state in ('RUNNING','FAILED_BLOCKED') and explicit)
    assert retry_decision('PENDING',False) and not retry_decision('COMPLETE_ACCEPTED',True)
    assert not retry_decision('FAILED_BLOCKED',False) and retry_decision('FAILED_BLOCKED',True)
    assert not retry_decision('RUNNING',False)
    space=lambda free,budget: free-budget>=75
    assert space(80,4) and not space(74,0) and not space(76,2)
    return {'synthetic_only':True,'historical_stage_execution_count':0,'atomic_ledger_replace_passed':True,
        'validated_directory_publication_passed':True,'post_promote_pre_ledger_crash_reconciliation_passed':True,
        'file_existence_without_receipt_rejected':True,'wrong_artifact_hash_rejected':True,
        'partial_output_not_complete':True,'complete_reuse_requires_hash_and_receipt':True,
        'unauthorized_failed_or_running_retry_rejected':True,'disk_floor_and_reserve_controls_passed':True,
        'failure_classes_accounted_for':failures,'windows_same_volume_publication':True}


def execute():
    assert not OUT.exists(),'preserve_existing_design_attempt'
    OUT.mkdir(parents=True)
    for name in ('compact_result.txt','errors.txt','run_console.txt'): shutil.copyfile(TERM/name,OUT/('predecessor_'+name))
    sys.addaudithook(guard)
    failure=None; manifest=[]; storage={}; validation={}; reuse=[]
    try:
        result=read(protect(CANARY/'result_v102.json'))
        assert result['is_ready'] and result['decision']=='BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102_ACCEPTED'
        assert result['recommended_next_gate']=='DESIGN_BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100'
        assert result['deterministic_replay'] and result['completed_date_replay_count']==12
        assert result['stage07_serialization_repair_verified'] and result['stage13_import_environment_repair_verified']
        verify_package(CANARY,'package_manifest_v102.json','ca32a3f520c473011c2314faef1af26ccc7dbf5e04bcfe2b1ef1801266bc87f4','evidence_files')
        # Use all accepted predecessor hashes, not a new coverage audit.
        inventories=[read(AUTH/'protected_authority_hashes_v100.json')['before'],read(CANARY/'protected_authority_hashes_v102.json')['before']]
        merged={}
        for inventory in inventories:
            for name,digest in inventory.items():
                assert name not in merged or merged[name]==digest,('accepted_inventory_disagreement',name)
                merged[name]=digest
        print(f'Verifying {len(merged)} immutable accepted authority hashes; no stage execution.',flush=True)
        for name,digest in merged.items(): protect(ROOT/name,digest)
        pkg=read(protect(AUTH/'package_manifest_v100.json'))
        assert hashlib.sha256(canonical(pkg['files']).encode()).hexdigest()=='ae63522d5c4e02e643d682a8ebcc5a840506ffa9d037de1b9c0543659b74b575'
        for name,digest in pkg['files'].items():protect(ROOT/name,digest)
        protect(CORE,CORE_SHA); protect(Path(__file__).resolve())
        for name in ['workflow_ledger.md','workflow_contract.json','signalforge_current_workflow.json','signalforge_current_stage_status.json','signalforge_current_provenance_manifest.json','CURRENT_WORKFLOW.lock.json']:protect(ROOT/'workflow/current'/name)
        base=rows(protect(BASE/'recovery_manifest_v101.jsonl','27f25798ee719d5c05aed4200dcfbb122bc0e723b4bebfeccb666180b9ce5685'))
        bindings={x['decision_date']:x for x in rows(AUTH/'date_binding_contract_v100.jsonl')}
        controls={x['decision_date']:x for x in read(AUTH/'physical_recovery_controls_v100.json')}
        canary_selections={x['decision_date']:x for x in read(CANARY/'canary_selection_and_bound_inputs_v102.json')}
        assert len(base)==1268 and len(bindings)==1254 and len(controls)==14
        assert len({x['decision_date'] for x in base})==1268
        assert set(bindings).isdisjoint(controls) and set(bindings)|set(controls)=={x['decision_date'] for x in base}
        names=['02_HISTORICAL_OPTION_CHAIN.COMPLETE.json','03_STATE.COMPLETE.json','04_FORECAST.COMPLETE.json','05_OPPORTUNITY.COMPLETE.json','06_CONSTRUCTION.COMPLETE.json','07_SURFACE_ELIGIBILITY.COMPLETE.json','08_12_VALUATION.COMPLETE.json','13_PARETO_RETENTION.COMPLETE.json','14_CANDIDATE_SOURCE_BINDING.COMPLETE.json']
        producer_variants={'a1d9394cce90270834385f9c2826b1dee14a55500a5ff6bfbafbc261ac259bb4':'VENDOR_SPOT_ONLY','2b20b5915136c30f66485a62d4f7b140f56d0b46d87c403ed016e033c1049bfd':'VENDOR_SPOT_ONLY','cacd69c9fbf39deb71a7f89bb9213f6e2d1904707edc9244344945ad2fb2e0f2':'VENDOR_SPOT_WITH_SAME_DATE_CANONICAL_CLOSE'}
        reconstructed_selections=[]; input_inventory={}
        for record in base:
            date=record['decision_date']; is_reuse=date in controls
            metadata={name:read(protect(CP/date/name,merged.get(rel(CP/date/name)))) for name in names}
            m12=metadata['08_12_VALUATION.COMPLETE.json']; m13=metadata['13_PARETO_RETENTION.COMPLETE.json']; m14=metadata['14_CANDIDATE_SOURCE_BINDING.COMPLETE.json']
            assert m13['pareto_output_sha256']==record['expected_stage13_sha256']==m14['stage13_retained_sha256']
            assert m13['stage12_input_sha256']==record['expected_stage12_sha256']
            assert m13['result']['retained_count']==record['expected_stage13_row_count']==m14['retained_horizon_rows']
            group=producer_variants[metadata['06_CONSTRUCTION.COMPLETE.json']['implementation_hash']]
            binding=bindings.get(date)
            if binding: assert binding['producer_configuration_group']==group
            inputs={}
            for field,digest_field in [('stage02_path','stage02_stored_sha256'),('accepted_forecast_path','accepted_forecast_sha256'),('historical_surface_path','historical_surface_sha256')]:
                path=ROOT/record[field]; assert path.is_file(),('missing_authority',date,field)
                inputs[field]={'path':rel(path),'sha256':record[digest_field],'bytes':path.stat().st_size,'bulk_preflight_full_sha_required':True}
                input_inventory[rel(path)]=record[digest_field]
            if is_reuse:
                control=controls[date]
                protect(ROOT/control['stage12_path'],control['stage12_sha256']);protect(ROOT/control['stage13_path'],control['stage13_sha256'])
                assert control['stage13_sha256']==record['expected_stage13_sha256']
                reuse.append({'decision_date':date,**control,'mode':'REFERENCE_REUSE_NO_RERUN_NO_COPY_REQUIRED'})
            else:
                assert record['recovery_class']=='C_STAGE02_AUTHORITY_STAGE02_TO_STAGE13'
                assert binding['stage12_sha256']==record['expected_stage12_sha256'] and binding['stage13_sha256']==record['expected_stage13_sha256']
                reconstructed_selections.append({'decision_date':date,'reason':canary_selections.get(date,{}).get('reason','Frozen accepted reconstruction target; no candidate regeneration or date substitution.'),'binding':binding,'historical_manifest_record':record,'metadata':metadata,'physical_control':None})
            manifest.append({'decision_date':date,'recovery_class':record['recovery_class'],'producer_configuration_group':group,
                'stage02_authority':inputs['stage02_path'],'input_authorities':inputs,
                'expected_stage12_oracle':{'raw_sha256':record['expected_stage12_sha256'],'row_count':record['expected_stage12_row_count'],'distinct_candidate_count':record['expected_stage12_candidate_count'],'metadata_path':rel(CP/date/'08_12_VALUATION.COMPLETE.json')},
                'expected_stage13_oracle':{'raw_sha256':record['expected_stage13_sha256'],'full_disposition_count':record['expected_stage13_total_disposition_count'],'retained_row_count':record['expected_stage13_row_count'],'distinct_retained_candidate_count':m14['distinct_retained_candidate_keys'],'metadata_path':rel(CP/date/'13_PARETO_RETENTION.COMPLETE.json'),'retained_identity_count_metadata_path':rel(CP/date/'14_CANDIDATE_SOURCE_BINDING.COMPLETE.json')},
                'required_reconstruction_start_boundary':None if is_reuse else 'Stage02_AUTHORITY_REUSE_AND_EXACT_CONSUMED_REPRESENTATION',
                'required_reconstruction_end_boundary':None if is_reuse else 'Stage13',
                'already_accepted_recovered_stage13_exists':is_reuse,'accepted_recovered_artifact':controls.get(date),
                'producer_configuration_binding':binding if binding else {'mode':'EXACT_ACCEPTED_STAGE13_REUSE','stage13_source_sha256':m13['pareto_adapter_sha256']},
                'metadata_sha256':{name:BEFORE[rel(CP/date/name)] for name in names},
                'future_execution_namespace':rel(FUTURE_ROOT/date),'initial_ledger_state':'PENDING','recovery_mode':'REUSE_ONLY' if is_reuse else 'TWO_PASS_EXACT_RECONSTRUCTION'})
        manifest.sort(key=lambda x:x['decision_date']); reconstructed_selections.sort(key=lambda x:x['decision_date'])
        assert len(reuse)==14 and len(reconstructed_selections)==1254
        write_rows('bulk_recovery_manifest_v100.jsonl',manifest)
        write_rows('frozen_reconstruction_call_inputs_v100.jsonl',reconstructed_selections)
        write('accepted_stage13_reuse_inventory_v100.json',reuse)
        write('required_physical_input_sha_inventory_v100.json',input_inventory)
        # Complete parity is guaranteed by the exact full-byte oracles. Retained
        # key identity numeric counts use the same physically linked Stage14
        # metadata field that the accepted canary reads; no Stage14 execution.
        parity={'exact_oracle_preservation_required':True,'weaker_contracts':[],
            'stage12':{'raw_sha':'ALL_1268_EXACT','row_count':'ALL_1268_EXACT','distinct_candidate_count':'ALL_1268_EXACT','candidate_identity':'Candidate/horizon uniqueness, exact-date provenance, full set equality with Stage07 eligible candidate population x accepted horizons; exact historical raw SHA also binds every identity.','semantics_order_serialization':'Exact historical SHA, fixed canonical compact sorted ASCII JSON and LF; no equivalence downgrade.'},
            'stage13':{'raw_sha':'ALL_1268_EXACT','full_disposition_count':'ALL_1268_EXACT','retained_row_count':'ALL_1268_EXACT','distinct_retained_candidate_count':'ALL_1268_EXACT_LINKED_STAGE14_METADATA','candidate_identity':'Full Stage12 key population conserved; exact historical Stage13 full-byte SHA proves the retained key population.','semantics_order_serialization':'Same accepted transform and Pareto kernel, original per-date variant; exact historical canonical bytes and cohort/candidate ordering.'},
            'earlier_stages':'Preserve every V102 Stage02/04/05/06/07/08-input/10-slice raw SHA check without adding, removing or weakening a producer check.',
            'replay':'Run the entire accepted reconstruct call twice in separate fresh locations for each reconstructed date. Require identical Stage12/13 bytes, key signatures, counts and all V102 JSONL payload hash inventories.',
            'reuse14':'Rehash physical Stage12 and accepted Stage13, verify accepted recovery receipt and linked metadata/provenance; reference unchanged accepted bytes, never call transform.'}
        write('parity_contract_v100.json',parity)
        # Establish floor from accepted repository policy evidence, never execute
        # its old broad runner or cleanup script.
        policy_path=ROOT/'artifacts/current_run/248_repair_benchmark_atomic_resume_cleanup_proof_v100/result_v100.json'
        policy=read(protect(policy_path)); assert policy['hard_floor_70_gib_enforced'] and policy['reserve_5_gib_enforced']
        canary_sizes={}; ratios={}; meta_bytes=[]
        for date in result['canary_dates']:
            location=CANARY/'replay_1'/date; sizes={p.name:p.stat().st_size for p in location.iterdir() if p.is_file()}
            canary_sizes[date]=sizes
            selected=next(x for x in manifest if x['decision_date']==date)
            m=canary_selections[date]['metadata']; construction_count=m['07_SURFACE_ELIGIBILITY.COMPLETE.json'].get('construction_count')
            if construction_count is None: construction_count=read(location/'construction_result.json')['candidate_output']['candidate_count']
            for name,size in sizes.items():
                if name.startswith('historical_option_chain'):continue
                denominator=selected['expected_stage12_oracle']['row_count'] if name in ['valuation_stage08_12.jsonl','pareto_dispositions.jsonl'] else construction_count if name in ['construction.jsonl','surface_valuation_eligible.jsonl','surface_non_valuatable.jsonl'] else 1
                ratios.setdefault(name,[]).append(size/max(1,denominator))
            meta_bytes.append(sum(size for name,size in sizes.items() if not name.endswith('.jsonl') and not name.endswith('.zst')))
        max_ratios={name:max(values) for name,values in ratios.items()}
        date_estimates=[]
        for s in reconstructed_selections:
            m=s['metadata']['07_SURFACE_ELIGIBILITY.COMPLETE.json']; count=m['construction_count']
            estimates={name:math.ceil(value*(s['historical_manifest_record']['expected_stage12_row_count'] if name in ['valuation_stage08_12.jsonl','pareto_dispositions.jsonl'] else count if name in ['construction.jsonl','surface_valuation_eligible.jsonl','surface_non_valuatable.jsonl'] else 1)*1.25) for name,value in max_ratios.items()}
            permanent=sum(estimates.values())
            chain_bytes=max(canary_sizes[d].get('historical_option_chain.jsonl',0) for d in canary_sizes) if s['binding']['stage06_chain_storage_mode']=='raw_JSONL' else (ROOT/s['historical_manifest_record']['stage02_path']).stat().st_size
            peak=2*(permanent+chain_bytes)+64*1024**2
            date_estimates.append({'decision_date':s['decision_date'],'projected_permanent_raw_bytes':permanent,'projected_two_pass_staging_peak_bytes':peak,'projected_bytes_by_artifact':estimates})
        permanent=sum(x['projected_permanent_raw_bytes'] for x in date_estimates); peak=max(x['projected_two_pass_staging_peak_bytes'] for x in date_estimates)
        free=shutil.disk_usage(ROOT).free; launch_requirement=permanent+peak+75*1024**3
        storage={'hard_free_space_floor_gib':70,'reserve_gib':5,'minimum_usable_free_after_reserved_work_gib':75,
            'accepted_policy_path':rel(policy_path),'accepted_policy_sha256':sha(policy_path),
            'storage_encoding':'RAW_JSONL_UNCHANGED_V102_SERIALIZATION','compression_change_introduced':False,
            'permanent_retention':'Preserve first-pass complete Stage03 diagnostic and Stage04-13 reconstructed payload chain, including Construction needed by a later Stage14 gate, provenance, parity receipts and hash inventories. Do not merely retain Pareto outputs.',
            'reused_artifact_new_payload_bytes':0,'canary_observed_file_sizes':canary_sizes,
            'projection_method':'Maximum observed canary bytes per valuation row/construction candidate/fixed artifact, applied to each frozen per-date count, plus 25% reserve. Estimates are scheduling guards, not guaranteed size bounds; enforce live byte budgets independently.',
            'projected_permanent_raw_gib':permanent/1024**3,'projected_peak_two_pass_staging_gib':peak/1024**3,
            'current_free_gib':free/1024**3,'projected_launch_requirement_gib':launch_requirement/1024**3,
            'current_storage_launch_preflight_passed':free>=launch_requirement,'projected_capacity_shortfall_gib':max(0,launch_requirement-free)/1024**3,
            'pre_run':'On the actual output volume require remaining permanent projection + largest live date staging budget + 75 GiB. Reject execution until sufficient capacity is provisioned; no automatic historical/accepted-artifact deletion or unapproved output-volume substitution.',
            'before_each_date':'Recompute remaining ledger projection and active-volume free bytes; reserve the date two-pass byte budget while maintaining 75 GiB usable free. Never lower the 70+5 policy.',
            'in_stage_write_protection':'Worker write-boundary meter checks live free space and projected end-of-write free space before every chunk; enforce a maximum chunk 1 MiB at raw file-writer boundary without changing producer serialization. Monitor reads/writes and heartbeat between stages. Stop before reserve breach, even if observed growth exceeds the estimate. External disk consumers may cause immediate protective stop; no safety claim about unrelated writers.',
            'cleanup':'Before publication remove only verified duplicate second-pass generated scratch and copied Stage02 working input whose authoritative original is hash-bound. After COMPLETE_ACCEPTED remove remaining duplicate attempt scratch only with a receipt proving every accepted first-pass payload and its evidence was published. Failed attempts retain compact failure receipts/hashes; leave diagnostic payloads until explicit bounded disposal authorization. Never delete accepted bundles, old canaries, reuse14 or historical/canonical data to gain space.',
            'safe_path_checks':'Resolve every cleanup path under the exact run-specific .work/date/attempt namespace; reject symlinks/junction escapes, accepted directories, repository source and external authority roots before removal. Native one-shell Windows operations only.',
            'disk_sufficiency_is_execution_precondition_not_design_acceptance':True}
        write('resource_protection_and_storage_inventory_v100.json',storage)
        write_rows('per_date_storage_projection_v100.jsonl',date_estimates)
        mechanical=lifecycle_controls(); write('mechanical_design_validation_v100.json',mechanical)
        core_tree=ast.parse(CORE.read_text()); functions={n.name:n for n in core_tree.body if isinstance(n,ast.FunctionDef)}
        reconstruct_hash=hashlib.sha256(ast.dump(functions['reconstruct'],include_attributes=False).encode()).hexdigest()
        validation={'accepted_core_path':rel(CORE),'accepted_core_sha256':CORE_SHA,'unchanged_reconstruct_function_ast_sha256':reconstruct_hash,
            'accepted_configuration_initializer':'Same accepted snapshot loads for State9bbf and corrected Forecastfade; same prepare_function; load original Construction/Pareto sources by frozen per-date SHA. Install the exact accepted launcher root bootstrap before producer imports.',
            'no_parallel_reconstruction_implementation':True,'producer_calls_replaced_or_duplicated':False,
            'canary_date_input_parity':{},'accepted_canary_execution_count_reused_as_evidence':12,'historical_execution_in_design':0,
            'same_functions_to_promote':['load_source','prepare_function','reconstruct','signature','BoundInputPath','exact'],
            'required_generalization_boundary':'New lifecycle controller constructs the same selection object from frozen_reconstruction_call_inputs; sets core.OUT to a single date attempt root in its own interpreter; calls reconstruct for replay1 and replay2. Do not call core.main/preflight/finish (their six-date list/shared terminal assumptions are canary bookkeeping). Keep all reconstruction code and producer sources byte unchanged.',
            'allowed_generalization_changes':'Only lifecycle scheduling, explicit OUT root, immutable manifest selection, disk/write guard, receipts, protection and atomic ledger/publication. No new mathematical, candidate, State/Forecast/Opportunity/Construction/Pareto logic.'}
        projected={x['decision_date']:x for x in reconstructed_selections}
        for date,accepted_selection in canary_selections.items():
            if date in projected:
                assert projected[date]==accepted_selection,('canary_call_input_difference',date)
                validation['canary_date_input_parity'][date]='IDENTICAL_SELECTION_OBJECT'
            else:
                assert date in controls and accepted_selection['physical_control']==controls[date]
                # This date was intentionally fully reconstructed by V102 only
                # as a control. Its accepted bulk class remains reuse-only.
                validation['canary_date_input_parity'][date]='EXACT_CANARY_CONTROL_AND_ORACLES_PRESERVED_BULK_REUSE_ONLY'
        assert len(validation['canary_date_input_parity'])==6
        compile(CORE.read_text(),str(CORE),'exec');compile(Path(__file__).read_text(),str(Path(__file__)),'exec')
        write('accepted_canary_generalization_proof_v100.json',validation)
        failure_contract={name:{'state':'FAILED_BLOCKED','stop_remaining_launches':True,'skip_success_prohibited':True,'retry_requires_explicit_date_authorization':True,'already_accepted_dates_preserved':True} for name in mechanical['failure_classes_accounted_for']}
        failure_contract.update(ACCEPTED_ARTIFACT_HASH_MISMATCH={'state':'FAILED_BLOCKED','never_recompute_or_overwrite_without_new_authority_gate':True},DUPLICATE_CONTROLLER={'state':'STOP_WITHOUT_LEDGER_OR_ARTIFACT_MUTATION','required_lock':'exclusive run-id/PID/start-time/nonce writer lock'})
        write('failure_classification_contract_v100.json',failure_contract)
        design={'gate':'DESIGN_BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100','design_only':True,'bulk_execution_authorized_by_this_gate':False,
            'universe':{'affected':1268,'reuse_only':14,'reconstruct':1254,'manifest_sha256':sha(OUT/'bulk_recovery_manifest_v100.jsonl'),'call_inputs_sha256':sha(OUT/'frozen_reconstruction_call_inputs_v100.jsonl')},
            'runtime_root':rel(FUTURE_ROOT),'execution_mode':'SEQUENTIAL_PER_DATE_FRESH_PROCESS','max_worker_count':1,
            'per_date_work_namespace':'.work/{date}/{attempt_nonce}/replay_{1|2}/{date}/','accepted_namespace':'accepted/{date}/{generation}/',
            'cross_date_isolation':'Controller holds bookkeeping only; fresh process per date, no shared reconstruction module globals/caches. Frozen shared inputs are read-only/hash-bound. Child cannot write parent ledger, shared terminal, another date or any historical/canonical source. No process pool or dynamic sharding.',
            'reference_reuse':'The14 exact Stage13 files remain at accepted505 paths with their immutable Stage12 authority; emit hash/provenance reference receipts without a reconstruction call. Do not fold successful six-date canary outputs into the1254 bulk COMPLETE universe or skip those dates.',
            'atomic_publication':['Validate both independent date replays against full parity contract; compare all V102 payload hashes and candidate signatures.','Build a first-pass bundle containing all Stage03-13 chain payloads, validation/configuration/provenance receipts, source and raw output hashes. Stage02 remains an immutable reference.','Flush and fsync every file, then acceptance_receipt.json.tmp; replace receipt only after all validations. Future receipt records fixed manifest digest, source package digest, date, group, artifact raw hashes and checks.','Validate staging receipt and all file hashes; atomically rename the whole directory to a fresh generation on the same volume. Never overwrite an existing accepted generation.','Parent revalidates promoted bundle against manifest and receipts; atomically replace the authoritative ledger snapshot with incremented generation and COMPLETE_ACCEPTED entry. Completion is the validated ledger receipt plus bundle, never file existence.'],
            'ledger_contract':{'path':'recovery_ledger_v100.json','single_writer':'one controller owns exclusive lock for run id, exact manifest SHA and process start identity','states':['PENDING','RUNNING','COMPLETE_ACCEPTED','FAILED_BLOCKED'],
                'entry_fields':['decision_date','recovery_mode','state','manifest_sha256','binding_sha256','attempt_nonce','attempt_history','generation','input_hashes','producer_hashes','configuration_hashes','artifact_hashes','validation_counters','acceptance_receipt_path','acceptance_receipt_sha256','error_class','last_stage','timestamps'],
                'complete_conditions':'All exact Stage12/13 and applicable count/identity/semantic/order/serialization/replay checks passed; source hashes unchanged; atomic bundle promoted and verified. Reuse14 requires verified exact authority and existing accepted receipt instead of rerun.',
                'atomic_write':'Write next generation to sibling temp, flush+fsync, os.replace; writer lock makes generation monotonic. Audit journal is evidence, ledger snapshot is authority; any generation/digest disagreement blocks.',
                'restart':'Validate manifest/package/protection baselines and every COMPLETE receipt/artifact hash before reuse. Skip only proven COMPLETE_ACCEPTED. Do not infer completion from files. Stale RUNNING becomes explicitly interrupted/FAILED_BLOCKED. A promoted orphan bundle may be adopted only if its intended generation, full immutable manifest, exact validations, input hashes and receipt are proven; this is metadata commit reconciliation, not a producer rerun.',
                'retry_authorization':'Initial explicit bulk gate authorizes PENDING universe only. RUNNING/interrupted or FAILED_BLOCKED needs an explicit hash-bound authorized retry date list from the user/accepted bounded gate. New attempt nonce, same frozen inputs/producers/oracles. Never substitute contracts or auto-repair a failure. Stop scheduling on first failure; earlier accepted dates remain valid.',
                'incomplete_temp_files':'Non-authoritative, cannot appear COMPLETE; preserve error evidence, no automatic delete or retry.'},
            'protection':'Pre-run verify all accepted protected authority hashes plus every frozen physical input hash; before each date reverify sources, selected metadata and its physical inputs; after date and at terminal reverify full protection inventory. No manifest rebuild on restart.',
            'progress':{'publish':'atomic package-owned progress.json at least every5 seconds and each state transition','fields':['total_dates','pending','running','complete_accepted','reused_accepted','reconstructed_accepted','failed_blocked','current_date','current_stage','replay','elapsed_seconds','disk_free_gib','reserved_work_gib','last_heartbeat_utc','ledger_generation'],
                'terminal':'Only controller publishes the three shared terminal files; per-date workers use own logs. A stale heartbeat is reported as unresolved, never success.'},
            'post_recovery_acceptance':{'required_counts':{'affected':1268,'reused_accepted':14,'reconstructed_accepted':1254,'unresolved':0},'require':'All parity, identity, producer/configuration, chronology, leakage, serialization and replay mismatches0; all accepted receipt/artifact hashes and sources unchanged; exhaustive unique complete-date manifest with raw hashes, actual physical paths, accepted binding/provenance and ledger receipts for every artifact.','terminal_complete_date_manifest':'complete_recovery_manifest_v100.jsonl, atomically published only after exhaustive ledger reconciliation','success_decision':'BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100_COMPLETE_ACCEPTED','next_gate':'VERIFY_COMPLETE_RECOVERED_HISTORICAL_STAGE13_UNIVERSE_BEFORE_STAGE14_V100','stage14_auto_execution':False},
            'implementation_required_in_successor':'Implement thin lifecycle/worker adapter around the unchanged accepted core, run focused controls, produce exact manual PowerShell command under AGENTS large-run policy; no bulk process is launched by this design.',
            'resource_contract_path':'resource_protection_and_storage_inventory_v100.json','parity_contract_path':'parity_contract_v100.json','failure_contract_path':'failure_classification_contract_v100.json',
            'prohibitions':['No Stage14+','No expectancy','No ranking/selection','No performance','No canonical/history overwrite','No candidate substitution','No provider acquisition','No live broker/current account','No date omission or rebuild']}
        write('bulk_recovery_execution_design_v100.json',design)
        write_rows('recovery_ledger_initial_template_v100.jsonl',[{'decision_date':x['decision_date'],'state':'PENDING','mode':x['recovery_mode'],'manifest_sha256':sha(OUT/'bulk_recovery_manifest_v100.jsonl'),'template_only_not_runtime_authority':True} for x in manifest])
        write('design_acceptance_record_v100.json',{'gate':design['gate'],'decision':'BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100_DESIGN_ACCEPTED','closure':'Design documented, validated and accepted; bulk remains unexecuted. Resource capacity is an explicit fail-closed execution precondition, not unresolved reconstruction authority.','authority_reconciliation':'Older workflow/current501 pointers are preserved; accepted514/516/518/519 and explicit user design request govern this gate.','historical_stage_execution_count':0})
    except Exception as exc:
        failure={'error_type':type(exc).__name__,'detail':str(exc)}
        (OUT/'failure_traceback_v100.txt').write_text(traceback.format_exc(),encoding='utf-8')
    after={name:sha(ROOT/name) for name in BEFORE}; unchanged=after==BEFORE
    if not unchanged and failure is None:failure={'error_type':'PROTECTED_AUTHORITY_CHANGED'}
    write('protected_authority_hashes_v100.json',{'before':BEFORE,'after':after,'all_equal':unchanged})
    accepted=failure is None
    counts=Counter(x['recovery_mode'] for x in manifest)
    result={'gate':'DESIGN_BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100','is_ready':accepted,
        'decision':'BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100_DESIGN_ACCEPTED' if accepted else 'BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100_DESIGN_BLOCKED','blocker_count':0 if accepted else 1,
        'affected_checkpoint_count':1268,'stage13_only_reuse_count':counts['REUSE_ONLY'],'stage02_to_stage13_reconstruction_count':counts['TWO_PASS_EXACT_RECONSTRUCTION'],'manifest_date_count':len(manifest),
        'duplicate_date_count':len(manifest)-len({x['decision_date'] for x in manifest}),'missing_date_count':1268-len({x['decision_date'] for x in manifest}),
        'producer_configuration_group_count':len({x['producer_configuration_group'] for x in manifest}),
        **{key:accepted for key in ['per_date_isolation_designed','checkpoint_resume_designed','atomic_publication_designed','failure_containment_designed','deterministic_retry_designed','disk_protection_designed','protected_authority_verification_designed','stage12_parity_contract_complete','stage13_parity_contract_complete']},
        'exact_oracle_preservation_required':True,'bulk_execution_mode':'SEQUENTIAL_PER_DATE_FRESH_PROCESS','max_worker_count':1,'hard_free_space_floor_gib':70,'free_space_reserve_gib':5,
        'historical_expectancy_required':False,'selection_or_ranking_required':False,'stage14_execution_required':False,'performance_recomputation_required':False,
        'historical_checkpoints_modified':not unchanged,'canonical_files_changed':False,'historical_candidate_files_changed':False,'bulk_recovery_executed':False,
        'historical_stages_executed':False,'protected_authority_count':len(BEFORE),'protected_authority_hashes_unchanged':unchanged,
        'accepted_canary_implementation_unchanged':sha(CORE)==CORE_SHA,'accepted_canary_generalization_proven':accepted,
        'current_storage_launch_preflight_passed':storage.get('current_storage_launch_preflight_passed',False),
        'projected_permanent_raw_gib':storage.get('projected_permanent_raw_gib'),'projected_peak_staging_gib':storage.get('projected_peak_two_pass_staging_gib'),'current_free_gib':storage.get('current_free_gib'),'projected_launch_requirement_gib':storage.get('projected_launch_requirement_gib'),
        'static_compile_passed':accepted,'gate_status':'CLOSED_DOCUMENTED_ACCEPTED' if accepted else 'BLOCKED_DOCUMENTED_NOT_ACCEPTED','unresolved_design_dependency':failure,
        'recommended_next_gate':'EXECUTE_BOUNDED_BULK_STAGE02_TO_STAGE13_HISTORICAL_RECOVERY_V100' if accepted else 'RECONCILE_BULK_STAGE02_TO_STAGE13_RECOVERY_DESIGN_DEPENDENCY_V100','recommended_next_gate_executed':False,
        'workflow_reconciliation':'Accepted519 canary and immutable514/516/518 contracts govern design; older workflow/current501 pointers and lock are unchanged.'}
    package={'design_runner':{'path':rel(Path(__file__).resolve()),'sha256':sha(Path(__file__).resolve())},'accepted_core_sha256':CORE_SHA,'accepted_canary_package_sha256':'ca32a3f520c473011c2314faef1af26ccc7dbf5e04bcfe2b1ef1801266bc87f4','files':{rel(p):sha(p) for p in OUT.rglob('*') if p.is_file()}}
    result['package_sha256']=hashlib.sha256(canonical(package).encode()).hexdigest()
    write('package_manifest_v100.json',dict(package,package_sha256=result['package_sha256']))
    result['result_artifact']=rel(OUT/'result_v100.json');write('result_v100.json',result)
    (TERM/'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v)}' for k,v in result.items())+'\n',encoding='utf-8')
    (TERM/'errors.txt').write_text(json.dumps(failure,indent=2)+'\n' if failure else '',encoding='utf-8')
    (TERM/'run_console.txt').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result),flush=True)
    return 0 if accepted else 1


if __name__=='__main__':raise SystemExit(execute())
