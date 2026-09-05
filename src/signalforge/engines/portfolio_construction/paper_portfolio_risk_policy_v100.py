from __future__ import annotations

import math
from typing import Any, Mapping

POLICY_ID = "signalforge_paper_portfolio_risk_policy_v100"
POLICY_VERSION = "1.0.0"

TOTAL_EQUITY_MAX_LOSS_FRACTION = 0.10
PER_SYMBOL_EQUITY_MAX_LOSS_FRACTION = 0.02
ZERO_RISK_QUANTITY_CAP = 1
MAX_POSITIONS = None
MAX_QUANTITY_PER_SELECTED_STRUCTURE = None


def _finite(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_missing_or_nonfinite")
    x = float(value)
    if not math.isfinite(x):
        raise ValueError(f"{field}_missing_or_nonfinite")
    return x


def bind_policy(account_capacity: Mapping[str, Any]) -> dict[str, Any]:
    equity = _finite(account_capacity.get("equity"), "equity")
    options_buying_power = _finite(
        account_capacity.get("options_buying_power"),
        "options_buying_power",
    )
    if equity <= 0:
        raise ValueError("equity_must_be_positive")
    if options_buying_power < 0:
        raise ValueError("options_buying_power_negative")

    risk_budget = min(
        equity * TOTAL_EQUITY_MAX_LOSS_FRACTION,
        options_buying_power,
    )
    max_symbol_risk = min(
        risk_budget,
        equity * PER_SYMBOL_EQUITY_MAX_LOSS_FRACTION,
    )

    return {
        "policy_id": POLICY_ID,
        "policy_version": POLICY_VERSION,
        "environment": "PAPER",
        "risk_measure": "MATHEMATICAL_EXACT_MAX_LOSS_DOLLARS",
        "risk_budget_dollars": risk_budget,
        "risk_budget_formula": "MIN(0.10 * ACCOUNT_EQUITY, ALPACA_OPTIONS_BUYING_POWER)",
        "equity_max_loss_fraction": TOTAL_EQUITY_MAX_LOSS_FRACTION,
        "max_symbol_risk_dollars": max_symbol_risk,
        "max_symbol_risk_formula": "MIN(PORTFOLIO_RISK_BUDGET, 0.02 * ACCOUNT_EQUITY)",
        "per_symbol_equity_max_loss_fraction": PER_SYMBOL_EQUITY_MAX_LOSS_FRACTION,
        "max_positions": MAX_POSITIONS,
        "max_quantity_per_selected_structure": MAX_QUANTITY_PER_SELECTED_STRUCTURE,
        "zero_risk_quantity_cap": ZERO_RISK_QUANTITY_CAP,
        "broker_hard_capacity_field": "options_buying_power",
        "broker_hard_capacity_exceeded_authorized": False,
        "historical_expectancy_filter_authorized": False,
        "negative_expected_value_hard_filter_authorized": False,
        "fill_probability_capital_relief_authorized": False,
        "scenario_p05_capital_authority": False,
        "scenario_minimum_pnl_capital_authority": False,
        "current_candidate_metrics_used_to_tune_policy": False,
    }
