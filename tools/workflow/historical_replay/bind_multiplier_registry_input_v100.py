from __future__ import annotations
import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / 'artifacts/current_run/38_strict_historical_multiplier_authority_import_v1445mftfiddaeccbambss/strict_historical_multiplier_authority_v1445mftfiddaeccbambss.jsonl'
OUT = ROOT / 'artifacts/current_run/134_reconcile_generic_historical_adapter_july_parity_v100/explicit_multiplier_registry_binding_v100.jsonl'

def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    registry_sha = hashlib.sha256(SRC.read_bytes()).hexdigest()
    rows=[]
    for line in SRC.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip(): continue
        x=json.loads(line); key=str(x['contract_key'])
        rows.append({
            'contract_identifier': key,
            'multiplier': x['multiplier'],
            'deliverable_semantics': str(x.get('underlying_product_scope') or x.get('authority_route') or 'PHYSICAL_OPTION'),
            'standard_adjusted_classification': 'STANDARD_OR_ADJUSTED_AUTHORITY_BOUND',
            'authority_source': str(x.get('authority_file') or x.get('authority_route') or 'ACCEPTED_STRICT_HISTORICAL_REGISTRY'),
            'source_sha256': str(x.get('authority_sha256') or registry_sha),
        })
    OUT.write_text(''.join(json.dumps(x,sort_keys=True,separators=(',',':'))+'\n' for x in rows),encoding='utf-8')
    h=hashlib.sha256(OUT.read_bytes()).hexdigest()
    print(json.dumps({'rows':len(rows),'source_sha256':hashlib.sha256(SRC.read_bytes()).hexdigest(),'bound_sha256':h}))
if __name__=='__main__': main()
