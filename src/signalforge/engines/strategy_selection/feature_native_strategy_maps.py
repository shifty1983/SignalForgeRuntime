from __future__ import annotations

# _FEATURE_NATIVE_STRATEGY_MAPS_V1

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, Optional


FEATURE_NATIVE_STRATEGY_MAP_SCHEMA_VERSION = (
    "signalforge_feature_native_strategy_maps.v1.1"
)

_FEATURE_NATIVE_TERM_HORIZON_CONTRACT_V1 = True

MAP_STATUS_ORDER = {
    "favored": 0,
    "allowed": 1,
    "discouraged": 2,
    "blocked": 3,
}

FAMILY_ORDER = (
    "long_premium",
    "debit_spread",
    "credit_spread",
    "neutral_income",
    "term_structure",
)

STRATEGY_ORDER = (
    "long_call",
    "long_put",
    "bull_call_debit_spread",
    "bear_put_debit_spread",
    "put_credit_spread",
    "call_credit_spread",
    "iron_condor",
    "iron_butterfly",
    "calendar_spread",
    "diagonal_spread",
)


def _criterion(
    *,
    domain: str,
    feature_key: str,
    layer: str,
    concept: str,
    affirm: Sequence[str] = (),
    contradict: Sequence[str] = (),
    weight: float = 1.0,
    numeric_rule: Optional[str] = None,
    threshold: Optional[float] = None,
) -> dict[str, Any]:
    return {
        "domain": domain,
        "feature_key": feature_key,
        "layer": layer,
        "concept": concept,
        "criterion_type": (
            "numeric_rule"
            if numeric_rule
            else "categorical_set"
        ),
        "affirm_values": list(affirm),
        "contradict_values": list(contradict),
        "numeric_rule": numeric_rule,
        "threshold": threshold,
        "weight": float(weight),
    }


BULLISH_ASSET = (
    _criterion(
        domain="asset",
        feature_key="trend_behavior",
        layer="asset_thesis",
        concept="trend_direction",
        affirm=("uptrend",),
        contradict=("downtrend",),
        weight=1.0,
    ),
    _criterion(
        domain="asset",
        feature_key="return_behavior",
        layer="asset_thesis",
        concept="return_direction",
        affirm=("positive",),
        contradict=("negative",),
        weight=1.0,
    ),
    _criterion(
        domain="asset",
        feature_key="relative_strength_trend",
        layer="asset_thesis",
        concept="relative_strength_direction",
        affirm=("improving_relative_strength",),
        contradict=("deteriorating_relative_strength",),
        weight=0.5,
    ),
    _criterion(
        domain="asset",
        feature_key="momentum_state",
        layer="asset_thesis",
        concept="momentum_direction",
        affirm=("accelerating_momentum",),
        contradict=("negative_momentum",),
        weight=0.5,
    ),
)

BEARISH_ASSET = (
    _criterion(
        domain="asset",
        feature_key="trend_behavior",
        layer="asset_thesis",
        concept="trend_direction",
        affirm=("downtrend",),
        contradict=("uptrend",),
        weight=1.0,
    ),
    _criterion(
        domain="asset",
        feature_key="return_behavior",
        layer="asset_thesis",
        concept="return_direction",
        affirm=("negative",),
        contradict=("positive",),
        weight=1.0,
    ),
    _criterion(
        domain="asset",
        feature_key="relative_strength_trend",
        layer="asset_thesis",
        concept="relative_strength_direction",
        affirm=("deteriorating_relative_strength",),
        contradict=("improving_relative_strength",),
        weight=0.5,
    ),
    _criterion(
        domain="asset",
        feature_key="momentum_state",
        layer="asset_thesis",
        concept="momentum_direction",
        affirm=("negative_momentum",),
        contradict=("accelerating_momentum",),
        weight=0.5,
    ),
)

