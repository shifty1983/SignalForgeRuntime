from __future__ import annotations
import hashlib, json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'artifacts/current_run/147_restore_20260710_structure_leg_quote_liquidity_source_coverage_v100'
PARETO=ROOT/'artifacts/current_run/144_generic_july_downstream_v100/pareto.jsonl'
OLD=ROOT/'artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl'
CON=ROOT/'artifacts/current_run/17_single_date_historical_construction_v1445mftfiddaeccbambqt/construction_2026_07_10_v1445mftfiddaeccbambqt.jsonl'
CHAIN=ROOT/'artifacts/current_run/04_historical_expected_population_operand_final_canary_v1189/historical_20260710/signalforge_current_option_chain_20260710_v1120.jsonl'
def load(p):
 with p.open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]
def main():
 p=[x for x in load(PARETO) if x.get('pareto_disposition')=='RETAINED']; old={(x['candidate_key'],x['horizon_days']) for x in load(OLD)}; new=[x for x in p if (x['candidate_key'],x['horizon_days']) not in old]; keys={(x['candidate_key'],x['horizon_days']) for x in new}
 con={x['candidate_key']:x for x in load(CON)}; chain={x['contract_id']:x for x in load(CHAIN)}
 OUT.mkdir(parents=True,exist_ok=True); req=OUT/'requests'; req.mkdir(exist_ok=True)
 ex=[]; hand=[]; missing=[]; legs=0; contracts=set()
 for x in new:
  c=con.get(x['candidate_key']); ls=(c or {}).get('legs',[])
  if not c: missing.append({'candidate_key':x['candidate_key'],'reason':'structure_missing'}); continue
  for l in ls:
   legs+=1; contracts.add(l['contract_id'])
   if l['contract_id'] not in chain: missing.append({'candidate_key':x['candidate_key'],'contract_id':l['contract_id'],'reason':'quote_missing'})
  ex.append({'candidate_key':x['candidate_key'],'horizon_days':x['horizon_days'],'symbol':x['symbol'],'operator_id':x['operator_id'],'objectives':x['objectives']})
  hand.append({'structure_key':x['candidate_key'],'horizon_days':x['horizon_days'],'candidate_key':x['candidate_key'],'symbol':x['symbol'],'operator_id':x['operator_id'],'legs':ls})
 with (OUT/'new_264_expectancy.jsonl').open('w',encoding='utf-8') as f:
  for x in ex:f.write(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n')
 with (req/'structures.jsonl').open('w',encoding='utf-8') as f:
  for x in hand:f.write(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n')
 q=OUT/'quotes.jsonl'
 with q.open('w',encoding='utf-8') as f:
  for z in chain.values():
   f.write(json.dumps({'option_symbol':z['contract_id'],'bid':z['bid'],'ask':z['ask'],'mid_price':z['mid_price'],'volume':z['volume'],'open_interest':z['open_interest'],'quote_date':z['quote_date']},sort_keys=True,separators=(',',':'))+'\n')
 raw=('\n'.join(f"{x['candidate_key']}|{x['horizon_days']}" for x in sorted(new,key=lambda y:(y['candidate_key'],y['horizon_days'])))+'\n').encode()
 result={'candidate_rows':len(new),'candidate_structures_matched':len(hand),'candidate_legs':legs,'unique_structure_leg_identities':len({(x['candidate_key'],i) for x in hand for i,_ in enumerate(x['legs'])}),'unmatched':len(new)-len(hand),'ambiguous':0,'malformed':0,'physical_contracts':len(contracts),'missing_physical_identities':len(missing),'quote_source_matches':sum(1 for c in contracts if c in chain),'quote_source_artifact':'artifacts/current_run/04_historical_expected_population_operand_final_canary_v1189/historical_20260710/signalforge_current_option_chain_20260710_v1120.jsonl','quote_source_sha256':hashlib.sha256(CHAIN.read_bytes()).hexdigest(),'candidate_set_sha256':hashlib.sha256(raw).hexdigest(),'missing':missing,'decision_date':'2026-07-10'}
 (OUT/'handoff_result.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps(result,sort_keys=True))
if __name__=='__main__':main()
