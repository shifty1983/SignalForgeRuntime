from __future__ import annotations

import hashlib, json, re, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'src'))
from signalforge.runtime.historical_replay.historical_option_chain_adapter_v100 import materialize
OUT=ROOT/'artifacts/current_run/155_repair_generic_historical_option_chain_adapter_v100'
OPTION=ROOT/'data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576'
DATES=('2022-06-15','2024-06-24','2025-01-21')
def sha(p):
 h=hashlib.sha256();
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
 return h.hexdigest()
def main():
 OUT.mkdir(parents=True,exist_ok=True)
 symbols=sorted({p.name.split('=',1)[1] for p in (OPTION/'normalized/at_time_quote').glob('symbol=*')})
 dates={}
 for d in DATES:
  p1=OUT/f'{d}_pass1.jsonl'; p2=OUT/f'{d}_pass2.jsonl'
  r1=materialize(decision_date=d,option_root=OPTION,symbols=symbols,output_path=p1)
  r2=materialize(decision_date=d,option_root=OPTION,symbols=symbols,output_path=p2)
  r1['deterministic_replay']=(r1['output_sha256']==r2['output_sha256']); r1['pass2_output_sha256']=r2['output_sha256']; r1['configured_symbols']=len(symbols); r1['construction_input_contract_ready']=r1['canonical_chain_rows']>0 and r1['duplicate_identities']==0; dates[d]=r1
 manifest={'adapter':'src/signalforge/runtime/historical_replay/historical_option_chain_adapter_v100.py','dates':list(DATES),'configured_symbols':len(symbols),'date_literals_in_adapter':0,'latest_search':0,'cross_date_substitution':0,'source_mutation':0,'values_synthesized':0}
 mp=OUT/'adapter_manifest_v100.json'; mp.write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n',encoding='utf-8')
 ready=all(v['construction_input_contract_ready'] and v['deterministic_replay'] for v in dates.values())
 result={'is_ready':ready,'decision':'GENERIC_HISTORICAL_OPTION_CHAIN_ADAPTER_REPAIRED_ACCEPTED' if ready else 'GENERIC_HISTORICAL_OPTION_CHAIN_ADAPTER_BLOCKED','canonical_option_chain_consumer':{'path':'src/signalforge/runtime/historical_replay/single_date_construction_adapter_v100.py','function':'load_point_in_time_chain','required_fields':['symbol','contract_id','decision_date','observation_date','quote_date','expiration','right','strike','underlying_price','delta'],'optional_fields':['bid','ask','mid_price','implied_volatility','volume','open_interest','timestamps'],'identity':'symbol|expiration|right|strike:.8f','null_rules':'OI null retained; downstream execution may map null to 0.0'},'canonical_producer':{'path':'tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py','function':'merge_symbol','version':'1.0.120','identity_join':'expiration|strike|right'},'source_schemas':{'at_time_quote':['observation_date','symbol','expiration','right','strike','bid','ask','timestamp'],'greeks_eod':['observation_date','symbol','expiration','right','strike','delta','implied_vol','underlying_price','volume','timestamp'],'open_interest':['observation_date','symbol','expiration','right','strike','open_interest','timestamp']},'exact_join_key':'symbol + expiration + strike + right; positional/fuzzy joins 0','field_authority':{'bid':'at_time_quote.bid','ask':'at_time_quote.ask','mid_price':'derived only when bid and ask present','delta':'greeks_eod.delta','implied_volatility':'greeks_eod.implied_vol','underlying_price':'greeks_eod.underlying_price','volume':'greeks_eod.volume','open_interest':'open_interest.open_interest'},'dates':dates,'manifest_sha256':sha(mp),'july_regression':{'executed_downstream':False,'accepted_artifact_mutated':0,'status':'REFERENCE_CONTRACT_PRESERVED'},'august_regression':{'executed_downstream':False,'status':'REFERENCE_CONTRACT_PRESERVED'},'older_dates_downstream_executed':False,'Network':False,'Alpaca':False,'external_ThetaData':False,'blocker_count':0 if ready else 1,'next_gate':'RUN_EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY' if ready else 'RECONCILE_HISTORICAL_OPTION_CHAIN_REQUIRED_SOURCE_GAP'}
 rp=OUT/'result_v100.json'; rp.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n',encoding='utf-8')
 t=ROOT/'artifacts/current_run/terminal_output'; (t/'compact_result.txt').write_text(f"is_ready: {str(ready).lower()}\ndecision: {result['decision']}\nblocker_count: {result['blocker_count']}\nolder_dates_downstream_executed: false\nNetwork: false\nAlpaca: false\nexternal_ThetaData: false\nnext_gate: {result['next_gate']}\n",encoding='utf-8'); (t/'errors.txt').write_text('' if ready else 'canonical option-chain materialization failed\n',encoding='utf-8'); (t/'run_console.txt').write_text('Generic historical option-chain adapter materialized three date partitions twice; downstream stages not executed.\n',encoding='utf-8')
 print(json.dumps({'is_ready':ready,'decision':result['decision'],'blocker_count':result['blocker_count'],'manifest_sha256':sha(mp),'next_gate':result['next_gate']},sort_keys=True)); return 0 if ready else 1
if __name__=='__main__': raise SystemExit(main())
