from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Any, Iterable

ENGINE_ID = "signalforge_forecast_conditioned_structure_valuation_v100"
ENGINE_VERSION = "1.0.0"
CONTRACT_MULTIPLIER = 100.0


def normalize_side(v: Any) -> str:
    raw = getattr(v, "value", v)
    s = str(raw).strip().lower()
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    if s in {"long", "buy"}:
        return "long"
    if s in {"short", "sell"}:
        return "short"
    raise ValueError(f"unsupported leg side: {v!r}")


def normalize_right(v: Any) -> str:
    raw = getattr(v, "value", v)
    s = str(raw).strip().lower()
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    if s in {"c", "call"}:
        return "call"
    if s in {"p", "put"}:
        return "put"
    raise ValueError(f"unsupported option right: {v!r}")


def signed_entry_cashflow(
    *,
    side: str,
    quantity: float,
    market_mark: float,
    multiplier: float = CONTRACT_MULTIPLIER,
) -> float:
    """
    Positive cashflow = cash received by the position.
    Negative cashflow = cash paid by the position.
    """
    s = normalize_side(side)
    if quantity <= 0 or not isfinite(quantity):
        raise ValueError("quantity must be positive finite")
    if market_mark < 0 or not isfinite(market_mark):
        raise ValueError("market_mark must be nonnegative finite")

    notion = quantity * market_mark * multiplier
    return -notion if s == "long" else notion


def signed_future_cashflow(
    *,
    side: str,
    quantity: float,
    exit_or_settlement_value: float,
    multiplier: float = CONTRACT_MULTIPLIER,
) -> float:
    """
    At future liquidation/settlement:
      long position receives value
      short position pays value
    """
    s = normalize_side(side)
    if quantity <= 0 or not isfinite(quantity):
        raise ValueError("quantity must be positive finite")
    if exit_or_settlement_value < 0 or not isfinite(exit_or_settlement_value):
        raise ValueError("future value must be nonnegative finite")

    notion = quantity * exit_or_settlement_value * multiplier
    return notion if s == "long" else -notion


@dataclass(frozen=True)
class LegScenarioValuation:
    contract_id: str
    side: str
    quantity: float
    disposition: str
    event_day: int
    event_underlying_price: float
    value_per_option: float
    signed_future_cashflow: float
    scenario_iv_used: float | None
    iv_level_change_applied: float | None
    skew_coordinate_carried: float | None
    term_structure_coordinate_carried: float | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class StructureScenarioValuation:
    family_id: str
    request_id: str
    scenario_id: str
    scenario_probability: float
    entry_cashflow: float
    future_cashflow: float
    pnl: float
    leg_results: tuple[LegScenarioValuation, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def weighted_quantile(
    values: Iterable[tuple[float, float]],
    q: float,
) -> float:
    if not (0.0 <= q <= 1.0):
        raise ValueError("q must lie in [0,1]")

    pairs = sorted(
        (float(v), float(p))
        for v, p in values
        if p > 0
    )
    if not pairs:
        raise ValueError("no positive-probability values")

    total = sum(p for _, p in pairs)
    target = q * total
    running = 0.0

    for v, p in pairs:
        running += p
        if running + 1e-15 >= target:
            return v
    return pairs[-1][0]


def aggregate_structure_metrics(
    scenario_values: Iterable[StructureScenarioValuation],
) -> dict[str, Any]:
    rows = list(scenario_values)
    if not rows:
        raise ValueError("no scenario valuations")

    prob_sum = sum(r.scenario_probability for r in rows)
    if abs(prob_sum - 1.0) > 1e-8:
        raise ValueError(f"scenario probabilities sum to {prob_sum}, not 1")

    expected_pnl = sum(
        r.scenario_probability * r.pnl
        for r in rows
    )
    p_profit = sum(
        r.scenario_probability
        for r in rows
        if r.pnl > 0
    )
    p_loss = sum(
        r.scenario_probability
        for r in rows
        if r.pnl < 0
    )
    p_flat = max(0.0, 1.0 - p_profit - p_loss)

    weighted = [(r.pnl, r.scenario_probability) for r in rows]

    return {
        "scenario_count": len(rows),
        "probability_sum": prob_sum,
        "expected_pnl": expected_pnl,
        "median_pnl": weighted_quantile(weighted, 0.50),
        "p05_pnl": weighted_quantile(weighted, 0.05),
        "p95_pnl": weighted_quantile(weighted, 0.95),
        "minimum_pnl": min(r.pnl for r in rows),
        "maximum_pnl": max(r.pnl for r in rows),
        "probability_profit": p_profit,
        "probability_loss": p_loss,
        "probability_flat": p_flat,
    }
