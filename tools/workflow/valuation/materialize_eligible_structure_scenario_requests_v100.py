import hashlib, json, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'src'))
from signalforge.engines.valuation.production_forecast_conditioned_structure_valuation_v100 import ProductionStructureScenarioRequest, ProductionStructureLeg, ProductionLegScenarioMark
ROOT=Path(__file__).resolve().parents[3]
STRUCT=ROOT/'artifacts/construction_population_freeze_v1445mfk/data/population_193_request_bounded_candidates_v1451.jsonl'
DISP=ROOT/'artifacts/current_run/97_current_date_surface_readiness_structure_dispositions_v100/valuation_eligibility_dispositions_v100.jsonl'
MARK=ROOT/'artifacts/current_run/100_eligible_current_date_leg_mark_materialization_v100/leg_marks_v100.jsonl'
SCEN=ROOT/'artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/forecast_conditioned_scenario_distributions_v1139.jsonl'
CHAIN=ROOT/'artifacts/current_run/94_current_date_v21_source_materialization_v100/out/signalforge_option_contract_execution_features_v21.jsonl'
OUT=ROOT/'artifacts/current_run/101_eligible_current_date_structure_scenario_requests_v100'; OUT.mkdir(parents=True,exist_ok=True)
elig={r['structure_key'] for r in map(json.loads,DISP.open(encoding='utf-8')) if r['valuation_eligible']}
mark_map={(r['contract_id'],int(r['horizon_days']),r['node']):r for r in map(json.loads,MARK.open(encoding='utf-8'))}
nodes={(r['symbol'],int(r['horizon_days'])):r['distribution']['nodes'] for r in map(json.loads,SCEN.open(encoding='utf-8'))}
chain={r['option_symbol']:r for r in map(json.loads,CHAIN.open(encoding='utf-8'))}
files={}; hashes={}; counts={}; invalid=0; total=0
def getfile(sym):
 if sym not in files:
  p=OUT/f'{sym}.jsonl'; files[sym]=p.open('w',encoding='utf-8',newline='\n'); hashes[sym]=hashlib.sha256(); counts[sym]=0
 return files[sym]
for c in map(json.loads,STRUCT.open(encoding='utf-8')):
 if c['candidate_key'] not in elig: continue
 sym=c['symbol']
 for horizon in (5,10,20,40,60):
  for node in nodes[(sym,horizon)]:
   legs=[]; mark_list=[]
   for leg in c['legs']:
    m=mark_map[(leg['contract_id'],horizon,node['scenario_id'])]
    legs.append(ProductionStructureLeg(leg['contract_id'],leg['side'],float(leg['quantity']),float(chain[leg['contract_id']]['mid_price']),100.0))
    mark_list.append(ProductionLegScenarioMark(leg['contract_id'],m['status'],horizon,float(m['scenario_spot']),float(m['future_mark']),float(m['scenario_iv']) if m['status']=='REPRICED' else None,None,None,None))
   req=ProductionStructureScenarioRequest(c['operator_id'],f"{c['candidate_key']}|h{horizon}|n{node['scenario_id']}",node['scenario_id'],float(node['probability']),tuple(legs),tuple(mark_list)); req.validate()
   obj={'decision_date':'2026-08-27','structure_key':c['candidate_key'],'symbol':sym,'family_id':req.family_id,'request_id':req.request_id,'scenario_id':req.scenario_id,'horizon_days':horizon,'scenario_probability':req.scenario_probability,'legs':[{'contract_id':x.contract_id,'side':x.side,'quantity':x.quantity,'entry_market_mark':x.entry_market_mark,'multiplier':x.multiplier} for x in req.legs],'leg_marks':[{'contract_id':x.contract_id,'disposition':x.disposition,'event_day':x.event_day,'event_underlying_price':x.event_underlying_price,'value_per_option':x.value_per_option,'scenario_iv_used':x.scenario_iv_used} for x in req.leg_marks],'provenance':{'eligibility':'artifacts/current_run/97_current_date_surface_readiness_structure_dispositions_v100/valuation_eligibility_dispositions_v100.jsonl','scenario_iv':'artifacts/current_run/99_eligible_current_date_scenario_iv_materialization_v100/scenario_iv_contract_states_v100.jsonl','leg_marks':'artifacts/current_run/100_eligible_current_date_leg_mark_materialization_v100/leg_marks_v100.jsonl'}}
   enc=(json.dumps(obj,sort_keys=True,separators=(',',':'))+'\n').encode(); getfile(sym).write(enc.decode()); hashes[sym].update(enc); counts[sym]+=1; total+=1
for f in files.values(): f.close()
manifest={'decision_date':'2026-08-27','partition_count':len(files),'records':total,'partitions':{s:{'records':counts[s],'sha256':hashes[s].hexdigest()} for s in sorted(files)},'valuation_requests_constructed':total,'valuation_executed':False}
(OUT/'manifest_v100.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps({'records':total,'partitions':len(files),'invalid':invalid,'manifest':str(OUT/'manifest_v100.json')}))