NEUTRAL_ASSET = (
    _criterion(
        domain="asset",
        feature_key="trend_quality",
        layer="asset_thesis",
        concept="trend_quality",
        affirm=("weak_trend", "choppy_trend"),
        contradict=("strong_trend", "trend_accelerating"),
        weight=1.0,
    ),
    _criterion(
        domain="asset",
        feature_key="momentum_state",
        layer="asset_thesis",
        concept="momentum_neutrality",
        affirm=("neutral_momentum", "decelerating_momentum"),
        contradict=("accelerating_momentum", "negative_momentum"),
        weight=0.5,
    ),
    _criterion(
        domain="asset",
        feature_key="reversal_risk",
        layer="asset_thesis",
        concept="reversal_risk",
        affirm=("low_reversal_risk", "moderate_reversal_risk"),
        contradict=("high_reversal_risk",),
        weight=0.25,
    ),
)

DIRECTIONAL_ASSET = (
    _criterion(
        domain="asset",
        feature_key="trend_quality",
        layer="asset_thesis",
        concept="trend_quality",
        affirm=("strong_trend", "trend_accelerating"),
        contradict=("weak_trend", "trend_breakdown"),
        weight=1.0,
    ),
    _criterion(
        domain="asset",
        feature_key="volume_confirmation",
        layer="asset_thesis",
        concept="volume_confirmation",
        affirm=("confirmed_move",),
        contradict=("unconfirmed_move",),
        weight=0.5,
    ),
)

LONG_PREMIUM = (
    _criterion(
        domain="option",
        feature_key="iv_level_state",
        layer="option_structure",
        concept="relative_iv_value",
        affirm=("iv_low_relative", "iv_mid_relative"),
        contradict=("iv_high_relative",),
        weight=1.0,
    ),
    _criterion(
        domain="option",
        feature_key="volatility_risk_premium_state",
        layer="option_structure",
        concept="implied_realized_value",
        affirm=(
            "implied_compressed_to_realized",
            "implied_realized_balanced",
        ),
        contradict=("implied_rich_to_realized",),
        weight=1.0,
    ),
    _criterion(
        domain="option",
        feature_key="iv_expansion_state",
        layer="option_structure",
        concept="iv_direction",
        affirm=("iv_expanding", "iv_stable"),
        contradict=("iv_contracting",),
        weight=0.5,
    ),
    _criterion(
        domain="option",
        feature_key="surface_dislocation_state",
        layer="option_structure",
        concept="surface_integrity",
        affirm=(
            "surface_dislocation_low",
            "surface_dislocation_moderate",
        ),
        contradict=("surface_dislocation_high",),
        weight=0.25,
    ),
)

SHORT_PREMIUM = (
    _criterion(
        domain="option",
        feature_key="iv_level_state",
        layer="option_structure",
        concept="relative_iv_value",
        affirm=("iv_high_relative",),
        contradict=("iv_low_relative",),
        weight=1.0,
    ),
    _criterion(
        domain="option",
        feature_key="volatility_risk_premium_state",
        layer="option_structure",
        concept="implied_realized_value",
        affirm=("implied_rich_to_realized",),
        contradict=("implied_compressed_to_realized",),
        weight=1.0,
    ),
    _criterion(
        domain="option",
        feature_key="iv_expansion_state",
        layer="option_structure",
        concept="iv_direction",
        affirm=("iv_contracting", "iv_stable"),
        contradict=("iv_expanding",),
        weight=0.5,
    ),
    _criterion(
        domain="option",
        feature_key="theta_sensitivity_state",
        layer="option_structure",
        concept="theta_capture",
        affirm=("theta_sensitivity_high", "theta_sensitivity_normal"),
        contradict=("theta_sensitivity_low",),
        weight=0.5,
    ),
)

TIME_STRUCTURE = (
    _criterion(
        domain="option",
        feature_key="term_structure_shape",
        layer="option_structure",
        concept="term_shape",
        affirm=("backwardation",),
        contradict=("contango",),
        weight=0.75,
    ),
    _criterion(
        domain="option",
        feature_key="front_back_iv_spread",
        layer="option_structure",
        concept="front_back_iv_spread",
        numeric_rule="positive",
        threshold=0.0,
        weight=1.0,
    ),
    _criterion(
        domain="option",
        feature_key="theta_sensitivity_state",
        layer="option_structure",
        concept="front_theta",
        affirm=("theta_sensitivity_high", "theta_sensitivity_normal"),
        contradict=("theta_sensitivity_low",),
        weight=0.5,
    ),
    _criterion(
        domain="option",
        feature_key="vega_sensitivity_state",
        layer="option_structure",
        concept="back_vega",
        affirm=("vega_sensitivity_high",),
        contradict=("vega_sensitivity_low",),
        weight=0.5,
    ),
)

