import json, sys
from pathlib import Path
src=Path(sys.argv[1]); out=Path(sys.argv[2]); out.mkdir(parents=True,exist_ok=True)
rows=[]
for line in src.read_text(encoding='utf-8').splitlines():
    if not line.strip(): continue
    x=json.loads(line)
    for s in x['scenario_values']:
        rows.append({'decision_date':'2026-07-10','structure_key':x['candidate_key'],'symbol':x['symbol'],'horizon_days':x['horizon_days'],'scenario_id':s['scenario_id'],'valuation':{'family_id':x['operator_id'],'pnl':s['pnl'],'scenario_probability':s['probability']}})
out.joinpath('valuation.jsonl').write_text(''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in rows),encoding='utf-8')
print(len(rows))
