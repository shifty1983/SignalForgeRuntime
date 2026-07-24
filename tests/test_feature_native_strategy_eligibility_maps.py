from __future__ import annotations

from signalforge.engines.strategy_selection.feature_native_strategy_family_eligibility import (
    build_signalforge_feature_native_strategy_family_eligibility,
)
from signalforge.engines.strategy_selection.feature_native_strategy_maps import (
    STRATEGY_MAPS,
    build_signalforge_feature_native_strategy_map_catalog,
    evaluate_signalforge_feature_native_strategy_map,
)


def row(
    *,
    trend: str = "uptrend",
    return_behavior: str = "positive",
    iv_level: str = "iv_low_relative",
    liquidity: str = "liquid",
    spread: str = "tight_spreads",
    expirations: int = 3,
    strikes: int = 10,
) -> dict:
    features = {
        "asset": {
            "trend_behavior": trend,
            "return_behavior": return_behavior,
            "relative_strength_trend": "improving_relative_strength",
            "momentum_state": "accelerating_momentum",
            "trend_quality": "strong_trend",
            "volume_confirmation": "confirmed_move",
            "reversal_risk": "low_reversal_risk",
        },
        "option": {
            "iv_level_state": iv_level,
            "volatility_risk_premium_state": "implied_realized_balanced",
            "iv_expansion_state": "iv_stable",
            "surface_dislocation_state": "surface_dislocation_low",
            "skew_state": "skew_balanced",
            "gamma_concentration_state": "gamma_diffuse",
            "theta_sensitivity_state": "theta_sensitivity_normal",
            "vega_sensitivity_state": "vega_sensitivity_high",
            "term_structure_shape": "backwardation",
            "front_back_iv_spread": 0.05,
            "liquidity_state": liquidity,
            "spread_state": spread,
            "expiration_count": expirations,
            "strike_count": strikes,
            "term_expiration_count": expirations,
        },
        "regime": {
            "risk_environment": "risk_on",
            "growth_regime": "growth_expansion",
            "volatility_regime": "volatility_compression",
            "liquidity_regime": "liquidity_expanding",
        },
    }
    availability = {
        domain: {
            key: "available"
            for key in values
        }
        for domain, values in features.items()
    }

    return {
        "symbol": "SPY",
        "decision_date": "2025-01-02",
        "features": features,
        "availability": availability,
        "control": {
            "rich_option_ready": True,
            "rich_option_replay_status": "ready",
        },
        "lineage": {
            "rich_option_exact_chain_available": True,
        },
    }


def test_catalog_has_ten_concrete_maps() -> None:
    catalog = build_signalforge_feature_native_strategy_map_catalog()

    assert catalog["strategy_count"] == 10
    assert catalog["strategy_family_count"] == 5
    assert "call_credit_spread" in catalog["strategies"]
    assert "defined_risk_only" not in catalog["strategy_family_order"]


def test_economic_score_does_not_hard_block_candidate() -> None:
    feature_row = row(
        trend="downtrend",
        return_behavior="negative",
        iv_level="iv_high_relative",
    )
    result = evaluate_signalforge_feature_native_strategy_map(
        feature_row=feature_row,
        strategy="long_call",
    )

    assert result["is_trainable_candidate"] is True
    assert result["strategy_map_status"] != "blocked"
    assert result["economic_map_score"] < 2.0


def test_missing_chain_hard_blocks_candidate() -> None:
    feature_row = row()
    feature_row["control"]["rich_option_ready"] = False
    feature_row["control"]["rich_option_replay_status"] = (
        "missing_exact_option_chain"
    )
    feature_row["lineage"][
        "rich_option_exact_chain_available"
    ] = False

    result = evaluate_signalforge_feature_native_strategy_map(
        feature_row=feature_row,
        strategy="long_call",
    )

    assert result["is_trainable_candidate"] is False
    assert result["strategy_map_status"] == "blocked"
    assert "missing_exact_option_chain" in result[
        "execution"
    ]["execution_block_reasons"]


def test_structure_depth_is_strategy_specific() -> None:
    feature_row = row(
        expirations=1,
        strikes=1,
    )
    long_call = evaluate_signalforge_feature_native_strategy_map(
        feature_row=feature_row,
        strategy="long_call",
    )
    condor = evaluate_signalforge_feature_native_strategy_map(
        feature_row=feature_row,
        strategy="iron_condor",
    )
    calendar = evaluate_signalforge_feature_native_strategy_map(
        feature_row=feature_row,
        strategy="calendar_spread",
    )

    assert long_call["is_trainable_candidate"] is True
    assert condor["is_trainable_candidate"] is False
    assert calendar["is_trainable_candidate"] is False


def test_family_eligibility_uses_concrete_strategy_maps() -> None:
    feature_row = row()
    evaluations = [
        evaluate_signalforge_feature_native_strategy_map(
            feature_row=feature_row,
            strategy=strategy,
        )
        for strategy in STRATEGY_MAPS
    ]
    result = build_signalforge_feature_native_strategy_family_eligibility(
        feature_row=feature_row,
        strategy_evaluations=evaluations,
    )

    assert result["defined_risk_only_is_constraint_not_family"] is True
    assert result["is_ready"] is True
    assert len(result["strategy_family_statuses"]) == 5
    assert "defined_risk_only" not in result["strategy_family_statuses"]
