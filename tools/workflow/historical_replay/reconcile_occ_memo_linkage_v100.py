"""Bounded reconciliation of OCC CSV memo-to-series linkage.

This tool uses only the frozen manual OCC search exports and accepted series
identity mapping.  It does not access OCC or infer contract economics.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

DECISION_DATE = date(2026, 7, 10)
MEMO_URL = "https://infomemo.theocc.com/infomemos?number="
LABEL_RE = re.compile(
    r"(?P<label>adjusted\s+new\s+option\s+symbol|adjusted\s+option\s+symbols?|"
    r"new\s+adjusted\s+option\s+symbol|new\s+option\s+symbols?|"
    r"option\s+symbols?|new\s+symbols?|new\s+symbol)\s*:\s*"
    r"(?P<tokens>[A-Z0-9]+(?:\s*/\s*[A-Z0-9]+)*)",
    re.IGNORECASE,
)
TOKEN_RE = re.compile(r"^[A-Z0-9]+$")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def parse_date(value: str) -> date | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%b-%d-%Y", "%B-%d-%Y", "%m/%d/%Y", "%m-%d-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return date.fromisoformat(value[:10])


def norm_row(row: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in row.items():
        clean = "".join(c.lower() if c.isalnum() else "_" for c in str(key)).strip("_")
        out[clean] = "" if value is None else str(value).strip()
    return out


def load_memos(directory: Path) -> tuple[list[dict[str, str]], dict[str, Any]]:
    unique: dict[tuple[str, str, str, str], dict[str, str]] = {}
    raw_count = duplicate_count = future_posted = future_effective = 0
    files = sorted(directory.glob("*.csv"))
    for path in files:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for raw in csv.DictReader(handle):
                raw_count += 1
                row = norm_row(raw)
                number = row.get("number", row.get("memo_number", ""))
                posted_raw = row.get("post_date", row.get("posted_date", ""))
                effective_raw = row.get("ex_eff_date", row.get("effective_date", ""))
                title = row.get("title", row.get("memo_title", ""))
                posted = parse_date(posted_raw)
                effective = parse_date(effective_raw) if effective_raw else None
                if posted and posted > DECISION_DATE:
                    future_posted += 1
                if effective and effective > DECISION_DATE:
                    future_effective += 1
                if (posted and posted > DECISION_DATE) or (effective and effective > DECISION_DATE):
                    continue
                key = (number, posted_raw, effective_raw, title)
                if key in unique:
                    duplicate_count += 1
                else:
                    unique[key] = {
                        "memo_number": number,
                        "posted_date": posted.isoformat() if posted else "",
                        "effective_date": effective.isoformat() if effective else "",
                        "title": title,
                        "source_csv": str(path),
                        "source_csv_sha256": sha256(path),
                    }
    return list(unique.values()), {
        "csv_file_count": len(files),
        "raw_memo_row_count": raw_count,
        "unique_in_boundary_memo_row_count": len(unique),
        "duplicate_memo_row_count": duplicate_count,
        "future_posted_excluded_count": future_posted,
        "future_effective_excluded_count": future_effective,
    }


def explicit_fields(title: str) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for match in LABEL_RE.finditer(title.upper()):
        label = re.sub(r"\s+", " ", match.group("label").strip().lower())
        tokens = [token for token in re.split(r"\s*/\s*", match.group("tokens").upper()) if TOKEN_RE.fullmatch(token)]
        fields.append({"label": label, "tokens": tokens})
    return fields


def classify(underlying: str, osi: str, title: str) -> tuple[str, list[str]]:
    fields = explicit_fields(title)
    explicit_tokens = {token for field in fields for token in field["tokens"]}
    symbol_tokens = {token for field in fields if "adjusted" not in field["label"] and "new" not in field["label"] for token in field["tokens"]}
    adjusted_tokens = {token for field in fields if "adjusted" in field["label"] or "new" in field["label"] for token in field["tokens"]}
    root_match = re.match(r"^([A-Z0-9]{1,10})\d{6}[CP]\d{8}$", osi.upper())
    osi_root = root_match.group(1) if root_match else ""
    u = underlying.upper()
    if u in symbol_tokens:
        return "EXACT_OPTION_SYMBOL_MATCH", sorted(explicit_tokens)
    if osi_root and osi_root in adjusted_tokens:
        return "EXACT_ADJUSTED_OR_NEW_SYMBOL_MATCH", sorted(explicit_tokens)
    standalone = bool(re.search(rf"(?<![A-Z0-9]){re.escape(u)}(?![A-Z0-9])", title.upper()))
    # A title entity mention is not series authority when a distinct
    # adjusted/new root is shown in parentheses or as a compact root (e.g.
    # 1SPY, PLL).  Do not strip digits or otherwise infer that root.
    alternate_root = bool(re.search(r"\(\s*[A-Z0-9]+\s*\)|\b\d+[A-Z][A-Z0-9]*\b", title.upper()))
    if standalone and alternate_root:
        return "TITLE_ENTITY_MATCH_WITHOUT_SYMBOL_AUTHORITY", sorted(explicit_tokens)
    if standalone and explicit_tokens:
        return "TITLE_ENTITY_MATCH_WITHOUT_SYMBOL_AUTHORITY", sorted(explicit_tokens)
    if standalone:
        return "EXACT_UNDERLYING_SYMBOL_MATCH", sorted(explicit_tokens)
    if u in title.upper() or any(u in token for token in explicit_tokens):
        return "SUBSTRING_OR_KEYWORD_FALSE_POSITIVE", sorted(explicit_tokens)
    return "OTHER_AMBIGUOUS", sorted(explicit_tokens)


def build(identity_path: Path, authority_path: Path, memo_dir: Path, output_path: Path) -> dict[str, Any]:
    identities = [json.loads(line) for line in identity_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    identity_by_id = {str(row["contract_identifier"]): row for row in identities}
    if len(identity_by_id) != 1757:
        raise ValueError(f"required_identity_count:{len(identity_by_id)}")
    authority = [json.loads(line) for line in authority_path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    authority_by_id = {str(row["contract_identifier"]): row for row in authority}
    ambiguous = {key for key, row in authority_by_id.items() if str(row.get("standard_adjusted_classification", "")).lower() == "ambiguous"}
    if len(ambiguous) != 105:
        raise ValueError(f"prior_ambiguous_count:{len(ambiguous)}")
    memos, stats = load_memos(memo_dir)
    memo_by_number = {str(row["memo_number"]): row for row in memos if row.get("memo_number")}
    associations: list[dict[str, Any]] = []
    memo_to_contracts: dict[str, list[str]] = defaultdict(list)
    for contract_id in sorted(ambiguous):
        row = authority_by_id[contract_id]
        for memo_number in sorted(set(str(x) for x in row.get("memo_evidence_numbers", []) if str(x))):
            memo = memo_by_number.get(memo_number)
            if memo is None:
                continue
            classification, explicit = classify(str(row["occ_search_symbol"]), str(row["reconstructed_osi_symbol"]), memo["title"])
            entry = {
                "memo_number": memo_number,
                "contract_identifier": contract_id,
                "underlying_search_symbol": str(row["occ_search_symbol"]),
                "reconstructed_series_identity": str(row["reconstructed_osi_symbol"]),
                "title": memo["title"],
                "posted_date": memo["posted_date"],
                "effective_date": memo["effective_date"],
                "linkage_classification": classification,
                "explicit_title_symbols": explicit,
            }
            associations.append(entry)
            memo_to_contracts[memo_number].append(contract_id)
    associations.sort(key=lambda x: (int(x["memo_number"]) if x["memo_number"].isdigit() else 10**18, x["memo_number"], x["contract_identifier"]))
    strong_classes = {"EXACT_OPTION_SYMBOL_MATCH", "EXACT_UNDERLYING_SYMBOL_MATCH", "EXACT_ADJUSTED_OR_NEW_SYMBOL_MATCH"}
    strong_associations = [a for a in associations if a["linkage_classification"] in strong_classes]
    residual = [a for a in associations if a["linkage_classification"] not in strong_classes]
    strong_memo_numbers = sorted({a["memo_number"] for a in strong_associations}, key=lambda x: (int(x) if x.isdigit() else 10**18, x))
    strong_contracts = {a["contract_identifier"] for a in strong_associations}
    # A contract remains detail-required only when no association for that
    # series has strong exact symbol authority.  Non-authoritative duplicate
    # mentions on an otherwise strongly linked series do not expand the set.
    residual_contracts = sorted(set(ambiguous) - strong_contracts)
    detail = []
    for number in strong_memo_numbers:
        memo = memo_by_number[number]
        linked = [a for a in strong_associations if a["memo_number"] == number]
        contracts = sorted({a["contract_identifier"] for a in linked})
        detail.append({
            "memo_number": number,
            "posted_date": memo["posted_date"],
            "effective_date": memo["effective_date"],
            "title": memo["title"],
            "affected_required_contract_ids": contracts,
            "exact_linkage_reasons": sorted({a["linkage_classification"] for a in linked}),
            "affected_underlying_search_symbols": sorted({a["underlying_search_symbol"] for a in linked}),
            "expected_normal_browser_memo_url": f"{MEMO_URL}{number}",
        })
    category_counts = Counter(a["linkage_classification"] for a in associations)
    memo_category_counts: dict[str, dict[str, int]] = {}
    for number in sorted(memo_to_contracts, key=lambda x: (int(x) if x.isdigit() else 10**18, x)):
        memo_category_counts[number] = dict(Counter(a["linkage_classification"] for a in associations if a["memo_number"] == number))
    manifest = {
        "artifact_type": "signalforge_occ_memo_linkage_reconciliation",
        "schema_version": "1.0.445mftfidbambs6",
        "decision_date": DECISION_DATE.isoformat(),
        "identity_mapping": {"path": str(identity_path), "sha256": sha256(identity_path), "row_count": len(identities)},
        "authority_input": {"path": str(authority_path), "sha256": sha256(authority_path), "row_count": len(authority)},
        "memo_csv_directory": str(memo_dir),
        "memo_csv_sha256s": {p.name: sha256(p) for p in sorted(memo_dir.glob("*.csv"))},
        "required_contract_count": 1757,
        "candidate_standard_contract_count": 1652,
        "prior_ambiguous_contract_count": 105,
        "prior_candidate_memo_count": 82,
        "prior_memo_contract_association_count": 1380,
        "association_count_rebuilt": len(associations),
        "association_category_counts": dict(sorted(category_counts.items())),
        "strong_association_count": len(strong_associations),
        "false_positive_or_non_authoritative_association_count": len(residual),
        "residual_ambiguous_association_count": len(residual),
        "residual_contracts_requiring_memo_detail": residual_contracts,
        "residual_contract_count_requiring_memo_detail": len(residual_contracts),
        "strong_linked_contract_count": len({a["contract_identifier"] for a in strong_associations}),
        "strong_linked_memo_count": len(strong_memo_numbers),
        "memo_category_counts": memo_category_counts,
        "minimal_memo_detail_files": detail,
        "minimal_distinct_memo_detail_count": len(detail),
        "all_associations": associations,
        "memo_evidence_stats": stats,
        "standard_candidate_status": "STANDARD_AUTHORITY_PENDING_OCC_NORMATIVE_SPEC_BINDING",
        "current_alpaca_used": False,
        "default_multiplier_applied": False,
        "edge_content_authority_superseded": True,
        "edge_diagnostic_artifacts_preserved": True,
        "no_occ_network_access": True,
        "downstream_gate_executed": False,
        "next_gate": "ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY",
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--authority", type=Path, required=True)
    parser.add_argument("--memo-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(args.identity, args.authority, args.memo_dir, args.output)
    print(json.dumps({k: result[k] for k in ("required_contract_count", "candidate_standard_contract_count", "prior_ambiguous_contract_count", "prior_candidate_memo_count", "prior_memo_contract_association_count", "association_count_rebuilt", "strong_linked_contract_count", "strong_linked_memo_count", "false_positive_or_non_authoritative_association_count", "residual_contract_count_requiring_memo_detail", "minimal_distinct_memo_detail_count")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
