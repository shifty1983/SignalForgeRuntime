from __future__ import annotations

"""Production theoretical Pareto candidate-retention engine.

Accepted policy:
- grain: symbol x decision-date x Forecast horizon
- objectives:
    maximize expected_pnl
    maximize p05_pnl
    maximize probability_profit
- retain every non-dominated candidate
- drop every dominated candidate
- no front cap
- no scalar score
- no within-front ranking
- no cross-symbol or cross-horizon dominance
"""

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np


ENGINE_VERSION = "1.0.0"
POLICY_NAME = "symbol_horizon_lean_robust_3d_nondominated_retention"
OBJECTIVE_BASIS_NAME = "LEAN_ROBUST_3D"
OBJECTIVE_METRICS = (
    "expected_pnl",
    "p05_pnl",
    "probability_profit",
)


@dataclass(frozen=True)
class ParetoCandidate:
    candidate_key: str
    symbol: str
    horizon_days: int
    operator_id: str
    expected_pnl: float
    p05_pnl: float
    probability_profit: float


@dataclass(frozen=True)
class ParetoRetentionDecision:
    candidate_key: str
    symbol: str
    horizon_days: int
    operator_id: str
    expected_pnl: float
    p05_pnl: float
    probability_profit: float
    pareto_retained: bool
    pareto_dominated: bool
    dominating_candidate_count: int


@dataclass(frozen=True)
class ParetoCohortResult:
    symbol: str
    horizon_days: int
    candidate_count: int
    retained_count: int
    dominated_count: int
    operator_coverage_count: int
    retained_operators: tuple[str, ...]
    decisions: tuple[ParetoRetentionDecision, ...]


def _finite_float(name: str, value: object) -> float:
    import math

    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite real number")
    try:
        out = float(value)
    except Exception as exc:
        raise ValueError(f"{name} must be a finite real number") from exc
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def retain_nondominated(
    candidates: Sequence[ParetoCandidate] | Iterable[ParetoCandidate],
) -> ParetoCohortResult:
    rows = tuple(candidates)
    if not rows:
        raise ValueError("Pareto cohort must contain at least one candidate")

    symbol = str(rows[0].symbol)
    horizon = int(rows[0].horizon_days)

    seen = set()
    for row in rows:
        if str(row.symbol) != symbol:
            raise ValueError("cross-symbol Pareto cohort is prohibited")
        if int(row.horizon_days) != horizon:
            raise ValueError("cross-horizon Pareto cohort is prohibited")
        key = str(row.candidate_key)
        if key in seen:
            raise ValueError(f"duplicate candidate key in cohort: {key}")
        seen.add(key)

    # Canonical candidate ordering makes serialized decisions deterministic
    # without affecting Pareto membership.
    rows = tuple(sorted(rows, key=lambda x: str(x.candidate_key)))

    values = np.asarray(
        [
            [
                _finite_float("expected_pnl", row.expected_pnl),
                _finite_float("p05_pnl", row.p05_pnl),
                _finite_float("probability_profit", row.probability_profit),
            ]
            for row in rows
        ],
        dtype=float,
    )

    # dominance[i, j] == True iff candidate i dominates candidate j:
    # i >= j on all objectives and i > j on at least one.
    ge_all = (values[:, None, :] >= values[None, :, :]).all(axis=2)
    gt_any = (values[:, None, :] > values[None, :, :]).any(axis=2)
    dominance = ge_all & gt_any

    dominating_counts = dominance.sum(axis=0).astype(int)
    retained_mask = dominating_counts == 0

    decisions = []
    retained_operators = set()

    for idx, row in enumerate(rows):
        retained = bool(retained_mask[idx])
        if retained:
            retained_operators.add(str(row.operator_id))
        decisions.append(
            ParetoRetentionDecision(
                candidate_key=str(row.candidate_key),
                symbol=symbol,
                horizon_days=horizon,
                operator_id=str(row.operator_id),
                expected_pnl=float(values[idx, 0]),
                p05_pnl=float(values[idx, 1]),
                probability_profit=float(values[idx, 2]),
                pareto_retained=retained,
                pareto_dominated=not retained,
                dominating_candidate_count=int(dominating_counts[idx]),
            )
        )

    retained_count = int(retained_mask.sum())

    return ParetoCohortResult(
        symbol=symbol,
        horizon_days=horizon,
        candidate_count=len(rows),
        retained_count=retained_count,
        dominated_count=len(rows) - retained_count,
        operator_coverage_count=len(retained_operators),
        retained_operators=tuple(sorted(retained_operators)),
        decisions=tuple(decisions),
    )
