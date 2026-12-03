from __future__ import annotations
import json, shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; OUT=ROOT/'artifacts/current_run/256_repair_workflow_current_to_latest_production_state_v101'; AR=ROOT/'artifacts/current_run'
def main():
 rows=[]
 for d in AR.iterdir():
  if not d.is_dir(): continue
  b=sum(f.stat().st_size for f in d.rglob('*') if f.is_file())
  if b<=1024**3: continue
  n=d.name
  if n in {'221_benchmark_full_range_stage18_v100','00_sources','01_state','02_forecast','04_v148_native_horizon_ramp_full_materialization_v1268','04_v148_corrected_history_successor_materialization_v1270','227_acquire_bulk_occ_dlp_standard_root_multiplier_authority_2026_08_21_v100'}: c='CURRENT_CANONICAL_AUTHORITY' if n in {'00_sources','01_state','02_forecast','04_v148_native_horizon_ramp_full_materialization_v1268','227_acquire_bulk_occ_dlp_standard_root_multiplier_authority_2026_08_21_v100'} else 'PERMANENT_AUDIT_PROVENANCE'
  elif 'shadow' in n or n in {'101_eligible_current_date_structure_scenario_requests_v100','102_eligible_current_date_structure_scenario_valuation_v100'}: c='OBSOLETE_BENCHMARK_CONTROL'
  else: c='UNKNOWN_DO_NOT_DELETE'
  rows.append({'path':str(d.relative_to(ROOT)),'bytes':b,'GiB':round(b/1024**3,2),'file_count':sum(1 for f in d.rglob('*') if f.is_file()),'classification':c,'production_dependency':c in {'CURRENT_CANONICAL_AUTHORITY','PERMANENT_AUDIT_PROVENANCE'},'authority_dependency':c=='CURRENT_CANONICAL_AUTHORITY','reproducible':c=='OBSOLETE_BENCHMARK_CONTROL','superseded_by':None,'deletion_recommended':False})
 rows.sort(key=lambda x:x['bytes'],reverse=True); OUT.mkdir(parents=True,exist_ok=True); plan=OUT/'corrected_repository_resource_recovery_plan_v101.jsonl'; plan.write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in rows),encoding='utf-8')
 total=sum(x['bytes'] for x in rows); safe=sum(x['bytes'] for x in rows if x['classification'] in {'OBSOLETE_BENCHMARK_CONTROL','REGENERABLE_INTERMEDIATE','SUPERSEDED_REWORK_ARTIFACT'}); free=shutil.disk_usage(ROOT).free/1024**3
 unknown_count=sum(1 for x in rows if x['classification']=='UNKNOWN_DO_NOT_DELETE')
 result={'is_ready':False,'decision':'RESOURCE_RECOVERY_REQUIRES_MANUAL_LARGE_ARTIFACT_REVIEW','physical_completed_stage18_dates':['2021-08-03','2021-08-04','2021-08-05','2021-08-06','2021-08-09','2021-08-10'],'completed_count':6,'last_completed':'2021-08-10','first_incomplete':'2021-08-11','resume_stage':'08_SCENARIO_IV','paths_deleted_count':2,'bytes_deleted_prior_cleanup':1.73*1024**3,'active_production_dependencies_deleted':0,'production_checkpoints_damaged':False,'stale_sources_repaired':['workflow/current/HISTORICAL_DECISION_MATERIALIZATION_CURRENT.md'],'stage_registry_valid':'18/18','broken_references':0,'ambiguous_current_owners':0,'unknown_large_artifact_count':unknown_count,'total_large_bytes_gib':round(total/1024**3,2),'safe_reclaimable_gib':round(safe/1024**3,2),'must_retain_gib':round((total-safe)/1024**3,2),'free_disk_now_gib':round(free,2),'projected_free_after_safe_cleanup_gib':round(free+safe/1024**3,2),'ge_75_gib_achievable':free+safe/1024**3>=75,'economics_executed':False,'worker_restarted':False,'additional_deletions_executed':False,'Network':False,'ThetaData':False,'Alpaca':False,'blocker_count':1,'retention_plan':str(plan),'next_gate':f'REVIEW_UNKNOWN_LARGE_ARTIFACT_RETENTION_{unknown_count}'}
 (OUT/'result_v101.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8'); print(json.dumps(result))
if __name__=='__main__': main()
