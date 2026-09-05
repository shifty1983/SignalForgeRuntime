import json
from pathlib import Path


BASIS_PATH = Path(
    "artifacts/current_run/14_existing_position_action_generation_model_basis_v1445mftfiddaeccbambrt/"
    "existing_position_action_generation_model_basis_v100.json"
)


def load_basis() -> dict:
    return json.loads(BASIS_PATH.read_text(encoding="utf-8"))


def test_freezes_incumbent_neutral_model_basis() -> None:
    basis = load_basis()

    assert basis["gate"] == "BUILD_EXISTING_POSITION_ACTION_GENERATION_MODEL_BASIS"
    assert basis["status"] == "MODEL_BASIS_ONLY_ENGINE_NOT_IMPLEMENTED"
    assert basis["pre_existing_production_incumbent_action_engine_found"] is False
    assert basis["production_position_source_validator_is_action_engine"] is False
    assert basis["supported_action_set"] == [
        "HOLD",
        "CLOSE",
        "REDUCE",
        "ROLL",
        "DEFEND",
        "RESTRUCTURE",
        "REPLACE",
    ]

    invariants = basis["architecture_invariants"]
    assert invariants["hold_has_default_priority"] is False
    assert invariants["incumbent_ownership_priority"] is False
    assert invariants["historical_entry_cost_selection_authority"] is False
    assert invariants["forward_opportunity_cost_baseline"] == "CURRENT_EXECUTABLE_LIQUIDATION_VALUE"
    assert invariants["historical_expectancy_role"] == "SUPPORTING_EVIDENCE_ONLY"
    assert invariants["sfe_filtering"] is False
    assert invariants["positive_negative_expectancy_eligibility_filter"] is False
    assert invariants["portfolio_optimization_executed"] is False
    assert invariants["order_generation_executed"] is False


def test_defines_transition_and_downstream_contracts() -> None:
    basis = load_basis()
    semantics = basis["action_semantics"]

    assert semantics["CLOSE"]["close_components"] == "all incumbent legs at full structure quantity"
    assert "residual structure quantity must remain positive" in semantics["REDUCE"]["leg_semantics"]
    assert semantics["ROLL"]["open_components"] == "new valid candidate legs at later expiry"
    assert "close-old plus open-new" in semantics["RESTRUCTURE"]["leg_semantics"]
    assert "close-old plus open-new" in semantics["REPLACE"]["leg_semantics"]
    assert semantics["HOLD"]["order_emission"] is False
    assert basis["candidate_valuation_contract"]["incumbent_opportunity_cost"] == "current executable liquidation value of the incumbent"
    assert "marketable_quote_cost" in basis["downstream_execution_adjusted_fields"]["required"]
    assert "structural_execution_prior" in basis["downstream_execution_adjusted_fields"]["required"]
    assert "provenance" in basis["downstream_execution_adjusted_fields"]["required"]


def test_zero_incumbent_contract_cannot_fabricate_actions() -> None:
    basis = load_basis()
    zero_behavior = basis["zero_incumbent_behavior"]

    assert zero_behavior["incumbent_count"] == 0
    assert zero_behavior["incumbent_action_count"] == 0
    assert zero_behavior["fabricated_incumbent_action_count"] == 0
    assert zero_behavior["hold_action_count"] == 0
    assert zero_behavior["current_alpaca_state_used"] is False
    assert zero_behavior["historical_capital_invented"] is False
    assert "preserve every eligible execution-adjusted new-entry candidate" in zero_behavior["new_entry_population_behavior"]
    assert basis["deterministic_key_schema"]["zero_incumbent_rule"] == "No source position means no incumbent action key."
