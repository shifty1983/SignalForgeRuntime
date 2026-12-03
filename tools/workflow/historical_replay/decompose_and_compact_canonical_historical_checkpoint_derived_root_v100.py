from __future__ import annotations
import json,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; CP=ROOT/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'; OUT=ROOT/'artifacts/current_run/258_decompose_and_compact_canonical_historical_checkpoint_derived_root_v100'
def main():
 stage_bytes={}; files={}; dates={}; total=0
 for d in CP.iterdir():
  if not d.is_dir(): continue
  for f in d.iterdir():
   if not f.is_file(): continue
   n=f.name; k='02' if n=='historical_option_chain.jsonl' else ('06' if n=='construction.jsonl' else ('07' if n.startswith('surface_') else ('08_12' if n in {'valuation_stage08_12.jsonl','corrected_forecast.jsonl','multiplier_authority_slice.jsonl'} else ('13' if n=='pareto_dispositions.jsonl' else ('14' if n=='candidate_source_binding.jsonl' else ('15' if n=='execution_fill.jsonl' else ('16' if n=='expected_attempt_acceptance.jsonl' else ('17' if n=='exact_max_loss_acceptance.jsonl' else ('18' if n=='final_historical_decision_artifact.jsonl' or n.startswith('18_') else 'metadata')))))))))
   stage_bytes[k]=stage_bytes.get(k,0)+f.stat().st_size; files[k]=files.get(k,0)+1; dates.setdefault(k,set()).add(d.name); total+=f.stat().st_size
 plan=[]
 for k,b in sorted(stage_bytes.items()): plan.append({'stage_or_role':k,'current_bytes':b,'current_gib':round(b/1024**3,2),'file_count':files[k],'date_count':len(dates[k]),'retention_class':'CANONICAL_SOURCE_DATA' if k=='02' else ('PERMANENT_CHECKPOINT_METADATA' if k=='metadata' else ('FINAL_CANONICAL_RESULT' if k=='18' else 'REGENERABLE_INTERMEDIATE')),'proposed_action':'retain' if k in {'02','18','metadata'} else 'compact_after_stage18','projected_bytes_reclaimed':0 if k in {'02','18','metadata'} else b,'regeneration_owner':'canonical_full_range_historical_decision_data_orchestrator_v100.run_historical_decision_date'})
 OUT.mkdir(parents=True,exist_ok=True); (OUT/'canonical_historical_checkpoint_root_compaction_plan_v100.jsonl').write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in plan),encoding='utf-8')
 free=shutil.disk_usage(ROOT).free/1024**3; reclaim=sum(x['projected_bytes_reclaimed'] for x in plan); result={'is_ready':False,'decision':'CANONICAL_HISTORICAL_CHECKPOINT_ROOT_COMPACTION_PLAN_READY_FOR_REVIEW','root_path':str(CP),'total_gib':round(total/1024**3,2),'date_coverage':'1,317 checkpoint directories; 1,269 construction scope','classification':'MIXED_CANONICAL_SOURCE_AND_REGENERABLE_DERIVED_DATA','bytes_by_stage':{k:round(v/1024**3,2) for k,v in stage_bytes.items()},'research_boundaries':['R06_CONSTRUCTION','R07_SURFACE_ELIGIBLE','R12_AGGREGATED_VALUATION','R13_PARETO_RETAINED','R14_EXECUTION_INPUT','R15_EXECUTION_OUTPUT','R17_RISK_ENRICHED','R18_FINAL_DECISION_UNIVERSE'],'proposed_reclaim_gib':round(reclaim/1024**3,2),'projected_free_gib':round(free+reclaim/1024**3,2),'ge_80':free+reclaim/1024**3>=80,'ge_100':free+reclaim/1024**3>=100,'cleanup_contract_repair_identified':True,'cleanup_simulation':True,'current_authorities_deleted':0,'stage18_deleted':0,'active_resume_deleted':0,'economics_executed':False,'deletions_executed':False,'worker_restarted':False,'Network':False,'ThetaData':False,'Alpaca':False,'blocker_count':1,'plan':str(OUT/'canonical_historical_checkpoint_root_compaction_plan_v100.jsonl'),'next_gate':'REVIEW_CANONICAL_HISTORICAL_CHECKPOINT_COMPACTION_POLICY'}
 (OUT/'result_v100.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8'); print(json.dumps(result))
if __name__=='__main__': main()
