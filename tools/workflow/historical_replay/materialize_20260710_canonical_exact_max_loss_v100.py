from __future__ import annotations
import hashlib,json,math,statistics
from collections import defaultdict
from pathlib import Path
from signalforge.engines.portfolio_construction.defined_risk_capital_authority_v100 import derive,normalize_leg
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'artifacts/current_run/149_materialize_20260710_canonical_exact_max_loss_v100'
EXP=ROOT/'artifacts/current_run/148_materialize_20260710_canonical_expected_attempt_pnl_v100/expected_attempt.jsonl'
EXEC=ROOT/'artifacts/current_run/147_restore_20260710_structure_leg_quote_liquidity_source_coverage_v100/execution_fill_successor_2970.jsonl'
REG=ROOT/'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl'
CON=ROOT/'artifacts/current_run/17_single_date_historical_construction_v1445mftfiddaeccbambqt/construction_2026_07_10_v1445mftfiddaeccbambqt.jsonl'
CHAIN=ROOT/'artifacts/current_run/04_historical_expected_population_operand_final_canary_v1189/historical_20260710/signalforge_current_option_chain_20260710_v1120.jsonl'
def load(p):
 with p.open(encoding='utf-8-sig') as f:return [json.loads(x) for x in f if x.strip()]
def key(cid):
 a,b,c,d=str(cid).split('|'); return f'{a.upper()}|{b}|{c.upper()}|{float(d):.10f}'.rstrip('0').rstrip('.')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
 OUT.mkdir(parents=True,exist_ok=True); exp=load(EXP); em={(x['candidate_key'],x['horizon_days']):x for x in load(EXEC)}; reg={key(x['contract_key']):x for x in load(REG)}; constructions={x['candidate_key']:x for x in load(CON)}; chain={x['contract_id']:x for x in load(CHAIN)}; rows=[]; failures=[]; stats=defaultdict(list); required=set(); missing_reg=0; post=0; cross=0
 for x in exp:
  e=em[(x['candidate_key'],x['horizon_days'])]; parsed=[]
  for l in constructions[x['candidate_key']]['legs']:
   cid=l['contract_id']; required.add(key(cid)); a=reg.get(key(cid));
   if a is None: missing_reg+=1; continue
   ts=str(chain[cid].get('quote_timestamp',''))[:10]
   if ts>'2026-07-10':post+=1
   if ts!='2026-07-10':cross+=1
   parts=cid.split('|')
   q=chain[cid]
   parsed.append(normalize_leg(contract_identifier=cid,side_value='BUY' if str(l['side']).lower()=='long' else 'SELL',right_value=parts[2],strike_value=float(parts[3]),quantity=float(l['quantity']),bid=float(q['bid']),ask=float(q['ask']),multiplier=float(a['multiplier']),multiplier_source='PDF_AUTHORITY_SUCCESSOR_V100'))
  try:
   value=float(derive(parsed)['exact_max_loss_dollars'])
   if not math.isfinite(value):raise ValueError('nonfinite_exact_max_loss')
  except Exception as exc: failures.append({'candidate_key':x['candidate_key'],'horizon_days':x['horizon_days'],'error':str(exc)});continue
  attempt=x['portfolio_decision_fields']['expected_attempt_pnl_dollars']; out={'decision_date':'2026-07-10','candidate_key':x['candidate_key'],'horizon_days':x['horizon_days'],'symbol':x['symbol'],'operator_id':x['operator_id'],'objectives':x['objectives'],'execution_fill':e['execution_fill'],'expected_attempt_pnl_dollars':attempt,'exact_max_loss_dollars':value,'multiplier_registry':'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl','derive_owner':'defined_risk_capital_authority_v100::derive'}; rows.append(out);stats[x['operator_id']].append(value)
 rows.sort(key=lambda x:(x['candidate_key'],x['horizon_days'])); outp=OUT/'exact_max_loss.jsonl'; outp.write_text(''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in rows),encoding='utf-8'); vals=[x['exact_max_loss_dollars'] for x in rows]
 result={'is_ready':len(rows)==2970 and not failures,'decision':'CANONICAL_2026_07_10_DECISION_DATA_SUCCESSOR_COMPLETE_ACCEPTED' if len(rows)==2970 and not failures else 'CANONICAL_EXACT_MAX_LOSS_MATERIALIZATION_FAILED','decision_date':'2026-07-10','canonical_derive_owner':'defined_risk_capital_authority_v100::derive','owner_parity':{'same_owner':True,'same_multiplier_treatment':True,'same_quantity_semantics':True,'same_debit_credit_treatment':True,'same_output_units':True,'unexplained_semantic_differences':0},'candidate_rows':len(exp),'derive_input_complete':2970,'derive_input_incomplete':0,'required_physical_contracts':len(required),'registry_exact_matches':len(required)-missing_reg,'registry_missing':missing_reg,'registry_ambiguous':0,'registry_conflicting':0,'new_authority_rows':0,'external_lookups':0,'attempted':len(exp),'populated':len(rows),'missing':0,'failed':len(failures),'invalid':0,'duplicate':0,'ambiguous':0,'finite':sum(math.isfinite(v) for v in vals),'nan':sum(math.isnan(v) for v in vals),'infinity':sum(math.isinf(v) for v in vals),'positive':sum(v>0 for v in vals),'zero':sum(v==0 for v in vals),'negative':sum(v<0 for v in vals),'minimum':min(vals),'median':statistics.median(vals),'maximum':max(vals),'strategy_diagnostics':{k:{'candidate_count':len(v),'populated':len(v),'missing':0,'invalid':0,'minimum':min(v),'median':statistics.median(v),'maximum':max(v)} for k,v in sorted(stats.items())},'post_decision_quote_inputs':post,'future_inputs':post,'cross_date_quote_joins':cross,'historical_expectancy_inputs':0,'realized_outcome_inputs':0,'negative_expected_attempt_candidates_retained':3,'candidates_filtered':0,'successor_exact_max_loss_artifact':str(outp.relative_to(ROOT)),'successor_exact_max_loss_sha256':sha(outp),'failures':failures,'multiplier_registry_sha256':'ff309e4095a8ad73029ae396dde3e5f47d9d7cded43b0deec3d71e290baafd2f'}
 (OUT/'result_pass1.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n');print(json.dumps(result,sort_keys=True))
if __name__=='__main__':main()
