from __future__ import annotations

import hashlib
import importlib.util
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import exchange_calendars as xcals
import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
GATE = "RECONCILE_ONLY_SAME_ROOT_HISTORICAL_MULTIPLIER_RESIDUALS_BY_PRE_EFFECTIVE_CONTRACT_EXISTENCE"
PRIOR_RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
PREVIOUS = ROOT / "artifacts/current_run/24_residual_multiplier_authority_proven_roots_v100"
CONTRACTS = PREVIOUS / "residual_contract_reconciliation_run1_v100.jsonl"
MEMOS = PREVIOUS / "native_occ_memo_root_economics_v100.jsonl"
OUT = ROOT / "artifacts/current_run/25_same_root_pre_effective_existence_v100"
SCRATCH = OUT / "scratch_authority"
TERMINAL = ROOT / "artifacts/current_run/terminal_output"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")
    return sha(path)


def load_prior():
    spec = importlib.util.spec_from_file_location("sf_v1571c_c4_same_root", PRIOR_RUNNER)
    if spec is None or spec.loader is None:
        raise RuntimeError("Certified v1.5.71c transport could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolve_boundaries(pairs: list[tuple[str, str]]) -> list[dict]:
    cal = xcals.get_calendar("XNYS")
    output = []
    for root, effective_text in pairs:
        effective = date.fromisoformat(effective_text)
        sessions = cal.sessions_in_range((effective - timedelta(days=10)).isoformat(), (effective + timedelta(days=10)).isoformat())
        labels = [session.date() for session in sessions]
        pre = max(item for item in labels if item < effective)
        post = min(item for item in labels if item >= effective)
        session_rows = {}
        for role, session_date in (("pre", pre), ("post", post)):
            label = next(session for session in sessions if session.date() == session_date)
            close = cal.session_close(label).tz_convert("America/New_York")
            session_rows[role] = {
                "date": session_date.isoformat(),
                "session_close_et": close.strftime("%H:%M:%S"),
                "observation_time_et": (close - timedelta(minutes=15)).strftime("%H:%M:%S.000"),
                "observation_policy": "SESSION_CLOSE_MINUS_15_MINUTES",
            }
        output.append({
            "baseline_root": root,
            "memo_effective_date": effective_text,
            "calendar": "XNYS",
            "pre_effective_session": session_rows["pre"],
            "post_effective_session": session_rows["post"],
        })
    return output


def acquire(boundaries: list[dict]) -> tuple[list[dict], dict[tuple[str, str, str, str], list[dict]]]:
    prior = load_prior()
    client = prior.bootstrap_direct_clients(ROOT, 1)[0]
    manifest = []
    responses = {}
    for boundary in boundaries:
        root = boundary["baseline_root"]
        effective = boundary["memo_effective_date"]
        for session_role, session_key in (("PRE_EFFECTIVE", "pre_effective_session"), ("POST_EFFECTIVE", "post_effective_session")):
            session = boundary[session_key]
            for stream in ("at_time_quote", "open_interest"):
                key = (root, effective, session_role, stream)
                entry = {
                    "baseline_root": root,
                    "memo_effective_date": effective,
                    "session_role": session_role,
                    "session_date": session["date"],
                    "stream": stream,
                    "status": None,
                    "row_count": 0,
                    "path": None,
                    "compressed_sha256": None,
                    "uncompressed_ndjson_sha256": None,
                    "error_type": None,
                }
                try:
                    rows = prior.direct_request_sync(client, stream, root, session)
                    responses[key] = rows
                    raw_path = SCRATCH / "raw" / stream / f"root={root}" / f"effective={effective}" / f"{session_role.lower()}_{session['date']}.ndjson.zst"
                    raw_path.parent.mkdir(parents=True, exist_ok=True)
                    payload = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
                    raw_path.write_bytes(zstd.ZstdCompressor(level=6).compress(payload))
                    entry.update({
                        "status": "SUCCESS",
                        "row_count": len(rows),
                        "path": str(raw_path),
                        "compressed_sha256": sha(raw_path),
                        "uncompressed_ndjson_sha256": hashlib.sha256(payload).hexdigest(),
                    })
                except Exception as exc:
                    responses[key] = []
                    entry["status"] = "NOT_FOUND" if prior.provider_no_data_exception(exc) else "OTHER_FAILURE"
                    entry["error_type"] = type(exc).__name__
                manifest.append(entry)
    return manifest, responses


def normalized_contract(row: dict) -> tuple[str, str, str, float]:
    root = str(row.get("symbol", row.get("root", ""))).upper()
    expiration = str(row.get("expiration", row.get("expiration_date", "")))[:10]
    right = str(row.get("right", row.get("option_right", ""))).upper()
    right = "CALL" if right == "C" else "PUT" if right == "P" else right
    strike = float(row.get("strike", row.get("strike_price")))
    if strike >= 10000 and strike.is_integer():
        strike /= 1000.0
    return root, expiration, right, round(strike, 8)


def relation_classification(target: tuple[str, str, str, float], root: str, effective: str, manifest_by_key: dict, indexes: dict) -> tuple[str, dict]:
    detail = {}
    incomplete = False
    present = {}
    for role in ("PRE_EFFECTIVE", "POST_EFFECTIVE"):
        role_present = False
        for stream in ("at_time_quote", "open_interest"):
            key = (root, effective, role, stream)
            status = manifest_by_key[key]["status"]
            count = int(target in indexes[key])
            detail[f"{role.lower()}_{stream}_status"] = status
            detail[f"{role.lower()}_{stream}_exact_match_count"] = count
            role_present = role_present or count > 0
            incomplete = incomplete or status == "OTHER_FAILURE"
        present[role] = role_present
    if incomplete:
        classification = "CONTRACT_EXISTENCE_AUTHORITY_INCOMPLETE"
    elif present["PRE_EFFECTIVE"]:
        classification = "EXACT_CONTRACT_PRESENT_PRE_EFFECTIVE"
    elif present["POST_EFFECTIVE"]:
        classification = "EXACT_CONTRACT_ABSENT_PRE_EFFECTIVE_PRESENT_POST_EFFECTIVE"
    else:
        classification = "EXACT_CONTRACT_ABSENT_PRE_AND_POST_EFFECTIVE"
    return classification, detail


def replay(contract_rows: list[dict], memo_by_number: dict, boundaries: list[dict], manifest: list[dict], responses: dict) -> tuple[list[dict], list[dict]]:
    manifest_by_key = {(row["baseline_root"], row["memo_effective_date"], row["session_role"], row["stream"]): row for row in manifest}
    indexes = {key: set(normalized_contract(row) for row in rows) for key, rows in responses.items()}
    relations = []
    topology = []
    for contract in contract_rows:
        baseline, expiration, right, strike_text = contract["contract_identifier"].split("|")
        target = (baseline, expiration, right, round(float(strike_text), 8))
        same_memos = [memo_by_number[number] for number, kind in contract["memo_root_transformations"].items() if kind == "SAME_ROOT_ADJUSTMENT"]
        contract_relations = []
        for memo in same_memos:
            classification, detail = relation_classification(target, baseline, memo["effective_date"], manifest_by_key, indexes)
            applicability = {
                "EXACT_CONTRACT_PRESENT_PRE_EFFECTIVE": "PREEXISTING_CONTRACT_POTENTIALLY_ADJUSTED",
                "EXACT_CONTRACT_ABSENT_PRE_EFFECTIVE_PRESENT_POST_EFFECTIVE": "SAME_ROOT_ADJUSTMENT_NOT_APPLICABLE_TO_LATER_LISTED_SERIES",
                "EXACT_CONTRACT_ABSENT_PRE_AND_POST_EFFECTIVE": "SAME_ROOT_CONTRACT_LISTING_DATE_UNRESOLVED",
                "CONTRACT_EXISTENCE_AUTHORITY_INCOMPLETE": "SAME_ROOT_EXISTENCE_AUTHORITY_INCOMPLETE",
            }[classification]
            multiplier_resolved = classification == "EXACT_CONTRACT_PRESENT_PRE_EFFECTIVE" and memo["explicit_premium_strike_multiplier"] is not None
            relation = {
                "contract_identifier": contract["contract_identifier"],
                "baseline_root": baseline,
                "memo_number": memo["memo_number"],
                "memo_effective_date": memo["effective_date"],
                "memo_source_sha256": memo["source_sha256"],
                "existence_classification": classification,
                "applicability_classification": applicability,
                "memo_economics_multiplier_resolved": multiplier_resolved,
                "resolved_multiplier": memo["explicit_premium_strike_multiplier"] if multiplier_resolved else None,
                **detail,
            }
            relations.append(relation)
            contract_relations.append(relation)
        all_nonapplicable = contract_relations and all(row["applicability_classification"] == "SAME_ROOT_ADJUSTMENT_NOT_APPLICABLE_TO_LATER_LISTED_SERIES" for row in contract_relations)
        all_complete_resolved = contract_relations and all(row["applicability_classification"] in {"SAME_ROOT_ADJUSTMENT_NOT_APPLICABLE_TO_LATER_LISTED_SERIES", "PREEXISTING_CONTRACT_POTENTIALLY_ADJUSTED"} for row in contract_relations) and any(row["memo_economics_multiplier_resolved"] for row in contract_relations)
        resolved_values = sorted(set(row["resolved_multiplier"] for row in contract_relations if row["resolved_multiplier"] is not None))
        if all_nonapplicable:
            disposition = "STANDARD_CANDIDATE_AFTER_PRE_EFFECTIVE_EXISTENCE_RECONCILIATION"
            multiplier = None
        elif all_complete_resolved and len(resolved_values) == 1:
            disposition = "RESOLVED_PREEXISTING_SAME_ROOT_ADJUSTED_CONTRACT"
            multiplier = resolved_values[0]
        else:
            disposition = "UNRESOLVED_SAME_ROOT_MULTIPLIER_AUTHORITY"
            multiplier = None
        topology.append({
            "contract_identifier": contract["contract_identifier"],
            "same_root_memo_numbers": [row["memo_number"] for row in contract_relations],
            "relation_classifications": {row["memo_number"]: row["existence_classification"] for row in contract_relations},
            "disposition": disposition,
            "resolved_multiplier": multiplier,
            "default_multiplier_applied": False,
        })
    return relations, topology


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    TERMINAL.mkdir(parents=True, exist_ok=True)
    contracts = [json.loads(line) for line in CONTRACTS.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    memo_rows = [json.loads(line) for line in MEMOS.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    memo_by_number = {row["memo_number"]: row for row in memo_rows}
    same_memo_numbers = sorted(number for number, row in memo_by_number.items() if row["root_transformation_classification"] == "SAME_ROOT_ADJUSTMENT")
    if len(contracts) != 88 or len(same_memo_numbers) != 12:
        raise RuntimeError("Accepted same-root topology invariant failed")
    pairs = sorted({(row["baseline_root"], memo_by_number[number]["effective_date"]) for row in contracts for number, kind in row["memo_root_transformations"].items() if kind == "SAME_ROOT_ADJUSTMENT"})
    boundaries = resolve_boundaries(pairs)
    boundary_path = OUT / "frozen_root_effective_date_boundaries_v100.json"
    write_json(boundary_path, {"calendar": "XNYS", "query_count": len(pairs), "boundaries": boundaries})

    manifest, responses = acquire(boundaries)
    manifest_path = OUT / "thetadata_pre_post_response_sha_manifest_v100.json"
    write_json(manifest_path, {
        "gate": GATE,
        "transport_runner": str(PRIOR_RUNNER),
        "transport_runner_sha256": sha(PRIOR_RUNNER),
        "interface": "thetadata_python_library_direct_grpc_no_terminal",
        "authentication_discovery": "THETADATA_API_KEY",
        "credential_values_persisted": False,
        "request_count": len(manifest),
        "responses": manifest,
    })

    relations1, topology1 = replay(contracts, memo_by_number, boundaries, manifest, responses)
    relations2, topology2 = replay(contracts, memo_by_number, boundaries, manifest, responses)
    relation_sha1 = write_jsonl(OUT / "contract_memo_existence_run1_v100.jsonl", relations1)
    relation_sha2 = write_jsonl(OUT / "contract_memo_existence_run2_v100.jsonl", relations2)
    topology_sha1 = write_jsonl(OUT / "recomputed_topology_run1_v100.jsonl", topology1)
    topology_sha2 = write_jsonl(OUT / "recomputed_topology_run2_v100.jsonl", topology2)
    deterministic = relation_sha1 == relation_sha2 and topology_sha1 == topology_sha2
    relation_counts = Counter(row["existence_classification"] for row in relations1)
    applicability_counts = Counter(row["applicability_classification"] for row in relations1)
    topology_counts = Counter(row["disposition"] for row in topology1)
    standard_total = 1669 + topology_counts["STANDARD_CANDIDATE_AFTER_PRE_EFFECTIVE_EXISTENCE_RECONCILIATION"]
    resolved_total = topology_counts["RESOLVED_PREEXISTING_SAME_ROOT_ADJUSTED_CONTRACT"]
    unresolved_total = topology_counts["UNRESOLVED_SAME_ROOT_MULTIPLIER_AUTHORITY"]
    multiplier_distribution = Counter(str(row["resolved_multiplier"]) for row in topology1 if row["resolved_multiplier"] is not None)
    other_failures = sum(row["status"] == "OTHER_FAILURE" for row in manifest)
    blockers = []
    if standard_total + resolved_total + unresolved_total != 1757:
        blockers.append("Population conservation invariant failed")
    if len({row["contract_identifier"] for row in topology1}) != 88:
        blockers.append("Duplicate contract keys found")
    if other_failures:
        blockers.append(f"{other_failures} ThetaData requests failed without authoritative disposition")
    if not deterministic:
        blockers.append("Deterministic replay failed")
    result = {
        "gate": GATE,
        "is_ready": not blockers,
        "decision": "SAME_ROOT_HISTORICAL_MULTIPLIER_RESIDUALS_PRE_EFFECTIVE_EXISTENCE_RECONCILED" if not blockers else "SAME_ROOT_PRE_EFFECTIVE_EXISTENCE_AUTHORITY_INCOMPLETE",
        "prior_same_root_residuals": 88,
        "unique_same_root_memo_count": len(same_memo_numbers),
        "minimal_root_effective_date_query_count": len(pairs),
        "thetadata_historical_requests_executed": len(manifest),
        "exact_contract_present_pre_effective_count": relation_counts["EXACT_CONTRACT_PRESENT_PRE_EFFECTIVE"],
        "absent_pre_present_post_count": relation_counts["EXACT_CONTRACT_ABSENT_PRE_EFFECTIVE_PRESENT_POST_EFFECTIVE"],
        "absent_pre_and_post_count": relation_counts["EXACT_CONTRACT_ABSENT_PRE_AND_POST_EFFECTIVE"],
        "incomplete_existence_count": relation_counts["CONTRACT_EXISTENCE_AUTHORITY_INCOMPLETE"],
        "same_root_adjustment_non_applicable_contracts": topology_counts["STANDARD_CANDIDATE_AFTER_PRE_EFFECTIVE_EXISTENCE_RECONCILIATION"],
        "same_root_adjustment_non_applicable_relationships": applicability_counts["SAME_ROOT_ADJUSTMENT_NOT_APPLICABLE_TO_LATER_LISTED_SERIES"],
        "preexisting_potentially_adjusted_contract_relationships": applicability_counts["PREEXISTING_CONTRACT_POTENTIALLY_ADJUSTED"],
        "memo_economics_multiplier_resolved_contracts": resolved_total,
        "resulting_standard_candidate_total": standard_total,
        "remaining_multiplier_residuals": unresolved_total,
        "resolved_adjusted_contracts": resolved_total,
        "explicit_multiplier_distribution_resolved_adjusted_contracts": dict(multiplier_distribution),
        "new_thetadata_response_sha_manifest": str(manifest_path),
        "new_thetadata_response_sha_manifest_sha256": sha(manifest_path),
        "boundary_manifest": str(boundary_path),
        "boundary_manifest_sha256": sha(boundary_path),
        "contract_memo_existence_run1_sha256": relation_sha1,
        "contract_memo_existence_run2_sha256": relation_sha2,
        "topology_run1_sha256": topology_sha1,
        "topology_run2_sha256": topology_sha2,
        "current_alpaca_used": False,
        "default_multiplier_applied": False,
        "occ_reacquisition": False,
        "product_class_assigned": False,
        "strict_multiplier_importer_executed": False,
        "valuation_or_downstream_stages_executed": False,
        "deterministic_replay": deterministic,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": "RECONCILE_ONLY_UNRESOLVED_SAME_ROOT_CONTRACT_LISTING_DATE_AND_XRT_EXISTENCE_AUTHORITY" if unresolved_total else "BIND_HISTORICAL_STANDARD_OPTION_PRODUCT_SCOPE_FOR_1757_CONTRACTS",
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(OUT / "result_v100.json", result)
    compact = "\n".join([
        f"is_ready:                                      {result['is_ready']}",
        f"decision:                                      {result['decision']}",
        f"gate:                                          {GATE}",
        "prior_same_root_residuals:                    88",
        f"unique_same_root_memo_count:                   {len(same_memo_numbers)}",
        f"minimal_root_effective_date_query_count:       {len(pairs)}",
        f"ThetaData_historical_requests_executed:        {len(manifest)}",
        f"exact_contract_present_pre_effective_count:    {relation_counts['EXACT_CONTRACT_PRESENT_PRE_EFFECTIVE']}",
        f"absent_pre_present_post_count:                 {relation_counts['EXACT_CONTRACT_ABSENT_PRE_EFFECTIVE_PRESENT_POST_EFFECTIVE']}",
        f"absent_pre_and_post_count:                     {relation_counts['EXACT_CONTRACT_ABSENT_PRE_AND_POST_EFFECTIVE']}",
        f"incomplete_existence_count:                    {relation_counts['CONTRACT_EXISTENCE_AUTHORITY_INCOMPLETE']}",
        f"same_root_adjustment_non_applicable_contracts: {result['same_root_adjustment_non_applicable_contracts']}",
        f"preexisting_potentially_adjusted_relationships: {result['preexisting_potentially_adjusted_contract_relationships']}",
        f"memo_economics_multiplier_resolved_contracts:  {resolved_total}",
        f"resulting_standard_candidate_total:            {standard_total}",
        f"remaining_multiplier_residuals:                {unresolved_total}",
        f"resolved_multiplier_distribution:              {dict(multiplier_distribution)}",
        "current_Alpaca_used:                          False",
        "default_multiplier_applied:                   False",
        f"deterministic_replay:                          {deterministic}",
        f"blocker_count:                                 {len(blockers)}",
        f"next_gate:                                     {result['next_gate']}",
    ]) + "\n"
    (TERMINAL / "compact_result.txt").write_text(compact, encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("".join(f"BLOCKED: {item}\n" for item in blockers), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(
        GATE + "\ncertified v1.5.71c direct gRPC; XNYS pre/post boundaries; scratch only\n"
        "no OCC acquisition, Alpaca, default multiplier, product class, importer, valuation, or downstream stages\n",
        encoding="utf-8",
    )
    print(compact, end="")
    return 0 if result["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
