import json
from pathlib import Path


CONTRACT_PATH = Path(
    "artifacts/current_run/15_historical_replay_account_capital_initialization_contract_v1445mftfiddaeccbambs/"
    "historical_replay_account_capital_initialization_contract_v100.json"
)


def contract() -> dict:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def test_numeric_capital_remains_unresolved_without_inventing_amount() -> None:
    value = contract()
    account = value["initial_replay_account_state"]

    assert value["pre_existing_starting_capital_authority_found"] is False
    assert value["numeric_initial_equity_selected"] is False
    assert value["amount_inferred_or_tuned"] is False
    assert value["capital_amount_invented"] is False
    assert account["initial_replay_equity_dollars"]["value"] is None
    assert account["initial_replay_cash_dollars"]["value"] is None
    assert account["initial_replay_buying_power_dollars"]["value"] is None
    assert value["unresolved_parameters"] == [
        "initial_replay_equity_dollars",
        "initial_replay_cash_dollars",
        "initial_replay_buying_power_dollars",
    ]


def test_replay_seed_does_not_imply_capital() -> None:
    account = contract()["initial_replay_account_state"]

    assert "REPLAY_SEED_INITIALIZATION" in account["initial_replay_incumbent_positions"]
    assert "zero positions do not imply any capital amount" in account["initial_replay_incumbent_positions"]
    assert contract()["capital_ceiling_semantics"]["type"] == "SIMULATED_REPLAY_POLICY"
    assert contract()["capital_ceiling_semantics"]["not_broker_truth"] is True
    assert contract()["capital_ceiling_semantics"]["current_alpaca_equity_used"] is False
    assert contract()["capital_ceiling_semantics"]["current_alpaca_buying_power_used"] is False


def test_preserves_risk_policy_and_quantity_semantics() -> None:
    risk = contract()["risk_budget_semantics"]

    assert risk["total_exact_max_loss_budget_formula"] == "MIN(0.10 * replay account equity, simulated replay capital ceiling)"
    assert risk["per_symbol_exact_max_loss_budget_formula"] == "MIN(total SignalForge risk budget, 0.02 * replay account equity)"
    assert risk["risk_measure"] == "MATHEMATICAL_EXACT_MAX_LOSS_DOLLARS"
    assert risk["base_quantity_cap"] == 1
    assert risk["zero_risk_quantity_cap"] == 1
    assert risk["fill_probability_capital_relief"] is False
    assert risk["historical_expectancy_filtering"] is False
    assert risk["sfe_filtering"] is False
    assert risk["one_selected_structure_per_symbol"] is True


def test_defines_carry_forward_accounting_without_daily_reset() -> None:
    state = contract()["account_state_update_rules"]

    assert "updates cash and equity" in state["realized_pnl"]
    assert "updates equity but not realized cash" in state["unrealized_pnl"]
    assert "carry the resulting accepted positions" in state["carry_forward_positions"]
    assert "carry the resulting simulated equity" in state["carry_forward_equity_cash"]
    assert state["daily_reset"] is False
    assert state["repeated_zero_incumbent_reset"] is False
