from __future__ import annotations
import json,sys
from pathlib import Path
from collections import Counter
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'src'))
from signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100 import classify_construction
SURF=ROOT/'artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions'; BASE=ROOT/'artifacts/current_run/156_expanded_canary_upstream_v100'
for d in ('2022-06-15','2024-06-24','2025-01-21'):
 out=BASE/d; constructions=[json.loads(x) for x in (out/'construction.jsonl').open(encoding='utf-8')]; surfaces=[json.loads(x) for x in (SURF/f'{d}.jsonl').open(encoding='utf-8')]; disp=classify_construction(decision_date=d,construction_rows=constructions,surface_rows=surfaces); elig=[c for c,r in zip(constructions,disp) if r['valuation_eligible']]; blocked=[r for r in disp if not r['valuation_eligible']]
 (out/'eligibility_dispositions.jsonl').write_text(''.join(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n' for r in disp),encoding='utf-8'); (out/'eligible_construction.jsonl').write_text(''.join(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n' for r in elig),encoding='utf-8'); (out/'blocked_ledger.jsonl').write_text(''.join(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n' for r in blocked),encoding='utf-8')
 c=Counter();
 for r in blocked:c[tuple(r['blocking_surface_fields'])]+=1
 print(json.dumps({'date':d,'valid_construction':len(constructions),'eligible':len(elig),'blocked':len(blocked),'reasons':{ '|'.join(k):v for k,v in c.items()}},sort_keys=True))
