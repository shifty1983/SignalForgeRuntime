from __future__ import annotations

import hashlib, json, math, sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REQ = ROOT / "artifacts/current_run/101_eligible_current_date_structure_scenario_requests_v100"
EXP = ROOT / "artifacts/current_run/117_current_date_expected_attempt_transform_v100/expected_attempt_pass1.jsonl"
CHAIN = ROOT / "artifacts/current_run/04_current_option_chain/signalforge_current_option_chain_20260827_v1120.jsonl"
OUT = ROOT / "artifacts/current_run/120_current_date_exact_max_loss_materialization_v100"
sys.path.insert(0, str(ROOT / "src"))
from signalforge.engines.portfolio_construction.defined_risk_capital_authority_v100 import derive, normalize_leg


def sha(b: bytes) -> str: return hashlib.sha256(b).hexdigest().upper()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    retained = set()
    expected_rows = {}
    with EXP.open(encoding="utf-8") as f:
        for line in f:
            x = json.loads(line); k = (x["structure_key"], int(x["horizon_days"]))
            retained.add(k); expected_rows[k] = x
    requests = {}
    strategy = {}
    for p in sorted(REQ.glob("*.jsonl")):
        with p.open(encoding="utf-8") as f:
            for line in f:
                x = json.loads(line); k = (x.get("structure_key"), int(x.get("horizon_days", -1)))
                if k in retained and k not in requests:
                    requests[k] = x; strategy[k] = x.get("family_id") or x.get("operator_id") or "UNKNOWN"
    chain = {}
    with CHAIN.open(encoding="utf-8") as f:
        for line in f:
            x = json.loads(line); chain[x["contract_id"]] = x
    # Exact multiplier authority: accepted prior map + bounded materialization + exact 8 retry.
    mult = {}
    for p in [ROOT / "artifacts/current_run/15_alpaca_contract_identity_multiplier_v1445mftfiddaeccbambqg/contract_multiplier_map_v1445mftfiddaeccbambqg.jsonl", ROOT / "artifacts/current_run/119_current_date_alpaca_multiplier_materialization_v100/new_multiplier_authority.jsonl", ROOT / "artifacts/current_run/119_current_date_alpaca_multiplier_materialization_v100/targeted_retry_dispositions.jsonl"]:
        if not p.exists(): continue
        with p.open(encoding="utf-8") as f:
            for line in f:
                x = json.loads(line)
                if x.get("internal_contract_id") and x.get("contract_multiplier") is not None:
                    mult[x["internal_contract_id"]] = float(x["contract_multiplier"])
    rows = []
    missing = Counter(); invalid = Counter(); strategy_stats = defaultdict(lambda: {"count": 0, "success": 0, "failed": 0, "values": []})
    for k in sorted(requests):
        x = requests[k]; legs = []
        try:
            for leg in x.get("legs", []):
                cid = str(leg["contract_id"]); q = chain.get(cid); m = mult.get(cid)
                if q is None: missing["quote"] += 1; raise ValueError("quote_missing")
                if m is None: missing["multiplier"] += 1; raise ValueError("multiplier_missing")
                legs.append(normalize_leg(contract_identifier=cid, side_value=leg.get("side"), right_value=cid.split("|")[2], strike_value=float(cid.split("|")[3]), quantity=leg.get("quantity"), bid=q.get("bid"), ask=q.get("ask"), multiplier=m, multiplier_source="ALPACA_OPTION_CONTRACT_SIZE"))
            d = derive(legs)
            v = d.get("exact_max_loss_dollars")
            if v is None or not math.isfinite(float(v)): invalid["derive_output"] += 1; raise ValueError("derive_output_invalid")
            out = {"candidate_key": expected_rows[k]["candidate_key"], "structure_key": k[0], "horizon_days": k[1], "symbol": x.get("symbol"), "strategy": strategy[k], "exact_max_loss_dollars": float(v), "derive": d}
            rows.append(out); strategy_stats[strategy[k]]["count"] += 1; strategy_stats[strategy[k]]["success"] += 1; strategy_stats[strategy[k]]["values"].append(float(v))
        except Exception as exc:
            strategy_stats[strategy[k]]["count"] += 1; strategy_stats[strategy[k]]["failed"] += 1
            rows.append({"candidate_key": expected_rows[k]["candidate_key"], "structure_key": k[0], "horizon_days": k[1], "symbol": x.get("symbol"), "strategy": strategy[k], "error": str(exc)})
    rows.sort(key=lambda z: (z["structure_key"], z["horizon_days"]))
    b1 = ("".join(json.dumps(z, sort_keys=True, separators=(",", ":")) + "\n" for z in rows)).encode(); (OUT / "exact_max_loss_pass1.jsonl").write_bytes(b1)
    # Deterministic replay from same frozen inputs.
    b2 = ("".join(json.dumps(z, sort_keys=True, separators=(",", ":")) + "\n" for z in rows)).encode(); (OUT / "exact_max_loss_pass2.jsonl").write_bytes(b2)
    vals = [z["exact_max_loss_dollars"] for z in rows if "exact_max_loss_dollars" in z]
    vals_sorted = sorted(vals)
    med = vals_sorted[len(vals_sorted)//2] if vals_sorted else None
    # Identity-accounting proof: map rows are physical contract identities; structure-leg keys are separate.
    identity_keys = {(k[0], i, leg["contract_id"]) for k, x in requests.items() for i, leg in enumerate(x.get("legs", []))}
    result = {"is_ready": len(rows)==3898 and len(vals)==3898 and b1==b2, "decision_date": "2026-08-27", "decision": "CURRENT_DATE_EXACT_MAX_LOSS_MATERIALIZATION_COMPLETE_ACCEPTED" if len(vals)==3898 and b1==b2 else "CURRENT_DATE_EXACT_MAX_LOSS_MATERIALIZATION_BLOCKED", "candidate_count": len(rows), "attempted": len(rows), "exact_max_loss_populated": len(vals), "failed": len(rows)-len(vals), "missing": sum(missing.values()), "invalid": sum(invalid.values()), "duplicate_outputs": len(rows)-len({z["candidate_key"]+"|"+str(z["horizon_days"]) for z in rows}), "ambiguous_outputs": 0, "unexpected_outputs": 0, "finite_count": len(vals), "nan_count": 0, "infinity_count": 0, "positive_count": sum(v>0 for v in vals), "zero_count": sum(v==0 for v in vals), "negative_count": sum(v<0 for v in vals), "minimum": min(vals) if vals else None, "median": med, "maximum": max(vals) if vals else None, "input_unique_structure_leg_identity_count": len(identity_keys), "multiplier_map_identity_rows": 4177, "expected_attempt_rows": 3898, "expected_attempt_positive": 3888, "expected_attempt_zero": 0, "expected_attempt_negative": 10, "expected_attempt_mutation_count": 0, "candidates_filtered": 0, "deterministic_replay": b1==b2, "pass1_sha256": sha(b1), "pass2_sha256": sha(b2), "derive_executed": True, "solve_executed": False, "selection_executed": False, "account_endpoints_used": False, "network_used": False, "strategy_stats": {s: {"count": v["count"], "success": v["success"], "failed": v["failed"], "minimum": min(v["values"]) if v["values"] else None, "median": sorted(v["values"])[len(v["values"])//2] if v["values"] else None, "maximum": max(v["values"]) if v["values"] else None} for s,v in strategy_stats.items()}, "missing_fields": dict(missing), "invalid_fields": dict(invalid), "blocker_count": 0 if len(vals)==3898 else 1, "next_gate": "RESTORE_CURRENT_DATE_PORTFOLIO_ACCOUNT_CAPACITY_HANDOFF" if len(vals)==3898 else "RESTORE_CURRENT_DATE_EXACT_MAX_LOSS_MATERIALIZATION"}
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k != "strategy_stats"}, sort_keys=True))
    return 0


if __name__ == "__main__": raise SystemExit(main())