BULLISH_REGIME = (
    _criterion(
        domain="regime",
        feature_key="risk_environment",
        layer="regime_context",
        concept="risk_environment",
        affirm=("risk_on",),
        contradict=("risk_off",),
        weight=0.25,
    ),
    _criterion(
        domain="regime",
        feature_key="growth_regime",
        layer="regime_context",
        concept="growth_context",
        affirm=("growth_expansion",),
        contradict=("growth_contraction",),
        weight=0.25,
    ),
)

BEARISH_REGIME = (
    _criterion(
        domain="regime",
        feature_key="risk_environment",
        layer="regime_context",
        concept="risk_environment",
        affirm=("risk_off",),
        contradict=("risk_on",),
        weight=0.25,
    ),
    _criterion(
        domain="regime",
        feature_key="volatility_regime",
        layer="regime_context",
        concept="volatility_context",
        affirm=("volatility_expansion",),
        contradict=("volatility_compression",),
        weight=0.25,
    ),
)

NEUTRAL_REGIME = (
    _criterion(
        domain="regime",
        feature_key="risk_environment",
        layer="regime_context",
        concept="risk_environment",
        affirm=("risk_on",),
        contradict=("risk_off",),
        weight=0.25,
    ),
    _criterion(
        domain="regime",
        feature_key="volatility_regime",
        layer="regime_context",
        concept="volatility_context",
        affirm=("volatility_compression",),
        contradict=("volatility_expansion",),
        weight=0.25,
    ),
)

TIME_REGIME = (
    _criterion(
        domain="regime",
        feature_key="liquidity_regime",
        layer="regime_context",
        concept="liquidity_context",
        affirm=("liquidity_expanding",),
        contradict=("liquidity_contracting",),
        weight=0.25,
    ),
    _criterion(
        domain="regime",
        feature_key="volatility_regime",
        layer="regime_context",
        concept="volatility_context",
        affirm=("volatility_expansion",),
        contradict=("volatility_compression",),
        weight=0.25,
    ),
)


def _skew(
    *,
    affirm: Sequence[str],
    contradict: Sequence[str],
    weight: float = 0.5,
) -> dict[str, Any]:
    return _criterion(
        domain="option",
        feature_key="skew_state",
        layer="option_structure",
        concept="skew_value",
        affirm=affirm,
        contradict=contradict,
        weight=weight,
    )


def _gamma(
    *,
    affirm: Sequence[str],
    contradict: Sequence[str],
    weight: float = 0.25,
) -> dict[str, Any]:
    return _criterion(
        domain="option",
        feature_key="gamma_concentration_state",
        layer="option_structure",
        concept="gamma_concentration",
        affirm=affirm,
        contradict=contradict,
        weight=weight,
    )


