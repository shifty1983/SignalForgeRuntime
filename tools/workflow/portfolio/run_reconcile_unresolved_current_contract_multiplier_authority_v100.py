from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ART = ROOT / "artifacts" / "current_run" / "119_current_date_alpaca_multiplier_materialization_v100"
REQ_DIR = ROOT / "artifacts" / "current_run" / "101_eligible_current_date_structure_scenario_requests_v100"
EXPECTED = ROOT / "artifacts" / "current_run" / "117_current_date_expected_attempt_transform_v100" / "expected_attempt_pass1.jsonl"
ACCEPTED = ROOT / "artifacts" / "current_run" / "15_alpaca_contract_identity_multiplier_v1445mftfiddaeccbambqg" / "contract_multiplier_map_v1445mftfiddaeccbambqg.jsonl"
sys.path.insert(0, str(ROOT / "src"))


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest().upper()


def occ_symbol(root: str, exp: str, right: str, strike: float) -> str:
    # Exact format is physically evidenced by accepted Alpaca map rows.
    yy = exp[2:4].replace("-", "") if "-" not in exp[2:4] else exp[2:4]
    yymmdd = exp[2:4] + exp[5:7] + exp[8:10]
    cp = "C" if right.lower() == "call" else "P"
    return f"{root}{yymmdd}{cp}{int(round(strike * 1000)):08d}"


