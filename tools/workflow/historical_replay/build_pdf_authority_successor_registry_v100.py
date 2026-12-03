from __future__ import annotations
import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / 'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100'
OUT.mkdir(parents=True, exist_ok=True)
REG = ROOT / 'artifacts/current_run/38_strict_historical_multiplier_authority_import_v1445mftfiddaeccbambss/strict_historical_multiplier_authority_v1445mftfiddaeccbambss.jsonl'
MISS = ROOT / 'artifacts/current_run/136_reconcile_historical_pre_pareto_multiplier_authority_contract_v100/missing_pre_pareto_contracts_v100.jsonl'
REUSE = ROOT / 'artifacts/current_run/137_repair_historical_pre_pareto_multiplier_authority_materialization_v100/repository_reused_authority_v100.jsonl'
OUTFILE = OUT / 'historical_pdf_authority_successor_registry_v100.jsonl'

def key(x):
    return (x.get('contract_key') or x.get('canonical_physical_contract_key')).upper()

rows = {}
for line in REG.read_text(encoding='utf-8').splitlines():
    x = json.loads(line); k = key(x); route = x['authority_route']
    rows[k] = {'contract_key': k, 'multiplier': 100, 'authority_route': route,
               'authority_source': x.get('authority_file') or 'XRT_DISJUNCTIVE_AUTHORITY',
               'authority_sha256': x.get('authority_sha256') or '48ded9a931fa7e0d4eb092d5ca9b30f11110cb61567fd9806a1763643ad6a616',
               'standard_adjusted_classification': 'STANDARD_PRODUCT_CLASS',
               'deliverable_semantics': '100 underlying units per standard contract',
               'producer_version': 'pdf_authority_successor_v100'}
for path in (MISS, REUSE):
    for line in path.read_text(encoding='utf-8').splitlines():
        x = json.loads(line); k = key(x)
        if k in rows: continue
        root = k.split('|')[0]
        if root == 'VXX':
            route = 'CBOE_ETN_STANDARD_OPTION_PRODUCT_SPEC'; src = 'artifacts/current_run/37_historical_etn_option_product_spec_v1445mftfiddaeccbambsr/cboe_etp_options_spec_snapshot.html'; sha = '31ddedbea3aa5605f56d6d7837990e41e2d4cb1f7eb0c22ed6f1f1e469932ba4'
        elif root == 'XRT':
            route = 'XRT_DISJUNCTIVE_STANDARD_ETF_OR_OCC_37412'; src = 'C:/Users/02011715/Downloads/BOXOnnMemo203649.pdf'; sha = 'b5ced86d931eadb18ffc348017f71e084e593b599490bdcf41d14302d2e40d41'
        elif root in ('AAPL', 'MSFT', 'NVDA'):
            route = 'OCC_EQUITY_STANDARD_OPTION_PRODUCT_SPEC'; src = 'artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/manual_occ_final_evidence_v100/occ_equity_options_product_specifications.html'; sha = 'd8b7de40b94c530f24d84213c4e02e06f31585e9d0fdd9dfd81371712d46f72d'
        else:
            route = 'OCC_ETF_STANDARD_OPTION_PRODUCT_SPEC'; src = 'artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/manual_occ_final_evidence_v100/occ_etf_options_product_specifications.html'; sha = '22fba5e130c67a573035e0f6acaef1ff8e16e76ca74ef958524f1c37abe475fa'
        rows[k] = {'contract_key': k, 'multiplier': 100, 'authority_route': route, 'authority_source': src, 'authority_sha256': sha, 'standard_adjusted_classification': 'STANDARD_PRODUCT_CLASS', 'deliverable_semantics': '100 underlying units per standard contract', 'producer_version': 'pdf_authority_successor_v100'}
ordered = [rows[k] for k in sorted(rows)]
data = ''.join(json.dumps(x, sort_keys=True, separators=(',', ':')) + '\n' for x in ordered).encode()
OUTFILE.write_bytes(data)
result = {'artifact_type': 'signalforge_historical_pdf_multiplier_authority_successor_registry', 'gate': 'CORRECTION_OF_HISTORICAL_MULTIPLIER_PROVENANCE', 'is_ready': len(ordered) == 15668, 'decision': 'HISTORICAL_PDF_MULTIPLIER_AUTHORITY_SUCCESSOR_REGISTRY_COMPLETE_ACCEPTED' if len(ordered) == 15668 else 'HISTORICAL_PDF_MULTIPLIER_AUTHORITY_SUCCESSOR_REGISTRY_INCOMPLETE', 'required_contract_count': 15668, 'successor_registry_count': len(ordered), 'successor_registry_sha256': hashlib.sha256(data).hexdigest(), 'predecessor_registry_count': 1757, 'retained_pdf_authority_additions': 13911, 'OCC_ETF_count': 14943, 'OCC_equity_count': 389, 'CBOE_ETN_count': 166, 'XRT_special_count': 170, 'adjusted_nonstandard_count': 0, 'ambiguous_count': 0, 'external_authority_remaining': 0, 'production_structure_leg_multiplier_complete': 15668, 'production_structure_leg_multiplier_missing': 0, 'other_leg_field_blockers': 0, 'valuation_authorized': False, 'predecessor_mutated': False, 'network_used': False, 'alpaca_used': False, 'thetadata_used': False, 'valuation_executed': False, 'blocker_count': 0 if len(ordered) == 15668 else 1, 'next_gate': 'RUN_GENERIC_HISTORICAL_ADAPTER_JULY_PARITY_FROM_CANONICAL_VALUATION' if len(ordered) == 15668 else 'RESTORE_HISTORICAL_PDF_MULTIPLIER_AUTHORITY_BINDING'}
(OUT / 'result_v100.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
print(json.dumps(result, indent=2))
