from __future__ import annotations

"""Chronology-safe Historical Expectancy evidence attachment for one decision date.

This adapter does not select, rank, filter, or alter a Pareto population.  It
binds the accepted historical outcome and semantic operator-mapping authorities
to an explicit decision date and appends operator-level supporting evidence.
"""

import hashlib
import json
import math
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterable


ENGINE_ID = "signalforge_single_date_historical_expectancy_adapter_v100"
ENGINE_VERSION = "1.0.0"


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] * (upper - position) + ordered[upper] * (position - lower)


def _summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "mean": None, "median": None, "mad": None, "p05": None, "p95": None, "std": None, "probability_profit": None}
    median = statistics.median(values)
    return {
        "count": len(values),
        "mean": statistics.fmean(values),
        "median": median,
        "mad": statistics.median(abs(value - median) for value in values),
        "p05": _quantile(values, 0.05),
        "p95": _quantile(values, 0.95),
        "std": statistics.stdev(values) if len(values) > 1 else 0.0,
        "probability_profit": statistics.fmean(value > 0.0 for value in values),
    }


def _shrunken(operator_values: dict[str, list[float]], global_values: list[float]) -> dict[str, dict[str, Any]]:
    summaries = {operator: _summary(values) for operator, values in operator_values.items()}
    global_summary = _summary(global_values)
    populated = list(summaries.values())
    means = [float(item["mean"]) for item in populated]
    rates = [float(item["probability_profit"]) for item in populated]
    mean_tau2 = max((statistics.variance(means) if len(means) > 1 else 0.0) - statistics.fmean((float(item["std"]) ** 2) / int(item["count"]) for item in populated), 0.0)
    probability_tau2 = max((statistics.variance(rates) if len(rates) > 1 else 0.0) - statistics.fmean(float(item["probability_profit"]) * (1.0 - float(item["probability_profit"])) / int(item["count"]) for item in populated), 0.0)
    result: dict[str, dict[str, Any]] = {}
    for operator, item in summaries.items():
        count = int(item["count"])
        mean_variance = (float(item["std"]) ** 2) / count
        mean_weight = mean_tau2 / (mean_tau2 + mean_variance) if mean_tau2 + mean_variance else 0.0
        rate = float(item["probability_profit"])
        rate_variance = rate * (1.0 - rate) / count
        probability_weight = probability_tau2 / (probability_tau2 + rate_variance) if probability_tau2 + rate_variance else 0.0
        expected = mean_weight * float(item["mean"]) + (1.0 - mean_weight) * float(global_summary["mean"])
        probability = probability_weight * rate + (1.0 - probability_weight) * float(global_summary["probability_profit"])
        expected_se = math.sqrt(1.0 / ((1.0 / mean_tau2 if mean_tau2 else 0.0) + (1.0 / mean_variance if mean_variance else 0.0))) if mean_tau2 and mean_variance else 0.0
        probability_se = math.sqrt(1.0 / ((1.0 / probability_tau2 if probability_tau2 else 0.0) + (1.0 / rate_variance if rate_variance else 0.0))) if probability_tau2 and rate_variance else 0.0
        result[operator] = {
            "operator_complete_observation_count": count,
            "operator_historical_evidence_status": "OPERATOR_HISTORY_AVAILABLE",
            "operator_raw_mean_pnl": item["mean"], "operator_raw_median_pnl": item["median"],
            "operator_raw_mad_pnl": item["mad"], "operator_raw_p05_pnl": item["p05"],
            "operator_raw_p95_pnl": item["p95"], "operator_raw_std_pnl": item["std"],
            "operator_raw_probability_profit": item["probability_profit"],
            "shrunken_expected_pnl": expected,
            "shrunken_expected_pnl_lower95": expected - 1.96 * expected_se,
            "shrunken_expected_pnl_upper95": expected + 1.96 * expected_se,
            "shrunken_probability_profit": probability,
            "shrunken_probability_profit_lower95": max(0.0, probability - 1.96 * probability_se),
            "shrunken_probability_profit_upper95": min(1.0, probability + 1.96 * probability_se),
        }
    return result


