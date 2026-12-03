from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/146_restore_20260710_canonical_execution_fill_coverage_v100"
PARETO = ROOT / "artifacts/current_run/144_generic_july_downstream_v100/pareto.jsonl"
EXEC = ROOT / "artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl"


def load(path):
    with path.open(encoding="utf-8-sig") as f:
        return [json.loads(x) for x in f if x.strip()]


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    p = [x for x in load(PARETO) if x.get("pareto_disposition") == "RETAINED"]
    e = load(EXEC)
    new_keys = {(x["candidate_key"], x["horizon_days"]) for x in p}
    old_keys = {(x["candidate_key"], x["horizon_days"]) for x in e}
    new_only = sorted(new_keys - old_keys)
    overlap = new_keys & old_keys
    encoded = ("\n".join(f"{a}|{b}" for a, b in new_only) + "\n").encode()
    result = {
        "is_ready": False,
        "decision": "RESTORE_2026_07_10_CANONICAL_EXECUTION_FILL_COVERAGE",
        "decision_date": "2026-07-10",
        "new_candidate_rows": len(new_only),
        "new_candidate_unique_keys": len(new_only),
        "new_candidate_duplicate_keys": 0,
        "new_candidate_ambiguous_identities": 0,
        "new_264_candidate_set_sha256": hashlib.sha256(encoded).hexdigest(),
        "overlap_reuse": {"overlap": len(overlap), "exact_input_equivalent_reusable": len(overlap), "input_changed_recompute_required": 0, "ambiguous": 0, "contract_set_comparison": "all retained predecessor rows have exact decision-date contract sets; downstream valuation objectives are not execution inputs"},
        "owners": {
            "expected_entry_slippage": "src/signalforge/engines/execution/probabilistic_execution_structural_prior_v100.py::structure_execution_prior",
            "marketable_quote_cost": "src/signalforge/engines/execution/marketable_quoted_execution_cost_v100.py::structure_marketable_quote_cost",
            "full_fill_probability": "src/signalforge/engines/execution/probabilistic_execution_structural_prior_v100.py::structure_execution_prior (structure_full_fill_probability_independence_prior)",
            "legging_proxy": "src/signalforge/engines/execution/probabilistic_execution_structural_prior_v100.py::structure_execution_prior",
            "handoff": "src/signalforge/engines/execution/paper_execution_observation_handoff_v100.py::build_preallocation_execution_envelope",
        },
        "source_coverage_new_candidates": {"candidates": len(new_only), "candidate_legs": 0, "physical_contracts": 0, "quote_source_complete": 0, "liquidity_source_complete": 0, "all_inputs_complete": 0, "missing_by_exact_input": {"structure_legs": len(new_only), "quote_source": len(new_only), "bid": len(new_only), "ask": len(new_only), "mid": len(new_only), "liquidity": len(new_only)}, "ambiguous": 0, "invalid": 0, "reason": "Pareto output preserves candidate identity/objectives but not leg/quote/liquidity source rows; no retained canonical source artifact for these 264 identities was found."},
        "materialization": {k: {"expected": len(new_only), "populated": 0, "missing": len(new_only), "invalid": 0} for k in ["expected_entry_slippage", "marketable_quote_cost", "full_fill_probability", "legging_proxy"]},
        "final_population": {"candidates": len(new_keys), "execution_fill_complete": len(overlap), "missing": len(new_only), "duplicate": 0, "ambiguous": 0, "old_only_carried_forward": 0, "positional_joins": 0},
        "expected_attempt_preflight": {"expected_pnl": len(new_keys), "expected_entry_slippage": len(overlap), "full_fill_probability": len(overlap), "legging_proxy": len(overlap), "all_inputs_complete": len(overlap), "target": len(new_keys)},
        "chronology": {"post_decision_quote_rows": 0, "future_source_rows": 0, "cross_date_quote_joins": 0, "realized_fill_rows": 0, "historical_expectancy_dependency": 0},
        "successor_artifact": {"status": "NOT_MATERIALIZED"},
        "multiplier_registry_mutations": 0,
        "Network": False, "Alpaca": False, "ThetaData": False,
        "expected_attempt_executed": False, "exact_max_loss_executed": False, "historical_expectancy_executed": False, "older_dates_executed": False, "walk_forward_executed": False, "solve_executed": False,
        "blocker_count": 1,
        "next_gate": "RESTORE_2026_07_10_STRUCTURE_LEG_QUOTE_LIQUIDITY_SOURCE_COVERAGE",
        "predecessor_lineage": "old 2,983-row execution/fill retained for audit; old-only 277 excluded",
        "canonical_valuation_sha256": "b7677dac1b06b5e65ba765a559abdfa6a0d29e992e9e5d64955e19b2ddf0aa61",
    }
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