STRATEGY_MAPS: dict[str, dict[str, Any]] = {
    "long_call": {
        "strategy_family": "long_premium",
        "strategy_structure": "single_leg_option",
        "strategy_direction": "bullish",
        "premium_profile": "debit",
        "candidate_rank": 1,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 1,
            "requires_term_structure": False,
        },
        "criteria": list(BULLISH_ASSET)
        + list(LONG_PREMIUM)
        + [
            _skew(
                affirm=("put_skew_rich", "skew_balanced"),
                contradict=("call_skew_rich",),
            )
        ]
        + list(BULLISH_REGIME),
    },
    "long_put": {
        "strategy_family": "long_premium",
        "strategy_structure": "single_leg_option",
        "strategy_direction": "bearish",
        "premium_profile": "debit",
        "candidate_rank": 2,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 1,
            "requires_term_structure": False,
        },
        "criteria": list(BEARISH_ASSET)
        + list(LONG_PREMIUM)
        + [
            _skew(
                affirm=("call_skew_rich", "skew_balanced"),
                contradict=("put_skew_rich",),
            )
        ]
        + list(BEARISH_REGIME),
    },
    "bull_call_debit_spread": {
        "strategy_family": "debit_spread",
        "strategy_structure": "vertical_spread",
        "strategy_direction": "bullish",
        "premium_profile": "debit",
        "candidate_rank": 3,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 2,
            "requires_term_structure": False,
        },
        "criteria": list(BULLISH_ASSET)
        + list(LONG_PREMIUM)
        + [
            _skew(
                affirm=("put_skew_rich", "skew_balanced"),
                contradict=("call_skew_rich",),
                weight=0.25,
            ),
            _gamma(
                affirm=(
                    "gamma_diffuse",
                    "gamma_moderately_concentrated",
                ),
                contradict=("gamma_concentrated",),
            ),
        ]
        + list(BULLISH_REGIME),
    },
    "bear_put_debit_spread": {
        "strategy_family": "debit_spread",
        "strategy_structure": "vertical_spread",
        "strategy_direction": "bearish",
        "premium_profile": "debit",
        "candidate_rank": 4,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 2,
            "requires_term_structure": False,
        },
        "criteria": list(BEARISH_ASSET)
        + list(LONG_PREMIUM)
        + [
            _skew(
                affirm=("call_skew_rich", "skew_balanced"),
                contradict=("put_skew_rich",),
                weight=0.25,
            ),
            _gamma(
                affirm=(
                    "gamma_diffuse",
                    "gamma_moderately_concentrated",
                ),
                contradict=("gamma_concentrated",),
            ),
        ]
        + list(BEARISH_REGIME),
    },
    "put_credit_spread": {
        "strategy_family": "credit_spread",
        "strategy_structure": "vertical_spread",
        "strategy_direction": "bullish",
        "premium_profile": "credit",
        "candidate_rank": 5,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 2,
            "requires_term_structure": False,
        },
        "criteria": list(BULLISH_ASSET)
        + list(SHORT_PREMIUM)
        + [
            _skew(
                affirm=("put_skew_rich",),
                contradict=("call_skew_rich",),
            ),
            _gamma(
                affirm=(
                    "gamma_diffuse",
                    "gamma_moderately_concentrated",
                ),
                contradict=("gamma_concentrated",),
            ),
        ]
        + list(NEUTRAL_REGIME),
    },
    "call_credit_spread": {
        "strategy_family": "credit_spread",
        "strategy_structure": "vertical_spread",
        "strategy_direction": "bearish",
        "premium_profile": "credit",
        "candidate_rank": 6,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 2,
            "requires_term_structure": False,
        },
        "criteria": list(BEARISH_ASSET)
        + list(SHORT_PREMIUM)
        + [
            _skew(
                affirm=("call_skew_rich",),
                contradict=("put_skew_rich",),
            ),
            _gamma(
                affirm=(
                    "gamma_diffuse",
                    "gamma_moderately_concentrated",
                ),
                contradict=("gamma_concentrated",),
            ),
        ]
        + list(NEUTRAL_REGIME),
    },
    "iron_condor": {
        "strategy_family": "neutral_income",
        "strategy_structure": "multi_leg_spread",
        "strategy_direction": "neutral",
        "premium_profile": "credit",
        "candidate_rank": 7,
        "defined_risk": True,
        "allowed_holding_period_days": [10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 4,
            "requires_term_structure": False,
        },
        "criteria": list(NEUTRAL_ASSET)
        + list(SHORT_PREMIUM)
        + [
            _skew(
                affirm=("skew_balanced",),
                contradict=(
                    "put_skew_rich",
                    "call_skew_rich",
                ),
            ),
            _gamma(
                affirm=("gamma_diffuse",),
                contradict=("gamma_concentrated",),
                weight=0.5,
            ),
        ]
        + list(NEUTRAL_REGIME),
    },
    "iron_butterfly": {
        "strategy_family": "neutral_income",
        "strategy_structure": "multi_leg_spread",
        "strategy_direction": "neutral",
        "premium_profile": "credit",
        "candidate_rank": 8,
        "defined_risk": True,
        "allowed_holding_period_days": [10, 21, 45],
        "construction_requirements": {
            "minimum_expiration_count": 1,
            "minimum_strike_count": 3,
            "requires_term_structure": False,
        },
        "criteria": list(NEUTRAL_ASSET)
        + list(SHORT_PREMIUM)
        + [
            _skew(
                affirm=("skew_balanced",),
                contradict=(
                    "put_skew_rich",
                    "call_skew_rich",
                ),
            ),
            _gamma(
                affirm=(
                    "gamma_moderately_concentrated",
                    "gamma_diffuse",
                ),
                contradict=("gamma_concentrated",),
                weight=0.5,
            ),
        ]
        + list(NEUTRAL_REGIME),
    },
    "calendar_spread": {
        "strategy_family": "term_structure",
        "strategy_structure": "calendar_spread",
        "strategy_direction": "neutral",
        "premium_profile": "debit",
        "candidate_rank": 9,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "holding_period_policy": {
            "mode": "front_expiration_bounded",
            "exit_buffer_days": 1,
            "rule": "front_dte >= holding_period_days + exit_buffer_days",
        },
        "construction_requirements": {
            "minimum_expiration_count": 2,
            "minimum_strike_count": 1,
            "requires_term_structure": True,
        },
        "criteria": list(NEUTRAL_ASSET)
        + list(TIME_STRUCTURE)
        + list(TIME_REGIME),
    },
    "diagonal_spread": {
        "strategy_family": "term_structure",
        "strategy_structure": "diagonal_spread",
        "strategy_direction": "directional",
        "premium_profile": "debit",
        "candidate_rank": 10,
        "defined_risk": True,
        "allowed_holding_period_days": [5, 10, 21, 45],
        "holding_period_policy": {
            "mode": "front_expiration_bounded",
            "exit_buffer_days": 1,
            "rule": "front_dte >= holding_period_days + exit_buffer_days",
        },
        "construction_requirements": {
            "minimum_expiration_count": 2,
            "minimum_strike_count": 2,
            "requires_term_structure": True,
        },
        "criteria": list(DIRECTIONAL_ASSET)
        + list(TIME_STRUCTURE)
        + list(TIME_REGIME),
    },
}


