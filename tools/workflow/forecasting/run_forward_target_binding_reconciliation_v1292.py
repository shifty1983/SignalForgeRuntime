from __future__ import annotations
import argparse, ast, importlib.util, inspect, json, re, sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

VERSION='1.0.292'
HORIZONS=(5,10,20,40,60)
TOL=4
PANEL_REL=Path('artifacts/current_run/04_Greek_only_quarter_native_full_surface_targets_v1291/historical_physical_surface_panel_v1291.jsonl')
TARGET_REL=Path('artifacts/current_run/04_Greek_only_quarter_native_full_surface_targets_v1291/historical_physical_surface_forward_targets_v1291.jsonl')
V1220_REL=Path('tools/workflow/forecasting/run_full_physical_surface_targets_v1220.py')
OUT_REL=Path('artifacts/current_run/04_forward_target_binding_reconciliation_v1292')

def load_module(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    mod=importlib.util.module_from_spec(spec); sys.modules[name]=mod; spec.loader.exec_module(mod); return mod

def norm_day(v):
    if v in (None,''): return None
    if isinstance(v,datetime): return v.date().isoformat()
    if isinstance(v,date): return v.isoformat()
    s=str(v).strip()
    if len(s)>=10:
        try: return date.fromisoformat(s[:10]).isoformat()
        except: pass
    m=re.match(r'^(20\d{2})([01]\d)([0-3]\d)',s)
    if m:
        try: return date(int(m.group(1)),int(m.group(2)),int(m.group(3))).isoformat()
        except: pass
    return None

def read_jsonl(path):
    rows=[]
    with path.open('r',encoding='utf-8-sig',errors='ignore') as f:
        for line in f:
            s=line.strip()
            if not s: continue
            x=json.loads(s)
            if isinstance(x,dict): rows.append(x)
    return rows

def write_jsonl(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8',newline='\n') as f:
        for r in rows: f.write(json.dumps(r,sort_keys=True,default=str)+'\n')

def symbol(r):
    for k in ('symbol','underlying_symbol','ticker','underlying'):
        if r.get(k) not in (None,''): return str(r[k]).strip().upper()
    return None

def find_date_key(rows):
    keys=set().union(*(r.keys() for r in rows[:5000]))
    ranked=[]
    for k in keys:
        vals=[norm_day(r.get(k)) for r in rows[:5000]]
        parsed=[x for x in vals if x]
        if not parsed: continue
        low=k.lower(); score=0
        for token,w in [('quote_date',1000),('decision_date',900),('observation_date',850),('surface_date',800),('date',700),('day',500)]:
            if token in low: score+=w
        ranked.append((score,len(parsed),len(set(parsed)),k,min(parsed),max(parsed)))
    if not ranked: raise RuntimeError('no date key found in v1291 panel')
    ranked.sort(reverse=True)
    return ranked[0][3], ranked[:20]

def target_stats(rows):
    return {
        'rows':len(rows),
        'true':sum(r.get('target_found') is True for r in rows),
        'false':sum(r.get('target_found') is False for r in rows),
        'missing':sum('target_found' not in r or r.get('target_found') is None for r in rows),
    }

def independent_matches(rows,date_key):
    by=defaultdict(set)
    for r in rows:
        s=symbol(r); d=norm_day(r.get(date_key))
        if s and d: by[s].add(d)
    counts={h:0 for h in HORIZONS}; candidates={h:0 for h in HORIZONS}
    dates=set()
    for s,ds in by.items():
        ds=set(ds); dates|=ds
        for d0s in ds:
            d0=date.fromisoformat(d0s)
            for h in HORIZONS:
                candidates[h]+=1
                target=d0+timedelta(days=h)
                if any((target+timedelta(days=o)).isoformat() in ds for o in range(TOL+1)):
                    counts[h]+=1
    return {'symbols':len(by),'dates':len(dates),'per_horizon_found':counts,'per_horizon_candidates':candidates,'total_found':sum(counts.values()),'total_candidates':sum(candidates.values())}

def source_trace(path):
    txt=path.read_text(encoding='utf-8-sig',errors='ignore')
    tree=ast.parse(txt)
    fn=next((n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='build_forward_targets'),None)
    if fn is None: raise RuntimeError('build_forward_targets not found in v1220')
    literals=sorted({n.value for n in ast.walk(fn) if isinstance(n,ast.Constant) and isinstance(n.value,str)})
    return txt, fn, literals

def call_target_builder(fn,rows):
    sig=inspect.signature(fn); kwargs={}; unknown=[]
    for name,p in sig.parameters.items():
        low=name.lower()
        if low in ('rows','surface_rows','panel_rows','surface_panel','panel','observations'):
            kwargs[name]=rows
        elif 'horizon' in low:
            kwargs[name]=list(HORIZONS)
        elif 'tolerance' in low or 'max_gap' in low:
            kwargs[name]=TOL
        elif p.default is inspect._empty:
            unknown.append(name)
    if unknown: raise RuntimeError(f'unmapped required build_forward_targets args={unknown}; signature={sig}')
    result=fn(**kwargs)
    if result is None: return rows, str(sig), 'None'
    if isinstance(result,list) and all(isinstance(x,dict) for x in result): return result,str(sig),'list'
    if isinstance(result,tuple):
        for x in result:
            if isinstance(x,list) and all(isinstance(y,dict) for y in x): return x,str(sig),'tuple/list'
    if isinstance(result,dict):
        for k in ('rows','targets','target_rows','forward_targets','forward_target_rows','output_rows','result'):
            x=result.get(k)
            if isinstance(x,list) and all(isinstance(y,dict) for y in x): return x,str(sig),f'dict:{k}'
    try:
        x=list(result)
        if all(isinstance(y,dict) for y in x): return x,str(sig),'iterable'
    except: pass
    raise RuntimeError(f'cannot normalize build_forward_targets result type={type(result).__name__}')

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--repo',required=True); args=ap.parse_args()
    repo=Path(args.repo).resolve(); panelp=repo/PANEL_REL; targetp=repo/TARGET_REL; v1220p=repo/V1220_REL
    for label,p in [('panel',panelp),('targets',targetp),('v1220',v1220p)]:
        if not p.is_file(): raise RuntimeError(f'missing {label}: {p}')
    print('--- forward-target binding reconciliation v1.0.292 ---')
    print(f'repository root:              {repo}')
    print('surface rerun:                NO')
    print('quarter/source reads:         NO')
    panel=read_jsonl(panelp); current=read_jsonl(targetp)
    dk,ranked=find_date_key(panel); cur=target_stats(current); ind=independent_matches(panel,dk)
    print(f'panel_rows:                   {len(panel)}')
    print(f'source_date_key:              {dk}')
    print(f'current_target_found_true:    {cur["true"]}')
    print(f'independent_forward_matches:  {ind["total_found"]}')
    print(f'found_by_horizon:             {ind["per_horizon_found"]}')
    if ind['total_found']==0: raise RuntimeError('independent calendar found no forward matches')
    txt,fn_ast,literals=source_trace(v1220p)
    mod=load_module('sf_v1220_repair',v1220p)
    aliases={'quote_date','decision_date','observation_date','surface_date','date','day'}
    for lit in literals:
        low=lit.lower()
        if lit.isidentifier() and ('date' in low or 'day' in low) and 'target' not in low and 'future' not in low:
            aliases.add(lit)
    compat=[]
    for r in panel:
        d=norm_day(r.get(dk)); q=dict(r)
        if d:
            for a in aliases:
                if q.get(a) in (None,''): q[a]=d
        compat.append(q)
    repaired,sig,result_type=call_target_builder(mod.build_forward_targets,compat)
    rep=target_stats(repaired)
    blockers=[]
    if len(repaired)!=len(panel): blockers.append(f'repaired_row_count:{len(repaired)}!={len(panel)}')
    if rep['true']<=0: blockers.append('exact_v1220_reinvocation_still_zero_target_found_true')
    out=repo/OUT_REL; out.mkdir(parents=True,exist_ok=True)
    repairedp=out/'historical_physical_surface_forward_targets_v1292.jsonl'
    if not blockers: write_jsonl(repairedp,repaired)
    summary={
        'artifact_type':'signalforge_forward_target_binding_reconciliation_summary',
        'runtime_version':VERSION,
        'is_ready':not blockers,
        'decision':'FORWARD_TARGET_BINDING_RECONCILED_FROM_ACCEPTED_V1291_SURFACE' if not blockers else 'FORWARD_TARGET_BINDING_RECONCILIATION_BLOCKED',
        'v1291_surface_accepted':True,
        'surface_rerun_required':False,
        'panel_rows':len(panel),'panel_symbols':ind['symbols'],'panel_dates':ind['dates'],'source_date_key':dk,
        'current_target_found_true':cur['true'],'independent_forward_matches':ind,
        'v1220_signature':sig,'v1220_result_type':result_type,'date_aliases_supplied':sorted(aliases),
        'repaired_target_rows':len(repaired),'repaired_target_found_true':rep['true'],'repaired_target_found_false':rep['false'],
        'blocker_count':len(blockers),'blockers':blockers,
        'next_gate':'DERIVE_EXTENDED_TARGET_ELIGIBLE_FORECAST_DATE_MANIFEST_FROM_V1292' if not blockers else 'RECONCILE_ONLY_REPORTED_FORWARD_TARGET_BLOCKER',
        'repaired_targets':str(repairedp) if not blockers else None,
    }
    evidence=dict(summary); evidence.update({'current_target_stats':cur,'date_key_rank':ranked,'v1220_string_literals':literals,'repaired_target_stats':rep})
    sp=out/'forward_target_binding_reconciliation_summary_v1292.json'; ep=out/'forward_target_binding_reconciliation_evidence_v1292.json'
    sp.write_text(json.dumps(summary,indent=2,sort_keys=True,default=str)+'\n',encoding='utf-8')
    ep.write_text(json.dumps(evidence,indent=2,sort_keys=True,default=str)+'\n',encoding='utf-8')
    print('--- compact result ---')
    for k,v in [('is_ready',not blockers),('decision',summary['decision']),('v1291_surface_accepted',True),('surface_rerun_required',False),('panel_rows',len(panel)),('panel_symbols',ind['symbols']),('panel_dates',ind['dates']),('current_target_found_true',cur['true']),('independent_forward_matches',ind['total_found']),('repaired_target_found_true',rep['true']),('blocker_count',len(blockers)),('next_gate',summary['next_gate'])]:
        print(f'{k+":":30} {v}')
    for b in blockers: print(f'  BLOCKER: {b}')
    if not blockers: print(f'repaired_targets:             {repairedp}')
    print(f'evidence:                     {ep}')
    print(f'summary:                      {sp}')
    return 0

if __name__=='__main__': raise SystemExit(main())
