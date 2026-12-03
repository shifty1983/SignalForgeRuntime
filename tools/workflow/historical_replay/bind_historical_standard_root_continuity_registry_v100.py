import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'artifacts/current_run/221_benchmark_full_range_stage18_v100/merged_multiplier_registry.jsonl'
EXT=ROOT/'artifacts/current_run/245_reconcile_historical_standard_root_continuity_authority_contract_v100/root_continuity_authorities_v100.jsonl'
OUT=ROOT/'artifacts/current_run/253_reconcile_true_historical_root_identity_conflicts_usl_vgk_v100/merged_registry_with_usl_vgk_v100.jsonl'
rows={}
for p in (BASE,EXT):
 for line in p.read_text().splitlines():
  if line.strip():
   r=json.loads(line)
   if r.get('root') in {'USL','VGK'} and not r.get('deliverable_semantics'):
    r.update({'deliverable_semantics':'100 underlying ETF shares per standard contract',
              'standard_adjusted_classification':'STANDARD',
              'authority_source':'HISTORICAL_CHAIN_ROOT_CONTINUITY_WITH_TERMINAL_OCC_EU',
              'source_sha256':r.get('source_chain_sha256',''),
              'effective_period':r.get('effective_from'),
              'contract_identifier':r.get('root')})
   rows[r.get('contract_identifier',r.get('contract_key',r.get('root')))] = r
OUT.parent.mkdir(parents=True,exist_ok=True); OUT.write_text(''.join(json.dumps(rows[k],sort_keys=True)+'\n' for k in sorted(rows)))
print(len(rows),OUT)
