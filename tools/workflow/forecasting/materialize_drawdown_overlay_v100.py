from __future__ import annotations
import hashlib, json, math, time
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HISTORY = ROOT / "artifacts/current_run/185_corrected_forecast_history_drawdown_domain_v100/signalforge_forecast_history_rows_v144.jsonl"
PRED = ROOT / "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268"
DATES = ROOT / "artifacts/current_run/04_v1256_corrected_current_scope_date_authority_v1358/required_forecast_decision_dates_current_scope_v1358.json"
MODEL = ROOT / "artifacts/current_run/04_v148_model_map_binding_v1224/frozen_v148_model_map_binding_summary_v1224.json"
OUT = ROOT / "artifacts/current_run/191_historical_forecast_drawdown_overlay_v100"

def mean(s, n): return s / n if n else None
def policy(p, g, s, r, sr):
    kind = p
    if kind == "global": return mean(*g)
    if kind == "symbol_or_global": return mean(*(s if s[1] >= 30 else g))
    if kind == "regime_or_global": return mean(*(r if r[1] >= 30 else g))
    if kind == "hierarchical30":
        return mean(*(sr if sr[1] >= 30 else s if s[1] >= 30 else r if r[1] >= 30 else g))
    if kind.startswith("shrink_symbol_k"):
        k=float(kind.rsplit("k",1)[1]); w=s[1]/(s[1]+k) if s[1] else 0
        sm = s[0] / s[1] if s[1] else None
        gm = g[0] / g[1] if g[1] else None
        if gm is None:
            return sm
        if sm is None:
            return gm
        return w * sm + (1.0 - w) * gm
    if kind.startswith("shrink_state_k"):
        k=float(kind.rsplit("k",1)[1])
        sm=s[0]/s[1] if s[1] else (g[0]/g[1] if g[1] else None)
        gm=g[0]/g[1] if g[1] else None
        if sm is None: return None
        sw=s[1]/(s[1]+k) if s[1] else 0
        sp=sw*sm+(1-sw)*gm if gm is not None else sm
        srm=sr[0]/sr[1] if sr[1] else sp
        rw=sr[1]/(sr[1]+k) if sr[1] else 0
        return rw*srm+(1-rw)*sp
    raise ValueError(kind)

def main():
    t=time.perf_counter(); dates=json.loads(DATES.read_text())['dates']
    model=json.loads(MODEL.read_text())['bound_model_map']['path']; mm=json.loads(Path(model).read_text())['model_map']
    rows=[]
    with HISTORY.open(encoding='utf-8') as f:
        for line in f:
            x=json.loads(line); v=x.get('forward_drawdown_before_upside')
            if v is not None and math.isfinite(float(v)): rows.append((x['target_end'][:10],x['symbol'].upper(),x.get('regime') or '',int(x['horizon_days']),float(v)))
    rows.sort(key=lambda x:x[0]); gi=defaultdict(lambda:[0.0,0]); sy=defaultdict(lambda:[0.0,0]); rg=defaultdict(lambda:[0.0,0]); sr=defaultdict(lambda:[0.0,0]); j=0
    OUT.mkdir(parents=True,exist_ok=True); out=OUT/'drawdown_overlay.jsonl'; n=0
    with out.open('w',encoding='utf-8',newline='\n') as w:
        for ds in dates:
            while j<len(rows) and rows[j][0] < ds:
                _,sym,reg,h,v=rows[j]; gi[h][0]+=v;gi[h][1]+=1;sy[(sym,h)][0]+=v;sy[(sym,h)][1]+=1;rg[(reg,h)][0]+=v;rg[(reg,h)][1]+=1;sr[(sym,reg,h)][0]+=v;sr[(sym,reg,h)][1]+=1;j+=1
            pdir=PRED/f'decision_date={ds}'/'signalforge_calibrated_forecast_replay_v148.jsonl'
            if not pdir.exists(): continue
            for line in pdir.open(encoding='utf-8'):
                x=json.loads(line); h=int(x['horizon_days']); key=f'drawdown_before_upside:{h}'; g=gi[h]; s=sy[(x['symbol'].upper(),h)]; r=rg[(x.get('regime') or '',h)]; z=sr[(x['symbol'].upper(),x.get('regime') or '',h)]; v=policy(mm[key],g,s,r,z)
                if v is None or not math.isfinite(v) or v>0: raise RuntimeError(f'invalid drawdown {ds} {x["symbol"]} {h}: {v}')
                w.write(json.dumps({'decision_date':ds,'symbol':x['symbol'],'horizon_days':h,'drawdown_before_upside':v,'corrected_history_sha256':'2480e625fdbd3e12cd83aca820a12ee8690bca297b3769c413f94f64aaa8bb67'},sort_keys=True,separators=(',',':'))+'\n'); n+=1
    sha=hashlib.sha256(out.read_bytes()).hexdigest(); (OUT/'result.json').write_text(json.dumps({'rows':n,'date_count':len(dates),'sha256':sha,'elapsed_seconds':time.perf_counter()-t},indent=2)+'\n')
    print(json.dumps({'rows':n,'date_count':len(dates),'sha256':sha,'elapsed_seconds':time.perf_counter()-t}))
if __name__=='__main__': main()
