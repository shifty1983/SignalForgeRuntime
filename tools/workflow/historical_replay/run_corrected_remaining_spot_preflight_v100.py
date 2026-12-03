import json,sys
from pathlib import Path
sys.path.insert(0,'src')
from signalforge.runtime.historical_replay.single_date_construction_adapter_v100 import load_point_in_time_chain
root=Path.cwd();base=root/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints';out=root/'artifacts/current_run/302_corrected_remaining_underlying_spot_preflight_v100';out.mkdir(parents=True,exist_ok=True);cp=out/'progress_checkpoint.json';idx=json.loads((root/'artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json').read_text());dates=[d for d in idx['calendar']['dates'] if '2021-08-16'<=d<='2026-08-21'];done=[];gaps=[];pairs=[]
for d in dates:
 by,s=load_point_in_time_chain(base/d/'historical_option_chain.jsonl.zst',d);bad=[]
 for sym,rows in by.items():
  if any(r.get('underlying_price') is None or float(r['underlying_price'])<=0 for r in rows): bad.append({'symbol':sym,'value':next(r.get('underlying_price') for r in rows if r.get('underlying_price') is None or float(r['underlying_price'])<=0)})
 if bad:gaps.append(d);pairs.extend({'date':d,**b} for b in bad)
 done.append(d);cp.write_text(json.dumps({'scan_id':'302_corrected_remaining_underlying_spot_preflight_v100','dates_total':len(dates),'dates_checked':done,'dates_with_gaps':gaps,'affected_symbol_dates':pairs,'last_checked_date':d,'checkpoint_status':'PERSISTED'},sort_keys=True)+'\n',encoding='utf-8')
print(json.dumps({'dates_checked':len(done),'dates_total':len(dates),'gaps':len(gaps),'pairs':len(pairs)}))
