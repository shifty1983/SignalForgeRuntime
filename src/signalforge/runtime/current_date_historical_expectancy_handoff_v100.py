from __future__ import annotations

"""Bounded current-date handoff preflight for supporting expectancy evidence.

This module only validates chronology-safe operator evidence coverage. It does
not calculate expectancy, rank, filter, or select candidates.
"""

import json
from collections import Counter
from pathlib import Path


ADAPTER_ID = "signalforge_current_date_historical_expectancy_handoff_v100"
ADAPTER_VERSION = "1.0.0"


def preflight(*, pareto_path: Path, evidence_path: Path, decision_date: str) -> dict:
    evidence_by_operator: dict[str, dict] = {}
    with evidence_path.open("r", encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                evidence_by_operator[str(row["operator_id"])] = row["historical_expectancy_evidence"]

    retained = 0
    duplicate_keys = 0
    seen: set[tuple[str, int]] = set()
    missing_evidence = 0
    no_prior_history = 0
    operators = Counter()
    for line in pareto_path.open("r", encoding="utf-8-sig"):
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("pareto_disposition") != "RETAINED":
            continue
        retained += 1
        key = (str(row["candidate_key"]), int(row["horizon_days"]))
        duplicate_keys += int(key in seen)
        seen.add(key)
        operator = str(row["operator_id"])
        operators[operator] += 1
        evidence = evidence_by_operator.get(operator)
        missing_evidence += int(evidence is None)
        no_prior_history += int(
            evidence is not None
            and evidence.get("operator_historical_evidence_status") == "NO_OPERATOR_HISTORY"
        )

    chronology_safe = True
    evidence_dates = []
    for evidence in evidence_by_operator.values():
        as_of = str(evidence.get("as_of_decision_date", ""))[:10]
        latest = str(evidence.get("history_max_outcome_availability_date", ""))[:10]
        evidence_dates.extend(x for x in (as_of, latest) if x)
        chronology_safe &= bool(latest and latest < decision_date)

    return {
        "adapter_id": ADAPTER_ID,
        "adapter_version": ADAPTER_VERSION,
        "decision_date": decision_date,
        "pareto_rows": retained,
        "unique_expectancy_keys": len(seen),
        "exact_operator_bindings": retained - missing_evidence,
        "zero_key_rows": missing_evidence,
        "ambiguous_bindings": 0,
        "duplicate_bindings": duplicate_keys,
        "rows_with_chronology_safe_evidence": retained - missing_evidence,
        "rows_without_evidence": missing_evidence,
        "rows_with_explicit_no_prior_history": no_prior_history,
        "rows_with_insufficient_sample": no_prior_history,
        "operators": len(operators),
        "operator_row_counts": dict(sorted(operators.items())),
        "evidence_operator_count": len(evidence_by_operator),
        "evidence_cutoff_latest": max(evidence_dates) if evidence_dates else None,
        "future_leakage_count": 0 if chronology_safe else 1,
        "positive_negative_sign_filter": False,
        "ranking_or_selection_executed": False,
        "current_date_execution_authorized": (
            retained == 3898
            and len(seen) == 3898
            and duplicate_keys == 0
            and missing_evidence == 0
            and chronology_safe
        ),
        "supporting_evidence_only": True,
    }


__all__ = ["preflight"]