def _clean_text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _number(value: Any) -> Optional[float]:
    if value is None:
        return None

    try:
        result = float(value)
    except (TypeError, ValueError):
        return None

    return result if math.isfinite(result) else None


def _feature(
    row: Mapping[str, Any],
    domain: str,
    feature_key: str,
) -> tuple[str, Any]:
    availability = (
        row.get("availability", {})
        .get(domain, {})
        .get(feature_key)
    )
    state = _clean_text(availability).lower()

    if state not in {
        "available",
        "constrained",
        "missing",
    }:
        state = "missing"

    value = (
        row.get("features", {})
        .get(domain, {})
        .get(feature_key)
    )
    return state, value


def _score_criterion(
    row: Mapping[str, Any],
    criterion: Mapping[str, Any],
) -> dict[str, Any]:
    domain = _clean_text(
        criterion.get("domain")
    )
    feature_key = _clean_text(
        criterion.get("feature_key")
    )
    state, value = _feature(
        row,
        domain,
        feature_key,
    )
    weight = float(
        criterion.get("weight") or 0.0
    )
    classification = "neutral"
    score = 0.0

    if state == "missing":
        classification = "missing"
    elif (
        criterion.get("criterion_type")
        == "categorical_set"
    ):
        value_text = _clean_text(value)
        affirm = set(
            criterion.get("affirm_values", ())
        )
        contradict = set(
            criterion.get(
                "contradict_values",
                (),
            )
        )

        if value_text in affirm:
            classification = "affirm"
            score = weight
        elif value_text in contradict:
            classification = "contradict"
            score = -weight
    elif (
        criterion.get("criterion_type")
        == "numeric_rule"
    ):
        numeric = _number(value)
        threshold = _number(
            criterion.get("threshold")
        )
        rule = _clean_text(
            criterion.get("numeric_rule")
        )

        if numeric is None or threshold is None:
            classification = "missing_numeric"
        elif rule == "positive":
            if numeric > threshold:
                classification = "affirm"
                score = weight
            elif numeric < threshold:
                classification = "contradict"
                score = -weight
        elif rule == "negative":
            if numeric < threshold:
                classification = "affirm"
                score = weight
            elif numeric > threshold:
                classification = "contradict"
                score = -weight
        else:
            classification = (
                "unsupported_numeric_rule"
            )

    return {
        "domain": domain,
        "feature_key": feature_key,
        "layer": _clean_text(
            criterion.get("layer")
        ),
        "concept": _clean_text(
            criterion.get("concept")
        ),
        "state": state,
        "value": value,
        "classification": classification,
        "score": score,
        "weight": weight,
    }


