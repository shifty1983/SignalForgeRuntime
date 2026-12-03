import json,sys,math,hashlib,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'src'))
from signalforge.engines.portfolio_construction.defined_risk_capital_authority_v100 import derive,normalize_leg
OUT=ROOT/'artifacts/current_run/161_expanded_canary_exact_max_loss_v100'; OUT.mkdir(parents=True,exist_ok=True); SRC=ROOT/'artifacts/current_run/160_expanded_canary_expected_attempt_v100'
def sha(p):
 h=hashlib.sha256();
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
 return h.hexdigest()
for d in ('2022-06-15','2024-06-24','2025-01-21'):
 reg={}
 for l in (ROOT/'artifacts/current_run/157_expanded_canary_valuation_inputs_v100'/f'{d}_multiplier_registry.jsonl').open():
  x=json.loads(l); reg[x['contract_identifier']]=x
 rows=[]; failed=[]
 for l in (SRC/f'{d}_expected_attempt.jsonl').open():
  r=json.loads(l); legs=[]
  for leg in r['execution_fill']['preallocation_observation_handoff']['legs']:
   cid=leg['contract_identifier']; a=reg.get(cid)
   if not a: failed.append({'candidate_key':r['candidate_key'],'reason':'missing_multiplier'}); break
   parts=cid.split('|'); legs.append(normalize_leg(contract_identifier=cid,side_value=leg['action'],right_value=parts[2],strike_value=float(parts[3]),quantity=float(leg['structure_leg_quantity']),bid=float(leg['decision_bid']),ask=float(leg['decision_ask']),multiplier=float(a['multiplier']),multiplier_source='PDF_AUTHORITY_PRODUCT_RULE_EXTENSION'))
  if failed and failed[-1]['candidate_key']==r['candidate_key']: continue
  try: value=float(derive(legs)['exact_max_loss_dollars'])
  except Exception as e: failed.append({'candidate_key':r['candidate_key'],'reason':str(e)}); continue
  rows.append({k:r[k] for k in ('candidate_key','decision_date','horizon_days','operator_id','symbol')}|{'expected_attempt_pnl_dollars':r['portfolio_decision_fields']['expected_attempt_pnl_dollars'],'exact_max_loss_dollars':value})
 out=OUT/f'{d}_decision_data.jsonl'; out.write_text(''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in sorted(rows,key=lambda z:(z['candidate_key'],z['horizon_days']))),encoding='utf-8'); vals=[x['exact_max_loss_dollars'] for x in rows]; print(json.dumps({'date':d,'candidate_rows':len(rows)+len(failed),'populated':len(rows),'failed':len(failed),'min':min(vals) if vals else None,'median':statistics.median(vals) if vals else None,'max':max(vals) if vals else None,'sha256':sha(out)},sort_keys=True))
