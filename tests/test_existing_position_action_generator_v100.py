import pytest

from signalforge.engines.execution.probabilistic_execution_structural_prior_v100 import ReferenceSurface
from signalforge.engines.portfolio_construction.existing_position_action_generator_v100 import (
    ExistingPositionActionGenerationError,
    generate_existing_position_actions,
)


def _snapshot(quantity: float = 2.0, entry_price: float = 1.0) -> dict:
    return {
        "artifact_type": "signalforge_current_incumbent_positions_snapshot_v100",
        "schema_version": "1.0.0",
        "snapshot_id": "replay-snapshot-1",
        "as_of_timestamp": "2026-07-10T15:00:00Z",
        "decision_date": "2026-07-10",
        "environment": "SIMULATED",
        "source_system": "REPLAY_SEED_INITIALIZATION",
        "positions": [{
            "position_id": "position-1",
            "symbol": "XYZ",
            "structure_quantity": quantity,
            "legs": [{
                "contract_identifier": "XYZ|2026-07-17|call|100.00",
                "side": "LONG",
                "structure_leg_quantity": 1,
                "average_entry_price": entry_price,
            }],
        }],
    }


def _quotes() -> dict:
    return {
        "XYZ|2026-07-17|call|100.00": {
            "decision_bid": 2.0,
            "decision_ask": 2.4,
            "decision_mid": 2.2,
        },
        "XYZ|2026-08-21|call|105.00": {
            "decision_bid": 1.0,
            "decision_ask": 1.4,
            "decision_mid": 1.2,
        },
    }


def _reference() -> ReferenceSurface:
    return ReferenceSurface(
        relative_spread_median=0.1,
        relative_spread_scale=0.1,
        log_volume_median=0.0,
        log_volume_scale=1.0,
        log_open_interest_median=0.0,
        log_open_interest_scale=1.0,
    )


def _multipliers() -> dict:
    return {
        "XYZ|2026-07-17|call|100.00": {
            "contract_identifier": "XYZ|2026-07-17|call|100.00", "multiplier": 100.0,
            "deliverable_semantics": "100 underlying units per standard contract",
            "standard_adjusted_classification": "STANDARD_PRODUCT_CLASS",
            "authority_source": "isolated test authority", "source_sha256": "b" * 64,
        },
        "XYZ|2026-08-21|call|105.00": {
            "contract_identifier": "XYZ|2026-08-21|call|105.00", "multiplier": 50.0,
            "deliverable_semantics": "50 underlying units per standard contract",
            "standard_adjusted_classification": "STANDARD_PRODUCT_CLASS",
            "authority_source": "isolated test authority", "source_sha256": "c" * 64,
        },
    }


def _value(descriptor: dict, decision_date: str, horizon: int) -> dict:
    return {"expected_pnl": 10.0, "p05_pnl": -5.0, "probability_profit": 0.6}


def test_zero_incumbents_produce_no_actions() -> None:
    snapshot = _snapshot()
    snapshot["positions"] = []
    result = generate_existing_position_actions(
        incumbent_snapshot=snapshot,
        decision_date="2026-07-10",
        market_quotes=_quotes(),
        forecast_horizon=5,
        forecast_conditioned_value=_value,
        reference_surface=_reference(),
    )
    assert result["incumbent_count"] == 0
    assert result["incumbent_action_count"] == 0
    assert result["fabricated_incumbent_action_count"] == 0
    assert result["actions"] == []
    assert result["current_alpaca_state_used"] is False


def test_action_keys_and_hold_are_deterministic() -> None:
    kwargs = {
        "incumbent_snapshot": _snapshot(),
        "decision_date": "2026-07-10",
        "market_quotes": _quotes(),
        "forecast_horizon": 5,
        "forecast_conditioned_value": _value,
        "reference_surface": _reference(),
        "multiplier_authority_by_contract": _multipliers(),
    }
    first = generate_existing_position_actions(**kwargs)
    second = generate_existing_position_actions(**kwargs)
    assert [row["action_key"] for row in first["actions"]] == [row["action_key"] for row in second["actions"]]
    hold = next(row for row in first["actions"] if row["action_type"] == "HOLD")
    assert hold["transition_components"] == {"close": [], "open": []}
    assert hold["marketable_quote_cost"] == 0.0
    assert hold["provenance"]["current_alpaca_state_used"] is False


