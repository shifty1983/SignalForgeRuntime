import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'src'))
from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import transform
from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import run_single_date_execution_fill
OUT=ROOT/'artifacts/current_run/159_expanded_canary_pareto_execution_v100'; OUT.mkdir(parents=True,exist_ok=True); BASE=ROOT/'artifacts/current_run/156_expanded_canary_upstream_v100'; VAL=ROOT/'artifacts/current_run/158_expanded_canary_valuation_v100'; CH=ROOT/'artifacts/current_run/155_repair_generic_historical_option_chain_adapter_v100'
for d in ('2022-06-15','2024-06-24','2025-01-21'):
 p=OUT/f'{d}_pareto.jsonl'; r=transform(decision_date=d,valuation_path=VAL/f'{d}_valuation.jsonl',output_path=p); (OUT/f'{d}_pareto_result.json').write_text(json.dumps(r,indent=2,sort_keys=True)+'\n',encoding='utf-8')
 retained=[]
 for line in p.open(encoding='utf-8'):
  x=json.loads(line)
  if x['pareto_disposition']=='RETAINED': retained.append(x)
 rp=OUT/f'{d}_retained_pareto.jsonl'; rp.write_text(''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in retained),encoding='utf-8')
 ex,er=run_single_date_execution_fill(decision_date=d,annotated_pareto_path=rp,construction_path=BASE/d/'eligible_construction.jsonl',option_chain_path=CH/f'{d}_pass1.jsonl')
 ep=OUT/f'{d}_execution_fill.jsonl'; ep.write_text(''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in ex),encoding='utf-8'); (OUT/f'{d}_execution_result.json').write_text(json.dumps(er,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps({'date':d,'pareto':r,'execution':er},sort_keys=True))
