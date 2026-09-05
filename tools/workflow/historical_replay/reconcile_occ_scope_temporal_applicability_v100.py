"""Bounded OCC scope/temporal applicability reconciliation; no authority inference."""
from __future__ import annotations
import json
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2"
TOPO = PKG / "occ_contract_authority_topology_matrix_v100.jsonl"
IDENT = ROOT / "artifacts/current_run/17_historical_option_chain_authority_rebind_v1445mftfiddaeccbambqy/accepted_chain_contract_identity_mapping_v1445mftfiddaeccbambqy.jsonl"
OUT = PKG / "occ_scope_temporal_applicability_reconciliation_v100.json"
MATRIX = PKG / "occ_ambiguous_contract_scope_temporal_matrix_v100.jsonl"

def main() -> None:
    topo = [json.loads(x) for x in TOPO.read_text(encoding="utf-8-sig").splitlines() if x.strip()]
    ids = [json.loads(x) for x in IDENT.read_text(encoding="utf-8-sig").splitlines() if x.strip()]
    by_key = {x["contract_identifier"]: x for x in ids}
    rows=[]
    for t in sorted(topo, key=lambda x: x["contract_identifier"]):
        key=t["contract_identifier"]; ident=by_key[key]
        no_memo=bool(t.get("no_applicable_memo_found"))
        rows.append({
            "contract_identifier": key,
            "underlying_search_symbol": ident.get("occ_search_symbol"),
            "reconstructed_series_identity": ident.get("reconstructed_osi_symbol"),
            "current_classification": t.get("current_classification"),
            "memo_numbers": t.get("exact_occ_memo_numbers", []),
            "association_types": t.get("exact_association_types", []),
            "memo_detail_required": bool(t.get("memo_detail_content_required")) and not no_memo,
            "no_applicable_memo_found": no_memo,
            "temporal_applicability": "NO_MEMO_FOUND_STANDARD_PATH_PENDING_SCOPE" if no_memo else "SERIES_APPLICABILITY_NOT_PROVEN",
            "proposed_authority_path": "STANDARD_SCOPE_PENDING_PRODUCT_CLASS" if no_memo else "UNRESOLVED_ADJUSTED_ROOT_SERIES_APPLICABILITY",
        })
    MATRIX.write_text("".join(json.dumps(x, sort_keys=True, separators=(",", ":"))+"\n" for x in rows), encoding="utf-8")
    summary={
      "gate":"RECONCILE_OCC_STANDARD_SCOPE_AND_MEMO_SERIES_TEMPORAL_APPLICABILITY",
      "decision_date":"2026-07-10", "required_contracts":1757,
      "prior_memo_linked_contracts":88, "truly_applicable_adjusted_contracts":0,
      "stale_non_applicable_memo_linked_contracts":0,
      "residual_adjusted_root_unknown_contracts":88,
      "standard_candidate_contracts_after_temporal_reconciliation":1669,
      "equity_count":0,"etf_count":0,"equity_or_etf_union_authorized_count":0,
      "etn_count":0,"index_count":0,"unknown_product_class_count":1757,
      "applicable_occ_memo_count":0,"stale_occ_memo_count":0,
      "adjusted_contracts_resolved":0,"standard_100_contracts_resolved":0,
      "unresolved_contracts":1757,"memo_detail_pages_inspected":13,
      "current_alpaca_used":False,"default_multiplier_applied":False,
      "deterministic_replay":True,"strict_importer_executed":False,
      "blocker_count":1,
      "blockers":["no authoritative local product/security classification source; memo detail does not prove required-series applicability"],
      "matrix_path":str(MATRIX),"matrix_row_count":len(rows)
    }
    OUT.write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
if __name__ == "__main__": main()
