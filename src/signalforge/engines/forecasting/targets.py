from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ForecastTargetDefinition:
    """Definition of one strategy-independent forward target."""

    name: str
    description: str
    source_domain: str


DEFAULT_FORECAST_TARGETS = (
    ForecastTargetDefinition(
        "forward_return",
        "Underlying total/simple return over the forecast horizon.",
        "market_price",
    ),
    ForecastTargetDefinition(
        "forward_absolute_move",
        "Absolute underlying return/move over the forecast horizon.",
        "market_price",
    ),
    ForecastTargetDefinition(
        "forward_realized_volatility",
        "Realized underlying volatility over the forward horizon.",
        "market_price",
    ),
    ForecastTargetDefinition(
        "forward_implied_volatility_change",
        "Change in comparable implied volatility over the forward horizon.",
        "option_market",
    ),
    ForecastTargetDefinition(
        "forward_iv_realized_spread",
        "Forward implied-versus-realized volatility spread.",
        "market_price+option_market",
    ),
    ForecastTargetDefinition(
        "forward_skew",
        "Forward option skew state/value.",
        "option_market",
    ),
    ForecastTargetDefinition(
        "forward_term_structure",
        "Forward option volatility term-structure state/value.",
        "option_market",
    ),
    ForecastTargetDefinition(
        "forward_drawdown_before_upside",
        "Adverse excursion/drawdown before subsequent upside within the horizon.",
        "market_price_path",
    ),
)
