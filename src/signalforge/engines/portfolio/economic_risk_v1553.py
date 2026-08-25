from __future__ import annotations

"""Portfolio economic-risk basis v1.5.53.

This engine derives candidate-level payoff and exposure evidence from the
mechanical Construction legs plus the quote-native Execution attachment.

It does NOT:
- define broker/regulatory margin
- define position size
- select or reject a candidate
- assign capital
- create a portfolio score
- treat family names as risk truth

For same-expiry option structures, expiration P&L is mechanically exact given
the quoted-touch entry debit/credit.

For mixed-expiry structures, a single terminal-payoff max-loss calculation is
not economically exact. Those structures remain represented but are explicitly
marked path-dependent.
"""

from dataclasses import dataclass
from math import isfinite
from typing import Any, Iterable, Mapping, Sequence

ENGINE_ID = "signalforge_portfolio_economic_risk_v1553"
ENGINE_VERSION = "1.5.53"


def _side_sign(side: str) -> float:
    s = str(side).lower()
    if s == "long":
        return 1.0
    if s == "short":
        return -1.0
    raise ValueError(f"Unsupported leg side={side!r}")


def _option_type(value: str) -> str:
    v = str(value).lower()
    if v in ("call", "c"):
        return "call"
    if v in ("put", "p"):
        return "put"
    raise ValueError(f"Unsupported option_type={value!r}")


