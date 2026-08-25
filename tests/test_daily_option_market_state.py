from __future__ import annotations

import pytest

from signalforge.engines.forecasting.daily_option_state import aggregate_small_rows


def test_daily_option_state_aggregates_strategy_free_iv_skew_term_and_liquidity():
    rows = [
        {
            "underlying_symbol": "SPY",
            "quote_date": "2026-01-02",
            "expiration": "2026-01-30",
            "strike": 100,
            "right": "call",
            "bid": 4.9,
            "ask": 5.1,
            "iv": 0.20,
            "delta": 0.50,
            "underlying_price": 100,
        },
        {
            "underlying_symbol": "SPY",
            "quote_date": "2026-01-02",
            "expiration": "2026-01-30",
            "strike": 95,
            "right": "put",
            "bid": 1.9,
            "ask": 2.1,
            "iv": 0.25,
            "delta": -0.25,
            "underlying_price": 100,
        },
        {
            "underlying_symbol": "SPY",
            "quote_date": "2026-01-02",
            "expiration": "2026-01-30",
            "strike": 105,
            "right": "call",
            "bid": 1.4,
            "ask": 1.6,
            "iv": 0.21,
            "delta": 0.25,
            "underlying_price": 100,
        },
        {
            "underlying_symbol": "SPY",
            "quote_date": "2026-01-02",
            "expiration": "2026-04-02",
            "strike": 100,
            "right": "call",
            "bid": 7.9,
            "ask": 8.1,
            "iv": 0.24,
            "delta": 0.50,
            "underlying_price": 100,
        },
    ]

    result = aggregate_small_rows(rows)
    assert len(result) == 1
    row = result[0]
    assert row["underlying_symbol"] == "SPY"
    assert row["contract_count"] == 4
    assert row["valid_bid_ask_fraction"] == 1.0
    assert row["atm_iv"] is not None
    assert row["skew"] == pytest.approx(0.04)
    assert row["term_structure"] == pytest.approx(0.04)

