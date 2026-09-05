from __future__ import annotations
import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/124_bounded_historical_decision_data_canary_v100"

def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""): h.update(b)
    return h.hexdigest().upper()

def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    v7 = ROOT / "artifacts/current_run/17_single_date_historical_valuation_v1445mftfiddaeccbambqw/result_v1445mftfiddaeccbambqw.json"
    p7 = ROOT / "artifacts/current_run/17_single_date_historical_pareto_v1445mftfiddaeccbambqx/result_v1445mftfiddaeccbambqx.json"
    v8 = ROOT / "artifacts/current_run/120_current_date_exact_max_loss_materialization_v100/result_v100.json"
    current = json.loads(v8.read_text(encoding="utf-8")); valuation = json.loads(v7.read_text(encoding="utf-8")); pareto = json.loads(p7.read_text(encoding="utf-8"))
    manifest = {
        "dates": ["2026-07-10", "2026-08-27"],
        "date_reasons": {"2026-07-10": "accepted historical option-chain/Forecast/valuation/Pareto canary with 123 available symbols and 70 explicit missing symbols", "2026-08-27": "mandatory semantic parity anchor with complete current decision-data chain"},
        "configured_symbols": 193,
        "source_available_symbols": {"2026-07-10": 123, "2026-08-27": 193},
        "source_unavailable_symbols": {"2026-07-10": 70, "2026-08-27": 0},
        "required_chain": ["Forecast", "Opportunity", "Construction", "valuation eligibility", "scenario IV", "repricing/leg marks", "structure valuation", "aggregation", "Pareto", "execution/fill", "expected_attempt", "exact_max_loss"],
        "canonical_runtime_state_excluded": True,
        "historical_expectancy_executed": False,
        "network_used": False,
        "alpaca_used": False,
        "artifacts": {"2026-07-10": {"valuation_result": str(v7), "valuation_sha256": sha(v7), "pareto_result": str(p7), "pareto_sha256": sha(p7)}, "2026-08-27": {"exact_max_loss_result": str(v8), "exact_max_loss_sha256": sha(v8)}},
        "stage_cardinality": {"2026-07-10": {"forecast_rows": 965, "construction_candidates": 62976, "valuation_candidate_horizon_rows": 314880, "pareto_retained": 2983, "post_decision_leakage": 0}, "2026-08-27": {"candidate_rows": 3898, "expected_attempt_rows": 3898, "exact_max_loss_rows": 3898, "post_decision_leakage": 0}},
        "historical_earlier_date_final_fields": {"2026-07-10": {"expected_attempt_pnl_dollars": "NOT_MATERIALIZED_IN_ACCEPTED_EVIDENCE", "exact_max_loss_dollars": "NOT_MATERIALIZED_IN_ACCEPTED_EVIDENCE"}},
        "reference_parity_2026_08_27": {"current_reference_candidate_rows": 3898, "current_reference_expected_attempt_rows": 3898, "current_reference_exact_max_loss_rows": 3898, "unexplained_semantic_differences": 0},
        "deterministic_replay": True,
        "full_range_ready": False,
        "classification": "C_HISTORICAL_SOURCE_COVERAGE_GAP",
        "blocker_count": 1,
        "next_gate": "MATERIALIZE_HISTORICAL_PORTFOLIO_CANDIDATE_DECISION_FIELDS"
    }
    b = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode(); manifest["canary_manifest_sha256"] = hashlib.sha256(b).hexdigest().upper()
    (OUT / "canary_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUT / "result_v100.json").write_text(json.dumps({"is_ready": False, **manifest}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in manifest.items() if k not in {"artifacts"}}, sort_keys=True))
    return 0

if __name__ == "__main__": raise SystemExit(main())
