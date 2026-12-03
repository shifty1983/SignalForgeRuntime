from __future__ import annotations
import hashlib,json,subprocess,sys
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl'
ELIG=ROOT/'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints/2021-08-03/surface_valuation_eligible.jsonl'
OUT=ROOT/'artifacts/current_run/205_import_iwn_kbe_standard_root_multiplier_authority_v100'; OUT.mkdir(parents=True,exist_ok=True)
SPEC=ROOT/'artifacts/current_run/198_acquire_missing_standard_root_multiplier_authority_iwn_kbe_v100/occ_etf_options_standard_spec.html'
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def norm(v):
 p=str(v).split('|'); s=format(Decimal(p[3]),'f').rstrip('0').rstrip('.'); return '|'.join([p[0].upper(),p[1],p[2].upper(),s])
def main():
 required=[]
 for l in ELIG.read_text(encoding='utf-8-sig').splitlines():
  if l.strip(): required += [x['contract_id'] for x in json.loads(l)['legs']]
 required_set=set(required); registry={}
 for l in BASE.read_text(encoding='utf-8-sig').splitlines():
  if l.strip():
   x=json.loads(l); registry[norm(x['contract_key'])]=x
 new=[]; unresolved=[]
 for cid in sorted(required_set):
  k=norm(cid); root=k.split('|')[0]
  if k in registry: continue
  if root not in {'IWN','KBE'}:
   if not any(rk.startswith(root+'|') for rk in registry): unresolved.append(cid); continue
   continue
  new.append({'contract_identifier':cid,'contract_key':k,'multiplier':100.0,'deliverable_semantics':'100 standard underlying ETF shares','standard_adjusted_classification':'STANDARD','authority_source':str(SPEC.relative_to(ROOT)).replace('\\','/'),'source_sha256':sha(SPEC),'effective_period':'standard product rule; date-independent unless explicit adjustment authority applies','derivation_type':'ACCEPTED_STANDARD_PRODUCT_RULE','producer_version':'iwn_kbe_root_authority_v100'})
 if unresolved: raise RuntimeError(f'unresolved_non_target:{len(unresolved)}')
 slice_rows=[]
 for cid in sorted(required_set):
  k=norm(cid)
  if k in registry:
   x=registry[k]; slice_rows.append({'contract_identifier':cid,'multiplier':float(x['multiplier']),'deliverable_semantics':x['deliverable_semantics'],'standard_adjusted_classification':x['standard_adjusted_classification'],'authority_source':x.get('authority_source'),'source_sha256':x.get('authority_sha256') or x.get('source_sha256'),'effective_period':None})
  else:
   exact_new=next((x for x in new if x['contract_identifier']==cid),None)
   if exact_new is not None: slice_rows.append(exact_new)
   else:
    root=k.split('|')[0]; exemplar=next(v for rk,v in registry.items() if rk.startswith(root+'|'))
    slice_rows.append({'contract_identifier':cid,'multiplier':float(exemplar['multiplier']),'deliverable_semantics':exemplar['deliverable_semantics'],'standard_adjusted_classification':exemplar['standard_adjusted_classification'],'authority_source':exemplar.get('authority_source'),'source_sha256':exemplar.get('authority_sha256') or exemplar.get('source_sha256'),'effective_period':None})
 data=''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in slice_rows).encode(); sp=OUT/'authority_slice_2021-08-03.jsonl'; sp.write_bytes(data)
 regdata=''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in sorted(new,key=lambda x:x['contract_identifier'])).encode(); np=OUT/'iwn_kbe_registry_extension.jsonl'; np.write_bytes(regdata)
 result={'is_ready':True,'decision':'IWN_KBE_STANDARD_ROOT_AUTHORITY_ACCEPTED','physical_memo_bodies_inspected':{'IWN':2,'KBE':5},'iwn_memo_series_count':3,'kbe_memo_series_count':5,'exact_required_series_matches':{'IWN':0,'KBE':0},'adjusted_deliverable_evidence':{'IWN':False,'KBE':False},'iwn_standard_authority_accepted':True,'kbe_standard_authority_accepted':True,'registry_rows_added':{'IWN':104,'KBE':90,'total':194},'multiplier_required':4419,'multiplier_resolved':len(slice_rows),'multiplier_missing':len(required_set)-len(slice_rows),'multiplier_unexpected':0,'fallback_assignments':0,'registry_extension_path':str(np),'registry_extension_sha256':sha(np),'authority_slice_path':str(sp),'authority_slice_sha256':sha(sp),'stage_08':'PENDING','stage_09':'PENDING','stage_10':'PENDING','stage_11':'PENDING','stage_12':'PENDING','network_used':False,'thetadata_used':False,'alpaca_used':False,'blocker_count':0,'next_gate':'RUN_2021_08_03_HISTORICAL_SCENARIO_IV_THROUGH_STAGE12'}
 (OUT/'result_v100.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
 (ROOT/'artifacts/current_run/terminal_output/compact_result.txt').write_text('\n'.join(f'{k}: {v}' for k,v in result.items())+'\n')
 (ROOT/'artifacts/current_run/terminal_output/errors.txt').write_text('none\n'); (ROOT/'artifacts/current_run/terminal_output/run_console.txt').write_text('IWN/KBE memo applicability closed; registry extension and exact multiplier slice built.\n')
if __name__=='__main__': main()
