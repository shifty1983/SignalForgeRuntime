from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility_dual_path import (
    describe_dual_path_contract,
)


def test_dual_path_contract_preserves_legacy_envelope_and_targets_canonical_core():
    contract = describe_dual_path_contract()
    assert contract["legacy_envelope_preserved"] is True
    assert contract["canonical_decision_unit"] == "concrete_strategy"
    assert contract["concrete_strategy_count"] == 10
    assert contract["required_granular_feature_count"] > 0
