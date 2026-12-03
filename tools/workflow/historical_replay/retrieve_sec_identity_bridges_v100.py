import json,hashlib,urllib.request,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
MAN=ROOT/'artifacts/current_run/242_acquire_minimal_public_root_identity_bridges_for_68_roots_v100/public_root_identity_bridge_acquisition_manifest_v100.jsonl'
OUT=ROOT/'artifacts/current_run/243_repair_and_execute_sec_identity_bridge_retrieval_runner_v100'; OUT.mkdir(parents=True,exist_ok=True)
UA={'User-Agent':'SignalForge research contact@example.com'}
def get(u):
 req=urllib.request.Request(u,headers=UA); return urllib.request.urlopen(req,timeout=30).read()
def sha(b): return hashlib.sha256(b).hexdigest()
def issuer_fallback(root):
    urls={'AAXJ':'https://www.ishares.com/us/products/239601/ishares-msci-all-country-asia-ex-japan-etf'}
    u=urls.get(root)
    if not u: return {'root':root,'attempted':False,'reason':'NO_ISSUER_BINDING'}
    try:
        b=get(u); t=b.decode('utf-8','ignore').lower()
        identity=('aaxj' in t and 'iShares MSCI All Country Asia ex Japan ETF'.lower() in t)
        inception=('fund inception' in t and 'aug 13, 2008' in t)
        p=OUT/'issuer_evidence'; p.mkdir(exist_ok=True); fp=p/(root.lower()+'_ishares_identity.html'); fp.write_bytes(b)
        return {'root':root,'attempted':True,'source_url':u,'path':str(fp.relative_to(ROOT)),'sha256':sha(b),'bytes':len(b),'identity_proven':identity,'historical_continuity_proven':inception,'status':'ACCEPTED_ISSUER_IDENTITY' if identity and inception else 'INSUFFICIENT_ISSUER_EVIDENCE'}
    except Exception as e:
        return {'root':root,'attempted':True,'source_url':u,'status':'ISSUER_FETCH_FAILED','error':type(e).__name__}
def exchange_fallback(root):
    u='https://www.nasdaq.com/market-activity/etf/'+root.lower()
    try:
        b=get(u); t=b.decode('utf-8','ignore').lower()
        return {'root':root,'attempted':True,'source_url':u,'bytes':len(b),'identity_present':root.lower() in t,'historical_continuity_proven':False,'status':'EXCHANGE_IDENTITY_CURRENT_ONLY'}
    except Exception as e:
        return {'root':root,'attempted':True,'source_url':u,'status':'EXCHANGE_FETCH_FAILED','error':type(e).__name__}
def discover(root):
 try: data=json.loads(get('https://efts.sec.gov/LATEST/search-index?q='+root+'&dateRange=all&from=0&size=10'))
 except Exception: return []
 out=[]
 for h in data.get('hits',{}).get('hits',[]):
  s=h.get('_source',{}); ciks=s.get('ciks') or []; acc=s.get('accession_no'); doc=s.get('file_name')
  if ciks and acc and doc: out.append({'registrant':(s.get('display_names') or [None])[0],'cik':str(ciks[0]).zfill(10),'accession':acc,'form':s.get('form'),'filing_date':s.get('file_date'),'document':doc,'reference':h.get('_id')})
 return out
def main():
 import argparse
 ap=argparse.ArgumentParser(); ap.add_argument('--limit',type=int,default=0); lim=ap.parse_args().limit
 rows=[json.loads(x) for x in MAN.read_text().splitlines() if x.strip()]; rows=rows[:lim] if lim else rows; cand=[]; resolved=[]; physical=[]; seen=set()
 for r in rows:
  cs=discover(r['root']); fb=issuer_fallback(r['root']) if not cs else None
  ex=exchange_fallback(r['root']) if (not cs and not fb.get('historical_continuity_proven',False)) else None
  cand.append({'root':r['root'],'earliest_chain_date':r['earliest_chain_date'],'candidates':cs,'issuer_fallback':fb,'exchange_fallback':ex})
  for c in cs[:3]:
   key=(c['cik'],c['accession'],c['document']); resolved.append({'root':r['root'],**c})
   if key in seen: continue
   seen.add(key); acc=c['accession'].replace('-',''); url=f"https://www.sec.gov/Archives/edgar/data/{int(c['cik'])}/{acc}/{c['document']}"
   try:
    b=get(url); p=OUT/'sec_filings'; p.mkdir(exist_ok=True); fp=p/(c['cik']+'_'+acc+'_'+c['document']); fp.write_bytes(b); physical.append({'cik':c['cik'],'accession':c['accession'],'document':c['document'],'form':c['form'],'filing_date':c['filing_date'],'source_url':url,'path':str(fp.relative_to(ROOT)),'sha256':sha(b),'bytes':len(b),'roots':[r['root']]})
   except Exception as e: physical.append({'cik':c['cik'],'accession':c['accession'],'document':c['document'],'source_url':url,'error':type(e).__name__})
 (OUT/'sec_root_identity_candidate_hits_v100.jsonl').write_text('\n'.join(json.dumps(x,sort_keys=True) for x in cand)+'\n')
 (OUT/'sec_root_identity_resolved_filings_v100.jsonl').write_text('\n'.join(json.dumps(x,sort_keys=True) for x in resolved)+'\n')
 (OUT/'sec_physical_filing_evidence_index_v100.jsonl').write_text('\n'.join(json.dumps(x,sort_keys=True) for x in physical)+'\n')
 (OUT/'sec_shared_filing_root_map_v100.json').write_text(json.dumps({'unique_documents':len(seen),'documents':physical},indent=2,sort_keys=True)+'\n')
 print(json.dumps({'roots':len(rows),'roots_with_candidates':sum(bool(x['candidates']) for x in cand),'candidate_hits':sum(len(x['candidates']) for x in cand),'resolved':len(resolved),'physical_attempts':len(physical),'physical_success':sum('path' in x for x in physical),'issuer_fallback_attempted':sum(bool(x.get('issuer_fallback',{})) for x in cand),'issuer_fallback_accepted':sum(x.get('issuer_fallback',{}).get('status')=='ACCEPTED_ISSUER_IDENTITY' for x in cand),'exchange_fallback_attempted':sum(bool(x.get('exchange_fallback',{})) for x in cand)}))
if __name__=='__main__': main()
