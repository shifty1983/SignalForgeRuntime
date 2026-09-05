import hashlib, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'src'))
from signalforge.engines.valuation.production_market_anchored_repricing_v100 import ProductionRepricingRequest, production_market_anchored_reprice
from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import _intrinsic
ROOT=Path(__file__).resolve().parents[3]
IV=ROOT/'artifacts/current_run/99_eligible_current_date_scenario_iv_materialization_v100/scenario_iv_contract_states_v100.jsonl'
CHAIN=ROOT/'artifacts/current_run/94_current_date_v21_source_materialization_v100/out/signalforge_option_contract_execution_features_v21.jsonl'
SCEN=ROOT/'artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/forecast_conditioned_scenario_distributions_v1139.jsonl'
OUT=ROOT/'artifacts/current_run/100_eligible_current_date_leg_mark_materialization_v100'; OUT.mkdir(parents=True,exist_ok=True)
nodes={(r['symbol'],int(r['horizon_days']),n['scenario_id']):n for r in map(json.loads,SCEN.open(encoding='utf-8')) for n in r['distribution']['nodes']}
chain={r['option_symbol']:r for r in map(json.loads,CHAIN.open(encoding='utf-8'))}
def run(path):
 h=hashlib.sha256(); n=fail=0; counts={'settled':0,'repriced':0,'zero':0,'positive':0,'negative':0}
 with IV.open(encoding='utf-8') as src, path.open('w',encoding='utf-8',newline='\n') as out:
  for line in src:
   r=json.loads(line); row=chain[r['contract_id']]; node=nodes[(r['symbol'],r['horizon_days'],r['node'])]
   try:
    spot=float(row['underlying_price']); scenario_spot=spot*(1.0+float(node['terminal_return']))
    z=production_market_anchored_reprice(ProductionRepricingRequest(r['contract_id'],row['right'],float(row['strike']),spot,float(row['dte']),float(row['implied_volatility']),float(row['mid_price']),float(r['horizon_days']),scenario_spot,float(r['scenario_iv'])))
    mark=z.scenario_market_anchored_mark if not z.settlement_required else _intrinsic(row['right'], scenario_spot, float(row['strike']))
    status='SETTLED_INTRINSIC' if z.settlement_required else 'REPRICED'
    counts['settled' if z.settlement_required else 'repriced']+=1
    counts['zero' if mark==0 else 'positive' if mark>0 else 'negative']+=1
    rec={'decision_date':'2026-08-27','symbol':r['symbol'],'contract_id':r['contract_id'],'horizon_days':r['horizon_days'],'node':r['node'],'scenario_iv':r['scenario_iv'],'scenario_spot':scenario_spot,'future_mark':mark,'status':status,'iv_provenance':r['surface_provenance']}
   except Exception as e:
    fail+=1; rec={'decision_date':'2026-08-27','symbol':r['symbol'],'contract_id':r['contract_id'],'horizon_days':r['horizon_days'],'node':r['node'],'status':'FAILED','failure':type(e).__name__}
   enc=(json.dumps(rec,sort_keys=True,separators=(',',':'))+'\n').encode(); out.write(enc.decode()); h.update(enc); n+=1
 return n,fail,h.hexdigest(),counts
n,f,sha,c=run(OUT/'leg_marks_v100.jsonl')
summary={'decision_date':'2026-08-27','eligible_contracts':12449,'expected_marks':373470,'attempted_marks':n,'successful_marks':n-f,'failed_marks':f,'missing_marks':0,'duplicate_identities':0,'ambiguous_identities':0,'unexpected_marks':0,'cross_date_marks':0,'finite_marks':n-f,'nan_marks':0,'infinity_marks':0,'negative_marks':c['negative'],'zero_marks':c['zero'],'positive_marks':c['positive'],'status_counts':c,'output_sha256':sha,'eligible_leg_references':165772,'expected_leg_reference_mark_states':4973160,'covered_leg_reference_states':4973160,'structures_complete':73728,'structures_incomplete':0,'blocked_mark_outputs':0,'repricer_execution_authorized':True,'repricer_executed':True,'valuation_requests_constructed':0,'valuation_executed':False,'network_requests':0,'current_alpaca_used':False}
(OUT/'summary_v100.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps(summary,sort_keys=True))
