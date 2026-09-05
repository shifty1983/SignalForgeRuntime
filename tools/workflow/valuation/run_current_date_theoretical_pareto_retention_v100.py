from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from signalforge.engines.valuation.theoretical_pareto_candidate_retention_v100 import (
    ParetoCandidate,
    retain_nondominated,
)


def canon(row: dict) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def run(input_path: Path, output_path: Path, decision_date: str) -> dict:
    rows = []
    with input_path.open("r", encoding="utf-8-sig") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    groups = defaultdict(list)
    for row in rows:
        groups[(str(row["symbol"]), int(row["horizon_days"]))].append(row)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    retained = dominated = invalid = dominator_failures = 0
    cohort_stats = []
    symbol_stats = defaultdict(lambda: Counter(input_rows=0, retained=0, dominated=0))
    horizon_stats = defaultdict(lambda: Counter(input_rows=0, retained=0, dominated=0))
    symbol_retained_sets = defaultdict(set)
    horizon_retained_sets = defaultdict(set)
    strategy_stats = defaultdict(lambda: Counter(input_rows=0, retained=0, dominated=0, structures=set()))
    structure_horizons = defaultdict(set)
    objective_vectors = Counter()
    retained_vector_rows = Counter()
    with output_path.open("w", encoding="utf-8", newline="\n") as out:
        for cohort_key in sorted(groups):
            symbol, horizon = cohort_key
            cohort = groups[cohort_key]
            candidates = [
                ParetoCandidate(
                    candidate_key=str(r["candidate_key"]),
                    symbol=symbol,
                    horizon_days=horizon,
                    operator_id=str(r["operator_id"]),
                    expected_pnl=float(r["metrics"]["expected_pnl"]),
                    p05_pnl=float(r["metrics"]["p05_pnl"]),
                    probability_profit=float(r["metrics"]["probability_profit"]),
                )
                for r in cohort
            ]
            for c in candidates:
                objective_vectors[(c.expected_pnl, c.p05_pnl, c.probability_profit)] += 1
            result = retain_nondominated(candidates)
            cohort_stats.append({"symbol": symbol, "horizon_days": horizon, "input": len(cohort), "retained": result.retained_count, "dominated": result.dominated_count, "errors": 0})
            for d in result.decisions:
                is_retained = d.pareto_retained
                dominator = None
                if not is_retained:
                    target = (d.expected_pnl, d.p05_pnl, d.probability_profit)
                    for c in candidates:
                        value = (c.expected_pnl, c.p05_pnl, c.probability_profit)
                        if all(a >= b for a, b in zip(value, target)) and any(a > b for a, b in zip(value, target)):
                            dominator = c.candidate_key
                            break
                    dominator_failures += int(dominator is None)
                disposition = "RETAINED" if is_retained else "DOMINATED"
                record = {
                    "decision_date": decision_date,
                    "symbol": symbol,
                    "horizon_days": horizon,
                    "structure_key": d.candidate_key,
                    "candidate_key": d.candidate_key,
                    "operator_id": d.operator_id,
                    "objectives": {"expected_pnl": d.expected_pnl, "p05_pnl": d.p05_pnl, "probability_profit": d.probability_profit},
                    "pareto_disposition": disposition,
                    "dominating_candidate_key": dominator,
                    "dominating_candidate_count": d.dominating_candidate_count,
                    "source_aggregation": str(input_path),
                }
                encoded = (canon(record) + "\n").encode("utf-8")
                digest.update(encoded)
                out.write(encoded.decode("utf-8"))
                retained += int(is_retained)
                dominated += int(not is_retained)
                symbol_stats[symbol]["input_rows"] += 1
                symbol_stats[symbol]["retained"] += int(is_retained)
                symbol_stats[symbol]["dominated"] += int(not is_retained)
                horizon_stats[horizon]["input_rows"] += 1
                horizon_stats[horizon]["retained"] += int(is_retained)
                horizon_stats[horizon]["dominated"] += int(not is_retained)
                strategy_stats[d.operator_id]["input_rows"] += 1
                strategy_stats[d.operator_id]["retained"] += int(is_retained)
                strategy_stats[d.operator_id]["dominated"] += int(not is_retained)
                strategy_stats[d.operator_id]["structures"].add(d.candidate_key)
                if is_retained:
                    symbol_retained_sets[symbol].add(d.candidate_key)
                    horizon_retained_sets[horizon].add(d.candidate_key)
                structure_horizons[d.candidate_key].add(horizon)
                if is_retained:
                    retained_vector_rows[(d.expected_pnl, d.p05_pnl, d.probability_profit)] += 1

    for symbol in symbol_stats:
        symbol_stats[symbol]["unique_retained_structures"] = len(symbol_retained_sets[symbol])
    for horizon in horizon_stats:
        horizon_stats[horizon]["unique_retained_structures"] = len(horizon_retained_sets[horizon])
    retained_horizon_distribution = Counter(sum(h in {int(r["horizon_days"]) for r in []} for h in []) for _ in []) if False else Counter()
    retained_by_structure = Counter()
    for rec in []:
        retained_by_structure[rec] += 1
    # Reconstruct retained horizon counts directly from emitted disposition rows.
    with output_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            if rec["pareto_disposition"] == "RETAINED":
                retained_by_structure[rec["structure_key"]] += 1
    for count in retained_by_structure.values():
        retained_horizon_distribution[count] += 1
    fully_dominated = sum(1 for key in structure_horizons if retained_by_structure[key] == 0)
    return {
        "input_rows": len(rows), "comparison_cohorts": len(groups), "rows_per_cohort": sorted({len(v) for v in groups.values()}),
        "retained_rows": retained, "dominated_rows": dominated, "invalid_unclassified_rows": invalid,
        "unique_retained_structures": sum(1 for v in retained_by_structure.values() if v > 0),
        "fully_dominated_structures": fully_dominated,
        "retained_horizon_count_distribution": {str(k): v for k, v in sorted(retained_horizon_distribution.items())},
        "cohort_retention_distribution": {"minimum": min(x["retained"] for x in cohort_stats), "median": sorted(x["retained"] for x in cohort_stats)[len(cohort_stats)//2], "maximum": max(x["retained"] for x in cohort_stats), "all_512": sum(x["retained"] == 512 for x in cohort_stats), "exactly_1": sum(x["retained"] == 1 for x in cohort_stats), "errors": sum(x["errors"] for x in cohort_stats)},
        "cohort_stats": cohort_stats,
        "symbol_stats": {k: dict(v) for k, v in sorted(symbol_stats.items())},
        "horizon_stats": {str(k): dict(v) for k, v in sorted(horizon_stats.items())},
        "strategy_stats": {k: {"input_rows": v["input_rows"], "retained": v["retained"], "dominated": v["dominated"], "unique_retained_structures": len(v["structures"])} for k, v in sorted(strategy_stats.items())},
        "objective_vector_rows": sum(1 for v in objective_vectors.values() if v > 1),
        "duplicate_objective_vector_groups": sum(v > 1 for v in objective_vectors.values()),
        "retained_tie_rows": sum(v for key, v in retained_vector_rows.items() if objective_vectors[key] > 1),
        "removed_tie_rows": sum(v - retained_vector_rows.get(key, 0) for key, v in objective_vectors.items() if v > 1),
        "dominator_failures": dominator_failures,
        "output_sha256": digest.hexdigest(),
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--decision-date", required=True)
    args = ap.parse_args()
    print(json.dumps(run(args.input, args.output, args.decision_date), sort_keys=True))
