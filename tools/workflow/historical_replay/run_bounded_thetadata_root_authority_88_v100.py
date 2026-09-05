from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
GATE = "BUILD_BOUNDED_THETADATA_ROOT_AUTHORITY_ACQUISITION_FOR_88_RESIDUAL_CONTRACTS"
DECISION_DATE = "2026-07-10"
SOURCE_DIR = ROOT / "artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2"
MATRIX = SOURCE_DIR / "occ_ambiguous_contract_scope_temporal_matrix_v100.jsonl"
LINKAGE = SOURCE_DIR / "occ_memo_linkage_reconciliation_v1445mftfidbambs6.json"
PRIOR_RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
OUT = ROOT / "artifacts/current_run/23_bounded_thetadata_root_authority_88_v100"
SCRATCH = OUT / "scratch_authority"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(payload, encoding="utf-8")
    return sha256_file(path)


def load_prior_transport():
    spec = importlib.util.spec_from_file_location("sf_v1571c_c4_bounded_88", PRIOR_RUNNER)
    if spec is None or spec.loader is None:
        raise RuntimeError("Certified v1.5.71c transport could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def freeze_population() -> tuple[list[dict], list[str], list[str], list[str]]:
    matrix_rows = [json.loads(line) for line in MATRIX.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    residual = [row for row in matrix_rows if row.get("memo_detail_required") is True]
    linkage = json.loads(LINKAGE.read_text(encoding="utf-8-sig"))
    associations = defaultdict(list)
    for association in linkage["all_associations"]:
        associations[association["contract_identifier"]].append(association)

    frozen = []
    for row in residual:
        contract_id = row["contract_identifier"]
        baseline, expiration, right, strike_text = contract_id.split("|")
        evidenced = {baseline}
        evidence_rows = []
        for association in associations[contract_id]:
            title_roots = sorted(set(str(x).upper() for x in association.get("explicit_title_symbols", []) if str(x).strip()))
            evidenced.update(title_roots)
            evidence_rows.append({
                "memo_number": str(association["memo_number"]),
                "linkage_classification": association["linkage_classification"],
                "explicit_title_symbols": title_roots,
                "title": association["title"],
            })
        frozen.append({
            "contract_identifier": contract_id,
            "underlying_search_symbol": row["underlying_search_symbol"],
            "expiration": expiration,
            "right": right.upper(),
            "strike": float(strike_text),
            "retained_historical_thetadata_root": baseline,
            "occ_memo_numbers": sorted(set(str(x) for x in row["memo_numbers"])),
            "physically_evidenced_root_candidates": sorted(evidenced),
            "adjusted_root_candidates": sorted(evidenced - {baseline}),
            "root_evidence": evidence_rows,
        })

    keys = [row["contract_identifier"] for row in frozen]
    if len(frozen) != 88 or len(keys) != len(set(keys)):
        raise RuntimeError("Residual population invariant failed")
    baseline_roots = sorted(set(row["retained_historical_thetadata_root"] for row in frozen))
    adjusted_roots = sorted(set(root for row in frozen for root in row["adjusted_root_candidates"]))
    all_roots = sorted(set(baseline_roots) | set(adjusted_roots))
    return frozen, baseline_roots, adjusted_roots, all_roots


def acquire_roots(roots: list[str]) -> tuple[list[dict], dict[str, list[dict]]]:
    prior = load_prior_transport()
    client = prior.bootstrap_direct_clients(ROOT, 1)[0]
    session = {
        "date": DECISION_DATE,
        "session_close_et": "16:00:00",
        "observation_time_et": "15:45:00.000",
    }
    manifest = []
    response_rows: dict[str, list[dict]] = {}
    for root in roots:
        entry = {
            "root": root,
            "date": DECISION_DATE,
            "stream": "at_time_quote",
            "status": None,
            "row_count": 0,
            "path": None,
            "compressed_sha256": None,
            "uncompressed_ndjson_sha256": None,
            "error_type": None,
        }
        try:
            rows = prior.direct_request_sync(client, "at_time_quote", root, session)
            response_rows[root] = rows
            raw_path = SCRATCH / "raw/at_time_quote" / f"root={root}" / "date=2026-07-10.ndjson.zst"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            payload = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
            raw_path.write_bytes(zstd.ZstdCompressor(level=6).compress(payload))
            entry.update({
                "status": "SUCCESS",
                "row_count": len(rows),
                "path": str(raw_path),
                "compressed_sha256": sha256_file(raw_path),
                "uncompressed_ndjson_sha256": hashlib.sha256(payload).hexdigest(),
            })
        except Exception as exc:
            response_rows[root] = []
            if prior.provider_no_data_exception(exc):
                entry["status"] = "NOT_FOUND"
            else:
                entry["status"] = "OTHER_FAILURE"
            entry["error_type"] = type(exc).__name__
        manifest.append(entry)
    return manifest, response_rows


def normalized_contract(row: dict) -> tuple[str, str, str, float]:
    root = str(row.get("symbol", row.get("root", ""))).upper()
    expiration = str(row.get("expiration", row.get("expiration_date", "")))[:10]
    right = str(row.get("right", row.get("option_right", ""))).upper()
    if right == "C":
        right = "CALL"
    elif right == "P":
        right = "PUT"
    raw_strike = float(row.get("strike", row.get("strike_price")))
    strike = raw_strike / 1000.0 if raw_strike >= 10000 and raw_strike.is_integer() else raw_strike
    return root, expiration, right, round(strike, 8)


def classify(frozen: list[dict], manifest: list[dict], responses: dict[str, list[dict]]) -> list[dict]:
    statuses = {row["root"]: row["status"] for row in manifest}
    indexes = {root: set(normalized_contract(row) for row in rows) for root, rows in responses.items()}
    output = []
    for contract in frozen:
        baseline = contract["retained_historical_thetadata_root"]
        target_tail = (contract["expiration"], contract["right"], round(contract["strike"], 8))
        candidates = contract["physically_evidenced_root_candidates"]
        incomplete = [root for root in candidates if statuses.get(root) == "OTHER_FAILURE"]
        match_counts = {
            root: int((root, *target_tail) in indexes.get(root, set()))
            for root in candidates
        }
        matches = [root for root, count in match_counts.items() if count > 0]
        adjusted_matches = [root for root in matches if root != baseline]
        if incomplete:
            classification = "ROOT_QUERY_AUTHORITY_INCOMPLETE"
        elif baseline in matches and not adjusted_matches:
            classification = "BASELINE_ROOT_EXACT_CONTRACT_ONLY"
        elif baseline not in matches and len(adjusted_matches) == 1:
            classification = "ADJUSTED_ROOT_EXACT_CONTRACT_ONLY"
        elif len(matches) > 1:
            classification = "MULTIPLE_ROOTS_EXACT_CONTRACT_AMBIGUOUS"
        else:
            classification = "NO_QUERIED_ROOT_CONTAINS_EXACT_CONTRACT"
        output.append({
            **contract,
            "root_query_statuses": {root: statuses[root] for root in candidates},
            "exact_target_contract_match_counts_by_root": match_counts,
            "baseline_root_found": match_counts.get(baseline, 0) > 0,
            "adjusted_candidate_roots_found": adjusted_matches,
            "classification": classification,
            "adjusted_root_membership_proven": bool(adjusted_matches),
            "multiplier_assigned": False,
        })
    return output


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    TERMINAL.mkdir(parents=True, exist_ok=True)
    frozen, baseline_roots, adjusted_roots, all_roots = freeze_population()
    frozen_path = OUT / "frozen_residual_contracts_v100.jsonl"
    frozen_sha = write_jsonl(frozen_path, frozen)

    manifest, responses = acquire_roots(all_roots)
    manifest_path = OUT / "raw_thetadata_response_sha_manifest_v100.json"
    write_json(manifest_path, {
        "gate": GATE,
        "decision_date": DECISION_DATE,
        "transport_runner": str(PRIOR_RUNNER),
        "transport_runner_sha256": sha256_file(PRIOR_RUNNER),
        "interface": "thetadata_python_library_direct_grpc_no_terminal",
        "authentication_discovery": "THETADATA_API_KEY",
        "credential_values_persisted": False,
        "roots": manifest,
    })

    run1 = classify(frozen, manifest, responses)
    run2 = classify(frozen, manifest, responses)
    run1_sha = write_jsonl(OUT / "root_classification_run1_v100.jsonl", run1)
    run2_sha = write_jsonl(OUT / "root_classification_run2_v100.jsonl", run2)
    deterministic = run1_sha == run2_sha
    counts = defaultdict(int)
    for row in run1:
        counts[row["classification"]] += 1
    successful = sum(row["status"] == "SUCCESS" for row in manifest)
    not_found = sum(row["status"] == "NOT_FOUND" for row in manifest)
    other_failures = sum(row["status"] == "OTHER_FAILURE" for row in manifest)
    complete = counts["ROOT_QUERY_AUTHORITY_INCOMPLETE"] == 0
    decision = (
        "HISTORICAL_OPTION_ROOT_AUTHORITY_FOR_88_RESIDUAL_CONTRACTS_COMPLETE_ACCEPTED"
        if complete and deterministic
        else "HISTORICAL_OPTION_ROOT_AUTHORITY_FOR_88_RESIDUAL_CONTRACTS_INCOMPLETE"
    )
    blockers = []
    if other_failures:
        blockers.append(f"{other_failures} root queries failed without a NOT_FOUND disposition")
    if not deterministic:
        blockers.append("Classification replay was not deterministic")
    result = {
        "gate": GATE,
        "is_ready": not blockers and complete,
        "decision": decision,
        "decision_date": DECISION_DATE,
        "residual_contracts": len(frozen),
        "duplicate_residual_contract_keys": len(frozen) - len({row["contract_identifier"] for row in frozen}),
        "unique_baseline_roots": baseline_roots,
        "unique_adjusted_root_candidates": adjusted_roots,
        "total_unique_roots_queried": len(all_roots),
        "successful_root_queries": successful,
        "not_found_root_queries": not_found,
        "other_query_failures": other_failures,
        "baseline_root_exact_only_contracts": counts["BASELINE_ROOT_EXACT_CONTRACT_ONLY"],
        "adjusted_root_exact_only_contracts": counts["ADJUSTED_ROOT_EXACT_CONTRACT_ONLY"],
        "multiple_root_ambiguous_contracts": counts["MULTIPLE_ROOTS_EXACT_CONTRACT_AMBIGUOUS"],
        "no_root_exact_match_contracts": counts["NO_QUERIED_ROOT_CONTAINS_EXACT_CONTRACT"],
        "incomplete_authority_contracts": counts["ROOT_QUERY_AUTHORITY_INCOMPLETE"],
        "adjusted_root_membership_proven_contracts": sum(row["adjusted_root_membership_proven"] for row in run1),
        "distinct_occ_memos_represented": len({memo for row in frozen for memo in row["occ_memo_numbers"]}),
        "frozen_population_path": str(frozen_path),
        "frozen_population_sha256": frozen_sha,
        "raw_thetadata_response_sha_manifest": str(manifest_path),
        "raw_thetadata_response_sha_manifest_sha256": sha256_file(manifest_path),
        "classification_run1_sha256": run1_sha,
        "classification_run2_sha256": run2_sha,
        "deterministic_replay": deterministic,
        "current_alpaca_used": False,
        "multiplier_assigned": False,
        "occ_reacquisition": False,
        "product_class_authority_assigned": False,
        "strict_importer_executed": False,
        "downstream_stages_executed": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "RECONCILE_RESIDUAL_MULTIPLIER_AUTHORITY_USING_PROVEN_HISTORICAL_ROOTS"
            if not blockers and complete
            else GATE
        ),
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    result_path = OUT / "result_v100.json"
    write_json(result_path, result)

    compact = "\n".join([
        f"is_ready:                                  {result['is_ready']}",
        f"decision:                                  {decision}",
        f"gate:                                      {GATE}",
        f"residual_contracts:                        {len(frozen)}",
        f"unique_baseline_roots:                     {len(baseline_roots)}",
        f"unique_adjusted_root_candidates:           {len(adjusted_roots)}",
        f"total_unique_roots_queried:                {len(all_roots)}",
        f"successful_root_queries:                   {successful}",
        f"NOT_FOUND_root_queries:                    {not_found}",
        f"other_query_failures:                      {other_failures}",
        f"baseline_root_exact_only_contracts:        {counts['BASELINE_ROOT_EXACT_CONTRACT_ONLY']}",
        f"adjusted_root_exact_only_contracts:        {counts['ADJUSTED_ROOT_EXACT_CONTRACT_ONLY']}",
        f"multiple_root_ambiguous_contracts:         {counts['MULTIPLE_ROOTS_EXACT_CONTRACT_AMBIGUOUS']}",
        f"no_root_exact_match_contracts:             {counts['NO_QUERIED_ROOT_CONTAINS_EXACT_CONTRACT']}",
        f"incomplete_authority_contracts:            {counts['ROOT_QUERY_AUTHORITY_INCOMPLETE']}",
        f"adjusted_root_membership_proven_contracts: {result['adjusted_root_membership_proven_contracts']}",
        f"distinct_OCC_memos_represented:            {result['distinct_occ_memos_represented']}",
        f"deterministic_replay:                      {deterministic}",
        "current_Alpaca_used:                     False",
        "multiplier_assigned:                     False",
        f"blocker_count:                             {len(blockers)}",
        f"next_gate:                                 {result['next_gate']}",
    ]) + "\n"
    errors = "".join(f"BLOCKED: {item}\n" for item in blockers)
    console = "\n".join([
        GATE,
        "transport: certified v1.5.71c ThetaData Python direct gRPC; environment API-key discovery; no terminal",
        f"scope: {len(all_roots)} physically evidenced residual roots; one date; at_time_quote only; scratch output",
        "credential values not printed, logged, or persisted",
        "no Alpaca, multiplier assignment, OCC reacquisition, product classification, importer, or downstream stages",
    ]) + "\n"
    (TERMINAL / "compact_result.txt").write_text(compact, encoding="utf-8")
    (TERMINAL / "errors.txt").write_text(errors, encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(console, encoding="utf-8")
    print(compact, end="")
    return 0 if result["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