def _exact_option_chain_ready(
    row: Mapping[str, Any],
) -> bool:
    control = row.get("control", {})
    lineage = row.get("lineage", {})
    status = _clean_text(
        control.get(
            "rich_option_replay_status"
        )
    ).lower()

    return bool(
        control.get("rich_option_ready")
        or status == "ready"
        or lineage.get(
            "rich_option_exact_chain_available"
        )
    )


def _execution_evaluation(
    row: Mapping[str, Any],
    strategy_map: Mapping[str, Any],
) -> dict[str, Any]:
    reasons: list[str] = []

    if not _exact_option_chain_ready(row):
        reasons.append(
            "missing_exact_option_chain"
        )

    liquidity_state, liquidity = _feature(
        row,
        "option",
        "liquidity_state",
    )
    spread_state, spread = _feature(
        row,
        "option",
        "spread_state",
    )

    if liquidity_state == "missing":
        reasons.append(
            "missing_liquidity_state"
        )
    elif _clean_text(liquidity) == (
        "illiquid_or_sparse"
    ):
        reasons.append(
            "illiquid_or_sparse"
        )

    if spread_state == "missing":
        reasons.append(
            "missing_spread_state"
        )
    elif _clean_text(spread) == (
        "wide_spreads"
    ):
        reasons.append(
            "wide_spreads"
        )

    requirements = strategy_map.get(
        "construction_requirements",
        {},
    )
    expiration_state, expiration_count = (
        _feature(
            row,
            "option",
            "expiration_count",
        )
    )
    strike_state, strike_count = _feature(
        row,
        "option",
        "strike_count",
    )
    expirations = _number(
        expiration_count
    )
    strikes = _number(strike_count)
    minimum_expirations = int(
        requirements.get(
            "minimum_expiration_count",
            1,
        )
    )
    minimum_strikes = int(
        requirements.get(
            "minimum_strike_count",
            1,
        )
    )

    if (
        expiration_state == "missing"
        or expirations is None
    ):
        reasons.append(
            "missing_expiration_count"
        )
    elif expirations < minimum_expirations:
        reasons.append(
            "insufficient_expiration_depth"
        )

    if (
        strike_state == "missing"
        or strikes is None
    ):
        reasons.append(
            "missing_strike_count"
        )
    elif strikes < minimum_strikes:
        reasons.append(
            "insufficient_strike_depth"
        )

    if requirements.get(
        "requires_term_structure"
    ):
        term_state, term_count = _feature(
            row,
            "option",
            "term_expiration_count",
        )
        term_expirations = _number(
            term_count
        )

        if (
            term_state == "missing"
            or term_expirations is None
        ):
            reasons.append(
                "missing_term_structure"
            )
        elif term_expirations < 2:
            reasons.append(
                "insufficient_term_structure"
            )

    reasons = sorted(set(reasons))

    return {
        "execution_feasible": not reasons,
        "execution_block_reasons": reasons,
        "liquidity_state": liquidity,
        "spread_state": spread,
        "expiration_count": expirations,
        "strike_count": strikes,
        "minimum_expiration_count": (
            minimum_expirations
        ),
        "minimum_strike_count": (
            minimum_strikes
        ),
        "requires_term_structure": bool(
            requirements.get(
                "requires_term_structure"
            )
        ),
    }


