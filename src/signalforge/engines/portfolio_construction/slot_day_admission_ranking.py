from __future__ import annotations

# _FEATURE_NATIVE_SLOT_DAY_ADMISSION_RANKING_V1_0_1

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Any, Optional

from signalforge.engines.portfolio_construction.contract_executable_allocation import (
    ExecutableQuantityPolicy,
)
from signalforge.engines.portfolio_construction.contract_quantized_allocation import (
    clean,
    number,
)
from signalforge.engines.portfolio_construction.overlap_constrained_allocation import (
    AllocationPolicy,
    _annualized_sharpe,
    _annualized_sortino,
    _daily_ratios,
    _max_drawdown,
)


SCHEMA_VERSION = (
    "signalforge_feature_native_slot_day_admission_ranking.v1_0_1"
)
NON_EXECUTABLE_RANKING_SCORE = -1.0e300


@dataclass(frozen=True)
class AdmissionRankingPolicy:
    policy_id: str
    ranking_mode: str
    complexity_order: int

    def validate(self) -> None:
        if self.ranking_mode not in {
            "current_expectancy",
            "expectancy_per_sqrt_slot_day",
            "expectancy_per_slot_day",
            "expected_pnl_per_slot_day",
            "expected_pnl_per_capital_day",
        }:
            raise ValueError("Unsupported ranking mode.")


CURRENT_EXPECTANCY_CONTROL = AdmissionRankingPolicy(
    policy_id="current_expectancy_control",
    ranking_mode="current_expectancy",
    complexity_order=0,
)
EXPECTANCY_PER_SQRT_SLOT_DAY = AdmissionRankingPolicy(
    policy_id="expectancy_per_sqrt_slot_day",
    ranking_mode="expectancy_per_sqrt_slot_day",
    complexity_order=1,
)
EXPECTANCY_PER_SLOT_DAY = AdmissionRankingPolicy(
    policy_id="expectancy_per_slot_day",
    ranking_mode="expectancy_per_slot_day",
    complexity_order=2,
)
EXPECTED_PNL_PER_SLOT_DAY = AdmissionRankingPolicy(
    policy_id="expected_pnl_per_slot_day",
    ranking_mode="expected_pnl_per_slot_day",
    complexity_order=3,
)
EXPECTED_PNL_PER_CAPITAL_DAY = AdmissionRankingPolicy(
    policy_id="expected_pnl_per_capital_day",
    ranking_mode="expected_pnl_per_capital_day",
    complexity_order=4,
)

PRESPECIFIED_RANKING_POLICIES = (
    CURRENT_EXPECTANCY_CONTROL,
    EXPECTANCY_PER_SQRT_SLOT_DAY,
    EXPECTANCY_PER_SLOT_DAY,
    EXPECTED_PNL_PER_SLOT_DAY,
    EXPECTED_PNL_PER_CAPITAL_DAY,
)


def _signed_horizon_adjustment(
    score: float,
    days: int,
    exponent: float,
) -> float:
    penalty = float(max(days, 1)) ** exponent

    if score >= 0:
        return score / penalty

    return score * penalty


def _quantity_preview(
    trade: Mapping[str, Any],
    *,
    equity: float,
    allocation_policy: AllocationPolicy,
    quantity_policy: ExecutableQuantityPolicy,
) -> dict[str, float | int | bool]:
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

    return {
        "target_risk_dollars": target_risk,
        "desired_uncapped_contract_count": desired_uncapped,
        "contract_count": contract_count,
        "contract_cap_bound": bool(
            cap is not None
            and desired_uncapped > cap
            and contract_count > 0
        ),
        "allocated_capital_risk_dollars": (
            contract_count * one_contract_capital_risk
        ),
        "allocated_normalization_risk_dollars": (
            contract_count * one_contract_normalization_risk
        ),
    }


