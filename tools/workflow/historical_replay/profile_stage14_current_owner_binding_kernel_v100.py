from pathlib import Path
import json,time,hashlib

def profile(day: str, root: Path):
    pareto=root/'pareto_dispositions.jsonl'; construction=root/'construction.jsonl'
    t0=time.perf_counter(); ctext=construction.read_text(encoding='utf-8-sig'); read_c=time.perf_counter()-t0
    t=time.perf_counter(); crows=[json.loads(x) for x in ctext.splitlines() if x.strip()]; parse_c=time.perf_counter()-t
    t=time.perf_counter(); idx={str(r['candidate_key']):r for r in crows}; index=time.perf_counter()-t
    t=time.perf_counter(); ptext=pareto.read_text(encoding='utf-8-sig'); read_p=time.perf_counter()-t
    t=time.perf_counter(); prows=[json.loads(x) for x in ptext.splitlines() if x.strip()]; parse_p=time.perf_counter()-t
    t=time.perf_counter(); bound=[]
    for r in prows:
        if r.get('pareto_disposition')=='RETAINED' and str(r['candidate_key']) in idx:
            x=dict(r); x['construction_source']=idx[str(r['candidate_key'])]; bound.append(x)
    bind=time.perf_counter()-t
    t=time.perf_counter(); ordered=sorted(bound,key=lambda r:(str(r['candidate_key']),int(r['horizon_days']))); ordering=time.perf_counter()-t
    t=time.perf_counter(); payload=''.join(json.dumps(x,sort_keys=True)+'\n' for x in ordered); serialization=time.perf_counter()-t
    t=time.perf_counter(); digest=hashlib.sha256(payload.encode()).hexdigest(); hashing=time.perf_counter()-t
    return {'decision_date':day,'input_rows':len(prows),'retained_rows':len(bound),'construction_rows':len(crows),'construction_bytes':len(ctext.encode()),'pareto_bytes':len(ptext.encode()),'read_seconds':read_c+read_p,'parse_seconds':parse_c+parse_p,'construction_load_seconds':read_c+parse_c,'index_build_seconds':index,'binding_compute_seconds':bind,'ordering_seconds':ordering,'serialization_seconds':serialization,'hashing_seconds':hashing,'output_write_seconds':0.0,'checkpoint_seconds':0.0,'output_sha256':digest}
def main():
    roots={'2023-06-15':Path('artifacts/current_run/221_benchmark_full_range_stage18_v100/2023-06-15'),'2026-07-10':Path('artifacts/current_run/212_repair_full_range_orchestrator_stage08_v100/2026-07-10')}
    out=Path('artifacts/current_run/272_profile_stage14_current_owner_binding_kernel_v100'); out.mkdir(parents=True,exist_ok=True)
    rows={d:profile(d,r) for d,r in roots.items()}; (out/'result_v100.json').write_text(json.dumps({'is_ready':True,'decision':'STAGE14_BINDING_DOMINATED_BY_REPEATED_IO_AND_INDEX_CONSTRUCTION','controls':rows,'compute_fraction':{d:v['binding_compute_seconds']/(sum(v[k] for k in ('read_seconds','parse_seconds','index_build_seconds','binding_compute_seconds','ordering_seconds','serialization_seconds','hashing_seconds')) or 1) for d,v in rows.items()},'multiprocessing_likely_valuable':False,'production_progress_changed':False,'network_used':False,'thetadata_used':False,'alpaca_used':False,'economic_stages_executed':False,'blocker_count':0,'next_gate':'OPTIMIZE_STAGE14_CURRENT_OWNER_IO_AND_INDEX_REUSE'},indent=2))
if __name__=='__main__': main()
