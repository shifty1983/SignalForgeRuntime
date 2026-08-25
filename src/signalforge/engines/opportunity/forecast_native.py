from __future__ import annotations

"""Forecast-native Opportunity engine.

This engine is intentionally descriptive rather than prescriptive.

It translates the authoritative State + Forecasting outputs into the existing
Opportunity contract without:
- choosing a strategy family;
- selecting an option structure;
- filtering on historical expectancy;
- applying positive/negative EV gates;
- introducing hard thresholds;
- producing a portfolio ranking score.

Construction and later layers remain responsible for expressing the opportunity.
"""

from math import isfinite
from typing import Any, Mapping

from signalforge.decision_architecture.contracts import (
    DecisionContext,
    ForecastBundle,
    MarketState,
    Opportunity,
)


ENGINE_ID = "signalforge_forecast_native_opportunity_v1519"
ENGINE_VERSION = "1.5.19"


def _finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if isfinite(result) else None


def _signed_probability(probability_up: Any) -> float | None:
    """Map probability-up from [0,1] to signed directionality [-1,1].

    This is a monotonic, threshold-free transform:
        0.0 -> -1.0
        0.5 ->  0.0
        1.0 -> +1.0
    """
    p = _finite(probability_up)
    if p is None:
        return None
    if p < 0.0 or p > 1.0:
        return None
    return (2.0 * p) - 1.0


def _volatility_edge(iv_realized_spread: Any) -> float | None:
    """Express forecast realized-minus-implied volatility opportunity.

    ForecastBundle.iv_realized_spread is preserved verbatim in `features`.
    Opportunity.volatility_edge uses the opposite sign so that:
        positive -> forecast realized volatility exceeds implied volatility
        negative -> implied volatility exceeds forecast realized volatility

    This is descriptive. It does not select long-vol or short-vol structures.
    """
    spread = _finite(iv_realized_spread)
    return None if spread is None else -spread


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


class ForecastNativeOpportunityEngine:
    """Characterize strategy-independent economic opportunity from State + Forecast."""

    engine_id = ENGINE_ID
    version = ENGINE_VERSION

    def characterize(
        self,
        context: DecisionContext,
        state: MarketState,
        forecasts: ForecastBundle,
    ) -> Opportunity:
        if forecasts.as_of != context.as_of:
            raise ValueError(
                "ForecastNativeOpportunityEngine requires forecasts.as_of == context.as_of"
            )
        if state.as_of != context.as_of:
            raise ValueError(
                "ForecastNativeOpportunityEngine requires state.as_of == context.as_of"
            )
        if forecasts.symbol != context.symbol:
            raise ValueError(
                "ForecastNativeOpportunityEngine requires forecasts.symbol == context.symbol"
            )
        if state.symbol != context.symbol:
            raise ValueError(
                "ForecastNativeOpportunityEngine requires state.symbol == context.symbol"
            )

        directionality = _signed_probability(forecasts.probability_up)
        magnitude = _finite(forecasts.expected_absolute_move)
        volatility_edge = _volatility_edge(forecasts.iv_realized_spread)

        # These Opportunity fields intentionally remain unset in v1.5.19 because
        # ForecastBundle does not provide a unique, assumption-free scalar mapping:
        #
        # convexity_preference:
        #   depends on how Construction values convex versus linear payoff geometry.
        #
        # timing_urgency:
        #   ForecastBundle.timing is preserved as structured evidence, but coercing it
        #   to one scalar would require an arbitrary policy.
        #
        # tail_asymmetry:
        #   downside_tail / upside_tail are preserved independently. Their sign/unit
        #   convention should be locked before collapsing them into one scalar.
        #
        # score:
        #   ranking belongs downstream; Opportunity characterization is not selection.
        features = {
            # Authoritative ForecastBundle scalar evidence.
            "forecast.expected_return": _finite(forecasts.expected_return),
            "forecast.probability_up": _finite(forecasts.probability_up),
            "forecast.expected_absolute_move": _finite(forecasts.expected_absolute_move),
            "forecast.realized_volatility": _finite(forecasts.realized_volatility),
            "forecast.implied_volatility_change": _finite(
                forecasts.implied_volatility_change
            ),
            "forecast.iv_realized_spread": _finite(forecasts.iv_realized_spread),
            "forecast.skew_forecast": _finite(forecasts.skew_forecast),
            "forecast.term_structure_forecast": _finite(
                forecasts.term_structure_forecast
            ),
            "forecast.downside_tail": _finite(forecasts.downside_tail),
            "forecast.upside_tail": _finite(forecasts.upside_tail),
            "forecast.drawdown_before_upside": _finite(
                forecasts.drawdown_before_upside
            ),

            # Structured Forecast evidence remains structured.
            "forecast.timing": forecasts.timing,
            "forecast.distribution": forecasts.distribution,
            "forecast.auxiliary": forecasts.auxiliary,

            # Preserve State as a separate evidence namespace.
            "state.features": _mapping(state.features),

            # Preserve source provenance for downstream auditability.
            "forecast.provenance": _mapping(forecasts.provenance),
            "state.provenance": _mapping(state.provenance),

            # Explicit formula metadata; downstream code never needs to guess.
            "opportunity.formulas": {
                "directionality": "2 * probability_up - 1",
                "magnitude": "expected_absolute_move",
                "volatility_edge": "-iv_realized_spread",
                "score": "unset",
                "convexity_preference": "unset",
                "timing_urgency": "unset",
                "tail_asymmetry": "unset",
            },
        }

        provenance = {
            "engine_id": ENGINE_ID,
            "engine_version": ENGINE_VERSION,
            "forecasting_authority": (
                "signalforge.engines.forecasting.calibrated_multi_target."
                "CalibratedMultiTargetForecastingEngine"
            ),
            "selection_logic": "none",
            "strategy_family_logic": "none",
            "historical_expectancy_filter": "none",
            "threshold_policy": "none",
        }

        return Opportunity(
            as_of=context.as_of,
            symbol=context.symbol,
            score=None,
            directionality=directionality,
            magnitude=magnitude,
            convexity_preference=None,
            volatility_edge=volatility_edge,
            timing_urgency=None,
            tail_asymmetry=None,
            features=features,
            provenance=provenance,
        )
