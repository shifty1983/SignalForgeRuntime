from __future__ import annotations
import argparse, csv, hashlib, importlib.util, inspect, io, json, re, sqlite3
from collections import Counter, defaultdict
from pathlib import Path
import zstandard as zstd

STREAMS=("at_time_quote","greeks_eod","open_interest")
VERSION="1.5.75b"

def load_json(p): return json.loads(p.read_text(encoding="utf-8-sig"))

def load_runner(repo):
    src=repo/"tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
    spec=importlib.util.spec_from_file_location("sf_v1571c",src)
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod,src

def walk_dicts(obj,path=()):
    if isinstance(obj,dict):
        yield path,obj
        for k,v in obj.items(): yield from walk_dicts(v,path+(str(k),))
    elif isinstance(obj,list):
        for i,v in enumerate(obj): yield from walk_dicts(v,path+(str(i),))

def stream_meta(receipt,stream):
    best=None
    for path,d in walk_dicts(receipt):
        text=" ".join(map(str,path))+ " "+" ".join(map(str,d.keys()))+" "+" ".join(
            str(v) for v in d.values() if isinstance(v,str))
        score=(10 if stream in text.lower() else 0)
        score+=4*sum("sha" in str(k).lower() for k in d)
        score+=3*sum("row" in str(k).lower() and "count" in str(k).lower() for k in d)
        score+=3*sum("path" in str(k).lower() for k in d)
        if score and (best is None or score>best[0]): best=(score,path,d)
    return best

def meta_hash(meta):
    if not meta:return None
    d=meta[2]
    for pref in ("sha256_uncompressed_ndjson","raw_sha256","uncompressed_sha256","sha256"):
        for k,v in d.items():
            if str(k).lower()==pref and isinstance(v,str) and re.fullmatch(r"[0-9a-fA-F]{64}",v):
                return v.lower()
    return None

def meta_path(meta,authority):
    if not meta:return None
    for k,v in meta[2].items():
        if "path" in str(k).lower() and isinstance(v,str) and v.lower().endswith(".zst"):
            p=Path(v); return p if p.is_absolute() else authority/p
    return None

def sha_file(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(8*1024*1024),b""): h.update(b)
    return h.hexdigest()

def raw_bytes(p):
    chunks=[]; d=zstd.ZstdDecompressor()
    with p.open("rb") as f:
        with d.stream_reader(f) as r:
            while True:
                b=r.read(8*1024*1024)
                if not b: break
                chunks.append(b)
    return b"".join(chunks)

def hashes_and_samples(p):
    raw=raw_bytes(p)
    exact=hashlib.sha256(raw).hexdigest()
    h=hashlib.sha256(); samples=[]; rows=0
    for line in raw.splitlines():
        if not line.strip(): continue
        obj=json.loads(line); rows+=1
        if len(samples)<3:
            samples.append({
                "keys":sorted(obj.keys()) if isinstance(obj,dict) else [],
                "scalar_values":{k:v for k,v in obj.items()
                    if isinstance(v,(str,int,float,bool)) or v is None} if isinstance(obj,dict) else {"repr":repr(obj)[:1000]},
                "nested_keys":{k:sorted(v.keys()) for k,v in obj.items() if isinstance(v,dict)} if isinstance(obj,dict) else {}
            })
        h.update((json.dumps(obj,separators=(",",":"),sort_keys=True,ensure_ascii=False)+"\n").encode("utf-8"))
    return {
        "compressed_file_sha256":sha_file(p),
        "exact_uncompressed_sha256":exact,
        "canonical_reserialized_sha256":h.hexdigest(),
        "physical_row_count":rows,
        "sample_rows":samples,
    }

def sha_text(vals):
    h=hashlib.sha256()
    for v in vals:h.update(str(v).encode());h.update(b"\n")
    return h.hexdigest()

