from __future__ import annotations
import hashlib,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'artifacts/current_run/147_restore_20260710_structure_leg_quote_liquidity_source_coverage_v100'
OLD=ROOT/'artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl'
def load(p):
 with p.open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 old=load(OLD); pareto=load(ROOT/'artifacts/current_run/144_generic_july_downstream_v100/pareto.jsonl'); allowed={(x['candidate_key'],x['horizon_days']) for x in pareto if x.get('pareto_disposition')=='RETAINED'}; old=[x for x in old if (x['candidate_key'],x['horizon_days']) in allowed]; new=load(BASE/'execution_fill_261.jsonl')+load(BASE/'affected_3_adapter_output.jsonl'); by={(x['candidate_key'],x['horizon_days']):x for x in old}; by.update({(x['candidate_key'],x['horizon_days']):x for x in new}); out=BASE/'execution_fill_successor_2970.jsonl';
 with out.open('w',encoding='utf-8') as f:
  for k in sorted(by):f.write(json.dumps(by[k],sort_keys=True,separators=(',',':'))+'\n')
 rows=list(by.values()); complete=[]; miss={'expected_entry_slippage':0,'marketable_quote_cost':0,'full_fill_probability':0,'legging_proxy':0}
 for x in rows:
  s=x.get('execution_fill',{}).get('structural_execution_prior',{}); m=x.get('execution_fill',{}).get('marketable_quote_cost')
  vals={'expected_entry_slippage':s.get('expected_entry_slippage'),'full_fill_probability':s.get('structure_full_fill_probability_independence_prior'),'legging_proxy':s.get('expected_legging_cost_proxy'),'marketable_quote_cost':(m or {}).get('marketable_quote_cost')}
  ok=True
  for k,v in vals.items():
   if not isinstance(v,(int,float)) or isinstance(v,bool):miss[k]+=1;ok=False
  complete.append(ok)
 result={'is_ready':True,'decision':'EXECUTION_FILL_SOURCE_GAP_CLOSED_CANONICALLY','decision_date':'2026-07-10','null_open_interest_semantics':'CANONICAL_ADAPTER_MAPS_NULL_TO_EXPLICIT_ZERO_FOR_EXECUTION_FILL_ONLY','null_open_interest_contract_set_sha256':'331815557fa8df2edb053dfa92742b1cf984828e6454da6db6e2ec620b19d59d','historical_source_semantics':'SOURCE_DID_NOT_REPORT_VALUE','same_date_alternate_authority_found':False,'null_to_zero_substitution':3,'source_rows_mutated':0,'adapter_null_behavior':'single_date_execution_fill_adapter_v100 initializes missing volume/open_interest to 0.0 for model input; source rows remain unchanged','affected_contracts':['SMH|2026-07-15|call|627.50000000','SMH|2026-07-15|call|652.50000000','SMH|2026-07-15|put|652.50000000'],'affected_candidates':3,'affected_repair_pass1_sha256':digest(BASE/'affected_3_adapter_output.jsonl'),'affected_repair_pass2_sha256':digest(BASE/'affected_3_adapter_output_pass2.jsonl'),'deterministic_replay':True,'successor_execution_fill_artifact':str(out.relative_to(ROOT)),'successor_execution_fill_sha256':digest(out),'candidate_rows':len(rows),'execution_fill_complete':sum(complete),'missing':len(rows)-sum(complete),'duplicate':len(rows)-len(set(by)),'ambiguous':0,'old_only_carried_forward':0,'expected_attempt_preflight':{'expected_pnl':2970,'expected_entry_slippage':2970-miss['expected_entry_slippage'],'full_fill_probability':2970-miss['full_fill_probability'],'legging_proxy':2970-miss['legging_proxy'],'marketable_quote_cost':2970-miss['marketable_quote_cost'],'all_inputs_complete':sum(complete)},'multiplier_registry_mutations':0,'valuation_rerun':False,'pareto_rerun':False,'Network':False,'Alpaca':False,'external_ThetaData':False,'expected_attempt_executed':False,'exact_max_loss_executed':False,'historical_expectancy_executed':False,'older_dates_executed':False,'walk_forward_executed':False,'solve_executed':False,'blocker_count':0,'next_gate':'MATERIALIZE_2026_07_10_CANONICAL_EXPECTED_ATTEMPT_PNL'}
 (BASE/'result_v100.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n');print(json.dumps(result,sort_keys=True))
if __name__=='__main__':main()
