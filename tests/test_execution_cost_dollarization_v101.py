from signalforge.engines.execution.execution_cost_dollarization_v101 import (
    dollarize_execution_costs,
)
from signalforge.engines.execution.marketable_quoted_execution_cost_v100 import (
    structure_marketable_quote_cost,
)
from signalforge.engines.execution.probabilistic_execution_structural_prior_v100 import (
    ReferenceSurface,
    structure_execution_prior,
)
from signalforge.runtime.historical_replay.single_date_execution_fill_adapter_v100 import (
    compute_execution_fill_rows,
)
from signalforge.runtime.historical_replay.stage16_acceptance_core_v100 import (
    accept_expected_attempt_rows,
)
from signalforge.runtime.historical_replay.stage18_final_assembly_core_v100 import (
    assemble_final_historical_decision_rows,
)


def _authority(contract_id: str, multiplier: float = 100.0, **overrides: object) -> dict:
    return {
        "contract_identifier": contract_id,
        "multiplier": multiplier,
        "deliverable_semantics": "100 underlying units per standard contract",
        "standard_adjusted_classification": "STANDARD_PRODUCT_CLASS",
        "authority_source": "fixture authority for isolated dimensional test",
        "source_sha256": "a" * 64,
        **overrides,
    }


def _prior(legs: list[dict]) -> dict:
    return structure_execution_prior(
        [
            {
                "bid": leg["bid"],
                "ask": leg["ask"],
                "mid": leg["mid"],
                "volume": 20,
                "open_interest": 30,
                "structure_leg_quantity": leg["quantity"],
            }
            for leg in legs
        ],
        reference=ReferenceSurface(0.1, 0.1, 2.0, 1.0, 2.0, 1.0),
        allocated_structure_quantity=1.0,
    )


def _quoted(legs: list[dict]) -> dict:
    return structure_marketable_quote_cost(
        [
            {
                "action": "BUY" if leg["side"] == "long" else "SELL",
                "quantity": leg["quantity"],
                "bid": leg["bid"],
                "ask": leg["ask"],
                "mid": leg["mid"],
            }
            for leg in legs
        ]
    )


def test_single_leg_debit_cost_is_converted_with_exact_multiplier() -> None:
    legs = [{"contract_id": "XYZ|2026-07-17|call|100", "side": "long", "quantity": 2, "bid": 1.0, "ask": 1.2, "mid": 1.1}]
    result = dollarize_execution_costs(
        candidate_legs=legs,
        marketable_quote_cost=_quoted(legs),
        structural_execution_prior=_prior(legs),
        multiplier_authority_by_contract={legs[0]["contract_id"]: _authority(legs[0]["contract_id"], 50.0)},
    )
    assert result["marketable_quote_cost_premium_points_times_contracts"] == pytest.approx(0.2)
    assert result["marketable_quote_cost_dollars"] == pytest.approx(10.0)
    assert result["structural_costs"]["expected_entry_slippage_dollars"] == result["structural_costs"]["expected_entry_slippage_premium_points_times_contracts"] * 50
    assert result["status"] == "VERIFIED_DOLLARS"


def test_multileg_debit_and_credit_use_each_legs_quantity_and_multiplier() -> None:
    for sides in (("long", "short"), ("short", "long")):
        legs = [
            {"contract_id": "A|2026-07-17|call|100", "side": sides[0], "quantity": 2, "bid": 1.0, "ask": 1.4, "mid": 1.2},
            {"contract_id": "A|2026-07-17|call|105", "side": sides[1], "quantity": 1, "bid": 0.4, "ask": 0.8, "mid": 0.6},
        ]
        auth = {
            legs[0]["contract_id"]: _authority(legs[0]["contract_id"], 100.0),
            legs[1]["contract_id"]: _authority(legs[1]["contract_id"], 50.0),
        }
        result = dollarize_execution_costs(
            candidate_legs=legs,
            marketable_quote_cost=_quoted(legs),
            structural_execution_prior=_prior(legs),
            multiplier_authority_by_contract=auth,
        )
        expected = sum(
            detail["total_cost"] * auth[leg["contract_id"]]["multiplier"]
            for leg, detail in zip(legs, _quoted(legs)["leg_detail"])
        )
        assert result["marketable_quote_cost_dollars"] == pytest.approx(expected)
        assert result["status"] == "VERIFIED_DOLLARS"


