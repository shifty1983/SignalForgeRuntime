import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; sys.path.insert(0,str(ROOT/'src'))
from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import run_single_date_valuation
OUT=ROOT/'artifacts/current_run/158_expanded_canary_valuation_v100'; OUT.mkdir(parents=True,exist_ok=True); BASE=ROOT/'artifacts/current_run/156_expanded_canary_upstream_v100'; INP=ROOT/'artifacts/current_run/157_expanded_canary_valuation_inputs_v100'; REG=INP/'historical_pdf_authority_extended_registry_v101.jsonl'
for d in ('2022-06-15','2024-06-24','2025-01-21'):
 r=run_single_date_valuation(decision_date=d,forecast_path=ROOT/f'artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/decision_date={d}/signalforge_calibrated_forecast_replay_v148.jsonl',construction_path=BASE/d/'eligible_construction.jsonl',chain_path=ROOT/f'artifacts/current_run/155_repair_generic_historical_option_chain_adapter_v100/{d}_pass1.jsonl',surface_path=INP/f'{d}_surface.jsonl',output_path=OUT/f'{d}_valuation.jsonl',multiplier_authority_path=INP/f'{d}_multiplier_registry.jsonl'); (OUT/f'{d}_valuation_result.json').write_text(json.dumps(r,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps({'date':d,**r},sort_keys=True))
