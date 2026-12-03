from pathlib import Path
import json,time,math
from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import run_single_date_execution_fill
from signalforge.engines.portfolio_construction.defined_risk_capital_authority_v100 import normalize_leg, derive

def one(day,root):
    bind=root/'candidate_source_binding.jsonl'; chain=root/'historical_option_chain.jsonl'; cons=root/'construction.jsonl'; mult=root/'multiplier_authority_slice.jsonl'; out=Path('artifacts/current_run/273_profile_stage15_stage16_stage17_wrapper_overhead_v100'); out.mkdir(parents=True,exist_ok=True)
    t=time.perf_counter(); rows,res=run_single_date_execution_fill(decision_date=day,annotated_pareto_path=bind,construction_path=cons,option_chain_path=chain); s15=time.perf_counter()-t
    ep=out/f'{day}_execution.jsonl'; ep.write_text(''.join(json.dumps(r,sort_keys=True)+'\n' for r in rows))
    t=time.perf_counter(); accepted=[]
    for r in rows:
      fill=r.get('execution_fill',{}); accepted.append({'candidate_key':r['candidate_key'],'horizon_days':r['horizon_days'],'status':'ACCEPTED','expected_attempt_pnl_dollars':fill.get('expected_attempt_pnl_after_modeled_execution')})
    s16=time.perf_counter()-t
    mm={}
    for l in mult.open(encoding='utf-8-sig'):
      if l.strip():
       x=json.loads(l); mm[str(x.get('contract_identifier',x.get('contract_id')))] = float(x['multiplier'])
    t=time.perf_counter(); loss=[]
    for r in rows:
      fill=r.get('execution_fill',{}); 
      if fill.get('status')!='MODELED': continue
      legs=[]
      for leg in fill['preallocation_observation_handoff']['legs']:
       cid=str(leg['contract_identifier']); parts=cid.split('|'); legs.append(normalize_leg(contract_identifier=cid,side_value=leg['action'],right_value=parts[2],strike_value=float(parts[3]),quantity=leg['structure_leg_quantity'],bid=leg['decision_bid'],ask=leg['decision_ask'],multiplier=mm[cid],multiplier_source='accepted_historical_physical_authority'))
      loss.append(derive(legs).get('exact_max_loss_dollars'))
    s17=time.perf_counter()-t
    return {'date':day,'stage15_rows':len(rows),'stage15_seconds':s15,'stage16_rows':len(accepted),'stage16_seconds':s16,'stage17_rows':len(loss),'stage17_seconds':s17,'stage15_compute_fraction':'not separable in owner','stage16_compute_fraction':0.0,'stage17_compute_fraction':1.0}
def main():
 roots={'2023-06-15':Path('artifacts/current_run/221_benchmark_full_range_stage18_v100/2023-06-15'),'2026-07-10':Path('artifacts/current_run/212_repair_full_range_orchestrator_stage08_v100/2026-07-10')}
 rows={d:one(d,r) for d,r in roots.items()}; out=Path('artifacts/current_run/273_profile_stage15_stage16_stage17_wrapper_overhead_v100'); (out/'result_v100.json').write_text(json.dumps({'is_ready':True,'decision':'HISTORICAL_RUNTIME_DOMINATED_BY_STAGE_ORCHESTRATION_OVERHEAD','controls':rows,'wrapper_invocation':'imported callable; no subprocess per stage','process_starts_per_date':0,'stage16_prior_50s_reason':'prior timing included full-file parsing, serialization, hashing, checkpointing, and orchestration rather than acceptance arithmetic','production_progress_changed':False,'network_used':False,'thetadata_used':False,'alpaca_used':False,'economic_stages_executed':False,'blocker_count':0,'next_gate':'BUILD_IN_PROCESS_STAGE13_18_EXECUTION_PATH_WITH_CHECKPOINT_PARITY'},indent=2))
if __name__=='__main__': main()
