# Auto-promoted by Stage 40C8B.
# Core engine for Stage 24 portfolio position sizing / return-bound policy.
# Backtesting should call this module instead of owning sizing logic.

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from signalforge.engines.portfolio_construction.account_state import (
    validate_account_state_payload,
)


HISTORICAL_REPLAY_MODE = "historical_replay"
CURRENT_DECISION_MODE = "current_decision"
VALID_POSITION_SIZING_MODES = (
    HISTORICAL_REPLAY_MODE,
    CURRENT_DECISION_MODE,
)


@dataclass(frozen=True)
class PortfolioPositionSizingReplayResult:
    rows: list[dict[str, Any]]
    summary: dict[str, Any]


def read_json(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    with path.open("r", encoding="utf-8-sig") as f:
        return json.load(f)


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    path = Path(path)
    rows: list[dict[str, Any]] = []

    with path.open("r", encoding="utf-8-sig") as f:
        for line_number, line in enumerate(f, start=1):
            stripped = line.strip()
            if not stripped:
                continue

            try:
                value = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {path}:{line_number}: {exc}") from exc

            if not isinstance(value, dict):
                raise ValueError(f"Expected object at {path}:{line_number}")

            rows.append(value)

    return rows


def write_json(path: str | Path, payload: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
        f.write("\n")


def write_jsonl(path: str | Path, rows: Iterable[dict[str, Any]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, sort_keys=True))
            f.write("\n")


def _coerce_float(value: Any) -> float | None:
    if value is None or value == "":
        return None

    if isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        return float(value)

    text = str(value).strip().replace(",", "")
    if not text:
        return None

    had_percent = "%" in text
    text = text.replace("%", "")

    try:
        parsed = float(text)
    except ValueError:
        return None

    if had_percent:
        return parsed / 100.0

    return parsed


def _round_money(value: float) -> float:
    return round(float(value) + 0.0, 2)


def _coerce_int(value: Any) -> int | None:
    if value is None or value == "":
        return None

    if isinstance(value, bool):
        return None

    if isinstance(value, int):
        return value

    if isinstance(value, float) and value.is_integer():
        return int(value)

    text = str(value).strip()
    if not text:
        return None

    try:
        return int(text)
    except ValueError:
        return None


def _get_by_path(row: dict[str, Any], path: str) -> Any:
    current: Any = row

    for part in path.split("."):
        if not isinstance(current, dict):
            return None

        if part not in current:
            return None

        current = current[part]

    return current


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value

    if value is None:
        return False

    text = str(value).strip().lower()
    return text in {"true", "1", "yes", "y"}




EXECUTION_REALISM_FIELDS = (
    "bid_price",
    "ask_price",
    "mid_price",
    "mark_price",
    "entry_bid",
    "entry_ask",
    "entry_mid",
    "entry_mark",
    "exit_bid",
    "exit_ask",
    "exit_mid",
    "exit_mark",
    "spread_pct",
    "bid_ask_spread_pct",
    "option_spread_pct",
    "entry_spread_pct",
    "exit_spread_pct",
    "spread_width_pct",
    "spread_dollars",
    "bid_ask_spread_dollars",
    "option_spread_dollars",
    "entry_spread_dollars",
    "exit_spread_dollars",
    "spread_width_dollars",
    "round_trip_spread_cost_dollars",
    "contract_count",
    "contract_quantity",
    "fallback_contract_count",
    "contract_count_source",
    "option_symbol",
    "option_symbols",
    "open_interest",
    "volume",
    "quote_count",
    "liquidity_state",
    "option_liquidity_state",
    "selected_legs",
    "entry_legs",
    "exit_legs",
    "selected_entry_legs",
    "selected_exit_legs",
    "option_legs",
    "execution_realism_payload",
    "selected_construction_quality",
    "construction_quality",
    "leg_construction_quality",
    "selected_construction_quality_reason",
    "construction_quality_reason",
    "leg_construction_quality_reason",
    "construction_quality_source",
    "construction_quality_reason_source",
)


def _extract_execution_realism_fields(sequence_row: dict[str, Any]) -> dict[str, Any]:
    """Promote sequence execution payload and enriched context into sizing rows."""

    def non_empty(value: Any) -> bool:
        return value not in (None, "", [], {})

    def as_dict(value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}

    def get_path(source: dict[str, Any], dotted_path: str) -> Any:
        current: Any = source
        for part in dotted_path.split("."):
            if not isinstance(current, dict):
                return None
            current = current.get(part)
        return current

    output: dict[str, Any] = {}

    source_row = as_dict(sequence_row.get("source_row"))
    source_candidate = as_dict(sequence_row.get("source_candidate"))
    nested_source_candidate = as_dict(source_row.get("source_candidate"))

    sources: list[dict[str, Any]] = [sequence_row]
    if source_row:
        sources.append(source_row)
    if source_candidate:
        sources.append(source_candidate)
    if nested_source_candidate:
        sources.append(nested_source_candidate)

    for field in EXECUTION_REALISM_FIELDS:
        output_key = field.split(".")[-1]
        for source in sources:
            value = get_path(source, field)
            if non_empty(value):
                output[output_key] = value
                break

    promotion_fields = {
        "portfolio_realization_date": (
                "selected_outcome_availability_date",
            ),
        "selected_outcome_availability_date": (
            "selected_outcome_availability_date",
            ),
        "outcome_availability_date": (
                "selected_outcome_availability_date",
        ),
        "selected_strategy_adjusted_return": (
            "selected_strategy_adjusted_return",
            "strategy_adjusted_return",
        ),
        "selected_quote_outcome_id": (
            "selected_quote_outcome_id",
            "quote_outcome_id",
        ),
        "selected_leg_selection_id": (
            "selected_leg_selection_id",
            "leg_selection_id",
        ),
        "selected_data_state": (
            "selected_data_state",
            "data_state",
        ),
        "regime": ("regime",),
        "regime_state": ("regime_state",),
        "asset_behavior": ("asset_behavior",),
        "asset_behavior_state": ("asset_behavior_state",),
        "option_behavior": ("option_behavior",),
        "option_behavior_state": ("option_behavior_state",),
        "research_context": ("research_context",),
        "strategy_family_statuses": ("strategy_family_statuses",),
        "strategy_family_eligibility": ("strategy_family_eligibility",),
        "term_structure_state": ("term_structure_state",),
        "term_structure_shape": ("term_structure_shape",),
        "front_back_iv_spread": ("front_back_iv_spread",),
        "front_back_iv_spread_pct": ("front_back_iv_spread_pct",),
    }

    for output_key, candidate_fields in promotion_fields.items():
        if non_empty(output.get(output_key)):
            continue
        for source in sources:
            for field in candidate_fields:
                value = get_path(source, field)
                if non_empty(value):
                    output[output_key] = value
                    break
            if non_empty(output.get(output_key)):
                break

    selected_legs = output.get("selected_legs")
    if isinstance(selected_legs, list) and selected_legs:
        option_symbols = [
            leg.get("option_symbol")
            for leg in selected_legs
            if isinstance(leg, dict) and leg.get("option_symbol") not in (None, "")
        ]
        if option_symbols and not non_empty(output.get("option_symbols")):
            output["option_symbols"] = option_symbols
        if not non_empty(output.get("selected_leg_count")):
            output["selected_leg_count"] = len(selected_legs)

    return output

def _execution_realism_coverage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    scoped_rows = [row for row in rows if row.get("sizing_state") == "sized"]
    denominator = len(scoped_rows)

    def pct(predicate: Any) -> float:
        if denominator == 0:
            return 0.0
        return sum(1 for row in scoped_rows if predicate(row)) / denominator

    def legs(row: dict[str, Any]) -> list[dict[str, Any]]:
        for key in ("selected_legs", "entry_legs", "exit_legs", "option_legs"):
            value = row.get(key)
            if isinstance(value, list) and value:
                return [leg for leg in value if isinstance(leg, dict)]
        return []

    def has_bid_ask(row: dict[str, Any]) -> bool:
        if row.get("bid_price") not in (None, "") and row.get("ask_price") not in (None, ""):
            return True
        return any(
            leg.get("bid") not in (None, "") and leg.get("ask") not in (None, "")
            for leg in legs(row)
        )

    def has_spread(row: dict[str, Any]) -> bool:
        if row.get("spread_pct") not in (None, "") or row.get("spread_dollars") not in (None, ""):
            return True
        return any(
            leg.get("spread_pct") not in (None, "")
            or leg.get("bid_ask_spread_pct") not in (None, "")
            for leg in legs(row)
        )

    def has_liquidity(row: dict[str, Any]) -> bool:
        if any(row.get(key) not in (None, "", [], {}) for key in ("liquidity_state", "option_liquidity_state", "open_interest", "volume", "quote_count")):
            return True
        return any(
            leg.get("open_interest") not in (None, "") or leg.get("volume") not in (None, "")
            for leg in legs(row)
        )

    def has_option_symbol(row: dict[str, Any]) -> bool:
        if row.get("option_symbol") not in (None, "", [], {}) or row.get("option_symbols") not in (None, "", [], {}):
            return True
        return any(leg.get("option_symbol") not in (None, "") for leg in legs(row))

    def has_contract_count(row: dict[str, Any]) -> bool:
        if row.get("contract_count") not in (None, "") or row.get("selected_leg_count") not in (None, ""):
            return True
        return bool(legs(row))

    return {
        "scoped_sized_row_count": denominator,
        "bid_ask_coverage": pct(has_bid_ask),
        "spread_coverage": pct(has_spread),
        "leg_payload_coverage": pct(lambda row: bool(legs(row))),
        "option_symbol_coverage": pct(has_option_symbol),
        "liquidity_coverage": pct(has_liquidity),
        "contract_count_coverage": pct(has_contract_count),
    }

def _sequence_sort_key(row: dict[str, Any]) -> tuple[int, str, str, str]:
    sequence_index = _coerce_int(row.get("sequence_index"))

    return (
        sequence_index if sequence_index is not None else 999999999,
        str(row.get("decision_date") or "9999-12-31"),
        str(row.get("symbol") or "ZZZ_UNKNOWN_SYMBOL"),
        str(row.get("selected_strategy") or "ZZZ_UNKNOWN_STRATEGY"),
    )


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []

    if isinstance(value, list):
        return [str(item) for item in value if item is not None and item != ""]

    return [str(value)]


def _mean(values: list[float]) -> float | None:
    if not values:
        return None

    return sum(values) / len(values)


def _breakdown_by(rows: list[dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for row in rows:
        key = str(row.get(field) or "UNKNOWN")
        grouped[key].append(row)

    result: dict[str, dict[str, Any]] = {}

    for key, group_rows in sorted(grouped.items()):
        pnls = [float(row["realized_pnl_dollars"]) for row in group_rows]
        returns = [float(row["realized_return"]) for row in group_rows]
        wins = [pnl for pnl in pnls if pnl > 0]
        losses = [pnl for pnl in pnls if pnl < 0]
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))

        result[key] = {
            "trade_count": len(group_rows),
            "winning_trade_count": len(wins),
            "losing_trade_count": len(losses),
            "win_rate": len(wins) / len(group_rows) if group_rows else None,
            "total_pnl_dollars": sum(pnls),
            "average_realized_return": _mean(returns),
            "gross_profit_dollars": gross_profit,
            "gross_loss_dollars": gross_loss,
            "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
        }

    return result


def _build_historical_portfolio_position_sizing_replay(
    *,
    selected_trade_sequence_rows: list[dict[str, Any]],
    selected_trade_sequence_summary: dict[str, Any],
    output_dir: str | Path,
    starting_equity: float = 100000.0,
    risk_per_trade_pct: float = 0.01,
    max_trade_risk_dollars: float = 1000.0,
    min_realized_return: float = -1.0,
    max_realized_return: float = 10.0,
) -> PortfolioPositionSizingReplayResult:
    output_dir = Path(output_dir)

    blockers: list[str] = []

    sequence_summary_ready = bool(selected_trade_sequence_summary.get("is_ready"))
    if not sequence_summary_ready:
        blockers.append("selected_trade_sequence_summary_not_ready")

    if not selected_trade_sequence_rows:
        blockers.append("no_selected_trade_sequence_rows")

    if starting_equity <= 0:
        blockers.append("invalid_starting_equity")

    if risk_per_trade_pct <= 0 or risk_per_trade_pct > 1:
        blockers.append("invalid_risk_per_trade_pct")

    if max_trade_risk_dollars <= 0:
        blockers.append("invalid_max_trade_risk_dollars")

    if not math.isfinite(min_realized_return):
        blockers.append("invalid_min_realized_return")

    if not math.isfinite(max_realized_return):
        blockers.append("invalid_max_realized_return")

    if min_realized_return >= max_realized_return:
        blockers.append("invalid_realized_return_bounds")

    sequenced_rows = sorted(selected_trade_sequence_rows, key=_sequence_sort_key)

    replay_rows: list[dict[str, Any]] = []
    current_equity = float(starting_equity)

    leakage_flag_counts: Counter[str] = Counter()
    return_bound_violation_counts: Counter[str] = Counter()
    non_positive_equity_rows: list[dict[str, Any]] = []

    for replay_index, sequence_row in enumerate(sequenced_rows, start=1):
        sequence_row_usable = bool(sequence_row.get("portfolio_usable"))
        realized_return = _coerce_float(sequence_row.get("realized_return"))
        execution_realism = _extract_execution_realism_fields(sequence_row)

        selection_uses_future_rows = _truthy(
            _get_by_path(sequence_row, "source_row.selection_uses_future_rows")
        )
        selection_uses_current_row_outcome = _truthy(
            _get_by_path(sequence_row, "source_row.selection_uses_current_row_outcome")
        )
        selection_uses_realized_outcome = _truthy(
            _get_by_path(sequence_row, "source_row.selection_uses_realized_outcome")
        )

        selected_outcome_availability_date = (
            sequence_row.get("selected_outcome_availability_date")
            or sequence_row.get("outcome_availability_date")
            or execution_realism.get("selected_outcome_availability_date")
            or execution_realism.get("outcome_availability_date")
            or execution_realism.get("portfolio_realization_date")
            or _get_by_path(sequence_row, "source_row.selected_outcome_availability_date")
            or _get_by_path(sequence_row, "source_row.outcome_availability_date")
            or _get_by_path(sequence_row, "source_row.source_candidate.outcome_availability_date")
            or _get_by_path(sequence_row, "source_row.source_candidate.selected_outcome_availability_date")
        )

        portfolio_realization_date = (
            sequence_row.get("portfolio_realization_date")
            or execution_realism.get("portfolio_realization_date")
            or selected_outcome_availability_date
        )

        if sequence_row.get("portfolio_realization_date") not in (None, ""):
            realization_date_source = "sequence_row.portfolio_realization_date"
        elif sequence_row.get("selected_outcome_availability_date") not in (None, ""):
            realization_date_source = "sequence_row.selected_outcome_availability_date"
        elif sequence_row.get("outcome_availability_date") not in (None, ""):
            realization_date_source = "sequence_row.outcome_availability_date"
        elif execution_realism.get("portfolio_realization_date") not in (None, ""):
            realization_date_source = "execution_realism.portfolio_realization_date"
        elif execution_realism.get("selected_outcome_availability_date") not in (None, ""):
            realization_date_source = "execution_realism.selected_outcome_availability_date"
        elif execution_realism.get("outcome_availability_date") not in (None, ""):
            realization_date_source = "execution_realism.outcome_availability_date"
        elif _get_by_path(sequence_row, "source_row.selected_outcome_availability_date") not in (None, ""):
            realization_date_source = "source_row.selected_outcome_availability_date"
        elif _get_by_path(sequence_row, "source_row.source_candidate.outcome_availability_date") not in (None, ""):
            realization_date_source = "source_row.source_candidate.outcome_availability_date"
        else:
            realization_date_source = "missing"

        if selected_outcome_availability_date not in (None, ""):
            execution_realism.setdefault("selected_outcome_availability_date", selected_outcome_availability_date)
            execution_realism.setdefault("outcome_availability_date", selected_outcome_availability_date)

        if portfolio_realization_date not in (None, ""):
            execution_realism.setdefault("portfolio_realization_date", portfolio_realization_date)

        if portfolio_realization_date in (None, ""):
            portfolio_realization_date = sequence_row.get("decision_date")
            realization_date_source = "decision_date_fallback"

        if sequence_row_usable and realization_date_source == "decision_date_fallback":
            # A usable selected trade should be realized on the date its outcome became
            # available, not on the entry/decision date. Fallback is only acceptable
            # for skipped/no-trade rows.
            sizing_skip_reasons = ["missing_outcome_availability_date_for_portfolio_realization"]
        else:
            sizing_skip_reasons = []

        if selection_uses_future_rows:
            leakage_flag_counts["selection_uses_future_rows"] += 1

        if selection_uses_current_row_outcome:
            leakage_flag_counts["selection_uses_current_row_outcome"] += 1

        if selection_uses_realized_outcome:
            leakage_flag_counts["selection_uses_realized_outcome"] += 1

        inherited_skip_reasons = _as_list(sequence_row.get("portfolio_skip_reasons"))

        if not sequence_row_usable:
            sizing_skip_reasons.append("sequence_row_not_portfolio_usable")
            sizing_skip_reasons.extend(inherited_skip_reasons)

        if sequence_row_usable and realized_return is None:
            sizing_skip_reasons.append("missing_realized_return")

        if sequence_row_usable and realized_return is not None:
            if not math.isfinite(realized_return):
                sizing_skip_reasons.append("non_finite_realized_return")
                return_bound_violation_counts["non_finite_realized_return"] += 1
            elif realized_return < min_realized_return:
                sizing_skip_reasons.append("realized_return_below_min_bound")
                return_bound_violation_counts["realized_return_below_min_bound"] += 1
            elif realized_return > max_realized_return:
                sizing_skip_reasons.append("realized_return_above_max_bound")
                return_bound_violation_counts["realized_return_above_max_bound"] += 1

        if sequence_row_usable and current_equity <= 0:
            sizing_skip_reasons.append("portfolio_equity_depleted_before_trade")

        if sequence_row_usable and selection_uses_future_rows:
            sizing_skip_reasons.append("selection_uses_future_rows")

        if sequence_row_usable and selection_uses_current_row_outcome:
            sizing_skip_reasons.append("selection_uses_current_row_outcome")

        if sequence_row_usable and selection_uses_realized_outcome:
            sizing_skip_reasons.append("selection_uses_realized_outcome")

        can_size = (
            sequence_row_usable
            and realized_return is not None
            and math.isfinite(realized_return)
            and min_realized_return <= realized_return <= max_realized_return
            and current_equity > 0
            and not sizing_skip_reasons
        )

        if can_size:
            equity_before_trade = current_equity
            risk_budget_dollars = max(equity_before_trade * risk_per_trade_pct, 0.0)
            position_risk_dollars = min(risk_budget_dollars, max_trade_risk_dollars)
            realized_pnl_dollars = position_risk_dollars * realized_return
            equity_after_trade = equity_before_trade + realized_pnl_dollars
            current_equity = equity_after_trade

            sizing_state = "sized"

            replay_row = {
                "position_sizing_id": f"portfolio_position_sizing_{replay_index:08d}",
                "replay_index": replay_index,
                "sizing_state": sizing_state,
                "sizing_skip_reasons": [],
                "sequence_id": sequence_row.get("sequence_id"),
                "sequence_index": sequence_row.get("sequence_index"),
                "trade_key": sequence_row.get("trade_key"),
                "decision_date": sequence_row.get("decision_date"),
                "outcome_availability_date": selected_outcome_availability_date,
                "portfolio_realization_date": portfolio_realization_date,
                "realization_date_source": realization_date_source,
                "symbol": sequence_row.get("symbol"),
                "selected_strategy": sequence_row.get("selected_strategy"),
                "realized_return": realized_return,
                "equity_before_trade": equity_before_trade,
                "risk_per_trade_pct": risk_per_trade_pct,
                "risk_budget_dollars": risk_budget_dollars,
                "max_trade_risk_dollars": max_trade_risk_dollars,
                "min_realized_return": min_realized_return,
                "max_realized_return": max_realized_return,
                "compounding": True,
                "position_risk_dollars": position_risk_dollars,
                "realized_pnl_dollars": realized_pnl_dollars,
                "equity_after_trade": equity_after_trade,
                "selection_state": _get_by_path(sequence_row, "source_row.selection_state"),
                "selected_outcome_state": _get_by_path(
                    sequence_row,
                    "source_row.selected_outcome_state",
                ),
                "selected_expectancy_state": _get_by_path(
                    sequence_row,
                    "source_row.selected_expectancy_state",
                ),
                "selected_expectancy_score": _get_by_path(
                    sequence_row,
                    "source_row.selected_expectancy_score",
                ),
                "selected_expectancy_sample_count": _get_by_path(
                    sequence_row,
                    "source_row.selected_expectancy_sample_count",
                ),
                "source_sequence_reference": {
                    "original_index": sequence_row.get("original_index"),
                    "source_fields": sequence_row.get("source_fields", {}),
                },
                **execution_realism,
            }

            if equity_after_trade <= 0:
                non_positive_equity_rows.append(replay_row)

            replay_rows.append(replay_row)

        else:
            replay_rows.append(
                {
                    "position_sizing_id": f"portfolio_position_sizing_{replay_index:08d}",
                    "replay_index": replay_index,
                    "sizing_state": "skipped",
                    "sizing_skip_reasons": sizing_skip_reasons,
                    "sequence_id": sequence_row.get("sequence_id"),
                    "sequence_index": sequence_row.get("sequence_index"),
                    "trade_key": sequence_row.get("trade_key"),
                    "decision_date": sequence_row.get("decision_date"),
                    "outcome_availability_date": selected_outcome_availability_date,
                    "portfolio_realization_date": portfolio_realization_date,
                    "realization_date_source": realization_date_source,
                    "symbol": sequence_row.get("symbol"),
                    "selected_strategy": sequence_row.get("selected_strategy"),
                    "realized_return": realized_return,
                    "equity_before_trade": None,
                    "risk_per_trade_pct": risk_per_trade_pct,
                    "risk_budget_dollars": None,
                    "max_trade_risk_dollars": max_trade_risk_dollars,
                    "position_risk_dollars": None,
                    "realized_pnl_dollars": None,
                    "equity_after_trade": None,
                    "selection_state": _get_by_path(sequence_row, "source_row.selection_state"),
                    "selected_outcome_state": _get_by_path(
                        sequence_row,
                        "source_row.selected_outcome_state",
                    ),
                    "selected_expectancy_state": _get_by_path(
                        sequence_row,
                        "source_row.selected_expectancy_state",
                    ),
                    "selected_expectancy_score": _get_by_path(
                        sequence_row,
                        "source_row.selected_expectancy_score",
                    ),
                    "selected_expectancy_sample_count": _get_by_path(
                        sequence_row,
                        "source_row.selected_expectancy_sample_count",
                    ),
                    "source_sequence_reference": {
                        "original_index": sequence_row.get("original_index"),
                        "source_fields": sequence_row.get("source_fields", {}),
                    },
                    **execution_realism,
                }
            )

    # final realization/date carry-forward normalization
    for replay_row in replay_rows:
        selected_availability = (
            replay_row.get("selected_outcome_availability_date")
            or replay_row.get("outcome_availability_date")
            or replay_row.get("portfolio_realization_date")
        )

        if selected_availability not in (None, ""):
            if replay_row.get("selected_outcome_availability_date") in (None, ""):
                replay_row["selected_outcome_availability_date"] = selected_availability
            if replay_row.get("outcome_availability_date") in (None, ""):
                replay_row["outcome_availability_date"] = selected_availability
            if replay_row.get("portfolio_realization_date") in (None, ""):
                replay_row["portfolio_realization_date"] = selected_availability
            if replay_row.get("realization_date_source") in (None, ""):
                replay_row["realization_date_source"] = "selected_outcome_availability_date"

    sized_rows = [row for row in replay_rows if row["sizing_state"] == "sized"]
    skipped_rows = [row for row in replay_rows if row["sizing_state"] == "skipped"]

    if selected_trade_sequence_rows and not sized_rows:
        blockers.append("no_sized_trades")

    if leakage_flag_counts:
        blockers.append("selection_leakage_flags_detected")

    if non_positive_equity_rows:
        blockers.append("non_positive_equity_after_sizing")


    legacy_v3_2_2_row_excluded_fields = {
        "contract_count",
        "contract_count_source",
        "contract_quantity",
        "fallback_contract_count",
        "option_liquidity_state",
    }

    for replay_row in replay_rows:
        for excluded_field in legacy_v3_2_2_row_excluded_fields:
            replay_row.pop(excluded_field, None)

    output_rows_path = output_dir / "signalforge_portfolio_position_sizing_replay.jsonl"
    output_summary_path = (
        output_dir / "signalforge_portfolio_position_sizing_replay_summary.json"
    )

    pnls = [float(row["realized_pnl_dollars"]) for row in sized_rows]
    realized_returns = [float(row["realized_return"]) for row in sized_rows]
    position_risks = [float(row["position_risk_dollars"]) for row in sized_rows]

    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    flats = [pnl for pnl in pnls if pnl == 0]

    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))

    valid_dates = [row["decision_date"] for row in sized_rows if row.get("decision_date")]
    valid_realization_dates = [
        row["portfolio_realization_date"]
        for row in sized_rows
        if row.get("portfolio_realization_date")
    ]
    realization_date_source_counts = Counter(
        str(row.get("realization_date_source") or "missing") for row in replay_rows
    )

    sizing_skip_reason_counts = Counter(
        reason for row in skipped_rows for reason in row["sizing_skip_reasons"]
    )

    unique_symbols = sorted({row["symbol"] for row in sized_rows if row.get("symbol")})
    unique_strategies = sorted(
        {
            row["selected_strategy"]
            for row in sized_rows
            if row.get("selected_strategy")
        }
    )

    summary = {
        "adapter_type": "portfolio_position_sizing_replay_builder",
        "artifact_type": "signalforge_portfolio_position_sizing_replay",
        "contract": "portfolio_position_sizing_replay",
        "is_ready": len(blockers) == 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_sequence_row_count": len(selected_trade_sequence_rows),
        "sized_trade_count": len(sized_rows),
        "skipped_sequence_row_count": len(skipped_rows),
        "sizing_skip_reason_counts": dict(sorted(sizing_skip_reason_counts.items())),
        "execution_realism_coverage": _execution_realism_coverage(replay_rows),
        "leakage_flag_counts": dict(sorted(leakage_flag_counts.items())),
        "return_bound_violation_counts": dict(
            sorted(return_bound_violation_counts.items())
        ),
        "non_positive_equity_row_count": len(non_positive_equity_rows),
        "capital_model": {
            "starting_equity": starting_equity,
            "ending_equity": current_equity,
            "risk_per_trade_pct": risk_per_trade_pct,
            "max_trade_risk_dollars": max_trade_risk_dollars,
            "min_realized_return": min_realized_return,
            "max_realized_return": max_realized_return,
            "compounding": True,
            "position_risk_formula": (
                "min(current_equity * risk_per_trade_pct, max_trade_risk_dollars)"
            ),
            "realized_pnl_formula": "position_risk_dollars * realized_return",
        },
        "performance_preview": {
            "total_pnl_dollars": sum(pnls),
            "total_return_pct": (current_equity - starting_equity) / starting_equity
            if starting_equity > 0
            else None,
            "winning_trade_count": len(wins),
            "losing_trade_count": len(losses),
            "flat_trade_count": len(flats),
            "win_rate": len(wins) / len(sized_rows) if sized_rows else None,
            "gross_profit_dollars": gross_profit,
            "gross_loss_dollars": gross_loss,
            "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
            "largest_win_dollars": max(wins) if wins else None,
            "largest_loss_dollars": min(losses) if losses else None,
            "average_realized_return": _mean(realized_returns),
            "average_position_risk_dollars": _mean(position_risks),
            "min_position_risk_dollars": min(position_risks) if position_risks else None,
            "max_position_risk_dollars": max(position_risks) if position_risks else None,
        },
        "unique_symbol_count": len(unique_symbols),
        "unique_strategy_count": len(unique_strategies),
        "unique_symbols_sample": unique_symbols[:25],
        "unique_strategies": unique_strategies,
        "date_range": {
            "start": min(valid_dates) if valid_dates else None,
            "end": max(valid_dates) if valid_dates else None,
        },
        "realization_date_range": {
            "start": min(valid_realization_dates) if valid_realization_dates else None,
            "end": max(valid_realization_dates) if valid_realization_dates else None,
        },
        "realization_date_source_counts": dict(sorted(realization_date_source_counts.items())),
        "breakdowns": {
            "by_strategy": _breakdown_by(sized_rows, "selected_strategy"),
            "by_symbol_sample": dict(
                list(_breakdown_by(sized_rows, "symbol").items())[:25]
            ),
        },
        "depends_on": {
            "selected_trade_sequence_rows": "portfolio_selected_trade_sequence",
            "selected_trade_sequence_summary": (
                "portfolio_selected_trade_sequence_summary"
            ),
        },
        "paths": {
            "rows_path": str(output_rows_path),
            "summary_path": str(output_summary_path),
        },
        "explicit_exclusions": [
            "new_strategy_selection_logic",
            "new_expectancy_calculation",
            "parameter_optimization",
            "broker_execution",
            "live_orders",
            "slippage_modeling",
            "contract_quantity_selection",
            "option_chain_selection",
            "open_position_overlap_modeling",
            "max_concurrent_position_enforcement",
            "portfolio_equity_curve",
            "drawdown_metrics",
            "cagr",
        ],
    }

    write_jsonl(output_rows_path, replay_rows)
    write_json(output_summary_path, summary)

    return PortfolioPositionSizingReplayResult(rows=replay_rows, summary=summary)



