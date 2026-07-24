from __future__ import annotations

# _FEATURE_NATIVE_OVERLAP_CONSTRAINED_ALLOCATION_V1
# _FEATURE_NATIVE_RANK_WEIGHT_MULTIPLIER_V1

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Optional


SCHEMA_VERSION = (
    "signalforge_feature_native_overlap_constrained_allocation.v1"
)


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def number(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None

    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None

    return parsed if math.isfinite(parsed) else None


def parse_date(value: Any) -> Optional[date]:
    text = clean(value)

    if len(text) < 10:
        return None

    try:
        return datetime.strptime(
            text[:10],
            "%Y-%m-%d",
        ).date()
    except ValueError:
        return None


def first_present(
    row: Mapping[str, Any],
    fields: Sequence[str],
) -> Any:
    for field in fields:
        value = row.get(field)

        if value not in (None, ""):
            return value

    return None


def _source_mapping(
    row: Mapping[str, Any],
) -> Mapping[str, Any]:
    source = row.get("source_row")

    if isinstance(source, Mapping):
        return source

    return {}


def _holding_period(
    row: Mapping[str, Any],
) -> int:
    candidates = (
        row.get("selected_holding_period_days"),
        row.get("holding_period_days"),
        _source_mapping(row).get(
            "selected_holding_period_days"
        ),
        _source_mapping(row).get(
            "holding_period_days"
        ),
    )

    for value in candidates:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            continue

        if parsed > 0:
            return parsed

    leg_id = clean(
        row.get("selected_leg_selection_id")
    )

    marker = "__"

    if marker in leg_id:
        for part in leg_id.split(marker):
            if part.endswith("d") and part[:-1].isdigit():
                return int(part[:-1])

    return 0


def _priority_tuple(
    trade: Mapping[str, Any],
) -> tuple[Any, ...]:
    score = number(
        trade.get("selected_expectancy_score")
    ) or 0.0
    sample_count = int(
        number(
            trade.get(
                "selected_expectancy_sample_count"
            )
        )
        or 0
    )
    holding = int(
        trade.get("holding_period_days")
        or 0
    )

    return (
        score,
        sample_count,
        -holding,
        clean(trade.get("symbol")),
        clean(trade.get("trade_id")),
    )


@dataclass(frozen=True)
class AllocationPolicy:
    policy_id: str
    heat_cap: Optional[float]
    max_open_positions: Optional[int]
    max_open_positions_per_symbol: Optional[int]
    risk_mode: str = "dynamic"
    risk_per_trade_pct: float = 0.01
    max_trade_risk_dollars: float = 1000.0

    def validate(self) -> None:
        if self.risk_mode not in {
            "dynamic",
            "source",
        }:
            raise ValueError(
                "risk_mode must be dynamic or source"
            )

        if (
            self.heat_cap is not None
            and not 0 < self.heat_cap <= 5
        ):
            raise ValueError(
                "heat_cap must be positive"
            )

        if (
            self.max_open_positions is not None
            and self.max_open_positions < 1
        ):
            raise ValueError(
                "max_open_positions must be >= 1"
            )

        if (
            self.max_open_positions_per_symbol
            is not None
            and self.max_open_positions_per_symbol < 1
        ):
            raise ValueError(
                "max_open_positions_per_symbol "
                "must be >= 1"
            )

        if self.risk_per_trade_pct <= 0:
            raise ValueError(
                "risk_per_trade_pct must be positive"
            )

        if self.max_trade_risk_dollars <= 0:
            raise ValueError(
                "max_trade_risk_dollars "
                "must be positive"
            )


def normalize_sized_trade(
    row: Mapping[str, Any],
) -> tuple[
    Optional[dict[str, Any]],
    list[str],
]:
    reasons: list[str] = []

    if clean(row.get("sizing_state")) != "sized":
        return None, reasons

    entry_date = parse_date(
        first_present(
            row,
            (
                "entry_date",
                "decision_date",
            ),
        )
    )
    exit_date = parse_date(
        first_present(
            row,
            (
                "portfolio_realization_date",
                "realization_date",
                "selected_outcome_availability_date",
                "outcome_availability_date",
                "outcome_date",
                "exit_date",
            ),
        )
    )
    source_risk = number(
        row.get("position_risk_dollars")
    )
    realized_return = number(
        row.get("realized_return")
    )

    if entry_date is None:
        reasons.append("missing_entry_date")

    if exit_date is None:
        reasons.append(
            "missing_exit_or_realization_date"
        )

    if (
        entry_date is not None
        and exit_date is not None
        and exit_date < entry_date
    ):
        reasons.append("exit_before_entry")

    if source_risk is None or source_risk <= 0:
        reasons.append(
            "missing_or_nonpositive_source_risk"
        )

    if realized_return is None:
        reasons.append(
            "missing_finite_realized_return"
        )
    elif realized_return < -1.0 - 1e-12:
        reasons.append(
            "realized_return_below_minus_one"
        )
    elif realized_return > 50.0 + 1e-12:
        reasons.append(
            "realized_return_above_integrity_bound"
        )

    leakage = bool(
        row.get(
            "selection_uses_future_rows"
        )
        or row.get(
            "selection_uses_current_row_outcome"
        )
        or row.get(
            "selection_uses_realized_outcome"
        )
    )

    if leakage:
        reasons.append(
            "selection_leakage_flag_present"
        )

    if reasons:
        return None, reasons

    trade_id = clean(
        row.get("position_sizing_id")
        or row.get("sequence_id")
    )

    return {
        "trade_id": trade_id,
        "sequence_id": clean(
            row.get("sequence_id")
        ),
        "sequence_index": row.get(
            "sequence_index"
        ),
        "trade_key": clean(
            row.get("trade_key")
        ),
        "symbol": clean(
            row.get("symbol")
        ).upper(),
        "strategy": clean(
            row.get("selected_strategy")
        ),
        "entry_date": entry_date,
        "exit_date": exit_date,
        "holding_period_days": (
            _holding_period(row)
        ),
        "source_position_risk_dollars": (
            float(source_risk)
        ),
        "realized_return": (
            float(realized_return)
        ),
        "selected_expectancy_score": number(
            row.get(
                "selected_expectancy_score"
            )
        ),
        "selected_expectancy_sample_count": (
            int(
                number(
                    row.get(
                        "selected_expectancy_sample_count"
                    )
                )
                or 0
            )
        ),
        "selected_expectancy_state": clean(
            row.get(
                "selected_expectancy_state"
            )
        ),
        "selection_state": clean(
            row.get("selection_state")
        ),
    }, reasons


def _max_drawdown(
    values: Sequence[float],
) -> float:
    if not values:
        return 0.0

    peak = values[0]
    worst = 0.0

    for value in values:
        peak = max(peak, value)

        if peak > 0:
            drawdown = value / peak - 1.0
            worst = min(worst, drawdown)

    return worst


def _daily_ratios(
    equity_values: Sequence[float],
) -> list[float]:
    ratios: list[float] = []

    for previous, current in zip(
        equity_values,
        equity_values[1:],
    ):
        if previous > 0:
            ratios.append(
                current / previous - 1.0
            )

    return ratios


def _annualized_sharpe(
    values: Sequence[float],
) -> Optional[float]:
    if len(values) < 2:
        return None

    standard_deviation = (
        statistics.stdev(values)
    )

    if standard_deviation <= 0:
        return None

    return (
        statistics.mean(values)
        / standard_deviation
        * math.sqrt(252.0)
    )


def _annualized_sortino(
    values: Sequence[float],
) -> Optional[float]:
    if len(values) < 2:
        return None

    downside = [
        min(value, 0.0)
        for value in values
    ]
    downside_deviation = math.sqrt(
        sum(value * value for value in downside)
        / len(downside)
    )

    if downside_deviation <= 0:
        return None

    return (
        statistics.mean(values)
        / downside_deviation
        * math.sqrt(252.0)
    )


def build_overlap_constrained_allocation(
    trades: Sequence[Mapping[str, Any]],
    *,
    policy: AllocationPolicy,
    starting_equity: float,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, Any],
]:
    policy.validate()

    if starting_equity <= 0:
        raise ValueError(
            "starting_equity must be positive"
        )

    normalized = [
        dict(trade)
        for trade in trades
    ]

    if not normalized:
        return [], [], {
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "policy_id": policy.policy_id,
            "candidate_trade_count": 0,
            "admitted_trade_count": 0,
            "rejected_trade_count": 0,
            "ending_equity": starting_equity,
        }

    entries: defaultdict[
        date,
        list[dict[str, Any]],
    ] = defaultdict(list)

    for trade in normalized:
        entries[trade["entry_date"]].append(
            trade
        )

    for day_trades in entries.values():
        day_trades.sort(
            key=_priority_tuple,
            reverse=True,
        )

    minimum_date = min(entries)
    maximum_date = max(
        trade["exit_date"]
        for trade in normalized
    )
    active: list[dict[str, Any]] = []
    equity = float(starting_equity)
    allocation_rows: list[
        dict[str, Any]
    ] = []
    daily_rows: list[
        dict[str, Any]
    ] = []
    admitted_count = 0
    rejected_count = 0
    rejection_counts: Counter[str] = Counter()
    admitted_strategy_counts: Counter[
        str
    ] = Counter()
    rejected_strategy_counts: Counter[
        str
    ] = Counter()
    admitted_year_counts: Counter[
        str
    ] = Counter()
    pnl_values: list[float] = []
    return_values: list[float] = []
    equity_values: list[float] = [
        equity
    ]
    max_positions = 0
    max_open_risk = 0.0
    max_heat = 0.0
    max_symbol_concentration = 0
    total_source_risk = 0.0
    total_allocated_risk = 0.0
    current_date = minimum_date

    while current_date <= maximum_date:
        equity_before_entries = equity
        open_risk_before = sum(
            float(
                position[
                    "allocated_risk_dollars"
                ]
            )
            for position in active
        )
        active_symbols = Counter(
            clean(position["symbol"])
            for position in active
        )
        admitted_today = 0
        rejected_today = 0

        for trade in entries.get(
            current_date,
            [],
        ):
            reasons: list[str] = []

            if policy.risk_mode == "source":
                base_risk = float(
                    trade[
                        "source_position_risk_dollars"
                    ]
                )
            else:
                base_risk = min(
                    equity
                    * policy.risk_per_trade_pct,
                    policy.max_trade_risk_dollars,
                )

            risk_multiplier = number(
                trade.get("risk_multiplier")
            )

            if risk_multiplier is None:
                risk_multiplier = 1.0

            if not 0.0 < risk_multiplier <= 1.0:
                reasons.append(
                    "invalid_risk_multiplier"
                )

            risk = base_risk * risk_multiplier

            if risk <= 0:
                reasons.append(
                    "nonpositive_dynamic_risk"
                )

            if (
                policy.max_open_positions
                is not None
                and len(active) + 1
                > policy.max_open_positions
            ):
                reasons.append(
                    "max_open_positions"
                )

            symbol = clean(
                trade.get("symbol")
            )

            if (
                policy.max_open_positions_per_symbol
                is not None
                and active_symbols[symbol] + 1
                > policy.max_open_positions_per_symbol
            ):
                reasons.append(
                    "max_open_positions_per_symbol"
                )

            prospective_risk = (
                open_risk_before
                + risk
            )

            if (
                policy.heat_cap is not None
                and prospective_risk
                > equity * policy.heat_cap
                + 1e-9
            ):
                reasons.append(
                    "portfolio_heat_cap"
                )

            admitted = not reasons
            allocated_pnl = None

            if admitted:
                allocated_pnl = (
                    risk
                    * float(
                        trade["realized_return"]
                    )
                )
                position = dict(trade)
                position.update(
                    {
                        "allocated_risk_dollars": (
                            risk
                        ),
                        "allocated_realized_pnl_dollars": (
                            allocated_pnl
                        ),
                    }
                )
                active.append(position)
                active_symbols[symbol] += 1
                open_risk_before += risk
                admitted_count += 1
                admitted_today += 1
                total_source_risk += float(
                    trade[
                        "source_position_risk_dollars"
                    ]
                )
                total_allocated_risk += risk
                admitted_strategy_counts[
                    clean(trade["strategy"])
                ] += 1
                admitted_year_counts[
                    current_date.isoformat()[:4]
                ] += 1
            else:
                rejected_count += 1
                rejected_today += 1
                rejected_strategy_counts[
                    clean(trade["strategy"])
                ] += 1

                for reason in reasons:
                    rejection_counts[reason] += 1

            allocation_rows.append(
                {
                    "allocation_policy_id": (
                        policy.policy_id
                    ),
                    "trade_id": trade["trade_id"],
                    "sequence_id": trade[
                        "sequence_id"
                    ],
                    "trade_key": trade[
                        "trade_key"
                    ],
                    "symbol": symbol,
                    "strategy": trade["strategy"],
                    "entry_date": (
                        trade["entry_date"]
                        .isoformat()
                    ),
                    "exit_date": (
                        trade["exit_date"]
                        .isoformat()
                    ),
                    "holding_period_days": (
                        trade[
                            "holding_period_days"
                        ]
                    ),
                    "selected_expectancy_score": (
                        trade[
                            "selected_expectancy_score"
                        ]
                    ),
                    "selected_expectancy_sample_count": (
                        trade[
                            "selected_expectancy_sample_count"
                        ]
                    ),
                    "allocation_state": (
                        "admitted"
                        if admitted
                        else "rejected"
                    ),
                    "allocation_rejection_reasons": (
                        reasons
                    ),
                    "equity_before_entry": (
                        equity
                    ),
                    "open_risk_before_entry": (
                        prospective_risk - risk
                    ),
                    "source_position_risk_dollars": (
                        trade[
                            "source_position_risk_dollars"
                        ]
                    ),
                    "base_risk_dollars": base_risk,
                    "risk_multiplier": risk_multiplier,
                    "rank_percentile": trade.get(
                        "rank_percentile"
                    ),
                    "rank_quartile": trade.get(
                        "rank_quartile"
                    ),
                    "rank_sizing_policy_id": trade.get(
                        "rank_sizing_policy_id"
                    ),
                    "allocated_risk_dollars": (
                        risk if admitted else None
                    ),
                    "realized_return": (
                        trade[
                            "realized_return"
                        ]
                    ),
                    "allocated_realized_pnl_dollars": (
                        allocated_pnl
                    ),
                    "active_position_count_before_entry": (
                        len(active) - 1
                        if admitted
                        else len(active)
                    ),
                    "active_symbol_count_before_entry": (
                        active_symbols[symbol] - 1
                        if admitted
                        else active_symbols[symbol]
                    ),
                }
            )

        pre_exit_open_risk = sum(
            float(
                position[
                    "allocated_risk_dollars"
                ]
            )
            for position in active
        )
        pre_exit_count = len(active)
        pre_exit_heat = (
            pre_exit_open_risk / equity
            if equity > 0
            else None
        )
        max_positions = max(
            max_positions,
            pre_exit_count,
        )
        max_open_risk = max(
            max_open_risk,
            pre_exit_open_risk,
        )

        if pre_exit_heat is not None:
            max_heat = max(
                max_heat,
                pre_exit_heat,
            )

        symbol_counts = Counter(
            clean(position["symbol"])
            for position in active
        )

        if symbol_counts:
            max_symbol_concentration = max(
                max_symbol_concentration,
                max(symbol_counts.values()),
            )

        exiting = [
            position
            for position in active
            if position["exit_date"]
            == current_date
        ]
        realized_pnl_today = sum(
            float(
                position[
                    "allocated_realized_pnl_dollars"
                ]
            )
            for position in exiting
        )
        equity += realized_pnl_today

        for position in exiting:
            pnl_values.append(
                float(
                    position[
                        "allocated_realized_pnl_dollars"
                    ]
                )
            )
            return_values.append(
                float(
                    position[
                        "realized_return"
                    ]
                )
            )

        active = [
            position
            for position in active
            if position["exit_date"]
            != current_date
        ]
        open_risk_after = sum(
            float(
                position[
                    "allocated_risk_dollars"
                ]
            )
            for position in active
        )
        daily_rows.append(
            {
                "allocation_policy_id": (
                    policy.policy_id
                ),
                "date": current_date.isoformat(),
                "equity_before_entries": (
                    equity_before_entries
                ),
                "entry_candidate_count": len(
                    entries.get(
                        current_date,
                        [],
                    )
                ),
                "admitted_entry_count": (
                    admitted_today
                ),
                "rejected_entry_count": (
                    rejected_today
                ),
                "active_position_count_pre_exit": (
                    pre_exit_count
                ),
                "open_risk_dollars_pre_exit": (
                    pre_exit_open_risk
                ),
                "portfolio_heat_pre_exit": (
                    pre_exit_heat
                ),
                "exit_count": len(exiting),
                "realized_pnl_dollars": (
                    realized_pnl_today
                ),
                "equity_after_exits": equity,
                "active_position_count_after_exit": (
                    len(active)
                ),
                "open_risk_dollars_after_exit": (
                    open_risk_after
                ),
            }
        )
        equity_values.append(equity)
        current_date += timedelta(days=1)

    blockers: list[str] = []

    if admitted_count + rejected_count != len(
        normalized
    ):
        blockers.append(
            "admitted_rejected_partition_mismatch"
        )

    if active:
        blockers.append(
            "positions_remain_open_after_final_date"
        )

    if (
        policy.heat_cap is not None
        and max_heat
        > policy.heat_cap + 1e-9
    ):
        blockers.append(
            "heat_cap_violation"
        )

    if (
        policy.max_open_positions
        is not None
        and max_positions
        > policy.max_open_positions
    ):
        blockers.append(
            "position_count_cap_violation"
        )

    if (
        policy.max_open_positions_per_symbol
        is not None
        and max_symbol_concentration
        > policy.max_open_positions_per_symbol
    ):
        blockers.append(
            "symbol_position_cap_violation"
        )

    gross_profit = sum(
        value
        for value in pnl_values
        if value > 0
    )
    gross_loss = abs(
        sum(
            value
            for value in pnl_values
            if value < 0
        )
    )
    profit_factor = (
        gross_profit / gross_loss
        if gross_loss > 0
        else None
    )
    daily_returns = _daily_ratios(
        equity_values
    )
    total_pnl = equity - starting_equity

    summary = {
        "artifact_type": (
            "signalforge_feature_native_overlap_constrained_allocation_policy"
        ),
        "schema_version": (
            SCHEMA_VERSION
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "policy": {
            "policy_id": policy.policy_id,
            "heat_cap": policy.heat_cap,
            "max_open_positions": (
                policy.max_open_positions
            ),
            "max_open_positions_per_symbol": (
                policy.max_open_positions_per_symbol
            ),
            "risk_mode": policy.risk_mode,
            "risk_per_trade_pct": (
                policy.risk_per_trade_pct
            ),
            "max_trade_risk_dollars": (
                policy.max_trade_risk_dollars
            ),
            "same_day_boundary": (
                "entry_before_exit"
            ),
            "same_day_admission_priority": (
                "selected_expectancy_score_then_sample_count"
            ),
        },
        "candidate_trade_count": len(
            normalized
        ),
        "admitted_trade_count": (
            admitted_count
        ),
        "rejected_trade_count": (
            rejected_count
        ),
        "admission_rate": (
            admitted_count / len(normalized)
        ),
        "rejection_reason_counts": dict(
            sorted(rejection_counts.items())
        ),
        "admitted_strategy_counts": dict(
            sorted(
                admitted_strategy_counts.items()
            )
        ),
        "rejected_strategy_counts": dict(
            sorted(
                rejected_strategy_counts.items()
            )
        ),
        "admitted_year_counts": dict(
            sorted(
                admitted_year_counts.items()
            )
        ),
        "capital": {
            "starting_equity": (
                starting_equity
            ),
            "ending_equity": equity,
            "total_pnl_dollars": total_pnl,
            "total_return": (
                equity / starting_equity - 1.0
            ),
            "total_source_risk_dollars": (
                total_source_risk
            ),
            "total_allocated_risk_dollars": (
                total_allocated_risk
            ),
        },
        "risk": {
            "maximum_active_position_count": (
                max_positions
            ),
            "maximum_open_risk_dollars": (
                max_open_risk
            ),
            "maximum_portfolio_heat": (
                max_heat
            ),
            "maximum_open_positions_per_symbol": (
                max_symbol_concentration
            ),
            "max_drawdown_pct": _max_drawdown(
                equity_values
            ),
        },
        "performance": {
            "realized_trade_count": len(
                pnl_values
            ),
            "winning_trade_count": sum(
                1
                for value in pnl_values
                if value > 0
            ),
            "losing_trade_count": sum(
                1
                for value in pnl_values
                if value < 0
            ),
            "flat_trade_count": sum(
                1
                for value in pnl_values
                if value == 0
            ),
            "win_rate": (
                sum(
                    1
                    for value in pnl_values
                    if value > 0
                )
                / len(pnl_values)
                if pnl_values
                else None
            ),
            "average_realized_return": (
                statistics.mean(
                    return_values
                )
                if return_values
                else None
            ),
            "median_realized_return": (
                statistics.median(
                    return_values
                )
                if return_values
                else None
            ),
            "gross_profit_dollars": (
                gross_profit
            ),
            "gross_loss_dollars": (
                gross_loss
            ),
            "profit_factor": (
                profit_factor
            ),
            "largest_win_dollars": (
                max(pnl_values)
                if pnl_values
                else None
            ),
            "largest_loss_dollars": (
                min(pnl_values)
                if pnl_values
                else None
            ),
            "event_day_annualized_sharpe": (
                _annualized_sharpe(
                    daily_returns
                )
            ),
            "event_day_annualized_sortino": (
                _annualized_sortino(
                    daily_returns
                )
            ),
        },
    }

    return allocation_rows, daily_rows, summary
