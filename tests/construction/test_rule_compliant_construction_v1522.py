from datetime import datetime, timezone

from signalforge.engines.construction.contracts_v1522 import (
    ConstructionPolicy,
    OptionContract,
)
from signalforge.engines.construction.family_registry_v1522 import family_registry
from signalforge.engines.construction.rule_compliant_universe_v1522 import (
    RuleCompliantUniverseBuilder,
)


class OpportunityStub:
    score = None
    directionality = 0.4
    magnitude = 0.08
    convexity_preference = None
    volatility_edge = 0.03
    timing_urgency = None
    tail_asymmetry = None
    features = {"forecast.expected_return": 0.04}
    provenance = {"engine_id": "opportunity_stub"}


def chain():
    rows = []
    for strike in (95.0, 100.0, 105.0):
        for typ in ("call", "put"):
            rows.append(
                OptionContract(
                    symbol="SPY",
                    expiration="2026-08-21",
                    strike=strike,
                    option_type=typ,
                    contract_id=f"SPY-20260821-{typ}-{strike}",
                )
            )
    for strike in (100.0,):
        for typ in ("call", "put"):
            rows.append(
                OptionContract(
                    symbol="SPY",
                    expiration="2026-09-18",
                    strike=strike,
                    option_type=typ,
                    contract_id=f"SPY-20260918-{typ}-{strike}",
                )
            )
    return rows


def test_registry_has_no_eligibility_or_regime_rules():
    reg = family_registry()
    assert "long_call" in reg
    assert "iron_condor" in reg
    for fam in reg.values():
        text = repr(fam).lower()
        assert "regime" not in text
        assert "expectancy" not in text
        assert "winner" not in text


def test_builds_all_mechanically_valid_supported_families_without_opportunity_gate():
    builder = RuleCompliantUniverseBuilder()
    universe = builder.build(
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        symbol="SPY",
        contracts=chain(),
        opportunity=OpportunityStub(),
        policy=ConstructionPolicy(
            allow_unbounded_risk=False,
            allowed_family_ids=frozenset({
                "long_call",
                "long_put",
                "bull_call_debit_spread",
                "bear_call_credit_spread",
                "bear_put_debit_spread",
                "bull_put_credit_spread",
                "long_straddle",
                "long_strangle",
                "call_calendar",
                "put_calendar",
            }),
            max_legs=4,
        ),
    )

    families = {c.family_id for c in universe.candidates}
    assert "long_call" in families
    assert "long_put" in families
    assert "bull_call_debit_spread" in families
    assert "bear_call_credit_spread" in families
    assert "bear_put_debit_spread" in families
    assert "bull_put_credit_spread" in families
    assert "long_straddle" in families
    assert "long_strangle" in families
    assert "call_calendar" in families
    assert "put_calendar" in families

    assert universe.provenance["legacy_strategy_family_eligibility_used"] is False
    assert universe.provenance["historical_expectancy_filter_used"] is False
    assert universe.provenance["opportunity_gate_used"] is False


def test_strategy_family_is_candidate_attribute_not_gate():
    builder = RuleCompliantUniverseBuilder()
    universe = builder.build(
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        symbol="SPY",
        contracts=chain(),
        opportunity=OpportunityStub(),
        policy=ConstructionPolicy(
            allow_unbounded_risk=False,
            allowed_family_ids=None,
            max_legs=4,
        ),
    )
    assert len(universe.registered_family_ids) >= 20
    assert all(c.family_id for c in universe.candidates)
    assert all(c.opportunity_snapshot["directionality"] == 0.4 for c in universe.candidates)


def test_unbounded_risk_is_explicit_policy_not_strategy_preference():
    builder = RuleCompliantUniverseBuilder()
    blocked = builder.build(
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        symbol="SPY",
        contracts=chain(),
        opportunity=OpportunityStub(),
        policy=ConstructionPolicy(
            allow_unbounded_risk=False,
            allowed_family_ids=frozenset({"short_call", "short_straddle"}),
        ),
    )
    assert set(blocked.excluded_family_ids) == {"short_call", "short_straddle"}
    assert len(blocked.candidates) == 0

    allowed = builder.build(
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        symbol="SPY",
        contracts=chain(),
        opportunity=OpportunityStub(),
        policy=ConstructionPolicy(
            allow_unbounded_risk=True,
            allowed_family_ids=frozenset({"short_call", "short_straddle"}),
        ),
    )
    assert {c.family_id for c in allowed.candidates} == {"short_call", "short_straddle"}


def test_candidate_ids_are_deterministic():
    builder = RuleCompliantUniverseBuilder()
    kwargs = dict(
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        symbol="SPY",
        contracts=chain(),
        opportunity=OpportunityStub(),
        policy=ConstructionPolicy(
            allow_unbounded_risk=False,
            allowed_family_ids=frozenset({"long_call", "bull_call_debit_spread"}),
        ),
    )
    a = builder.build(**kwargs)
    b = builder.build(**kwargs)
    assert [x.candidate_id for x in a.candidates] == [x.candidate_id for x in b.candidates]