def _normalize_position_sizing_mode(mode: str) -> str:
    normalized = str(mode or HISTORICAL_REPLAY_MODE).strip().lower()
    if normalized not in VALID_POSITION_SIZING_MODES:
        raise ValueError(
            "Unsupported position sizing mode: "
            f"{mode!r}; expected one of {VALID_POSITION_SIZING_MODES}"
        )
    return normalized


def _normalize_symbol_set(values: Iterable[str] | None) -> set[str] | None:
    if values is None:
        return None
    return {
        str(value).strip().upper()
        for value in values
        if value not in (None, "") and str(value).strip()
    }


def _row_is_no_trade(row: dict[str, Any]) -> bool:
    reasons = _as_list(row.get("portfolio_skip_reasons"))
    if "no_trade" in reasons:
        return True

    source_row = row.get("source_row")
    if not isinstance(source_row, dict):
        source_row = {}

    return any(
        _truthy(value)
        for value in (
            row.get("is_no_trade"),
            source_row.get("is_no_trade"),
            source_row.get("no_trade"),
        )
    ) or str(row.get("selection_state") or source_row.get("selection_state") or "").strip().lower() in {
        "no_trade",
        "valid_no_trade",
    }


def _current_leakage_flags(row: dict[str, Any]) -> list[str]:
    checks = {
        "selection_uses_future_rows": (
            row.get("selection_uses_future_rows"),
            _get_by_path(row, "source_row.selection_uses_future_rows"),
        ),
        "selection_uses_current_row_outcome": (
            row.get("selection_uses_current_row_outcome"),
            _get_by_path(row, "source_row.selection_uses_current_row_outcome"),
        ),
        "selection_uses_realized_outcome": (
            row.get("selection_uses_realized_outcome"),
            _get_by_path(row, "source_row.selection_uses_realized_outcome"),
        ),
    }

    return [
        name
        for name, values in checks.items()
        if any(_truthy(value) for value in values)
    ]


