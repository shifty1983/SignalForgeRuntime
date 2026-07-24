from __future__ import annotations

# _FEATURE_NATIVE_CONTRACT_QUANTIZED_ALLOCATION_V1
# _CONTRACT_DOLLAR_QUANTIZATION_V1

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Optional


CONTRACT_MULTIPLIER = 100.0
MINIMUM_DEFINED_RISK_DOLLARS = 1.0
CONTRACT_DOLLAR_DECIMALS = 2


def quantize_contract_dollars(value: float) -> float:
    """Normalize binary floating noise to executable dollar cents."""
    return round(
        float(value) + 1e-9,
        CONTRACT_DOLLAR_DECIMALS,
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


def _price(
    leg: Mapping[str, Any],
    *,
    mode: str,
) -> Optional[float]:
    action = clean(leg.get("action")).lower()
    bid = number(leg.get("bid"))
    ask = number(leg.get("ask"))
    mid = number(leg.get("mid_price"))

    if mid is None and bid is not None and ask is not None:
        mid = (bid + ask) / 2.0

    if mode == "mid":
        return mid

    if mode != "conservative":
        raise ValueError("Unsupported price mode.")

    if action == "buy":
        return ask if ask is not None else mid

    if action == "sell":
        return bid if bid is not None else mid

    return None


def _signed_premium(
    leg: Mapping[str, Any],
    *,
    mode: str,
) -> Optional[float]:
    price = _price(leg, mode=mode)
    quantity = number(leg.get("quantity")) or 1.0
    action = clean(leg.get("action")).lower()

    if price is None or price < 0:
        return None

    if action == "buy":
        return price * quantity

    if action == "sell":
        return -price * quantity

    return None


def _wing_width(
    legs: Sequence[Mapping[str, Any]],
) -> Optional[float]:
    widths: list[float] = []

    for option_right in ("call", "put"):
        strikes = sorted(
            {
                float(strike)
                for leg in legs
                if clean(leg.get("option_right")).lower()
                == option_right
                and (
                    strike := number(leg.get("strike"))
                )
                is not None
            }
        )

        if len(strikes) >= 2:
            widths.append(max(strikes) - min(strikes))

    return max(widths) if widths else None


def derive_one_contract_risk(
    *,
    strategy: str,
    selected_legs: Sequence[Mapping[str, Any]],
) -> tuple[Optional[dict[str, float]], list[str]]:
    reasons: list[str] = []

    if not selected_legs:
        return None, ["missing_selected_legs"]

    mid_premiums: list[float] = []
    conservative_premiums: list[float] = []

    for leg in selected_legs:
        mid_value = _signed_premium(
            leg,
            mode="mid",
        )
        conservative_value = _signed_premium(
            leg,
            mode="conservative",
        )

        if mid_value is None:
            reasons.append("missing_mid_entry_price")
            continue

        if conservative_value is None:
            reasons.append(
                "missing_conservative_entry_price"
            )
            continue

        mid_premiums.append(mid_value)
        conservative_premiums.append(
            conservative_value
        )

    if reasons:
        return None, sorted(set(reasons))

    net_mid_debit = sum(mid_premiums)
    net_conservative_debit = sum(
        conservative_premiums
    )
    strategy_name = clean(strategy).lower()

    debit_risk_strategies = {
        "long_call",
        "long_put",
        "bull_call_debit_spread",
        "bear_put_debit_spread",
        "calendar_spread",
        "diagonal_spread",
    }
    credit_risk_strategies = {
        "put_credit_spread",
        "call_credit_spread",
        "iron_condor",
        "iron_butterfly",
    }

    if strategy_name in debit_risk_strategies:
        normalization_max_loss = (
            net_mid_debit * CONTRACT_MULTIPLIER
        )
        capital_requirement = (
            net_conservative_debit
            * CONTRACT_MULTIPLIER
        )
    elif strategy_name in credit_risk_strategies:
        width = _wing_width(selected_legs)

        if width is None or width <= 0:
            return None, ["missing_positive_defined_risk_width"]

        mid_credit = max(-net_mid_debit, 0.0)
        conservative_credit = max(
            -net_conservative_debit,
            0.0,
        )
        normalization_max_loss = (
            width - mid_credit
        ) * CONTRACT_MULTIPLIER
        capital_requirement = (
            width - conservative_credit
        ) * CONTRACT_MULTIPLIER
    else:
        return None, ["unsupported_strategy"]

    normalization_max_loss = quantize_contract_dollars(
        normalization_max_loss
    )
    capital_requirement = quantize_contract_dollars(
        capital_requirement
    )

    if (
        not math.isfinite(normalization_max_loss)
        or normalization_max_loss
        < MINIMUM_DEFINED_RISK_DOLLARS
    ):
        reasons.append(
            "normalization_max_loss_below_floor"
        )

    if (
        not math.isfinite(capital_requirement)
        or capital_requirement
        < MINIMUM_DEFINED_RISK_DOLLARS
    ):
        reasons.append(
            "capital_requirement_below_floor"
        )

    if reasons:
        return None, sorted(set(reasons))

    return {
        "normalization_max_loss_per_contract": (
            normalization_max_loss
        ),
        "capital_requirement_per_contract": (
            capital_requirement
        ),
        "net_mid_debit_per_share": net_mid_debit,
        "net_conservative_debit_per_share": (
            net_conservative_debit
        ),
    }, []


def infer_holding_period_days(
    row: Mapping[str, Any],
) -> int:
    for value in (
        row.get("selected_holding_period_days"),
        row.get("holding_period_days"),
    ):
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            continue

        if parsed > 0:
            return parsed

    leg_id = clean(
        row.get("selected_leg_selection_id")
    )

    for part in leg_id.split("__"):
        if part.endswith("d") and part[:-1].isdigit():
            return int(part[:-1])

    return 0


def normalize_sized_trade(
    row: Mapping[str, Any],
) -> tuple[Optional[dict[str, Any]], list[str]]:
    reasons: list[str] = []

    if clean(row.get("sizing_state")) != "sized":
        return None, reasons

    entry_date = parse_date(
        row.get("decision_date")
        or row.get("entry_date")
    )
    exit_date = parse_date(
        row.get("portfolio_realization_date")
        or row.get("realization_date")
        or row.get(
            "selected_outcome_availability_date"
        )
        or row.get("outcome_availability_date")
        or row.get("exit_date")
    )
    realized_return = number(
        row.get("realized_return")
    )
    selected_legs = row.get("selected_legs")

    if not isinstance(selected_legs, list):
        selected_legs = []

    risk, risk_reasons = derive_one_contract_risk(
        strategy=clean(
            row.get("selected_strategy")
        ),
        selected_legs=selected_legs,
    )
    reasons.extend(risk_reasons)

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

    if (
        row.get("selection_uses_future_rows") is True
        or row.get(
            "selection_uses_current_row_outcome"
        )
        is True
        or row.get(
            "selection_uses_realized_outcome"
        )
        is True
    ):
        reasons.append(
            "selection_leakage_flag_present"
        )

    if reasons:
        return None, sorted(set(reasons))

    assert risk is not None
    return {
        "trade_id": clean(
            row.get("position_sizing_id")
            or row.get("sequence_id")
        ),
        "sequence_id": clean(
            row.get("sequence_id")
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
            infer_holding_period_days(row)
        ),
        "selected_expectancy_score": number(
            row.get("selected_expectancy_score")
        ),
        "selected_expectancy_sample_count": int(
            number(
                row.get(
                    "selected_expectancy_sample_count"
                )
            )
            or 0
        ),
        "realized_return": float(
            realized_return
        ),
        **risk,
    }, []


def priority_tuple(
    trade: Mapping[str, Any],
) -> tuple[Any, ...]:
    return (
        number(
            trade.get(
                "selected_expectancy_score"
            )
        )
        or 0.0,
        int(
            trade.get(
                "selected_expectancy_sample_count"
            )
            or 0
        ),
        -int(
            trade.get("holding_period_days")
            or 0
        ),
        clean(trade.get("symbol")),
        clean(trade.get("trade_id")),
    )


@dataclass(frozen=True)
class ContractAllocationPolicy:
    policy_id: str
    starting_equity: float
    quantity_mode: str
    risk_per_trade_pct: float = 0.01
    max_trade_risk_dollars: float = 1000.0
    maximum_portfolio_heat: float = 0.15
    maximum_open_positions: int = 15
    maximum_open_positions_per_symbol: int = 1
    maximum_contracts_per_trade: int = 10

    def validate(self) -> None:
        if self.starting_equity <= 0:
            raise ValueError(
                "starting_equity must be positive"
            )

        if self.quantity_mode not in {
            "one_contract",
            "integer_risk_target_cap_10",
        }:
            raise ValueError(
                "Unsupported quantity mode."
            )

        if not 0 < self.risk_per_trade_pct <= 1:
            raise ValueError(
                "risk_per_trade_pct is invalid"
            )

        if self.max_trade_risk_dollars <= 0:
            raise ValueError(
                "max_trade_risk_dollars must be positive"
            )

        if not 0 < self.maximum_portfolio_heat <= 1:
            raise ValueError(
                "maximum_portfolio_heat is invalid"
            )


def _max_drawdown(
    values: Sequence[float],
) -> float:
    peak = values[0]
    worst = 0.0

    for value in values:
        peak = max(peak, value)

        if peak > 0:
            worst = min(
                worst,
                value / peak - 1.0,
            )

    return worst


def _profit_factor(
    pnl_values: Sequence[float],
) -> Optional[float]:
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

    if gross_loss > 0:
        return gross_profit / gross_loss

    return None


def run_contract_quantized_allocation(
    trades: Sequence[Mapping[str, Any]],
    *,
    policy: ContractAllocationPolicy,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, Any],
]:
    policy.validate()

    if not trades:
        return [], [], {
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "policy": policy.__dict__,
            "candidate_trade_count": 0,
            "admitted_trade_count": 0,
            "rejected_trade_count": 0,
            "ending_equity": policy.starting_equity,
        }

    entries: defaultdict[
        date,
        list[dict[str, Any]],
    ] = defaultdict(list)

    for trade in trades:
        entries[trade["entry_date"]].append(
            dict(trade)
        )

    for day_rows in entries.values():
        day_rows.sort(
            key=priority_tuple,
            reverse=True,
        )

    minimum_date = min(entries)
    maximum_date = max(
        trade["exit_date"]
        for trade in trades
    )
    active: list[dict[str, Any]] = []
    equity = float(policy.starting_equity)
    current_date = minimum_date
    allocation_rows: list[dict[str, Any]] = []
    daily_rows: list[dict[str, Any]] = []
    rejection_counts: Counter[str] = Counter()
    admitted_strategy_counts: Counter[str] = Counter()
    admitted_horizon_counts: Counter[int] = Counter()
    admitted_year_counts: Counter[str] = Counter()
    admitted_contract_counts: list[int] = []
    pnl_values: list[float] = []
    return_values: list[float] = []
    equity_values: list[float] = [equity]
    maximum_positions = 0
    maximum_open_risk = 0.0
    maximum_heat = 0.0
    maximum_symbol_concentration = 0

    while current_date <= maximum_date:
        open_risk = sum(
            float(
                position[
                    "capital_at_risk_dollars"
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
            per_contract_requirement = float(
                trade[
                    "capital_requirement_per_contract"
                ]
            )
            target_risk = min(
                equity
                * policy.risk_per_trade_pct,
                policy.max_trade_risk_dollars,
            )

            if policy.quantity_mode == "one_contract":
                contract_count = (
                    1
                    if per_contract_requirement
                    <= target_risk + 1e-9
                    else 0
                )
            else:
                contract_count = min(
                    int(
                        target_risk
                        // per_contract_requirement
                    ),
                    policy.maximum_contracts_per_trade,
                )

            reasons: list[str] = []

            if contract_count < 1:
                reasons.append(
                    "one_contract_exceeds_trade_risk_budget"
                )

            capital_at_risk = (
                contract_count
                * per_contract_requirement
            )
            prospective_open_risk = (
                open_risk + capital_at_risk
            )
            symbol = clean(trade["symbol"])

            if (
                len(active) + 1
                > policy.maximum_open_positions
            ):
                reasons.append(
                    "maximum_open_positions"
                )

            if (
                active_symbols[symbol] + 1
                > policy.maximum_open_positions_per_symbol
            ):
                reasons.append(
                    "maximum_open_positions_per_symbol"
                )

            if (
                capital_at_risk > 0
                and prospective_open_risk
                > equity
                * policy.maximum_portfolio_heat
                + 1e-9
            ):
                reasons.append(
                    "maximum_portfolio_heat"
                )

            admitted = not reasons
            realized_pnl = None

            if admitted:
                normalization_risk = (
                    contract_count
                    * float(
                        trade[
                            "normalization_max_loss_per_contract"
                        ]
                    )
                )
                realized_pnl = (
                    normalization_risk
                    * float(
                        trade["realized_return"]
                    )
                )
                position = dict(trade)
                position.update(
                    {
                        "contract_count": contract_count,
                        "capital_at_risk_dollars": (
                            capital_at_risk
                        ),
                        "normalization_risk_dollars": (
                            normalization_risk
                        ),
                        "realized_pnl_dollars": (
                            realized_pnl
                        ),
                    }
                )
                active.append(position)
                open_risk = prospective_open_risk
                active_symbols[symbol] += 1
                admitted_today += 1
                admitted_strategy_counts[
                    clean(trade["strategy"])
                ] += 1
                admitted_horizon_counts[
                    int(
                        trade[
                            "holding_period_days"
                        ]
                    )
                ] += 1
                admitted_year_counts[
                    current_date.isoformat()[:4]
                ] += 1
                admitted_contract_counts.append(
                    contract_count
                )
            else:
                rejected_today += 1

                for reason in reasons:
                    rejection_counts[reason] += 1

            allocation_rows.append(
                {
                    "policy_id": policy.policy_id,
                    "starting_equity": (
                        policy.starting_equity
                    ),
                    "quantity_mode": (
                        policy.quantity_mode
                    ),
                    "trade_id": trade["trade_id"],
                    "symbol": symbol,
                    "strategy": trade["strategy"],
                    "entry_date": current_date.isoformat(),
                    "exit_date": (
                        trade["exit_date"].isoformat()
                    ),
                    "holding_period_days": (
                        trade[
                            "holding_period_days"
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
                    "target_risk_dollars": target_risk,
                    "capital_requirement_per_contract": (
                        per_contract_requirement
                    ),
                    "normalization_max_loss_per_contract": (
                        trade[
                            "normalization_max_loss_per_contract"
                        ]
                    ),
                    "contract_count": (
                        contract_count
                        if admitted
                        else 0
                    ),
                    "capital_at_risk_dollars": (
                        capital_at_risk
                        if admitted
                        else None
                    ),
                    "realized_return": (
                        trade["realized_return"]
                    ),
                    "realized_pnl_dollars": (
                        realized_pnl
                    ),
                }
            )

        pre_exit_open_risk = sum(
            float(
                position[
                    "capital_at_risk_dollars"
                ]
            )
            for position in active
        )
        pre_exit_positions = len(active)
        pre_exit_heat = (
            pre_exit_open_risk / equity
            if equity > 0
            else None
        )
        maximum_positions = max(
            maximum_positions,
            pre_exit_positions,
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
                    "realized_pnl_dollars"
                ]
            )
            for position in exiting
        )
        equity += realized_pnl_today

        for position in exiting:
            pnl_values.append(
                float(
                    position[
                        "realized_pnl_dollars"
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
        daily_rows.append(
            {
                "policy_id": policy.policy_id,
                "date": current_date.isoformat(),
                "equity_before_entries_and_exits": (
                    equity - realized_pnl_today
                ),
                "entry_candidate_count": len(
                    entries.get(
                        current_date,
                        [],
                    )
                ),
                "admitted_entry_count": admitted_today,
                "rejected_entry_count": rejected_today,
                "active_position_count_pre_exit": (
                    pre_exit_positions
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
            }
        )
        equity_values.append(equity)
        current_date += timedelta(days=1)

    blockers: list[str] = []

    if active:
        blockers.append(
            "positions_remain_open"
        )

    if maximum_positions > (
        policy.maximum_open_positions
    ):
        blockers.append(
            "position_cap_violation"
        )

    if maximum_symbol_concentration > (
        policy.maximum_open_positions_per_symbol
    ):
        blockers.append(
            "symbol_cap_violation"
        )

    if maximum_heat > (
        policy.maximum_portfolio_heat
        + 1e-9
    ):
        blockers.append(
            "heat_cap_violation"
        )

    admitted_count = len(pnl_values)
    rejected_count = (
        len(trades) - admitted_count
    )
    ending_equity = equity
    profit_factor = _profit_factor(
        pnl_values
    )

    summary = {
        "artifact_type": (
            "signalforge_feature_native_contract_quantized_allocation"
        ),
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "policy": policy.__dict__,
        "candidate_trade_count": len(trades),
        "admitted_trade_count": admitted_count,
        "rejected_trade_count": rejected_count,
        "admission_rate": (
            admitted_count / len(trades)
        ),
        "rejection_reason_counts": dict(
            sorted(rejection_counts.items())
        ),
        "admitted_strategy_counts": dict(
            sorted(
                admitted_strategy_counts.items()
            )
        ),
        "admitted_holding_period_counts": {
            str(key): value
            for key, value in sorted(
                admitted_horizon_counts.items()
            )
        },
        "admitted_year_counts": dict(
            sorted(
                admitted_year_counts.items()
            )
        ),
        "capital": {
            "starting_equity": (
                policy.starting_equity
            ),
            "ending_equity": ending_equity,
            "total_pnl_dollars": (
                ending_equity
                - policy.starting_equity
            ),
            "total_return": (
                ending_equity
                / policy.starting_equity
                - 1.0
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
            "profit_factor": profit_factor,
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
        },
        "risk": {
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
            "maximum_drawdown_pct": (
                _max_drawdown(
                    equity_values
                )
            ),
        },
        "contracts": {
            "total_contracts": sum(
                admitted_contract_counts
            ),
            "average_contracts_per_trade": (
                statistics.mean(
                    admitted_contract_counts
                )
                if admitted_contract_counts
                else None
            ),
            "median_contracts_per_trade": (
                statistics.median(
                    admitted_contract_counts
                )
                if admitted_contract_counts
                else None
            ),
            "maximum_contracts_per_trade": (
                max(
                    admitted_contract_counts
                )
                if admitted_contract_counts
                else None
            ),
        },
    }

    return allocation_rows, daily_rows, summary
