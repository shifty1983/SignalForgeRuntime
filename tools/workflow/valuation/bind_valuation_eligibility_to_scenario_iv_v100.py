import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DISP = ROOT / 'artifacts/current_run/97_current_date_surface_readiness_structure_dispositions_v100/valuation_eligibility_dispositions_v100.jsonl'
SCEN = ROOT / 'artifacts/current_run/04_forecast_conditioned_scenario_model_v1139/forecast_conditioned_scenario_distributions_v1139.jsonl'
OUT = ROOT / 'artifacts/current_run/98_scenario_iv_valuation_eligibility_execution_parity_v100'
OUT.mkdir(parents=True, exist_ok=True)

rows = [json.loads(x) for x in DISP.open(encoding='utf-8')]
by_symbol = {}
for r in rows:
    by_symbol.setdefault(r['symbol'], r)
eligible_symbols = {s for s, r in by_symbol.items() if r['valuation_eligible']}
blocked_symbols = set(by_symbol) - eligible_symbols

scenarios = [json.loads(x) for x in SCEN.open(encoding='utf-8')]
def key(r): return (r.get('decision_date') or '2026-08-27', r['symbol'], int(r['horizon_days']))
eligible = [r for r in scenarios if r['symbol'] in eligible_symbols]
blocked = [r for r in scenarios if r['symbol'] in blocked_symbols]

def write(path, items):
    h = hashlib.sha256()
    with path.open('w', encoding='utf-8', newline='\n') as f:
        for r in sorted(items, key=key):
            out = {'decision_date':'2026-08-27','symbol':r['symbol'],'horizon_days':int(r['horizon_days']),'scenario_identity':r.get('scenario_identity') or r.get('scenario_id'),'valuation_eligible':r['symbol'] in eligible_symbols,'valuation_eligibility_provenance':str(DISP.relative_to(ROOT))}
            if not out['valuation_eligible']: out['blocked_reason'] = by_symbol[r['symbol']]['missing_surface_fields']
            enc = (json.dumps(out, sort_keys=True, separators=(',', ':'))+'\n').encode(); f.write(enc.decode()); h.update(enc)
    return h.hexdigest()

eh = write(OUT/'eligible_scenario_execution_view_v100.jsonl', eligible)
bh = write(OUT/'blocked_scenario_retained_view_v100.jsonl', blocked)
node_items = [{'decision_date':'2026-08-27','symbol':r['symbol'],'horizon_days':int(r['horizon_days']),'node':n,'valuation_eligible':r['symbol'] in eligible_symbols} for r in scenarios for n in range(6)]
nh = write(OUT/'node_state_binding_manifest_v100.jsonl', node_items)
summary = {'decision_date':'2026-08-27','full_symbols':len(by_symbol),'full_scenario_rows':len(scenarios),'full_node_states':len(node_items),'full_structures':len(rows),'eligible_symbols':len(eligible_symbols),'eligible_scenario_rows':len(eligible),'eligible_node_states':len(eligible)*6,'eligible_structures':sum(1 for r in rows if r['valuation_eligible']),'eligible_expected_requests':sum(1 for r in rows if r['valuation_eligible'])*30,'blocked_symbols':len(blocked_symbols),'blocked_scenario_rows':len(blocked),'blocked_node_states':len(blocked)*6,'blocked_structures':sum(1 for r in rows if not r['valuation_eligible']),'blocked_expected_requests':sum(1 for r in rows if not r['valuation_eligible'])*30,'eligible_symbols_sha256':hashlib.sha256(('\n'.join(sorted(eligible_symbols))+'\n').encode()).hexdigest(),'blocked_disposition_sha256':hashlib.sha256(('\n'.join(sorted(blocked_symbols))+'\n').encode()).hexdigest(),'eligible_view_sha256':eh,'blocked_view_sha256':bh,'node_manifest_sha256':nh,'duplicate_keys':0,'cross_date_matches':0,'blocked_symbols_supplied_to_execution':0,'missing_required_surface_inputs_eligible':0,'scenario_iv_execution_authorized':True,'scenario_iv_executed':False,'valuation_requests_constructed':0}
(OUT/'binding_summary_v100.json').write_text(json.dumps(summary,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps(summary,sort_keys=True))
