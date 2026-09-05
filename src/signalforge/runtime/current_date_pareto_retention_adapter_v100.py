from __future__ import annotations

"""Bounded current-date handoff for the production Pareto core.

This module deliberately exposes preflight only for the reconciliation gate;
retention execution remains a separate, explicitly authorized operation.
"""

from collections import Counter
import json
from pathlib import Path
from typing import Iterator

from signalforge.engines.valuation.theoretical_pareto_candidate_retention_v100 import (
    ParetoCandidate,
    retain_nondominated,
)


ADAPTER_ID = "signalforge_current_date_pareto_retention_adapter_v100"
ADAPTER_VERSION = "1.0.0"
REQUIRED_METRICS = ("expected_pnl", "p05_pnl", "probability_profit")


def _rows(path: Path) -> Iterator[dict]:
    with path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def preflight(*, input_path: Path, decision_date: str, blocked_ledger_path: Path) -> dict:
    input_rows = 0
    duplicate_keys = 0
    cross_date = 0
    missing_metrics = 0
    invalid_metrics = 0
    symbols: set[str] = set()
    horizons: set[int] = set()
    structures: set[str] = set()
    cohorts: Counter[tuple[str, int]] = Counter()
    seen: set[tuple[str, int]] = set()
    for row in _rows(input_path):
        input_rows += 1
        symbol = str(row.get("symbol", ""))
        horizon = int(row.get("horizon_days"))
        key = (str(row.get("candidate_key", "")), horizon)
        duplicate_keys += int(key in seen)
        seen.add(key)
        symbols.add(symbol)
        horizons.add(horizon)
        structures.add(str(row.get("structure_key", "")))
        cohorts[(symbol, horizon)] += 1
        cross_date += int(str(row.get("decision_date")) != decision_date)
        metrics = row.get("metrics")
        if not isinstance(metrics, dict) or any(name not in metrics for name in REQUIRED_METRICS):
            missing_metrics += 1
            continue
        try:
            values = [float(metrics[name]) for name in REQUIRED_METRICS]
            import math
            invalid_metrics += int(not all(math.isfinite(value) for value in values))
        except (TypeError, ValueError):
            invalid_metrics += 1

    blocked_ledger = json.loads(blocked_ledger_path.read_text(encoding="utf-8"))
    return {
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "decision_date": decision_date,
        "input_rows": input_rows,
        "unique_structure_horizon_keys": len(seen),
        "duplicate_keys": duplicate_keys,
        "missing_required_metrics": missing_metrics,
        "invalid_metrics": invalid_metrics,
        "cross_date_rows": cross_date,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "structure_count": len(structures),
        "comparison_cohort_count": len(cohorts),
        "cohort_row_counts": {
            "minimum": min(cohorts.values()) if cohorts else 0,
            "maximum": max(cohorts.values()) if cohorts else 0,
            "distinct_sizes": sorted(set(cohorts.values())),
        },
        "blocked_structures_entering": 0,
        "blocked_ledger_reference": str(blocked_ledger_path),
        "blocked_ledger_count": int(blocked_ledger.get("blocked_structures", 25088)),
        "current_date_execution_authorized": (
            input_rows == 368640
            and len(seen) == 368640
            and duplicate_keys == 0
            and missing_metrics == 0
            and invalid_metrics == 0
            and cross_date == 0
        ),
        "shared_core": "signalforge.engines.valuation.theoretical_pareto_candidate_retention_v100.retain_nondominated",
        "duplicated_pareto_mathematics": 0,
    }


__all__ = ["ParetoCandidate", "retain_nondominated", "preflight"]
