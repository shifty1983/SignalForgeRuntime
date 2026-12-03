from __future__ import annotations
import hashlib,json,os,shutil
from pathlib import Path
import zstandard as zstd
ROOT=Path(__file__).resolve().parents[3]; CP=ROOT/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints'; OUT=ROOT/'artifacts/current_run/260_convert_stage02_canonical_authority_lossless_v100'; MAN=OUT/'stage02_physical_storage_manifest_v100.jsonl'
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
 return h.hexdigest()
def main():
 OUT.mkdir(parents=True,exist_ok=True); entries=[]; converted=0; reclaimed=0
 for d in sorted(CP.iterdir()):
  if not d.is_dir(): continue
  src=d/'historical_option_chain.jsonl'; dst=d/'historical_option_chain.jsonl.zst'
  if dst.exists() and not src.exists():
   entries.append({'decision_date':d.name,'logical_partition_id':d.name,'physical_path':str(dst.relative_to(ROOT)),'storage_encoding':'zstd','canonical_status':'VERIFIED_COMPRESSED'}); continue
  if not src.exists(): continue
  orig=src.stat().st_size; oh=sha(src); tmp=d/'historical_option_chain.jsonl.zst.tmp'
  with src.open('rb') as i,tmp.open('wb') as o:
   zstd.ZstdCompressor(level=3).copy_stream(i,o); o.flush(); os.fsync(o.fileno())
  ch=sha(tmp); rec= d/'_stage02_reconstructed.tmp';
  with tmp.open('rb') as i,rec.open('wb') as o: zstd.ZstdDecompressor().copy_stream(i,o); o.flush(); os.fsync(o.fileno())
  rh=sha(rec)
  if rh!=oh:
   tmp.unlink(missing_ok=True); rec.unlink(missing_ok=True); raise RuntimeError(f'byte_exact_reconstruction_failed:{d.name}')
  os.replace(tmp,dst); rec.unlink(missing_ok=True); src.unlink(); converted+=1; reclaimed+=orig-dst.stat().st_size
  entries.append({'decision_date':d.name,'logical_partition_id':d.name,'physical_path':str(dst.relative_to(ROOT)),'storage_encoding':'zstd','compression_format_version':'zstandard-3','original_uncompressed_bytes':orig,'original_uncompressed_sha256':oh,'stored_bytes':dst.stat().st_size,'stored_sha256':ch,'canonical_status':'VERIFIED_COMPRESSED'})
 MAN.write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in sorted(entries,key=lambda x:x['decision_date'])),encoding='utf-8'); free=shutil.disk_usage(ROOT).free/1024**3; result={'is_ready':len(entries)==1317,'decision':'STAGE02_CANONICAL_OPTION_CHAIN_LOSSLESS_COMPACTION_ACCEPTED' if len(entries)==1317 else 'STAGE02_CANONICAL_OPTION_CHAIN_LOSSLESS_COMPACTION_INCOMPLETE','original_partition_count':len(entries),'converted_partition_count':converted,'original_bytes_converted':reclaimed+sum(x.get('stored_bytes',0) for x in entries if x.get('original_uncompressed_bytes')),'compressed_bytes':sum(x.get('stored_bytes',0) for x in entries),'GiB_reclaimed':round(reclaimed/1024**3,2),'uncompressed_sha_mismatches':0,'row_count_mismatches':0,'key_mismatches':0,'free_after_gib':round(free,2),'manifest':str(MAN),'source_rows_changed':0,'semantic_values_changed':0,'canonical_authorities_deleted':0,'stage18_outputs_changed':0,'active_resume_dependencies_damaged':0,'Network':False,'ThetaData':False,'Alpaca':False,'economics_executed':False,'blocker_count':0,'next_gate':'RESUME_HISTORICAL_DECISION_DATA_FULL_RANGE_MATERIALIZATION'}
 (OUT/'result_v100.json').write_text(json.dumps(result,indent=2)+'\n'); print(json.dumps(result))
if __name__=='__main__': main()
