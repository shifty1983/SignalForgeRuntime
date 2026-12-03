import json, hashlib, traceback
from datetime import datetime, timezone
from pathlib import Path
import importlib.util, sys

ROOT=Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TERM=ROOT/'artifacts/current_run/terminal_output'
PKG=ROOT/'artifacts/current_run/502_execute_corrected_d_plus_1_stage15_replay_v101'; PKG.mkdir(parents=True,exist_ok=True)
INV=ROOT/'artifacts/current_run/481_reconcile_d_plus_1_stage15_missing_execution_evidence_v100/executable_missing_leg_inventory_v100.jsonl'
IDX=ROOT/'artifacts/current_run/171_register_recovered_late_historical_option_source_partitions_v100/full_historical_source_manifest_index_v102.json'
ORCH=ROOT/'tools/workflow/historical_replay/canonical_full_range_historical_decision_data_orchestrator_v100.py'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
modspec=importlib.util.spec_from_file_location('orch',ORCH); orch=importlib.util.module_from_spec(modspec); sys.modules['orch']=orch; modspec.loader.exec_module(orch)
inventory=[json.loads(x) for x in INV.read_text(encoding='utf-8-sig').splitlines() if x.strip()]
dates=sorted({str(x['decision_date']) for x in inventory})
index=json.loads(IDX.read_text(encoding='utf-8-sig')); manifests={x['decision_date']:x for x in index['manifests']}
rows=[]; failures=[]
for d in dates:
    ref=manifests.get(d)
    if not ref: failures.append({'decision_date':d,'error':'source_manifest_missing'}); continue
    try:
        out=orch.run_historical_decision_date(d,ROOT/ref['path'],orch.CHECKPOINT_ROOT/d,orch.MULTIPLIER_REGISTRY,execute=True,max_stage=15)
        rows.append({'decision_date':d,'status':out.get('status'),'execution_date':out.get('execution',{}).get('execution_date'),'checkpoint_root':out.get('checkpoint_root')})
    except Exception as e:
        failures.append({'decision_date':d,'error':str(e),'traceback':traceback.format_exc()})
result={'artifact_type':'signalforge_corrected_d_plus_1_stage15_replay_v101','gate':'EXECUTE_CORRECTED_D_PLUS_1_STAGE15_REPLAY_V101','is_ready':not failures,'decision':'CORRECTED_D_PLUS_1_STAGE15_REPLAY_COMPLETE' if not failures else 'CORRECTED_D_PLUS_1_STAGE15_REPLAY_BLOCKED','blocker_count':len(failures),'predecessor_result':'artifacts/current_run/501_bind_full_range_stage15_caller_v101/result_v100.json','frozen_manifest_sha256':'5988baa6b5af03bcbcdc8257afece43ad77fd8217a1d1d3b8f17c47831d338c3','inventory_leg_count':len(inventory),'affected_decision_date_count':len(dates),'completed_decision_date_count':len(rows),'failed_decision_date_count':len(failures),'rows':rows,'failures':failures,'stage15_only':True,'stage16_executed':False,'stage17_executed':False,'stage18_rebuilt':False,'stage21_rebuilt':False,'performance_recomputed':False,'production_files_changed':False,'research_files_changed':False,'canonical_files_changed':False,'historical_candidate_files_changed':False,'accepted_utc':datetime.now(timezone.utc).isoformat()}
out=PKG/'result_v100.json'; out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
compact={'is_ready':result['is_ready'],'decision':result['decision'],'blocker_count':result['blocker_count'],'affected_decision_date_count':len(dates),'completed_decision_date_count':len(rows),'failed_decision_date_count':len(failures),'stage15_only':True,'stage16_executed':False,'stage17_executed':False,'stage18_rebuilt':False,'stage21_rebuilt':False,'performance_recomputed':False,'next_gate':'RECONCILE_CORRECTED_D_PLUS_1_STAGE15_REPLAY_V101' if not failures else 'REPAIR_CORRECTED_D_PLUS_1_STAGE15_REPLAY_V101','result_artifact':str(out.relative_to(ROOT))}
TERM.joinpath('compact_result.txt').write_text('\n'.join(f'{k}: {str(v).lower() if isinstance(v,bool) else v}' for k,v in compact.items())+'\n',encoding='utf-8'); TERM.joinpath('errors.txt').write_text(('' if not failures else json.dumps(failures,indent=2)+'\n'),encoding='utf-8'); TERM.joinpath('run_console.txt').write_text(json.dumps(compact,indent=2)+'\n',encoding='utf-8'); print(json.dumps(compact,sort_keys=True))
