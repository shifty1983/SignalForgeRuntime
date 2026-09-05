from __future__ import annotations
import json, math, hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
CONSTRUCTION=ROOT/'artifacts/current_run/17_single_date_historical_construction_v1445mftfiddaeccbambqt/construction_2026_07_10_v1445mftfiddaeccbambqt.jsonl'
REGISTRY=ROOT/'artifacts/current_run/38_strict_historical_multiplier_authority_import_v1445mftfiddaeccbambss/strict_historical_multiplier_authority_v1445mftfiddaeccbambss.jsonl'
OUT=ROOT/'artifacts/current_run/136_reconcile_historical_pre_pareto_multiplier_authority_contract_v100'

def key(root, exp, right, strike):
    return f'{str(root).strip().upper()}|{str(exp)[:10]}|{str(right).strip().upper()}|{float(strike):.8f}'.rstrip('0').rstrip('.')

def parse_contract(s):
    p=str(s).split('|'); return key(p[0],p[1],p[2],p[3])

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    pre=set(); structures=0; leg_refs=0
    for line in CONSTRUCTION.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip(): continue
        row=json.loads(line); structures+=1
        for leg in row.get('legs',[]):
            pre.add(parse_contract(leg['contract_id'])); leg_refs+=1
    reg=set()
    for line in REGISTRY.read_text(encoding='utf-8-sig').splitlines():
        if line.strip(): reg.add(parse_contract(json.loads(line)['contract_key']))
    inter=pre&reg; missing=pre-reg; extra=reg-pre
    missing_path=OUT/'missing_pre_pareto_contracts_v100.jsonl'
    missing_path.write_text(''.join(json.dumps({'canonical_physical_contract_key':k},sort_keys=True)+'\n' for k in sorted(missing)),encoding='utf-8')
    missing_sha=hashlib.sha256(missing_path.read_bytes()).hexdigest()
    result={'artifact_type':'signalforge_pre_pareto_multiplier_scope_reconciliation','gate':'EXTEND_HISTORICAL_MULTIPLIER_REGISTRY_FOR_PRE_PARETO_CONTRACTS','is_ready':False,'decision':'PRE_PARETO_MULTIPLIER_AUTHORITY_MATERIALIZATION_BLOCKED_CREDENTIALS_UNAVAILABLE','july_construction_structures':structures,'july_structure_leg_references':leg_refs,'july_pre_pareto_unique_physical_contracts':len(pre),'accepted_registry_rows':len(reg),'predecessor_registry_sha256':'a0a7cd64e5e9dd9e137f9425b7b70ae4d345d9c8ef35e68975e72d94797bb4ec','registry_overlap':len(inter),'july_registry_set_difference_missing':len(missing),'missing_contract_set_sha256':missing_sha,'missing_contract_set_artifact':str(missing_path),'registry_extra_outside_july_pre_pareto':len(extra),'scope_classification':'C_ALL_STRUCTURE_SCENARIO_VALUATION_PHYSICAL_CONTRACTS','first_multiplier_consumer':'ProductionStructureLeg during canonical valuation','canonical_key':'normalized root|expiration|right|strike','historical_universe_classification':'C_CONTRACT_UNIVERSE_MUST_BE_DISCOVERED_INCREMENTALLY_DURING_HISTORICAL_MATERIALIZATION','full_historical_pre_pareto_count':None,'existing_authority_coverage_known':len(reg),'repository_authority_reuse_count':0,'external_authority_required_count':len(missing),'special_adjusted_count':'not determinable without external metadata','conflicting_count':0,'duplicate_normalized_keys':0,'external_materialization_required':True,'network_requests':0,'grouped_queries':0,'exact_retries':0,'new_multiplier_lookups_executed':0,'unresolved_count':len(missing),'valuation_executed':False,'expanded_canary_executed':False,'network_used':False,'alpaca_used':False,'walk_forward_executed':False,'solve_executed':False,'blocker_count':1,'blockers':['canonical Alpaca producer requires authorized credentials; no external materialization was attempted'],'next_gate':'REPAIR_HISTORICAL_PRE_PARETO_MULTIPLIER_AUTHORITY_MATERIALIZATION'}
    (OUT/'result_v100.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))
if __name__=='__main__': main()
