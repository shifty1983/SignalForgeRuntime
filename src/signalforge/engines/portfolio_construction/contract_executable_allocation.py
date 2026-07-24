from __future__ import annotations

# _FEATURE_NATIVE_CONTRACT_EXECUTABLE_ALLOCATION_V1

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, Optional

from signalforge.engines.portfolio_construction.contract_quantized_allocation import (
    clean,
    derive_one_contract_risk,
    number,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
    _annualized_sharpe,
    _annualized_sortino,
    _daily_ratios,
    _max_drawdown,
    _priority_tuple,
    normalize_sized_trade,
)


SCHEMA_VERSION = (
    "signalforge_feature_native_contract_executable_allocation.v1"
)


@dataclass(frozen=True)
class ExecutableQuantityPolicy:
    policy_id: str
    quantity_mode: str
    maximum_contracts_per_trade: Optional[int]

    def validate(self) -> None:
        if self.quantity_mode not in {
            "one_contract",
            "integer_risk_target",
        }:
            raise ValueError("Unsupported quantity mode.")

        if (
            self.maximum_contracts_per_trade is not None
            and self.maximum_contracts_per_trade < 1
        ):
            raise ValueError(
                "maximum_contracts_per_trade must be positive or None."
            )

        if (
            self.quantity_mode == "one_contract"
            and self.maximum_contracts_per_trade not in {None, 1}
        ):
            raise ValueError(
                "one_contract mode may only use a one-contract cap."
            )


def _minimum_leg_liquidity(
    selected_legs: Sequence[Mapping[str, Any]],
) -> tuple[Optional[float], Optional[float]]:
    volumes: list[float] = []
    open_interests: list[float] = []

    for leg in selected_legs:
        volume = number(leg.get("volume"))
        open_interest = number(leg.get("open_interest"))

        if volume is not None and volume >= 0:
            volumes.append(volume)

        if open_interest is not None and open_interest >= 0:
            open_interests.append(open_interest)

    return (
        min(volumes) if volumes else None,
        min(open_interests) if open_interests else None,
    )


def normalize_contract_executable_trade(
    row: Mapping[str, Any],
) -> tuple[Optional[dict[str, Any]], list[str]]:
    base, reasons = normalize_sized_trade(row)

    if base is None:
        return None, reasons

    selected_legs = row.get("selected_legs")

    if not isinstance(selected_legs, list):
        selected_legs = []

    risk, risk_reasons = derive_one_contract_risk(
        strategy=clean(row.get("selected_strategy")),
        selected_legs=selected_legs,
    )
    reasons = list(reasons) + list(risk_reasons)

    if reasons:
        return None, sorted(set(reasons))

    assert risk is not None
    minimum_volume, minimum_open_interest = _minimum_leg_liquidity(
        selected_legs
    )
    normalized = dict(base)
    normalized.update(
        {
            "one_contract_normalization_risk_dollars": float(
                risk["normalization_max_loss_per_contract"]
            ),
            "one_contract_capital_risk_dollars": float(
                risk["capital_requirement_per_contract"]
            ),
            "entry_net_mid_debit_per_share": float(
                risk["net_mid_debit_per_share"]
            ),
            "entry_net_conservative_debit_per_share": float(
                risk["net_conservative_debit_per_share"]
            ),
            "minimum_leg_entry_volume": minimum_volume,
            "minimum_leg_entry_open_interest": minimum_open_interest,
        }
    )
    return normalized, []


def _percentile(
    values: Sequence[float],
    percentile: float,
) -> Optional[float]:
    if not values:
        return None

    ordered = sorted(float(value) for value in values)
    index = round((len(ordered) - 1) * percentile)
    return ordered[index]


