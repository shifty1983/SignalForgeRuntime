from __future__ import annotations
import hashlib, json
from pathlib import Path

REPO = Path(r"C:\Users\02011715\Documents\SignalForgeRuntime")
ASSET = REPO / "artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl"
REGIME = REPO / "artifacts/current_run/01_state/regime_history/signalforge_historical_regime_rows.jsonl"
SUMMARY = REPO / "artifacts/current_run/01_state/historical_behavior/signalforge_historical_behavior_rows_summary.json"
OPTION = REPO / "artifacts/current_run/01_state/option_state/historical/signalforge_historical_option_behavior_rows.jsonl"
REFRESH = REPO / "artifacts/current_run/01_state/asset_behavior/historical/refresh_summary.json"
MANIFEST = REPO / "artifacts/current_run/workflow_manifest.json"

def sha256(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()

def line_count(p):
    if not p.exists(): return 0
    return sum(1 for x in p.open("r",encoding="utf-8-sig") if x.strip())

def scan_asset(p):
    rows=0; syms=set(); dates=set(); seen=set(); dup=0
    with p.open("r",encoding="utf-8-sig") as f:
        for n,line in enumerate(f,1):
            if not line.strip(): continue
            r=json.loads(line)
            s=str(r.get("symbol") or r.get("ticker") or r.get("underlying_symbol") or "").upper()
            d=str(r.get("date") or r.get("quote_date") or r.get("feature_date") or "")[:10]
            if not s or not d: raise RuntimeError(f"{p}:{n}: missing symbol/date")
            k=(s,d)
            if k in seen: dup+=1
            seen.add(k); syms.add(s); dates.add(d); rows+=1
    return rows,syms,dates,dup

def main():
    for p in (ASSET,REGIME,SUMMARY):
        if not p.exists(): raise FileNotFoundError(p)
    eng=json.loads(SUMMARY.read_text(encoding="utf-8-sig"))
    rows,syms,dates,dup=scan_asset(ASSET)
    regime_rows=line_count(REGIME)
    option_rows=line_count(OPTION)
    gates={
        "engine_ready": bool(eng.get("is_ready")),
        "engine_blockers_zero": int(eng.get("blocker_count") or 0)==0,
        "asset_rows_254916": rows==254916,
        "asset_symbols_194": len(syms)==194,
        "asset_dates_1314": len(dates)==1314,
        "asset_range": bool(dates) and min(dates)=="2021-06-01" and max(dates)=="2026-08-24",
        "asset_keys_unique": dup==0,
        "regime_rows_present": regime_rows>0,
        "option_rows_absent_asset_only": option_rows==0,
    }
    ready=all(gates.values())
    out={
        "artifact_type":"signalforge_current_historical_asset_behavior_refresh",
        "version":"1.0.1",
        "layout_contract":"semantic_state_folders",
        "is_ready":ready,
        "asset_behavior_row_count":rows,
        "asset_symbol_count":len(syms),
        "asset_date_count":len(dates),
        "regime_row_count":regime_rows,
        "option_behavior_row_count":option_rows,
        "duplicate_symbol_date_key_count":dup,
        "asset_behavior_rows":str(ASSET),
        "asset_behavior_rows_sha256":sha256(ASSET),
        "regime_rows":str(REGIME),
        "regime_rows_sha256":sha256(REGIME),
        "engine_summary":str(SUMMARY),
        "gates":gates,
    }
    REFRESH.write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
    try: m=json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
    except Exception: m={}
    m.setdefault("stages",{})["01B_historical_asset_behavior"]={
        "state":"ready" if ready else "blocked",
        "layout_contract":"semantic_state_folders",
        "output":str(ASSET.relative_to(REPO)),
        "regime_rows":str(REGIME.relative_to(REPO)),
        "normalizer_summary":str(SUMMARY.relative_to(REPO)),
        "row_count":rows,"symbol_count":len(syms),"date_count":len(dates),
        "sha256":out["asset_behavior_rows_sha256"],
    }
    m["workflow_contract_version"]="1.1.1"
    MANIFEST.write_text(json.dumps(m,indent=2)+"\n",encoding="utf-8")
    print("\n--- corrected historical behavior layout compact ---")
    print(f"is_ready:                    {ready}")
    print(f"asset behavior rows:         {rows:,}")
    print(f"asset symbols:               {len(syms):,}")
    print(f"asset dates:                 {len(dates):,}")
    print(f"regime rows:                 {regime_rows:,}")
    print(f"option rows (asset pass):    {option_rows:,}")
    print(f"duplicate symbol/date keys:  {dup:,}")
    print(f"asset rows sha256:           {out['asset_behavior_rows_sha256']}")
    print(f"summary:                     {REFRESH}")
    if ready:
        print("\nSTATUS: SEMANTIC_LAYOUT_READY"); return 0
    print("\nSTATUS: BLOCKED"); print(json.dumps(gates,indent=2)); return 2

if __name__=="__main__":
    raise SystemExit(main())