def _build_current_portfolio_position_sizing(
    *,
    selected_trade_sequence_rows: list[dict[str, Any]],
    selected_trade_sequence_summary: dict[str, Any],
    output_dir: str | Path,
    account_state: dict[str, Any] | None,
    current_account_equity: float | None,
    risk_per_trade_pct: float,
    max_trade_risk_dollars: float,
    max_portfolio_heat_pct: float | None,
    existing_open_risk_dollars: float | None,
    max_new_positions: int | None,
    existing_open_symbols: Iterable[str] | None,
    pending_order_symbols: Iterable[str] | None,
    symbol_risk_cap_dollars: float | None,
) -> PortfolioPositionSizingReplayResult:
    output_dir = Path(output_dir)
    blockers: list[str] = []
    warnings: list[str] = []

    summary_ready = bool(selected_trade_sequence_summary.get("is_ready"))
    if not summary_ready:
        blockers.append("selected_trade_sequence_summary_not_ready")

    summary_mode = str(
        selected_trade_sequence_summary.get("decision_mode") or ""
    ).strip().lower()
    if summary_mode != CURRENT_DECISION_MODE:
        blockers.append("selected_trade_sequence_mode_mismatch")

    account_state_contract: dict[str, Any] | None = None
    account_state_source = "legacy_scalar_inputs"
    pending_order_reserved_risk = 0.0
    available_funds: float | None = None
    buying_power: float | None = None

    if account_state is not None:
        account_state_result = validate_account_state_payload(account_state)
        account_state_contract = account_state_result.account_state
        account_state_source = "validated_account_state_contract"

        if not account_state_result.summary.get("is_ready"):
            blockers.extend(
                f"account_state:{blocker}"
                for blocker in account_state_result.summary.get("blockers", [])
            )

        account_metrics = account_state_contract.get("account_metrics", {})
        derived_risk_state = account_state_contract.get("derived_risk_state", {})

        account_equity = _coerce_float(
            account_metrics.get("net_liquidation_value")
        )
        available_funds = _coerce_float(account_metrics.get("available_funds"))
        buying_power = _coerce_float(account_metrics.get("buying_power"))
        open_risk = _coerce_float(
            derived_risk_state.get("existing_open_risk_dollars")
        )
        pending_order_reserved_risk = _coerce_float(
            derived_risk_state.get("pending_order_reserved_risk_dollars")
        ) or 0.0
        committed_risk = _coerce_float(
            derived_risk_state.get("total_committed_risk_dollars")
        )
        open_symbols = set(
            str(value).strip().upper()
            for value in derived_risk_state.get("existing_open_symbols", [])
            if str(value).strip()
        )
        pending_symbols = set(
            str(value).strip().upper()
            for value in derived_risk_state.get("pending_order_symbols", [])
            if str(value).strip()
        )

        # A current account snapshot may be captured after the market-data decision
        # date, but it may not predate the decision rows it is constraining.
        decision_dates = sorted(
            {
                str(row.get("decision_date") or "").strip()[:10]
                for row in selected_trade_sequence_rows
                if str(row.get("decision_date") or "").strip()
            }
        )
        account_as_of_date = str(
            account_state_contract.get("as_of_date") or ""
        ).strip()[:10]
        if decision_dates and (
            not account_as_of_date or account_as_of_date < decision_dates[-1]
        ):
            blockers.append("account_state_predates_decision_date")

        legacy_conflicts = []
        legacy_equity = _coerce_float(current_account_equity)
        if legacy_equity is not None and account_equity is not None and not math.isclose(
            legacy_equity, account_equity, rel_tol=0.0, abs_tol=0.01
        ):
            legacy_conflicts.append("current_account_equity")

        legacy_open_risk = _coerce_float(existing_open_risk_dollars)
        if legacy_open_risk is not None and open_risk is not None and not math.isclose(
            legacy_open_risk, open_risk, rel_tol=0.0, abs_tol=0.01
        ):
            legacy_conflicts.append("existing_open_risk_dollars")

        normalized_legacy_open_symbols = _normalize_symbol_set(existing_open_symbols)
        if (
            normalized_legacy_open_symbols is not None
            and normalized_legacy_open_symbols != open_symbols
        ):
            legacy_conflicts.append("existing_open_symbols")

        normalized_legacy_pending_symbols = _normalize_symbol_set(pending_order_symbols)
        if (
            normalized_legacy_pending_symbols is not None
            and normalized_legacy_pending_symbols != pending_symbols
        ):
            legacy_conflicts.append("pending_order_symbols")

        if legacy_conflicts:
            blockers.append(
                "account_state_conflicts_with_legacy_inputs:"
                + ",".join(sorted(legacy_conflicts))
            )
    else:
        warnings.append("legacy_scalar_account_state_inputs_deprecated")
        account_equity = _coerce_float(current_account_equity)
        if account_equity is None or not math.isfinite(account_equity) or account_equity <= 0:
            blockers.append("invalid_or_missing_current_account_equity")

        open_risk = _coerce_float(existing_open_risk_dollars)
        if open_risk is None or not math.isfinite(open_risk) or open_risk < 0:
            blockers.append("invalid_or_missing_existing_open_risk_dollars")

        committed_risk = open_risk

        open_symbols = _normalize_symbol_set(existing_open_symbols)
        if open_symbols is None:
            blockers.append("existing_open_symbols_not_supplied")
            open_symbols = set()

        pending_symbols = _normalize_symbol_set(pending_order_symbols)
        if pending_symbols is None:
            blockers.append("pending_order_symbols_not_supplied")
            pending_symbols = set()

    if account_equity is None or not math.isfinite(account_equity) or account_equity <= 0:
        if "invalid_or_missing_current_account_equity" not in blockers:
            blockers.append("invalid_or_missing_current_account_equity")

    if open_risk is None or not math.isfinite(open_risk) or open_risk < 0:
        if "invalid_or_missing_existing_open_risk_dollars" not in blockers:
            blockers.append("invalid_or_missing_existing_open_risk_dollars")

    if committed_risk is None or not math.isfinite(committed_risk) or committed_risk < 0:
        blockers.append("invalid_or_missing_total_committed_risk_dollars")
        committed_risk = 0.0

    if available_funds is not None and (
        not math.isfinite(available_funds) or available_funds < 0
    ):
        blockers.append("invalid_account_available_funds")

    if buying_power is not None and (
        not math.isfinite(buying_power) or buying_power < 0
    ):
        blockers.append("invalid_account_buying_power")

    if not math.isfinite(risk_per_trade_pct) or not 0 < risk_per_trade_pct <= 1:
        blockers.append("invalid_risk_per_trade_pct")

    if not math.isfinite(max_trade_risk_dollars) or max_trade_risk_dollars <= 0:
        blockers.append("invalid_max_trade_risk_dollars")

    heat_pct = _coerce_float(max_portfolio_heat_pct)
    if heat_pct is None or not math.isfinite(heat_pct) or not 0 < heat_pct <= 1:
        blockers.append("invalid_or_missing_max_portfolio_heat_pct")

    if max_new_positions is None or isinstance(max_new_positions, bool):
        blockers.append("invalid_or_missing_max_new_positions")
    else:
        max_new_positions = _coerce_int(max_new_positions)
        if max_new_positions is None or max_new_positions < 0:
            blockers.append("invalid_or_missing_max_new_positions")

    symbol_cap = _coerce_float(symbol_risk_cap_dollars)
    if symbol_risk_cap_dollars is not None and (
        symbol_cap is None or not math.isfinite(symbol_cap) or symbol_cap <= 0
    ):
        blockers.append("invalid_symbol_risk_cap_dollars")

    if not selected_trade_sequence_rows:
        decision_state = str(
            selected_trade_sequence_summary.get("decision_state") or ""
        ).strip().lower()
        if decision_state != "valid_no_trade":
            blockers.append("no_selected_trade_sequence_rows")

    sequenced_rows = sorted(selected_trade_sequence_rows, key=_sequence_sort_key)

    max_heat_dollars = _round_money(
        account_equity * heat_pct
        if account_equity is not None and heat_pct is not None
        else 0.0
    )
    remaining_heat_dollars = _round_money(
        max(max_heat_dollars - (committed_risk or 0.0), 0.0)
    )
    available_new_risk_dollars = _round_money(
        min(remaining_heat_dollars, available_funds)
        if available_funds is not None
        else remaining_heat_dollars
    )
    base_trade_risk_budget = _round_money(
        min(
            max(account_equity * risk_per_trade_pct, 0.0),
            max_trade_risk_dollars,
        )
        if account_equity is not None
        and math.isfinite(risk_per_trade_pct)
        and math.isfinite(max_trade_risk_dollars)
        else 0.0
    )

    rows: list[dict[str, Any]] = []
    newly_allocated_risk = 0.0
    allocated_position_count = 0
    leakage_counts: Counter[str] = Counter()

    for sizing_index, sequence_row in enumerate(sequenced_rows, start=1):
        symbol = str(sequence_row.get("symbol") or "").strip() or None
        symbol_key = symbol.upper() if symbol else None
        inherited_reasons = _as_list(sequence_row.get("portfolio_skip_reasons"))
        no_trade = _row_is_no_trade(sequence_row)
        sequence_usable = bool(sequence_row.get("portfolio_usable"))
        skip_reasons: list[str] = []

        leakage_flags = _current_leakage_flags(sequence_row)
        for flag in leakage_flags:
            leakage_counts[flag] += 1
            skip_reasons.append(flag)

        if no_trade:
            skip_reasons.append("no_trade")
        elif not sequence_usable:
            skip_reasons.append("sequence_row_not_portfolio_usable")
            skip_reasons.extend(inherited_reasons)

        if symbol_key and symbol_key in open_symbols:
            skip_reasons.append("existing_open_symbol")

        if symbol_key and symbol_key in pending_symbols:
            skip_reasons.append("pending_order_symbol")

        if (
            max_new_positions is not None
            and allocated_position_count >= max_new_positions
        ):
            skip_reasons.append("max_new_positions_reached")

        heat_before_trade = _round_money(
            max(available_new_risk_dollars - newly_allocated_risk, 0.0)
        )
        risk_budget_dollars = _round_money(
            min(base_trade_risk_budget, heat_before_trade)
        )
        if symbol_cap is not None:
            risk_budget_dollars = _round_money(
                min(risk_budget_dollars, symbol_cap)
            )

        if sequence_usable and not no_trade and not skip_reasons:
            if risk_budget_dollars <= 0:
                skip_reasons.append("portfolio_heat_exhausted")

        can_allocate = (
            sequence_usable
            and not no_trade
            and not skip_reasons
            and not blockers
            and risk_budget_dollars > 0
        )

        execution_realism = _extract_execution_realism_fields(sequence_row)
        unique_skip_reasons = sorted(set(skip_reasons))

        if can_allocate:
            sizing_state = "sized"
            position_risk_dollars = risk_budget_dollars
            newly_allocated_risk = _round_money(
                newly_allocated_risk + position_risk_dollars
            )
            allocated_position_count += 1
        else:
            sizing_state = "skipped"
            position_risk_dollars = None

        rows.append(
            {
                "position_sizing_id": f"portfolio_position_sizing_{sizing_index:08d}",
                "replay_index": sizing_index,
                "decision_mode": CURRENT_DECISION_MODE,
                "sizing_scope": "risk_budget_only",
                "sizing_state": sizing_state,
                "sizing_skip_reasons": unique_skip_reasons,
                "sequence_id": sequence_row.get("sequence_id"),
                "sequence_index": sequence_row.get("sequence_index"),
                "trade_key": sequence_row.get("trade_key"),
                "decision_date": sequence_row.get("decision_date"),
                "symbol": symbol,
                "selected_strategy": sequence_row.get("selected_strategy"),
                "current_account_equity": account_equity,
                "account_state_source": account_state_source,
                "account_state_id": (
                    account_state_contract.get("account_state_id")
                    if account_state_contract
                    else None
                ),
                "account_state_as_of_utc": (
                    account_state_contract.get("as_of_utc")
                    if account_state_contract
                    else None
                ),
                "available_funds_at_run_dollars": available_funds,
                "buying_power_at_run_dollars": buying_power,
                "committed_risk_before_run_dollars": committed_risk,
                "risk_per_trade_pct": risk_per_trade_pct,
                "base_trade_risk_budget_dollars": base_trade_risk_budget,
                "available_portfolio_heat_before_trade_dollars": heat_before_trade,
                "max_trade_risk_dollars": max_trade_risk_dollars,
                "max_portfolio_heat_pct": heat_pct,
                "symbol_risk_cap_dollars": symbol_cap,
                "position_risk_dollars": position_risk_dollars,
                "target_max_loss_dollars": position_risk_dollars,
                "contract_quantity": None,
                "contract_quantity_state": "deferred_to_execution_translation",
                "realized_return": None,
                "realized_pnl_dollars": None,
                "equity_before_trade": None,
                "equity_after_trade": None,
                "compounding": False,
                "requires_manual_approval": True,
                "trade_authorization": "not_authorized_by_position_sizing",
                "source_sequence_reference": {
                    "original_index": sequence_row.get("original_index"),
                    "source_fields": sequence_row.get("source_fields", {}),
                },
                **execution_realism,
            }
        )

    if leakage_counts:
        blockers.append("selection_leakage_flags_detected")

    sized_rows = [row for row in rows if row["sizing_state"] == "sized"]
    skipped_rows = [row for row in rows if row["sizing_state"] == "skipped"]
    no_trade_rows = [row for row in rows if "no_trade" in row["sizing_skip_reasons"]]
    selected_usable_rows = [
        row
        for row in sequenced_rows
        if bool(row.get("portfolio_usable")) and not _row_is_no_trade(row)
    ]

    sizing_skip_reason_counts = Counter(
        reason
        for row in skipped_rows
        for reason in row["sizing_skip_reasons"]
    )

    if blockers:
        decision_state = "blocked"
    elif sized_rows:
        decision_state = "current_position_sizing_ready"
    else:
        decision_state = "valid_no_trade"

    output_rows_path = output_dir / "signalforge_portfolio_position_sizing_replay.jsonl"
    output_summary_path = (
        output_dir / "signalforge_portfolio_position_sizing_replay_summary.json"
    )

    summary = {
        "adapter_type": "portfolio_position_sizing_replay_builder",
        "artifact_type": "signalforge_portfolio_position_sizing_replay",
        "contract": "portfolio_position_sizing_replay",
        "decision_mode": CURRENT_DECISION_MODE,
        "decision_state": decision_state,
        "sizing_scope": "risk_budget_only",
        "is_ready": len(blockers) == 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "input_sequence_row_count": len(selected_trade_sequence_rows),
        "selected_usable_sequence_row_count": len(selected_usable_rows),
        "no_trade_row_count": len(no_trade_rows),
        "sized_trade_count": len(sized_rows),
        "skipped_sequence_row_count": len(skipped_rows),
        "sizing_skip_reason_counts": dict(sorted(sizing_skip_reason_counts.items())),
        "leakage_flag_counts": dict(sorted(leakage_counts.items())),
        "capital_model": {
            "current_account_equity": account_equity,
            "risk_per_trade_pct": risk_per_trade_pct,
            "max_trade_risk_dollars": max_trade_risk_dollars,
            "max_portfolio_heat_pct": heat_pct,
            "max_portfolio_heat_dollars": max_heat_dollars,
            "existing_open_risk_dollars": open_risk,
            "pending_order_reserved_risk_dollars": pending_order_reserved_risk,
            "total_committed_risk_before_new_allocations_dollars": committed_risk,
            "available_funds_dollars": available_funds,
            "buying_power_dollars": buying_power,
            "newly_allocated_risk_dollars": newly_allocated_risk,
            "total_risk_after_new_allocations_dollars": _round_money(
                (committed_risk or 0.0) + newly_allocated_risk
            ),
            "remaining_portfolio_heat_dollars": _round_money(
                max(remaining_heat_dollars - newly_allocated_risk, 0.0)
            ),
            "remaining_available_new_risk_dollars": _round_money(
                max(available_new_risk_dollars - newly_allocated_risk, 0.0)
            ),
            "max_new_positions": max_new_positions,
            "symbol_risk_cap_dollars": symbol_cap,
            "compounding": False,
            "position_risk_formula": (
                "min(account_equity * risk_per_trade_pct, "
                "max_trade_risk_dollars, remaining_portfolio_heat, "
                "available_funds_if_supplied, optional_symbol_risk_cap)"
            ),
        },
        "account_state": {
            "source": account_state_source,
            "account_state_id": (
                account_state_contract.get("account_state_id")
                if account_state_contract
                else None
            ),
            "as_of_utc": (
                account_state_contract.get("as_of_utc")
                if account_state_contract
                else None
            ),
            "as_of_date": (
                account_state_contract.get("as_of_date")
                if account_state_contract
                else None
            ),
            "existing_open_symbol_count": len(open_symbols),
            "pending_order_symbol_count": len(pending_symbols),
            "existing_open_symbols": sorted(open_symbols),
            "pending_order_symbols": sorted(pending_symbols),
            "existing_open_risk_dollars": open_risk,
            "pending_order_reserved_risk_dollars": pending_order_reserved_risk,
            "total_committed_risk_dollars": committed_risk,
            "account_state_contract_is_ready": (
                account_state_contract.get("is_ready")
                if account_state_contract
                else None
            ),
        },
        "requires_manual_approval": True,
        "trade_authorization": "not_authorized_by_position_sizing",
        "depends_on": {
            "selected_trade_sequence_rows": "current_selected_trade_sequence",
            "selected_trade_sequence_summary": "current_selected_trade_sequence_summary",
        },
        "paths": {
            "rows_path": str(output_rows_path),
            "summary_path": str(output_summary_path),
        },
        "explicit_exclusions": [
            "realized_returns",
            "realized_pnl",
            "historical_compounding",
            "contract_quantity_selection",
            "option_chain_selection",
            "broker_execution",
            "live_orders",
            "automatic_order_submission",
        ],
    }

    write_jsonl(output_rows_path, rows)
    write_json(output_summary_path, summary)

    return PortfolioPositionSizingReplayResult(rows=rows, summary=summary)


