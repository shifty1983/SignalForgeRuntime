import json
from pathlib import Path


BASIS_PATH = Path(
    "artifacts/current_run/15_portfolio_reoptimization_model_basis_v2_v1445mftfiddaeccbambsv/"
    "historical_replay_portfolio_account_state_basis_v2.json"
)


def basis() -> dict:
    return json.loads(BASIS_PATH.read_text(encoding="utf-8"))


def test_binds_existing_production_authorities_without_rebuilding_optimizer() -> None:
    value = basis()
    authorities = value["accepted_production_authorities"]

    assert value["existing_production_optimizer_reused"] is True
    assert value["historical_replay_capital_policy_already_existed"] is False
    assert value["capital_amount_invented"] is False
    assert authorities["portfolio_reoptimization"]["sha256"] == "72246614d9bbf24f247c7bb94a21db1568999e21e3f96b20aa8662518af1e809"
    assert authorities["exact_defined_risk_capital"]["sha256"] == "53e2d86c4ad867ce3ab3f609bb2fa4c91db6072b0808cfe7f35e5ee680b829ad"
    assert authorities["portfolio_risk_policy"]["sha256"] == "5a4b116b0772fab980730bf161eed9595ef27e79f274bafc94cc16d380188aac"
    assert authorities["base_quantity_execution_consistency_cap"]["sha256"] == "0e6c7c038d81b01938237c67da0736ecc1fcc0a46aa270a16aa3541db07678a"


def test_carries_forward_accepted_policy_semantics() -> None:
    policy = basis()["carried_forward_policy_semantics"]

    assert policy["one_selected_structure_per_symbol"] is True
    assert policy["risk_measure"] == "MATHEMATICAL_EXACT_MAX_LOSS_DOLLARS"
    assert policy["fill_probability_reduces_capital"] is False
    assert policy["historical_expectancy_filtering"] is False
    assert policy["sfe_filtering"] is False
    assert policy["max_quantity_per_selected_structure"] == 1
    assert policy["quantity_aware_execution_calibrated"] is False
    assert policy["zero_risk_quantity_cap"] == 1
    assert policy["incumbent_and_new_entry_compete_in_same_optimizer"] is True


def test_distinguishes_seed_from_historical_capital_initialization() -> None:
    value = basis()
    distinction = value["replay_seed_distinction"]
    account_state = value["historical_replay_account_state_contract"]

    assert distinction["zero_incumbents_imply_capital"] is False
    assert "does not imply any capital amount" in distinction["REPLAY_SEED_INITIALIZATION"]
    assert "Separate required authority" in distinction["HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION"]
    assert "NOT_BOUND_IN_THIS_GATE" in account_state["initial_replay_equity_cash_authority"]
    assert "NOT_BOUND_IN_THIS_GATE" in account_state["replay_buying_power_capital_ceiling"]
    assert value["next_gate"] == "DEFINE_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_CONTRACT"


def test_carry_forward_and_execution_boundaries_are_explicit() -> None:
    value = basis()
    state = value["historical_replay_account_state_contract"]
    boundary = value["execution_boundary"]

    assert "prior accepted replay account state" in state["carry_forward_account_state"]
    assert "prior replay allocations and transition outcomes" in state["carry_forward_incumbent_positions"]
    assert "Realized PnL" in state["realized_unrealized_pnl"]
    assert "independently reset account/positions" in state["subsequent_date_inheritance"]
    assert boundary["portfolio_reoptimization_executed"] is False
    assert boundary["order_handoff_executed"] is False
    assert boundary["current_alpaca_equity_used"] is False
    assert boundary["current_alpaca_buying_power_used"] is False
    assert boundary["current_alpaca_positions_used"] is False