def build_contract_executable_allocation(
    trades: Sequence[Mapping[str, Any]],
    *,
    allocation_policy: AllocationPolicy,
    quantity_policy: ExecutableQuantityPolicy,
    starting_equity: float,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, Any],
]:
    allocation_policy.validate()
    quantity_policy.validate()

    if starting_equity <= 0:
        raise ValueError("starting_equity must be positive")

    normalized = [dict(trade) for trade in trades]

    if not normalized:
        return [], [], {
            "artifact_type": (
                "signalforge_feature_native_contract_executable_allocation"
            ),
            "schema_version": SCHEMA_VERSION,
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "candidate_trade_count": 0,
            "admitted_trade_count": 0,
            "rejected_trade_count": 0,
            "capital": {
                "starting_equity": starting_equity,
                "ending_equity": starting_equity,
                "total_pnl_dollars": 0.0,
                "total_return": 0.0,
            },
        }

    entries: defaultdict[date, list[dict[str, Any]]] = defaultdict(list)

    for trade in normalized:
        entries[trade["entry_date"]].append(trade)

    for rows in entries.values():
        rows.sort(key=_priority_tuple, reverse=True)

    current_date = min(entries)
    maximum_date = max(trade["exit_date"] for trade in normalized)
    active: list[dict[str, Any]] = []
    equity = float(starting_equity)
    allocation_rows: list[dict[str, Any]] = []
    daily_rows: list[dict[str, Any]] = []
    rejection_counts: Counter[str] = Counter()
    admitted_strategy_counts: Counter[str] = Counter()
    admitted_year_counts: Counter[str] = Counter()
    contract_counts: list[int] = []
    risk_utilizations: list[float] = []
    pnl_values: list[float] = []
    realized_returns: list[float] = []
    equity_values: list[float] = [equity]
    maximum_positions = 0
    maximum_open_risk = 0.0
    maximum_heat = 0.0
    maximum_symbol_concentration = 0
    total_target_risk = 0.0
    total_allocated_capital_risk = 0.0
    total_allocated_normalization_risk = 0.0
    total_granularity_unused = 0.0
    total_cap_unused = 0.0
    capped_trade_count = 0
    one_contract_too_large_count = 0
    contract_count_exceeds_min_volume_count = 0
    contract_count_exceeds_min_open_interest_count = 0

    while current_date <= maximum_date:
        equity_before_entries = equity
        open_risk = sum(
            float(position["allocated_capital_risk_dollars"])
            for position in active
        )
        active_symbols = Counter(
            clean(position["symbol"]) for position in active
        )
        admitted_today = 0
        rejected_today = 0

        for trade in entries.get(current_date, []):
            target_risk = min(
                equity * allocation_policy.risk_per_trade_pct,
                allocation_policy.max_trade_risk_dollars,
            )
            one_contract_capital_risk = float(
                trade["one_contract_capital_risk_dollars"]
            )
            one_contract_normalization_risk = float(
                trade["one_contract_normalization_risk_dollars"]
            )
            desired_uncapped = int(
                math.floor(
                    (target_risk + 1e-9)
                    / one_contract_capital_risk
                )
            )

            if quantity_policy.quantity_mode == "one_contract":
                contract_count = 1 if desired_uncapped >= 1 else 0
            else:
                contract_count = desired_uncapped

            cap = quantity_policy.maximum_contracts_per_trade

            if cap is not None:
                contract_count = min(contract_count, cap)

            cap_bound = (
                cap is not None
                and desired_uncapped > cap
                and contract_count > 0
            )
            allocated_capital_risk = (
                contract_count * one_contract_capital_risk
            )
            allocated_normalization_risk = (
                contract_count * one_contract_normalization_risk
            )
            granularity_unused = max(
                target_risk
                - desired_uncapped * one_contract_capital_risk,
                0.0,
            )
            cap_unused = max(
                (
                    desired_uncapped - contract_count
                )
                * one_contract_capital_risk,
                0.0,
            )
            reasons: list[str] = []

            if contract_count < 1:
                reasons.append(
                    "one_contract_exceeds_trade_risk_budget"
                )

            if (
                allocation_policy.max_open_positions is not None
                and len(active) + 1
                > allocation_policy.max_open_positions
            ):
                reasons.append("max_open_positions")

            symbol = clean(trade.get("symbol"))

            if (
                allocation_policy.max_open_positions_per_symbol
                is not None
                and active_symbols[symbol] + 1
                > allocation_policy.max_open_positions_per_symbol
            ):
                reasons.append("max_open_positions_per_symbol")

            prospective_risk = open_risk + allocated_capital_risk

            if (
                allocated_capital_risk > 0
                and allocation_policy.heat_cap is not None
                and prospective_risk
                > equity * allocation_policy.heat_cap + 1e-9
            ):
                reasons.append("portfolio_heat_cap")

            admitted = not reasons
            realized_pnl = None
            risk_utilization = None

            if admitted:
                realized_pnl = (
                    allocated_normalization_risk
                    * float(trade["realized_return"])
                )
                risk_utilization = (
                    allocated_capital_risk / target_risk
                    if target_risk > 0
                    else None
                )
                position = dict(trade)
                position.update(
                    {
                        "contract_count": contract_count,
                        "target_risk_dollars": target_risk,
                        "allocated_capital_risk_dollars": (
                            allocated_capital_risk
                        ),
                        "allocated_normalization_risk_dollars": (
                            allocated_normalization_risk
                        ),
                        "allocated_realized_pnl_dollars": realized_pnl,
                    }
                )
                active.append(position)
                open_risk = prospective_risk
                active_symbols[symbol] += 1
                admitted_today += 1
                admitted_strategy_counts[clean(trade["strategy"])] += 1
                admitted_year_counts[current_date.isoformat()[:4]] += 1
                contract_counts.append(contract_count)
                total_target_risk += target_risk
                total_allocated_capital_risk += allocated_capital_risk
                total_allocated_normalization_risk += (
                    allocated_normalization_risk
                )
                total_granularity_unused += granularity_unused
                total_cap_unused += cap_unused

                if risk_utilization is not None:
                    risk_utilizations.append(risk_utilization)

                if cap_bound:
                    capped_trade_count += 1

                minimum_volume = number(
                    trade.get("minimum_leg_entry_volume")
                )
                minimum_open_interest = number(
                    trade.get("minimum_leg_entry_open_interest")
                )

                if (
                    minimum_volume is not None
                    and contract_count > minimum_volume
                ):
                    contract_count_exceeds_min_volume_count += 1

                if (
                    minimum_open_interest is not None
                    and contract_count > minimum_open_interest
                ):
                    contract_count_exceeds_min_open_interest_count += 1
            else:
                rejected_today += 1

                if (
                    "one_contract_exceeds_trade_risk_budget"
                    in reasons
                ):
                    one_contract_too_large_count += 1

                for reason in reasons:
                    rejection_counts[reason] += 1

            allocation_rows.append(
                {
                    "allocation_policy_id": allocation_policy.policy_id,
                    "quantity_policy_id": quantity_policy.policy_id,
                    "trade_id": trade["trade_id"],
                    "sequence_id": trade["sequence_id"],
                    "trade_key": trade["trade_key"],
                    "symbol": symbol,
                    "strategy": trade["strategy"],
                    "entry_date": trade["entry_date"].isoformat(),
                    "exit_date": trade["exit_date"].isoformat(),
                    "holding_period_days": trade["holding_period_days"],
                    "selected_expectancy_score": (
                        trade["selected_expectancy_score"]
                    ),
                    "selected_expectancy_sample_count": (
                        trade["selected_expectancy_sample_count"]
                    ),
                    "allocation_state": (
                        "admitted" if admitted else "rejected"
                    ),
                    "allocation_rejection_reasons": reasons,
                    "equity_before_entry": equity,
                    "open_risk_before_entry": (
                        prospective_risk - allocated_capital_risk
                    ),
                    "target_risk_dollars": target_risk,
                    "one_contract_capital_risk_dollars": (
                        one_contract_capital_risk
                    ),
                    "one_contract_normalization_risk_dollars": (
                        one_contract_normalization_risk
                    ),
                    "desired_uncapped_contract_count": desired_uncapped,
                    "maximum_contracts_per_trade": cap,
                    "contract_count": contract_count if admitted else 0,
                    "contract_cap_bound": cap_bound if admitted else False,
                    "allocated_capital_risk_dollars": (
                        allocated_capital_risk if admitted else None
                    ),
                    "allocated_normalization_risk_dollars": (
                        allocated_normalization_risk if admitted else None
                    ),
                    "risk_utilization": (
                        risk_utilization if admitted else None
                    ),
                    "granularity_unused_risk_dollars": (
                        granularity_unused if admitted else None
                    ),
                    "cap_unused_risk_dollars": (
                        cap_unused if admitted else None
                    ),
                    "minimum_leg_entry_volume": (
                        trade.get("minimum_leg_entry_volume")
                    ),
                    "minimum_leg_entry_open_interest": (
                        trade.get("minimum_leg_entry_open_interest")
                    ),
                    "realized_return": trade["realized_return"],
                    "allocated_realized_pnl_dollars": realized_pnl,
                    "active_position_count_before_entry": (
                        len(active) - 1 if admitted else len(active)
                    ),
                    "active_symbol_count_before_entry": (
                        active_symbols[symbol] - 1
                        if admitted
                        else active_symbols[symbol]
                    ),
                }
            )

        pre_exit_open_risk = sum(
            float(position["allocated_capital_risk_dollars"])
            for position in active
        )
        pre_exit_count = len(active)
        pre_exit_heat = (
            pre_exit_open_risk / equity
            if equity > 0
            else None
        )
        maximum_positions = max(maximum_positions, pre_exit_count)
        maximum_open_risk = max(maximum_open_risk, pre_exit_open_risk)

        if pre_exit_heat is not None:
            maximum_heat = max(maximum_heat, pre_exit_heat)

        symbol_counts = Counter(
            clean(position["symbol"]) for position in active
        )

        if symbol_counts:
            maximum_symbol_concentration = max(
                maximum_symbol_concentration,
                max(symbol_counts.values()),
            )

        exiting = [
            position
            for position in active
            if position["exit_date"] == current_date
        ]
        realized_pnl_today = sum(
            float(position["allocated_realized_pnl_dollars"])
            for position in exiting
        )
        equity += realized_pnl_today

        for position in exiting:
            pnl_values.append(
                float(position["allocated_realized_pnl_dollars"])
            )
            realized_returns.append(float(position["realized_return"]))

        active = [
            position
            for position in active
            if position["exit_date"] != current_date
        ]
        open_risk_after = sum(
            float(position["allocated_capital_risk_dollars"])
            for position in active
        )
        daily_rows.append(
            {
                "allocation_policy_id": allocation_policy.policy_id,
                "quantity_policy_id": quantity_policy.policy_id,
                "date": current_date.isoformat(),
                "equity_before_entries": equity_before_entries,
                "entry_candidate_count": len(entries.get(current_date, [])),
                "admitted_entry_count": admitted_today,
                "rejected_entry_count": rejected_today,
                "active_position_count_pre_exit": pre_exit_count,
                "open_risk_dollars_pre_exit": pre_exit_open_risk,
                "portfolio_heat_pre_exit": pre_exit_heat,
                "exit_count": len(exiting),
                "realized_pnl_dollars": realized_pnl_today,
                "equity_after_exits": equity,
                "active_position_count_after_exit": len(active),
                "open_risk_dollars_after_exit": open_risk_after,
            }
        )
        equity_values.append(equity)
        current_date += timedelta(days=1)

    blockers: list[str] = []

    if active:
        blockers.append("positions_remain_open_after_final_date")

    if (
        allocation_policy.heat_cap is not None
        and maximum_heat > allocation_policy.heat_cap + 1e-9
    ):
        blockers.append("heat_cap_violation")

    if (
        allocation_policy.max_open_positions is not None
        and maximum_positions > allocation_policy.max_open_positions
    ):
        blockers.append("position_count_cap_violation")

    if (
        allocation_policy.max_open_positions_per_symbol is not None
        and maximum_symbol_concentration
        > allocation_policy.max_open_positions_per_symbol
    ):
        blockers.append("symbol_position_cap_violation")

    gross_profit = sum(value for value in pnl_values if value > 0)
    gross_loss = abs(sum(value for value in pnl_values if value < 0))
    profit_factor = (
        gross_profit / gross_loss if gross_loss > 0 else None
    )
    daily_returns = _daily_ratios(equity_values)
    admitted_count = len(pnl_values)
    rejected_count = len(normalized) - admitted_count

    summary = {
        "artifact_type": (
            "signalforge_feature_native_contract_executable_allocation"
        ),
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "allocation_policy": {
            "policy_id": allocation_policy.policy_id,
            "heat_cap": allocation_policy.heat_cap,
            "max_open_positions": allocation_policy.max_open_positions,
            "max_open_positions_per_symbol": (
                allocation_policy.max_open_positions_per_symbol
            ),
            "risk_mode": allocation_policy.risk_mode,
            "risk_per_trade_pct": allocation_policy.risk_per_trade_pct,
            "max_trade_risk_dollars": (
                allocation_policy.max_trade_risk_dollars
            ),
            "same_day_boundary": "entry_before_exit",
            "same_day_admission_priority": (
                "selected_expectancy_score_then_sample_count_"
                "then_shorter_holding_period"
            ),
        },
        "quantity_policy": asdict(quantity_policy),
        "candidate_trade_count": len(normalized),
        "admitted_trade_count": admitted_count,
        "rejected_trade_count": rejected_count,
        "admission_rate": admitted_count / len(normalized),
        "rejection_reason_counts": dict(sorted(rejection_counts.items())),
        "admitted_strategy_counts": dict(
            sorted(admitted_strategy_counts.items())
        ),
        "admitted_year_counts": dict(
            sorted(admitted_year_counts.items())
        ),
        "capital": {
            "starting_equity": starting_equity,
            "ending_equity": equity,
            "total_pnl_dollars": equity - starting_equity,
            "total_return": equity / starting_equity - 1.0,
            "total_target_risk_dollars": total_target_risk,
            "total_allocated_capital_risk_dollars": (
                total_allocated_capital_risk
            ),
            "total_allocated_normalization_risk_dollars": (
                total_allocated_normalization_risk
            ),
            "total_granularity_unused_risk_dollars": (
                total_granularity_unused
            ),
            "total_contract_cap_unused_risk_dollars": total_cap_unused,
        },
        "performance": {
            "realized_trade_count": admitted_count,
            "winning_trade_count": sum(value > 0 for value in pnl_values),
            "losing_trade_count": sum(value < 0 for value in pnl_values),
            "flat_trade_count": sum(value == 0 for value in pnl_values),
            "win_rate": (
                sum(value > 0 for value in pnl_values) / admitted_count
                if admitted_count
                else None
            ),
            "average_realized_return": (
                statistics.mean(realized_returns)
                if realized_returns
                else None
            ),
            "median_realized_return": (
                statistics.median(realized_returns)
                if realized_returns
                else None
            ),
            "gross_profit_dollars": gross_profit,
            "gross_loss_dollars": gross_loss,
            "profit_factor": profit_factor,
            "largest_win_dollars": max(pnl_values) if pnl_values else None,
            "largest_loss_dollars": min(pnl_values) if pnl_values else None,
            "event_day_annualized_sharpe": _annualized_sharpe(
                daily_returns
            ),
            "event_day_annualized_sortino": _annualized_sortino(
                daily_returns
            ),
        },
        "risk": {
            "max_drawdown_pct": _max_drawdown(equity_values),
            "maximum_active_position_count": maximum_positions,
            "maximum_open_risk_dollars": maximum_open_risk,
            "maximum_portfolio_heat": maximum_heat,
            "maximum_open_positions_per_symbol": (
                maximum_symbol_concentration
            ),
        },
        "contracts": {
            "total_contract_count": sum(contract_counts),
            "average_contracts_per_trade": (
                statistics.mean(contract_counts)
                if contract_counts
                else None
            ),
            "median_contracts_per_trade": (
                statistics.median(contract_counts)
                if contract_counts
                else None
            ),
            "p90_contracts_per_trade": _percentile(
                contract_counts,
                0.90,
            ),
            "p99_contracts_per_trade": _percentile(
                contract_counts,
                0.99,
            ),
            "maximum_contracts_per_trade": (
                max(contract_counts) if contract_counts else None
            ),
            "contract_cap_bound_trade_count": capped_trade_count,
            "contract_cap_bound_trade_rate": (
                capped_trade_count / admitted_count
                if admitted_count
                else None
            ),
            "one_contract_too_large_rejection_count": (
                one_contract_too_large_count
            ),
        },
        "risk_utilization": {
            "average": (
                statistics.mean(risk_utilizations)
                if risk_utilizations
                else None
            ),
            "median": (
                statistics.median(risk_utilizations)
                if risk_utilizations
                else None
            ),
            "p10": _percentile(risk_utilizations, 0.10),
            "p90": _percentile(risk_utilizations, 0.90),
        },
        "liquidity_observability": {
            "liquidity_cap_enforced": False,
            "minimum_leg_volume_available_trade_count": sum(
                number(trade.get("minimum_leg_entry_volume")) is not None
                for trade in normalized
            ),
            "minimum_leg_open_interest_available_trade_count": sum(
                number(
                    trade.get("minimum_leg_entry_open_interest")
                )
                is not None
                for trade in normalized
            ),
            "admitted_contract_count_exceeds_minimum_leg_volume_count": (
                contract_count_exceeds_min_volume_count
            ),
            "admitted_contract_count_exceeds_minimum_leg_open_interest_count": (
                contract_count_exceeds_min_open_interest_count
            ),
            "interpretation": (
                "Contract caps are capacity sensitivities. Historical "
                "entry volume and open interest are reported but are not "
                "used as executable fill guarantees."
            ),
        },
    }
    return allocation_rows, daily_rows, summary
