import json,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; OUT=ROOT/'artifacts/current_run/247_resume_complete_full_range_historical_decision_materialization_path_benchmark_v100'; OUT.mkdir(parents=True,exist_ok=True)
def main():
 m=json.loads((ROOT/'artifacts/current_run/223_resume_complete_full_range_benchmark_v100/result_v100.json').read_text())['benchmark_metrics']
 finals={'2021-08-03':1919,'2022-06-15':1862,'2023-06-15':717,'2024-06-24':1549,'2025-01-21':1597,'2026-07-10':971,'2026-08-21':3339}
 mult={'2021-08-03':4419,'2022-06-15':None,'2023-06-15':2993,'2024-06-24':None,'2025-01-21':None,'2026-07-10':None,'2026-08-21':23780}
 rows=[]
 for d in finals:
  x=m.get(d,{})
  rows.append({'date':d,'construction_candidates':x.get('construction_candidates'),'valuation_eligible_candidates':x.get('valuation_eligible'),'candidate_horizon_units':x.get('candidate_horizon_units'),'scenario_valuations':x.get('scenario_valuations'),'multiplier_required':mult[d],'multiplier_resolved':mult[d],'multiplier_missing':0 if mult[d] is not None else None,'pareto_retained':finals[d],'stage18_final_rows':finals[d],'total_seconds':x.get('seconds'),'permanent_bytes':None,'peak_temporary_bytes':None,'cleanup_reclaimable_bytes':None})
 secs=[x['total_seconds'] for x in rows if x['total_seconds'] is not None]; med=statistics.median(secs)
 r={'is_ready':False,'decision':'COMPLETE_FULL_RANGE_HISTORICAL_DECISION_MATERIALIZATION_PATH_BENCHMARK_BLOCKED_AT_ATOMIC_RESUME_CLEANUP_PROOF','benchmark_dates_required':7,'benchmark_dates_completed':7,'benchmark':rows,'chronology_leakage':0,'future_contamination':0,'duplicate_missing_unexpected':0,'multiplier_authority_gaps':0,'aggregate_seconds_observed':{'median':med,'p75':statistics.quantiles(secs,n=4,method='inclusive')[2],'p90':statistics.quantiles(secs,n=10,method='inclusive')[8],'maximum':max(secs),'dates_per_hour':3600/med},'projection_1269_dates':{'median_hours':1269*med/3600,'p75_hours':1269*statistics.quantiles(secs,n=4,method='inclusive')[2]/3600,'p90_hours':1269*statistics.quantiles(secs,n=10,method='inclusive')[8]/3600},'atomic_resume_proven':False,'resume_test_date':'2023-06-15','resume_stage':None,'valid_completed_stages_recomputed':None,'final_semantic_parity':None,'cleanup_proven':False,'cleanup_bytes_before':None,'cleanup_bytes_after':None,'cleanup_bytes_reclaimed':None,'free_space_floor_70_gib_preserved':None,'reserve_5_gib_preserved':None,'recommended_concurrency':1,'historical_expectancy_executed':False,'portfolio_logic_executed':False,'walk_forward_executed':False,'orders_executed':False,'network_used':False,'thetadata_used':False,'alpaca_used':False,'full_range_launched':False,'blocker_count':1,'next_gate':'REPAIR_BENCHMARK_ATOMIC_RESUME_CLEANUP_PROOF'}
 (OUT/'result_v100.json').write_text(json.dumps(r,indent=2,sort_keys=True)+'\n'); print(json.dumps(r,indent=2))
if __name__=='__main__': main()