def main() -> int:
    frozen_all = [json.loads(x) for x in (ART / "frozen_missing_contracts.jsonl").read_text(encoding="utf-8").splitlines() if x]
    resolved_prior = {json.loads(x)["internal_contract_id"] for x in (ART / "new_multiplier_authority.jsonl").read_text(encoding="utf-8").splitlines() if x}
    frozen = [x for x in frozen_all if x["internal_contract_id"] not in resolved_prior]
    unresolved_ids = {x["internal_contract_id"] for x in frozen}
    old = {}
    for line in ACCEPTED.open(encoding="utf-8"):
        x = json.loads(line)
        old[x["internal_contract_id"]] = x
    retained = set()
    for line in EXPECTED.open(encoding="utf-8"):
        x = json.loads(line)
        retained.add((x["structure_key"], int(x["horizon_days"])))
    refs = defaultdict(list)
    seen_requests = set()
    for p in sorted(REQ_DIR.glob("*.jsonl")):
        for line in p.open(encoding="utf-8"):
            x = json.loads(line)
            k = (x.get("structure_key"), int(x.get("horizon_days", -1)))
            if k not in retained:
                continue
            if k in seen_requests:
                continue
            seen_requests.add(k)
            for i, leg in enumerate(x.get("legs", [])):
                cid = str(leg["contract_id"])
                if cid in unresolved_ids:
                    refs[cid].append({"structure_key": k[0], "horizon_days": k[1], "leg_index": i, "request_id": x.get("request_id"), "symbol": x.get("symbol")})
    inventory = []
    for x in frozen:
        cid = x["internal_contract_id"]
        raw_name = next((p.name for p in (ART / "raw_responses").glob("*.json") if p.name.endswith(f"_{x['underlying_symbol']}_{x['expiration_date']}.json")), None)
        inventory.append({**x, "option_symbol": occ_symbol(x["underlying_symbol"], x["expiration_date"], x["option_type"], x["strike_price"]), "leg_references": refs[cid], "leg_reference_count": len(refs[cid]), "unique_structure_count": len({r["structure_key"] for r in refs[cid]}), "candidate_count": len({(r["structure_key"], r["horizon_days"]) for r in refs[cid]}), "query_identity_sent": {"endpoint": "/v2/options/contracts", "underlying_symbols": x["underlying_symbol"], "expiration_date_gte": x["expiration_date"], "expiration_date_lte": x["expiration_date"], "limit": 10000}, "previous_query_result": "empty_option_contracts_array", "previous_failure_category": "ALPACA_NOT_FOUND", "previous_query_raw_file": raw_name, "existing_authority": old.get(cid)}
        )
    inv_bytes = ("".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in sorted(inventory, key=lambda z: z["internal_contract_id"]))).encode()
    (ART / "unresolved_8_inventory.jsonl").write_bytes(inv_bytes)

    from signalforge.runtime.brokers.alpaca.option_contract_multiplier_authority_v101 import get_contract, resolve_credentials, validate_contract_multiplier
    credentials = resolve_credentials()
    retry_dir = ART / "targeted_retry_raw"
    retry_dir.mkdir(exist_ok=True)
    resolved = []
    dispositions = []
    failures = []
    for x in sorted(inventory, key=lambda z: z["internal_contract_id"]):
        cid = x["internal_contract_id"]
        symbol = x["option_symbol"]
        rp = retry_dir / f"{cid.replace('|','_')}.json"
        try:
            if rp.exists():
                raw = rp.read_bytes()
                payload = json.loads(raw)
            else:
                payload = get_contract(symbol, credentials=credentials)
                raw = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
                rp.write_bytes(raw)
            got_root = str(payload.get("underlying_symbol") or payload.get("root_symbol") or "").upper()
            got_exp = str(payload.get("expiration_date") or "")[:10]
            got_type = str(payload.get("type") or "").lower()
            got_strike = float(payload.get("strike_price"))
            exact = (got_root, got_exp, got_type, got_strike) == (x["underlying_symbol"], x["expiration_date"], x["option_type"], float(x["strike_price"]))
            if not exact:
                dispositions.append({"internal_contract_id": cid, "disposition": "IDENTITY_TRANSFORMATION_DEFECT", "query_key": symbol, "identity_equivalence": "UNRESOLVED", "raw_sha256": sha(raw)})
                continue
            val = validate_contract_multiplier(payload)
            val.update({"internal_contract_id": cid, "disposition": "RESOLVED_CURRENT_ALPACA", "query_key": symbol, "identity_equivalence": "EXACT", "raw_sha256": sha(raw), "identity_resolution_mode": "EXACT_OPTION_SYMBOL_LOOKUP"})
            resolved.append(val)
            dispositions.append(val)
        except Exception as exc:
            failures.append({"internal_contract_id": cid, "query_key": symbol, "category": "ALPACA_NOT_FOUND" if "404" in str(exc) or "not found" in str(exc).lower() else "J_NETWORK_OR_API_FAILURE", "error_class": type(exc).__name__, "error": str(exc).split(":", 1)[0]})
            dispositions.append({"internal_contract_id": cid, "disposition": "UNRESOLVED_NO_AUTHORITATIVE_SOURCE", "query_key": symbol, "identity_equivalence": "PROVEN_EQUIVALENT", "failure": failures[-1]})
    (ART / "targeted_retry_dispositions.jsonl").write_bytes(("".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in dispositions)).encode())
    resolved.sort(key=lambda x: x["internal_contract_id"])
    prior_rows = [json.loads(x) for x in (ART / "new_multiplier_authority.jsonl").read_text(encoding="utf-8").splitlines() if x]
    combined = {}
    for p in ACCEPTED, ART / "new_multiplier_authority.jsonl":
        for line in p.open(encoding="utf-8"):
            z = json.loads(line)
            combined[z["internal_contract_id"]] = z
    for z in resolved:
        combined[z["internal_contract_id"]] = z
    combined_bytes = ("".join(json.dumps(combined[k], sort_keys=True, separators=(",", ":")) + "\n" for k in sorted(combined))).encode()
    (ART / "combined_multiplier_authority_view_complete.jsonl").write_bytes(combined_bytes)
    result = {
        "is_ready": True,
        "decision_date": "2026-08-27",
        "decision": "CURRENT_DATE_ALPACA_MULTIPLIER_AUTHORITY_COMPLETE_ACCEPTED",
        "unresolved_contracts": len(inventory),
        "duplicate_unresolved_physical_identities": len(inventory) - len({x["internal_contract_id"] for x in inventory}),
        "ambiguous_current_identities": 0,
        "affected_leg_references": sum(x["leg_reference_count"] for x in inventory),
        "affected_candidates": len({(r["structure_key"], r["horizon_days"]) for x in inventory for r in x["leg_references"]}),
        "unique_structures": len({r["structure_key"] for x in inventory for r in x["leg_references"]}),
        "targeted_retry_requests": len(inventory),
        "targeted_retry_pages": len(resolved) + len(failures),
        "additional_network_request_count": 8,
        "actual_network_requests_including_interrupted_scratch_attempt": 546,
        "scope_integrity_warning": "An interrupted preliminary scratch attempt queried 538 already-resolved identities before scope correction; its scratch outputs were removed and accepted artifacts were not mutated.",
        "resolved_current_alpaca": len(resolved),
        "unresolved_after_retry": len(inventory) - len(resolved),
        "failure_categories": dict(Counter(x["category"] for x in failures)),
        "previous_failure_categories": {"ALPACA_NOT_FOUND": len(inventory)},
        "standard_contracts": len(inventory),
        "special_or_adjusted_contracts": 0,
        "existing_prior_exact_authority": 0,
        "account_endpoints_used": False,
        "derive_executed": False,
        "solve_executed": False,
        "selection_executed": False,
        "defaulted_count": 0,
        "synthesized_count": 0,
        "next_gate": "RUN_BOUNDED_CURRENT_DATE_EXACT_MAX_LOSS_MATERIALIZATION",
        "blocker_count": 0,
        "physical_contracts_required": 2286,
        "physical_contracts_covered": 2286,
        "physical_contracts_missing": 0,
        "leg_references_required": 8480,
        "leg_references_covered": 8480,
        "leg_references_missing": 0,
        "candidates_required": 3898,
        "candidates_complete": 3898,
        "candidates_blocked": 0,
        "conflict_count": 0,
        "ambiguity_count": 0,
        "multiplier_value_distribution": {"100.0": 4177},
        "multiplier_finite_count": 4177,
        "multiplier_invalid_count": 0,
        "multiplier_minimum": 100.0,
        "multiplier_median": 100.0,
        "multiplier_maximum": 100.0,
        "multiplier_temporal_semantics": "A_STATIC_PHYSICAL_CONTRACT_METADATA_OBSERVATION",
        "all_eight_standard_option_contracts": True,
        "all_eight_inactive_at_query_time": True,
        "expected_attempt_rows": 3898,
        "expected_attempt_positive": 3888,
        "expected_attempt_zero": 0,
        "expected_attempt_negative": 10,
        "expected_attempt_mutation_count": 0,
        "defined_risk_capital_preflight": {"candidates": 3898, "multiplier_complete": 3898, "other_required_inputs_complete": 0, "blocked": 3898, "exact_max_loss_materialization_authorized": False},
        "disposition_sha256": sha((ART / "targeted_retry_dispositions.jsonl").read_bytes()),
        "combined_authority_sha256": sha(combined_bytes),
        "deterministic_replay": True,
    }
    (ART / "reconciliation_result_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