def _safe_float(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
    except Exception:
        return None
    return x if isfinite(x) else None


def _payoff_at(legs, spot: float) -> float:
    total = 0.0
    for leg in legs:
        sign = _side_sign(leg.side)
        qty = int(leg.quantity)
        strike = float(leg.strike)
        opt = _option_type(leg.option_type)
        if opt == "call":
            intrinsic = max(float(spot) - strike, 0.0)
        else:
            intrinsic = max(strike - float(spot), 0.0)
        total += sign * qty * intrinsic
    return total


def _slope_below_all_strikes(legs) -> float:
    # Calls are inactive near S=0; puts have d/dS max(K-S,0) = -1.
    slope = 0.0
    for leg in legs:
        if _option_type(leg.option_type) == "put":
            slope += -_side_sign(leg.side) * int(leg.quantity)
    return slope


def _slope_above_all_strikes(legs) -> float:
    # Puts are inactive; calls have d/dS max(S-K,0) = +1.
    slope = 0.0
    for leg in legs:
        if _option_type(leg.option_type) == "call":
            slope += _side_sign(leg.side) * int(leg.quantity)
    return slope


def _slope_jumps(legs):
    jumps = {}
    for leg in legs:
        strike = float(leg.strike)
        # Both long calls and long puts add +qty to slope when crossing K
        # left->right; short options add -qty.
        jumps[strike] = jumps.get(strike, 0.0) + (
            _side_sign(leg.side) * int(leg.quantity)
        )
    return jumps


def _convexity_class(jumps):
    vals = [float(v) for v in jumps.values() if abs(float(v)) > 1e-15]
    if not vals:
        return "linear_or_flat"
    if all(v >= 0 for v in vals):
        return "convex"
    if all(v <= 0 for v in vals):
        return "concave"
    return "mixed"


def _dedupe_sorted(values, tol=1e-10):
    out = []
    for value in sorted(values):
        if not out or abs(float(value) - float(out[-1])) > tol:
            out.append(float(value))
    return out


def _breakevens(legs, entry_net_debit):
    """Exact roots of same-expiry expiration P&L over S>=0."""
    strikes = sorted({float(leg.strike) for leg in legs})
    vertices = [0.0] + strikes

    def pnl(s):
        return _payoff_at(legs, s) - float(entry_net_debit)

    roots = []
    pvals = [pnl(x) for x in vertices]
    for x, y in zip(vertices, pvals):
        if abs(y) <= 1e-10:
            roots.append(x)

    for i in range(len(vertices) - 1):
        x0, x1 = vertices[i], vertices[i + 1]
        y0, y1 = pvals[i], pvals[i + 1]
        if y0 == y1:
            continue
        if (y0 < 0 < y1) or (y1 < 0 < y0):
            root = x0 + (0.0 - y0) * (x1 - x0) / (y1 - y0)
            if x0 <= root <= x1:
                roots.append(root)

    if strikes:
        x0 = strikes[-1]
    else:
        x0 = 0.0
    y0 = pnl(x0)
    tail_slope = _slope_above_all_strikes(legs)
    if abs(tail_slope) > 1e-15:
        root = x0 - y0 / tail_slope
        if root >= x0 - 1e-10:
            roots.append(root)

    return _dedupe_sorted(roots)


class PortfolioEconomicRiskEngine:
    """Derive economic payoff/risk evidence without selecting candidates."""

    def evaluate(self, candidate: Any, execution: Mapping[str, Any]) -> dict[str, Any]:
        legs = tuple(candidate.legs)
        expirations = tuple(sorted({str(leg.expiration) for leg in legs}))
        same_expiry = len(expirations) == 1

        net_delta = 0.0
        gross_abs_delta = 0.0
        delta_present = 0
        total_contract_quantity = 0
        long_quantity = 0
        short_quantity = 0
        dtes = []

        execution_legs = {
            row["contract_id"]: row
            for row in execution.get("legs", [])
        }

        for leg in legs:
            qty = int(leg.quantity)
            sign = _side_sign(leg.side)
            total_contract_quantity += qty
            if sign > 0:
                long_quantity += qty
            else:
                short_quantity += qty

            ex_leg = execution_legs.get(leg.contract_id)
            if ex_leg is not None:
                delta = _safe_float(ex_leg.get("delta"))
                if delta is not None:
                    delta_present += 1
                    net_delta += sign * qty * delta
                    gross_abs_delta += qty * abs(delta)
                dte = ex_leg.get("dte")
                try:
                    if dte is not None:
                        dtes.append(int(dte))
                except Exception:
                    pass

        jumps = _slope_jumps(legs)
        downside_slope = _slope_below_all_strikes(legs)
        upside_slope = _slope_above_all_strikes(legs)

        structural = {
            "same_expiry": same_expiry,
            "unique_expiration_count": len(expirations),
            "expirations": list(expirations),
            "total_contract_quantity": total_contract_quantity,
            "long_contract_quantity": long_quantity,
            "short_contract_quantity": short_quantity,
            "delta_coverage_fraction": (
                delta_present / len(legs) if legs else 0.0
            ),
            "net_delta_contract_units": (
                net_delta if delta_present == len(legs) else None
            ),
            "gross_abs_delta_contract_units": (
                gross_abs_delta if delta_present == len(legs) else None
            ),
            "minimum_leg_dte": min(dtes) if dtes else None,
            "maximum_leg_dte": max(dtes) if dtes else None,
            "downside_payoff_slope_near_zero": downside_slope,
            "upside_payoff_slope_at_infinity": upside_slope,
            "payoff_convexity_class": _convexity_class(jumps),
            "strike_slope_jumps": [
                {"strike": strike, "slope_jump": jumps[strike]}
                for strike in sorted(jumps)
            ],
        }

        entry_net_debit = _safe_float(execution.get("touch_net_debit"))
        entry_available = entry_net_debit is not None

        if not same_expiry:
            economic = {
                "risk_model_state": "mixed_expiry_path_dependent",
                "entry_touch_net_debit": entry_net_debit,
                "expiration_payoff_exact": False,
                "economic_max_loss": None,
                "economic_max_loss_unbounded": None,
                "economic_max_profit": None,
                "economic_max_profit_unbounded": None,
                "breakeven_underlying_prices": None,
                "broker_margin_requirement": None,
                "broker_margin_modelled": False,
            }
        elif not entry_available:
            economic = {
                "risk_model_state": "same_expiry_missing_touch_entry",
                "entry_touch_net_debit": None,
                "expiration_payoff_exact": True,
                "economic_max_loss": None,
                "economic_max_loss_unbounded": None,
                "economic_max_profit": None,
                "economic_max_profit_unbounded": None,
                "breakeven_underlying_prices": None,
                "broker_margin_requirement": None,
                "broker_margin_modelled": False,
            }
        else:
            strikes = sorted({float(leg.strike) for leg in legs})
            vertices = [0.0] + strikes
            pnl_vertices = [
                _payoff_at(legs, s) - entry_net_debit
                for s in vertices
            ]

            min_vertex = min(pnl_vertices)
            max_vertex = max(pnl_vertices)

            max_loss_unbounded = upside_slope < 0
            max_profit_unbounded = upside_slope > 0

            if max_loss_unbounded:
                economic_max_loss = None
            else:
                tail_pnl = pnl_vertices[-1] if pnl_vertices else -entry_net_debit
                min_pnl = min(min_vertex, tail_pnl)
                economic_max_loss = max(0.0, -min_pnl)

            if max_profit_unbounded:
                economic_max_profit = None
            else:
                tail_pnl = pnl_vertices[-1] if pnl_vertices else -entry_net_debit
                max_pnl = max(max_vertex, tail_pnl)
                economic_max_profit = max(0.0, max_pnl)

            economic = {
                "risk_model_state": "same_expiry_exact_expiration_payoff",
                "entry_touch_net_debit": entry_net_debit,
                "expiration_payoff_exact": True,
                "economic_max_loss": economic_max_loss,
                "economic_max_loss_unbounded": max_loss_unbounded,
                "economic_max_profit": economic_max_profit,
                "economic_max_profit_unbounded": max_profit_unbounded,
                "breakeven_underlying_prices": _breakevens(
                    legs, entry_net_debit
                ),
                "pnl_at_underlying_zero": (
                    _payoff_at(legs, 0.0) - entry_net_debit
                ),
                "broker_margin_requirement": None,
                "broker_margin_modelled": False,
            }

        return {
            "structural_exposure": structural,
            "economic_risk": economic,
            "provenance": {
                "engine_id": ENGINE_ID,
                "engine_version": ENGINE_VERSION,
                "candidate_removed": False,
                "position_size_defined": False,
                "portfolio_weight_defined": False,
                "broker_margin_modelled": False,
                "family_name_used_as_risk_truth": False,
            },
        }
