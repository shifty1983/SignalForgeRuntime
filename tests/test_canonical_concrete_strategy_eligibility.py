from __future__ import annotations


def test_canonical_strategy_count():
    from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility import (
        CONCRETE_STRATEGIES,
        describe_engine_contract,
    )
    contract = describe_engine_contract()
    assert len(CONCRETE_STRATEGIES) == 10
    assert contract["concrete_strategy_count"] == 10
    assert contract["decision_unit"] == "concrete_strategy"


def test_execution_ready_requires_materialized_granular_contract():
    from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility import describe_engine_contract
    contract = describe_engine_contract()
    if contract["canonical_rule_execution_ready"]:
        assert contract["granular_feature_contract_materialized"]
        assert contract["required_granular_feature_count"] > 0
        assert contract["every_strategy_has_materialized_granular_feature_dependency"]
        bridge = contract["legacy_map_bridge"]
        assert bridge["identity_input_count"] == 0
        assert bridge["summary_state_input_count"] == 0
        assert bridge["unresolved_dynamic_feature_access_count"] == 0


def test_missing_data_gate_is_not_evaluable():
    from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility import (
        build_canonical_concrete_strategy_eligibility,
    )
    result = build_canonical_concrete_strategy_eligibility({}, strict_data_gate=True)
    assert result["strategy_count"] == 10
    assert result["not_evaluable_strategy_count"] == 10
    assert all(item["data_gate_state"] == "failed" for item in result["concrete_strategy_eligibility_items"])


def test_strategy_keyed_registry_lookup_does_not_remain_dynamic():
    from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility import describe_engine_contract
    bridge = describe_engine_contract()["legacy_map_bridge"]
    if bridge.get("evaluator_name"):
        for item in bridge.get("strategy_feature_contracts", []):
            assert all("dynamic_context_get:_feature" not in x for x in item.get("unresolved_dynamic_accesses", []))
