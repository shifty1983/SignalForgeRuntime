from __future__ import annotations

"""Strategy-family grammars for fresh rule-compliant Construction.

These definitions describe payoff geometry only.  They do not contain regime,
historical expectancy, winner, or opportunity-selection rules.
"""

from typing import Mapping

from .contracts_v1522 import FamilyCharacteristics, StructureFamilyDefinition


def _f(
    family_id: str,
    *,
    generator_id: str,
    direction: str,
    volatility: str,
    convexity: str,
    max_loss: str,
    legs: int,
    same_expiration: bool,
    same_strike: bool = False,
    description: str = "",
) -> StructureFamilyDefinition:
    return StructureFamilyDefinition(
        family_id=family_id,
        generator_id=generator_id,
        characteristics=FamilyCharacteristics(
            directional_bias=direction,
            volatility_bias=volatility,
            convexity_profile=convexity,
            max_loss_profile=max_loss,
            leg_count=legs,
            same_expiration_required=same_expiration,
            same_strike_required=same_strike,
        ),
        description=description,
    )


DEFAULT_FAMILY_REGISTRY: Mapping[str, StructureFamilyDefinition] = {
    "long_call": _f(
        "long_call", generator_id="single_long_call",
        direction="bullish", volatility="long", convexity="positive",
        max_loss="bounded", legs=1, same_expiration=False,
    ),
    "long_put": _f(
        "long_put", generator_id="single_long_put",
        direction="bearish", volatility="long", convexity="positive",
        max_loss="bounded", legs=1, same_expiration=False,
    ),
    "short_call": _f(
        "short_call", generator_id="single_short_call",
        direction="bearish", volatility="short", convexity="negative",
        max_loss="unbounded", legs=1, same_expiration=False,
    ),
    "short_put": _f(
        "short_put", generator_id="single_short_put",
        direction="bullish", volatility="short", convexity="negative",
        max_loss="large_bounded_to_zero", legs=1, same_expiration=False,
    ),
    "bull_call_debit_spread": _f(
        "bull_call_debit_spread", generator_id="call_vertical_long_low_short_high",
        direction="bullish", volatility="mixed", convexity="bounded_positive",
        max_loss="bounded", legs=2, same_expiration=True,
    ),
    "bear_call_credit_spread": _f(
        "bear_call_credit_spread", generator_id="call_vertical_short_low_long_high",
        direction="bearish", volatility="mixed", convexity="bounded_negative",
        max_loss="bounded", legs=2, same_expiration=True,
    ),
    "bear_put_debit_spread": _f(
        "bear_put_debit_spread", generator_id="put_vertical_short_low_long_high",
        direction="bearish", volatility="mixed", convexity="bounded_positive",
        max_loss="bounded", legs=2, same_expiration=True,
    ),
    "bull_put_credit_spread": _f(
        "bull_put_credit_spread", generator_id="put_vertical_long_low_short_high",
        direction="bullish", volatility="mixed", convexity="bounded_negative",
        max_loss="bounded", legs=2, same_expiration=True,
    ),
    "long_straddle": _f(
        "long_straddle", generator_id="same_expiry_same_strike_long_call_put",
        direction="neutral", volatility="long", convexity="positive",
        max_loss="bounded", legs=2, same_expiration=True, same_strike=True,
    ),
    "short_straddle": _f(
        "short_straddle", generator_id="same_expiry_same_strike_short_call_put",
        direction="neutral", volatility="short", convexity="negative",
        max_loss="unbounded", legs=2, same_expiration=True, same_strike=True,
    ),
    "long_strangle": _f(
        "long_strangle", generator_id="same_expiry_long_put_low_long_call_high",
        direction="neutral", volatility="long", convexity="positive",
        max_loss="bounded", legs=2, same_expiration=True,
    ),
    "short_strangle": _f(
        "short_strangle", generator_id="same_expiry_short_put_low_short_call_high",
        direction="neutral", volatility="short", convexity="negative",
        max_loss="unbounded", legs=2, same_expiration=True,
    ),
    "call_calendar": _f(
        "call_calendar", generator_id="same_strike_short_near_long_far_call",
        direction="neutral_to_directional", volatility="term_structure",
        convexity="time_spread", max_loss="bounded", legs=2,
        same_expiration=False, same_strike=True,
    ),
    "put_calendar": _f(
        "put_calendar", generator_id="same_strike_short_near_long_far_put",
        direction="neutral_to_directional", volatility="term_structure",
        convexity="time_spread", max_loss="bounded", legs=2,
        same_expiration=False, same_strike=True,
    ),
    "call_diagonal": _f(
        "call_diagonal", generator_id="different_strike_short_near_long_far_call",
        direction="directional", volatility="term_structure",
        convexity="time_spread", max_loss="bounded_or_path_dependent", legs=2,
        same_expiration=False,
    ),
    "put_diagonal": _f(
        "put_diagonal", generator_id="different_strike_short_near_long_far_put",
        direction="directional", volatility="term_structure",
        convexity="time_spread", max_loss="bounded_or_path_dependent", legs=2,
        same_expiration=False,
    ),
    "long_call_butterfly": _f(
        "long_call_butterfly", generator_id="same_expiry_call_butterfly_1_2_1",
        direction="targeted", volatility="short_center_long_wings",
        convexity="bounded_peak", max_loss="bounded", legs=4,
        same_expiration=True,
    ),
    "long_put_butterfly": _f(
        "long_put_butterfly", generator_id="same_expiry_put_butterfly_1_2_1",
        direction="targeted", volatility="short_center_long_wings",
        convexity="bounded_peak", max_loss="bounded", legs=4,
        same_expiration=True,
    ),
    "iron_condor": _f(
        "iron_condor", generator_id="same_expiry_put_credit_plus_call_credit",
        direction="neutral", volatility="short", convexity="bounded_negative",
        max_loss="bounded", legs=4, same_expiration=True,
    ),
    "iron_butterfly": _f(
        "iron_butterfly", generator_id="same_expiry_short_straddle_long_wings",
        direction="neutral", volatility="short", convexity="bounded_negative",
        max_loss="bounded", legs=4, same_expiration=True,
    ),
}


def family_registry() -> Mapping[str, StructureFamilyDefinition]:
    return dict(DEFAULT_FAMILY_REGISTRY)
