import json
from pathlib import Path


AUTHORITY_PATH = Path(
    "artifacts/current_run/15_select_historical_replay_account_capital_authority_v1445mftfiddaeccbambbt/"
    "historical_replay_account_capital_authority_v100.json"
)


def authority() -> dict:
    return json.loads(AUTHORITY_PATH.read_text(encoding="utf-8"))


def test_selected_nominal_capital_is_explicit_and_not_inferred() -> None:
    value = authority()
    account = value["initial_replay_account_state"]

    assert value["pre_existing_starting_capital_authority_found"] is False
    assert value["numeric_initial_equity_selected"] is True
    assert value["amount_inferred_or_tuned"] is False
    assert value["inference_sources_used"] == []
    assert account["initial_replay_equity_dollars"] == 100000.0
    assert account["initial_replay_cash_dollars"] == 100000.0
    assert account["initial_replay_buying_power_dollars"] == 100000.0
    assert account["cash_equals_equity"] is True
    assert account["synthetic_leverage"] is False
    assert account["simulated_buying_power_equals_initial_cash"] is True
    assert account["current_alpaca_equity_used"] is False
    assert account["current_alpaca_buying_power_used"] is False
    assert account["historical_broker_buying_power_claimed"] is False


def test_resolves_only_prespecified_risk_formulas() -> None:
    risk = authority()["risk_budget_resolution"]

    assert risk["total_exact_max_loss_budget_formula"] == "MIN(0.10 * replay account equity, simulated replay capital ceiling)"
    assert risk["per_symbol_exact_max_loss_budget_formula"] == "MIN(total SignalForge risk budget, 0.02 * replay account equity)"
    assert risk["initial_total_exact_max_loss_budget_dollars"] == 10000.0
    assert risk["initial_per_symbol_exact_max_loss_budget_dollars"] == 2000.0
    assert risk["risk_measure"] == "MATHEMATICAL_EXACT_MAX_LOSS_DOLLARS"
    assert risk["base_quantity_cap"] == 1
    assert risk["zero_risk_quantity_cap"] == 1
    assert risk["fill_probability_capital_relief"] is False
    assert risk["historical_expectancy_filtering"] is False
    assert risk["sfe_filtering"] is False


def test_distinguishes_position_seed_from_capital_authority() -> None:
    distinction = authority()["replay_seed_distinction"]

    assert "Initial incumbent-position state only" in distinction["REPLAY_SEED_INITIALIZATION"]
    assert "zero incumbents do not imply capital" in distinction["REPLAY_SEED_INITIALIZATION"]
    assert "Initial simulated equity, cash, buying power" in distinction["HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION"]
    assert distinction["seed_implies_capital"] is False


def test_freezes_carry_forward_and_execution_boundaries() -> None:
    value = authority()
    carry = value["carry_forward_accounting"]
    boundary = value["execution_boundary"]

    assert carry["no_daily_reset_to_initial_capital"] is True
    assert "prior accepted replay account state" in carry["subsequent_equity_cash"]
    assert "prior accepted allocations and transitions" in carry["positions"]
    assert "simulated cash/equity" in carry["realized_pnl"]
    assert "update equity" in carry["unrealized_mark_to_market"]
    assert "Debits reduce cash" in carry["cash_debit_credit"]
    assert "not repeated zero-incumbent resets" in carry["later_incumbents"]
    assert boundary["portfolio_reoptimization_executed"] is False
    assert boundary["order_handoff_executed"] is False
    assert boundary["historical_portfolio_result_observed_before_selection"] is False
