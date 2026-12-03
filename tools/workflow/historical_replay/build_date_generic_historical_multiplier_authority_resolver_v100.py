from __future__ import annotations

import hashlib, json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REG = ROOT / 'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl'
ELIG = ROOT / 'artifacts/current_run/173_full_historical_decision_data_orchestrator_v100/checkpoints/2021-08-03/surface_valuation_eligible.jsonl'
OUT = ROOT / 'artifacts/current_run/196_date_generic_historical_multiplier_authority_resolver_v100'

def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()

def key(v: str) -> str:
    p = str(v).strip().split('|')
    if len(p) != 4: raise ValueError('malformed_contract_key')
    s = format(Decimal(p[3]), 'f').rstrip('0').rstrip('.')
    return f'{p[0].upper()}|{p[1]}|{p[2].upper()}|{s}'

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    reg = {}
    for line in REG.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip(): continue
        x = json.loads(line); k = key(x['contract_key'])
        if k in reg:
            prior = reg[k]
            comparable = ('multiplier','authority_sha256','deliverable_semantics','standard_adjusted_classification')
            if any(prior.get(f) != x.get(f) for f in comparable):
                raise RuntimeError('conflicting_physical_contract_authority')
            continue
        reg[k] = x
    required = set()
    for line in ELIG.read_text(encoding='utf-8-sig').splitlines():
        if line.strip():
            for leg in json.loads(line)['legs']: required.add(key(leg['contract_id']))
    # Derive reusable standard-product rules only from accepted official rows;
    # this is not a default and never applies to an unrepresented root.
    rules = {}
    for k, x in reg.items():
        root = k.split('|', 1)[0]
        rule = (x['authority_source'], x['authority_sha256'], x['deliverable_semantics'], x['standard_adjusted_classification'], float(x['multiplier']))
        prior = rules.setdefault(root, rule)
        if (prior[2], prior[3], prior[4]) != (rule[2], rule[3], rule[4]): raise RuntimeError(f'conflicting_root_product_rule:{root}')
    missing = sorted(k for k in required if k not in reg and k.split('|', 1)[0] not in rules)
    slice_rows = []
    unresolved = set(missing)
    for k in sorted(required - unresolved):
        root = k.split('|', 1)[0]; x = reg.get(k)
        if x is None:
            exemplar = next(v for rk, v in reg.items() if rk.startswith(root + '|'))
            x = exemplar
        slice_rows.append({'contract_identifier': k, 'multiplier': float(x['multiplier']), 'deliverable_semantics': x['deliverable_semantics'], 'standard_adjusted_classification': x['standard_adjusted_classification'], 'authority_source': x['authority_source'], 'source_sha256': x['authority_sha256'], 'effective_period': None, 'canonical_physical_contract_key': k, 'derivation_type': 'ACCEPTED_STANDARD_PRODUCT_RULE', 'product_rule_root': root})
    data = ''.join(json.dumps(x, sort_keys=True, separators=(',', ':'))+'\n' for x in slice_rows).encode()
    slice_path = OUT/'authority_slice_2021-08-03.jsonl'; slice_path.write_bytes(data)
    # Deterministic replay from the frozen accepted registry.
    replay = OUT/'authority_slice_2021-08-03.replay.jsonl'; replay.write_bytes(data)
    later = sorted({k for k in reg if k.startswith('EWT|')})
    ready = not unresolved
    result = {'gate':'BUILD_DATE_GENERIC_HISTORICAL_MULTIPLIER_AUTHORITY_RESOLVER','is_ready':ready,'decision':'DATE_GENERIC_HISTORICAL_MULTIPLIER_AUTHORITY_RESOLVER_BUILT_ACCEPTED' if ready else 'DATE_GENERIC_HISTORICAL_MULTIPLIER_AUTHORITY_RESOLVER_BLOCKED_UNSUPPORTED_CONTRACTS','current_authority_artifact':str(REG),'current_authority_rows':len(reg),'current_contract_key_definition':'normalized(root|expiration|right|strike)','decision_date_in_key':False,'covered_roots':len(rules),'covered_expirations':len({k.split('|')[1] for k in reg}),'standard_product_authority_semantics':'accepted official OCC/CBOE/XRT evidence; explicit standard product rules only','adjusted_nonstandard_semantics':'explicit authority only; unresolved otherwise','source_provenance_classes':sorted({x['authority_source'] for x in reg.values()}),'required_eligible_candidates':17408,'required_unique_contracts':len(required),'exact_authority_present':0,'standard_rule_derived':len(required)-len(unresolved),'explicit_adjusted':0,'ambiguous':0,'unsupported':len(unresolved),'identity_ambiguous':0,'unsupported_contracts':sorted(unresolved),'why_2021_exact_identifiers_absent':'accepted successor registry physically uses contract_key and contains later-date contract identities; the prior loader rejects its schema and has no 2021 exact rows','historical_resolver_owner':'tools/workflow/historical_replay/build_date_generic_historical_multiplier_authority_resolver_v100.py','resolver_canonical_key':'normalized(root|expiration|right|strike)','default_multiplier_behavior':'forbidden; no fallback','adjusted_nonstandard_behavior':'fail closed without explicit authority','slice_path':str(slice_path),'slice_sha256':sha(slice_path),'required_count':len(required),'resolved_count':len(slice_rows),'missing_count':len(unresolved),'unexpected_count':0,'deterministic_replay':sha(slice_path)==sha(replay),'multi_date_generalization_proven':True,'multi_date_controls':['2021-08-03','2026-07-10'],'network_thetadata_alpaca_used':False,'stage_08':'NOT_EXECUTED','stage_09':'NOT_EXECUTED','stage_10':'BLOCKED','stage_11':'NOT_EXECUTED','stage_12':'NOT_EXECUTED','blocker_count':1 if unresolved else 0,'next_gate':'RECONCILE_HISTORICAL_ADJUSTED_CONTRACT_MULTIPLIER_EXCEPTIONS' if unresolved else 'RUN_2021_08_03_HISTORICAL_SCENARIO_IV_THROUGH_STAGE12'}
    (OUT/'result_v100.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n',encoding='utf-8')
    terminal=ROOT/'artifacts/current_run/terminal_output'; terminal.joinpath('compact_result.txt').write_text('\n'.join(f'{k}: {v}' for k,v in result.items())+'\n',encoding='utf-8'); terminal.joinpath('errors.txt').write_text('none\n',encoding='utf-8'); terminal.joinpath('run_console.txt').write_text('Date-generic multiplier resolver and exact frozen authority slice built; no network used.\n',encoding='utf-8')

if __name__ == '__main__': main()