def build_annotations(
    *, decision_date: str, pareto_path: Path, outcome_path: Path, mapping_path: Path,
    accepted_terminal_snapshot_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cutoff = date.fromisoformat(decision_date)
    mapping: dict[int, dict[str, Any]] = {}
    with mapping_path.open("r", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            mapping[int(row["source_row_index"])] = row

    counts = defaultdict(int)
    operator_values: dict[str, list[float]] = defaultdict(list)
    eligible_dates: list[str] = []
    with outcome_path.open("r", encoding="utf-8") as stream:
        for index, line in enumerate(stream):
            row = json.loads(line)
            materialized = row.get("_historical_outcome_materialization", {})
            status = materialized.get("outcome_status", row.get("historical_outcome_status"))
            complete = str(status).startswith("COMPLETE")
            counts["complete_source" if complete else "incomplete_source"] += 1
            if not complete:
                continue
            physical_exit_dates = [
                str(leg["exit_quote_date"])[:10] for leg in row.get("exit_legs", [])
                if leg.get("exit_quote_date")
            ]
            availability = row.get("outcome_availability_date") or row.get("outcome_date") or (max(physical_exit_dates) if physical_exit_dates else None)
            if not availability:
                counts["complete_missing_availability"] += 1
                continue
            if date.fromisoformat(str(availability)[:10]) > cutoff:
                counts["future_complete_excluded"] += 1
                continue
            mapped = mapping.get(index)
            if not mapped or not mapped.get("estimator_eligible") or not mapped.get("mapped_current_operator"):
                counts["eligible_mapping_failure"] += 1
                continue
            pnl = materialized.get("outcome_pnl", row.get("strategy_pnl"))
            if pnl is None or not math.isfinite(float(pnl)):
                counts["eligible_nonfinite_pnl"] += 1
                continue
            operator_values[str(mapped["mapped_current_operator"])].append(float(pnl))
            eligible_dates.append(str(availability)[:10])
            counts["chronological_complete_eligible"] += 1

    global_values = [value for values in operator_values.values() for value in values]
    snapshots = _shrunken(dict(operator_values), global_values) if global_values else {}
    snapshot_binding_mode = "RECOMPUTED_FROM_CHRONOLOGICALLY_ELIGIBLE_COMPLETE_OUTCOMES"
    if accepted_terminal_snapshot_path is not None and counts["future_complete_excluded"] == 0:
        snapshots = {}
        with accepted_terminal_snapshot_path.open("r", encoding="utf-8") as stream:
            for line in stream:
                accepted = json.loads(line)
                operator = str(accepted["current_operator"])
                snapshots[operator] = {
                    key: value for key, value in accepted.items()
                    if key.startswith("operator_") or key.startswith("shrunken_")
                }
        snapshot_binding_mode = "EXACT_ACCEPTED_TERMINAL_SNAPSHOT; ALL_COMPLETE_OUTCOMES_OBSERVABLE_BY_CUTOFF"
    retained: list[dict[str, Any]] = []
    all_input = retained_input = 0
    seen: set[tuple[str, int]] = set()
    with pareto_path.open("r", encoding="utf-8") as stream:
        for line in stream:
            all_input += 1
            row = json.loads(line)
            if row.get("pareto_disposition") != "RETAINED":
                continue
            retained_input += 1
            key = (str(row["candidate_key"]), int(row["horizon_days"]))
            if key in seen:
                counts["duplicate_retained_key"] += 1
            seen.add(key)
            operator = str(row["operator_id"])
            evidence = snapshots.get(operator)
            if evidence is None:
                evidence = {
                    "operator_complete_observation_count": 0,
                    "operator_historical_evidence_status": "NO_PRIOR_OPERATOR_HISTORY",
                    "operator_raw_mean_pnl": None, "operator_raw_median_pnl": None,
                    "operator_raw_mad_pnl": None, "operator_raw_p05_pnl": None,
                    "operator_raw_p95_pnl": None, "operator_raw_std_pnl": None,
                    "operator_raw_probability_profit": None, "shrunken_expected_pnl": None,
                    "shrunken_expected_pnl_lower95": None, "shrunken_expected_pnl_upper95": None,
                    "shrunken_probability_profit": None, "shrunken_probability_profit_lower95": None,
                    "shrunken_probability_profit_upper95": None,
                }
            output = dict(row)
            output["historical_expectancy_evidence"] = {
                **evidence,
                "as_of_decision_date": decision_date,
                "history_max_outcome_availability_date": max(eligible_dates) if eligible_dates else None,
                "historical_horizon_specific": False,
                "supporting_evidence_only": True,
                "live_selection_authority": False,
            }
            retained.append(output)
    diagnostics = {
        **dict(counts), "pareto_input_row_count": all_input,
        "retained_input_row_count": retained_input, "annotation_row_count": len(retained),
        "operators_with_history": sorted(operator for operator, evidence in snapshots.items() if int(evidence.get("operator_complete_observation_count", 0)) > 0),
        "operators_without_history": sorted(operator for operator in {row["operator_id"] for row in retained} if int(snapshots.get(operator, {}).get("operator_complete_observation_count", 0)) == 0),
        "global_complete_observation_count": len(global_values),
        "history_max_outcome_availability_date": max(eligible_dates) if eligible_dates else None,
        "snapshot_binding_mode": snapshot_binding_mode,
    }
    return retained, diagnostics


def serialized_sha256(rows: Iterable[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(_json_bytes(row))
    return digest.hexdigest()


def write_rows(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    with path.open("wb") as stream:
        for row in rows:
            stream.write(_json_bytes(row))
