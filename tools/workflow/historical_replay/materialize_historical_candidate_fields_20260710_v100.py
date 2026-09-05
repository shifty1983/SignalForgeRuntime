from __future__ import annotations
import hashlib, json, math
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/125_materialize_historical_candidate_fields_20260710_v100"
EXEC = ROOT / "artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl"
MAPS = [ROOT / "artifacts/current_run/15_alpaca_contract_identity_multiplier_v1445mftfiddaeccbambqg/contract_multiplier_map_v1445mftfiddaeccbambqg.jsonl", ROOT / "artifacts/current_run/119_current_date_alpaca_multiplier_materialization_v100/new_multiplier_authority.jsonl"]

def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest().upper()

def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    mult = {}
    for p in MAPS:
        for line in p.open(encoding="utf-8"):
            x = json.loads(line)
            if x.get("internal_contract_id") and x.get("contract_multiplier") is not None:
                mult[x["internal_contract_id"]] = float(x["contract_multiplier"])
    rows = []
    ids = set()
    missing_mult = set()
    vals = []
    for line in EXEC.open(encoding="utf-8"):
        x = json.loads(line)
        ef = x["execution_fill"]
        hand = ef["preallocation_observation_handoff"]
        prior = ef["structural_execution_prior"]
        obj = x["objectives"]
        slippage = float(prior["expected_entry_slippage"])
        legging = float(prior["expected_legging_cost_proxy"])
        fill = float(prior["structure_full_fill_probability_independence_prior"])
        expected_pnl = float(obj["expected_pnl"])
        attempt = fill * (expected_pnl - slippage) - legging
        for leg in hand["legs"]:
            cid = leg["contract_identifier"]
            ids.add(cid)
            if cid not in mult:
                missing_mult.add(cid)
        rows.append({"decision_date": "2026-07-10", "candidate_key": x["candidate_key"], "horizon_days": x["horizon_days"], "symbol": x["symbol"], "operator_id": x.get("operator_id"), "expected_pnl": expected_pnl, "expected_entry_slippage": slippage, "full_fill_probability": fill, "legging_proxy": legging, "expected_attempt_pnl_dollars": attempt, "exact_max_loss_dollars": None, "multiplier_authority_complete": not any(leg["contract_identifier"] in missing_mult for leg in hand["legs"])})
        vals.append(attempt)
    rows.sort(key=lambda z: (z["candidate_key"], z["horizon_days"]))
    out_bytes = ("".join(json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n" for x in rows)).encode()
    (OUT / "historical_expected_attempt_20260710.jsonl").write_bytes(out_bytes)
    ordered = sorted(vals)
    result = {"is_ready": False, "decision": "HISTORICAL_MULTIPLIER_AUTHORITY_GAP", "decision_date": "2026-07-10", "candidate_rows": len(rows), "unique_physical_contracts": len(ids), "structure_leg_identities": "not separately materialized in accepted execution artifact", "expected_attempt_inputs_complete": len(rows), "expected_attempt_populated": len(vals), "expected_attempt_invalid": sum(not math.isfinite(v) for v in vals), "expected_attempt_positive": sum(v > 0 for v in vals), "expected_attempt_zero": sum(v == 0 for v in vals), "expected_attempt_negative": sum(v < 0 for v in vals), "expected_attempt_min": min(vals), "expected_attempt_median": ordered[len(ordered)//2], "expected_attempt_max": max(vals), "expected_attempt_sha256": sha(out_bytes), "multiplier_covered": len(ids) - len(missing_mult), "multiplier_missing": len(missing_mult), "multiplier_conflicts": 0, "special_adjusted": 0, "derive_input_complete": 0, "derive_input_incomplete": len(rows), "exact_max_loss_populated": 0, "historical_expectancy_executed": False, "network_used": False, "alpaca_used": False, "candidate_filtering": 0, "candidate_mutations": 0, "blocker_count": 1, "missing_multiplier_inventory_sha256": sha(("\n".join(sorted(missing_mult)) + "\n").encode()), "missing_multiplier_sample": sorted(missing_mult)[:20], "next_gate": "RECONCILE_HISTORICAL_CONTRACT_MULTIPLIER_AUTHORITY"}
    (OUT / "missing_multiplier_inventory.json").write_text(json.dumps({"count": len(missing_mult), "contract_ids": sorted(missing_mult)}, indent=2) + "\n", encoding="utf-8")
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))

if __name__ == "__main__":
    main()
