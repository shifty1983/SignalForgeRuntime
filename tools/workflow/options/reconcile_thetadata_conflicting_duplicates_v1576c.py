from __future__ import annotations
import argparse, collections, csv, datetime as dt, io, json, math
from pathlib import Path
import zstandard as zstd

STREAMS=("at_time_quote","greeks_eod","open_interest")
VERSION="1.5.76c"

def iter_rows(path):
    d=zstd.ZstdDecompressor()
    with path.open("rb") as f, d.stream_reader(f) as r:
        b=io.BufferedReader(r,1024*1024)
        while True:
            line=b.readline()
            if not line: break
            if line.strip(): yield json.loads(line)

def strike(v):
    try:
        f=float(v)
        if not math.isfinite(f): return str(v)
        return format(f,".8f").rstrip("0").rstrip(".")
    except: return str(v)

def key(row):
    return (str(row.get("symbol") or "").upper(),
            str(row.get("observation_date") or ""),
            str(row.get("expiration") or ""),
            strike(row.get("strike")),
            str(row.get("right") or "").upper())

def ts(v):
    if v in (None,""): return None
    try: return dt.datetime.fromisoformat(str(v).replace("Z","+00:00"))
    except: return None

def diffs(a,b):
    return sorted(k for k in set(a)|set(b) if a.get(k)!=b.get(k))

def compact(row):
    return {k:v for k,v in row.items() if isinstance(v,(str,int,float,bool)) or v is None}

