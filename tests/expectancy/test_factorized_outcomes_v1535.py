from datetime import date, datetime, timezone
from types import SimpleNamespace

from signalforge.engines.expectancy.contracts_v1528 import StructureOutcomePolicy
from signalforge.engines.expectancy.outcome_labeler_v1529 import (
    ChronologySafeStructureOutcomeLabeler,
    InMemoryQuoteHistoryStore,
    OptionQuoteKey,
    OptionQuoteObservation,
)
from signalforge.engines.expectancy.factorized_outcomes_v1535 import (
    FactorizedStructureOutcomeLabeler,
)


def candidate(legs):
    return SimpleNamespace(
        candidate_id="c",
        family_id="test",
        symbol="SPY",
        as_of=datetime(2025,1,2,tzinfo=timezone.utc),
        legs=tuple(legs),
    )


def test_exact_parity_quote_native():
    key=OptionQuoteKey("SPY",date(2025,3,21),"call",100.0)
    store=InMemoryQuoteHistoryStore({
        key:(
            OptionQuoteObservation(date(2025,1,2),bid=1.9,ask=2.0),
            OptionQuoteObservation(date(2025,1,22),bid=3.0,ask=3.1),
        )
    })
    leg=SimpleNamespace(contract_id="x",option_type="call",side="long",
                        quantity=1,expiration="2025-03-21",strike=100.0)
    p=StructureOutcomePolicy(horizon_days=20)
    a=ChronologySafeStructureOutcomeLabeler(store).label(candidate([leg]),p)
    b=FactorizedStructureOutcomeLabeler(store).label(candidate([leg]),p)
    assert a.outcome_status==b.outcome_status
    assert a.realized_pnl==b.realized_pnl
    assert a.return_on_debit==b.return_on_debit
    assert a.positive_outcome==b.positive_outcome


def test_expiration_reused_across_post_expiration_horizons():
    key=OptionQuoteKey("SPY",date(2025,1,10),"call",100.0)
    store=InMemoryQuoteHistoryStore(
        {key:(OptionQuoteObservation(date(2025,1,2),bid=1.9,ask=2.0),)},
        underlying={("SPY",date(2025,1,10)):110.0},
    )
    leg=SimpleNamespace(contract_id="x",option_type="call",side="long",
                        quantity=1,expiration="2025-01-10",strike=100.0)
    labeler=FactorizedStructureOutcomeLabeler(store)
    for h in (20,40,60):
        labeler.label(candidate([leg]),StructureOutcomePolicy(horizon_days=h))
    assert labeler.cache_stats()["expiration_cache_size"]==1
    assert labeler.cache_stats()["expiration_reuse_hits"]>=2
