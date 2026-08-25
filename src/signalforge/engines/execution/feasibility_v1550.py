from __future__ import annotations

"""Execution feasibility engine v1.5.50.

Execution is evidence, not an eligibility gate.

The engine models the current quoted entry state for a mechanically constructed
candidate. It deliberately does NOT:
- remove wide-spread candidates
- remove zero-bid candidates
- require open interest or volume
- require positive Expectancy
- rank candidates
- choose a strategy family

Default entry fill model:
    long option  -> ask
    short option -> bid

This is a conservative quoted-touch model, expressed in option premium points.
No contract-multiplier assumption is introduced here.
"""

from dataclasses import dataclass
from math import isfinite
from typing import Any, Mapping, Sequence

ENGINE_ID = "signalforge_execution_feasibility_v1550"
ENGINE_VERSION = "1.5.50"


@dataclass(frozen=True)
class ExecutionQuote:
    contract_id: str
    symbol: str
    expiration: str
    strike: float
    option_type: str
    bid: float | None
    ask: float | None
    open_interest: float | None = None
    volume: float | None = None
    delta: float | None = None
    implied_volatility: float | None = None
    dte: int | None = None


def _finite_nonnegative(value: float | None) -> bool:
    return (
        value is not None
        and isfinite(float(value))
        and float(value) >= 0.0
    )


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
    except Exception:
        return None
    return x if isfinite(x) else None


