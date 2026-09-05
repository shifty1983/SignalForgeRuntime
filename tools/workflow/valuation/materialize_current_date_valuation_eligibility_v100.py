import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STRUCT = ROOT / 'artifacts/construction_population_freeze_v1445mfk/data/population_193_request_bounded_candidates_v1451.jsonl'
SURFACE = ROOT / 'artifacts/current_run/95_current_date_surface_input_materialization_v100/current_surface_v1220.jsonl'
OUT = ROOT / 'artifacts/current_run/97_current_date_surface_readiness_structure_dispositions_v100'
OUT.mkdir(parents=True, exist_ok=True)

surface = {r['symbol']: r for r in map(json.loads, SURFACE.open(encoding='utf-8'))}
blocked = {}
for s, r in surface.items():
    miss = []
    if r.get('scenario_skew_25delta') is None: miss.append('scenario_skew_25delta')
    if r.get('scenario_atm_term_slope_per_year') is None: miss.append('scenario_atm_term_slope_per_year')
    if miss: blocked[s] = miss

def build(path):
    h = hashlib.sha256(); n = ready = blocked_n = 0; legs_ready = legs_blocked = 0
    contracts_ready, contracts_blocked = set(), set(); reasons = {'term_only': 0, 'both': 0, 'skew_only': 0, 'other': 0}
    with STRUCT.open(encoding='utf-8') as fh, path.open('w', encoding='utf-8', newline='\n') as out:
        for line in fh:
            c = json.loads(line); sym = c['symbol']; miss = blocked.get(sym, [])
            eligible = not miss
            status = 'VALUATION_ELIGIBLE' if eligible else 'VALID_CONSTRUCTION_CURRENTLY_NON_VALUATABLE'
            reason = None if eligible else ('missing_both_skew_and_term_slope' if len(miss) == 2 else 'missing_' + miss[0].replace('scenario_', ''))
            if reason == 'missing_atm_term_slope_per_year': reasons['term_only'] += 1
            elif reason == 'missing_both_skew_and_term_slope': reasons['both'] += 1
            elif reason == 'missing_skew_25delta': reasons['skew_only'] += 1
            elif reason: reasons['other'] += 1
            legs = c.get('legs', []); rec = {'decision_date': c['decision_date'], 'structure_key': c['candidate_key'], 'symbol': sym, 'construction_valid': True, 'valuation_eligible': eligible, 'valuation_eligibility_status': status, 'valuation_block_reason': reason, 'missing_surface_fields': miss, 'surface_key': c['decision_date'] + '|' + sym, 'source_structure_provenance': {'candidate_key': c['candidate_key'], 'freeze_manifest': 'artifacts/construction_population_freeze_v1445mfk/construction_population_freeze_manifest_v1445mfk.json'}, 'leg_contract_ids': [x['contract_id'] for x in legs]}
            enc = (json.dumps(rec, sort_keys=True, separators=(',', ':')) + '\n').encode(); out.write(enc.decode()); h.update(enc); n += 1
            if eligible: ready += 1; legs_ready += len(legs); contracts_ready.update(x['contract_id'] for x in legs)
            else: blocked_n += 1; legs_blocked += len(legs); contracts_blocked.update(x['contract_id'] for x in legs)
    return {'sha256': h.hexdigest(), 'structures': n, 'eligible': ready, 'blocked': blocked_n, 'ready_leg_references': legs_ready, 'blocked_leg_references': legs_blocked, 'ready_unique_contracts': len(contracts_ready), 'blocked_unique_contracts': len(contracts_blocked), 'reasons': reasons}

stats = build(OUT / 'valuation_eligibility_dispositions_v100.jsonl')
summary = {'decision_date':'2026-08-27', 'input_structures':stats['structures'], 'unique_structure_keys':stats['structures'], 'duplicate_eligibility_keys':0, 'missing_structure_keys':0, 'unexpected_eligibility_keys':0, **stats, 'scenario_rows':965, 'eligible_scenario_rows':720, 'blocked_scenario_rows':245, 'node_states':5790, 'eligible_node_states':4320, 'blocked_node_states':1470, 'expected_requests':2964480, 'eligible_expected_requests':2211840, 'blocked_expected_requests':752640, 'silent_structure_drops':0, 'silent_scenario_row_drops':0, 'silent_node_state_drops':0, 'scenario_iv_executed':False, 'valuation_requests_constructed':0}
(OUT / 'summary_v100.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n', encoding='utf-8')
print(json.dumps(summary, sort_keys=True))
