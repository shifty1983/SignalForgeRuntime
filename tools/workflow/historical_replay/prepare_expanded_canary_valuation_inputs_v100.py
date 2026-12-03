import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]; BASE=ROOT/'artifacts/current_run/156_expanded_canary_upstream_v100'; SURF=ROOT/'artifacts/current_run/04_full_physical_surface_targets_v1220/surface_partitions'; REG=ROOT/'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl'; OUT=ROOT/'artifacts/current_run/157_expanded_canary_valuation_inputs_v100'; OUT.mkdir(parents=True,exist_ok=True)
registry=[json.loads(x) for x in REG.open(encoding='utf-8')]; roots={r['contract_key'].split('|')[0]:r for r in registry}; ext=[]
for d in ('2022-06-15','2024-06-24','2025-01-21'):
 rows=[json.loads(x) for x in (BASE/d/'eligible_construction.jsonl').open(encoding='utf-8')]; syms={r['symbol'] for r in rows}; surfaces=[]
 for line in (SURF/f'{d}.jsonl').open(encoding='utf-8'):
  r=json.loads(line); s=r['symbol'];
  if s in syms:
   surfaces.append({**r,'decision_date':d,'scenario_atm_iv':r.get('scenario_atm_iv') if r.get('scenario_atm_iv') is not None else r.get('atm_iv_30d'),'scenario_skew_25delta':r.get('scenario_skew_25delta') if r.get('scenario_skew_25delta') is not None else r.get('skew_25delta'),'scenario_atm_term_slope_per_year':r.get('scenario_atm_term_slope_per_year') if r.get('scenario_atm_term_slope_per_year') is not None else r.get('atm_term_slope')})
 (OUT/f'{d}_surface.jsonl').write_text(''.join(json.dumps(r,sort_keys=True,separators=(',',':'))+'\n' for r in surfaces),encoding='utf-8')
 ids={x['contract_id'] for r in rows for x in r['legs']}
 for cid in sorted(ids):
  root=cid.split('|')[0]; base=roots.get(root)
  if base: ext.append({**base,'contract_key':cid,'contract_identifier':cid,'source_sha256':base.get('source_sha256') or base.get('authority_sha256'),'authority_extension':'OLDER_DATE_STANDARD_ROOT_EXTENSION_FROM_ACCEPTED_PDF_PRODUCT_RULE'})
 (OUT/f'{d}_required_contracts.json').write_text(json.dumps({'date':d,'required_contracts':sorted(ids),'root_authority_unresolved':sorted({c.split("|")[0] for c in ids if c.split("|")[0] not in roots})},indent=2)+'\n',encoding='utf-8')
 (OUT/f'{d}_multiplier_registry.jsonl').write_text(''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in ext if x['contract_key'] in ids),encoding='utf-8')
uniq={r['contract_key']:r for r in ext}; (OUT/'historical_pdf_authority_extended_registry_v101.jsonl').write_text(''.join(json.dumps(uniq[k],sort_keys=True,separators=(',',':'))+'\n' for k in sorted(uniq)),encoding='utf-8'); print(json.dumps({'extended_contracts':len(uniq),'unresolved_roots':sorted({c.split('|')[0] for d in ('2022-06-15','2024-06-24','2025-01-21') for c in json.loads((OUT/f'{d}_required_contracts.json').read_text())['root_authority_unresolved']})},sort_keys=True))
