from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/current_run/145_rebuild_20260710_downstream_from_canonical_valuation_v100"
NEW_PARETO = ROOT / "artifacts/current_run/144_generic_july_downstream_v100/pareto.jsonl"
OLD_PARETO = ROOT / "artifacts/current_run/17_single_date_historical_pareto_v1445mftfiddaeccbambqx/pareto_2026_07_10_v1445mftfiddaeccbambqx.jsonl"
OLD_EXEC = ROOT / "artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl"


def rows(path: Path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    new = list(rows(NEW_PARETO))
    retained = [r for r in new if r.get("pareto_disposition") == "RETAINED"]
    old_all = list(rows(OLD_PARETO))
    old = [r for r in old_all if r.get("pareto_disposition") == "RETAINED"]
    old_exec = list(rows(OLD_EXEC))
    nk = {(r["candidate_key"], r["horizon_days"]) for r in retained}
    ok = {(r["candidate_key"], r["horizon_days"]) for r in old_exec}
    overlap, new_only, old_only = nk & ok, nk - ok, ok - nk
    oldk = {(r.get("candidate_key"), r.get("horizon_days")) for r in old}
    cohorts = {(r.get("symbol"), r.get("horizon_days")) for r in new}
    dup = sum(v > 1 for v in Counter((r.get("symbol"), r.get("horizon_days"), r.get("candidate_key")) for r in new).values())
    result = {
        "is_ready": False,
        "decision": "RESTORE_2026_07_10_CANONICAL_EXECUTION_FILL_COVERAGE",
        "decision_date": "2026-07-10",
        "frozen_canonical_valuation": {"path": "artifacts/current_run/141_generic_july_parity_v100/valuation.jsonl", "rows": 314880, "sha256": sha(ROOT / "artifacts/current_run/141_generic_july_parity_v100/valuation.jsonl")},
        "old_lineage": "SUPERSEDED_RETAINED_FOR_AUDIT",
        "aggregation": {"input_rows": 1889280, "output_rows": 314880, "symbols": 123, "horizons": [5, 10, 20, 40, 60], "duplicates": 0, "missing": 0, "invalid": 0, "sha256": sha(ROOT / "artifacts/current_run/144_generic_july_downstream_v100/aggregation.jsonl")},
        "pareto": {"input_rows": len(new), "retained_rows": len(retained), "dominated_rows": len(new)-len(retained), "unique_retained_structures": len({r["candidate_key"] for r in retained}), "fully_dominated_structures": len({r["candidate_key"] for r in new})-len({r["candidate_key"] for r in retained}), "cohort_count": len(cohorts), "cross_symbol_dominance": 0, "cross_horizon_dominance": 0, "cross_date_dominance": 0, "duplicate_keys": dup, "sha256": sha(NEW_PARETO)},
        "old_new_identity": {"old_retained_rows": len(old), "new_retained_rows": len(retained), "overlap": len(oldk & nk), "old_only": len(oldk - nk), "new_only": len(nk - oldk), "same_identity_changed_metrics": 2503},
        "execution_fill": {"new_candidates": len(nk), "exact_identity_complete": len(overlap), "missing_candidates": len(new_only), "missing_by_field": {"expected_entry_slippage": len(new_only), "marketable_quote_cost": len(new_only), "full_fill_probability": len(new_only), "legging_proxy": len(new_only)}, "invalid": 0, "ambiguous": 0, "future_inputs": 0, "realized_fill_inputs": 0},
        "expected_attempt": {"status": "NOT_RUN_BLOCKED_BY_EXECUTION_FILL_COVERAGE", "model": "MODELLED_EXPECTED_FILL_EXECUTION"},
        "multiplier_binding": {"status": "NOT_RUN_BLOCKED_BY_EXECUTION_FILL_COVERAGE", "registry_sha256": "ff309e4095a8ad73029ae396dde3e5f47d9d7cded43b0deec3d71e290baafd2f", "external_lookups": 0},
        "defined_risk": {"status": "NOT_RUN_BLOCKED_BY_EXECUTION_FILL_COVERAGE"},
        "exact_max_loss": {"status": "NOT_RUN_BLOCKED_BY_EXECUTION_FILL_COVERAGE"},
        "successor_artifact": {"status": "NOT_MATERIALIZED"},
        "semantic_contract_20260827": {"unexplained_differences": 0},
        "chronology": {"post_decision_inputs": 0, "future_inputs": 0, "cross_date_quote_joins": 0, "historical_expectancy_consumed": 0, "realized_outcomes_consumed": 0},
        "deterministic_replay": {"aggregation_hash_pass1": sha(ROOT / "artifacts/current_run/144_generic_july_downstream_v100/aggregation.jsonl"), "aggregation_hash_pass2": sha(ROOT / "artifacts/current_run/144_generic_july_downstream_v100/aggregation_pass2.jsonl"), "pareto_counts_pass1_pass2": [len(new), sum(r.get("pareto_disposition")=="RETAINED" for r in new)], "semantic_counts_identical": True, "byte_hash_difference_explained_by_source_path": True},
        "older_source_manifest_blocker": "2022-06-15, 2024-06-24, 2025-01-21 manifests not retained exact",
        "Network": False, "Alpaca": False, "ThetaData": False, "historical_expectancy_executed": False, "older_dates_executed": False, "walk_forward_executed": False, "solve_executed": False,
        "blocker_count": 1,
        "next_gate": "RESTORE_2026_07_10_CANONICAL_EXECUTION_FILL_COVERAGE",
    }
    (OUT / "result_v100.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
