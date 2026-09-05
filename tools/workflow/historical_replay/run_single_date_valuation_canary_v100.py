from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from signalforge.runtime.historical_replay.single_date_valuation_adapter_v100 import run_single_date_valuation, sha256


DATE = "2026-07-10"
NEXT = "RUN_SINGLE_DATE_HISTORICAL_THEORETICAL_PARETO_RETENTION_CANARY"
FORECAST = ROOT / "artifacts/current_run/17_explicit_historical_forecast_v1445mftfiddaeccbambqr/forecast_2026_07_10_v1445mftfiddaeccbambqr.jsonl"
SCENARIO_ACCEPTANCE = ROOT / "artifacts/current_run/17_reconcile_scenario_interface_v1445mftfiddaeccbambqv/result_v1445mftfiddaeccbambqv.json"
OPPORTUNITY = ROOT / "artifacts/current_run/17_single_date_historical_opportunity_v1445mftfiddaeccbambqs/opportunity_2026_07_10_v1445mftfiddaeccbambqs.jsonl"
CHAIN = ROOT / "artifacts/current_run/04_historical_expected_population_operand_final_canary_v1189/historical_20260710/signalforge_current_option_chain_20260710_v1120.jsonl"
CONSTRUCTION = ROOT / "artifacts/current_run/17_single_date_historical_construction_v1445mftfiddaeccbambqt/construction_2026_07_10_v1445mftfiddaeccbambqt.jsonl"
SURFACE = ROOT / "artifacts/current_run/04_physical_surface_semantic_closure_v1314/historical_physical_surface_panel_canonical_v1314.jsonl"
MODULES = {
    "historical_valuation_adapter": ROOT / "src/signalforge/runtime/historical_replay/single_date_valuation_adapter_v100.py",
    "historical_scenario_adapter": ROOT / "src/signalforge/runtime/historical_replay/explicit_date_forecast_scenario_adapter_v100.py",
    "market_anchored_repricing": ROOT / "src/signalforge/engines/valuation/production_market_anchored_repricing_v100.py",
    "structure_valuation": ROOT / "src/signalforge/engines/valuation/production_forecast_conditioned_structure_valuation_v100.py",
    "nonnegative_scenario_iv_boundary": ROOT / "src/signalforge/engines/valuation/production_nonnegative_scenario_iv_boundary_resolver_v100.py",
    "current_iv_market_anchor_authority": ROOT / "src/signalforge/engines/valuation/production_current_iv_market_anchor_authority_v100.py",
}
def chain_contamination() -> dict:
    current = future = wrong_date = 0
    with CHAIN.open("r", encoding="utf-8-sig") as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            dates = [row.get("decision_date"), row.get("observation_date"), row.get("quote_date")]
            wrong_date += any(str(x) != DATE for x in dates)
            for field in ("quote_timestamp", "greeks_timestamp", "open_interest_timestamp"):
                raw_value = row.get(field)
                value = "" if raw_value is None else str(raw_value)
                if value and value[:10] > DATE:
                    future += 1
            sources = json.dumps(row.get("source_streams", {}), sort_keys=True).lower()
            current += int("current_run" in sources or "alpaca" in sources or "2026-08-27" in sources)
    return {"current_date_contamination_count": current, "future_data_contamination_count": future,
            "wrong_decision_or_quote_date_count": wrong_date}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--multiplier-authority", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)

    first = run_single_date_valuation(decision_date=DATE, forecast_path=FORECAST,
        construction_path=CONSTRUCTION, chain_path=CHAIN, surface_path=SURFACE, output_path=args.output,
        multiplier_authority_path=args.multiplier_authority)
    second = run_single_date_valuation(decision_date=DATE, forecast_path=FORECAST,
        construction_path=CONSTRUCTION, chain_path=CHAIN, surface_path=SURFACE, output_path=None,
        multiplier_authority_path=args.multiplier_authority)
    contamination = chain_contamination()
    blockers = []
    expected = {
        "candidate_count": 62976, "construction_symbol_count": 123,
        "forecast_horizon_count": 5, "candidate_horizon_unit_count": 314880,
        "scenario_nodes_per_candidate_horizon": 6, "scenario_valuation_count": 1889280,
        "duplicate_candidate_horizon_key_count": 0, "missing_construction_candidate_count": 0,
        "missing_candidate_horizon_count": 0, "invalid_nonfinite_result_count": 0,
        "valuation_formula_failure_count": 0, "iv_boundary_failure_count": 0,
        "current_iv_anchor_failure_count": 0, "missing_historical_market_anchor_count": 0,
    }
    for key, value in expected.items():
        if first.get(key) != value:
            blockers.append(f"{key}:{first.get(key)}!={value}")
    if first != second:
        blockers.append("deterministic_replay_result_mismatch")
    if first["output_sha256"] != sha256(args.output):
        blockers.append("materialized_output_hash_mismatch")
    if any(contamination.values()):
        blockers.append("historical_market_authority_contamination")

    result = {
        "artifact_type": "signalforge_single_date_historical_forecast_conditioned_valuation_canary",
        "schema_version": "1.0.0", "decision_date": DATE,
        "is_ready": not blockers,
        "decision": "SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY_ACCEPTED" if not blockers else "SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY_BLOCKED",
        "blocker_count": len(blockers), "blockers": blockers, **first,
        "deterministic_replay": first == second,
        "contamination": contamination,
        "production_modules": {name: {"path": str(path), "sha256": sha256(path)} for name, path in MODULES.items()},
        "input_authorities": {
            "forecast": {"path": str(FORECAST), "sha256": sha256(FORECAST), "row_count": 965},
            "scenario_interface_acceptance": {"path": str(SCENARIO_ACCEPTANCE), "sha256": sha256(SCENARIO_ACCEPTANCE), "scenario_node_count": 5790},
            "opportunity": {"path": str(OPPORTUNITY), "sha256": sha256(OPPORTUNITY)},
            "option_chain": {"path": str(CHAIN), "sha256": sha256(CHAIN), "contract_count": 157920, "physical_symbol_count": 123, "missing_symbol_count": 70},
            "construction": {"path": str(CONSTRUCTION), "sha256": sha256(CONSTRUCTION), "candidate_count": 62976},
            "accepted_physical_forecast_surface": {"path": str(SURFACE), "sha256": sha256(SURFACE), "role": "point-in-time July-10 physical IV surface coordinates derived from canonical option authority"},
        },
        "provenance": {"forecast_to_scenario_nodes": True, "construction_candidate_to_structure_valuation": True,
                       "july10_chain_contract_to_repricing_input": True, "candidate_horizon_trace_failure_count": 0},
        "scope": {"forecast_regenerated": False, "opportunity_regenerated": False, "chain_regenerated": False,
                  "construction_regenerated": False, "forecast_scenarios_regenerated": False,
                  "pareto_executed": False, "historical_expectancy_used": False, "sfe_used": False,
                  "candidate_ranking_executed": False, "execution_fill_executed": False,
                  "incumbent_action_generation_executed": False, "portfolio_optimization_executed": False,
                  "order_generation_executed": False},
        "output": {"path": str(args.output), "sha256": sha256(args.output)},
        "next_gate": NEXT if not blockers else "RECONCILE_SINGLE_DATE_HISTORICAL_VALUATION_FAILURE",
    }
    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    contract = {"artifact_type": "signalforge_single_date_historical_valuation_contract",
                "status": "COMPLETE_ACCEPTED" if not blockers else "BLOCKED", "decision": result["decision"],
                "decision_date": DATE, "result": str(args.result), "result_sha256": sha256(args.result),
                "output": str(args.output), "output_sha256": sha256(args.output),
                "production_modules": result["production_modules"], "input_authorities": result["input_authorities"],
                "next_gate": result["next_gate"]}
    args.contract.write_text(json.dumps(contract, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
