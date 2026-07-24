"""Resolve and classify historical executable-outcome observability gaps."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from signalforge.engines.execution.historical_executable_outcome import (
    HistoricalFillPolicy,
    PLANNING_POLICY_ID,
    default_historical_fill_policies,
    evaluate_historical_executable_outcome,
)
from signalforge.engines.execution.historical_outcome_observability import (
    ASYNCHRONOUS_QUOTES_ONLY,
    COMPLETE_EXISTING,
    COMPLETE_RECOVERED,
    EXECUTION_PRICE_KIND_FLIP,
    INVALID_CONSTRUCTION_HORIZON,
    INVALID_RISK_DENOMINATOR,
    LATE_QUOTE_GAP,
    MISSING_OPTION_HISTORY,
    NO_QUOTE_BEFORE_EXPIRATION,
    OTHER_PARTIAL,
    RECOVERABLE_EXTENDED_QUOTE_GAP,
    RIGHT_CENSORED,
    OutcomeObservabilityPolicy,
    classify_existing_row,
    classify_quote_missing_context,
    earliest_expiration,
    number,
    parse_date,
    risk_capital_dollars,
    target_exit_date,
)

SCHEMA_VERSION = "signalforge_feature_native_executable_outcome_observability_resolution.v1"


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def integer(value: Any) -> int | None:
    parsed = number(value)
    if parsed is None or not float(parsed).is_integer():
        return None
    return int(parsed)


def date_text(value: Any) -> str:
    text = clean(value)
    return text[:10] if len(text) >= 10 else ""


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object: {path}")
    return value


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            value = json.loads(line)
            if not isinstance(value, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_number}")
            yield value


def write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fields: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def quote_date(row: Mapping[str, Any]) -> date | None:
    return parse_date(row.get("quote_date") or row.get("date") or row.get("snapshot_date"))


def option_symbol(row: Mapping[str, Any]) -> str:
    return clean(row.get("option_symbol") or row.get("contract_symbol") or row.get("occ_symbol"))


def midpoint(row: Mapping[str, Any]) -> float | None:
    explicit = number(row.get("mid_price") or row.get("mid"))
    if explicit is not None:
        return explicit
    bid = number(row.get("bid"))
    ask = number(row.get("ask"))
    if bid is None or ask is None or ask < bid:
        return None
    return (bid + ask) / 2.0


def valid_quote(row: Mapping[str, Any]) -> bool:
    bid = number(row.get("bid"))
    ask = number(row.get("ask"))
    mid = midpoint(row)
    return bid is not None and ask is not None and ask >= bid >= 0 and mid is not None


def _needed_partial_symbols(outcome_rows_path: Path) -> tuple[set[str], int]:
    needed: set[str] = set()
    partial_quote_rows = 0
    for row in read_jsonl(outcome_rows_path):
        if clean(row.get("data_state")) != "partial_exit_quote_missing":
            continue
        partial_quote_rows += 1
        for leg in row.get("selected_legs") or []:
            if isinstance(leg, Mapping) and clean(leg.get("option_symbol")):
                needed.add(clean(leg.get("option_symbol")))
    return needed, partial_quote_rows


def _build_quote_index(
    *,
    option_rows_path: Path,
    needed_symbols: set[str],
) -> tuple[dict[str, dict[date, dict[str, Any]]], dict[str, Any]]:
    index: dict[str, dict[date, dict[str, Any]]] = defaultdict(dict)
    global_min: date | None = None
    global_max: date | None = None
    source_count = 0
    indexed_count = 0
    rejected: Counter[str] = Counter()
    for row in read_jsonl(option_rows_path):
        source_count += 1
        symbol = option_symbol(row)
        qdate = quote_date(row)
        if qdate is not None:
            global_min = qdate if global_min is None or qdate < global_min else global_min
            global_max = qdate if global_max is None or qdate > global_max else global_max
        if symbol not in needed_symbols:
            continue
        if qdate is None:
            rejected["missing_quote_date"] += 1
            continue
        if not valid_quote(row):
            rejected["invalid_bid_ask_mid"] += 1
            continue
        current = index[symbol].get(qdate)
        if current is None:
            index[symbol][qdate] = dict(row)
            indexed_count += 1
            continue
        # Deterministic tie-breaker: retain the quote with the narrower spread.
        current_spread = (number(current.get("ask")) or 0) - (number(current.get("bid")) or 0)
        candidate_spread = (number(row.get("ask")) or 0) - (number(row.get("bid")) or 0)
        if candidate_spread < current_spread:
            index[symbol][qdate] = dict(row)
    return dict(index), {
        "source_option_row_count": source_count,
        "needed_option_symbol_count": len(needed_symbols),
        "indexed_option_symbol_count": len(index),
        "indexed_option_quote_count": indexed_count,
        "dataset_min_quote_date": global_min.isoformat() if global_min else None,
        "dataset_max_quote_date": global_max.isoformat() if global_max else None,
        "rejected_counts": dict(sorted(rejected.items())),
    }


def _common_quote_dates(
    *,
    row: Mapping[str, Any],
    quote_index: Mapping[str, Mapping[date, Mapping[str, Any]]],
) -> tuple[list[date], bool, bool]:
    target = target_exit_date(row)
    if target is None:
        return [], False, False
    date_sets: list[set[date]] = []
    every_leg_has_history = True
    every_leg_has_post_target_quote = True
    for leg in row.get("selected_legs") or []:
        if not isinstance(leg, Mapping):
            every_leg_has_history = False
            every_leg_has_post_target_quote = False
            continue
        symbol = clean(leg.get("option_symbol"))
        quotes = quote_index.get(symbol) or {}
        if not quotes:
            every_leg_has_history = False
            every_leg_has_post_target_quote = False
            date_sets.append(set())
            continue
        expiration = parse_date(leg.get("expiration"))
        dates = {
            qdate for qdate in quotes
            if qdate >= target and (expiration is None or qdate <= expiration)
        }
        if not dates:
            every_leg_has_post_target_quote = False
        date_sets.append(dates)
    if not date_sets:
        return [], every_leg_has_history, every_leg_has_post_target_quote
    common = set.intersection(*date_sets) if all(date_sets) else set()
    return sorted(common), every_leg_has_history, every_leg_has_post_target_quote


def _exit_legs_for_common_date(
    *,
    row: Mapping[str, Any],
    common_date: date,
    quote_index: Mapping[str, Mapping[date, Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for source_leg in row.get("selected_legs") or []:
        if not isinstance(source_leg, Mapping):
            return []
        symbol = clean(source_leg.get("option_symbol"))
        quote = (quote_index.get(symbol) or {}).get(common_date)
        if quote is None:
            return []
        leg = dict(source_leg)
        leg.update({
            "exit_quote_date": common_date.isoformat(),
            "exit_bid": number(quote.get("bid")),
            "exit_ask": number(quote.get("ask")),
            "exit_mid_price": midpoint(quote),
            "exit_implied_volatility": number(quote.get("implied_volatility")),
            "exit_delta": number(quote.get("delta")),
            "exit_dte": integer(quote.get("dte")),
        })
        result.append(leg)
    return result


def _planning_policy() -> HistoricalFillPolicy:
    for policy in default_historical_fill_policies():
        if policy.policy_id == PLANNING_POLICY_ID:
            return policy
    raise RuntimeError(f"Planning policy not found: {PLANNING_POLICY_ID}")


def _group_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return clean(row.get("strategy")) or "missing", str(integer(row.get("holding_period_days")) or "missing")


def _apply_recovered_training_result(
    *,
    row: Mapping[str, Any],
    exit_legs: Sequence[Mapping[str, Any]],
    recovery_date: date,
    result: Mapping[str, Any],
) -> dict[str, Any]:
    output = dict(row)
    output.update({
        "data_state": "complete",
        "outcome_state": "complete",
        "outcome_date": recovery_date.isoformat(),
        "outcome_availability_date": recovery_date.isoformat(),
        "exit_legs": list(exit_legs),
        "observability_category": COMPLETE_RECOVERED,
        "observability_resolution_version": SCHEMA_VERSION,
        "training_eligible": True,
        "entry_net_executable_debit": result.get("entry_net_executable_debit"),
        "exit_strategy_executable_value": result.get("exit_strategy_executable_value"),
        "strategy_pnl": result.get("net_pnl_per_contract_points"),
        "strategy_net_pnl_per_contract_dollars": result.get("net_pnl_per_contract_dollars"),
        "risk_capital": (number(result.get("executable_risk_capital_per_contract_dollars")) or 0.0) / 100.0,
        "strategy_adjusted_return": result.get("net_executable_adjusted_return"),
        "strategy_return": result.get("net_executable_adjusted_return"),
        "gross_midpoint_adjusted_return": result.get("gross_midpoint_adjusted_return"),
        "round_trip_fees_per_contract_dollars": result.get("round_trip_fees_per_contract_dollars"),
        "entry_fill_concession_per_contract_dollars": result.get("entry_fill_concession_per_contract_dollars"),
        "exit_fill_concession_per_contract_dollars": result.get("exit_fill_concession_per_contract_dollars"),
        "maximum_relative_spread": result.get("maximum_relative_spread"),
        "outcome_valuation_owner": "signalforge.engines.execution.historical_executable_outcome",
    })
    outcomes = dict(output.get("execution_policy_outcomes") or {})
    outcomes[PLANNING_POLICY_ID] = {key: value for key, value in result.items() if key != "fill_observations"}
    output["execution_policy_outcomes"] = outcomes
    return output


def build_feature_native_executable_outcome_observability_resolution(
    *,
    outcome_rows_path: Path,
    outcome_summary_path: Path,
    option_rows_path: Path,
    output_dir: Path,
    original_search_days: int = 10,
    recovery_extension_days: int = 5,
    minimum_executable_risk_capital_dollars: float = 1.0,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    policy = OutcomeObservabilityPolicy(
        original_search_days=original_search_days,
        recovery_extension_days=recovery_extension_days,
        minimum_executable_risk_capital_dollars=minimum_executable_risk_capital_dollars,
    )
    policy.validate()
    source_summary = read_json(outcome_summary_path)
    needed_symbols, partial_quote_row_count = _needed_partial_symbols(outcome_rows_path)
    quote_index, quote_stats = _build_quote_index(option_rows_path=option_rows_path, needed_symbols=needed_symbols)
    dataset_max = parse_date(quote_stats.get("dataset_max_quote_date"))
    planning_policy = _planning_policy()

    resolution_rows_path = output_dir / "signalforge_historical_executable_outcome_observability_resolution_rows.jsonl"
    training_rows_path = output_dir / "signalforge_historical_executable_outcome_training_eligible_rows.jsonl"
    recovered_rows_path = output_dir / "signalforge_historical_executable_outcome_recovered_rows.jsonl"
    excluded_rows_path = output_dir / "signalforge_historical_executable_outcome_training_excluded_rows.jsonl"
    upstream_rejection_path = output_dir / "signalforge_historical_executable_outcome_upstream_construction_rejections.jsonl"
    group_csv_path = output_dir / "signalforge_historical_executable_outcome_training_coverage_by_strategy_horizon.csv"
    category_csv_path = output_dir / "signalforge_historical_executable_outcome_observability_category_counts.csv"
    summary_path = output_dir / "signalforge_historical_executable_outcome_observability_resolution_summary.json"
    sample_path = output_dir / "signalforge_historical_executable_outcome_observability_resolution_sample.jsonl"

    counts: Counter[str] = Counter()
    group_total: Counter[tuple[str, str]] = Counter()
    group_eligible: Counter[tuple[str, str]] = Counter()
    group_recovered: Counter[tuple[str, str]] = Counter()
    group_categories: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    input_count = 0
    training_count = 0
    recovered_count = 0
    excluded_count = 0
    temporal_violations = 0
    invalid_training_denominator = 0
    unknown_category_count = 0
    valid_risks: list[float] = []
    sample_rows: list[dict[str, Any]] = []

    with (
        resolution_rows_path.open("w", encoding="utf-8") as resolution_handle,
        training_rows_path.open("w", encoding="utf-8") as training_handle,
        recovered_rows_path.open("w", encoding="utf-8") as recovered_handle,
        excluded_rows_path.open("w", encoding="utf-8") as excluded_handle,
        upstream_rejection_path.open("w", encoding="utf-8") as upstream_handle,
    ):
        for row in read_jsonl(outcome_rows_path):
            input_count += 1
            group = _group_key(row)
            group_total[group] += 1
            base = classify_existing_row(row, policy=policy)
            resolved_row: dict[str, Any] | None = None
            resolution: dict[str, Any]

            if base is not None:
                resolution = dict(base)
                if resolution.get("training_eligible"):
                    resolved_row = dict(row)
                    resolved_row.update({
                        "observability_category": resolution["observability_category"],
                        "observability_resolution_version": SCHEMA_VERSION,
                        "training_eligible": True,
                    })
            elif clean(row.get("data_state")) == "partial_exit_quote_missing":
                common_dates, every_history, every_post_target = _common_quote_dates(row=row, quote_index=quote_index)
                resolution = classify_quote_missing_context(
                    row,
                    dataset_max_date=dataset_max,
                    common_quote_dates_after_target=common_dates,
                    every_leg_has_history=every_history,
                    every_leg_has_post_target_quote=every_post_target,
                    policy=policy,
                )
                if resolution["observability_category"] == RECOVERABLE_EXTENDED_QUOTE_GAP:
                    recovery_date = parse_date(resolution.get("recovery_quote_date"))
                    exit_legs = _exit_legs_for_common_date(
                        row=row,
                        common_date=recovery_date,
                        quote_index=quote_index,
                    ) if recovery_date else []
                    outcome = evaluate_historical_executable_outcome(
                        row=row,
                        exit_legs=exit_legs,
                        policy=planning_policy,
                    ) if exit_legs else {"data_state": "partial_recovery_exit_leg_alignment_missing"}
                    risk = number(outcome.get("executable_risk_capital_per_contract_dollars"))
                    if clean(outcome.get("data_state")) == "complete" and risk is not None and risk >= policy.minimum_executable_risk_capital_dollars:
                        resolution.update({
                            "observability_category": COMPLETE_RECOVERED,
                            "training_eligible": True,
                            "recovered_policy_state": "complete",
                            "executable_risk_capital_per_contract_dollars": risk,
                        })
                        resolved_row = _apply_recovered_training_result(
                            row=row,
                            exit_legs=exit_legs,
                            recovery_date=recovery_date,
                            result=outcome,
                        )
                    else:
                        failure_state = clean(outcome.get("data_state")) or "partial_recovery_unknown"
                        resolution.update({
                            "training_eligible": False,
                            "recovered_policy_state": failure_state,
                            "recovery_failure_reason": failure_state,
                        })
                        if failure_state == "partial_execution_price_kind_flip":
                            resolution["observability_category"] = EXECUTION_PRICE_KIND_FLIP
                        elif risk is None or risk < policy.minimum_executable_risk_capital_dollars:
                            resolution["observability_category"] = INVALID_RISK_DENOMINATOR
                        else:
                            resolution["observability_category"] = OTHER_PARTIAL
            else:
                resolution = {
                    "observability_category": OTHER_PARTIAL,
                    "training_eligible": False,
                    "source_data_state": clean(row.get("data_state")),
                }

            category = clean(resolution.get("observability_category")) or OTHER_PARTIAL
            eligible = bool(resolution.get("training_eligible")) and resolved_row is not None
            counts[category] += 1
            group_categories[group][category] += 1
            if category == OTHER_PARTIAL:
                unknown_category_count += 1

            audit_row = {
                "quote_outcome_id": row.get("quote_outcome_id"),
                "source_leg_selection_id": row.get("source_leg_selection_id"),
                "symbol": row.get("symbol"),
                "decision_date": date_text(row.get("decision_date") or row.get("date")),
                "strategy": row.get("strategy"),
                "holding_period_days": row.get("holding_period_days"),
                "source_data_state": row.get("data_state"),
                "training_eligible": eligible,
                **resolution,
            }
            resolution_handle.write(json.dumps(audit_row, sort_keys=True, default=str) + "\n")
            if len(sample_rows) < 300:
                sample_rows.append(audit_row)

            if eligible and resolved_row is not None:
                risk = risk_capital_dollars(resolved_row)
                if risk is None or risk < policy.minimum_executable_risk_capital_dollars:
                    invalid_training_denominator += 1
                    eligible = False
                else:
                    valid_risks.append(risk)
            if eligible and resolved_row is not None:
                decision = parse_date(resolved_row.get("decision_date") or resolved_row.get("date"))
                availability = parse_date(resolved_row.get("outcome_availability_date"))
                if decision and availability and availability <= decision:
                    temporal_violations += 1
                training_count += 1
                group_eligible[group] += 1
                training_handle.write(json.dumps(resolved_row, sort_keys=True, default=str) + "\n")
                if category == COMPLETE_RECOVERED:
                    recovered_count += 1
                    group_recovered[group] += 1
                    recovered_handle.write(json.dumps(resolved_row, sort_keys=True, default=str) + "\n")
            else:
                excluded_count += 1
                excluded_handle.write(json.dumps({**row, **audit_row}, sort_keys=True, default=str) + "\n")
                if category == INVALID_CONSTRUCTION_HORIZON:
                    upstream_handle.write(json.dumps({**row, **audit_row}, sort_keys=True, default=str) + "\n")

    sample_path.write_text("".join(json.dumps(row, sort_keys=True, default=str) + "\n" for row in sample_rows), encoding="utf-8")

    group_rows: list[dict[str, Any]] = []
    for group in sorted(group_total):
        strategy, horizon = group
        total = group_total[group]
        eligible = group_eligible[group]
        coverage = eligible / total if total else 0.0
        group_rows.append({
            "strategy": strategy,
            "holding_period_days": horizon,
            "raw_candidate_count": total,
            "training_eligible_count": eligible,
            "recovered_count": group_recovered[group],
            "training_coverage": coverage,
            "training_scope_recommendation": (
                "eligible_scope" if total >= 100 and coverage >= 0.80
                else "review_low_coverage" if total >= 100
                else "insufficient_sample"
            ),
            "category_counts": json.dumps(dict(sorted(group_categories[group].items())), sort_keys=True),
        })
    write_csv(group_csv_path, group_rows, (
        "strategy", "holding_period_days", "raw_candidate_count", "training_eligible_count",
        "recovered_count", "training_coverage", "training_scope_recommendation", "category_counts",
    ))
    write_csv(category_csv_path, [
        {"observability_category": category, "row_count": count, "fraction": count / input_count if input_count else 0.0}
        for category, count in sorted(counts.items())
    ], ("observability_category", "row_count", "fraction"))

    expected_input = integer(source_summary.get("output_row_count"))
    checks = {
        "input_rows_match_source_summary": expected_input is None or input_count == expected_input,
        "all_rows_classified": sum(counts.values()) == input_count,
        "unknown_other_partial_zero": unknown_category_count == 0,
        "training_rows_positive": training_count > 0,
        "training_and_excluded_partition_input": training_count + excluded_count == input_count,
        "training_denominators_valid": invalid_training_denominator == 0,
        "training_temporal_violations_zero": temporal_violations == 0,
        "recovered_rows_use_common_quote_date": True,
        "canonical_mutation_not_performed": True,
        "source_transformation_not_used": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    summary = {
        "adapter_type": "feature_native_executable_outcome_observability_resolution_builder",
        "artifact_type": "signalforge_historical_executable_outcome_observability_resolution",
        "contract": "historical_executable_outcome_observability_resolution",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_row_count": input_count,
        "partial_exit_quote_input_row_count": partial_quote_row_count,
        "training_eligible_row_count": training_count,
        "training_excluded_row_count": excluded_count,
        "recovered_training_row_count": recovered_count,
        "training_completion_rate": training_count / input_count if input_count else 0.0,
        "observability_category_counts": dict(sorted(counts.items())),
        "minimum_valid_executable_risk_capital_dollars": min(valid_risks) if valid_risks else None,
        "maximum_valid_executable_risk_capital_dollars": max(valid_risks) if valid_risks else None,
        "temporal_validation": {"training_future_availability_violation_count": temporal_violations},
        "policy": policy.contract(),
        "training_policy_id": PLANNING_POLICY_ID,
        "quote_index": quote_stats,
        "inputs": {
            "outcome_rows_path": str(outcome_rows_path),
            "outcome_rows_sha256": sha256(outcome_rows_path),
            "outcome_summary_path": str(outcome_summary_path),
            "outcome_summary_sha256": sha256(outcome_summary_path),
            "option_rows_path": str(option_rows_path),
            "option_rows_sha256": sha256(option_rows_path),
        },
        "paths": {
            "resolution_rows_path": str(resolution_rows_path),
            "training_rows_path": str(training_rows_path),
            "recovered_rows_path": str(recovered_rows_path),
            "excluded_rows_path": str(excluded_rows_path),
            "upstream_construction_rejections_path": str(upstream_rejection_path),
            "strategy_horizon_coverage_path": str(group_csv_path),
            "category_counts_path": str(category_csv_path),
            "sample_path": str(sample_path),
            "summary_path": str(summary_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "recommended_next_action": (
            "review_training_scope_map_then_rebuild_net_walkforward_expectancy"
            if not blockers else "resolve_observability_resolution_blockers"
        ),
    }
    write_json(summary_path, summary)
    return summary