def test_close_reduce_and_liquidation_baseline_semantics() -> None:
    result = generate_existing_position_actions(
        incumbent_snapshot=_snapshot(quantity=2.0),
        decision_date="2026-07-10",
        market_quotes=_quotes(),
        forecast_horizon=5,
        forecast_conditioned_value=_value,
        reference_surface=_reference(),
        multiplier_authority_by_contract=_multipliers(),
    )
    close = next(row for row in result["actions"] if row["action_type"] == "CLOSE")
    reduce = next(row for row in result["actions"] if row["action_type"] == "REDUCE")
    assert close["current_executable_liquidation_value"] == 400.0
    assert close["transition_components"]["close"][0]["action"] == "SELL"
    assert close["transition_components"]["close"][0]["quantity"] == 2.0
    assert reduce["residual_structure_quantity"] == 1.0
    assert reduce["transition_components"]["close"][0]["quantity"] == 1.0
    assert close["marketable_quote_cost"] > 0.0


def test_transition_actions_keep_explicit_close_and_open_components() -> None:
    target = [{
        "target_candidate_key": "replacement-1",
        "structure_quantity": 1.0,
        "legs": [{
            "contract_identifier": "XYZ|2026-08-21|call|105.00",
            "side": "LONG",
            "structure_leg_quantity": 1,
        }],
    }]
    result = generate_existing_position_actions(
        incumbent_snapshot=_snapshot(quantity=1.0),
        decision_date="2026-07-10",
        market_quotes=_quotes(),
        forecast_horizon=5,
        forecast_conditioned_value=_value,
        reference_surface=_reference(),
        transition_targets={"position-1": target},
        multiplier_authority_by_contract=_multipliers(),
    )
    for action_type in ("ROLL", "DEFEND", "RESTRUCTURE", "REPLACE"):
        action = next(row for row in result["actions"] if row["action_type"] == action_type)
        assert len(action["transition_components"]["close"]) == 1
        assert len(action["transition_components"]["open"]) == 1
        assert action["transition_components"]["close"][0]["component_type"] == "CLOSE"
        assert action["transition_components"]["open"][0]["component_type"] == "OPEN"


def test_cost_basis_does_not_change_action_generation_or_selection() -> None:
    first = generate_existing_position_actions(
        incumbent_snapshot=_snapshot(entry_price=1.0),
        decision_date="2026-07-10",
        market_quotes=_quotes(),
        forecast_horizon=5,
        forecast_conditioned_value=_value,
        reference_surface=_reference(),
        multiplier_authority_by_contract=_multipliers(),
    )
    second = generate_existing_position_actions(
        incumbent_snapshot=_snapshot(entry_price=999.0),
        decision_date="2026-07-10",
        market_quotes=_quotes(),
        forecast_horizon=5,
        forecast_conditioned_value=_value,
        reference_surface=_reference(),
        multiplier_authority_by_contract=_multipliers(),
    )
    assert [row["action_key"] for row in first["actions"]] == [row["action_key"] for row in second["actions"]]
    assert [row["adjusted_expected_pnl"] for row in first["actions"]] == [row["adjusted_expected_pnl"] for row in second["actions"]]
    assert all(row["provenance"]["historical_expectancy_used_for_selection"] is False for row in first["actions"])
    assert all(row["provenance"]["sfe_used_for_selection"] is False for row in first["actions"])


def test_generator_does_not_rank_or_optimize() -> None:
    result = generate_existing_position_actions(
        incumbent_snapshot=_snapshot(),
        decision_date="2026-07-10",
        market_quotes=_quotes(),
        forecast_horizon=5,
        forecast_conditioned_value=_value,
        reference_surface=_reference(),
        multiplier_authority_by_contract=_multipliers(),
    )
    assert result["ranking_executed"] is False
    assert result["portfolio_optimization_executed"] is False
    assert result["order_generation_executed"] is False
    assert result["actions"]
    assert [row["action_type"] for row in result["actions"]] == ["HOLD", "CLOSE", "REDUCE"]


def test_incumbent_costs_and_liquidation_remain_unvalued_without_contract_authority() -> None:
    result = generate_existing_position_actions(
        incumbent_snapshot=_snapshot(),
        decision_date="2026-07-10",
        market_quotes=_quotes(),
        forecast_horizon=5,
        forecast_conditioned_value=_value,
        reference_surface=_reference(),
    )
    close = next(row for row in result["actions"] if row["action_type"] == "CLOSE")
    assert close["current_executable_liquidation_value"] is None
    assert close["current_executable_liquidation_value_status"] == "UNVALUED_MULTIPLIER_AUTHORITY"
    assert close["marketable_quote_cost_dollars"] is None
    assert close["adjusted_expected_pnl"] is None
    assert close["expected_attempt_pnl_after_modeled_execution"] is None


def test_incumbent_generator_rejects_scalar_multiplier_shortcut() -> None:
    with pytest.raises(ExistingPositionActionGenerationError, match="scalar_multiplier_is_not_contract_authority"):
        generate_existing_position_actions(
            incumbent_snapshot=_snapshot(),
            decision_date="2026-07-10",
            market_quotes=_quotes(),
            forecast_horizon=5,
            forecast_conditioned_value=_value,
            reference_surface=_reference(),
            multiplier=100.0,
        )
