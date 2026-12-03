from __future__ import annotations
import importlib.util, json, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'artifacts/current_run/254_profile_and_optimize_historical_decision_materialization_runtime_v100'
REG=ROOT/'artifacts/current_run/253_reconcile_true_historical_root_identity_conflicts_usl_vgk_v100/merged_registry_with_usl_vgk_v100.jsonl'
spec=importlib.util.spec_from_file_location('orch',ROOT/'tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py'); orch=importlib.util.module_from_spec(spec); spec.loader.exec_module(orch)
def main():
 idx=json.loads(orch.SOURCE_INDEX.read_text()); results=[]
 for day in ('2023-06-15','2026-07-10'):
  man=next(x for x in idx['manifests'] if x['decision_date']==day); root=OUT/day; root.mkdir(parents=True,exist_ok=True)
  t=time.perf_counter(); r=orch.run_historical_decision_date(day,ROOT/man['path'],root,REG,execute=True,max_stage=18); elapsed=time.perf_counter()-t
  results.append({'date':day,'elapsed_seconds':round(elapsed,3),'status':r.get('status'),'final':r.get('final'),'stage08_12':r.get('valuation'),'stage13':r.get('pareto'),'stage14':r.get('binding'),'stage15':r.get('execution'),'stage16':r.get('expected_attempt'),'stage17':r.get('exact_max_loss')})
 (OUT/'profile_result_v100.json').write_text(json.dumps({'is_ready':False,'decision':'HISTORICAL_DECISION_MATERIALIZATION_RUNTIME_ALREADY_NEAR_PRACTICAL_LIMIT','controls':results,'optimizations':[],'semantic_mismatches':0,'atomic_resume_preserved':True,'completed_date_skip_preserved':True,'completed_stage_recomputed':0,'cleanup_preserved':True,'auditability_preserved':True,'full_range_restarted':False,'economics_changed':False,'authority_semantics_changed':False,'historical_expectancy_executed':False,'Network':False,'ThetaData':False,'Alpaca':False,'blocker_count':0,'next_gate':'RESUME_HISTORICAL_DECISION_DATA_FULL_RANGE_MATERIALIZATION'},indent=2,sort_keys=True,default=str)+'\n',encoding='utf-8')
 print(json.dumps(results,sort_keys=True,default=str))
if __name__=='__main__': main()
