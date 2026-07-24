from __future__ import annotations

from signalforge.engines.strategy_selection.feature_native_stage11_candidate_expansion import (
    horizon_contract,
)
from signalforge.engines.strategy_selection.feature_native_strategy_maps import (
    STRATEGY_MAPS,
)
from signalforge.engines.strategy_selection.leg_selection import (
    _feature_native_diagonal_direction,
    select_legs_for_candidate,
)


def basis(strategy: str, front_dte: int) -> dict:
    return {
        "symbol": "SPY",
        "decision_date": "2025-01-02",
        "strategy": strategy,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "source_features": {
            "option": {
                "front_dte": front_dte,
                "front_expiration": "2025-01-16",
                "back_expiration": "2025-02-21",
            }
        },
    }


def option(*, expiration: str, dte: int, strike: float, right: str) -> dict:
    return {
        "option_symbol": f"SPY-{expiration}-{right}-{strike}",
        "underlying_symbol": "SPY",
        "quote_date": "2025-01-02",
        "expiration": expiration,
        "dte": dte,
        "strike": strike,
        "option_right": right,
        "underlying_price": 100.0,
        "bid": 2.0,
        "ask": 2.2,
        "mid_price": 2.1,
        "spread_pct": 0.095,
        "delta": 0.50 if strike == 100.0 else 0.35,
    }


def candidate(strategy: str) -> dict:
    return {
        "symbol": "SPY",
        "decision_date": "2025-01-02",
        "strategy": strategy,
        "holding_period_days": 10,
        "option_behavior": {
            "front_expiration": "2025-01-07",
            "back_expiration": "2025-02-21",
        },
        "asset_behavior_state": "defensive",
        "asset_behavior": {
            "state": "defensive",
            "trend_behavior": "uptrend",
            "return_behavior": "positive",
            "relative_strength_trend": "improving_relative_strength",
            "momentum_state": "accelerating_momentum",
        },
    }


def test_term_maps_use_front_expiration_bounded_horizons() -> None:
    for strategy in ("calendar_spread", "diagonal_spread"):
        spec = STRATEGY_MAPS[strategy]
        assert spec["allowed_holding_period_days"] == [5, 10, 21, 45]
        assert spec["holding_period_policy"]["mode"] == (
            "front_expiration_bounded"
        )


def test_stage11_filters_term_horizons_by_front_dte() -> None:
    assert horizon_contract(basis("calendar_spread", 17))[
        "eligible_holding_period_days"
    ] == [5, 10]
    assert horizon_contract(basis("calendar_spread", 25))[
        "eligible_holding_period_days"
    ] == [5, 10, 21]
    assert horizon_contract(basis("diagonal_spread", 50))[
        "eligible_holding_period_days"
    ] == [5, 10, 21, 45]


def test_diagonal_direction_uses_rich_feature_thesis_before_legacy_state() -> None:
    result = _feature_native_diagonal_direction(candidate("diagonal_spread"))
    assert result["right"] == "call"
    assert result["source"] == "feature_native_asset_thesis"
    assert result["bullish_score"] > result["bearish_score"]


def test_calendar_searches_alternate_compatible_pair(monkeypatch) -> None:
    monkeypatch.setattr(
        (
            "signalforge.engines.strategy_selection."
            "leg_execution_rule_alignment."
            "load_default_base_strategy_map"
        ),
        lambda: {"strategies": []},
    )
    options = [
        option(expiration="2025-01-07", dte=5, strike=100.0, right="call"),
        option(expiration="2025-01-16", dte=14, strike=100.0, right="call"),
        option(expiration="2025-02-21", dte=50, strike=100.0, right="call"),
    ]
    result = select_legs_for_candidate(
        candidate=candidate("calendar_spread"),
        options=options,
        max_spread_pct=0.50,
        exit_buffer_days=1,
    )
    assert result["leg_selection_state"] == "selected"
    assert result["term_pair_search"]["preferred_pair_used"] is False
    assert result["term_pair_search"]["front_expiration"] == "2025-01-16"


def test_diagonal_uses_feature_native_direction_and_alternate_pair(monkeypatch) -> None:
    monkeypatch.setattr(
        (
            "signalforge.engines.strategy_selection."
            "leg_execution_rule_alignment."
            "load_default_base_strategy_map"
        ),
        lambda: {"strategies": []},
    )
    options = [
        option(expiration="2025-01-07", dte=5, strike=105.0, right="call"),
        option(expiration="2025-01-16", dte=14, strike=105.0, right="call"),
        option(expiration="2025-02-21", dte=50, strike=100.0, right="call"),
        option(expiration="2025-02-21", dte=50, strike=105.0, right="call"),
    ]
    result = select_legs_for_candidate(
        candidate=candidate("diagonal_spread"),
        options=options,
        max_spread_pct=0.50,
        exit_buffer_days=1,
    )
    assert result["leg_selection_state"] == "selected"
    assert result["diagonal_directional_thesis"]["right"] == "call"
    assert result["diagonal_directional_thesis"]["source"] == (
        "feature_native_asset_thesis"
    )
    assert result["term_pair_search"]["front_expiration"] == "2025-01-16"
