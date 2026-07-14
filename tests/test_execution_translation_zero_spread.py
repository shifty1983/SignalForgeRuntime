from signalforge.engines.execution.translation_rulebook import _normalize_leg


def test_normalize_leg_preserves_zero_spread_pct() -> None:
    normalized = _normalize_leg(
        {
            "action": "BUY",
            "bid": 3.70,
            "ask": 3.70,
            "mid_price": 3.70,
            "spread_pct": 0.0,
            "bid_ask_spread_pct": 0.25,
            "volume": 228,
            "open_interest": 654,
        }
    )

    assert normalized["spread_pct"] == 0.0


def test_normalize_leg_uses_bid_ask_spread_fallback_when_primary_missing() -> None:
    normalized = _normalize_leg(
        {
            "action": "BUY",
            "bid": 3.60,
            "ask": 3.80,
            "mid_price": 3.70,
            "spread_pct": None,
            "bid_ask_spread_pct": 0.054054,
            "volume": 228,
            "open_interest": 654,
        }
    )

    assert normalized["spread_pct"] == 0.054054
