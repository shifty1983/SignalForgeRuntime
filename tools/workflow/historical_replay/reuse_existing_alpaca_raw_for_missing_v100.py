import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
missing=ROOT/'artifacts/current_run/136_reconcile_historical_pre_pareto_multiplier_authority_contract_v100/missing_pre_pareto_contracts_v100.jsonl'
raw=ROOT/'artifacts/current_run/119_current_date_alpaca_multiplier_materialization_v100/raw_responses'
keys={json.loads(x)['canonical_physical_contract_key'] for x in missing.read_text().splitlines() if x.strip()}
found={}
for p in raw.glob('*.json'):
    try: payload=json.loads(p.read_text())
    except Exception: continue
    for c in payload.get('option_contracts',[]):
        try:
            k=f"{str(c.get('underlying_symbol') or '').upper()}|{str(c.get('expiration_date'))[:10]}|{str(c.get('type') or '').upper()}|{float(c.get('strike_price')):.8f}".rstrip('0').rstrip('.')
            if k in keys: found[k]=c
        except Exception: pass
print(json.dumps({'missing':len(keys),'repository_raw_matches':len(found),'remaining':len(keys-set(found))}))
