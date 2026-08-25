from datetime import date, datetime, timezone
from types import SimpleNamespace

from signalforge.engines.expectancy.contracts_v1528 import StructureOutcomePolicy
from signalforge.engines.expectancy.outcome_labeler_v1529 import (
    ChronologySafeStructureOutcomeLabeler,
    InMemoryQuoteHistoryStore,
    OptionQuoteKey,
    OptionQuoteObservation,
)


def candidate(
    *,
    candidate_id="c1",
    family_id="long_call",
    entry="2025-01-02",
    legs=None,
):
    return SimpleNamespace(
        candidate_id=candidate_id,
        family_id=family_id,
        symbol="SPY",
        as_of=datetime.fromisoformat(entry + "T16:00:00+00:00"),
        legs=tuple(legs or [
            SimpleNamespace(
                contract_id="x",
                option_type="call",
                side="long",
                quantity=1,
                expiration="2025-03-21",
                strike=100.0,
            )
        ]),
    )


def test_long_quote_native_round_trip_uses_ask_then_bid():
    key = OptionQuoteKey("SPY", date(2025, 3, 21), "call", 100.0)
    store = InMemoryQuoteHistoryStore({
        key: (
            OptionQuoteObservation(date(2025, 1, 2), bid=1.9, ask=2.0),
            OptionQuoteObservation(date(2025, 1, 22), bid=3.0, ask=3.1),
        )
    })
    out = ChronologySafeStructureOutcomeLabeler(store).label(
        candidate(),
        StructureOutcomePolicy(horizon_days=20),
    )
    assert out.outcome_status == "labeled_quote_native"
    assert out.gross_entry_cashflow == -200.0
    assert out.gross_exit_cashflow == 300.0
    assert out.realized_pnl == 100.0
    assert out.return_on_debit == 0.5
    assert out.positive_outcome is True


def test_short_quote_native_round_trip_uses_bid_then_ask():
    key = OptionQuoteKey("SPY", date(2025, 3, 21), "put", 100.0)
    leg = SimpleNamespace(
        contract_id="p",
        option_type="put",
        side="short",
        quantity=1,
        expiration="2025-03-21",
        strike=100.0,
    )
    store = InMemoryQuoteHistoryStore({
        key: (
            OptionQuoteObservation(date(2025, 1, 2), bid=2.0, ask=2.1),
            OptionQuoteObservation(date(2025, 1, 22), bid=0.9, ask=1.0),
        )
    })
    out = ChronologySafeStructureOutcomeLabeler(store).label(
        candidate(candidate_id="s", family_id="short_put", legs=[leg]),
        StructureOutcomePolicy(horizon_days=20),
    )
    assert out.realized_pnl == 100.0
    assert out.positive_outcome is True
    assert out.return_on_debit is None


def test_expiration_intrinsic_fallback():
    key = OptionQuoteKey("SPY", date(2025, 1, 10), "call", 100.0)
    store = InMemoryQuoteHistoryStore(
        {
            key: (
                OptionQuoteObservation(date(2025, 1, 2), bid=1.9, ask=2.0),
            )
        },
        underlying={
            ("SPY", date(2025, 1, 10)): 110.0,
        },
    )
    leg = SimpleNamespace(
        contract_id="x",
        option_type="call",
        side="long",
        quantity=1,
        expiration="2025-01-10",
        strike=100.0,
    )
    out = ChronologySafeStructureOutcomeLabeler(store).label(
        candidate(legs=[leg]),
        StructureOutcomePolicy(horizon_days=20),
    )
    assert out.outcome_status == "labeled_expiration_intrinsic"
    assert out.gross_exit_cashflow == 1000.0
    assert out.realized_pnl == 800.0


def test_mixed_calendar_can_settle_one_leg_and_quote_another():
    near = OptionQuoteKey("SPY", date(2025, 1, 10), "call", 100.0)
    far = OptionQuoteKey("SPY", date(2025, 3, 21), "call", 105.0)
    legs = [
        SimpleNamespace(
            contract_id="near",
            option_type="call",
            side="short",
            quantity=1,
            expiration="2025-01-10",
            strike=100.0,
        ),
        SimpleNamespace(
            contract_id="far",
            option_type="call",
            side="long",
            quantity=1,
            expiration="2025-03-21",
            strike=105.0,
        ),
    ]
    store = InMemoryQuoteHistoryStore(
        {
            near: (OptionQuoteObservation(date(2025, 1, 2), bid=2.0, ask=2.1),),
            far: (
                OptionQuoteObservation(date(2025, 1, 2), bid=3.9, ask=4.0),
                OptionQuoteObservation(date(2025, 1, 22), bid=5.0, ask=5.1),
            ),
        },
        underlying={
            ("SPY", date(2025, 1, 10)): 102.0,
        },
    )
    out = ChronologySafeStructureOutcomeLabeler(store).label(
        candidate(candidate_id="cal", family_id="call_diagonal", legs=legs),
        StructureOutcomePolicy(horizon_days=20),
    )
    assert out.outcome_status == "labeled_mixed_quote_and_expiration"
    assert out.label_coverage == 1.0


def test_missing_future_evidence_is_explicitly_unlabeled_and_not_removed():
    key = OptionQuoteKey("SPY", date(2025, 3, 21), "call", 100.0)
    store = InMemoryQuoteHistoryStore({
        key: (
            OptionQuoteObservation(date(2025, 1, 2), bid=1.9, ask=2.0),
        )
    })
    out = ChronologySafeStructureOutcomeLabeler(store).label(
        candidate(),
        StructureOutcomePolicy(horizon_days=20),
    )
    assert out.outcome_status == "explicitly_unlabeled"
    assert out.realized_pnl is None
    assert out.positive_outcome is None
    assert out.provenance["candidate_removed_if_unlabeled"] is False
    assert out.provenance["decision_context_visibility"] is False
