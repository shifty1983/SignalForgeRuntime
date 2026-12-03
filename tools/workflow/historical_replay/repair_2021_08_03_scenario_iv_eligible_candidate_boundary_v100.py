from __future__ import annotations
import json
from pathlib import Path
from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import run_single_date_valuation

ROOT=Path(__file__).resolve().parents[3]
CP=ROOT/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints/2021-08-03'
OUT=ROOT/'artifacts/current_run/195_repair_2021_08_03_scenario_iv_eligible_candidate_boundary_v100'; OUT.mkdir(parents=True,exist_ok=True)
surface=OUT/'surface_bridge.jsonl'
with surface.open('w',encoding='utf-8') as w:
    for line in (ROOT/'artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions/2021-08-03.jsonl').open(encoding='utf-8'):
        x=json.loads(line); x['decision_date']=x.get('quote_date','2021-08-03'); w.write(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n')
forecast=ROOT/'artifacts/current_run/194_scenario_iv_corrected_forecast_bridge_v100/forecast_2021-08-03.jsonl'
r=run_single_date_valuation(decision_date='2021-08-03',forecast_path=forecast,construction_path=CP/'surface_valuation_eligible.jsonl',chain_path=CP/'historical_option_chain.jsonl',surface_path=surface,output_path=OUT/'valuation.jsonl',multiplier_authority_path=ROOT/'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl')
(OUT/'result_v100.json').write_text(json.dumps(r,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps(r,sort_keys=True))
