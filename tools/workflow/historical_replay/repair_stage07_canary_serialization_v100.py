"""Validate only Stage07 using historical source and the repaired runner slice."""
from __future__ import annotations
import argparse
import ast
import gc
import hashlib
import itertools
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'artifacts/current_run/516_repair_canary_v102_stage07_serialization_v100'
FAILED = ROOT / 'artifacts/current_run/515_stage02_to_stage13_recovery_canary_v102'
AUTH = ROOT / 'artifacts/current_run/514_audit_stage02_to_stage13_missing_historical_producer_binding_evidence_v100'
CP = ROOT / 'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints/2021-08-03'
TERM = ROOT / 'artifacts/current_run/terminal_output'
RUNNER = ROOT / 'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py'
PRODUCER = ROOT / 'src/signalforge/runtime/historical_replay/historical_surface_eligibility_adapter_v100.py'
PRODUCER_SHA = '8b9d4ddac5ffa9cf8dfccf28be2f4eea41d4dc2c8f3de2fe008b9fc053c9e11d'
HISTORICAL = AUTH / 'source_snapshots/historical_orchestrator_final_freeze.py'
CONSTRUCTION = FAILED / 'replay_1/2021-08-03/construction.jsonl'
DATE = '2021-08-03'
BEFORE = {}


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def read(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def rel(path): return str(path.relative_to(ROOT)).replace('\\', '/')


def protect(path, expected=None):
    digest = sha(path)
    if expected is not None: assert digest == expected, (rel(path), digest, expected)
    BEFORE[rel(path)] = digest
    return path


def write(name, value):
    path = OUT / name; path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n', encoding='utf-8')


def rows(path):
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if line.strip(): yield json.loads(line)


def exact(stage, path, expected):
    actual = sha(path)
    assert actual == expected, (stage, actual, expected)
    return actual


def event(stage, status, **fields):
    assert stage == 'Stage07' and status == 'EXACT_PARITY'
    print(json.dumps({'stage': stage, 'status': status, **fields}), flush=True)


def audit_io(name, args):
    if name in ['socket.connect', 'socket.getaddrinfo']: raise RuntimeError('network_forbidden')
    targets = []
    if name == 'open':
        path, mode, flags = args
        if isinstance(path, int): return
        if (mode and any(c in mode for c in 'wax+')) or (flags and flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC)): targets=[path]
    elif name in ['os.rename','os.replace']: targets=list(args[:2])
    elif name in ['os.mkdir','os.remove','os.rmdir','os.chmod','os.utime','os.link','os.symlink']: targets=[args[0]]
    for value in targets:
        path=Path(value).absolute()
        if path == OUT or OUT in path.parents: continue
        if path in {TERM/n for n in ['compact_result.txt','errors.txt','run_console.txt']}: continue
        raise RuntimeError('write_outside_stage07_repair:' + str(path))


def compile_operation(name, statements, parameters, namespace, return_expression):
    body = list(statements) + ast.parse('return ' + return_expression).body
    args=ast.arguments(posonlyargs=[], args=[ast.arg(arg=n) for n in parameters], kwonlyargs=[], kw_defaults=[], defaults=[])
    function=ast.FunctionDef(name=name,args=args,body=body,decorator_list=[])
    module=ast.fix_missing_locations(ast.Module(body=[function],type_ignores=[]))
    # This compiled slice contains only the accepted Stage07 classifier, read,
    # split and writer statements. It cannot invoke any full-canary entrypoint.
    for node in ast.walk(module):
        if isinstance(node,ast.ImportFrom):
            assert node.module=='signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100'
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name):
            assert node.func.id not in ['prepare','reconstruct','run_single_date_valuation','transform','main']
    exec(compile(module,name,'exec'),namespace)
    return namespace[name], hashlib.sha256(ast.dump(module,include_attributes=False).encode()).hexdigest()


