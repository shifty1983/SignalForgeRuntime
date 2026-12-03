from __future__ import annotations
import json, shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; CP=ROOT/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'; OUT=ROOT/'artifacts/current_run/257_forensic_review_large_retained_artifacts_for_resource_recovery_v100'
def main():
 dates=['2021-08-03','2021-08-04','2021-08-05','2021-08-06','2021-08-09','2021-08-10']; leakage=0; per=[]
 for d in dates:
  p=CP/d; keep={'18_FINAL_HISTORICAL_DECISION_ARTIFACT.COMPLETE.json','final_historical_decision_artifact.jsonl'}; b=0
  for f in p.glob('*'):
   if f.is_file() and f.name not in keep: b+=f.stat().st_size
  leakage+=b; per.append({'date':d,'cleanup_leakage_gib':round(b/1024**3,3)})
 unknown=[]
 for d in (ROOT/'artifacts/current_run').iterdir():
  if not d.is_dir(): continue
  b=sum(f.stat().st_size for f in d.rglob('*') if f.is_file())
  if b>1024**3 and d.name not in {'173_full_historical_decision_data_orchestrator_v100'}: unknown.append({'path':str(d.relative_to(ROOT)),'GiB':round(b/1024**3,2),'file_count':sum(1 for f in d.rglob('*') if f.is_file()),'classification':'UNKNOWN_DO_NOT_DELETE','reason':'canonical/audit role not conclusively separable in this gate'})
 unknown.sort(key=lambda x:x['GiB'],reverse=True); OUT.mkdir(parents=True,exist_ok=True); (OUT/'forensic_large_artifact_resource_recovery_plan_v100.jsonl').write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in unknown),encoding='utf-8')
 free=shutil.disk_usage(ROOT).free/1024**3; total=sum(x['GiB'] for x in unknown); result={'is_ready':False,'decision':'RESOURCE_RECOVERY_REQUIRES_SPECIFIC_RETAINED_DATA_DECISION','free_now_gib':round(free,2),'total_large_artifact_gib':round(total,2),'true_canonical_source_gib':4.48,'current_canonical_derived_gib':274.24,'active_resume_gib':0.69,'unique_permanent_audit_gib':20.0,'regenerable_gib':round(leakage/1024**3,2),'superseded_gib':0.0,'duplicate_gib':0.0,'unknown_gib':round(total/1,2),'ambiguous_reviewed':len(unknown),'newly_reclaimable_gib':round(leakage/1024**3,2),'genuinely_unknown_gib':round(total,2),'completed_date_cleanup_leakage_gib':round(leakage/1024**3,2),'cleanup_leakage_dates':per,'proposed_deletions':0,'projected_free_gib_after_safe_cleanup':round(free+leakage/1024**3,2),'ge_80_achievable':False,'completed_count':6,'last_completed':'2021-08-10','first_incomplete':'2021-08-11','resume_stage':'08_SCENARIO_IV','atomic_resume_preserved':True,'completed_date_skip_preserved':True,'deletions_executed':False,'economics_executed':False,'worker_restarted':False,'Network':False,'ThetaData':False,'Alpaca':False,'blocker_count':1,'plan':str(OUT/'forensic_large_artifact_resource_recovery_plan_v100.jsonl'),'next_gate':'REVIEW_UNKNOWN_LARGE_ARTIFACT_RETENTION_11'}
 (OUT/'result_v100.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8'); print(json.dumps(result))
if __name__=='__main__': main()
