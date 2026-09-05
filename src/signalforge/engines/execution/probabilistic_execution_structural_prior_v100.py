from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from typing import Any, Iterable, Mapping, Sequence

MODEL_ID = "signalforge_probabilistic_execution_structural_prior_v100"
MODEL_VERSION = "1.0.0"
MODEL_CLASS = "STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED"

# These are explicit PRIOR coefficients. They are deliberately centralized,
# versioned, and replaceable by later paper/live calibration.
DEFAULT_PRIOR = {
    "spread_weight": 1.00,
    "volume_weight": 0.45,
    "open_interest_weight": 0.35,
    "capacity_pressure_weight": 1.25,
    "probability_floor": 0.02,
    "probability_ceiling": 0.98,
    "marketable_base_fill_probability": 0.995,
    "marketable_capacity_decay": 0.75,
    "marketable_probability_floor": 0.50,
    "marketable_probability_ceiling": 0.999,
    "residual_slippage_spread_fraction": 0.25,
    "legging_unwind_half_spread_fraction": 0.50,
}


def _finite(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_missing_or_nonfinite")
    try:
        x = float(value)
    except Exception as exc:
        raise ValueError(f"{field}_missing_or_nonfinite") from exc
    if not math.isfinite(x):
        raise ValueError(f"{field}_missing_or_nonfinite")
    return x


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def robust_z(value: float, median: float, scale: float) -> float:
    if not math.isfinite(scale) or scale <= 0:
        return 0.0
    return (value - median) / scale


@dataclass(frozen=True)
class ReferenceSurface:
    relative_spread_median: float
    relative_spread_scale: float
    log_volume_median: float
    log_volume_scale: float
    log_open_interest_median: float
    log_open_interest_scale: float


@dataclass(frozen=True)
class LegExecutionPrior:
    p_midpoint_fill: float
    p_marketable_fill_if_crossed: float
    p_total_fill_two_stage: float
    p_no_fill_two_stage: float
    expected_entry_slippage_per_unit: float
    expected_entry_slippage_total: float
    residual_slippage_tail_per_unit: float
    capacity_pressure: float
    capacity_score: float
    soft_capacity_proxy_structure_units: float
    relative_spread: float
    half_spread_marketable_cost_per_unit: float


def leg_execution_prior(
    *,
    bid: Any,
    ask: Any,
    mid: Any,
    volume: Any,
    open_interest: Any,
    structure_leg_quantity: Any,
    allocated_structure_quantity: Any = 1.0,
    reference: ReferenceSurface,
    prior: Mapping[str, float] | None = None,
) -> LegExecutionPrior:
    p = dict(DEFAULT_PRIOR)
    if prior:
        p.update(prior)

    bid_v = _finite(bid, "bid")
    ask_v = _finite(ask, "ask")
    mid_v = _finite(mid, "mid")
    volume_v = max(0.0, _finite(volume, "volume"))
    oi_v = max(0.0, _finite(open_interest, "open_interest"))
    ratio_qty = _finite(structure_leg_quantity, "structure_leg_quantity")
    structure_qty = _finite(
        allocated_structure_quantity, "allocated_structure_quantity"
    )

    if ratio_qty <= 0 or structure_qty <= 0:
        raise ValueError("quantities_must_be_positive")
    if ask_v < bid_v:
        raise ValueError("crossed_quote")
    if mid_v < bid_v - 1e-12 or mid_v > ask_v + 1e-12:
        raise ValueError("mid_outside_bid_ask")

    spread = ask_v - bid_v
    reference_price = mid_v if mid_v > 0 else max(ask_v, 1e-9)
    relative_spread = spread / reference_price

    log_volume = math.log1p(volume_v)
    log_oi = math.log1p(oi_v)
    spread_z = robust_z(
        relative_spread,
        reference.relative_spread_median,
        reference.relative_spread_scale,
    )
    volume_z = robust_z(
        log_volume,
        reference.log_volume_median,
        reference.log_volume_scale,
    )
    oi_z = robust_z(
        log_oi,
        reference.log_open_interest_median,
        reference.log_open_interest_scale,
    )

    leg_units = ratio_qty * structure_qty
    liquidity_proxy_units = math.sqrt((volume_v + 1.0) * (oi_v + 1.0))
    capacity_pressure = leg_units / max(liquidity_proxy_units, 1e-9)
    capacity_score = math.exp(
        -p["marketable_capacity_decay"] * capacity_pressure
    )
    soft_capacity_proxy_structure_units = (
        liquidity_proxy_units / ratio_qty
    )

    midpoint_logit = (
        -p["spread_weight"] * spread_z
        + p["volume_weight"] * volume_z
        + p["open_interest_weight"] * oi_z
        - p["capacity_pressure_weight"] * math.log1p(capacity_pressure)
    )
    p_mid = _clip(
        _sigmoid(midpoint_logit),
        p["probability_floor"],
        p["probability_ceiling"],
    )

    p_cross = _clip(
        p["marketable_base_fill_probability"]
        * math.exp(
            -p["marketable_capacity_decay"] * capacity_pressure
        ),
        p["marketable_probability_floor"],
        p["marketable_probability_ceiling"],
    )

    p_total = p_mid + (1.0 - p_mid) * p_cross
    p_total = _clip(p_total, 0.0, 1.0)

    # Midpoint-then-cross policy:
    # fill at midpoint has zero quote slippage from mid;
    # only the cross branch pays the half-spread.
    half_spread_cost = spread / 2.0
    cross_branch_probability = (1.0 - p_mid) * p_cross

    # Residual slippage tail is explicitly a structural prior. It grows with
    # quantity pressure and is zero in the zero-pressure limit.
    tail = (
        p["residual_slippage_spread_fraction"]
        * spread
        * (capacity_pressure / (1.0 + capacity_pressure))
    )

    expected_per_unit = (
        cross_branch_probability * half_spread_cost
        + p_total * tail
    )
    expected_total = expected_per_unit * leg_units

    return LegExecutionPrior(
        p_midpoint_fill=p_mid,
        p_marketable_fill_if_crossed=p_cross,
        p_total_fill_two_stage=p_total,
        p_no_fill_two_stage=1.0 - p_total,
        expected_entry_slippage_per_unit=expected_per_unit,
        expected_entry_slippage_total=expected_total,
        residual_slippage_tail_per_unit=tail,
        capacity_pressure=capacity_pressure,
        capacity_score=capacity_score,
        soft_capacity_proxy_structure_units=soft_capacity_proxy_structure_units,
        relative_spread=relative_spread,
        half_spread_marketable_cost_per_unit=half_spread_cost,
    )


def frechet_all_success_bounds(probabilities: Sequence[float]) -> tuple[float, float]:
    if not probabilities:
        raise ValueError("probabilities_required")
    ps = [_clip(float(x), 0.0, 1.0) for x in probabilities]
    lower = max(0.0, sum(ps) - (len(ps) - 1.0))
    upper = min(ps)
    return lower, upper


def structure_execution_prior(
    legs: Iterable[Mapping[str, Any]],
    *,
    reference: ReferenceSurface,
    allocated_structure_quantity: Any = 1.0,
    prior: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    p = dict(DEFAULT_PRIOR)
    if prior:
        p.update(prior)

    details = []
    leg_probabilities = []
    total_expected_entry_slippage = 0.0
    full_spread_unwind_proxy = 0.0
    capacity_scores = []
    soft_capacity_units = []

    for index, leg in enumerate(legs):
        result = leg_execution_prior(
            bid=leg["bid"],
            ask=leg["ask"],
            mid=leg["mid"],
            volume=leg["volume"],
            open_interest=leg["open_interest"],
            structure_leg_quantity=leg["structure_leg_quantity"],
            allocated_structure_quantity=allocated_structure_quantity,
            reference=reference,
            prior=p,
        )
        d = asdict(result)
        d["leg_index"] = index
        details.append(d)

        leg_probabilities.append(result.p_total_fill_two_stage)
        total_expected_entry_slippage += (
            result.expected_entry_slippage_total
        )
        leg_units = (
            float(leg["structure_leg_quantity"])
            * float(allocated_structure_quantity)
        )
        full_spread_unwind_proxy += (
            (float(leg["ask"]) - float(leg["bid"])) * leg_units
        )
        capacity_scores.append(result.capacity_score)
        soft_capacity_units.append(
            result.soft_capacity_proxy_structure_units
        )

    if not details:
        raise ValueError("legs_required")

    # Independence is explicitly a PRIOR central estimate, not asserted truth.
    p_full_independence = math.prod(leg_probabilities)
    p_none_independence = math.prod(
        1.0 - x for x in leg_probabilities
    )
    p_partial_independence = max(
        0.0,
        1.0 - p_full_independence - p_none_independence,
    )

    full_lower, full_upper = frechet_all_success_bounds(
        leg_probabilities
    )
    none_lower, none_upper = frechet_all_success_bounds(
        [1.0 - x for x in leg_probabilities]
    )
    partial_lower = max(0.0, 1.0 - full_upper - none_upper)
    partial_upper = min(1.0, 1.0 - full_lower - none_lower)

    expected_legging_cost = (
        p_partial_independence
        * p["legging_unwind_half_spread_fraction"]
        * full_spread_unwind_proxy
    )

    return {
        "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "model_class": MODEL_CLASS,
        "allocated_structure_quantity": float(
            allocated_structure_quantity
        ),
        "leg_count": len(details),
        "leg_priors": details,
        "structure_full_fill_probability_independence_prior": (
            p_full_independence
        ),
        "structure_full_fill_probability_frechet_lower": full_lower,
        "structure_full_fill_probability_frechet_upper": full_upper,
        "structure_no_fill_probability_independence_prior": (
            p_none_independence
        ),
        "structure_partial_fill_probability_independence_prior": (
            p_partial_independence
        ),
        "structure_partial_fill_probability_bound_lower": partial_lower,
        "structure_partial_fill_probability_bound_upper": partial_upper,
        "structure_capacity_score": min(capacity_scores),
        "soft_capacity_proxy_structure_units": min(soft_capacity_units),
        "expected_entry_slippage": total_expected_entry_slippage,
        "expected_legging_cost_proxy": expected_legging_cost,
        "legging_probability_prior": p_partial_independence,
        "full_spread_unwind_proxy": full_spread_unwind_proxy,
        "fill_dependence_central_assumption": "INDEPENDENCE_PRIOR",
        "fill_dependence_uncertainty": "FRECHET_BOUNDS_REPORTED",
        "capacity_interpretation": (
            "SOFT_LIQUIDITY_PRESSURE_PROXY_NOT_ORDER_BOOK_DEPTH"
        ),
        "paper_calibration_required": True,
        "live_calibration_required": True,
    }