def reference_operation(namespace):
    tree=ast.parse(HISTORICAL.read_text())
    owner=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='run_historical_decision_date')
    body=next(n.body for n in owner.body if isinstance(n,ast.If) and isinstance(n.test,ast.Name) and n.test.id=='execute')
    start=next(i for i,n in enumerate(body) if isinstance(n,ast.With) and isinstance(n.items[0].context_expr,ast.Call) and isinstance(n.items[0].context_expr.func,ast.Attribute) and isinstance(n.items[0].context_expr.func.value,ast.Name) and n.items[0].context_expr.func.value.id=='construction_path')
    end=next(i for i,n in enumerate(body) if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='surface_record' for x in n.targets))
    selected=body[start:end]
    assert len([n for n in selected if isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Attribute) and n.value.func.attr=='write_text'])==2
    return compile_operation('historical_stage07', selected, ['decision_date','construction_path','surface_path','eligible_path','blocked_path'], namespace, '(eligible_path, blocked_path)')


def repaired_operation(namespace):
    tree=ast.parse(RUNNER.read_text())
    owner=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='reconstruct')
    body=owner.body
    start=next(i for i,n in enumerate(body) if isinstance(n,ast.ImportFrom) and n.module=='signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100')
    end=next(i for i,n in enumerate(body) if isinstance(n,ast.Expr) and isinstance(n.value,ast.Call) and isinstance(n.value.func,ast.Name) and n.value.func.id=='event' and any(isinstance(a,ast.Constant) and a.value=='Stage08_INPUTS' for a in n.value.args))
    selected=body[start:end]
    return compile_operation('repaired_stage07',selected,['date','construction','authority','attempt','m'],namespace,'(eligible, blocked)')


def compare_records(expected, observed):
    count=0; mismatches=[]; expected_keys=set();observed_keys=set();ordered=[hashlib.sha256(),hashlib.sha256()]
    with expected.open('rb') as left,observed.open('rb') as right:
        for index,pair in enumerate(itertools.zip_longest(left,right)):
            a,b=pair
            if a is None or b is None: mismatches.append({'record':index+1,'difference':'row_count'});continue
            x=json.loads(a);y=json.loads(b);count+=1
            keys=[(v['decision_date'],v['candidate_key']) for v in [x,y]]
            expected_keys.add(keys[0]);observed_keys.add(keys[1])
            for h,k in zip(ordered,keys):h.update((json.dumps(k,separators=(',',':'))+'\n').encode())
            # Literal JSON payload equality (excluding only the EOL) proves
            # identical field names, values, types, nulls, numbers/precision,
            # booleans, timestamps, strings and JSON key ordering per record.
            if x != y or a.rstrip(b'\r\n') != b.rstrip(b'\r\n'):
                if len(mismatches)<5:mismatches.append({'record':index+1,'field_differences':[k for k in sorted(set(x)|set(y)) if x.get(k)!=y.get(k)],'literal_payload_equal':a.rstrip(b'\r\n')==b.rstrip(b'\r\n')})
    return {'rows_compared':count,'record_identity_parity':expected_keys==observed_keys,'semantic_parity':not mismatches,'literal_json_payload_parity_excluding_EOL':not mismatches,'ordering_parity':ordered[0].hexdigest()==ordered[1].hexdigest(),'expected_duplicate_count':count-len(expected_keys),'observed_duplicate_count':count-len(observed_keys),'first_record_or_field_mismatches':mismatches,'ordered_record_identity_sha256':ordered[0].hexdigest()}