def test_mixed_quantities_and_unresolved_or_incomplete_authority_fail_closed() -> None:
    legs = [
        {"contract_id": "A|2026-07-17|put|90", "side": "long", "quantity": 3, "bid": 0.5, "ask": 0.9, "mid": 0.7},
        {"contract_id": "A|2026-07-17|put|85", "side": "short", "quantity": 1, "bid": 0.2, "ask": 0.4, "mid": 0.3},
    ]
    result = dollarize_execution_costs(
        candidate_legs=legs,
        marketable_quote_cost=_quoted(legs),
        structural_execution_prior=_prior(legs),
        multiplier_authority_by_contract={legs[0]["contract_id"]: _authority(legs[0]["contract_id"])},
    )
    assert result["status"] == "UNVALUED_MULTIPLIER_AUTHORITY"
    assert result["marketable_quote_cost_dollars"] is None
    assert result["structural_costs"]["expected_entry_slippage_dollars"] is None
    assert legs[1]["contract_id"] in result["unresolved_contract_identifiers"]

    unresolved_adjustment = _authority(
        legs[1]["contract_id"],
        standard_adjusted_classification="UNRESOLVED_ADJUSTED_DELIVERABLE",
    )
    result = dollarize_execution_costs(
        candidate_legs=legs,
        marketable_quote_cost=_quoted(legs),
        structural_execution_prior=_prior(legs),
        multiplier_authority_by_contract={
            legs[0]["contract_id"]: _authority(legs[0]["contract_id"]),
            legs[1]["contract_id"]: unresolved_adjustment,
        },
    )
    assert result["marketable_quote_cost_dollars"] is None
    assert result["per_leg"][1]["contract_authority"]["reason"] == "ADJUSTED_DELIVERABLE_AUTHORITY_UNRESOLVED"

    incomplete = _authority(legs[1]["contract_id"], source_sha256="not-a-digest")
    result = dollarize_execution_costs(
        candidate_legs=legs,
        marketable_quote_cost=_quoted(legs),
        structural_execution_prior=_prior(legs),
        multiplier_authority_by_contract={
            legs[0]["contract_id"]: _authority(legs[0]["contract_id"]),
            legs[1]["contract_id"]: incomplete,
        },
    )
    assert result["marketable_quote_cost_dollars"] is None
    assert result["per_leg"][1]["contract_authority"]["reason"] == "CONTRACT_SPECIFICATION_AUTHORITY_INCOMPLETE"


def test_stage15_conditional_and_stage16_attempt_arithmetic_are_dollar_consistent() -> None:
    contract = "XYZ|2026-07-17|call|100"
    bound = [{
        "candidate_key": "candidate-1", "decision_date": "2026-07-10", "horizon_days": 5,
        "operator_id": "long_call", "symbol": "XYZ", "pareto_disposition": "RETAINED",
        "objectives": {"expected_pnl": 100.0, "p05_pnl": -20.0, "probability_profit": 0.7},
    }]
    construction = {"candidate-1": {"candidate_key": "candidate-1", "legs": [
        {"contract_id": contract, "side": "long", "quantity": 2},
    ]}}
    chain = {contract: {"bid": 1.0, "ask": 1.2, "mid_price": 1.1, "volume": 20, "open_interest": 30, "quote_timestamp": "2026-07-10T15:00:00Z"}}
    rows, _ = compute_execution_fill_rows(
        decision_date="2026-07-10", bound_rows=bound,
        construction_lookup=construction, option_chain_lookup=chain,
        multiplier_authority_by_contract={contract: _authority(contract, 50.0)},
    )
    fill = rows[0]["execution_fill"]
    costs = fill["execution_cost_dollarization"]["structural_costs"]
    assert fill["marketable_quote_cost"]["marketable_quote_cost"] == pytest.approx(0.2)
    assert fill["execution_cost_dollarization"]["marketable_quote_cost_dollars"] == pytest.approx(10.0)
    assert fill["conditional_filled_expected_pnl_after_modeled_execution_dollars"] == 100.0 - costs["expected_entry_slippage_dollars"]
    expected_attempt = (
        fill["structural_execution_prior"]["structure_full_fill_probability_independence_prior"]
        * fill["conditional_filled_expected_pnl_after_modeled_execution_dollars"]
        - costs["expected_legging_cost_proxy_dollars"]
    )
    assert fill["expected_attempt_pnl_after_modeled_execution_dollars"] == expected_attempt
    accepted, stats = accept_expected_attempt_rows(rows, "2026-07-10")
    assert accepted[0]["status"] == "ACCEPTED"
    assert accepted[0]["expected_attempt_pnl_dollars"] == expected_attempt
    assert stats["formula_mismatches"] == 0
    assert stats["unvalued_cost_authority"] == 0
    final = assemble_final_historical_decision_rows(
        binding_rows=[{
            **bound[0],
            "construction_source": {"candidate_key": "candidate-1", "decision_date": "2026-07-10", "legs": construction["candidate-1"]["legs"]},
        }],
        execution_lookup={("candidate-1", 5): rows[0]},
        expected_lookup={("candidate-1", 5): accepted[0]},
        risk_lookup={("candidate-1", 5): {"exact_max_loss_dollars": 500.0}},
        decision_date="2026-07-10",
        construction_path="fixture-construction.jsonl", construction_sha256="a" * 64,
        execution_path="fixture-stage15.jsonl", execution_sha256="b" * 64,
        expected_path="fixture-stage16.jsonl", expected_sha256="c" * 64,
        risk_path="fixture-stage17.jsonl", risk_sha256="d" * 64,
    )[0]
    assert final["execution_fill"]["marketable_quote_cost_unit"] == "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS"
    assert final["execution_fill"]["adjusted_expected_pnl_unit"] == "USD"
    assert final["expected_attempt_cost_unit"] == "USD"
    assert final["expected_attempt_pnl_dollars"] == expected_attempt

    unresolved, _ = compute_execution_fill_rows(
        decision_date="2026-07-10", bound_rows=bound,
        construction_lookup=construction, option_chain_lookup=chain,
    )
    accepted, stats = accept_expected_attempt_rows(unresolved, "2026-07-10")
    assert unresolved[0]["execution_fill"]["execution_cost_dollarization"]["marketable_quote_cost_dollars"] is None
    assert accepted[0]["status"] == "UNVALUED_EXECUTION_COST_AUTHORITY"
    assert stats["unvalued_cost_authority"] == 1
import pytest