class QuotedTouchExecutionFeasibilityEngine:
    """Attach quote-native entry execution evidence without filtering."""

    def __init__(self, quote_lookup: Mapping[str, ExecutionQuote]):
        self.quote_lookup = quote_lookup

    def evaluate(self, candidate: Any) -> dict[str, Any]:
        leg_rows = []

        all_quotes_resolved = True
        all_bid_ask_present = True
        all_markets_sane = True
        all_touch_fills_available = True

        touch_net_debit = 0.0
        midpoint_net_debit = 0.0
        quoted_spread_sum = 0.0
        half_spread_cost = 0.0
        gross_mid_premium = 0.0

        relative_spreads = []
        weighted_relative_numer = 0.0
        weighted_relative_denom = 0.0

        oi_values = []
        volume_values = []
        oi_present = 0
        volume_present = 0
        zero_bid_legs = 0
        crossed_market_legs = 0
        locked_market_legs = 0
        missing_bid_legs = 0
        missing_ask_legs = 0

        for leg in candidate.legs:
            quote = self.quote_lookup.get(leg.contract_id)
            if quote is None:
                all_quotes_resolved = False
                all_bid_ask_present = False
                all_markets_sane = False
                all_touch_fills_available = False
                leg_rows.append({
                    "contract_id": leg.contract_id,
                    "side": leg.side,
                    "quantity": int(leg.quantity),
                    "quote_resolved": False,
                    "bid": None,
                    "ask": None,
                    "mid": None,
                    "spread": None,
                    "relative_spread": None,
                    "touch_fill": None,
                    "touch_fill_vs_mid": None,
                    "market_sane": False,
                    "zero_bid": None,
                    "open_interest": None,
                    "volume": None,
                })
                continue

            bid = _safe_float(quote.bid)
            ask = _safe_float(quote.ask)
            bid_present = _finite_nonnegative(bid)
            ask_present = _finite_nonnegative(ask)

            if not bid_present:
                missing_bid_legs += 1
            if not ask_present:
                missing_ask_legs += 1

            bid_ask_present = bid_present and ask_present
            all_bid_ask_present = all_bid_ask_present and bid_ask_present

            crossed = bool(
                bid_ask_present and float(ask) < float(bid)
            )
            locked = bool(
                bid_ask_present and float(ask) == float(bid)
            )
            market_sane = bool(
                bid_ask_present and not crossed
            )
            all_markets_sane = all_markets_sane and market_sane
            crossed_market_legs += int(crossed)
            locked_market_legs += int(locked)

            zero_bid = bool(bid_present and float(bid) == 0.0)
            zero_bid_legs += int(zero_bid)

            if bid_ask_present:
                mid = (float(bid) + float(ask)) / 2.0
                spread = float(ask) - float(bid)
                relative_spread = (
                    spread / mid if mid > 0.0 and spread >= 0.0 else None
                )
            else:
                mid = None
                spread = None
                relative_spread = None

            qty = int(leg.quantity)
            if qty <= 0:
                raise ValueError(
                    f"Execution leg quantity must be positive: {leg.contract_id}"
                )

            side = str(leg.side).lower()
            if side == "long":
                touch_fill = float(ask) if ask_present else None
                sign = 1.0
            elif side == "short":
                touch_fill = float(bid) if bid_present else None
                sign = -1.0
            else:
                raise ValueError(
                    f"Unsupported Construction leg side={leg.side!r}"
                )

            if touch_fill is None:
                all_touch_fills_available = False

            touch_fill_vs_mid = (
                abs(float(touch_fill) - float(mid))
                if touch_fill is not None and mid is not None
                else None
            )

            if touch_fill is not None:
                touch_net_debit += sign * qty * float(touch_fill)
            if mid is not None:
                midpoint_net_debit += sign * qty * float(mid)
                gross_mid_premium += qty * abs(float(mid))
            if spread is not None and spread >= 0.0:
                quoted_spread_sum += qty * float(spread)
                half_spread_cost += qty * float(spread) / 2.0
            if relative_spread is not None:
                relative_spreads.append(float(relative_spread))
                weight = qty * max(abs(float(mid)), 1e-12)
                weighted_relative_numer += weight * float(relative_spread)
                weighted_relative_denom += weight

            oi = _safe_float(quote.open_interest)
            volume = _safe_float(quote.volume)
            if oi is not None:
                oi_present += 1
                oi_values.append(oi)
            if volume is not None:
                volume_present += 1
                volume_values.append(volume)

            leg_rows.append({
                "contract_id": leg.contract_id,
                "side": leg.side,
                "quantity": qty,
                "quote_resolved": True,
                "bid": bid,
                "ask": ask,
                "mid": mid,
                "spread": spread,
                "relative_spread": relative_spread,
                "touch_fill": touch_fill,
                "touch_fill_vs_mid": touch_fill_vs_mid,
                "market_sane": market_sane,
                "crossed_market": crossed,
                "locked_market": locked,
                "zero_bid": zero_bid,
                "open_interest": oi,
                "volume": volume,
                "delta": _safe_float(quote.delta),
                "implied_volatility": _safe_float(quote.implied_volatility),
                "dte": quote.dte,
            })

        leg_count = len(candidate.legs)
        if len(leg_rows) != leg_count:
            raise RuntimeError("Execution leg-row count mismatch.")

        if not all_touch_fills_available:
            touch_net_debit_out = None
        else:
            touch_net_debit_out = touch_net_debit

        if not all_bid_ask_present:
            midpoint_net_debit_out = None
            quoted_spread_sum_out = None
            half_spread_cost_out = None
            gross_mid_premium_out = None
        else:
            midpoint_net_debit_out = midpoint_net_debit
            quoted_spread_sum_out = quoted_spread_sum
            half_spread_cost_out = half_spread_cost
            gross_mid_premium_out = gross_mid_premium

        execution_cost_fraction_gross_mid = (
            half_spread_cost / gross_mid_premium
            if (
                all_bid_ask_present
                and gross_mid_premium > 0.0
                and half_spread_cost >= 0.0
            )
            else None
        )

        worst_relative_spread = (
            max(relative_spreads) if relative_spreads else None
        )
        mean_relative_spread = (
            sum(relative_spreads) / len(relative_spreads)
            if relative_spreads else None
        )
        weighted_relative_spread = (
            weighted_relative_numer / weighted_relative_denom
            if weighted_relative_denom > 0.0
            else None
        )

        executable_at_quoted_touch = bool(
            all_quotes_resolved
            and all_touch_fills_available
            and all_markets_sane
        )

        if not all_quotes_resolved:
            market_state = "unresolved_contract_quote"
        elif not all_bid_ask_present:
            market_state = "incomplete_bid_ask"
        elif not all_markets_sane:
            market_state = "crossed_or_invalid_market"
        elif zero_bid_legs:
            market_state = "quoted_zero_bid_present"
        else:
            market_state = "quoted_touch_available"

        return {
            "market_state": market_state,
            "leg_count": leg_count,
            "all_contract_quotes_resolved": all_quotes_resolved,
            "all_bid_ask_present": all_bid_ask_present,
            "all_markets_sane": all_markets_sane,
            "touch_fills_available": all_touch_fills_available,
            "executable_at_quoted_touch": executable_at_quoted_touch,
            "touch_net_debit": touch_net_debit_out,
            "midpoint_net_debit": midpoint_net_debit_out,
            "quoted_spread_sum": quoted_spread_sum_out,
            "half_spread_cost": half_spread_cost_out,
            "gross_mid_premium": gross_mid_premium_out,
            "execution_cost_fraction_gross_mid": execution_cost_fraction_gross_mid,
            "worst_leg_relative_spread": worst_relative_spread,
            "mean_leg_relative_spread": mean_relative_spread,
            "mid_weighted_relative_spread": weighted_relative_spread,
            "open_interest_coverage_fraction": (
                oi_present / leg_count if leg_count else 0.0
            ),
            "volume_coverage_fraction": (
                volume_present / leg_count if leg_count else 0.0
            ),
            "minimum_leg_open_interest": min(oi_values) if oi_values else None,
            "total_leg_open_interest": sum(oi_values) if oi_values else None,
            "minimum_leg_volume": min(volume_values) if volume_values else None,
            "total_leg_volume": sum(volume_values) if volume_values else None,
            "zero_bid_leg_count": zero_bid_legs,
            "crossed_market_leg_count": crossed_market_legs,
            "locked_market_leg_count": locked_market_legs,
            "missing_bid_leg_count": missing_bid_legs,
            "missing_ask_leg_count": missing_ask_legs,
            "legs": leg_rows,
            "provenance": {
                "engine_id": ENGINE_ID,
                "engine_version": ENGINE_VERSION,
                "entry_fill_model": "long_at_ask_short_at_bid",
                "premium_units": "option_premium_points",
                "contract_multiplier_assumed": False,
                "liquidity_threshold_used": False,
                "execution_filter_used": False,
                "candidate_removed": False,
            },
        }