def daily_candidates(conn,sid,stream):
    rows=conn.execute("""select quote_date,status,raw_sha256,row_count from requests
        where shard_id=? and stream=? order by quote_date""",(sid,stream)).fetchall()
    hs=[str(r["raw_sha256"]) for r in rows if r["status"]=="complete" and r["raw_sha256"]]
    return {
        "request_state_count":len(rows),
        "complete_request_count":sum(r["status"]=="complete" for r in rows),
        "provider_no_data_request_count":sum(r["status"]=="provider_no_data" for r in rows),
        "sum_daily_row_count":sum(int(r["row_count"] or 0) for r in rows),
        "sha_text_daily_raw_sha256":sha_text(hs),
        "sha256_join_daily_raw_sha256":hashlib.sha256("".join(hs).encode()).hexdigest(),
        "sha256_newline_join_daily_raw_sha256":hashlib.sha256(("\n".join(hs)+("\n" if hs else "")).encode()).hexdigest(),
    }

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--repository-root",required=True);ap.add_argument("--authority-root",required=True)
    a=ap.parse_args();repo=Path(a.repository_root).resolve();authority=Path(a.authority_root).resolve()
    mod,src=load_runner(repo)
    cert=repo/"artifacts/current_run/00_sources/options/thetadata_raw_authority_completeness_certification_v1575a"
    mm=cert/"receipt_hash_mismatches.csv"
    with mm.open("r",encoding="utf-8-sig",newline="") as f: mismatch=list(csv.DictReader(f))
    bad=[] 
    for r in mismatch:
        if r["shard_id"] not in bad: bad.append(r["shard_id"])
    conn=sqlite3.connect(str(authority/"state/acquisition_state_v1571.sqlite"));conn.row_factory=sqlite3.Row
    allsid=[r["shard_id"] for r in conn.execute("select shard_id from shards where status='complete' order by shard_id")]
    samples=[bad[0]]
    good=next((s for s in allsid if s not in set(bad)),None)
    if good:samples.append(good)
    if "ACWX_2022Q4" in allsid and "ACWX_2022Q4" not in samples:samples.append("ACWX_2022Q4")
    diags=[]
    matches=Counter()
    for sid in samples:
        rp=Path(conn.execute("select receipt_path from shards where shard_id=?",(sid,)).fetchone()["receipt_path"])
        if not rp.is_absolute():rp=authority/rp
        receipt=load_json(rp); streams={}
        for stream in STREAMS:
            meta=stream_meta(receipt,stream);p=meta_path(meta,authority)
            if not p or not p.exists():
                cand=[x for x in authority.rglob("*.zst") if sid.lower() in str(x).lower() and stream in str(x).lower() and "tmp" not in {q.lower() for q in x.parts}]
                p=cand[0] if cand else None
            rec={"expected_hash":meta_hash(meta),"receipt_meta":meta[2] if meta else None,
                 "daily_hash_candidates":daily_candidates(conn,sid,stream),"physical_path":str(p) if p else None}
            if p and p.exists():
                rec.update(hashes_and_samples(p))
                candidates={k:v for k,v in rec.items() if isinstance(v,str)}
                candidates.update({k:v for k,v in rec["daily_hash_candidates"].items() if isinstance(v,str)})
                rec["matching_hash_candidate"]=next((k for k,v in candidates.items() if rec["expected_hash"] and v.lower()==rec["expected_hash"].lower()),None)
                matches[str(rec["matching_hash_candidate"])]+=1
            streams[stream]=rec
        diags.append({"shard_id":sid,"receipt_path":str(rp),"receipt":receipt,"streams":streams})

    cal=load_json(authority/"manifests/trading_calendar_v1571.json")["sessions"]
    dates=[x["date"] for x in cal]
    clusters=[]
    with (cert/"provider_no_data_clusters.csv").open("r",encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            r=dict(r)
            r["topology_class"]="history_prefix" if r["start_date"]==dates[0] else ("history_suffix" if r["end_date"]==dates[-1] else "interior_gap")
            clusters.append(r)
    classcounts=Counter(r["topology_class"] for r in clusters)
    statuses=defaultdict(dict)
    for r in conn.execute("select stream,symbol,quote_date,status from requests"):
        statuses[(r["symbol"],r["quote_date"])][r["stream"]]=r["status"]
    vectors=Counter()
    for _,m in statuses.items():
        if "provider_no_data" in m.values():
            vectors["|".join(f"{s}:{m.get(s,'missing')}" for s in STREAMS)]+=1

    out=repo/"artifacts/current_run/00_sources/options/thetadata_raw_cert_semantic_reconciliation_v1575b";out.mkdir(parents=True,exist_ok=True)
    srcparts={}
    for name in ("write_rows_zstd","finalize_shard","final_receipt_path","final_stream_path"):
        fn=getattr(mod,name,None)
        if fn:
            try:srcparts[name]=inspect.getsource(fn)
            except Exception as e:srcparts[name]=f"<inspect failed {e}>"
    (out/"v1571_finalization_source_semantics.txt").write_text("\n\n".join(f"===== {k} =====\n{v}" for k,v in srcparts.items()),encoding="utf-8")
    (out/"sample_receipt_hash_and_row_schema_diagnosis.json").write_text(json.dumps(diags,indent=2,sort_keys=True,default=str),encoding="utf-8")
    (out/"provider_no_data_cluster_semantic_classes.json").write_text(json.dumps({"class_counts":dict(classcounts),"status_vector_counts":dict(vectors),"clusters":clusters},indent=2,sort_keys=True),encoding="utf-8")
    summary={"artifact_type":"signalforge_thetadata_raw_cert_semantic_reconciliation","version":VERSION,"authority_mutation":"none",
        "sample_shards":samples,"hash_candidate_match_counts":dict(matches),"provider_no_data_cluster_class_counts":dict(classcounts),
        "provider_no_data_status_vector_counts":dict(vectors),"decision":"CERTIFIER_SEMANTICS_DIAGNOSED_READY_FOR_V1575C_CORRECTION",
        "next_gate":"CORRECT_V1575_CERTIFIER_SEMANTICS_WITHOUT_REACQUISITION"}
    sp=out/"signalforge_thetadata_raw_cert_semantic_reconciliation_v1575b_summary.json";sp.write_text(json.dumps(summary,indent=2,sort_keys=True),encoding="utf-8")
    print("\n--- v1.5.75b compact ---")
    print("sample shards:                    "+", ".join(samples))
    print("hash candidate matches:")
    for k,v in sorted(matches.items()):print(f"  {k}: {v}")
    print("provider-no-data cluster classes:")
    for k,v in sorted(classcounts.items()):print(f"  {k}: {v}")
    print("provider-no-data unit status vectors:")
    for k,v in sorted(vectors.items(),key=lambda x:(-x[1],x[0])):print(f"  {k}: {v}")
    print("decision:                         CERTIFIER_SEMANTICS_DIAGNOSED_READY_FOR_V1575C_CORRECTION")
    print(f"summary:                          {sp}")
    print(f"diagnosis:                        {out/'sample_receipt_hash_and_row_schema_diagnosis.json'}")
    print(f"source semantics:                 {out/'v1571_finalization_source_semantics.txt'}")
    print("next gate:                        CORRECT_V1575_CERTIFIER_SEMANTICS_WITHOUT_REACQUISITION")
    conn.close()

if __name__=="__main__": main()
