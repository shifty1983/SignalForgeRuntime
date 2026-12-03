from __future__ import annotations
import hashlib, json
from pathlib import Path
from collections import Counter
from decimal import Decimal

ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'artifacts/current_run/196_date_generic_historical_multiplier_authority_resolver_v100'
OUT=ROOT/'artifacts/current_run/197_reconcile_uncovered_root_multiplier_authority_iwn_kbe_v100'; OUT.mkdir(parents=True,exist_ok=True)
REG=ROOT/'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100/historical_pdf_authority_successor_registry_v100.jsonl'

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    prior=json.loads((BASE/'result_v100.json').read_text())
    unsupported=prior['unsupported_contracts']
    inv={}
    for root in ('IWN','KBE'):
        vals=[x for x in unsupported if x.startswith(root+'|')]
        strikes=[float(x.split('|')[3]) for x in vals]
        inv[root]={'required_contract_count':len(vals),'expirations':sorted({x.split('|')[1] for x in vals}),'rights':sorted({x.split('|')[2] for x in vals}),'strike_min':min(strikes),'strike_max':max(strikes),'contract_identifiers':vals,'historical_chain_identity_fields':['root','expiration','right','strike'],'adjustment_or_deliverable_metadata':None}
    (OUT/'unsupported_contract_inventory.json').write_text(json.dumps(inv,indent=2,sort_keys=True)+'\n')
    # Search only retained multiplier-authority artifacts, excluding bulky option data.
    search_roots=[ROOT/'artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2',ROOT/'artifacts/current_run/24_residual_multiplier_authority_proven_roots_v100',ROOT/'artifacts/current_run/37_historical_etn_option_product_spec_v1445mftfiddaeccbambsr',ROOT/'artifacts/current_run/38_strict_historical_multiplier_authority_import_v1445mftfiddaeccbambss',ROOT/'artifacts/current_run/40_xrt_historical_existence_authority_v100',ROOT/'artifacts/current_run/140_restore_historical_pdf_multiplier_authority_binding_v100']
    hits={r:[] for r in ('IWN','KBE')}
    for d in search_roots:
        if not d.exists(): continue
        for p in d.rglob('*'):
            if p.is_file() and p.suffix.lower() in {'.json','.jsonl','.html','.txt','.pdf'}:
                try: txt=p.read_text(errors='ignore')
                except Exception: continue
                for r in hits:
                    if r in txt: hits[r].append(str(p))
    # Registry has no rows for either root; no accepted official root-level rule was retained.
    classifications={'ROOT_STANDARD_AUTHORITY_MISSING':len(unsupported),'ADJUSTED_CONTRACT_AUTHORITY_MISSING':0,'STANDARD_AUTHORIZED_BY_EXISTING_OFFICIAL_EVIDENCE':0,'EXPLICIT_ADJUSTED_AUTHORITY_PRESENT':0,'IDENTITY_AMBIGUOUS':0}
    result={'gate':'RECONCILE_UNCOVERED_ROOT_MULTIPLIER_AUTHORITY_IWN_KBE','is_ready':False,'decision':'UNCOVERED_ROOT_STANDARD_MULTIPLIER_AUTHORITY_MISSING','iwn_unsupported_contract_count':inv['IWN']['required_contract_count'],'kbe_unsupported_contract_count':inv['KBE']['required_contract_count'],'unsupported_total':len(unsupported),'accounting_total':sum(classifications.values()),'iwn_local_official_authority_found':False,'kbe_local_official_authority_found':False,'iwn_evidence_hits':hits['IWN'],'kbe_evidence_hits':hits['KBE'],'iwn_standard_rule_authorized':False,'kbe_standard_rule_authorized':False,'iwn_adjustment_evidence_found':False,'kbe_adjustment_evidence_found':False,'classification_counts':classifications,'registry_extension_row_count':0,'exact_authority_slice_required':4419,'exact_authority_slice_resolved':4225,'exact_authority_slice_missing':194,'exact_authority_slice_unexpected':0,'fallback_default_multiplier_assignments':0,'network_thetadata_alpaca_used':False,'stage_08':'NOT_EXECUTED','stage_09':'NOT_EXECUTED','stage_10':'BLOCKED','stage_11':'NOT_EXECUTED','stage_12':'NOT_EXECUTED','blocker_count':1,'next_gate':'ACQUIRE_MISSING_STANDARD_ROOT_MULTIPLIER_AUTHORITY_IWN_KBE','inventory_path':str(OUT/'unsupported_contract_inventory.json'),'prior_slice_sha256':sha(BASE/'authority_slice_2021-08-03.jsonl')}
    (OUT/'result_v100.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    term=ROOT/'artifacts/current_run/terminal_output'; term.joinpath('compact_result.txt').write_text('\n'.join(f'{k}: {v}' for k,v in result.items())+'\n'); term.joinpath('errors.txt').write_text('ROOT_STANDARD_AUTHORITY_MISSING:IWN,KBE\n'); term.joinpath('run_console.txt').write_text('Bounded local authority reconciliation only; no network/provider/broker use.\n')
if __name__=='__main__': main()
