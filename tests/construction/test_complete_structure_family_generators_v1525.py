from datetime import datetime, timezone

from signalforge.engines.construction.contracts_v1522 import (
    ConstructionPolicy,
    OptionContract,
)
from signalforge.engines.construction.family_registry_v1525 import family_registry
from signalforge.engines.construction.complete_rule_compliant_universe_v1525 import (
    CompleteRuleCompliantUniverseBuilder,
)


class OpportunityStub:
    score = None
    directionality = 0.25
    magnitude = 0.10
    convexity_preference = None
    volatility_edge = -0.02
    timing_urgency = None
    tail_asymmetry = None
    features = {"forecast.expected_return": 0.03}
    provenance = {"engine_id": "stub"}


def chain():
    rows = []
    for expiration in ("2026-08-21", "2026-09-18"):
        for strike in (90.0, 95.0, 100.0, 105.0, 110.0):
            for option_type in ("call", "put"):
                rows.append(
                    OptionContract(
                        symbol="SPY",
                        expiration=expiration,
                        strike=strike,
                        option_type=option_type,
                        contract_id=f"{expiration}-{option_type}-{strike}",
                    )
                )
    return rows


def build_all():
    return CompleteRuleCompliantUniverseBuilder().build(
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        symbol="SPY",
        contracts=chain(),
        opportunity=OpportunityStub(),
        policy=ConstructionPolicy(
            allow_unbounded_risk=True,
            allowed_family_ids=None,
            max_legs=4,
        ),
    )


def test_all_twenty_registered_generators_are_searchable():
    registry = family_registry()
    assert len(registry) == 20
    universe = build_all()
    assert set(universe.searched_family_ids) == set(registry)
    assert universe.provenance["all_registered_generators_implemented"] is True


def test_all_twenty_families_generate_on_complete_synthetic_chain():
    universe = build_all()
    counts = {}
    for candidate in universe.candidates:
        counts[candidate.family_id] = counts.get(candidate.family_id, 0) + 1

    assert set(counts) == set(family_registry())
    assert all(v > 0 for v in counts.values())


def test_butterfly_is_three_distinct_series_with_center_quantity_two():
    universe = build_all()
    butterflies = [
        c for c in universe.candidates
        if c.family_id in {"long_call_butterfly", "long_put_butterfly"}
    ]
    assert butterflies
    for candidate in butterflies:
        assert candidate.family_characteristics.leg_count == 3
        assert len(candidate.legs) == 3
        assert [leg.quantity for leg in candidate.legs] == [1, 2, 1]
        strikes = [leg.strike for leg in candidate.legs]
        assert strikes[0] < strikes[1] < strikes[2]
        assert abs((strikes[1] - strikes[0]) - (strikes[2] - strikes[1])) < 1e-9


def test_diagonals_require_different_expiry_and_different_strike():
    universe = build_all()
    diagonals = [
        c for c in universe.candidates
        if c.family_id in {"call_diagonal", "put_diagonal"}
    ]
    assert diagonals
    for candidate in diagonals:
        assert len(candidate.legs) == 2
        assert candidate.legs[0].expiration < candidate.legs[1].expiration
        assert candidate.legs[0].strike != candidate.legs[1].strike
        assert candidate.legs[0].side == "short"
        assert candidate.legs[1].side == "long"


def test_iron_condor_strikes_are_strictly_ordered():
    universe = build_all()
    condors = [c for c in universe.candidates if c.family_id == "iron_condor"]
    assert condors
    for candidate in condors:
        strikes = [leg.strike for leg in candidate.legs]
        assert strikes[0] < strikes[1] < strikes[2] < strikes[3]
        assert [leg.option_type for leg in candidate.legs] == ["put", "put", "call", "call"]
        assert [leg.side for leg in candidate.legs] == ["long", "short", "short", "long"]


def test_iron_butterfly_has_shared_short_center_and_long_wings():
    universe = build_all()
    flies = [c for c in universe.candidates if c.family_id == "iron_butterfly"]
    assert flies
    for candidate in flies:
        assert len(candidate.legs) == 4
        put_wing, center_put, center_call, call_wing = candidate.legs
        assert put_wing.side == "long" and put_wing.option_type == "put"
        assert center_put.side == "short" and center_put.option_type == "put"
        assert center_call.side == "short" and center_call.option_type == "call"
        assert call_wing.side == "long" and call_wing.option_type == "call"
        assert center_put.strike == center_call.strike
        assert put_wing.strike < center_put.strike < call_wing.strike


def test_no_selection_or_ranking_semantics_enter_new_generators():
    universe = build_all()
    assert universe.provenance["legacy_strategy_family_eligibility_used"] is False
    assert universe.provenance["historical_expectancy_filter_used"] is False
    assert universe.provenance["positive_negative_expectancy_gate_used"] is False
    assert universe.provenance["opportunity_gate_used"] is False
    assert universe.provenance["execution_filter_used"] is False
    assert universe.provenance["portfolio_filter_used"] is False
