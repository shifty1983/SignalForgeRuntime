from __future__ import annotations

import argparse, hashlib, io, json, math, os, re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping

import zstandard as zstd

from signalforge.engines.behavior.asset_multi_horizon_behavior import build_signalforge_asset_multi_horizon_behavior
from signalforge.engines.options_behavior.rich_option_behavior import build_signalforge_rich_option_behavior
from signalforge.engines.strategy_selection.feature_native_strategy_maps import STRATEGY_ORDER, evaluate_signalforge_feature_native_strategy_map
from signalforge.engines.strategy_selection.feature_native_strategy_family_eligibility import build_signalforge_feature_native_strategy_family_eligibility

VERSION = "1.0.62b"
RUNTIME_VERSION = "1.0.65"
DAY = "2026-08-27"
EXPECTED_SYMBOLS = 193
STREAMS = ("at_time_quote", "greeks_eod", "open_interest")
ASSET_KEYS = ("momentum_state","relative_strength_trend","return_behavior","reversal_risk","trend_behavior","trend_quality","volume_confirmation")
OPTION_KEYS = ("expiration_count","front_back_iv_spread","gamma_concentration_state","iv_expansion_state","iv_level_state","liquidity_state","skew_state","spread_state","strike_count","surface_dislocation_state","term_expiration_count","term_structure_shape","theta_sensitivity_state","vega_sensitivity_state","volatility_risk_premium_state")
EXECUTION_ALIAS_KEYS = ("expiration_count", "liquidity_state", "spread_state", "strike_count", "term_expiration_count")
REGIME_KEYS = ("growth_regime","liquidity_regime","risk_environment","volatility_regime")

REL = {
    "market": Path("artifacts/current_run/00_sources/market_price/signalforge_qc_replay_market_price_behavior_input.json"),
    "regime": Path("artifacts/current_run/01_state/regime_date_map/signalforge_historical_regime_date_map.json"),
    "state": Path("artifacts/current_run/01_state/unified_feature_history/signalforge_historical_regime_asset_options_alignment_rows.jsonl"),
    "opp_summary": Path("artifacts/current_run/03_opportunity/opportunity_stage_summary.json"),
    "opp_rows": Path("artifacts/current_run/03_opportunity/signalforge_forecast_native_opportunity_v1519.jsonl"),
    "option_root": Path("data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576"),
    "option_lock": Path("data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576/manifests/option_dataset_incremental_ready_v1020.json"),
    "output": Path("artifacts/current_run/04_strategy_family_eligibility"),
}


def utcnow(): return datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
def clean(x): return str(x or "").strip()
def read_json(p):
    x=json.loads(p.read_text(encoding="utf-8-sig"))
    if not isinstance(x,dict): raise RuntimeError(f"expected JSON object: {p}")
    return x

def iter_jsonl(p):
    with p.open("r",encoding="utf-8-sig") as f:
        for n,line in enumerate(f,1):
            if not line.strip(): continue
            x=json.loads(line)
            if isinstance(x,dict): yield x

