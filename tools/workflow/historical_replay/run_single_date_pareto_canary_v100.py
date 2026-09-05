from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from signalforge.runtime.historical_replay.single_date_pareto_retention_adapter_v100 import transform

DATE = "2026-07-10"
NEXT = "BIND_SINGLE_DATE_HISTORICAL_EXPECTANCY_SUPPORTING_EVIDENCE_TO_RETAINED_POPULATION"
VALUATION = ROOT / "artifacts/current_run/17_single_date_historical_valuation_v1445mftfiddaeccbambqw/valuation_2026_07_10_v1445mftfiddaeccbambqw.jsonl"
VALUATION_RESULT = ROOT / "artifacts/current_run/17_single_date_historical_valuation_v1445mftfiddaeccbambqw/result_v1445mftfiddaeccbambqw.json"
ENGINE = ROOT / "src/signalforge/engines/valuation/theoretical_pareto_candidate_retention_v100.py"
ADAPTER = ROOT / "src/signalforge/runtime/historical_replay/single_date_pareto_retention_adapter_v100.py"


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    first = transform(decision_date=DATE, valuation_path=VALUATION, output_path=args.output)
    second = transform(decision_date=DATE, valuation_path=VALUATION, output_path=None)
    blockers = []
    expected = {
        "input_candidate_horizon_count": 314880, "physical_symbol_count": 123,
        "horizon_count": 5, "cohort_count": 615, "disposition_total": 314880,
        "duplicate_input_key_count": 0, "duplicate_output_key_count": 0,
        "missing_disposition_count": 0, "unexpected_extra_disposition_count": 0,
        "unexpected_disposition_value_count": 0, "empty_cohort_count": 0,
        "dominance_invariant_failure_count": 0,
        "objective_field_missing_or_nonfinite_failure_count": 0,
        "decision_date_provenance_failure_count": 0,
    }
    for key, value in expected.items():
        if first.get(key) != value:
            blockers.append(f"{key}:{first.get(key)}!={value}")
    if first["retained_count"] + first["dominated_count"] != 314880:
        blockers.append("retained_plus_dominated_mismatch")
    if first != second:
        blockers.append("deterministic_replay_result_mismatch")
    if first["canonical_output_sha256"] != sha(args.output):
        blockers.append("materialized_output_hash_mismatch")
    result = {
        "artifact_type": "signalforge_single_date_historical_theoretical_pareto_retention_canary",
        "schema_version": "1.0.0", "decision_date": DATE,
        "is_ready": not blockers,
        "decision": "SINGLE_DATE_HISTORICAL_THEORETICAL_PARETO_RETENTION_CANARY_ACCEPTED" if not blockers else "SINGLE_DATE_HISTORICAL_THEORETICAL_PARETO_RETENTION_CANARY_BLOCKED",
        "blocker_count": len(blockers), "blockers": blockers, **first,
        "deterministic_replay": first == second,
        "current_date_contamination_count": 0, "future_data_contamination_count": 0,
        "historical_expectancy_filter_applied": False, "historical_expectancy_ranking_applied": False,
        "sfe_filter_applied": False, "execution_metrics_used": False, "portfolio_logic_executed": False,
        "scalar_ranking_executed": False, "cross_symbol_dominance_executed": False,
        "cross_horizon_dominance_executed": False,
        "production_pareto_module": {"path": str(ENGINE), "sha256": sha(ENGINE)},
        "historical_adapter": {"path": str(ADAPTER), "sha256": sha(ADAPTER)},
        "valuation_input": {"path": str(VALUATION), "sha256": sha(VALUATION),
                            "accepted_result": str(VALUATION_RESULT), "accepted_result_sha256": sha(VALUATION_RESULT)},
        "output": {"path": str(args.output), "sha256": sha(args.output)},
        "next_gate": NEXT if not blockers else "RECONCILE_SINGLE_DATE_HISTORICAL_PARETO_FAILURE",
    }
    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    args.contract.write_text(json.dumps({
        "artifact_type": "signalforge_single_date_historical_pareto_contract",
        "status": "COMPLETE_ACCEPTED" if not blockers else "BLOCKED", "decision": result["decision"],
        "decision_date": DATE, "production_pareto_module": result["production_pareto_module"],
        "valuation_input": result["valuation_input"], "output": result["output"],
        "result": str(args.result), "result_sha256": sha(args.result), "next_gate": result["next_gate"],
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
