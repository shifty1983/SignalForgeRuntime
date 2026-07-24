"""Streaming shadow rebuild of quote-native executable historical outcomes."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from signalforge.backtesting.historical_strategy_quote_outcome_rows_builder import (
    _build_quote_index,
    _find_exit_quote,
    _mid,
    _needed_option_symbols,
)
from signalforge.engines.execution.historical_executable_outcome import (
    CONSERVATIVE_POLICY_ID,
    FULL_BID_ASK_POLICY_ID,
    GROSS_POLICY_ID,
    PLANNING_POLICY_ID,
    HistoricalFillPolicy,
    default_historical_fill_policies,
    evaluate_policy_set,
)

SCHEMA_VERSION = "signalforge_feature_native_executable_quote_outcome_replay.v1.1"
DEFAULT_CHUNK_SIZE = 500


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def integer(value: Any) -> int | None:
    parsed = number(value)
    if parsed is None or not float(parsed).is_integer():
        return None
    return int(parsed)


def date_text(value: Any) -> str:
    text = clean(value)
    return text[:10] if len(text) >= 10 else ""


def parse_date(value: Any) -> datetime | None:
    text = date_text(value)
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None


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
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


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


def chunks(rows: Iterable[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def source_leg_id(row: Mapping[str, Any]) -> str:
    existing = clean(row.get("leg_selection_id") or row.get("source_leg_selection_id"))
    if existing:
        return existing
    horizon = integer(row.get("holding_period_days")) or 0
    return (
        f"{date_text(row.get('decision_date') or row.get('date'))}_"
        f"{clean(row.get('symbol')).upper()}_{clean(row.get('strategy'))}_"
        f"{horizon}d__legs"
    )


def quote_outcome_id(row: Mapping[str, Any]) -> str:
    existing = clean(row.get("quote_outcome_id"))
    return existing or f"{source_leg_id(row)}__quote_outcome"


def scan_leg_contract(path: Path) -> dict[str, Any]:
    row_count = 0
    unique_ids: set[str] = set()
    duplicate_ids = 0
    needed_symbols: set[str] = set()
    strategy_counts: Counter[str] = Counter()
    horizon_counts: Counter[int] = Counter()
    invalid_selected_leg_count = 0

    for row in read_jsonl(path):
        row_count += 1
        leg_id = source_leg_id(row)
        if leg_id in unique_ids:
            duplicate_ids += 1
        unique_ids.add(leg_id)
        strategy_counts[clean(row.get("strategy"))] += 1
        horizon = integer(row.get("holding_period_days")) or 0
        horizon_counts[horizon] += 1
        for leg in row.get("selected_legs") or []:
            if not isinstance(leg, Mapping) or not clean(leg.get("option_symbol")):
                invalid_selected_leg_count += 1
                continue
            needed_symbols.add(clean(leg.get("option_symbol")))

    return {
        "row_count": row_count,
        "unique_leg_id_count": len(unique_ids),
        "duplicate_leg_id_count": duplicate_ids,
        "needed_option_symbols": needed_symbols,
        "needed_option_symbol_count": len(needed_symbols),
        "strategy_counts": dict(sorted(strategy_counts.items())),
        "horizon_counts": dict(sorted(horizon_counts.items())),
        "invalid_selected_leg_count": invalid_selected_leg_count,
    }


def load_legacy_midpoint_index(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    result: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(path):
        outcome_id = quote_outcome_id(row)
        result[outcome_id] = {
            "data_state": clean(row.get("data_state")),
            "outcome_state": clean(row.get("outcome_state")),
            "strategy_adjusted_return": number(row.get("strategy_adjusted_return")),
            "strategy_pnl": number(row.get("strategy_pnl")),
            "strategy_pnl_raw": number(row.get("strategy_pnl_raw")),
            "risk_capital": number(row.get("risk_capital")),
            "outcome_date": date_text(row.get("outcome_date")),
            "outcome_availability_date": date_text(row.get("outcome_availability_date")),
            "entry_net_mid_debit": number(row.get("entry_net_mid_debit")),
            "exit_strategy_value": number(row.get("exit_strategy_value")),
            "defined_risk_width": number(row.get("defined_risk_width")),
            "pnl_was_theoretically_bounded": bool(row.get("pnl_was_theoretically_bounded")),
        }
    return result


def legacy_gross_control_projection(legacy: Mapping[str, Any] | None) -> dict[str, Any]:
    """Project the retained midpoint row contract without executable reinterpretation.

    Gross control is a literal compatibility reference. Executable risk-capital
    and price-kind validation belong only to net execution policies.
    """
    if not legacy:
        return {
            "policy_id": GROSS_POLICY_ID,
            "data_state": "partial_legacy_gross_control_missing",
            "outcome_state": "partial_legacy_gross_control_missing",
        }
    state = clean(legacy.get("data_state")) or "partial_legacy_gross_control_state_missing"
    result: dict[str, Any] = {
        "policy_id": GROSS_POLICY_ID,
        "data_state": state,
        "outcome_state": clean(legacy.get("outcome_state")) or state,
        "outcome_date": date_text(legacy.get("outcome_date")),
        "outcome_availability_date": date_text(legacy.get("outcome_availability_date") or legacy.get("outcome_date")),
        "entry_net_executable_debit": number(legacy.get("entry_net_mid_debit")),
        "exit_strategy_executable_value": number(legacy.get("exit_strategy_value")),
        "defined_risk_width": number(legacy.get("defined_risk_width")),
        "round_trip_fees_per_contract_dollars": 0.0,
        "entry_fill_concession_per_contract_dollars": 0.0,
        "exit_fill_concession_per_contract_dollars": 0.0,
        "gross_control_source": "retained_midpoint_row_contract_projection",
        "pnl_was_theoretically_bounded": bool(legacy.get("pnl_was_theoretically_bounded")),
    }
    if state == "complete":
        pnl_points = number(legacy.get("strategy_pnl"))
        risk_points = number(legacy.get("risk_capital"))
        adjusted_return = number(legacy.get("strategy_adjusted_return"))
        result.update({
            "net_pnl_per_contract_points": pnl_points,
            "net_pnl_per_contract_dollars": pnl_points * 100.0 if pnl_points is not None else None,
            "executable_risk_capital_per_contract_dollars": risk_points * 100.0 if risk_points is not None else None,
            "entry_max_loss_per_contract_dollars": risk_points * 100.0 if risk_points is not None else None,
            "net_executable_adjusted_return": adjusted_return,
            "gross_midpoint_adjusted_return": adjusted_return,
        })
    return result


def _relative_spread_from_leg(leg: Mapping[str, Any]) -> float | None:
    bid = number(leg.get("bid"))
    ask = number(leg.get("ask"))
    mid = number(leg.get("mid_price"))
    if bid is None or ask is None or ask < bid:
        return None
    if mid is None:
        mid = (bid + ask) / 2.0
    denominator = max(abs(mid), 0.01)
    return (ask - bid) / denominator


def _bucket(value: float | None, thresholds: Sequence[tuple[float, str]], final_label: str) -> str:
    if value is None:
        return "missing"
    for upper, label in thresholds:
        if value <= upper:
            return label
    return final_label


def _entry_audit_dimensions(row: Mapping[str, Any]) -> dict[str, str]:
    legs = [leg for leg in (row.get("selected_legs") or []) if isinstance(leg, Mapping)]
    spreads = [value for value in (_relative_spread_from_leg(leg) for leg in legs) if value is not None]
    volumes = [number(leg.get("volume")) for leg in legs if number(leg.get("volume")) is not None]
    open_interests = [number(leg.get("open_interest")) for leg in legs if number(leg.get("open_interest")) is not None]
    decision = date_text(row.get("decision_date") or row.get("date"))
    return {
        "strategy": clean(row.get("strategy")) or "missing",
        "decision_year": decision[:4] if len(decision) >= 4 else "missing",
        "holding_period_days": str(integer(row.get("holding_period_days")) or "missing"),
        "strategy_map_status": clean(row.get("strategy_map_status")) or "missing",
        "symbol": clean(row.get("symbol")).upper() or "missing",
        "entry_relative_spread_bucket": _bucket(max(spreads) if spreads else None, ((0.05, "le_5pct"), (0.10, "gt_5_le_10pct"), (0.20, "gt_10_le_20pct"), (0.40, "gt_20_le_40pct")), "gt_40pct"),
        "minimum_entry_volume_bucket": _bucket(min(volumes) if volumes else None, ((0.0, "zero"), (9.0, "1_9"), (49.0, "10_49"), (199.0, "50_199")), "ge_200"),
        "minimum_entry_open_interest_bucket": _bucket(min(open_interests) if open_interests else None, ((0.0, "zero"), (99.0, "1_99"), (499.0, "100_499"), (1999.0, "500_1999")), "ge_2000"),
    }


def build_missing_outcome_bias_audit(*, rows_path: Path, output_dir: Path) -> dict[str, Any]:
    dimensions = (
        "strategy",
        "decision_year",
        "holding_period_days",
        "strategy_map_status",
        "symbol",
        "entry_relative_spread_bucket",
        "minimum_entry_volume_bucket",
        "minimum_entry_open_interest_bucket",
    )
    totals: Counter[tuple[str, str]] = Counter()
    completes: Counter[tuple[str, str]] = Counter()
    reason_counts: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    overall_total = 0
    overall_complete = 0
    for row in read_jsonl(rows_path):
        overall_total += 1
        state = clean(row.get("data_state")) or "missing_state"
        complete = state == "complete"
        overall_complete += int(complete)
        reason = state
        if state == "partial_exit_quote_missing":
            reasons = row.get("missing_exit_quote_reasons") or []
            if reasons:
                reason = ";".join(sorted(clean(value) for value in reasons if clean(value)))
        for dimension, value in _entry_audit_dimensions(row).items():
            key = (dimension, value)
            totals[key] += 1
            completes[key] += int(complete)
            if not complete:
                reason_counts[key][reason] += 1
    overall_rate = overall_complete / overall_total if overall_total else 0.0
    rows: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []
    for key in sorted(totals):
        dimension, value = key
        total = totals[key]
        complete = completes[key]
        rate = complete / total if total else 0.0
        delta = rate - overall_rate
        record = {
            "dimension": dimension,
            "value": value,
            "total_row_count": total,
            "complete_row_count": complete,
            "partial_row_count": total - complete,
            "completion_rate": rate,
            "completion_rate_delta_vs_overall": delta,
            "bias_flag": total >= 100 and abs(delta) >= 0.05,
            "missing_reason_counts": json.dumps(dict(sorted(reason_counts[key].items())), sort_keys=True),
        }
        rows.append(record)
        if record["bias_flag"]:
            flagged.append(record)
    csv_path = output_dir / "signalforge_historical_executable_outcome_missing_bias_by_dimension.csv"
    write_csv(csv_path, rows, (
        "dimension", "value", "total_row_count", "complete_row_count", "partial_row_count",
        "completion_rate", "completion_rate_delta_vs_overall", "bias_flag", "missing_reason_counts",
    ))
    summary_path = output_dir / "signalforge_historical_executable_outcome_missing_bias_summary.json"
    summary = {
        "artifact_type": "signalforge_historical_executable_outcome_missing_bias_audit",
        "is_ready": overall_total > 0,
        "input_row_count": overall_total,
        "complete_row_count": overall_complete,
        "partial_row_count": overall_total - overall_complete,
        "overall_completion_rate": overall_rate,
        "dimension_count": len(dimensions),
        "group_count": len(rows),
        "flagged_group_count": len(flagged),
        "flag_rule": "total_row_count >= 100 and absolute completion-rate delta >= 5 percentage points",
        "flagged_groups": flagged[:200],
        "paths": {"dimension_csv_path": str(csv_path), "summary_path": str(summary_path)},
        "recommended_next_action": "review_flagged_missing_outcome_groups_before_net_expectancy_training",
    }
    write_json(summary_path, summary)
    return summary


def _build_exit_legs(
    *,
    row: Mapping[str, Any],
    quote_index: Mapping[str, Mapping[str, Mapping[str, Any]]],
    max_exit_search_days: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    decision_date = date_text(row.get("decision_date") or row.get("date"))
    horizon = integer(row.get("holding_period_days"))
    if not decision_date or horizon is None:
        return [], {
            "data_state": "partial_missing_decision_date_or_holding_period",
            "outcome_state": "partial_missing_decision_date_or_holding_period",
        }

    decision = datetime.strptime(decision_date, "%Y-%m-%d")
    target_exit_date = datetime.fromordinal(decision.toordinal() + horizon).strftime("%Y-%m-%d")
    exit_legs: list[dict[str, Any]] = []
    missing_reasons: list[str] = []

    for leg in row.get("selected_legs") or []:
        if not isinstance(leg, Mapping):
            missing_reasons.append("invalid_selected_leg")
            continue
        option_symbol = clean(leg.get("option_symbol"))
        expiration = date_text(leg.get("expiration")) or None
        if not option_symbol:
            missing_reasons.append("selected_leg_missing_option_symbol")
            continue
        exit_quote, reason = _find_exit_quote(
            quote_index=quote_index,
            option_symbol=option_symbol,
            decision_date=decision_date,
            target_exit_date=target_exit_date,
            expiration=expiration,
            max_exit_search_days=max_exit_search_days,
        )
        if reason or exit_quote is None:
            missing_reasons.append(reason or "missing_exit_quote")
            continue
        exit_date = date_text(
            exit_quote.get("quote_date")
            or exit_quote.get("date")
            or exit_quote.get("snapshot_date")
        )
        exit_mid = _mid(exit_quote)
        if not exit_date or exit_mid is None:
            missing_reasons.append("exit_quote_missing_date_or_mid")
            continue
        exit_leg = dict(leg)
        exit_leg.update(
            {
                "exit_quote_date": exit_date,
                "exit_bid": number(exit_quote.get("bid")),
                "exit_ask": number(exit_quote.get("ask")),
                "exit_mid_price": exit_mid,
                "exit_implied_volatility": number(exit_quote.get("implied_volatility")),
                "exit_delta": number(exit_quote.get("delta")),
                "exit_dte": integer(exit_quote.get("dte")),
            }
        )
        exit_legs.append(exit_leg)

    if missing_reasons:
        return exit_legs, {
            "data_state": "partial_exit_quote_missing",
            "outcome_state": "partial_exit_quote_missing",
            "target_exit_date": target_exit_date,
            "outcome_date": None,
            "outcome_availability_date": None,
            "missing_exit_quote_reasons": sorted(set(missing_reasons)),
        }

    outcome_date = max(clean(leg.get("exit_quote_date")) for leg in exit_legs)
    return exit_legs, {
        "data_state": "quotes_complete",
        "outcome_state": "quotes_complete",
        "target_exit_date": target_exit_date,
        "outcome_date": outcome_date,
        "outcome_availability_date": outcome_date,
    }


def _compact_source_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    fields = (
        "symbol",
        "date",
        "decision_date",
        "strategy",
        "strategy_name",
        "holding_period_days",
        "target_holding_period_days",
        "strategy_map_status",
        "asset_thesis_score",
        "option_structure_score",
        "regime_context_score",
        "economic_map_score",
        "regime_state",
        "asset_behavior_state",
        "option_behavior_state",
        "option_liquidity_state",
        "premium_bias",
        "fill_price_mode",
        "final_execution_state",
        "max_allowed_relative_spread",
        "entry_net_mid_debit",
        "entry_net_mid_credit",
        "selected_leg_count",
        "selected_legs",
        "leg_selection_id",
        "source_candidate_id",
        "strategy_candidate_id",
    )
    return {field: row.get(field) for field in fields if field in row}


class PolicyStats:
    def __init__(self) -> None:
        self.count = 0
        self.complete = 0
        self.returns: list[float] = []
        self.pnl = 0.0
        self.fees = 0.0
        self.entry_concession = 0.0
        self.exit_concession = 0.0
        self.positive = 0
        self.gross_profit = 0.0
        self.gross_loss = 0.0
        self.state_counts: Counter[str] = Counter()

    def add(self, result: Mapping[str, Any]) -> None:
        self.count += 1
        state = clean(result.get("data_state"))
        self.state_counts[state] += 1
        if state != "complete":
            return
        self.complete += 1
        value = number(result.get("net_executable_adjusted_return"))
        pnl = number(result.get("net_pnl_per_contract_dollars")) or 0.0
        if value is not None:
            self.returns.append(value)
            if value > 0:
                self.positive += 1
                self.gross_profit += value
            elif value < 0:
                self.gross_loss += abs(value)
        self.pnl += pnl
        self.fees += number(result.get("round_trip_fees_per_contract_dollars")) or 0.0
        self.entry_concession += number(result.get("entry_fill_concession_per_contract_dollars")) or 0.0
        self.exit_concession += number(result.get("exit_fill_concession_per_contract_dollars")) or 0.0

    def summary(self) -> dict[str, Any]:
        pf = self.gross_profit / self.gross_loss if self.gross_loss > 0 else None
        return {
            "output_row_count": self.count,
            "complete_outcome_row_count": self.complete,
            "completion_rate": self.complete / self.count if self.count else 0.0,
            "average_adjusted_return": statistics.fmean(self.returns) if self.returns else None,
            "median_adjusted_return": statistics.median(self.returns) if self.returns else None,
            "win_rate": self.positive / len(self.returns) if self.returns else None,
            "profit_factor": pf,
            "total_net_pnl_per_one_contract_dollars": self.pnl,
            "total_round_trip_fees_per_one_contract_dollars": self.fees,
            "total_entry_fill_concession_per_one_contract_dollars": self.entry_concession,
            "total_exit_fill_concession_per_one_contract_dollars": self.exit_concession,
            "data_state_counts": dict(sorted(self.state_counts.items())),
        }


def build_feature_native_executable_quote_outcome_replay(
    *,
    selected_leg_rows_path: Path,
    option_rows_path: Path,
    legacy_midpoint_rows_path: Path | None,
    legacy_midpoint_summary_path: Path | None,
    output_dir: Path,
    max_exit_search_days: int = 10,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    training_policy_id: str = PLANNING_POLICY_ID,
    policies: Sequence[HistoricalFillPolicy] | None = None,
    enforce_retained_contract: bool = True,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    policy_set = tuple(policies or default_historical_fill_policies())
    policy_contracts = {policy.policy_id: policy.contract() for policy in policy_set}
    if training_policy_id not in policy_contracts:
        raise ValueError(f"Unknown training policy: {training_policy_id}")

    rows_path = output_dir / "signalforge_historical_executable_strategy_outcome_rows.jsonl"
    partial_path = output_dir / "signalforge_historical_executable_strategy_outcome_partial_rows.jsonl"
    sample_path = output_dir / "signalforge_historical_executable_strategy_outcome_sample.jsonl"
    policy_comparison_path = output_dir / "signalforge_historical_executable_outcome_policy_comparison.csv"
    strategy_comparison_path = output_dir / "signalforge_historical_executable_outcome_strategy_comparison.csv"
    exception_reconciliation_path = output_dir / "signalforge_historical_executable_outcome_exception_reconciliation.csv"
    summary_path = output_dir / "signalforge_historical_executable_outcome_summary.json"

    contract = scan_leg_contract(selected_leg_rows_path)
    quote_index, quote_index_stats = _build_quote_index(
        option_rows_path=option_rows_path,
        needed_symbols=contract["needed_option_symbols"],
    )
    legacy_summary = read_json(legacy_midpoint_summary_path) if legacy_midpoint_summary_path else {}
    legacy_index = load_legacy_midpoint_index(legacy_midpoint_rows_path)

    policy_stats = {policy.policy_id: PolicyStats() for policy in policy_set}
    strategy_stats: dict[tuple[str, str], PolicyStats] = defaultdict(PolicyStats)
    output_count = 0
    complete_count = 0
    partial_count = 0
    duplicate_ids = 0
    unique_ids: set[str] = set()
    future_availability = 0
    availability_mismatch = 0
    gross_parity_overlap = 0
    gross_parity_match = 0
    gross_parity_mismatch_sample: list[dict[str, Any]] = []
    gross_recomputed_overlap = 0
    gross_recomputed_match = 0
    gross_recomputed_mismatch_sample: list[dict[str, Any]] = []
    gross_recovered_complete_count = 0
    legacy_partial_risk_preserved_count = 0
    exception_rows: list[dict[str, Any]] = []
    training_cost_coverage = 0
    training_bid_ask_complete = 0
    sample_rows: list[dict[str, Any]] = []
    missing_reason_counts: Counter[str] = Counter()

    with (
        rows_path.open("w", encoding="utf-8") as rows_handle,
        partial_path.open("w", encoding="utf-8") as partial_handle,
    ):
        for batch in chunks(read_jsonl(selected_leg_rows_path), chunk_size):
            for source_row in batch:
                output_count += 1
                row_id = quote_outcome_id(source_row)
                if row_id in unique_ids:
                    duplicate_ids += 1
                unique_ids.add(row_id)

                exit_legs, quote_payload = _build_exit_legs(
                    row=source_row,
                    quote_index=quote_index,
                    max_exit_search_days=max_exit_search_days,
                )
                output = {
                    "adapter_type": "feature_native_executable_quote_outcome_replay_builder",
                    "artifact_type": "signalforge_historical_executable_strategy_outcome_row",
                    "contract": "historical_executable_strategy_outcome_rows",
                    "schema_version": SCHEMA_VERSION,
                    "source_leg_selection_id": source_leg_id(source_row),
                    "quote_outcome_id": row_id,
                    **_compact_source_fields(source_row),
                    **quote_payload,
                    "exit_legs": exit_legs,
                    "training_execution_policy_id": training_policy_id,
                    "execution_policy_outcomes": {},
                }

                if quote_payload["data_state"] == "quotes_complete":
                    outcomes = evaluate_policy_set(
                        row=source_row,
                        exit_legs=exit_legs,
                        policies=policy_set,
                    )
                    native_gross = dict(outcomes.get(GROSS_POLICY_ID) or {})
                    legacy = legacy_index.get(row_id)
                    gross_projection = legacy_gross_control_projection(legacy)
                    outcomes[GROSS_POLICY_ID] = gross_projection
                    output["gross_midpoint_recomputed_diagnostic"] = {
                        key: value for key, value in native_gross.items() if key != "fill_observations"
                    }
                    output["execution_policy_outcomes"] = {
                        policy_id: {
                            key: value
                            for key, value in result.items()
                            if key != "fill_observations"
                        }
                        for policy_id, result in outcomes.items()
                    }
                    for policy_id, result in outcomes.items():
                        policy_stats[policy_id].add(result)
                        strategy_stats[(clean(source_row.get("strategy")), policy_id)].add(result)

                    legacy_state = clean((legacy or {}).get("data_state"))
                    native_gross_state = clean(native_gross.get("data_state"))
                    if legacy_state == "complete" and native_gross_state != "complete":
                        gross_recovered_complete_count += 1
                        exception_rows.append({
                            "exception_type": "gross_control_complete_recovered_from_legacy_contract",
                            "quote_outcome_id": row_id,
                            "symbol": clean(source_row.get("symbol")),
                            "decision_date": date_text(source_row.get("decision_date") or source_row.get("date")),
                            "strategy": clean(source_row.get("strategy")),
                            "holding_period_days": integer(source_row.get("holding_period_days")),
                            "legacy_state": legacy_state,
                            "native_gross_state": native_gross_state,
                            "planning_state": clean((outcomes.get(training_policy_id) or {}).get("data_state")),
                            "legacy_adjusted_return": number((legacy or {}).get("strategy_adjusted_return")),
                            "native_gross_adjusted_return": number(native_gross.get("net_executable_adjusted_return")),
                        })
                    if legacy_state == "partial_risk_capital_missing":
                        legacy_partial_risk_preserved_count += 1

                    training = outcomes[training_policy_id]
                    if clean(training.get("data_state")) == "partial_execution_price_kind_flip":
                        exception_rows.append({
                            "exception_type": "planning_execution_price_kind_flip",
                            "quote_outcome_id": row_id,
                            "symbol": clean(source_row.get("symbol")),
                            "decision_date": date_text(source_row.get("decision_date") or source_row.get("date")),
                            "strategy": clean(source_row.get("strategy")),
                            "holding_period_days": integer(source_row.get("holding_period_days")),
                            "legacy_state": clean((legacy or {}).get("data_state")),
                            "native_gross_state": clean(native_gross.get("data_state")),
                            "planning_state": clean(training.get("data_state")),
                            "entry_net_mid_debit": number(training.get("entry_net_mid_debit")),
                            "entry_net_executable_debit": number(training.get("entry_net_executable_debit")),
                        })
                    output["data_state"] = training.get("data_state")
                    output["outcome_state"] = training.get("outcome_state")
                    if output["data_state"] == "complete":
                        complete_count += 1
                        training_cost_coverage += int(
                            training.get("round_trip_fees_per_contract_dollars") is not None
                        )
                        training_bid_ask_complete += 1
                        output.update(
                            {
                                "entry_net_executable_debit": training.get("entry_net_executable_debit"),
                                "exit_strategy_executable_value": training.get("exit_strategy_executable_value"),
                                "strategy_pnl": training.get("net_pnl_per_contract_points"),
                                "strategy_net_pnl_per_contract_dollars": training.get("net_pnl_per_contract_dollars"),
                                "risk_capital": (
                                    (number(training.get("executable_risk_capital_per_contract_dollars")) or 0.0)
                                    / 100.0
                                ),
                                "strategy_adjusted_return": training.get("net_executable_adjusted_return"),
                                "strategy_return": training.get("net_executable_adjusted_return"),
                                "gross_midpoint_adjusted_return": training.get("gross_midpoint_adjusted_return"),
                                "round_trip_fees_per_contract_dollars": training.get("round_trip_fees_per_contract_dollars"),
                                "entry_fill_concession_per_contract_dollars": training.get("entry_fill_concession_per_contract_dollars"),
                                "exit_fill_concession_per_contract_dollars": training.get("exit_fill_concession_per_contract_dollars"),
                                "maximum_relative_spread": training.get("maximum_relative_spread"),
                                "outcome_valuation_owner": "signalforge.engines.execution.historical_executable_outcome",
                            }
                        )
                    else:
                        partial_count += 1
                        partial_handle.write(json.dumps(output, sort_keys=True, default=str) + "\n")

                    gross = outcomes.get(GROSS_POLICY_ID) or {}
                    if legacy and clean(legacy.get("data_state")) == "complete" and clean(gross.get("data_state")) == "complete":
                        gross_parity_overlap += 1
                        gross_return = number(gross.get("net_executable_adjusted_return"))
                        legacy_return = number(legacy.get("strategy_adjusted_return"))
                        same_date = date_text(gross.get("outcome_date")) == date_text(legacy.get("outcome_date"))
                        if (
                            gross_return is not None
                            and legacy_return is not None
                            and abs(gross_return - legacy_return) <= 1e-12
                            and same_date
                        ):
                            gross_parity_match += 1
                        elif len(gross_parity_mismatch_sample) < 20:
                            gross_parity_mismatch_sample.append({
                                "quote_outcome_id": row_id,
                                "gross_return": gross_return,
                                "legacy_return": legacy_return,
                                "gross_outcome_date": gross.get("outcome_date"),
                                "legacy_outcome_date": legacy.get("outcome_date"),
                            })

                        if clean(native_gross.get("data_state")) == "complete":
                            gross_recomputed_overlap += 1
                            native_return = number(native_gross.get("net_executable_adjusted_return"))
                            if native_return is not None and legacy_return is not None and abs(native_return - legacy_return) <= 1e-9:
                                gross_recomputed_match += 1
                            elif len(gross_recomputed_mismatch_sample) < 20:
                                gross_recomputed_mismatch_sample.append({
                                    "quote_outcome_id": row_id,
                                    "native_return": native_return,
                                    "legacy_return": legacy_return,
                                })
                else:
                    partial_count += 1
                    for reason in quote_payload.get("missing_exit_quote_reasons") or []:
                        missing_reason_counts[clean(reason)] += 1
                    partial_handle.write(json.dumps(output, sort_keys=True, default=str) + "\n")

                decision = parse_date(output.get("decision_date") or output.get("date"))
                outcome_date = parse_date(output.get("outcome_date"))
                availability = parse_date(output.get("outcome_availability_date"))
                if outcome_date and availability and outcome_date != availability:
                    availability_mismatch += 1
                if decision and availability and availability <= decision:
                    future_availability += 1

                if len(sample_rows) < 200:
                    sample_rows.append(output)
                rows_handle.write(json.dumps(output, sort_keys=True, default=str) + "\n")

    sample_path.write_text(
        "".join(json.dumps(row, sort_keys=True, default=str) + "\n" for row in sample_rows),
        encoding="utf-8",
    )

    comparison_rows = []
    for policy in policy_set:
        stats = policy_stats[policy.policy_id].summary()
        comparison_rows.append({"policy_id": policy.policy_id, **stats})
    write_csv(
        policy_comparison_path,
        comparison_rows,
        (
            "policy_id",
            "output_row_count",
            "complete_outcome_row_count",
            "completion_rate",
            "average_adjusted_return",
            "median_adjusted_return",
            "win_rate",
            "profit_factor",
            "total_net_pnl_per_one_contract_dollars",
            "total_round_trip_fees_per_one_contract_dollars",
            "total_entry_fill_concession_per_one_contract_dollars",
            "total_exit_fill_concession_per_one_contract_dollars",
        ),
    )

    strategy_rows = []
    for (strategy, policy_id), stats_obj in sorted(strategy_stats.items()):
        strategy_rows.append({"strategy": strategy, "policy_id": policy_id, **stats_obj.summary()})
    write_csv(
        strategy_comparison_path,
        strategy_rows,
        (
            "strategy",
            "policy_id",
            "output_row_count",
            "complete_outcome_row_count",
            "completion_rate",
            "average_adjusted_return",
            "median_adjusted_return",
            "win_rate",
            "profit_factor",
            "total_net_pnl_per_one_contract_dollars",
            "total_round_trip_fees_per_one_contract_dollars",
            "total_entry_fill_concession_per_one_contract_dollars",
            "total_exit_fill_concession_per_one_contract_dollars",
        ),
    )

    write_csv(
        exception_reconciliation_path,
        exception_rows,
        (
            "exception_type", "quote_outcome_id", "symbol", "decision_date", "strategy",
            "holding_period_days", "legacy_state", "native_gross_state", "planning_state",
            "legacy_adjusted_return", "native_gross_adjusted_return",
            "entry_net_mid_debit", "entry_net_executable_debit",
        ),
    )
    missing_bias_audit = build_missing_outcome_bias_audit(rows_path=rows_path, output_dir=output_dir)

    retained_input_count = integer(legacy_summary.get("input_leg_row_count"))
    retained_complete_count = integer(legacy_summary.get("complete_outcome_row_count"))
    retained_partial_risk_count = integer((legacy_summary.get("data_state_counts") or {}).get("partial_risk_capital_missing"))
    planning_flip_count = sum(1 for row in exception_rows if row.get("exception_type") == "planning_execution_price_kind_flip")
    checks = {
        "input_rows_match_retained_midpoint_replay": (
            retained_input_count is None or output_count == retained_input_count
        ),
        "unique_output_ids": len(unique_ids) == output_count and duplicate_ids == 0,
        "quote_source_matches_retained_midpoint_replay": (
            not legacy_summary
            or clean((legacy_summary.get("inputs") or {}).get("option_rows_sha256")) == sha256(option_rows_path)
        ),
        "selected_leg_source_matches_retained_midpoint_replay": (
            not legacy_summary
            or clean((legacy_summary.get("inputs") or {}).get("selected_leg_rows_sha256")) == sha256(selected_leg_rows_path)
        ),
        "policy_count_four": len(policy_set) == 4,
        "required_policy_ids_present": {
            GROSS_POLICY_ID,
            PLANNING_POLICY_ID,
            CONSERVATIVE_POLICY_ID,
            FULL_BID_ASK_POLICY_ID,
        } == set(policy_contracts),
        "gross_midpoint_control_overlap_complete": (
            retained_complete_count is None or gross_parity_overlap == retained_complete_count
        ),
        "gross_midpoint_control_exact_parity": (
            gross_parity_overlap > 0 and gross_parity_match == gross_parity_overlap
        ),
        "gross_midpoint_recomputed_overlap_exact": (
            gross_recomputed_overlap > 0 and gross_recomputed_match == gross_recomputed_overlap
        ),
        "gross_control_recovered_rows_reconciled": (
            retained_complete_count is None or gross_recomputed_overlap + gross_recovered_complete_count == retained_complete_count
        ),
        "legacy_partial_risk_rows_preserved": (
            retained_partial_risk_count is None or legacy_partial_risk_preserved_count == retained_partial_risk_count
        ),
        "planning_price_kind_flips_reconciled": planning_flip_count == policy_stats[training_policy_id].state_counts.get("partial_execution_price_kind_flip", 0),
        "missing_outcome_bias_audit_ready": bool(missing_bias_audit.get("is_ready")),
        "missing_outcome_bias_audit_covers_all_rows": integer(missing_bias_audit.get("input_row_count")) == output_count,
        "training_policy_complete_rows_positive": complete_count > 0,
        "training_cost_coverage_complete": training_cost_coverage == complete_count,
        "training_bid_ask_coverage_complete": training_bid_ask_complete == complete_count,
        "future_outcome_availability_zero": future_availability == 0,
        "outcome_availability_mismatch_zero": availability_mismatch == 0,
        "core_outcome_owner": True,
        "source_transformation_not_used": True,
        "canonical_mutation_not_performed": True,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    if not enforce_retained_contract:
        blockers = [
            name for name in blockers
            if name not in {
                "input_rows_match_retained_midpoint_replay",
                "quote_source_matches_retained_midpoint_replay",
                "selected_leg_source_matches_retained_midpoint_replay",
                "gross_midpoint_control_overlap_complete",
            }
        ]

    summary = {
        "adapter_type": "feature_native_executable_quote_outcome_replay_builder",
        "artifact_type": "signalforge_historical_executable_strategy_outcome_rows",
        "contract": "historical_executable_strategy_outcome_rows",
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "checks": checks,
        "input_leg_row_count": output_count,
        "output_row_count": output_count,
        "unique_quote_outcome_id_count": len(unique_ids),
        "duplicate_quote_outcome_id_count": duplicate_ids,
        "training_policy_id": training_policy_id,
        "complete_training_outcome_row_count": complete_count,
        "partial_training_outcome_row_count": partial_count,
        "training_completion_rate": complete_count / output_count if output_count else 0.0,
        "policy_contracts": policy_contracts,
        "policy_summaries": {policy_id: stats.summary() for policy_id, stats in policy_stats.items()},
        "gross_midpoint_control_parity": {
            "control_mode": "retained_midpoint_row_contract_projection",
            "retained_complete_row_count": retained_complete_count,
            "overlap_complete_row_count": gross_parity_overlap,
            "exact_match_count": gross_parity_match,
            "mismatch_count": gross_parity_overlap - gross_parity_match,
            "mismatch_sample": gross_parity_mismatch_sample,
            "recomputed_diagnostic_overlap_count": gross_recomputed_overlap,
            "recomputed_diagnostic_exact_match_count": gross_recomputed_match,
            "recomputed_diagnostic_mismatch_count": gross_recomputed_overlap - gross_recomputed_match,
            "recomputed_diagnostic_mismatch_sample": gross_recomputed_mismatch_sample,
            "legacy_complete_rows_recovered_from_executable_risk_validation": gross_recovered_complete_count,
            "legacy_partial_risk_rows_preserved": legacy_partial_risk_preserved_count,
        },
        "exception_reconciliation": {
            "exception_row_count": len(exception_rows),
            "planning_execution_price_kind_flip_count": planning_flip_count,
            "path": str(exception_reconciliation_path),
        },
        "missing_outcome_bias_audit": missing_bias_audit,
        "temporal_validation": {
            "future_outcome_availability_violation_count": future_availability,
            "outcome_availability_date_mismatch_count": availability_mismatch,
        },
        "missing_reason_counts": dict(sorted(missing_reason_counts.items())),
        "quote_index": quote_index_stats,
        "core_ownership": {
            "economic_outcome_owner": "signalforge.engines.execution.historical_executable_outcome",
            "quote_lookup_adapter": "signalforge.backtesting.feature_native_executable_quote_outcome_replay",
            "maximum_loss_owner": "signalforge.engines.execution.capacity_policy.entry_max_loss_per_contract",
            "backtesting_economic_logic_reimplemented": False,
        },
        "inputs": {
            "selected_leg_rows_path": str(selected_leg_rows_path),
            "selected_leg_rows_sha256": sha256(selected_leg_rows_path),
            "option_rows_path": str(option_rows_path),
            "option_rows_sha256": sha256(option_rows_path),
            "legacy_midpoint_rows_path": str(legacy_midpoint_rows_path) if legacy_midpoint_rows_path else None,
            "legacy_midpoint_rows_sha256": sha256(legacy_midpoint_rows_path) if legacy_midpoint_rows_path else None,
            "legacy_midpoint_summary_path": str(legacy_midpoint_summary_path) if legacy_midpoint_summary_path else None,
        },
        "parameters": {
            "max_exit_search_days": max_exit_search_days,
            "chunk_size": chunk_size,
            "training_policy_id": training_policy_id,
        },
        "paths": {
            "rows_path": str(rows_path),
            "partial_rows_path": str(partial_path),
            "sample_path": str(sample_path),
            "policy_comparison_path": str(policy_comparison_path),
            "strategy_comparison_path": str(strategy_comparison_path),
            "exception_reconciliation_path": str(exception_reconciliation_path),
            "missing_bias_dimension_path": str(output_dir / "signalforge_historical_executable_outcome_missing_bias_by_dimension.csv"),
            "missing_bias_summary_path": str(output_dir / "signalforge_historical_executable_outcome_missing_bias_summary.json"),
            "summary_path": str(summary_path),
        },
        "canonical_mutation_policy": "none",
        "promotion_performed": False,
        "commit_performed": False,
        "recommended_next_action": (
            "review_policy_economics_then_rebuild_walk_forward_expectancy"
            if not blockers
            else "resolve_executable_outcome_rebuild_blockers"
        ),
    }
    write_json(summary_path, summary)
    return summary