def write_counter(path,counter,headers):
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f); w.writerow(headers+["count"])
        for k,c in counter.most_common():
            if not isinstance(k,tuple): k=(k,)
            w.writerow(list(k)+[c])

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--repository-root",required=True)
    ap.add_argument("--normalized-authority-root",required=True)
    ap.add_argument("--sample-per-stream",type=int,default=20)
    a=ap.parse_args()
    repo=Path(a.repository_root).resolve()
    auth=Path(a.normalized_authority_root).resolve()

    summ=auth/"manifests/full_normalization_summary_v1576b.json"
    s=json.loads(summ.read_text(encoding="utf-8-sig"))
    exp_keys=int(s.get("conflicting_key_count",0) or 0)
    exp_rows=int(s.get("conflicting_rows_excluded",0) or 0)

    groups=collections.defaultdict(list)
    stream_rows=collections.Counter()
    for stream in STREAMS:
        base=auth/"conflicts"/stream
        if not base.exists(): continue
        for p in base.rglob("*.ndjson.zst"):
            for row in iter_rows(p):
                groups[(stream,)+key(row)].append(row)
                stream_rows[stream]+=1

    size_counts=collections.Counter(len(v) for v in groups.values())
    stream_groups=collections.Counter(k[0] for k in groups)
    field_counts={s:collections.Counter() for s in STREAMS}
    sig_counts={s:collections.Counter() for s in STREAMS}
    ts_rel={s:collections.Counter() for s in STREAMS}
    by_symbol=collections.Counter(); by_date=collections.Counter(); by_year=collections.Counter()
    samples={s:[] for s in STREAMS}
    unique_latest=same_ts=diff_ts=unresolved=0

    for k,rows in sorted(groups.items()):
        stream,symbol,obs,exp,strk,right=k
        by_symbol[(stream,symbol)]+=1; by_date[(stream,obs)]+=1; by_year[(stream,obs[:4])]+=1
        if len(rows)!=2: continue
        a1,a2=rows
        ds=diffs(a1,a2)
        for f in ds: field_counts[stream][f]+=1
        sig_counts[stream]["|".join(ds)]+=1
        t1,t2=ts(a1.get("timestamp")),ts(a2.get("timestamp"))
        if t1 is None or t2 is None:
            ts_rel[stream]["unparseable"]+=1; unresolved+=1
        elif t1==t2:
            ts_rel[stream]["same_timestamp"]+=1; same_ts+=1; unresolved+=1
        else:
            ts_rel[stream]["different_timestamp"]+=1; diff_ts+=1; unique_latest+=1
        if len(samples[stream])<a.sample_per_stream:
            samples[stream].append({
                "key":{"symbol":symbol,"observation_date":obs,"expiration":exp,"strike":strk,"right":right},
                "differing_fields":ds,
                "timestamp_1":a1.get("timestamp"),
                "timestamp_2":a2.get("timestamp"),
                "row_1":compact(a1),"row_2":compact(a2)
            })

    obs_keys=len(groups); obs_rows=sum(len(v) for v in groups.values())
    blockers=[]
    if obs_keys!=exp_keys: blockers.append(f"conflict_key_count:{obs_keys}!={exp_keys}")
    if obs_rows!=exp_rows: blockers.append(f"conflict_row_count:{obs_rows}!={exp_rows}")
    non_pairs=sum(c for n,c in size_counts.items() if n!=2)
    if non_pairs: blockers.append(f"non_pair_conflict_groups:{non_pairs}")

    out=repo/"artifacts/current_run/00_sources/options/thetadata_conflicting_duplicate_reconciliation_v1576c"
    out.mkdir(parents=True,exist_ok=True)
    (out/"conflicting_duplicate_samples_v1576c.json").write_text(json.dumps(samples,indent=2,sort_keys=True),encoding="utf-8")
    (out/"conflicting_duplicate_field_differences_v1576c.json").write_text(json.dumps({
        "field_difference_counts":{s:dict(field_counts[s]) for s in STREAMS},
        "difference_signature_counts":{s:dict(sig_counts[s]) for s in STREAMS},
        "timestamp_relation_counts":{s:dict(ts_rel[s]) for s in STREAMS}
    },indent=2,sort_keys=True),encoding="utf-8")
    write_counter(out/"conflicts_by_stream_symbol.csv",by_symbol,["stream","symbol"])
    write_counter(out/"conflicts_by_stream_date.csv",by_date,["stream","observation_date"])
    write_counter(out/"conflicts_by_stream_year.csv",by_year,["stream","year"])

    decision="CONFLICT_POPULATION_RECONCILED_READY_FOR_RESOLUTION_POLICY" if not blockers else "CONFLICT_POPULATION_RECONCILIATION_BLOCKED"
    summary={
        "artifact_type":"signalforge_thetadata_conflicting_duplicate_reconciliation",
        "version":VERSION,
        "expected_conflict_keys":exp_keys,"observed_conflict_keys":obs_keys,
        "expected_conflict_rows":exp_rows,"observed_conflict_rows":obs_rows,
        "group_size_counts":dict(size_counts),
        "stream_group_counts":dict(stream_groups),
        "stream_row_counts":dict(stream_rows),
        "same_timestamp_conflict_groups":same_ts,
        "different_timestamp_conflict_groups":diff_ts,
        "unique_latest_timestamp_groups":unique_latest,
        "unresolvable_by_latest_timestamp":unresolved,
        "blocker_count":len(blockers),"blockers":blockers,
        "decision":decision,
        "next_gate":"DEFINE_STREAM_SPECIFIC_CONFLICT_RESOLUTION_POLICY_FROM_EVIDENCE" if not blockers else "REPAIR_ONLY_CONFLICT_RECONCILIATION_BLOCKERS"
    }
    sp=out/"signalforge_thetadata_conflicting_duplicate_reconciliation_v1576c_summary.json"
    sp.write_text(json.dumps(summary,indent=2,sort_keys=True),encoding="utf-8")

    print("\n--- v1.5.76c compact ---")
    print(f"conflict keys observed:              {obs_keys:,}")
    print(f"conflict rows observed:              {obs_rows:,}")
    print(f"group size counts:                   {dict(size_counts)}")
    print("conflict groups by stream:")
    for st in STREAMS: print(f"  {st:<18} {stream_groups[st]:,}")
    print("timestamp relation by stream:")
    for st in STREAMS: print(f"  {st:<18} {dict(ts_rel[st])}")
    print(f"same-timestamp conflict groups:      {same_ts:,}")
    print(f"different-timestamp conflict groups: {diff_ts:,}")
    print(f"unique latest timestamp groups:      {unique_latest:,}")
    print(f"unresolvable by latest timestamp:    {unresolved:,}")
    print(f"blocker count:                       {len(blockers):,}")
    print(f"decision:                            {decision}")
    print(f"summary:                             {sp}")
    print(f"samples:                             {out/'conflicting_duplicate_samples_v1576c.json'}")
    print(f"field differences:                   {out/'conflicting_duplicate_field_differences_v1576c.json'}")
    if blockers: raise SystemExit(2)

if __name__=="__main__": main()
