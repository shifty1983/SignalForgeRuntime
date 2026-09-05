from __future__ import annotations

"""Single-date historical binding for the production Pareto engine."""

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Any, Iterable

from signalforge.engines.valuation.theoretical_pareto_candidate_retention_v100 import (
    ParetoCandidate,
    retain_nondominated,
)


ADAPTER_ID = "signalforge_single_date_historical_pareto_retention_adapter_v100"
ADAPTER_VERSION = "1.0.0"


def canonical(row: Any) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _iter_rows(path: Path) -> Iterable[dict]:
    with path.open("r", encoding="utf-8-sig") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def _p90(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.90 * len(ordered)) - 1)]


def transform(*, decision_date: str, valuation_path: Path, output_path: Path | None) -> dict:
    if not isinstance(decision_date, str) or len(decision_date) != 10:
        raise ValueError("decision_date must be an explicit ISO date")

    input_count = duplicate_input = objective_failures = date_failures = 0
    output_count = duplicate_output = unexpected_dispositions = dominance_failures = 0
    seen_input: set[tuple[str, int]] = set()
    seen_output: set[tuple[str, int]] = set()
    symbols: set[str] = set()
    horizons: set[int] = set()
    cohorts_seen: set[tuple[str, int]] = set()
    front_sizes: list[int] = []
    cohort_sizes: list[int] = []
    retained_by_horizon = Counter()
    operators_before = Counter()
    retained_by_operator = Counter()
    retained_total = dominated_total = 0
    digest = hashlib.sha256()
    out = output_path.open("w", encoding="utf-8", newline="\n") if output_path else None

    current_cohort = None
    cohort_rows: list[ParetoCandidate] = []

    def emit(cohort_key, candidates):
        nonlocal output_count, duplicate_output, unexpected_dispositions
        nonlocal dominance_failures, retained_total, dominated_total
        if not candidates:
            return
        if cohort_key in cohorts_seen:
            raise ValueError(f"noncontiguous duplicate cohort: {cohort_key}")
        cohorts_seen.add(cohort_key)
        result = retain_nondominated(candidates)
        cohort_sizes.append(result.candidate_count)
        front_sizes.append(result.retained_count)
        retained_total += result.retained_count
        dominated_total += result.dominated_count
        for decision in result.decisions:
            disposition = "RETAINED" if decision.pareto_retained else "DOMINATED"
            unexpected_dispositions += disposition not in {"RETAINED", "DOMINATED"}
            dominance_failures += int(decision.pareto_retained == decision.pareto_dominated)
            dominance_failures += int(decision.pareto_retained and decision.dominating_candidate_count != 0)
            dominance_failures += int(decision.pareto_dominated and decision.dominating_candidate_count <= 0)
            key = (decision.candidate_key, decision.horizon_days)
            duplicate_output += key in seen_output
            seen_output.add(key)
            output_count += 1
            if decision.pareto_retained:
                retained_by_horizon[decision.horizon_days] += 1
                retained_by_operator[decision.operator_id] += 1
            record = {
                "candidate_key": decision.candidate_key,
                "decision_date": decision_date,
                "symbol": decision.symbol,
                "horizon_days": decision.horizon_days,
                "operator_id": decision.operator_id,
                "objectives": {
                    "expected_pnl": decision.expected_pnl,
                    "p05_pnl": decision.p05_pnl,
                    "probability_profit": decision.probability_profit,
                },
                "pareto_disposition": disposition,
                "dominating_candidate_count": decision.dominating_candidate_count,
            }
            encoded = (canonical(record) + "\n").encode("utf-8")
            digest.update(encoded)
            if out:
                out.write(encoded.decode("utf-8"))

    try:
        for row in _iter_rows(valuation_path):
            input_count += 1
            candidate_key = str(row.get("candidate_key", ""))
            symbol = str(row.get("symbol", ""))
            horizon = int(row.get("horizon_days"))
            key = (candidate_key, horizon)
            duplicate_input += key in seen_input
            seen_input.add(key)
            symbols.add(symbol)
            horizons.add(horizon)
            operators_before[str(row.get("operator_id", ""))] += 1
            date_failures += str(row.get("provenance", {}).get("forecast_key", "")).split("|", 1)[0] != decision_date
            metrics = row.get("metrics", {})
            try:
                objectives = [float(metrics[name]) for name in ("expected_pnl", "p05_pnl", "probability_profit")]
                if not all(math.isfinite(x) for x in objectives):
                    raise ValueError("nonfinite")
            except Exception:
                objective_failures += 1
                continue
            cohort_key = (symbol, horizon)
            if current_cohort is not None and cohort_key != current_cohort:
                emit(current_cohort, cohort_rows)
                cohort_rows = []
            current_cohort = cohort_key
            cohort_rows.append(ParetoCandidate(candidate_key, symbol, horizon, str(row["operator_id"]), *objectives))
        emit(current_cohort, cohort_rows)
    finally:
        if out:
            out.close()

    expected_cohorts = {(s, h) for s in symbols for h in horizons}
    missing_dispositions = input_count - output_count
    return {
        "input_candidate_horizon_count": input_count,
        "physical_symbol_count": len(symbols),
        "horizon_count": len(horizons),
        "horizons": sorted(horizons),
        "cohort_count": len(cohorts_seen),
        "retained_count": retained_total,
        "dominated_count": dominated_total,
        "disposition_total": output_count,
        "duplicate_input_key_count": duplicate_input,
        "duplicate_output_key_count": duplicate_output,
        "missing_disposition_count": missing_dispositions,
        "unexpected_extra_disposition_count": max(0, output_count - input_count),
        "unexpected_disposition_value_count": unexpected_dispositions,
        "empty_cohort_count": len(expected_cohorts - cohorts_seen),
        "singleton_cohort_count": sum(size == 1 for size in cohort_sizes),
        "minimum_pareto_front_size": min(front_sizes),
        "median_pareto_front_size": statistics.median(front_sizes),
        "p90_pareto_front_size": _p90(front_sizes),
        "maximum_pareto_front_size": max(front_sizes),
        "retained_counts_by_horizon": {str(k): retained_by_horizon[k] for k in sorted(retained_by_horizon)},
        "production_operator_coverage_before_pareto": len(operators_before),
        "production_operators_before_pareto": sorted(operators_before),
        "retained_operator_coverage_after_pareto": len(retained_by_operator),
        "retained_counts_by_production_operator": dict(sorted(retained_by_operator.items())),
        "dominance_invariant_failure_count": dominance_failures,
        "objective_field_missing_or_nonfinite_failure_count": objective_failures,
        "decision_date_provenance_failure_count": date_failures,
        "canonical_output_sha256": digest.hexdigest(),
    }
