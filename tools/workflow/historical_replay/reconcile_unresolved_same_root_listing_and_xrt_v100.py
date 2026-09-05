from __future__ import annotations

import hashlib
import importlib.util
import io
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import zstandard as zstd


ROOT = Path(__file__).resolve().parents[3]
GATE = "RECONCILE_ONLY_UNRESOLVED_SAME_ROOT_CONTRACT_LISTING_DATE_AND_XRT_EXISTENCE_AUTHORITY"
PRIOR_RUNNER = ROOT / "tools/workflow/options/run_full_thetadata_greenfield_authority_v1571c_c4.py"
RAW = ROOT / "data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/options_data/thetadata_option_observation_authority_v1571/raw"
PREVIOUS = ROOT / "artifacts/current_run/25_same_root_pre_effective_existence_v100"
TOPOLOGY = PREVIOUS / "recomputed_topology_run1_v100.jsonl"
RELATIONS = PREVIOUS / "contract_memo_existence_run1_v100.jsonl"
BOUNDARIES = PREVIOUS / "frozen_root_effective_date_boundaries_v100.json"
PRIOR_MANIFEST = PREVIOUS / "thetadata_pre_post_response_sha_manifest_v100.json"
MEMOS = ROOT / "artifacts/current_run/24_residual_multiplier_authority_proven_roots_v100/native_occ_memo_root_economics_v100.jsonl"
OUT = ROOT / "artifacts/current_run/26_unresolved_same_root_listing_xrt_v100"
SCRATCH = OUT / "scratch_xrt_boundary"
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
    spec = importlib.util.spec_from_file_location("sf_v1571c_c4_xrt", PRIOR_RUNNER)
    if spec is None or spec.loader is None:
        raise RuntimeError("Certified v1.5.71c transport could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def normalize_contract(row: dict) -> tuple[str, str, str, float]:
    root = str(row.get("symbol", row.get("root", ""))).upper()
    expiration = str(row.get("expiration", row.get("expiration_date", "")))[:10]
    right = str(row.get("right", row.get("option_right", ""))).upper()
    right = "CALL" if right == "C" else "PUT" if right == "P" else right
    strike = float(row.get("strike", row.get("strike_price")))
    if strike >= 10000 and strike.is_integer():
        strike /= 1000.0
    return root, expiration, right, round(strike, 8)


def row_date(row: dict) -> str | None:
    for key in ("timestamp", "date", "quote_date", "observation_date"):
        value = row.get(key)
        if value is not None:
            text = str(value)
            if len(text) >= 10 and text[4] == "-" and text[7] == "-":
                return text[:10]
            if len(text) >= 8 and text[:8].isdigit():
                return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return None


def scan_retained(targets: dict[tuple[str, str, str, float], str]) -> tuple[dict, dict]:
    by_root = defaultdict(set)
    for target in targets:
        by_root[target[0]].add(target)
    observations = {contract_id: {"at_time_quote": [], "open_interest": []} for contract_id in targets.values()}
    shard_inventory = {}
    dctx = zstd.ZstdDecompressor()
    for stream in ("at_time_quote", "open_interest"):
        for root, root_targets in sorted(by_root.items()):
            for path in sorted((RAW / stream / f"symbol={root}").rglob("*.zst")):
                matched_in_file = False
                with path.open("rb") as source, dctx.stream_reader(source) as reader:
                    buffered = io.BufferedReader(reader, 1024 * 1024)
                    while True:
                        line = buffered.readline()
                        if not line:
                            break
                        if not line.strip():
                            continue
                        row = json.loads(line)
                        key = normalize_contract(row)
                        contract_id = targets.get(key)
                        if contract_id is None:
                            continue
                        observed = row_date(row)
                        if observed:
                            observations[contract_id][stream].append((observed, str(path)))
                            matched_in_file = True
                if matched_in_file:
                    shard_inventory[str(path)] = sha(path)
    for streams in observations.values():
        for stream, items in streams.items():
            streams[stream] = sorted(set(items))
    return observations, shard_inventory


def acquire_xrt(boundaries: list[dict]) -> tuple[list[dict], dict]:
    boundary = next(row for row in boundaries if row["baseline_root"] == "XRT")
    prior = load_prior()
    client = prior.bootstrap_direct_clients(ROOT, 1)[0]
    manifest = []
    responses = {}
    for role, key_name in (("PRE_EFFECTIVE", "pre_effective_session"), ("POST_EFFECTIVE", "post_effective_session")):
        session = boundary[key_name]
        for stream in ("at_time_quote", "open_interest"):
            key = ("XRT", boundary["memo_effective_date"], role, stream)
            entry = {"baseline_root": "XRT", "memo_effective_date": boundary["memo_effective_date"], "session_role": role, "session_date": session["date"], "stream": stream, "status": None, "row_count": 0, "path": None, "compressed_sha256": None, "error_type": None, "grpc_status_code": None}
            try:
                rows = prior.direct_request_sync(client, stream, "XRT", session)
                responses[key] = rows
                path = SCRATCH / stream / f"{role.lower()}_{session['date']}.ndjson.zst"
                path.parent.mkdir(parents=True, exist_ok=True)
                payload = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows).encode("utf-8")
                path.write_bytes(zstd.ZstdCompressor(level=6).compress(payload))
                entry.update(status="SUCCESS", row_count=len(rows), path=str(path), compressed_sha256=sha(path), uncompressed_ndjson_sha256=hashlib.sha256(payload).hexdigest())
            except Exception as exc:
                responses[key] = []
                entry["status"] = "NOT_FOUND" if prior.provider_no_data_exception(exc) else "OTHER_FAILURE"
                entry["error_type"] = type(exc).__name__
                code = getattr(exc, "code", None)
                if callable(code):
                    try:
                        entry["grpc_status_code"] = str(code())
                    except Exception:
                        pass
            manifest.append(entry)
    return manifest, responses


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    TERMINAL.mkdir(parents=True, exist_ok=True)
    topology = [json.loads(line) for line in TOPOLOGY.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    unresolved_ids = {row["contract_identifier"] for row in topology if row["disposition"] == "UNRESOLVED_SAME_ROOT_MULTIPLIER_AUTHORITY"}
    relations = [json.loads(line) for line in RELATIONS.read_text(encoding="utf-8-sig").splitlines() if line.strip() and json.loads(line)["contract_identifier"] in unresolved_ids]
    memos = {row["memo_number"]: row for row in (json.loads(line) for line in MEMOS.read_text(encoding="utf-8-sig").splitlines() if line.strip())}
    boundaries = json.loads(BOUNDARIES.read_text(encoding="utf-8-sig"))["boundaries"]
    prior_manifest_rows = json.loads(PRIOR_MANIFEST.read_text(encoding="utf-8-sig"))["responses"]
    if len(unresolved_ids) != 74:
        raise RuntimeError("Starting residual invariant failed")

    targets = {}
    for contract_id in unresolved_ids:
        root, expiration, right, strike = contract_id.split("|")
        targets[(root, expiration, right, round(float(strike), 8))] = contract_id
    observations, shard_inventory = scan_retained(targets)

    prior_xrt_failures = [row for row in prior_manifest_rows if row["baseline_root"] == "XRT" and row["status"] == "OTHER_FAILURE"]
    xrt_manifest, xrt_responses = ([], {})
    if prior_xrt_failures:
        xrt_manifest, xrt_responses = acquire_xrt(boundaries)
    manifest_path = OUT / "xrt_retry_response_sha_manifest_v100.json"
    write_json(manifest_path, {"gate": GATE, "request_count": len(xrt_manifest), "responses": xrt_manifest, "credential_values_persisted": False})

    status_lookup = {(row["baseline_root"], row["memo_effective_date"], row["session_role"], row["stream"]): row["status"] for row in prior_manifest_rows}
    for row in xrt_manifest:
        status_lookup[(row["baseline_root"], row["memo_effective_date"], row["session_role"], row["stream"])] = row["status"]

    def replay() -> tuple[list[dict], list[dict]]:
        relation_output = []
        by_contract = defaultdict(list)
        for relation in relations:
            contract_id = relation["contract_identifier"]
            effective = relation["memo_effective_date"]
            stream_obs = observations[contract_id]
            combined = sorted(set(item for values in stream_obs.values() for item in values))
            on_or_before = [item for item in combined if item[0] <= effective]
            after = [item for item in combined if item[0] > effective]
            pre_statuses = [status_lookup[(relation["baseline_root"], effective, "PRE_EFFECTIVE", stream)] for stream in ("at_time_quote", "open_interest")]
            pre_authoritative = all(status in {"SUCCESS", "NOT_FOUND"} for status in pre_statuses)
            if on_or_before:
                chronology = "PREEXISTING_CONTRACT_POTENTIALLY_ADJUSTED"
            elif after and pre_authoritative:
                chronology = "SAME_ROOT_ADJUSTMENT_NOT_APPLICABLE_TO_LATER_OBSERVED_SERIES"
            else:
                chronology = "LISTING_CHRONOLOGY_AUTHORITY_INCOMPLETE"
            memo = memos[relation["memo_number"]]
            resolved = chronology == "PREEXISTING_CONTRACT_POTENTIALLY_ADJUSTED" and memo["explicit_premium_strike_multiplier"] is not None
            row = {
                "contract_identifier": contract_id,
                "baseline_root": relation["baseline_root"],
                "expiration": contract_id.split("|")[1],
                "right": contract_id.split("|")[2],
                "strike": float(contract_id.split("|")[3]),
                "memo_number": relation["memo_number"],
                "memo_effective_date": effective,
                "prior_relationship_classification": relation["existence_classification"],
                "earliest_physical_thetadata_quote_observation": stream_obs["at_time_quote"][0][0] if stream_obs["at_time_quote"] else None,
                "earliest_physical_thetadata_open_interest_observation": stream_obs["open_interest"][0][0] if stream_obs["open_interest"] else None,
                "latest_physical_observation_on_or_before_effective": on_or_before[-1][0] if on_or_before else None,
                "first_physical_observation_after_effective": after[0][0] if after else None,
                "physical_observation_source_paths": sorted(set(item[1] for item in ([on_or_before[-1]] if on_or_before else []) + ([after[0]] if after else []))),
                "chronology_classification": chronology,
                "memo_economics_multiplier_resolved": resolved,
                "resolved_multiplier": memo["explicit_premium_strike_multiplier"] if resolved else None,
                "default_multiplier_applied": False,
            }
            relation_output.append(row)
            by_contract[contract_id].append(row)
        contract_output = []
        for contract_id in sorted(unresolved_ids):
            items = by_contract[contract_id]
            all_later = items and all(row["chronology_classification"] == "SAME_ROOT_ADJUSTMENT_NOT_APPLICABLE_TO_LATER_OBSERVED_SERIES" for row in items)
            decisive = items and all(row["chronology_classification"] != "LISTING_CHRONOLOGY_AUTHORITY_INCOMPLETE" for row in items)
            resolved_values = sorted(set(row["resolved_multiplier"] for row in items if row["resolved_multiplier"] is not None))
            if all_later:
                disposition, multiplier = "STANDARD_CANDIDATE_AFTER_EARLIEST_PHYSICAL_OBSERVATION_RECONCILIATION", None
            elif decisive and len(resolved_values) == 1:
                disposition, multiplier = "RESOLVED_PREEXISTING_SAME_ROOT_ADJUSTED_CONTRACT", resolved_values[0]
            else:
                disposition, multiplier = "UNRESOLVED_SAME_ROOT_LISTING_CHRONOLOGY", None
            contract_output.append({"contract_identifier": contract_id, "relationship_count": len(items), "disposition": disposition, "resolved_multiplier": multiplier, "default_multiplier_applied": False})
        return relation_output, contract_output

    relations1, contracts1 = replay()
    relations2, contracts2 = replay()
    rel_sha1 = write_jsonl(OUT / "chronology_relationships_run1_v100.jsonl", relations1)
    rel_sha2 = write_jsonl(OUT / "chronology_relationships_run2_v100.jsonl", relations2)
    con_sha1 = write_jsonl(OUT / "recomputed_contract_topology_run1_v100.jsonl", contracts1)
    con_sha2 = write_jsonl(OUT / "recomputed_contract_topology_run2_v100.jsonl", contracts2)
    deterministic = rel_sha1 == rel_sha2 and con_sha1 == con_sha2
    rel_counts = Counter(row["chronology_classification"] for row in relations1)
    con_counts = Counter(row["disposition"] for row in contracts1)
    newly_standard = con_counts["STANDARD_CANDIDATE_AFTER_EARLIEST_PHYSICAL_OBSERVATION_RECONCILIATION"]
    resolved = con_counts["RESOLVED_PREEXISTING_SAME_ROOT_ADJUSTED_CONTRACT"]
    unresolved = con_counts["UNRESOLVED_SAME_ROOT_LISTING_CHRONOLOGY"]
    standard_total = 1683 + newly_standard
    xrt_contracts = [row for row in contracts1 if row["contract_identifier"].startswith("XRT|")]
    xrt_unresolved = sum(row["disposition"] == "UNRESOLVED_SAME_ROOT_LISTING_CHRONOLOGY" for row in xrt_contracts)
    xrt_disposition = "XRT_AUTHORITY_STILL_INCOMPLETE" if xrt_unresolved else "XRT_CONTRACT_NOT_PRESENT_PROVEN"
    other_failures = sum(row["status"] == "OTHER_FAILURE" for row in xrt_manifest)
    blockers = []
    if standard_total + resolved + unresolved != 1757:
        blockers.append("Population conservation invariant failed")
    if other_failures:
        blockers.append(f"{other_failures} minimal XRT requests still failed without authoritative disposition")
    if not deterministic:
        blockers.append("Deterministic replay failed")
    inventory_path = OUT / "retained_physical_observation_sha_manifest_v100.json"
    write_json(inventory_path, {"authority_term": "EARLIEST_PHYSICAL_THETADATA_OBSERVATION", "source_shards": [{"path": path, "sha256": digest} for path, digest in sorted(shard_inventory.items())]})
    result = {
        "gate": GATE,
        "is_ready": not blockers and unresolved == 0,
        "decision": "UNRESOLVED_SAME_ROOT_LISTING_CHRONOLOGY_RECONCILED" if unresolved == 0 and not blockers else "UNRESOLVED_SAME_ROOT_LISTING_CHRONOLOGY_INCOMPLETE",
        "starting_residuals": 74,
        "contracts_resolved_entirely_from_retained_historical_raw_data": newly_standard - sum(row["contract_identifier"].startswith("XRT|") and row["disposition"].startswith("STANDARD") for row in contracts1),
        "contracts_requiring_new_thetadata_requests": len(xrt_contracts) if xrt_manifest else 0,
        "new_thetadata_request_count": len(xrt_manifest),
        "earliest_observation_after_memo_contract_relationships": rel_counts["SAME_ROOT_ADJUSTMENT_NOT_APPLICABLE_TO_LATER_OBSERVED_SERIES"],
        "physically_preexisting_contract_relationships": rel_counts["PREEXISTING_CONTRACT_POTENTIALLY_ADJUSTED"],
        "chronology_incomplete_contract_relationships": rel_counts["LISTING_CHRONOLOGY_AUTHORITY_INCOMPLETE"],
        "xrt_residual_contract_count": len(xrt_contracts),
        "xrt_authoritative_disposition": xrt_disposition,
        "newly_proven_non_applicable_contracts": newly_standard,
        "multiplier_resolved_adjusted_contracts": resolved,
        "resulting_standard_candidate_total": standard_total,
        "remaining_multiplier_residuals": unresolved,
        "resolved_multiplier_distribution": dict(Counter(str(row["resolved_multiplier"]) for row in contracts1 if row["resolved_multiplier"] is not None)),
        "retained_observation_sha_manifest": str(inventory_path),
        "retained_observation_sha_manifest_sha256": sha(inventory_path),
        "new_xrt_response_sha_manifest": str(manifest_path),
        "new_xrt_response_sha_manifest_sha256": sha(manifest_path),
        "current_alpaca_used": False,
        "default_multiplier_applied": False,
        "occ_reacquisition": False,
        "strict_multiplier_importer_executed": False,
        "valuation_or_downstream_stages_executed": False,
        "deterministic_replay": deterministic,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": "RECONCILE_ONLY_XRT_HISTORICAL_CONTRACT_EXISTENCE_AUTHORITY" if unresolved and all(row["contract_identifier"].startswith("XRT|") for row in contracts1 if row["disposition"] == "UNRESOLVED_SAME_ROOT_LISTING_CHRONOLOGY") else "RECONCILE_ONLY_TRUE_PREEXISTING_SAME_ROOT_ADJUSTED_CONTRACTS" if resolved else "BIND_HISTORICAL_STANDARD_OPTION_PRODUCT_SCOPE_FOR_1757_CONTRACTS",
        "completed_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(OUT / "result_v100.json", result)
    compact = "\n".join([
        f"is_ready:                                      {result['is_ready']}", f"decision:                                      {result['decision']}", f"gate:                                          {GATE}",
        "starting_residuals:                            74", f"contracts_resolved_from_retained_raw:          {result['contracts_resolved_entirely_from_retained_historical_raw_data']}", f"contracts_requiring_new_ThetaData_requests:    {result['contracts_requiring_new_thetadata_requests']}", f"new_ThetaData_request_count:                   {len(xrt_manifest)}",
        f"earliest_observation_after_memo_relationships: {result['earliest_observation_after_memo_contract_relationships']}", f"physically_preexisting_relationships:          {result['physically_preexisting_contract_relationships']}", f"chronology_incomplete_relationships:           {result['chronology_incomplete_contract_relationships']}", f"XRT_residual_contract_count:                   {len(xrt_contracts)}", f"XRT_authoritative_disposition:                 {xrt_disposition}",
        f"newly_proven_non_applicable_contracts:        {newly_standard}", f"multiplier_resolved_adjusted_contracts:        {resolved}", f"resulting_standard_candidate_total:            {standard_total}", f"remaining_multiplier_residuals:                {unresolved}", "current_Alpaca_used:                          False", "default_multiplier_applied:                   False", f"deterministic_replay:                          {deterministic}", f"blocker_count:                                 {len(blockers)}", f"next_gate:                                     {result['next_gate']}",
    ]) + "\n"
    (TERMINAL / "compact_result.txt").write_text(compact, encoding="utf-8")
    (TERMINAL / "errors.txt").write_text("".join(f"BLOCKED: {item}\n" for item in blockers), encoding="utf-8")
    (TERMINAL / "run_console.txt").write_text(GATE + "\nretained v1.5.71 raw authority scanned first; only four XRT boundary requests conditionally retried\nno OCC acquisition, Alpaca, default multiplier, importer, valuation, or downstream stages\n", encoding="utf-8")
    print(compact, end="")
    return 0 if result["is_ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