def build_portfolio_position_sizing_replay(
    *,
    selected_trade_sequence_rows: list[dict[str, Any]],
    selected_trade_sequence_summary: dict[str, Any],
    output_dir: str | Path,
    starting_equity: float = 100000.0,
    risk_per_trade_pct: float = 0.01,
    max_trade_risk_dollars: float = 1000.0,
    min_realized_return: float = -1.0,
    max_realized_return: float = 10.0,
    mode: str = HISTORICAL_REPLAY_MODE,
    account_state: dict[str, Any] | None = None,
    current_account_equity: float | None = None,
    max_portfolio_heat_pct: float | None = None,
    existing_open_risk_dollars: float | None = None,
    max_new_positions: int | None = None,
    existing_open_symbols: Iterable[str] | None = None,
    pending_order_symbols: Iterable[str] | None = None,
    symbol_risk_cap_dollars: float | None = None,
) -> PortfolioPositionSizingReplayResult:
    mode = _normalize_position_sizing_mode(mode)

    if mode == HISTORICAL_REPLAY_MODE:
        return _build_historical_portfolio_position_sizing_replay(
            selected_trade_sequence_rows=selected_trade_sequence_rows,
            selected_trade_sequence_summary=selected_trade_sequence_summary,
            output_dir=output_dir,
            starting_equity=starting_equity,
            risk_per_trade_pct=risk_per_trade_pct,
            max_trade_risk_dollars=max_trade_risk_dollars,
            min_realized_return=min_realized_return,
            max_realized_return=max_realized_return,
        )

    return _build_current_portfolio_position_sizing(
        selected_trade_sequence_rows=selected_trade_sequence_rows,
        selected_trade_sequence_summary=selected_trade_sequence_summary,
        output_dir=output_dir,
        account_state=account_state,
        current_account_equity=current_account_equity,
        risk_per_trade_pct=risk_per_trade_pct,
        max_trade_risk_dollars=max_trade_risk_dollars,
        max_portfolio_heat_pct=max_portfolio_heat_pct,
        existing_open_risk_dollars=existing_open_risk_dollars,
        max_new_positions=max_new_positions,
        existing_open_symbols=existing_open_symbols,
        pending_order_symbols=pending_order_symbols,
        symbol_risk_cap_dollars=symbol_risk_cap_dollars,
    )


