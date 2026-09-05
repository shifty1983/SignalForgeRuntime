from __future__ import annotations

from dataclasses import asdict, dataclass
from math import exp, isfinite, log
from typing import Any, Iterable

ENGINE_ID = "signalforge_forecast_conditioned_scenario_model_v100"
ENGINE_VERSION = "1.0.0"

PROB_TOL = 1e-10
MEAN_TOL = 1e-10


@dataclass(frozen=True)
class ForecastScenarioInput:
    symbol: str
    horizon_days: int

    probability_up: float
    expected_return: float
    expected_absolute_move: float

    realized_volatility: float
    implied_volatility_change: float
    iv_realized_spread: float
    skew_forecast: float | None
    term_structure_forecast: float

    upside_tail: float
    downside_tail: float
    drawdown_before_upside: float


@dataclass(frozen=True)
class ScenarioNode:
    scenario_id: str
    terminal_return: float
    probability: float
    sign: str
    rank_within_sign: int


@dataclass(frozen=True)
class ScenarioPathPoint:
    scenario_id: str
    days_forward: int
    fraction_of_horizon: float
    underlying_return: float
    underlying_multiplier: float

    iv_level_change: float
    skew_coordinate: float
    term_structure_coordinate: float

    realized_volatility_descriptor: float
    iv_realized_spread_descriptor: float


