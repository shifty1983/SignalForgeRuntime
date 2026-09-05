"""Build the final bounded OCC manual-page requirement from local evidence."""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from reconcile_occ_memo_linkage_v100 import explicit_fields, sha256

STRONG = {
    "EXACT_OPTION_SYMBOL_MATCH",
    "EXACT_UNDERLYING_SYMBOL_MATCH",
    "EXACT_ADJUSTED_OR_NEW_SYMBOL_MATCH",
}
SPEC_URLS = {
    "equity": "https://www.theocc.com/clearance-and-settlement/clearing/equity-options-product-specifications",
    "etf": "https://www.theocc.com/clearance-and-settlement/clearing/etf-options",
}


def build(manifest_path: Path, output_path: Path, matrix_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    authority_path = Path(manifest["authority_input"]["path"])
    authority = {
        str(row["contract_identifier"]): row
        for row in (json.loads(line) for line in authority_path.read_text(encoding="utf-8-sig").splitlines() if line.strip())
    }
    ambiguous = sorted(
        key for key, row in authority.items()
        if str(row.get("standard_adjusted_classification", "")).lower() == "ambiguous"
    )
    associations = manifest["all_associations"]
    by_contract: dict[str, list[dict]] = defaultdict(list)
    by_memo: dict[str, list[dict]] = defaultdict(list)
    for association in associations:
        by_contract[str(association["contract_identifier"])].append(association)
        by_memo[str(association["memo_number"])].append(association)

    matrix = []
    for contract_id in ambiguous:
        row = authority[contract_id]
        items = by_contract.get(contract_id, [])
        strong = [item for item in items if item["linkage_classification"] in STRONG]
        strong_numbers = sorted({item["memo_number"] for item in strong}, key=lambda x: (int(x) if x.isdigit() else 10**18, x))
        all_numbers = sorted({item["memo_number"] for item in items}, key=lambda x: (int(x) if x.isdigit() else 10**18, x))
        matrix.append(
            {
                "contract_identifier": contract_id,
                "underlying_search_symbol": row["occ_search_symbol"],
                "reconstructed_series_identity": row["reconstructed_osi_symbol"],
                "current_classification": row.get("standard_adjusted_classification", ""),
                "exact_occ_memo_numbers": strong_numbers,
                "all_evidence_memo_numbers": all_numbers,
                "exact_association_types": sorted({item["linkage_classification"] for item in strong}),
                "non_authoritative_association_types": sorted({item["linkage_classification"] for item in items if item["linkage_classification"] not in STRONG}),
                "memo_detail_content_required": bool(strong),
                "no_applicable_memo_found": not bool(strong),
                "proposed_authority_path": (
                    "OCC_MEMO_DETAIL_REQUIRED_EXACT_TITLE_SYMBOL_LINKAGE"
                    if strong
                    else "OCC_NORMATIVE_STANDARD_SPEC_PENDING_NO_APPLICABLE_MEMO"
                ),
            }
        )
    matrix.sort(key=lambda row: row["contract_identifier"])
    matrix_path.parent.mkdir(parents=True, exist_ok=True)
    with matrix_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in matrix:
            handle.write(json.dumps(row, sort_keys=True) + "\n")

    strong_memos = sorted(
        {item["memo_number"] for item in associations if item["linkage_classification"] in STRONG},
        key=lambda x: (int(x) if x.isdigit() else 10**18, x),
    )
    memo_pages = []
    for number in strong_memos:
        items = [item for item in by_memo[number] if item["linkage_classification"] in STRONG]
        title = items[0]["title"]
        symbols = sorted({token for field in explicit_fields(title) for token in field["tokens"]})
        contracts = sorted({item["contract_identifier"] for item in items})
        memo_pages.append(
            {
                "memo_number": number,
                "title": title,
                "posted_date": items[0]["posted_date"],
                "effective_date": items[0]["effective_date"],
                "exact_title_option_symbols": symbols,
                "affected_required_contract_ids": contracts,
                "affected_required_contract_count": len(contracts),
                "affected_underlying_search_symbols": sorted({item["underlying_search_symbol"] for item in items}),
                "memo_detail_economics_required": True,
                "expected_normal_browser_memo_url": f"https://infomemo.theocc.com/infomemos?number={number}",
                "expected_filename": f"occ_memo_detail_20260710_{number}.html",
            }
        )
    result = {
        "artifact_type": "signalforge_occ_final_manual_detail_requirement",
        "schema_version": "1.0.445mftfidbambs7",
        "decision_date": "2026-07-10",
        "source_linkage_manifest": {"path": str(manifest_path), "sha256": sha256(manifest_path)},
        "contract_topology_matrix": {"path": str(matrix_path), "sha256": sha256(matrix_path), "row_count": len(matrix)},
        "required_contract_count": 1757,
        "candidate_standard_contract_count": 1652,
        "prior_ambiguous_contract_count": 105,
        "strongly_linked_contract_count": len({row["contract_identifier"] for row in matrix if row["memo_detail_content_required"]}),
        "residual_spy_contract_count": len([row for row in matrix if row["underlying_search_symbol"] == "SPY" and not row["memo_detail_content_required"]]),
        "residual_spy_disposition": "candidate-standard pending normative specification; title-only 1SPY/FLEX mentions are not applicable memo authority",
        "normative_specification_pages": [
            {
                "product_class": product_class,
                "url": url,
                "expected_filename": f"occ_{product_class}_options_product_specifications.html",
                "required_for_candidate_standard_population": True,
            }
            for product_class, url in SPEC_URLS.items()
        ],
        "memo_detail_pages": memo_pages,
        "final_normative_spec_page_count": 2,
        "final_memo_detail_page_count": len(memo_pages),
        "final_total_manual_page_count": 2 + len(memo_pages),
        "memo_to_contract_coverage": {page["memo_number"]: page["affected_required_contract_ids"] for page in memo_pages},
        "unresolved_contracts_requiring_memo_detail": [row["contract_identifier"] for row in matrix if row["memo_detail_content_required"]],
        "current_alpaca_used": False,
        "default_multiplier_applied": False,
        "edge_content_authority_superseded": True,
        "downstream_gate_executed": False,
        "no_occ_pages_acquired": True,
        "next_gate": "ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY",
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--matrix", type=Path, required=True)
    args = parser.parse_args()
    result = build(args.manifest, args.output, args.matrix)
    print(json.dumps({key: result[key] for key in ("candidate_standard_contract_count", "strongly_linked_contract_count", "residual_spy_contract_count", "final_memo_detail_page_count", "final_normative_spec_page_count", "final_total_manual_page_count")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