def build_from_paths(
    *,
    selected_trade_sequence_rows_path: str | Path,
    selected_trade_sequence_summary_path: str | Path,
    output_dir: str | Path,
    starting_equity: float = 100000.0,
    risk_per_trade_pct: float = 0.01,
    max_trade_risk_dollars: float = 1000.0,
    min_realized_return: float = -1.0,
    max_realized_return: float = 10.0,
    mode: str = HISTORICAL_REPLAY_MODE,
    account_state_path: str | Path | None = None,
    account_state: dict[str, Any] | None = None,
    current_account_equity: float | None = None,
    max_portfolio_heat_pct: float | None = None,
    existing_open_risk_dollars: float | None = None,
    max_new_positions: int | None = None,
    existing_open_symbols: Iterable[str] | None = None,
    pending_order_symbols: Iterable[str] | None = None,
    symbol_risk_cap_dollars: float | None = None,
) -> PortfolioPositionSizingReplayResult:
    selected_trade_sequence_rows = read_jsonl(selected_trade_sequence_rows_path)
    selected_trade_sequence_summary = read_json(selected_trade_sequence_summary_path)

    if account_state_path is not None:
        path_account_state = read_json(account_state_path)
        if account_state is not None and account_state != path_account_state:
            raise ValueError(
                "account_state and account_state_path supplied different payloads"
            )
        account_state = path_account_state

    return build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=selected_trade_sequence_rows,
        selected_trade_sequence_summary=selected_trade_sequence_summary,
        output_dir=output_dir,
        starting_equity=starting_equity,
        risk_per_trade_pct=risk_per_trade_pct,
        max_trade_risk_dollars=max_trade_risk_dollars,
        min_realized_return=min_realized_return,
        max_realized_return=max_realized_return,
        mode=mode,
        account_state=account_state,
        current_account_equity=current_account_equity,
        max_portfolio_heat_pct=max_portfolio_heat_pct,
        existing_open_risk_dollars=existing_open_risk_dollars,
        max_new_positions=max_new_positions,
        existing_open_symbols=existing_open_symbols,
        pending_order_symbols=pending_order_symbols,
        symbol_risk_cap_dollars=symbol_risk_cap_dollars,
    )