def ranking_components(
    trade: Mapping[str, Any],
    *,
    equity: float,
    allocation_policy: AllocationPolicy,
    quantity_policy: ExecutableQuantityPolicy,
    ranking_policy: AdmissionRankingPolicy,
) -> dict[str, float | int | str]:
    ranking_policy.validate()
    score = float(
        number(trade.get("selected_expectancy_score"))
        or 0.0
    )
    sample_count = int(
        number(
            trade.get("selected_expectancy_sample_count")
        )
        or 0
    )
    holding_days = max(
        int(trade.get("holding_period_days") or 0),
        1,
    )
    preview = _quantity_preview(
        trade,
        equity=equity,
        allocation_policy=allocation_policy,
        quantity_policy=quantity_policy,
    )
    allocated_capital_risk = float(
        preview["allocated_capital_risk_dollars"]
    )
    allocated_normalization_risk = float(
        preview["allocated_normalization_risk_dollars"]
    )
    expected_pnl = score * allocated_normalization_risk

    if ranking_policy.ranking_mode == "current_expectancy":
        primary = score
    elif (
        ranking_policy.ranking_mode
        == "expectancy_per_sqrt_slot_day"
    ):
        primary = _signed_horizon_adjustment(
            score,
            holding_days,
            0.5,
        )
    elif ranking_policy.ranking_mode == "expectancy_per_slot_day":
        primary = _signed_horizon_adjustment(
            score,
            holding_days,
            1.0,
        )
    elif ranking_policy.ranking_mode == "expected_pnl_per_slot_day":
        primary = _signed_horizon_adjustment(
            expected_pnl,
            holding_days,
            1.0,
        )
    else:
        numerator = _signed_horizon_adjustment(
            expected_pnl,
            holding_days,
            1.0,
        )
        primary = (
            numerator / allocated_capital_risk
            if allocated_capital_risk > 0
            else NON_EXECUTABLE_RANKING_SCORE
        )

    return {
        "ranking_primary_score": primary,
        "selected_expectancy_score": score,
        "selected_expectancy_sample_count": sample_count,
        "holding_period_days": holding_days,
        "expected_pnl_dollars": expected_pnl,
        "allocated_capital_risk_dollars": allocated_capital_risk,
        "allocated_normalization_risk_dollars": (
            allocated_normalization_risk
        ),
        "contract_count": int(preview["contract_count"]),
        "symbol": clean(trade.get("symbol")),
        "trade_id": clean(trade.get("trade_id")),
    }


def ranking_key(
    trade: Mapping[str, Any],
    *,
    equity: float,
    allocation_policy: AllocationPolicy,
    quantity_policy: ExecutableQuantityPolicy,
    ranking_policy: AdmissionRankingPolicy,
) -> tuple[Any, ...]:
    components = ranking_components(
        trade,
        equity=equity,
        allocation_policy=allocation_policy,
        quantity_policy=quantity_policy,
        ranking_policy=ranking_policy,
    )

    if ranking_policy.ranking_mode == "current_expectancy":
        return (
            components["selected_expectancy_score"],
            components["selected_expectancy_sample_count"],
            -components["holding_period_days"],
            components["symbol"],
            components["trade_id"],
        )

    return (
        components["ranking_primary_score"],
        components["selected_expectancy_score"],
        components["selected_expectancy_sample_count"],
        -components["holding_period_days"],
        components["symbol"],
        components["trade_id"],
    )


def _percentile(
    values: Sequence[float],
    percentile: float,
) -> Optional[float]:
    if not values:
        return None

    ordered = sorted(float(value) for value in values)
    index = round((len(ordered) - 1) * percentile)
    return ordered[index]


