from datetime import datetime, timezone
from types import SimpleNamespace

from signalforge.engines.expectancy.cohorting_v1530 import (
    cohort_key_string,
    cohort_keys,
    describe_candidate_geometry,
)


def candidate():
    return SimpleNamespace(
        family_id="bull_call_debit_spread",
        as_of=datetime(2025, 1, 2, tzinfo=timezone.utc),
        legs=(
            SimpleNamespace(
                expiration="2025-02-21",
                strike=100.0,
                option_type="call",
                side="long",
                quantity=1,
            ),
            SimpleNamespace(
                expiration="2025-02-21",
                strike=105.0,
                option_type="call",
                side="short",
                quantity=1,
            ),
        ),
    )


def test_cohorting_uses_geometry_and_horizon_only():
    keys = cohort_keys(candidate(), horizon_days=20, underlying_price=100.0)
    assert set(keys) == {"fine_geometry", "coarse_geometry", "family_horizon"}
    assert keys["fine_geometry"].family_id == "bull_call_debit_spread"
    assert keys["fine_geometry"].horizon_days == 20
    assert "mny_" in keys["fine_geometry"].geometry_signature


def test_underlying_missing_is_preserved_not_rejected():
    descriptor = describe_candidate_geometry(
        candidate(),
        underlying_price=None,
    )
    assert descriptor.spot_available is False
    keys = cohort_keys(candidate(), horizon_days=20, underlying_price=None)
    assert "mny_unknown" in keys["fine_geometry"].geometry_signature


def test_cohort_key_has_no_realized_outcome_input():
    import inspect
    sig = inspect.signature(cohort_keys)
    assert "realized_pnl" not in sig.parameters
    assert "positive_outcome" not in sig.parameters
    assert "outcome" not in sig.parameters


def test_family_fallback_is_stable():
    a = cohort_key_string(
        cohort_keys(candidate(), horizon_days=40, underlying_price=100.0)["family_horizon"]
    )
    b = cohort_key_string(
        cohort_keys(candidate(), horizon_days=40, underlying_price=110.0)["family_horizon"]
    )
    assert a == b