@dataclass(frozen=True)
class ScenarioDistribution:
    engine_id: str
    engine_version: str
    symbol: str
    horizon_days: int

    support_policy: dict[str, Any]
    probability_policy: dict[str, Any]
    path_policy: dict[str, Any]
    surface_coordinate_policy: dict[str, Any]

    nodes: tuple[ScenarioNode, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _validate_input(inp: ForecastScenarioInput) -> None:
    vals = (
        inp.probability_up,
        inp.expected_return,
        inp.expected_absolute_move,
        inp.realized_volatility,
        inp.implied_volatility_change,
        inp.iv_realized_spread,
        inp.skew_forecast if inp.skew_forecast is not None else 0.0,
        inp.term_structure_forecast,
        inp.upside_tail,
        inp.downside_tail,
        inp.drawdown_before_upside,
    )
    if not all(isfinite(float(x)) for x in vals):
        raise ValueError("all Forecast scenario inputs must be finite")
    if not (0.0 <= inp.probability_up <= 1.0):
        raise ValueError("probability_up must be in [0,1]")
    if inp.horizon_days <= 0:
        raise ValueError("horizon_days must be positive")
    if inp.expected_absolute_move < 0:
        raise ValueError("expected_absolute_move must be nonnegative")
    if inp.realized_volatility < 0:
        raise ValueError("realized_volatility must be nonnegative")
    if inp.upside_tail < 0:
        raise ValueError("upside_tail must be nonnegative")
    if inp.downside_tail > 0:
        raise ValueError("downside_tail must be nonpositive")
    if inp.drawdown_before_upside > 0:
        raise ValueError("drawdown_before_upside must be nonpositive")


def _support(inp: ForecastScenarioInput) -> tuple[list[float], list[float], dict[str, Any]]:
    """
    Build support geometry without asserting expected_absolute_move is E[|R|].

    It is used only as a scale/geometry descriptor.

    The outer support on each side is the maximum magnitude implied by:
      - expected_absolute_move
      - the corresponding tail forecast
      - expected_return if it lies on that side
      - a small numerical floor

    Three support points are then placed per side:
      15%, 50%, 100% of the side extent.

    This yields a six-node discrete support with both positive and negative
    states while preserving the producer-native semantic separation.
    """
    eps = 1e-6

    pos_extent = max(
        eps,
        float(inp.expected_absolute_move),
        float(inp.upside_tail),
        float(inp.expected_return) if inp.expected_return > 0 else 0.0,
    )
    neg_extent = max(
        eps,
        float(inp.expected_absolute_move),
        abs(float(inp.downside_tail)),
        abs(float(inp.expected_return)) if inp.expected_return < 0 else 0.0,
        abs(float(inp.drawdown_before_upside)),
    )

    positive = [
        0.15 * pos_extent,
        0.50 * pos_extent,
        1.00 * pos_extent,
    ]
    negative = [
        -1.00 * neg_extent,
        -0.50 * neg_extent,
        -0.15 * neg_extent,
    ]

    return negative, positive, {
        "positive_extent": pos_extent,
        "negative_extent": neg_extent,
        "positive_support": positive,
        "negative_support": negative,
        "expected_absolute_move_role": "support_geometry_only_not_E_abs_return",
        "tail_role": "outer_support_geometry",
        "drawdown_role": "negative_extent_and_positive_path_anchor",
    }


def _stable_conditional_mean(values: list[float], lam: float) -> tuple[float, list[float]]:
    scores = [lam * x for x in values]
    m = max(scores)
    ws = [exp(s - m) for s in scores]
    z = sum(ws)
    probs = [w / z for w in ws]
    mean = sum(p * x for p, x in zip(probs, values))
    return mean, probs


def _mean_for_lambda(
    negative: list[float],
    positive: list[float],
    p_up: float,
    lam: float,
) -> tuple[float, list[float], list[float]]:
    mean_n, pn = _stable_conditional_mean(negative, lam)
    mean_p, pp = _stable_conditional_mean(positive, lam)
    mean = (1.0 - p_up) * mean_n + p_up * mean_p
    return mean, pn, pp


def _solve_max_entropy_weights(
    negative: list[float],
    positive: list[float],
    *,
    p_up: float,
    target_mean: float,
) -> tuple[list[float], list[float], float]:
    """
    Maximum-entropy weights on fixed support subject to:

      P(R > 0) = p_up
      E[R]     = target_mean

    Within both positive and negative subsets, the max-entropy solution has a
    common exponential tilt exp(lambda * r). The positive/negative mass split
    is applied exactly after the conditional distributions are obtained.

    No expected-absolute-move moment constraint is imposed.
    """
    min_feasible = (
        (1.0 - p_up) * min(negative) + p_up * min(positive)
    )
    max_feasible = (
        (1.0 - p_up) * max(negative) + p_up * max(positive)
    )

    if p_up == 0.0:
        _, pn = _stable_conditional_mean(negative, 0.0)
        return pn, [0.0 for _ in positive], 0.0
    if p_up == 1.0:
        _, pp = _stable_conditional_mean(positive, 0.0)
        return [0.0 for _ in negative], pp, 0.0
    if target_mean < min_feasible - MEAN_TOL or target_mean > max_feasible + MEAN_TOL:
        # Forecast quantiles are authoritative observations; do not reject a
        # valid producer row because a consumer support geometry cannot fit its
        # mean. Use the neutral maximum-entropy (uniform tilt) geometry.
        _, pn = _stable_conditional_mean(negative, 0.0)
        _, pp = _stable_conditional_mean(positive, 0.0)
        return [(1.0 - p_up) * x for x in pn], [p_up * x for x in pp], 0.0


    lo = -1.0
    hi = 1.0

    def f(lam: float) -> float:
        mean, _, _ = _mean_for_lambda(
            negative, positive, p_up, lam
        )
        return mean - target_mean

    while f(lo) > 0.0 and abs(lo) < 1e8:
        lo *= 2.0
    while f(hi) < 0.0 and abs(hi) < 1e8:
        hi *= 2.0

    if f(lo) > 0.0 or f(hi) < 0.0:
        raise ValueError("failed to bracket maximum-entropy lambda")

    for _ in range(200):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if abs(fm) <= MEAN_TOL:
            lo = hi = mid
            break
        if fm < 0:
            lo = mid
        else:
            hi = mid

    lam = 0.5 * (lo + hi)
    mean, pn_cond, pp_cond = _mean_for_lambda(
        negative, positive, p_up, lam
    )

    if abs(mean - target_mean) > 1e-8:
        raise ValueError(
            f"max-entropy mean miss: got={mean} target={target_mean}"
        )

    pn = [(1.0 - p_up) * x for x in pn_cond]
    pp = [p_up * x for x in pp_cond]

    return pn, pp, lam


def build_distribution(inp: ForecastScenarioInput) -> ScenarioDistribution:
    _validate_input(inp)
    negative, positive, support_policy = _support(inp)

    # If the initial support cannot represent expected_return under the exact
    # directional mass split, expand only the necessary outer extent. This is
    # geometry repair, not a new Forecast semantic identity.
    for _ in range(20):
        min_feasible = (
            (1.0 - inp.probability_up) * min(negative)
            + inp.probability_up * min(positive)
        )
        max_feasible = (
            (1.0 - inp.probability_up) * max(negative)
            + inp.probability_up * max(positive)
        )

        if inp.expected_return > max_feasible + MEAN_TOL:
            positive = [x * 1.5 for x in positive]
            support_policy["positive_extent"] *= 1.5
            support_policy["positive_support"] = list(positive)
            support_policy["positive_extent_expanded_for_mean_feasibility"] = True
            continue

        if inp.expected_return < min_feasible - MEAN_TOL:
            negative = [x * 1.5 for x in negative]
            support_policy["negative_extent"] *= 1.5
            support_policy["negative_support"] = list(negative)
            support_policy["negative_extent_expanded_for_mean_feasibility"] = True
            continue

        break
    else:
        raise ValueError("could not make support feasible for expected_return")

    pn, pp, lam = _solve_max_entropy_weights(
        negative,
        positive,
        p_up=inp.probability_up,
        target_mean=inp.expected_return,
    )

    nodes: list[ScenarioNode] = []
    for idx, (r, p) in enumerate(zip(negative, pn), 1):
        nodes.append(
            ScenarioNode(
                scenario_id=f"down_{idx}",
                terminal_return=float(r),
                probability=float(p),
                sign="down",
                rank_within_sign=idx,
            )
        )
    for idx, (r, p) in enumerate(zip(positive, pp), 1):
        nodes.append(
            ScenarioNode(
                scenario_id=f"up_{idx}",
                terminal_return=float(r),
                probability=float(p),
                sign="up",
                rank_within_sign=idx,
            )
        )

    return ScenarioDistribution(
        engine_id=ENGINE_ID,
        engine_version=ENGINE_VERSION,
        symbol=inp.symbol,
        horizon_days=inp.horizon_days,
        support_policy=support_policy,
        probability_policy={
            "method": "maximum_entropy_exponential_tilt_on_fixed_support",
            "hard_constraints": [
                "sum(probability)=1",
                "P(terminal_return>0)=probability_up",
                "E[terminal_return]=expected_return",
            ],
            "not_constrained": [
                "E[abs(return)]",
                "Gaussian moments",
                "historical strategy expectancy",
            ],
            "lambda": lam,
        },
        path_policy={
            "negative_terminal_scenarios": "monotone_log_return_interpolation",
            "positive_terminal_scenarios": (
                "piecewise_log_return_path_through_scaled_drawdown_anchor"
            ),
            "drawdown_anchor_fraction_of_horizon": 0.35,
            "drawdown_scale": (
                "terminal_return / maximum_positive_support"
            ),
            "calibration_status": "architecture_canary_not_historical_path_calibration",
        },
        surface_coordinate_policy={
            "iv_level_change": "linear_time_fraction * implied_volatility_change",
            "skew_coordinate": "linear_time_fraction * skew_forecast",
            "term_structure_coordinate": "linear_time_fraction * term_structure_forecast",
            "realized_volatility": "carried_as_descriptor",
            "iv_realized_spread": "carried_as_descriptor",
            "contract_level_surface_binding": "deferred_to_structure_valuation",
        },
        nodes=tuple(nodes),
    )


def _log_interp_return(start_return: float, end_return: float, frac: float) -> float:
    if start_return <= -1.0 or end_return <= -1.0:
        raise ValueError("returns must remain greater than -1")
    a = log(1.0 + start_return)
    b = log(1.0 + end_return)
    return exp(a + frac * (b - a)) - 1.0


def path_point(
    inp: ForecastScenarioInput,
    dist: ScenarioDistribution,
    node: ScenarioNode,
    *,
    days_forward: int,
) -> ScenarioPathPoint:
    if days_forward < 0 or days_forward > inp.horizon_days:
        raise ValueError("days_forward must lie inside [0,horizon_days]")

    frac = days_forward / inp.horizon_days

    if days_forward == 0:
        ret = 0.0
    elif days_forward == inp.horizon_days:
        ret = node.terminal_return
    elif node.terminal_return <= 0:
        ret = _log_interp_return(
            0.0,
            node.terminal_return,
            frac,
        )
    else:
        draw_frac = float(
            dist.path_policy["drawdown_anchor_fraction_of_horizon"]
        )
        pos_max = max(
            n.terminal_return
            for n in dist.nodes
            if n.terminal_return > 0
        )
        severity = min(
            1.0,
            max(0.0, node.terminal_return / pos_max),
        )
        draw = max(
            -0.95,
            float(inp.drawdown_before_upside) * severity,
        )

        if frac <= draw_frac:
            local = frac / draw_frac if draw_frac > 0 else 1.0
            ret = _log_interp_return(0.0, draw, local)
        else:
            local = (frac - draw_frac) / (1.0 - draw_frac)
            ret = _log_interp_return(draw, node.terminal_return, local)

    if ret <= -1.0:
        raise ValueError("path produced nonpositive underlying multiplier")

    return ScenarioPathPoint(
        scenario_id=node.scenario_id,
        days_forward=days_forward,
        fraction_of_horizon=frac,
        underlying_return=ret,
        underlying_multiplier=1.0 + ret,
        iv_level_change=frac * inp.implied_volatility_change,
        skew_coordinate=frac * inp.skew_forecast,
        term_structure_coordinate=frac * inp.term_structure_forecast,
        realized_volatility_descriptor=inp.realized_volatility,
        iv_realized_spread_descriptor=inp.iv_realized_spread,
    )


def build_path(
    inp: ForecastScenarioInput,
    dist: ScenarioDistribution,
    node: ScenarioNode,
    *,
    event_days: Iterable[int],
) -> tuple[ScenarioPathPoint, ...]:
    days = sorted(set(int(x) for x in event_days))
    if not days or days[0] != 0:
        days = [0] + days
    if days[-1] != inp.horizon_days:
        days.append(inp.horizon_days)

    return tuple(
        path_point(
            inp,
            dist,
            node,
            days_forward=d,
        )
        for d in days
    )