def build_slot_day_ranked_allocation(
    trades: Sequence[Mapping[str, Any]],
    *,
    allocation_policy: AllocationPolicy,
    quantity_policy: ExecutableQuantityPolicy,
    ranking_policy: AdmissionRankingPolicy,
    starting_equity: float,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, Any],
]:
    allocation_policy.validate()
    quantity_policy.validate()
    ranking_policy.validate()

    if starting_equity <= 0:
        raise ValueError("starting_equity must be positive")

    normalized = [dict(trade) for trade in trades]

    if not normalized:
        return [], [], {
            "artifact_type": (
                "signalforge_feature_native_slot_day_ranked_allocation"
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

    current_date = min(entries)
    maximum_date = max(
        trade["exit_date"]
        for trade in normalized
    )
    active: list[dict[str, Any]] = []
    equity = float(starting_equity)
    allocation_rows: list[dict[str, Any]] = []
    daily_rows: list[dict[str, Any]] = []
    rejection_counts: Counter[str] = Counter()
    admitted_strategy_counts: Counter[str] = Counter()
    admitted_holding_period_counts: Counter[int] = Counter()
    admitted_year_counts: Counter[str] = Counter()
    strategy_pnl: Counter[str] = Counter()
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

    while current_date <= maximum_date:
        equity_before_entries = equity
        open_risk = sum(
            float(
                position[
                    "allocated_capital_risk_dollars"
                ]
            )
            for position in active
        )
        active_symbols = Counter(
            clean(position["symbol"])
            for position in active
        )
        day_candidates = list(
            entries.get(current_date, [])
        )
        day_candidates.sort(
            key=lambda trade: ranking_key(
                trade,
                equity=equity,
                allocation_policy=allocation_policy,
                quantity_policy=quantity_policy,
                ranking_policy=ranking_policy,
            ),
            reverse=True,
        )
        admitted_today = 0
        rejected_today = 0

        for trade in day_candidates:
            components = ranking_components(
                trade,
                equity=equity,
                allocation_policy=allocation_policy,
                quantity_policy=quantity_policy,
                ranking_policy=ranking_policy,
            )
            preview = _quantity_preview(
                trade,
                equity=equity,
                allocation_policy=allocation_policy,
                quantity_policy=quantity_policy,
            )
            target_risk = float(
                preview["target_risk_dollars"]
            )
            desired_uncapped = int(
                preview[
                    "desired_uncapped_contract_count"
                ]
            )
            contract_count = int(
                preview["contract_count"]
            )
            allocated_capital_risk = float(
                preview[
                    "allocated_capital_risk_dollars"
                ]
            )
            allocated_normalization_risk = float(
                preview[
                    "allocated_normalization_risk_dollars"
                ]
            )
            cap_bound = bool(
                preview["contract_cap_bound"]
            )
            one_contract_capital_risk = float(
                trade[
                    "one_contract_capital_risk_dollars"
                ]
            )
            granularity_unused = max(
                target_risk
                - desired_uncapped
                * one_contract_capital_risk,
                0.0,
            )
            cap_unused = max(
                (
                    desired_uncapped
                    - contract_count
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
                allocation_policy.max_open_positions
                is not None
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
                reasons.append(
                    "max_open_positions_per_symbol"
                )

            prospective_risk = (
                open_risk + allocated_capital_risk
            )

            if (
                allocated_capital_risk > 0
                and allocation_policy.heat_cap
                is not None
                and prospective_risk
                > equity
                * allocation_policy.heat_cap
                + 1e-9
            ):
                reasons.append(
                    "portfolio_heat_cap"
                )

            admitted = not reasons
            realized_pnl = None
            risk_utilization = None

            if admitted:
                realized_pnl = (
                    allocated_normalization_risk
                    * float(
                        trade["realized_return"]
                    )
                )
                risk_utilization = (
                    allocated_capital_risk
                    / target_risk
                    if target_risk > 0
                    else None
                )
                position = dict(trade)
                position.update(
                    {
                        "contract_count": contract_count,
                        "target_risk_dollars": (
                            target_risk
                        ),
                        "allocated_capital_risk_dollars": (
                            allocated_capital_risk
                        ),
                        "allocated_normalization_risk_dollars": (
                            allocated_normalization_risk
                        ),
                        "allocated_realized_pnl_dollars": (
                            realized_pnl
                        ),
                    }
                )
                active.append(position)
                open_risk = prospective_risk
                active_symbols[symbol] += 1
                admitted_today += 1
                strategy = clean(
                    trade["strategy"]
                )
                admitted_strategy_counts[
                    strategy
                ] += 1
                admitted_holding_period_counts[
                    int(
                        trade[
                            "holding_period_days"
                        ]
                    )
                ] += 1
                admitted_year_counts[
                    current_date.isoformat()[:4]
                ] += 1
                strategy_pnl[strategy] += (
                    realized_pnl
                )
                contract_counts.append(
                    contract_count
                )
                total_target_risk += (
                    target_risk
                )
                total_allocated_capital_risk += (
                    allocated_capital_risk
                )
                total_allocated_normalization_risk += (
                    allocated_normalization_risk
                )
                total_granularity_unused += (
                    granularity_unused
                )
                total_cap_unused += cap_unused

                if risk_utilization is not None:
                    risk_utilizations.append(
                        risk_utilization
                    )

                if cap_bound:
                    capped_trade_count += 1
            else:
                rejected_today += 1

                if (
                    "one_contract_exceeds_trade_risk_budget"
                    in reasons
                ):
                    one_contract_too_large_count += 1

                for reason in reasons:
                    rejection_counts[
                        reason
                    ] += 1

            allocation_rows.append(
                {
                    "allocation_policy_id": (
                        allocation_policy.policy_id
                    ),
                    "quantity_policy_id": (
                        quantity_policy.policy_id
                    ),
                    "ranking_policy_id": (
                        ranking_policy.policy_id
                    ),
                    "trade_id": trade[
                        "trade_id"
                    ],
                    "sequence_id": trade[
                        "sequence_id"
                    ],
                    "trade_key": trade[
                        "trade_key"
                    ],
                    "symbol": symbol,
                    "strategy": trade[
                        "strategy"
                    ],
                    "entry_date": (
                        trade[
                            "entry_date"
                        ].isoformat()
                    ),
                    "exit_date": (
                        trade[
                            "exit_date"
                        ].isoformat()
                    ),
                    "holding_period_days": (
                        trade[
                            "holding_period_days"
                        ]
                    ),
                    "ranking_primary_score": (
                        components[
                            "ranking_primary_score"
                        ]
                    ),
                    "selected_expectancy_score": (
                        components[
                            "selected_expectancy_score"
                        ]
                    ),
                    "selected_expectancy_sample_count": (
                        components[
                            "selected_expectancy_sample_count"
                        ]
                    ),
                    "expected_pnl_dollars_at_entry": (
                        components[
                            "expected_pnl_dollars"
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
                    "equity_before_entry": equity,
                    "target_risk_dollars": (
                        target_risk
                    ),
                    "one_contract_capital_risk_dollars": (
                        one_contract_capital_risk
                    ),
                    "one_contract_normalization_risk_dollars": (
                        trade[
                            "one_contract_normalization_risk_dollars"
                        ]
                    ),
                    "desired_uncapped_contract_count": (
                        desired_uncapped
                    ),
                    "maximum_contracts_per_trade": (
                        quantity_policy.maximum_contracts_per_trade
                    ),
                    "contract_count": (
                        contract_count
                        if admitted
                        else 0
                    ),
                    "contract_cap_bound": (
                        cap_bound
                        if admitted
                        else False
                    ),
                    "allocated_capital_risk_dollars": (
                        allocated_capital_risk
                        if admitted
                        else None
                    ),
                    "allocated_normalization_risk_dollars": (
                        allocated_normalization_risk
                        if admitted
                        else None
                    ),
                    "risk_utilization": (
                        risk_utilization
                        if admitted
                        else None
                    ),
                    "granularity_unused_risk_dollars": (
                        granularity_unused
                        if admitted
                        else None
                    ),
                    "cap_unused_risk_dollars": (
                        cap_unused
                        if admitted
                        else None
                    ),
                    "realized_return": (
                        trade[
                            "realized_return"
                        ]
                    ),
                    "allocated_realized_pnl_dollars": (
                        realized_pnl
                    ),
                }
            )

        pre_exit_open_risk = sum(
            float(
                position[
                    "allocated_capital_risk_dollars"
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
        maximum_positions = max(
            maximum_positions,
            pre_exit_count,
        )
        maximum_open_risk = max(
            maximum_open_risk,
            pre_exit_open_risk,
        )

        if pre_exit_heat is not None:
            maximum_heat = max(
                maximum_heat,
                pre_exit_heat,
            )

        symbol_counts = Counter(
            clean(position["symbol"])
            for position in active
        )

        if symbol_counts:
            maximum_symbol_concentration = max(
                maximum_symbol_concentration,
                max(
                    symbol_counts.values()
                ),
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
            realized_returns.append(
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
                    "allocated_capital_risk_dollars"
                ]
            )
            for position in active
        )
        daily_rows.append(
            {
                "allocation_policy_id": (
                    allocation_policy.policy_id
                ),
                "quantity_policy_id": (
                    quantity_policy.policy_id
                ),
                "ranking_policy_id": (
                    ranking_policy.policy_id
                ),
                "date": (
                    current_date.isoformat()
                ),
                "equity_before_entries": (
                    equity_before_entries
                ),
                "entry_candidate_count": (
                    len(day_candidates)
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

    if active:
        blockers.append(
            "positions_remain_open_after_final_date"
        )

    if (
        allocation_policy.heat_cap is not None
        and maximum_heat
        > allocation_policy.heat_cap
        + 1e-9
    ):
        blockers.append(
            "heat_cap_violation"
        )

    if (
        allocation_policy.max_open_positions
        is not None
        and maximum_positions
        > allocation_policy.max_open_positions
    ):
        blockers.append(
            "position_count_cap_violation"
        )

    if (
        allocation_policy.max_open_positions_per_symbol
        is not None
        and maximum_symbol_concentration
        > allocation_policy.max_open_positions_per_symbol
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
    admitted_count = len(
        pnl_values
    )
    positive_strategy_pnl = {
        key: value
        for key, value in strategy_pnl.items()
        if value > 0
    }
    total_positive_strategy_pnl = sum(
        positive_strategy_pnl.values()
    )
    largest_positive_strategy_share = (
        max(
            positive_strategy_pnl.values()
        )
        / total_positive_strategy_pnl
        if total_positive_strategy_pnl > 0
        else None
    )

    summary = {
        "artifact_type": (
            "signalforge_feature_native_slot_day_ranked_allocation"
        ),
        "schema_version": SCHEMA_VERSION,
        "is_ready": not blockers,
        "blocker_count": len(
            blockers
        ),
        "blockers": blockers,
        "allocation_policy": {
            "policy_id": (
                allocation_policy.policy_id
            ),
            "heat_cap": (
                allocation_policy.heat_cap
            ),
            "max_open_positions": (
                allocation_policy.max_open_positions
            ),
            "max_open_positions_per_symbol": (
                allocation_policy.max_open_positions_per_symbol
            ),
            "risk_mode": (
                allocation_policy.risk_mode
            ),
            "risk_per_trade_pct": (
                allocation_policy.risk_per_trade_pct
            ),
            "max_trade_risk_dollars": (
                allocation_policy.max_trade_risk_dollars
            ),
            "same_day_boundary": (
                "entry_before_exit"
            ),
        },
        "quantity_policy": (
            asdict(quantity_policy)
        ),
        "ranking_policy": (
            asdict(ranking_policy)
        ),
        "candidate_trade_count": (
            len(normalized)
        ),
        "admitted_trade_count": (
            admitted_count
        ),
        "rejected_trade_count": (
            len(normalized)
            - admitted_count
        ),
        "admission_rate": (
            admitted_count
            / len(normalized)
        ),
        "rejection_reason_counts": dict(
            sorted(
                rejection_counts.items()
            )
        ),
        "admitted_strategy_counts": dict(
            sorted(
                admitted_strategy_counts.items()
            )
        ),
        "admitted_holding_period_counts": {
            str(key): value
            for key, value in sorted(
                admitted_holding_period_counts.items()
            )
        },
        "admitted_year_counts": dict(
            sorted(
                admitted_year_counts.items()
            )
        ),
        "strategy_pnl_dollars": dict(
            sorted(
                strategy_pnl.items()
            )
        ),
        "largest_positive_strategy_pnl_share": (
            largest_positive_strategy_share
        ),
        "capital": {
            "starting_equity": (
                starting_equity
            ),
            "ending_equity": equity,
            "total_pnl_dollars": (
                equity
                - starting_equity
            ),
            "total_return": (
                equity
                / starting_equity
                - 1.0
            ),
            "total_target_risk_dollars": (
                total_target_risk
            ),
            "total_allocated_capital_risk_dollars": (
                total_allocated_capital_risk
            ),
            "total_allocated_normalization_risk_dollars": (
                total_allocated_normalization_risk
            ),
            "total_granularity_unused_risk_dollars": (
                total_granularity_unused
            ),
            "total_contract_cap_unused_risk_dollars": (
                total_cap_unused
            ),
        },
        "performance": {
            "realized_trade_count": (
                admitted_count
            ),
            "winning_trade_count": sum(
                value > 0
                for value in pnl_values
            ),
            "losing_trade_count": sum(
                value < 0
                for value in pnl_values
            ),
            "flat_trade_count": sum(
                value == 0
                for value in pnl_values
            ),
            "win_rate": (
                sum(
                    value > 0
                    for value in pnl_values
                )
                / admitted_count
                if admitted_count
                else None
            ),
            "average_realized_return": (
                statistics.mean(
                    realized_returns
                )
                if realized_returns
                else None
            ),
            "median_realized_return": (
                statistics.median(
                    realized_returns
                )
                if realized_returns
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
        "risk": {
            "max_drawdown_pct": (
                _max_drawdown(
                    equity_values
                )
            ),
            "maximum_active_position_count": (
                maximum_positions
            ),
            "maximum_open_risk_dollars": (
                maximum_open_risk
            ),
            "maximum_portfolio_heat": (
                maximum_heat
            ),
            "maximum_open_positions_per_symbol": (
                maximum_symbol_concentration
            ),
        },
        "contracts": {
            "total_contract_count": (
                sum(contract_counts)
            ),
            "average_contracts_per_trade": (
                statistics.mean(
                    contract_counts
                )
                if contract_counts
                else None
            ),
            "median_contracts_per_trade": (
                statistics.median(
                    contract_counts
                )
                if contract_counts
                else None
            ),
            "p90_contracts_per_trade": (
                _percentile(
                    contract_counts,
                    0.90,
                )
            ),
            "maximum_contracts_per_trade": (
                max(contract_counts)
                if contract_counts
                else None
            ),
            "contract_cap_bound_trade_count": (
                capped_trade_count
            ),
            "contract_cap_bound_trade_rate": (
                capped_trade_count
                / admitted_count
                if admitted_count
                else None
            ),
            "one_contract_too_large_rejection_count": (
                one_contract_too_large_count
            ),
        },
        "risk_utilization": {
            "average": (
                statistics.mean(
                    risk_utilizations
                )
                if risk_utilizations
                else None
            ),
            "median": (
                statistics.median(
                    risk_utilizations
                )
                if risk_utilizations
                else None
            ),
            "p10": (
                _percentile(
                    risk_utilizations,
                    0.10,
                )
            ),
            "p90": (
                _percentile(
                    risk_utilizations,
                    0.90,
                )
            ),
        },
    }
    return allocation_rows, daily_rows, summary