def sha256(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def atomic_json(p,x):
    p.parent.mkdir(parents=True,exist_ok=True); t=p.with_suffix(p.suffix+".tmp")
    t.write_text(json.dumps(x,indent=2,sort_keys=True,ensure_ascii=True)+"\n",encoding="utf-8",newline="\n"); os.replace(t,p)

def first(r,names):
    for n in names:
        if n in r and r.get(n) not in (None,""): return r.get(n)
    return None

def row_date(r): return clean(first(r,("observation_date","quote_date","decision_date","as_of_date","date","trade_date","timestamp","datetime")))[:10]
def finite(x):
    if x is None or isinstance(x,bool): return None
    try: y=float(x)
    except (TypeError,ValueError): return None
    return y if math.isfinite(y) else None

def nright(x):
    s=clean(x).lower()
    return "call" if s in {"c","call","calls"} else "put" if s in {"p","put","puts"} else s

def nnum(x):
    s=clean(x)
    try: return format(Decimal(s).normalize(),"f")
    except (InvalidOperation,ValueError): return s

def ckey(r):
    exp=clean(first(r,("expiration","expiration_date","expiry","expiry_date","exp_date")))
    strike=nnum(first(r,("strike","strike_price")))
    right=nright(first(r,("right","option_right","put_call","call_put")))
    return exp,strike,right

def zrows(p,target):
    out=[]; d=zstd.ZstdDecompressor()
    with p.open("rb") as raw, d.stream_reader(raw) as rd:
        txt=io.TextIOWrapper(rd,encoding="utf-8")
        for line in txt:
            if not line.strip(): continue
            r=json.loads(line)
            if isinstance(r,dict) and row_date(r)==target: out.append(r)
    return out

def symbol_match(p,sym):
    return re.search(r"(^|[^A-Z0-9])"+re.escape(sym.upper())+r"([^A-Z0-9]|$)",str(p).upper()) is not None

def discover(root,symbols):
    files=[p for p in (root / "normalized").rglob("*.zst") if ("year=2026" in str(p).lower() and "q=3.ndjson.zst" in str(p).lower())]
    resolved={}; missing=[]; ambiguous=[]
    for sym in symbols:
        d={}
        for stream in STREAMS:
            c=[p for p in files if stream in str(p).lower() and symbol_match(p,sym)]
            if len(c)==1: d[stream]=c[0]
            elif not c: missing.append({"symbol":sym,"stream":stream})
            else: ambiguous.append({"symbol":sym,"stream":stream,"candidates":[str(x) for x in c[:20]]})
        resolved[sym]=d
    meta={"q3_zst_file_count":len(files),"resolved_stream_file_count":sum(len(v) for v in resolved.values()),"expected_stream_file_count":len(symbols)*3,"missing":missing,"ambiguous":ambiguous}
    return resolved,meta

def chain_rows(sym,qrows,grows,orows):
    g={ckey(r):r for r in grows if all(ckey(r))}; o={ckey(r):r for r in orows if all(ckey(r))}
    out=[]; qkeys=set(); qwg=qwo=0
    for q in qrows:
        k=ckey(q)
        if not all(k): continue
        qkeys.add(k); gr=g.get(k,{}); oi=o.get(k,{})
        if not gr: qwg+=1
        if not oi: qwo+=1
        exp,_,right=k
        strike_raw=first(q,("strike","strike_price")); strike=finite(strike_raw)
        out.append({
            "symbol":sym,"underlying_symbol":sym,"decision_date":DAY,"quote_date":DAY,"observation_date":DAY,
            "expiration":exp,"expiration_date":exp,"strike":strike if strike is not None else strike_raw,"right":right,"option_right":right,
            "bid":finite(first(q,("bid","bid_price"))),"ask":finite(first(q,("ask","ask_price"))),
            "implied_volatility":finite(first(gr,("implied_vol","implied_volatility","iv","option_iv"))),
            "implied_vol":finite(first(gr,("implied_vol","implied_volatility","iv","option_iv"))),
            "delta":finite(gr.get("delta")),"gamma":finite(gr.get("gamma")),"theta":finite(gr.get("theta")),"vega":finite(gr.get("vega")),
            "volume":finite(first(gr,("volume","trade_volume"))),"open_interest":finite(first(oi,("open_interest","openInterest","oi"))),
            "underlying_price":finite(first(gr,("underlying_price","underlying","underlying_last","underlying_close"))),
        })
    return out,{"quote_rows":len(qrows),"greek_rows":len(grows),"oi_rows":len(orows),"chain_rows":len(out),"quote_without_greeks":qwg,"quote_without_oi":qwo,"greek_only_excluded":len(set(g)-qkeys),"oi_only_excluded":len(set(o)-qkeys)}

def recursive_value(x,key):
    if isinstance(x,Mapping):
        if key in x: return x.get(key)
        for v in x.values():
            z=recursive_value(v,key)
            if z is not None: return z
    elif isinstance(x,list):
        for v in x:
            z=recursive_value(v,key)
            if z is not None: return z
    return None

def option_worker(job):
    sym,qp,gp,op=job
    try:
        q=zrows(Path(qp),DAY); g=zrows(Path(gp),DAY); o=zrows(Path(op),DAY); chain,stats=chain_rows(sym,q,g,o)
        if not chain: return {"symbol":sym,"state":"missing_exact_option_chain","features":{k:None for k in OPTION_KEYS},"availability":{k:False for k in OPTION_KEYS},"chain_stats":stats,"status":"","error":""}
        r=build_signalforge_rich_option_behavior(chain,prior_history=(),asset_realized_volatility=None,as_of_date=DAY,capability_contract=None,mode="historical_replay")
        f0=dict(r.get("features") or {}) if isinstance(r,Mapping) else {}; a0=dict(r.get("availability") or {}) if isinstance(r,Mapping) else {}
        feat={}; avail={}
        for k in OPTION_KEYS:
            v=f0.get(k)
            if v is None and k in a0 and not isinstance(a0.get(k),bool): v=a0.get(k)
            if v is None: v=recursive_value(r,k)
            feat[k]=v; avail[k]=v is not None
        status=clean(r.get("status")) if isinstance(r,Mapping) else ""
        ready=bool(isinstance(r,Mapping) and (r.get("is_ready") is True or status.lower() in {"ready","ok","pass","passed"})) or all(feat[k] is not None for k in OPTION_KEYS)
        return {"symbol":sym,"state":"ready" if ready else "option_core_incomplete","features":feat,"availability":avail,"chain_stats":stats,"status":status,"error":""}
    except Exception as e:
        return {"symbol":sym,"state":"option_core_exception","features":{k:None for k in OPTION_KEYS},"availability":{k:False for k in OPTION_KEYS},"chain_stats":{},"status":"","error":f"{type(e).__name__}:{e}"}

def feature_records(x):
    found={}
    def visit(v):
        if isinstance(v,Mapping):
            sym=clean(v.get("symbol") or v.get("underlying_symbol") or v.get("ticker")).upper()
            if sym:
                nested=v.get("features") if isinstance(v.get("features"),Mapping) else {}
                vals={k:(v.get(k) if v.get(k) is not None else nested.get(k)) for k in ASSET_KEYS}; score=sum(z is not None for z in vals.values())
                old=found.get(sym); oldscore=sum((old.get(k) if old else None) is not None for k in ASSET_KEYS)
                if score>oldscore: found[sym]=vals
            for z in v.values(): visit(z)
        elif isinstance(v,list):
            for z in v: visit(z)
    visit(x); return found

def regime_row(x):
    matches=[]
    def visit(v):
        if isinstance(v,Mapping):
            d=clean(v.get("quote_date") or v.get("date") or v.get("as_of_date") or v.get("decision_date"))[:10]
            if d==DAY and all(v.get(k) is not None for k in REGIME_KEYS): matches.append(dict(v))
            for z in v.values(): visit(z)
        elif isinstance(v,list):
            for z in v: visit(z)
    visit(x)
    if not matches: raise RuntimeError(f"no exact current regime row for {DAY}")
    sigs={tuple(clean(r.get(k)) for k in REGIME_KEYS) for r in matches}
    if len(sigs)!=1: raise RuntimeError(f"conflicting regime rows: {sigs}")
    return matches[0]

def current_symbols(p):
    s={clean(r.get("symbol") or r.get("underlying_symbol")).upper() for r in iter_jsonl(p) if row_date(r)==DAY}; s.discard(""); return sorted(s)

def opportunity_stats(p):
    rows=[r for r in iter_jsonl(p) if clean(r.get("decision_date"))[:10]==DAY]
    return {"row_count":len(rows),"symbol_count":len({clean(r.get('symbol')).upper() for r in rows}),"horizons":sorted({int(r['horizon_days']) for r in rows if r.get('horizon_days') is not None})}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--repo",type=Path,required=True); ap.add_argument("--workers",type=int,default=10); a=ap.parse_args(); repo=a.repo.resolve(); workers=max(1,a.workers)
    p={k:repo/v for k,v in REL.items()}
    for k in ("market","regime","state","opp_summary","opp_rows","option_lock"):
        if not p[k].is_file(): raise RuntimeError(f"required {k} missing: {p[k]}")
    if not p["option_root"].is_dir(): raise RuntimeError(f"option authority missing: {p['option_root']}")
    s3=read_json(p["opp_summary"]); ost=opportunity_stats(p["opp_rows"])
    if not (s3.get("is_ready") is True and s3.get("decision")=="OPPORTUNITY_V1519_READY" and s3.get("decision_date")==DAY): raise RuntimeError("Stage 03 acceptance gate not satisfied")
    if ost!={"row_count":965,"symbol_count":193,"horizons":[5,10,20,40,60]}: raise RuntimeError(f"unexpected Opportunity population: {ost}")
    symbols=current_symbols(p["state"])
    if len(symbols)!=EXPECTED_SYMBOLS or "GLDM" in symbols: raise RuntimeError(f"current universe invalid count={len(symbols)} GLDM={'GLDM' in symbols}")

    print("\n--- run current Stage 04 feature-native eligibility v1.0.65 ---")
    print(f"decision date:         {DAY}\nsymbols:               {len(symbols)}\nlocal workers:         {workers}")
    print("eligibility core:      existing feature-native maps + family eligibility")
    print("economic score gate:   false\nexecution gate:        true\nOpportunity map input: false (upstream gate/lineage only)\nhistorical rows reused:none\ntracker mutation:      none")

    out=p["output"]; out.mkdir(parents=True,exist_ok=True); shards=out/"04A_option_rich_shards"; shards.mkdir(exist_ok=True)
    asset=feature_records(build_signalforge_asset_multi_horizon_behavior(read_json(p["market"])))
    regime=regime_row(read_json(p["regime"])); regfeat={k:regime.get(k) for k in REGIME_KEYS}
    files,inv=discover(p["option_root"],symbols)
    if inv["missing"] or inv["ambiguous"]:
        atomic_json(out/"stream_discovery_blocker.json",inv); raise RuntimeError("Q3 stream discovery not one-file-per-symbol/stream; inspect stream_discovery_blocker.json")
    locksha=sha256(p["option_lock"]); results={}; jobs=[]; fingerprints={}; reused=0
    for sym in symbols:
        item=files[sym]; fp=hashlib.sha256(json.dumps({"v":VERSION,"day":DAY,"lock":locksha,"files":{s:{"p":str(item[s]),"n":item[s].stat().st_size,"m":item[s].stat().st_mtime_ns} for s in STREAMS}},sort_keys=True).encode()).hexdigest(); fingerprints[sym]=fp; sh=shards/f"{sym}.json"
        if sh.is_file():
            try:
                old=read_json(sh)
                if old.get("source_fingerprint")==fp: results[sym]=old["result"]; reused+=1; continue
            except Exception: pass
        jobs.append((sym,str(item["at_time_quote"]),str(item["greeks_eod"]),str(item["open_interest"])))
    print(f"\n--- 04A current rich-option work queue ---\nselected symbols:      {len(symbols)}\nreused symbol shards:  {reused}\npending symbol shards: {len(jobs)}\nworkers:               {workers}")
    done=0
    if jobs:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            fut={pool.submit(option_worker,j):j[0] for j in jobs}
            for f in as_completed(fut):
                sym=fut[f]; r=f.result(); results[sym]=r; atomic_json(shards/f"{sym}.json",{"source_fingerprint":fingerprints[sym],"result":r}); done+=1
                if done%20==0 or done==len(jobs): print(f"04A rich-option shards: {reused+done}/{len(symbols)}")
    exc={s:r["error"] for s,r in results.items() if r.get("state")=="option_core_exception"}
    if exc: atomic_json(out/"option_core_exceptions.json",exc); raise RuntimeError(f"rich-option core exceptions={len(exc)}; inspect option_core_exceptions.json")

    fp_path=out/"signalforge_current_feature_native_rows_v1.jsonl"; fam_path=out/"signalforge_feature_native_strategy_family_eligibility_v1.jsonl"; cand_path=out/"signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
    tmps=[x.with_suffix(x.suffix+".tmp") for x in (fp_path,fam_path,cand_path)]
    missing=Counter(); optstates=Counter(); execblocks=Counter(); stratstatus=defaultdict(Counter); famstatus=defaultdict(Counter); candcounts=Counter(); ckeys=set(); dup=0; evals=0; ccount=0; rows_with=0
    with tmps[0].open("w",encoding="utf-8") as ff, tmps[1].open("w",encoding="utf-8") as gf, tmps[2].open("w",encoding="utf-8") as cf:
        for sym in symbols:
            af=asset.get(sym,{k:None for k in ASSET_KEYS}); op=results[sym]; optstates[op["state"]]+=1
            features={"asset":af,"option":op["features"],"regime":regfeat}; availability={"asset":{k:af.get(k) is not None for k in ASSET_KEYS},"option":dict(op["availability"]),"regime":{k:regfeat.get(k) is not None for k in REGIME_KEYS}}
            for k in EXECUTION_ALIAS_KEYS:
                features[k] = op["features"].get(k)
                availability[k] = bool(op["availability"].get(k))
            for domain in ("asset", "option", "regime"):
                for feature_key, availability_state in list(availability[domain].items()):
                    state_text = str(availability_state or "").strip().lower()
                    if state_text in {"available", "constrained", "missing"}:
                        availability[domain][feature_key] = state_text
                    else:
                        availability[domain][feature_key] = (
                            "available" if bool(availability_state) else "missing"
                        )
            for dom,keys in (("asset",ASSET_KEYS),("option",OPTION_KEYS),("regime",REGIME_KEYS)):
                for k in keys:
                    if features[dom].get(k) is None: missing[f"{dom}.{k}"]+=1
            exact=int((op.get("chain_stats") or {}).get("chain_rows") or 0)>0; ready=op["state"]=="ready"
            fr={"artifact_type":"signalforge_current_feature_native_eligibility_input_row","schema_version":"current_feature_native_eligibility_input.v1","row_id":f"{sym}|{DAY}","symbol":sym,"decision_date":DAY,"features":features,"availability":availability,"availability_counts":{"asset_available":sum(1 for v in availability["asset"].values() if v in {"available","constrained"}),"option_available":sum(1 for v in availability["option"].values() if v in {"available","constrained"}),"regime_available":sum(1 for v in availability["regime"].values() if v in {"available","constrained"})},"control":{"rich_option_ready":ready,"rich_option_replay_status":op["state"],"economic_score_hard_gate":False,"execution_feasibility_hard_gate":True},"lineage":{"rich_option_exact_chain_available":exact,"rich_option_chain_stats":op.get("chain_stats") or {},"option_dataset_incremental_ready_lock":str(p["option_lock"]),"option_dataset_incremental_ready_lock_sha256":locksha,"upstream_opportunity_version":"1.5.19","upstream_opportunity_horizons":[5,10,20,40,60],"opportunity_used_as_strategy_map_feature":False,"opportunity_role":"accepted_upstream_gate_and_lineage_only"}}
            ff.write(json.dumps(fr,sort_keys=True,separators=(",",":"))+"\n")
            ev=[evaluate_signalforge_feature_native_strategy_map(feature_row=fr,strategy=s) for s in STRATEGY_ORDER]; evals+=len(ev); family=build_signalforge_feature_native_strategy_family_eligibility(feature_row=fr,strategy_evaluations=ev)
            for e in ev: stratstatus[e["strategy"]][e["strategy_map_status"]]+=1
            for fn,st in family["strategy_family_statuses"].items(): famstatus[fn][st]+=1
            gf.write(json.dumps({"artifact_type":"signalforge_feature_native_strategy_family_eligibility_row","schema_version":"feature_native_strategy_family_eligibility_row.v1","row_id":f"{sym}|{DAY}","symbol":sym,"decision_date":DAY,"strategy_family_eligibility":family,"strategy_evaluations":ev,"source_current_feature_row_id":fr["row_id"]},sort_keys=True,default=str)+"\n")
            emitted=0
            for e in ev:
                if not e["is_trainable_candidate"]:
                    for reason in e["execution"]["execution_block_reasons"]: execblocks[reason]+=1
                    continue
                key=(sym,e["strategy"])
                if key in ckeys: dup+=1; continue
                ckeys.add(key); emitted+=1; ccount+=1; candcounts[e["strategy"]]+=1
                c={"artifact_type":"signalforge_feature_native_strategy_candidate_basis_row","schema_version":"feature_native_strategy_candidate_basis.v1","strategy_candidate_basis_id":f"{sym}|{DAY}|{e['strategy']}","decision_row_id":f"{sym}|{DAY}","symbol":sym,"date":DAY,"decision_date":DAY,"strategy":e["strategy"],"strategy_family":e["strategy_family"],"strategy_structure":e["strategy_structure"],"strategy_direction":e["strategy_direction"],"premium_profile":e["premium_profile"],"defined_risk":e["defined_risk"],"candidate_rank":e["candidate_rank"],"allowed_holding_period_days":e["allowed_holding_period_days"],"strategy_map_status":e["strategy_map_status"],"is_trainable_candidate":True,"asset_thesis_score":e["asset_thesis_score"],"option_structure_score":e["option_structure_score"],"regime_context_score":e["regime_context_score"],"economic_map_score":e["economic_map_score"],"execution":e["execution"],"classification_counts":e["classification_counts"],"feature_evaluations":e["feature_evaluations"],"strategy_family_status":family["strategy_family_statuses"].get(e["strategy_family"]),"strategy_family_statuses":family["strategy_family_statuses"],"source_current_feature_row_id":fr["row_id"],"source_features":features,"source_availability":availability,"source_control":fr["control"],"source_lineage":fr["lineage"],"candidate_generation_policy":{"economic_score_hard_gate":False,"execution_feasibility_hard_gate":True,"defined_risk_only_is_constraint_not_family":True,"legacy_candidate_generation_used":False}}
                cf.write(json.dumps(c,sort_keys=True,default=str)+"\n")
            if emitted: rows_with+=1
    for t,f in zip(tmps,(fp_path,fam_path,cand_path)): os.replace(t,f)
    blockers=[]
    if len(results)!=EXPECTED_SYMBOLS: blockers.append(f"option_result_count:{len(results)}!={EXPECTED_SYMBOLS}")
    if dup: blockers.append(f"duplicate_candidate_count:{dup}")
    if evals!=EXPECTED_SYMBOLS*len(STRATEGY_ORDER): blockers.append(f"evaluation_count:{evals}!={EXPECTED_SYMBOLS*len(STRATEGY_ORDER)}")
    if any(regfeat.get(k) is None for k in REGIME_KEYS): blockers.append("missing_current_regime_feature")
    if ccount <= 0:
        blockers.append("candidate_basis_row_count_zero")
    if rows_with <= 0:
        blockers.append("decision_rows_with_candidate_zero")
    summary={"artifact_type":"signalforge_current_feature_native_strategy_family_eligibility","runtime_version":RUNTIME_VERSION,"is_ready":not blockers,"decision":"FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_READY" if not blockers else "FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_BLOCKED","decision_date":DAY,"symbol_count":len(symbols),"strategy_count":len(STRATEGY_ORDER),"strategy_evaluation_count":evals,"family_eligibility_row_count":len(symbols),"candidate_basis_row_count":ccount,"decision_rows_with_candidate":rows_with,"decision_rows_without_candidate":len(symbols)-rows_with,"duplicate_candidate_key_count":dup,"option_state_counts":dict(sorted(optstates.items())),"missing_feature_counts":dict(sorted(missing.items())),"execution_block_reason_counts":dict(sorted(execblocks.items())),"strategy_candidate_counts":dict(sorted(candcounts.items())),"strategy_map_status_counts":{k:dict(sorted(v.items())) for k,v in sorted(stratstatus.items())},"strategy_family_status_counts":{k:dict(sorted(v.items())) for k,v in sorted(famstatus.items())},"policy":{"economic_score_hard_gate":False,"execution_feasibility_hard_gate":True,"defined_risk_only_is_constraint_not_family":True,"legacy_candidate_generation_used":False},"execution_alias_adapter":{"runtime_version":RUNTIME_VERSION,"source_shard_fingerprint_version":VERSION,"direct_feature_aliases":list(EXECUTION_ALIAS_KEYS),"nested_feature_domains_preserved":True,"availability_state_contract":"available|constrained|missing","boolean_availability_normalized":True,"map_core_modified":False,"family_core_modified":False},"upstream_opportunity":{"version":"1.5.19","validated":True,"stats":ost,"used_as_strategy_map_feature":False,"role":"accepted_upstream_gate_and_lineage_only","reason":"existing backtest-era feature-native maps consume asset/option/regime domains, not Forecast or Opportunity fields"},"source_bindings":{"market":str(p["market"]),"market_sha256":sha256(p["market"]),"regime":str(p["regime"]),"regime_sha256":sha256(p["regime"]),"state_universe":str(p["state"]),"state_universe_sha256":sha256(p["state"]),"option_authority":str(p["option_root"]),"option_incremental_ready_lock":str(p["option_lock"]),"option_incremental_ready_lock_sha256":locksha,"opportunity":str(p["opp_rows"]),"opportunity_sha256":sha256(p["opp_rows"])},"stream_inventory":inv,"outputs":{"feature_rows":str(fp_path),"feature_rows_sha256":sha256(fp_path),"family_eligibility_rows":str(fam_path),"family_eligibility_rows_sha256":sha256(fam_path),"candidate_basis_rows":str(cand_path),"candidate_basis_rows_sha256":sha256(cand_path)},"core_semantics":{"asset_core":"build_signalforge_asset_multi_horizon_behavior","option_core":"build_signalforge_rich_option_behavior","map_core":"evaluate_signalforge_feature_native_strategy_map","family_core":"build_signalforge_feature_native_strategy_family_eligibility","map_logic_modified":False,"family_logic_modified":False},"historical_data_products_used_as_current_inputs":False,"source_mutation":"none","core_mutation":"none","tracker_mutation":"none","blockers":blockers,"next_gate":"ACCEPT_04_ELIGIBILITY_THEN_RUN_05_CONSTRUCTION","created_utc":utcnow()}
    atomic_json(out/"strategy_family_eligibility_stage_summary.json",summary)
    if blockers: raise RuntimeError("Stage 04 physical gate failed: "+"; ".join(blockers))
    print("\n--- Stage 04 feature-native eligibility compact ---")
    print("is_ready:                    True")
    print("decision:                    FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_READY")
    print(f"decision date:               {DAY}\nsymbols:                     {len(symbols)}\nstrategies:                  {len(STRATEGY_ORDER)}\nstrategy evaluations:        {evals:,}\nfamily eligibility rows:     {len(symbols)}\ncandidate basis rows:        {ccount:,}\nrows with candidate:         {rows_with}\nrows without candidate:      {len(symbols)-rows_with}\nduplicate candidate keys:    {dup}\noption states:               {dict(sorted(optstates.items()))}")
    print("economic score hard gate:    False\nexecution feasibility gate:  True\nOpportunity used in maps:    False")
    print(f"output root:                 {out}\nnext gate:                   ACCEPT_04_ELIGIBILITY_THEN_RUN_05_CONSTRUCTION")
    return 0

if __name__ == "__main__": raise SystemExit(main())
