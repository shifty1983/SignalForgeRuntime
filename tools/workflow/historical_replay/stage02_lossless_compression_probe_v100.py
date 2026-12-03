from __future__ import annotations
import hashlib,json,time,shutil
from pathlib import Path
import zstandard as zstd
ROOT=Path(__file__).resolve().parents[3]
CP=ROOT/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'
OUT=ROOT/'artifacts/current_run/259_stage02_lossless_compression_probe_v100'
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
 return h.hexdigest()
def main():
 fs=sorted((p/'historical_option_chain.jsonl' for p in CP.iterdir() if p.is_dir() and (p/'historical_option_chain.jsonl').exists()),key=lambda p:p.stat().st_size)
 picks=[fs[0],fs[len(fs)//2],fs[-1]]; out=[]; OUT.mkdir(parents=True,exist_ok=True)
 for src in picks:
  c=OUT/(src.parent.name+'.jsonl.zst'); dec=OUT/(src.parent.name+'.reconstructed.jsonl'); t=time.perf_counter()
  with src.open('rb') as i,c.open('wb') as o: zstd.ZstdCompressor(level=3).copy_stream(i,o)
  cs=time.perf_counter()-t; t=time.perf_counter()
  with c.open('rb') as i,dec.open('wb') as o: zstd.ZstdDecompressor().copy_stream(i,o)
  ds=time.perf_counter()-t; a=sha(src); b=sha(dec)
  out.append({'date':src.parent.name,'original_bytes':src.stat().st_size,'compressed_bytes':c.stat().st_size,'ratio':src.stat().st_size/c.stat().st_size,'compression_seconds':round(cs,3),'decompression_seconds':round(ds,3),'original_sha256':a,'reconstructed_sha256':b,'byte_exact':a==b,'peak_temp_bytes':src.stat().st_size+c.stat().st_size+dec.stat().st_size})
 orig=sum(p.stat().st_size for p in fs); proj=sum(x['compressed_bytes'] for x in out)/sum(x['original_bytes'] for x in out)*orig; free=shutil.disk_usage(ROOT).free/1024**3
 r={'is_ready':all(x['byte_exact'] for x in out),'probe':out,'partition_count':len(fs),'original_bytes':orig,'projected_compressed_bytes':int(proj),'projected_compressed_gib':round(proj/1024**3,2),'projected_reclaimed_gib':round((orig-proj)/1024**3,2),'free_before_gib':round(free,2),'projected_free_after_conversion_gib':round(free+(orig-proj)/1024**3,2),'zstandard_supported':True}
 (OUT/'probe_result_v100.json').write_text(json.dumps(r,indent=2)+'\n'); print(json.dumps(r))
if __name__=='__main__': main()
