from __future__ import annotations
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
MISSING=ROOT/'artifacts/current_run/136_reconcile_historical_pre_pareto_multiplier_authority_contract_v100/missing_pre_pareto_contracts_v100.jsonl'
RAW=ROOT/'artifacts/current_run/119_current_date_alpaca_multiplier_materialization_v100/raw_responses'
OUT=ROOT/'artifacts/current_run/137_repair_historical_pre_pareto_multiplier_authority_materialization_v100'
def key(c):
    return f"{str(c.get('underlying_symbol') or '').upper()}|{str(c.get('expiration_date'))[:10]}|{str(c.get('type') or '').upper()}|{float(c.get('strike_price')):.8f}".rstrip('0').rstrip('.')
def main():
    OUT.mkdir(parents=True,exist_ok=True)
    wanted={json.loads(x)['canonical_physical_contract_key'] for x in MISSING.read_text().splitlines() if x.strip()}
    found={}
    for p in RAW.glob('*.json'):
        try: payload=json.loads(p.read_text())
        except Exception: continue
        for c in payload.get('option_contracts',[]):
            try:
                k=key(c)
                if k in wanted and k not in found: found[k]=(c,p)
            except Exception: pass
    reused=[]
    for k,(c,p) in sorted(found.items()):
        reused.append({'canonical_physical_contract_key':k,'option_symbol':c.get('symbol'),'contract_multiplier':float(c.get('size')),'source_authority':'ALPACA_OPTION_CONTRACT_SIZE_RETAINED_RAW','producer_version':'1.0.1','raw_batch_provenance':str(p),'standard_adjusted_classification':'UNCLASSIFIED_FROM_RETAINED_METADATA'})
    rp=OUT/'repository_reused_authority_v100.jsonl'; rp.write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in reused),encoding='utf-8')
    unresolved=sorted(wanted-set(found)); up=OUT/'unresolved_external_contracts_v100.jsonl'; up.write_text(''.join(json.dumps({'canonical_physical_contract_key':k},sort_keys=True)+'\n' for k in unresolved),encoding='utf-8')
    result={'artifact_type':'signalforge_pre_pareto_multiplier_authority_materialization_checkpoint','gate':'REPAIR_HISTORICAL_PRE_PARETO_MULTIPLIER_AUTHORITY_MATERIALIZATION','is_ready':False,'decision':'PRE_PARETO_MULTIPLIER_AUTHORITY_EXTERNAL_RETRIEVAL_REQUIRED','frozen_missing_count':len(wanted),'missing_set_sha256':hashlib.sha256(MISSING.read_bytes()).hexdigest(),'repository_authority_reuse_count':len(reused),'external_authority_required_count':len(unresolved),'grouped_requests':0,'pages':0,'exact_retries':0,'new_alpaca_resolved':0,'remaining_unresolved':len(unresolved),'reused_raw_sha256':hashlib.sha256(rp.read_bytes()).hexdigest(),'unresolved_ledger':str(up),'multiplier_distribution_reused':{'100.0':sum(x['contract_multiplier']==100.0 for x in reused)},'predecessor_mutation_count':0,'valuation_executed':False,'expanded_canary_executed':False,'network_used':False,'alpaca_used':False,'historical_expectancy_executed':False,'walk_forward_executed':False,'solve_executed':False,'blocker_count':1,'blockers':['canonical Alpaca credentials are unavailable; external resolution of remaining contracts was not attempted'],'next_gate':'RESTORE_CANONICAL_ALPACA_RUNTIME_CREDENTIAL_HANDOFF'}
    (OUT/'result_v100.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8'); print(json.dumps(result,indent=2))
if __name__=='__main__': main()
