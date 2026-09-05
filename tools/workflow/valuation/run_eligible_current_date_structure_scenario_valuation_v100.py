import hashlib, json, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'src'))
from signalforge.engines.valuation.production_forecast_conditioned_structure_valuation_v100 import ProductionStructureScenarioRequest,ProductionStructureLeg,ProductionLegScenarioMark,build_structure_scenario_valuation
ROOT=Path(__file__).resolve().parents[3]
REQ=ROOT/'artifacts/current_run/101_eligible_current_date_structure_scenario_requests_v100'
OUT=ROOT/'artifacts/current_run/102_eligible_current_date_structure_scenario_valuation_v100'; OUT.mkdir(parents=True,exist_ok=True)
def run():
 total=succ=fail=0; h=hashlib.sha256(); manifest={}
 for part in sorted(REQ.glob('*.jsonl')):
  out=OUT/part.name; ph=hashlib.sha256(); n=s=f=0
  with part.open(encoding='utf-8') as inp, out.open('w',encoding='utf-8',newline='\n') as outf:
   for line in inp:
    r=json.loads(line)
    try:
     legs=tuple(ProductionStructureLeg(x['contract_id'],x['side'],float(x['quantity']),float(x['entry_market_mark']),float(x.get('multiplier',100.0))) for x in r['legs'])
     marks=tuple(ProductionLegScenarioMark(x['contract_id'],x['disposition'],int(x['event_day']),float(x['event_underlying_price']),float(x['value_per_option']),x.get('scenario_iv_used'),x.get('iv_level_change_applied'),x.get('skew_coordinate_carried'),x.get('term_structure_coordinate_carried')) for x in r['leg_marks'])
     req=ProductionStructureScenarioRequest(r['family_id'],r['request_id'],r['scenario_id'],float(r['scenario_probability']),legs,marks); req.validate()
     val=build_structure_scenario_valuation(req); rec={'decision_date':'2026-08-27','structure_key':r['structure_key'],'symbol':r['symbol'],'horizon_days':r['horizon_days'],'request_id':r['request_id'],'scenario_id':r['scenario_id'],'valuation':val.to_dict()}
     s+=1
    except Exception as e:
     rec={'decision_date':'2026-08-27','structure_key':r.get('structure_key'),'symbol':r.get('symbol'),'horizon_days':r.get('horizon_days'),'request_id':r.get('request_id'),'scenario_id':r.get('scenario_id'),'status':'FAILED','failure':type(e).__name__}; f+=1
    enc=(json.dumps(rec,sort_keys=True,separators=(',',':'))+'\n').encode(); outf.write(enc.decode()); ph.update(enc); h.update(enc); n+=1
  manifest[part.stem]={'input_records':n,'output_records':n,'success':s,'failed':f,'sha256':ph.hexdigest()}; total+=n; succ+=s; fail+=f
 (OUT/'manifest_v100.json').write_text(json.dumps({'records':total,'success':succ,'failed':fail,'partitions':manifest,'aggregate_sha256':h.hexdigest(),'valuation_executed':True},indent=2,sort_keys=True)+'\n',encoding='utf-8')
 print(json.dumps({'records':total,'success':succ,'failed':fail,'partitions':len(manifest),'aggregate_sha256':h.hexdigest()}))
run()
