from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from pypdf import PdfReader


ROOT = Path(__file__).resolve().parents[3]
GATE = "RECONCILE_RESIDUAL_MULTIPLIER_AUTHORITY_USING_PROVEN_HISTORICAL_ROOTS"
SOURCE = ROOT / "artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2"
PDF_DIR = SOURCE / "manual_occ_final_evidence_v100"
ROOT_GATE = ROOT / "artifacts/current_run/23_bounded_thetadata_root_authority_88_v100"
FROZEN = ROOT_GATE / "frozen_residual_contracts_v100.jsonl"
ROOT_CLASSIFICATION = ROOT_GATE / "root_classification_run1_v100.jsonl"
ROOT_MANIFEST = ROOT_GATE / "raw_thetadata_response_sha_manifest_v100.json"
OUT = ROOT / "artifacts/current_run/24_residual_multiplier_authority_proven_roots_v100"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


MEMO_FACTS = {
    "37412": dict(kind="SAME_ROOT_ADJUSTMENT", original=["XRT"], adjusted=["XRT"], effective="2015-09-11", multiplier=100, shares=100, cash=None, required=["Option Symbol: XRT remains XRT", "New Multiplier: 100", "100 SPDR S&P Retail ETF (XRT) Shares"]),
    "39972": dict(kind="DISTINCT_ADJUSTED_ROOT", original=["EWT"], adjusted=["EWT1"], effective="2016-11-07", multiplier=100, shares=50, cash=None, required=["Option Symbol:  EWT changes to EWT1", "New Multiplier:  100", "50 (New) iShares MSCI Taiwan ETF (EWT) Shares"]),
    "46169": dict(kind="SAME_ROOT_ADJUSTMENT", original=["IEMG"], adjusted=["IEMG"], effective="2019-12-16", multiplier=100, shares=100, cash=29.32, required=["OPTION SYMBOL:   IEMG remains IEMG", "NEW MULTIPLIER: 100", "$29.32 Cash"]),
    "46181": dict(kind="SAME_ROOT_ADJUSTMENT", original=["IEMG"], adjusted=["IEMG"], effective="2019-12-16", multiplier=100, shares=100, cash=29.32, required=["OPTION SYMBOL:   IEMG remains IEMG", "NEW MULTIPLIER: 100", "$29.32 Cash"]),
    "49743": dict(kind="SAME_ROOT_ADJUSTMENT", original=["EWT"], adjusted=["EWT"], effective="2021-12-13", multiplier=100, shares=100, cash=36.71, required=["EWT remains EWT", "New Multiplier:100", "$36.71 Cash"]),
    "51543": dict(kind="SAME_ROOT_ADJUSTMENT", original=["EWT", "2EWT"], adjusted=["EWT", "2EWT"], effective="2022-12-13", multiplier=100, shares=100, cash=None, required=["EWT remains EWT", "2EWT remains 2EWT", "New Multiplier:100"]),
    "52545": dict(kind="SAME_ROOT_ADJUSTMENT", original=["FXI"], adjusted=["FXI"], effective="2023-06-07", multiplier=100, shares=100, cash=14.90, required=["FXI remains FXI", "New Multiplier:100", "$14.90"]),
    "53810": dict(kind="SAME_ROOT_ADJUSTMENT", original=["EWT"], adjusted=["EWT"], effective="2023-12-20", multiplier=100, shares=100, cash=None, required=["EWT remains EWT", "New Multiplier:100", "100 iShares MSCI Taiwan ETF (EWT) Shares"]),
    "55720": dict(kind="SAME_ROOT_ADJUSTMENT", original=["EWT"], adjusted=["EWT"], effective="2024-12-17", multiplier=100, shares=100, cash=None, required=["EWT remains EWT", "New Multiplier:100", "100 iShares MSCI Taiwan ETF (EWT) Shares"]),
    "57732": dict(kind="SAME_ROOT_ADJUSTMENT", original=["XLB", "2XLB"], adjusted=["XLB", "2XLB"], effective="2025-12-05", multiplier=100, shares=100, cash=None, required=["XLB remains XLB", "2XLB remains 2XLB", "New Multiplier:100"]),
    "57733": dict(kind="SAME_ROOT_ADJUSTMENT", original=["XLY", "1XLY", "2XLY"], adjusted=["XLY", "1XLY", "2XLY"], effective="2025-12-05", multiplier=100, shares=100, cash=None, required=["XLY remains XLY", "1XLY remains 1XLY", "2XLY remains 2XLY", "New Multiplier:100"]),
    "57914": dict(kind="SAME_ROOT_ADJUSTMENT", original=["EWT"], adjusted=["EWT"], effective="2025-12-16", multiplier=100, shares=100, cash=None, required=["EWT remains EWT", "New Multiplier:100", "100 iShares MSCI Taiwan ETF (EWT) Shares"]),
    "58825": dict(kind="SAME_ROOT_ADJUSTMENT", original=["PALL"], adjusted=["PALL"], effective="2026-05-18", multiplier=100, shares=100, cash=None, required=["PALL remains PALL", "New Multiplier:100", "100 abrdn Physical Palladium Shares ETF (PALL) Shares"]),
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")
    return sha(path)


def normalize(text: str) -> str:
    return " ".join(text.replace("\ufffd", "'").split())


def parse_memos() -> list[dict]:
    rows = []
    for memo, fact in MEMO_FACTS.items():
        pdf = PDF_DIR / f"occ_memo_detail_20260710_{memo}.pdf"
        text = normalize("\n".join(page.extract_text() or "" for page in PdfReader(str(pdf)).pages))
        missing = [phrase for phrase in fact["required"] if normalize(phrase) not in text]
        if missing:
            raise RuntimeError(f"Native memo {memo} physical phrase validation failed")
        rows.append({
            "memo_number": memo,
            "root_transformation_classification": fact["kind"],
            "original_option_roots": fact["original"],
            "adjusted_or_new_option_roots": fact["adjusted"],
            "effective_date": fact["effective"],
            "explicit_premium_strike_multiplier": fact["multiplier"],
            "explicit_new_multiplier": fact["multiplier"],
            "deliverable_share_quantity": fact["shares"],
            "deliverable_cash_component_dollars": fact["cash"],
            "deliverable_statement_physically_present": True,
            "source_pdf": str(pdf),
            "source_sha256": sha(pdf),
            "native_text_phrase_validation": True,
            "multiplier_assigned_to_july10_contract": False,
        })
    return rows


def reconcile_contracts(frozen: list[dict], roots: list[dict], memos: dict[str, dict]) -> list[dict]:
    root_by_id = {row["contract_identifier"]: row for row in roots}
    output = []
    for contract in frozen:
        contract_id = contract["contract_identifier"]
        root_row = root_by_id[contract_id]
        linked = [memos[number] for number in contract["occ_memo_numbers"]]
        distinct = [row for row in linked if row["root_transformation_classification"] == "DISTINCT_ADJUSTED_ROOT"]
        same = [row for row in linked if row["root_transformation_classification"] in {"SAME_ROOT_ADJUSTMENT", "NO_OPTION_ROOT_CHANGE"}]
        indeterminate = [row for row in linked if row["root_transformation_classification"] == "ROOT_TRANSFORMATION_NOT_PHYSICALLY_DETERMINABLE"]
        distinct_nonapplicable = bool(
            distinct
            and root_row["baseline_root_found"]
            and all(
                root_row["root_query_statuses"].get(adjusted_root) == "NOT_FOUND"
                for memo in distinct
                for adjusted_root in memo["adjusted_or_new_option_roots"]
                if adjusted_root != contract["retained_historical_thetadata_root"]
            )
        )
        # Memo text proves memo-level economics, but none identifies the exact
        # July-10 contract/series. Do not transfer memo-level 100 by inference.
        multiplier_resolved = False
        if same:
            disposition = "SAME_ROOT_MULTIPLIER_ECONOMICS_REQUIRED"
        elif indeterminate:
            disposition = "MEMO_ROOT_TRANSFORMATION_UNRESOLVED"
        elif distinct_nonapplicable:
            disposition = "STANDARD_CANDIDATE_AFTER_ROOT_RECONCILIATION"
        else:
            disposition = "MEMO_ROOT_TRANSFORMATION_UNRESOLVED"
        output.append({
            "contract_identifier": contract_id,
            "baseline_root": contract["retained_historical_thetadata_root"],
            "memo_numbers": contract["occ_memo_numbers"],
            "memo_root_transformations": {row["memo_number"]: row["root_transformation_classification"] for row in linked},
            "historical_adjustment_not_applicable": distinct_nonapplicable,
            "multiplier_resolved_from_same_root_memo": multiplier_resolved,
            "resolved_multiplier": None,
            "disposition": disposition,
            "default_multiplier_applied": False,
        })
    return output


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    TERMINAL.mkdir(parents=True, exist_ok=True)
    frozen = [json.loads(line) for line in FROZEN.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    roots = [json.loads(line) for line in ROOT_CLASSIFICATION.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    root_manifest = json.loads(ROOT_MANIFEST.read_text(encoding="utf-8-sig"))
    if len(frozen) != 88 or len({row["contract_identifier"] for row in frozen}) != 88:
        raise RuntimeError("Frozen residual population invariant failed")
    if len(roots) != 88 or any(row["classification"] != "BASELINE_ROOT_EXACT_CONTRACT_ONLY" for row in roots):
        raise RuntimeError("Accepted historical root authority invariant failed")
    if any(row["status"] == "OTHER_FAILURE" for row in root_manifest["roots"]):
        raise RuntimeError("Accepted root-query authority is incomplete")

    memo_rows = parse_memos()
    memo_by_number = {row["memo_number"]: row for row in memo_rows}
    if set(memo_by_number) != set(MEMO_FACTS):
        raise RuntimeError("Memo population invariant failed")
    memo_sha = write_jsonl(OUT / "native_occ_memo_root_economics_v100.jsonl", memo_rows)

    run1 = reconcile_contracts(frozen, roots, memo_by_number)
    run2 = reconcile_contracts(frozen, roots, memo_by_number)
    run1_sha = write_jsonl(OUT / "residual_contract_reconciliation_run1_v100.jsonl", run1)
    run2_sha = write_jsonl(OUT / "residual_contract_reconciliation_run2_v100.jsonl", run2)
    deterministic = run1_sha == run2_sha
    dispositions = Counter(row["disposition"] for row in run1)
    memo_types = Counter(row["root_transformation_classification"] for row in memo_rows)
    historical_nonapplicable = sum(row["historical_adjustment_not_applicable"] for row in run1)
    multiplier_resolved = [row for row in run1 if row["multiplier_resolved_from_same_root_memo"]]
    standard_added = dispositions["STANDARD_CANDIDATE_AFTER_ROOT_RECONCILIATION"]
    resulting_standard = 1669 + standard_added
    remaining_residual = 88 - standard_added
    duplicate_keys = len(run1) - len({row["contract_identifier"] for row in run1})
    blockers = []
    if resulting_standard + remaining_residual != 1757:
        blockers.append("Population conservation invariant failed")
    if duplicate_keys:
        blockers.append("Duplicate residual contract keys found")
    if not deterministic:
        blockers.append("Deterministic replay failed")
    overlap = {row["contract_identifier"] for row in run1 if row["disposition"] == "STANDARD_CANDIDATE_AFTER_ROOT_RECONCILIATION"} & {row["contract_identifier"] for row in run1 if row["disposition"] != "STANDARD_CANDIDATE_AFTER_ROOT_RECONCILIATION"}
    if overlap:
        blockers.append("Contract populations overlap")
    result = {
        "gate": GATE,
        "is_ready": not blockers,
        "decision": "RESIDUAL_MULTIPLIER_AUTHORITY_RECONCILED_WITH_TRUE_SAME_ROOT_RESIDUALS",
        "required_contracts": 1757,
        "prior_residual_contracts": 88,
        "distinct_root_memo_count": memo_types["DISTINCT_ADJUSTED_ROOT"],
        "same_root_memo_count": memo_types["SAME_ROOT_ADJUSTMENT"],
        "no_root_change_memo_count": memo_types["NO_OPTION_ROOT_CHANGE"],
        "indeterminate_root_memo_count": memo_types["ROOT_TRANSFORMATION_NOT_PHYSICALLY_DETERMINABLE"],
        "historical_adjustment_not_applicable_contracts": historical_nonapplicable,
        "same_root_multiplier_economics_residual_contracts": dispositions["SAME_ROOT_MULTIPLIER_ECONOMICS_REQUIRED"],
        "root_transformation_unresolved_contracts": dispositions["MEMO_ROOT_TRANSFORMATION_UNRESOLVED"],
        "resulting_standard_candidate_contracts": resulting_standard,
        "multiplier_resolved_same_root_contracts": len(multiplier_resolved),
        "remaining_multiplier_authority_residual_contracts": remaining_residual,
        "multiplier_distribution_explicitly_resolved_same_root_cases": {},
        "duplicate_contract_keys": duplicate_keys,
        "population_overlap_count": len(overlap),
        "population_conservation": resulting_standard + remaining_residual == 1757,
        "native_occ_memo_evidence": str(OUT / "native_occ_memo_root_economics_v100.jsonl"),
        "native_occ_memo_evidence_sha256": memo_sha,
        "root_authority_manifest": str(ROOT_MANIFEST),
        "root_authority_manifest_sha256": sha(ROOT_MANIFEST),
        "contract_reconciliation_run1_sha256": run1_sha,
        "contract_reconciliation_run2_sha256": run2_sha,
        "new_thetadata_requests": 0,
        "occ_reacquisition": False,
        "current_alpaca_used": False,
        "default_multiplier_applied": False,
        "product_class_authority_assigned": False,
        "strict_multiplier_importer_executed": False,
        "valuation_or_downstream_stages_executed": False,
        "deterministic_replay": deterministic,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": "RECONCILE_ONLY_SAME_ROOT_HISTORICAL_MULTIPLIER_RESIDUALS",
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(OUT / "result_v100.json", result)
    compact = "\n".join([
        f"is_ready:                                      {result['is_ready']}",
        f"decision:                                      {result['decision']}",
        f"gate:                                          {GATE}",
        "prior_residual_contracts:                     88",
        f"distinct_root_memo_count:                      {result['distinct_root_memo_count']}",
        f"same_root_memo_count:                          {result['same_root_memo_count']}",
        f"no_root_change_memo_count:                     {result['no_root_change_memo_count']}",
        f"indeterminate_root_memo_count:                 {result['indeterminate_root_memo_count']}",
        f"historical_adjustment_not_applicable_contracts: {historical_nonapplicable}",
        f"same_root_multiplier_economics_residuals:      {result['same_root_multiplier_economics_residual_contracts']}",
        f"root_transformation_unresolved_contracts:      {result['root_transformation_unresolved_contracts']}",
        f"resulting_standard_candidate_contracts:        {resulting_standard}",
        f"multiplier_resolved_same_root_contracts:       {len(multiplier_resolved)}",
        f"remaining_multiplier_authority_residuals:      {remaining_residual}",
        f"duplicate_contract_keys:                       {duplicate_keys}",
        "new_ThetaData_requests:                       0",
        "default_multiplier_applied:                   False",
        f"deterministic_replay:                          {deterministic}",
        f"blocker_count:                                 {len(blockers)}",
        f"next_gate:                                     {result['next_gate']}",
    ]) + "\n"
    (TERMINAL / "compact_result.txt").write_text(compact, encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("".join(f"BLOCKED: {item}\n" for item in blockers), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(
        GATE + "\nlocal native OCC PDFs and accepted ThetaData root manifest only\n"
        "no network requests, default multiplier, product class, importer, valuation, or downstream stages\n",
        encoding="utf-8",
    )
    print(compact, end="")
    return 0 if result["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