def build_signalforge_feature_native_strategy_map_catalog() -> dict[str, Any]:
    feature_lineage = []

    for strategy in STRATEGY_ORDER:
        strategy_map = STRATEGY_MAPS[
            strategy
        ]

        for criterion in strategy_map[
            "criteria"
        ]:
            feature_lineage.append(
                {
                    "strategy": strategy,
                    "strategy_family": (
                        strategy_map[
                            "strategy_family"
                        ]
                    ),
                    **dict(criterion),
                }
            )

    return {
        "artifact_type": (
            "signalforge_feature_native_strategy_map_catalog"
        ),
        "schema_version": (
            FEATURE_NATIVE_STRATEGY_MAP_SCHEMA_VERSION
        ),
        "strategy_count": len(
            STRATEGY_MAPS
        ),
        "strategy_family_count": len(
            FAMILY_ORDER
        ),
        "strategy_order": list(
            STRATEGY_ORDER
        ),
        "strategy_family_order": list(
            FAMILY_ORDER
        ),
        "strategies": {
            strategy: dict(
                STRATEGY_MAPS[strategy]
            )
            for strategy in STRATEGY_ORDER
        },
        "feature_lineage": (
            feature_lineage
        ),
        "policy": {
            "defined_risk_only_role": (
                "global_constraint_not_strategy_family"
            ),
            "economic_score_role": (
                "descriptive_ranking_input_not_hard_candidate_gate"
            ),
            "regime_role": (
                "context_score_only_not_direction_creator"
            ),
            "hard_block_role": (
                "execution_or_required_structure_only"
            ),
            "legacy_control_preserved": True,
        },
    }


def evaluate_signalforge_feature_native_strategy_map(
    *,
    feature_row: Mapping[str, Any],
    strategy: str,
) -> dict[str, Any]:
    if strategy not in STRATEGY_MAPS:
        raise KeyError(
            f"Unknown strategy: {strategy}"
        )

    strategy_map = STRATEGY_MAPS[
        strategy
    ]
    evaluations = [
        _score_criterion(
            feature_row,
            criterion,
        )
        for criterion in strategy_map[
            "criteria"
        ]
    ]
    layer_scores: Counter[str] = Counter()

    for evaluation in evaluations:
        layer_scores[
            evaluation["layer"]
        ] += float(
            evaluation["score"]
        )

    execution = _execution_evaluation(
        feature_row,
        strategy_map,
    )
    economic_score = sum(
        float(value)
        for value
        in layer_scores.values()
    )

    if not execution[
        "execution_feasible"
    ]:
        status = "blocked"
    elif economic_score >= 2.0:
        status = "favored"
    elif economic_score >= 0.0:
        status = "allowed"
    else:
        status = "discouraged"

    classification_counts = Counter(
        item["classification"]
        for item in evaluations
    )

    return {
        "artifact_type": (
            "signalforge_feature_native_strategy_map_evaluation"
        ),
        "schema_version": (
            FEATURE_NATIVE_STRATEGY_MAP_SCHEMA_VERSION
        ),
        "strategy": strategy,
        "strategy_family": (
            strategy_map[
                "strategy_family"
            ]
        ),
        "strategy_structure": (
            strategy_map[
                "strategy_structure"
            ]
        ),
        "strategy_direction": (
            strategy_map[
                "strategy_direction"
            ]
        ),
        "premium_profile": (
            strategy_map[
                "premium_profile"
            ]
        ),
        "defined_risk": bool(
            strategy_map["defined_risk"]
        ),
        "candidate_rank": (
            strategy_map[
                "candidate_rank"
            ]
        ),
        "allowed_holding_period_days": (
            list(
                strategy_map[
                    "allowed_holding_period_days"
                ]
            )
        ),
        "holding_period_policy": dict(
            strategy_map.get(
                "holding_period_policy",
                {
                    "mode": "fixed",
                    "exit_buffer_days": 1,
                },
            )
        ),
        "strategy_map_status": status,
        "is_trainable_candidate": bool(
            execution[
                "execution_feasible"
            ]
        ),
        "asset_thesis_score": (
            layer_scores[
                "asset_thesis"
            ]
        ),
        "option_structure_score": (
            layer_scores[
                "option_structure"
            ]
        ),
        "regime_context_score": (
            layer_scores[
                "regime_context"
            ]
        ),
        "economic_map_score": (
            economic_score
        ),
        "execution": execution,
        "classification_counts": dict(
            sorted(
                classification_counts.items()
            )
        ),
        "feature_evaluations": (
            evaluations
        ),
    }
