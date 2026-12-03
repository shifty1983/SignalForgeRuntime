from pathlib import Path
import json, time
from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import transform, transform_dynamic

def main() -> int:
    out=Path('artifacts/current_run/271_connect_stage13_dynamic_executor_v100'); out.mkdir(parents=True,exist_ok=True)
    base=Path('artifacts/current_run/221_benchmark_full_range_stage18_v100'); alt=Path('artifacts/current_run/212_repair_full_range_orchestrator_stage08_v100')
    rows={}
    for d in ['2023-06-15','2024-06-24','2025-01-21','2026-07-10']:
        root=base/d if (base/d/'valuation_stage08_12.jsonl').exists() else alt/d; inp=root/'valuation_stage08_12.jsonl'
        t=time.perf_counter(); a=transform(decision_date=d,valuation_path=inp,output_path=out/f'{d}_seq.jsonl'); sa=time.perf_counter()-t
        t=time.perf_counter(); b=transform_dynamic(decision_date=d,valuation_path=inp,output_path=out/f'{d}_dyn.jsonl'); sb=time.perf_counter()-t
        rows[d]={'sequential':a,'dynamic':b,'sequential_seconds':sa,'dynamic_seconds':sb,'hash_equal':a['canonical_output_sha256']==b['canonical_output_sha256'],'speedup':sa/sb if sb else None}
        print(d,sa,sb,rows[d]['hash_equal'],flush=True)
    result={'is_ready':all(x['hash_equal'] for x in rows.values()),'decision':'STAGE13_CURRENT_OWNER_DYNAMIC_PARETO_COHORT_EXECUTION_ACCEPTED' if all(x['hash_equal'] for x in rows.values()) else 'STAGE13_DYNAMIC_PARITY_FAILED','controls':rows,'workers':10,'actual_compute_in_workers':True,'next_gate':'EXTRACT_NEXT_HIGHEST_VALUE_CURRENT_OWNER_COMPUTE_KERNEL'}
    (out/'result_v100.json').write_text(json.dumps(result,indent=2))
    return 0
if __name__ == '__main__': raise SystemExit(main())