def byte_comparison(expected,observed):
    offset=0;first=None
    with expected.open('rb') as left,observed.open('rb') as right:
        while True:
            a=left.read(1024*1024);b=right.read(1024*1024)
            if not a and not b:break
            if first is None and a!=b:
                index=next((i for i,(x,y) in enumerate(zip(a,b)) if x!=y),min(len(a),len(b)))
                first={'zero_based_byte_offset':offset+index,'expected_byte':a[index] if index<len(a) else None,'observed_byte':b[index] if index<len(b) else None}
            offset+=len(a)
    def format_info(path):
        count=crlf=lf=0
        with path.open('rb') as f:
            head=f.read(3);f.seek(0)
            for line in f:count+=1;crlf+=line.endswith(b'\r\n');lf+=line.endswith(b'\n') and not line.endswith(b'\r\n')
        with path.open('rb') as f:f.seek(-1,2);tail=f.read(1)
        return {'row_count':count,'encoding':'UTF-8','BOM':head==b'\xef\xbb\xbf','CRLF_row_count':crlf,'LF_only_row_count':lf,'trailing_newline':tail==b'\n','compression':'NONE','container':'JSONL','json_key_ordering':'sort_keys=True','json_separators':['comma_space','colon_space'],'ensure_ascii':True}
    return {'expected':format_info(expected),'observed':format_info(observed),'first_byte_divergence':first,'serialization_parity':first is None,'sha_parity':sha(expected)==sha(observed),'expected_sha256':sha(expected),'observed_sha256':sha(observed)}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    if not args.execute:parser.error('Explicit --execute required; Stage07 only')
    assert sys.platform=='win32' and os.linesep=='\r\n'
    assert OUT.exists() and not (OUT/'result_v100.json').exists(),'Existing result must not be overwritten'
    sys.addaudithook(audit_io)
    previous=read(protect(FAILED/'result_v102.json'))
    assert previous['decision']=='BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102_BLOCKED'
    assert previous['earliest_divergence']['date']==DATE and previous['earliest_divergence']['stage']=='Stage07_ELIGIBLE'
    assert not previous['stage12_execution_success_count'] and not previous['stage13_execution_success_count']
    accepted=read(protect(AUTH/'result_v100.json'))
    assert accepted['decision']=='STAGE02_TO_STAGE13_HISTORICAL_PRODUCER_BINDING_EVIDENCE_PROVEN'
    contract=read(protect(AUTH/'stage_binding_contract_v100.json'))
    seven=next(x for x in contract if x['stage']==7)
    assert seven['classification']=='EXPLICITLY_HASH_BOUND' and seven['run_level_initial_source_sha256']==PRODUCER_SHA
    hashes=read(FAILED/'protected_authority_hashes_v102.json')['before']
    for path,expected in hashes.items():protect(ROOT/path,expected)
    for path in FAILED.rglob('*'):
        if path.is_file():protect(path)
    protect(HISTORICAL,'fff04df650327fff20869e3a2201fae1505b9b48a21de17672bb34e192f56842')
    protect(PRODUCER,PRODUCER_SHA)
    original=(OUT/'original_canary_runner_v102.py.txt').read_bytes()
    assert hashlib.sha256(original).hexdigest()==previous['runner_sha256']
    old_line="    with eligible.open('w', encoding='utf-8', newline='\\n') as yes, blocked.open('w', encoding='utf-8', newline='\\n') as no:"
    new_line="    with eligible.open('w', encoding='utf-8', newline=None) as yes, blocked.open('w', encoding='utf-8', newline=None) as no:"
    old_text=original.decode('utf-8');current=RUNNER.read_text()
    assert old_text.count(old_line)==1 and old_text.replace(old_line,new_line)==current,'Repair must change only the two Stage07 newline parameters'
    compile(current,str(RUNNER),'exec');compile(Path(__file__).read_text(),__file__,'exec')
    metadata=read(protect(CP/'07_SURFACE_ELIGIBILITY.COMPLETE.json'))
    protect(CONSTRUCTION,metadata['construction_sha256'])
    surface=protect(Path(metadata['surface_authority_path']),metadata['surface_authority_sha256'])
    sys.path.insert(0,str(ROOT/'src'))
    from signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100 import classify_construction
    assert classify_construction.__module__=='signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100'
    namespace={'ROOT':ROOT,'json':json,'gc':gc,'rows':rows,'exact':exact,'event':event,'classify_construction':classify_construction}
    historical, historical_ast=reference_operation(dict(namespace))
    repaired,repaired_ast=repaired_operation(dict(namespace))
    reference=OUT/'historical_reference';reference.mkdir()
    expected_paths=historical(DATE,CONSTRUCTION,surface,reference/'surface_valuation_eligible.jsonl',reference/'surface_non_valuatable.jsonl')
    for path,key in zip(expected_paths,['eligible_output_sha256','non_valuatable_output_sha256']):exact('HISTORICAL_STAGE07',path,metadata[key])
    before_comparisons=[]
    for path in expected_paths:
        failed=FAILED/'replay_1'/DATE/path.name
        before_comparisons.append({'partition':path.name,'semantic':compare_records(path,failed),'bytes':byte_comparison(path,failed)})
    assert all(x['semantic']['semantic_parity'] and x['semantic']['record_identity_parity'] and x['semantic']['ordering_parity'] for x in before_comparisons)
    assert all(not x['bytes']['serialization_parity'] and not x['bytes']['sha_parity'] for x in before_comparisons)
    expected_config={'producer_sha256':PRODUCER_SHA,'decision_date':DATE,'construction_sha256':metadata['construction_sha256'],'surface_authority_sha256':metadata['surface_authority_sha256'],'payload':'original candidate dictionary plus authoritative surface_eligibility','split':'valuation_disposition==VALUATION_ELIGIBLE','json_sort_keys':True,'json_default_separators':True,'json_ensure_ascii':True,'encoding':'utf-8','newline_parameter':None,'runtime_platform':'Windows','physical_newline':'CRLF','trailing_newline':True,'compression':'NONE'}
    before_config=dict(expected_config,newline_parameter='\n',physical_newline='LF')
    config_sha=lambda x:hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    after_comparisons=[]; replay_outputs=[]
    for replay in (1,2):
        attempt=OUT/f'stage07_retest_{replay}';attempt.mkdir()
        paths=repaired(DATE,CONSTRUCTION,{'historical_surface_path':rel(surface)},attempt,{'07_SURFACE_ELIGIBILITY.COMPLETE.json':metadata})
        replay_outputs.append(paths)
        for path,expected_path in zip(paths,expected_paths):
            comparisons={'partition':path.name,'replay':replay,'semantic':compare_records(expected_path,path),'bytes':byte_comparison(expected_path,path)}
            assert comparisons['semantic']['semantic_parity'] and comparisons['semantic']['record_identity_parity'] and comparisons['semantic']['ordering_parity']
            assert comparisons['bytes']['serialization_parity'] and comparisons['bytes']['sha_parity']
            after_comparisons.append(comparisons)
        gc.collect()
    deterministic=all(sha(a)==sha(b) for a,b in zip(*replay_outputs));assert deterministic
    authority_after={path:sha(ROOT/path) for path in BEFORE};assert authority_after==BEFORE
    write('semantic_and_byte_comparison_v100.json',{'before_repair':before_comparisons,'after_repair':after_comparisons,'historical_expected_payload_exists':Path(metadata['eligible_output_path']).exists(),'historical_expected_reference':'Exact frozen historical Stage07 statement slice executed against hash-identical Stage06 and same-date surface inputs; both resulting raw SHAs match unchanged original COMPLETE oracles.'})
    write('producer_and_configuration_authority_v100.json',{'binding_classification':seven['classification'],'producer_path':rel(PRODUCER),'producer_sha256':PRODUCER_SHA,'historical_orchestrator_path':rel(HISTORICAL),'historical_orchestrator_sha256':sha(HISTORICAL),'historical_ast_sha256':historical_ast,'repaired_runner_stage07_ast_sha256':repaired_ast,'historical_configuration':expected_config,'failed_runner_configuration':before_config,'historical_configuration_sha256':config_sha(expected_config),'failed_configuration_sha256':config_sha(before_config),'repaired_configuration_sha256':config_sha(expected_config),'configuration_sha_semantics':'Derived canonical JSON fingerprint of observed configuration, not an invented original checkpoint field.'})
    write('protected_authority_hashes_v100.json',{'before':BEFORE,'after':authority_after,'all_equal':True,'intentional_runner_edit':{'path':rel(RUNNER),'before_sha256':hashlib.sha256(original).hexdigest(),'after_sha256':sha(RUNNER)},'failed_attempt_preserved':True})
    result={'gate':'REPAIR_BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE07_SERIALIZATION_V100','is_ready':True,'decision':'BOUNDED_STAGE02_TO_STAGE13_CANARY_V102_STAGE07_SERIALIZATION_REPAIRED','blocker_count':0,'failed_canary_date':DATE,'producer_configuration_group':'VENDOR_SPOT_ONLY','earliest_divergent_stage':'Stage07','expected_producer_binding':'EXPLICITLY_HASH_BOUND: historical_surface_eligibility_adapter_v100.classify_construction; '+PRODUCER_SHA,'observed_producer_binding':'EXPLICITLY_HASH_BOUND: historical_surface_eligibility_adapter_v100.classify_construction; '+PRODUCER_SHA,'expected_configuration_binding':config_sha(expected_config),'observed_configuration_binding':config_sha(expected_config),'failed_configuration_binding':config_sha(before_config),'producer_binding_match':True,'configuration_binding_match':True,'configuration_binding_match_before_repair':False,'expected_row_count':metadata['valuation_eligible_count'],'observed_row_count':after_comparisons[0]['semantic']['rows_compared'],'expected_non_valuatable_row_count':metadata['valid_non_valuatable_count'],'observed_non_valuatable_row_count':after_comparisons[1]['semantic']['rows_compared'],'row_count_parity':True,'record_identity_parity':True,'semantic_parity':True,'ordering_parity':True,'serialization_parity':True,'expected_sha256':metadata['eligible_output_sha256'],'observed_sha256':sha(replay_outputs[0][0]),'sha256_parity':True,'expected_non_valuatable_sha256':metadata['non_valuatable_output_sha256'],'observed_non_valuatable_sha256':sha(replay_outputs[0][1]),'root_cause_classification':'CANARY_RUNNER_NEWLINE_CONFIGURATION_ERROR_SERIALIZATION_ONLY','root_cause_evidence':'Independent frozen historical Stage07 source produces exact original oracles. Failed output has identical record identities, literal JSON field values/types/numeric precision, key and row order; first difference is LF versus CRLF. Windows Path.write_text historical default newline=None was incorrectly replaced by forced LF in the canary writer.','first_byte_divergence_before_repair':before_comparisons[0]['bytes']['first_byte_divergence'],'semantic_parity_before_repair':True,'ordering_parity_before_repair':True,'serialization_parity_before_repair':False,'sha256_parity_before_repair':False,'repair_required':True,'repair_performed':True,'repair_scope':'Only the two Stage07 output streams in the isolated V102 runner: newline=LF changed to newline=None, matching the frozen historical Windows writer. No producer, eligibility, candidate, numeric, ordering or oracle change.','bounded_stage07_retest_passed':True,'deterministic_stage07_replay':deterministic,'stage07_retest_execution_count':2,'independent_historical_stage07_reference_execution_count':1,'historical_checkpoints_modified':False,'canonical_files_changed':False,'historical_candidate_files_changed':False,'performance_recomputed':False,'stage08_or_later_executed':False,'stage12_executed':False,'stage13_executed':False,'stage14_or_later_executed':False,'full_canary_rerun_executed':False,'bulk_recovery_executed':False,'historical_expectancy_executed':False,'selection_or_ranking_executed':False,'accepted_binding_contract_changed':False,'failed_attempt_preserved':True,'protected_authority_count':len(BEFORE),'protected_authority_hashes_unchanged':True,'static_compile_passed':True,'runner_sha256_before':hashlib.sha256(original).hexdigest(),'runner_sha256_after':sha(RUNNER),'gate_status':'CLOSED_DOCUMENTED_ACCEPTED','recommended_next_gate':'EXECUTE_BOUNDED_STAGE02_TO_STAGE13_RECOVERY_CANARY_V102','recommended_next_gate_executed':False,'workflow_reconciliation':'Blocked515 and accepted514 user-authorized records govern the narrow repair; workflow/current501 pointers and lock preserved. Previous blocked package source bytes retained in original_canary_runner_v102.py.txt with the exact original SHA.'}
    package={'repair_runner':{'path':rel(Path(__file__)),'sha256':sha(Path(__file__))},'canary_runner_before':{'path':rel(OUT/'original_canary_runner_v102.py.txt'),'sha256':hashlib.sha256(original).hexdigest()},'canary_runner_after':{'path':rel(RUNNER),'sha256':sha(RUNNER)},'evidence':{rel(OUT/n):sha(OUT/n) for n in ['semantic_and_byte_comparison_v100.json','producer_and_configuration_authority_v100.json','protected_authority_hashes_v100.json']},'payloads':{rel(p):sha(p) for p in expected_paths+tuple(p for pair in replay_outputs for p in pair)}}
    result['package_sha256']=hashlib.sha256(json.dumps(package,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    write('package_manifest_v100.json',dict(package,package_sha256=result['package_sha256']))
    result['result_artifact']=rel(OUT/'result_v100.json');write('result_v100.json',result)
    (TERM/'compact_result.txt').write_text('\n'.join(f'{k}: {json.dumps(v)}' for k,v in result.items())+'\n',encoding='utf-8')
    (TERM/'errors.txt').write_text('',encoding='utf-8');(TERM/'run_console.txt').write_text(json.dumps(result,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result),flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
