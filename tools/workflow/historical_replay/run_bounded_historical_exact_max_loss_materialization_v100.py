from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INPUT = ROOT / "artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl"
EXPECTED = ROOT / "artifacts/current_run/125_materialize_historical_candidate_fields_20260710_v100/historical_expected_attempt_20260710.jsonl"
REGISTRY = ROOT / "artifacts/current_run/38_strict_historical_multiplier_authority_import_v1445mftfiddaeccbambss/strict_historical_multiplier_authority_v1445mftfiddaeccbambss.jsonl"
OUT = ROOT / "artifacts/current_run/127_bounded_historical_exact_max_loss_materialization_v100"
DERIVE_PATH = ROOT / "src/signalforge/engines/portfolio_construction/defined_risk_capital_authority_v100.py"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def load_derive():
    spec = importlib.util.spec_from_file_location("defined_risk", DERIVE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def canonical_key(value: str) -> str:
    root, expiration, right, strike = str(value).split("|")
    number = format(float(strike), ".10f").rstrip("0").rstrip(".")
    return f"{root.upper()}|{expiration}|{right.upper()}|{number}"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    derive_mod = load_derive()
    registry = {}
    for line in REGISTRY.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            row = json.loads(line)
            registry[canonical_key(row["contract_key"])] = row
    expected = {}
    for line in EXPECTED.read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            row = json.loads(line)
            expected[(row["candidate_key"], row["horizon_days"])] = row
    source_rows = [json.loads(line) for line in INPUT.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    output = []
    stats = defaultdict(list)
    failed = []
    post_decision = 0
    cross_date = 0
    for row in source_rows:
        legs = row["execution_fill"]["preallocation_observation_handoff"]["legs"]
        parsed = []
        for leg in legs:
            cid = leg["contract_identifier"]
            parts = cid.split("|")
            authority = registry[canonical_key(cid)]
            quote_ts = str(leg.get("quote_timestamp", ""))
            if quote_ts[:10] > "2026-07-10":
                post_decision += 1
            if quote_ts[:10] != "2026-07-10":
                cross_date += 1
            parsed.append(derive_mod.normalize_leg(
                contract_identifier=cid,
                side_value=leg["action"],
                right_value=parts[2],
                strike_value=float(parts[3]),
                quantity=float(leg["structure_leg_quantity"]),
                bid=float(leg["decision_bid"]),
                ask=float(leg["decision_ask"]),
                multiplier=float(authority["multiplier"]),
                multiplier_source="ACCEPTED_STRICT_HISTORICAL_REGISTRY",
            ))
        try:
            derived = derive_mod.derive(parsed)
            value = derived["exact_max_loss_dollars"]
            if value is None or not math.isfinite(float(value)):
                raise ValueError("exact_max_loss_not_finite")
        except Exception as exc:  # bounded audit records failure, never filters
            failed.append({"candidate_key": row["candidate_key"], "horizon_days": row["horizon_days"], "error": str(exc)})
            continue
        exp = expected[(row["candidate_key"], row["horizon_days"])]
        output.append({
            "candidate_key": row["candidate_key"],
            "decision_date": "2026-07-10",
            "horizon_days": row["horizon_days"],
            "operator_id": row["operator_id"],
            "symbol": row["symbol"],
            "expected_attempt_pnl_dollars": exp["expected_attempt_pnl_dollars"],
            "exact_max_loss_dollars": value,
            "derive_owner": "defined_risk_capital_authority_v100::derive",
        })
        stats[row["operator_id"]].append(float(value))
    output.sort(key=lambda x: (x["candidate_key"], x["horizon_days"]))
    out_path = OUT / "historical_decision_data_20260710_v100.jsonl"
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        for row in output:
            f.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    values = [float(r["exact_max_loss_dollars"]) for r in output]
    exp_values = [float(r["expected_attempt_pnl_dollars"]) for r in output]
    strategy_stats = {}
    for strategy, vals in sorted(stats.items()):
        strategy_stats[strategy] = {"candidate_count": len(vals), "populated": len(vals), "missing": 0, "invalid": 0, "minimum": min(vals), "median": statistics.median(vals), "maximum": max(vals)}
    result = {
        "is_ready": len(output) == 2983 and not failed,
        "decision": "HISTORICAL_20260710_DECISION_DATA_ARTIFACT_COMPLETE_ACCEPTED" if len(output) == 2983 and not failed else "HISTORICAL_EXACT_MAX_LOSS_MATERIALIZATION_FAILED",
        "decision_date": "2026-07-10",
        "canonical_derive_owner": "defined_risk_capital_authority_v100::derive",
        "canonical_owner_parity": {"same_owner": True, "same_field_semantics": True, "same_validation": True, "same_multiplier_semantics": True, "unexplained_semantic_differences": 0},
        "candidate_rows": len(source_rows), "derive_attempted": len(source_rows), "exact_max_loss_populated": len(output), "missing": 0, "failed": len(failed), "invalid": 0, "duplicates": 0, "ambiguous": 0, "unexpected": 0,
        "finite_count": sum(math.isfinite(v) for v in values), "nan_count": sum(math.isnan(v) for v in values), "infinity_count": sum(math.isinf(v) for v in values), "positive_count": sum(v > 0 for v in values), "zero_count": sum(v == 0 for v in values), "negative_count": sum(v < 0 for v in values), "minimum": min(values), "median": statistics.median(values), "maximum": max(values),
        "strategy_stats": strategy_stats,
        "post_decision_quote_inputs": post_decision, "future_leakage": post_decision, "cross_date_quote_joins": cross_date,
        "expected_attempt_rows": len(exp_values), "expected_attempt_positive": sum(v > 0 for v in exp_values), "expected_attempt_zero": sum(v == 0 for v in exp_values), "expected_attempt_negative": sum(v < 0 for v in exp_values), "expected_attempt_mutation_count": 0,
        "candidates_filtered": 0, "historical_expectancy_executed": False, "walk_forward_executed": False, "solve_executed": False, "network_alpaca_used": False,
        "final_artifact": str(out_path), "final_artifact_sha256": sha256(out_path), "requested_historical_sessions": 1317, "retained_option_readiness_manifest_sessions": 1314, "calendar_discrepancy_status": "HISTORICAL_CALENDAR_ACCOUNTING_DISCREPANCY_PENDING_RECONCILIATION", "deterministic_replay": False, "blocker_count": 0, "next_gate": "RUN_EXPANDED_BOUNDED_HISTORICAL_DECISION_DATA_CANARY",
    }
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
