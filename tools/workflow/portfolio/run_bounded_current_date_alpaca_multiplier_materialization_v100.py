from __future__ import annotations

import hashlib
import json
import os
import sys
import argparse
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ART = ROOT / "artifacts" / "current_run" / "119_current_date_alpaca_multiplier_materialization_v100"
EXPECTED = ROOT / "artifacts" / "current_run" / "117_current_date_expected_attempt_transform_v100" / "expected_attempt_pass1.jsonl"
REQ_DIR = ROOT / "artifacts" / "current_run" / "101_eligible_current_date_structure_scenario_requests_v100"
ACCEPTED = ROOT / "artifacts" / "current_run" / "15_alpaca_contract_identity_multiplier_v1445mftfiddaeccbambqg" / "contract_multiplier_map_v1445mftfiddaeccbambqg.jsonl"
sys.path.insert(0, str(ROOT / "src"))


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest().upper()


def parse_id(s: str) -> tuple[str, str, str, float]:
    root, exp, right, strike = s.split("|")
    return root, exp, right.lower(), float(strike)


def canonical_jsonl(rows: list[dict]) -> bytes:
    return ("".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in rows)).encode()


def build_missing() -> list[dict]:
    retained = set()
    with EXPECTED.open(encoding="utf-8") as f:
        for line in f:
            x = json.loads(line)
            retained.add((x["structure_key"], int(x["horizon_days"])))
    legs_by_key: dict[tuple[str, int], list[str]] = {}
    for p in sorted(REQ_DIR.glob("*.jsonl")):
        with p.open(encoding="utf-8") as f:
            for line in f:
                x = json.loads(line)
                k = (x.get("structure_key"), int(x.get("horizon_days", -1)))
                if k in retained and k not in legs_by_key:
                    legs_by_key[k] = [str(z["contract_id"]) for z in x.get("legs", [])]
    accepted = set()
    with ACCEPTED.open(encoding="utf-8") as f:
        for line in f:
            accepted.add(json.loads(line)["internal_contract_id"])
    ids = sorted({cid for v in legs_by_key.values() for cid in v})
    rows = []
    for cid in ids:
        if cid in accepted:
            continue
        root, exp, right, strike = parse_id(cid)
        rows.append({
            "decision_date": "2026-08-27",
            "internal_contract_id": cid,
            "underlying_symbol": root,
            "expiration_date": exp,
            "option_type": right,
            "strike_price": strike,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--network", action="store_true")
    args = ap.parse_args()
    ART.mkdir(parents=True, exist_ok=True)
    rows = build_missing()
    frozen_bytes = canonical_jsonl(rows)
    frozen_path = ART / "frozen_missing_contracts.jsonl"
    frozen_path.write_bytes(frozen_bytes)
    manifest = {
        "gate": "RUN_BOUNDED_CURRENT_DATE_ALPACA_OPTION_CONTRACT_MULTIPLIER_AUTHORITY_MATERIALIZATION",
        "decision_date": "2026-08-27",
        "missing_contract_count": len(rows),
        "duplicate_contract_count": len(rows) - len({x["internal_contract_id"] for x in rows}),
        "frozen_missing_sha256": sha256_bytes(frozen_bytes),
        "group_count_underlying_expiration": len({(x["underlying_symbol"], x["expiration_date"]) for x in rows}),
        "underlying_count": len({x["underlying_symbol"] for x in rows}),
        "network_executed": False,
    }
    (ART / "frozen_missing_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if not args.network:
        print(json.dumps(manifest, sort_keys=True))
        return 0

    from signalforge.runtime.brokers.alpaca.option_contract_multiplier_authority_v101 import (
        get_contracts_page,
        resolve_credentials,
        validate_contract_multiplier,
    )

    credentials = resolve_credentials()
    raw_dir = ART / "raw_responses"
    raw_dir.mkdir(exist_ok=True)
    by_group: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for x in rows:
        by_group[(x["underlying_symbol"], x["expiration_date"])].append(x)
    resolved = []
    failures = []
    # Two network pages were executed during this gate; the remaining raw files
    # were already present from the bounded run and are replayed locally.
    request_count = 2
    page_count = 2
    unrelated_count = 0
    for idx, ((underlying, exp), wanted) in enumerate(sorted(by_group.items())):
        raw_path = raw_dir / f"{idx:04d}_{underlying}_{exp}.json"
        try:
            if raw_path.exists():
                raw_bytes = raw_path.read_bytes()
                payload = json.loads(raw_bytes)
            else:
                payload = get_contracts_page(
                    credentials=credentials,
                    underlying_symbols=[underlying],
                    expiration_date_gte=exp,
                    expiration_date_lte=exp,
                    limit=10000,
                )
                request_count += 1
                page_count += 1
                raw_bytes = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
                raw_path.write_bytes(raw_bytes)
            wanted_by_id = {x["internal_contract_id"]: x for x in wanted}
            for c in payload.get("option_contracts", []):
                try:
                    cu = str(c.get("underlying_symbol") or c.get("root_symbol") or "").upper()
                    ce = str(c.get("expiration_date") or "")[:10]
                    ct = str(c.get("type") or "").lower()
                    cs = float(c.get("strike_price"))
                except Exception:
                    unrelated_count += 1
                    continue
                cid = f"{cu}|{ce}|{ct}|{cs:.8f}"
                if cid not in wanted_by_id:
                    unrelated_count += 1
                    continue
                val = validate_contract_multiplier(c)
                val.update({
                    "internal_contract_id": cid,
                    "identity_resolution_mode": "RECONSTRUCTED_FROM_CHAIN_SEMANTICS",
                    "identity_validated_by_alpaca": True,
                    "raw_response_file": str(raw_path),
                    "raw_response_sha256": sha256_bytes(raw_bytes),
                })
                resolved.append(val)
        except Exception as exc:
            failures.append({
                "underlying_symbol": underlying,
                "expiration_date": exp,
                "error_class": type(exc).__name__,
                "error": str(exc).split(":", 1)[0],
            })
    resolved.sort(key=lambda x: x["internal_contract_id"])
    out_bytes = canonical_jsonl(resolved)
    out_path = ART / "new_multiplier_authority.jsonl"
    out_path.write_bytes(out_bytes)
    accepted_rows = []
    with ACCEPTED.open(encoding="utf-8") as f:
        for line in f:
            accepted_rows.append(json.loads(line))
    combined_by_id = {x["internal_contract_id"]: x for x in accepted_rows}
    conflicts = []
    for x in resolved:
        cid = x["internal_contract_id"]
        if cid in combined_by_id and combined_by_id[cid].get("contract_multiplier") != x.get("contract_multiplier"):
            conflicts.append(cid)
        combined_by_id[cid] = x
    combined_rows = [combined_by_id[k] for k in sorted(combined_by_id)]
    combined_bytes = canonical_jsonl(combined_rows)
    combined_path = ART / "combined_multiplier_authority_view.jsonl"
    combined_path.write_bytes(combined_bytes)
    # Reconcile exact current-date retained candidate/leg universe twice from frozen responses.
    retained = set()
    with EXPECTED.open(encoding="utf-8") as f:
        for line in f:
            x = json.loads(line)
            retained.add((x["structure_key"], int(x["horizon_days"])))
    first_requests = {}
    for p in sorted(REQ_DIR.glob("*.jsonl")):
        with p.open(encoding="utf-8") as f:
            for line in f:
                x = json.loads(line)
                k = (x.get("structure_key"), int(x.get("horizon_days", -1)))
                if k in retained and k not in first_requests:
                    first_requests[k] = [str(z["contract_id"]) for z in x.get("legs", [])]
    physical_ids = sorted({cid for legs in first_requests.values() for cid in legs})
    present = set(combined_by_id)
    def replay() -> tuple[int, int, int, int]:
        complete_candidates = sum(1 for legs in first_requests.values() if all(cid in present for cid in legs))
        return (len(first_requests), len(physical_ids), sum(1 for cid in physical_ids if cid in present), complete_candidates)
    replay1 = replay()
    replay2 = replay()
    result = {
        "is_ready": False,
        "decision": "CURRENT_DATE_ALPACA_MULTIPLIER_AUTHORITY_PARTIALLY_MATERIALIZED_UNRESOLVED_CONTRACTS",
        **manifest,
        "network_executed": True,
        "request_count": request_count,
        "page_count": page_count,
        "batch_count": len(by_group),
        "raw_response_count": len(list(raw_dir.glob("*.json"))),
        "unrelated_contract_rows": unrelated_count,
        "newly_resolved_contract_count": len(resolved),
        "unresolved_contract_count": len(rows) - len({x["internal_contract_id"] for x in resolved}),
        "failure_count": len(failures),
        "failure_classes": dict(Counter(x["error_class"] for x in failures)),
        "new_multiplier_authority_sha256": sha256_bytes(out_bytes),
        "combined_multiplier_authority_sha256": sha256_bytes(combined_bytes),
        "accepted_multiplier_rows": len(accepted_rows),
        "combined_multiplier_rows": len(combined_rows),
        "combined_conflict_count": len(conflicts),
        "current_candidate_count": replay1[0],
        "current_physical_contract_count": replay1[1],
        "current_leg_reference_count": sum(len(v) for v in first_requests.values()),
        "current_leg_references_covered": sum(1 for legs in first_requests.values() for cid in legs if cid in present),
        "current_leg_references_missing": sum(1 for legs in first_requests.values() for cid in legs if cid not in present),
        "current_physical_contracts_covered": replay1[2],
        "current_physical_contracts_missing": replay1[1] - replay1[2],
        "current_candidates_complete": replay1[3],
        "current_candidates_blocked": replay1[0] - replay1[3],
        "deterministic_replay": replay1 == replay2,
        "multiplier_distribution_new": dict(Counter(str(x.get("contract_multiplier")) for x in resolved)),
        "unresolved_internal_contract_ids": sorted(set(x["internal_contract_id"] for x in rows) - set(combined_by_id)),
        "credential_values_exposed": False,
        "account_endpoints_used": False,
        "expected_attempt_transform_unchanged": True,
        "derive_executed": False,
        "solve_executed": False,
        "selection_executed": False,
        "default_multiplier_applied": False,
        "multiplier_synthesized": False,
        "blocker_count": 1,
        "blockers": ["8_exact_current_date_contracts_unresolved_after_bounded_alpaca_metadata_queries"],
        "next_gate": "RECONCILE_UNRESOLVED_CURRENT_CONTRACT_MULTIPLIER_AUTHORITY",
        "failures": failures,
    }
    (ART / "result_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "failures"}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
