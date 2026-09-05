from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
from typing import Mapping, Sequence

SUPPORTED_HORIZONS = (5, 10, 20, 40, 60)

OPERATOR_PROFILE = {'bear_call_credit_spread': {'direction': -1.0, 'volatility': -0.75, 'magnitude': -0.25}, 'bear_put_debit_spread': {'direction': -1.0, 'volatility': 0.5, 'magnitude': 0.5}, 'bull_call_debit_spread': {'direction': 1.0, 'volatility': 0.5, 'magnitude': 0.5}, 'bull_put_credit_spread': {'direction': 1.0, 'volatility': -0.75, 'magnitude': -0.25}, 'call_calendar': {'direction': 0.25, 'volatility': 0.35, 'magnitude': 0.2}, 'long_call': {'direction': 1.0, 'volatility': 1.0, 'magnitude': 1.0}, 'long_put': {'direction': -1.0, 'volatility': 1.0, 'magnitude': 1.0}, 'long_straddle': {'direction': 0.0, 'volatility': 1.0, 'magnitude': 1.0}, 'long_strangle': {'direction': 0.0, 'volatility': 1.0, 'magnitude': 1.0}, 'put_calendar': {'direction': -0.25, 'volatility': 0.35, 'magnitude': 0.2}, 'call_diagonal': {'direction': 0.5, 'volatility': 0.25, 'magnitude': 0.35}, 'iron_butterfly': {'direction': 0.0, 'volatility': -1.0, 'magnitude': -0.5}, 'iron_condor': {'direction': 0.0, 'volatility': -1.0, 'magnitude': -0.75}, 'long_call_butterfly': {'direction': 0.5, 'volatility': 0.1, 'magnitude': 0.25}, 'long_put_butterfly': {'direction': -0.5, 'volatility': 0.1, 'magnitude': 0.25}, 'put_diagonal': {'direction': -0.5, 'volatility': 0.25, 'magnitude': 0.35}}

@dataclass(frozen=True)
class OpportunitySchedulingContext:
    symbol: str
    projection: tuple[Mapping[str, float], ...]
    fingerprint: str

def _canonical_sha(obj) -> str:
    return sha256(
        json.dumps(obj, separators=(",", ":"), sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

def validate_context(context: OpportunitySchedulingContext) -> None:
    projection = list(context.projection)
    if len(projection) != 5:
        raise ValueError("Opportunity scheduling context must contain exactly five horizons")
    horizons = tuple(int(row["horizon"]) for row in projection)
    if horizons != SUPPORTED_HORIZONS:
        raise ValueError(f"Unexpected Opportunity horizons: {horizons!r}")
    for row in projection:
        if str(row.get("symbol", "")).upper() != str(context.symbol).upper():
            raise ValueError("Opportunity scheduling context symbol mismatch")
        for field in ("directionality", "magnitude", "volatility_edge"):
            value = float(row[field])
            if not math.isfinite(value):
                raise ValueError(f"Non-finite Opportunity scheduling field: {field}")
    actual = _canonical_sha(projection)
    if actual != context.fingerprint:
        raise ValueError("Opportunity scheduling context fingerprint mismatch")

def operator_priority_scores(context: OpportunitySchedulingContext) -> dict[str, float]:
    validate_context(context)
    scores: dict[str, float] = {}
    for operator_id, profile in OPERATOR_PROFILE.items():
        horizon_scores = []
        for row in context.projection:
            horizon_scores.append(
                2.0 * float(row["directionality"]) * float(profile["direction"])
                + 1.5 * float(row["volatility_edge"]) * float(profile["volatility"])
                + 0.5 * float(row["magnitude"]) * float(profile["magnitude"])
            )
        scores[operator_id] = sum(horizon_scores) / len(horizon_scores)
    return scores

def schedule_operator_ids(
    operator_ids: Sequence[str],
    context: OpportunitySchedulingContext | None,
) -> tuple[str, ...]:
    original = tuple(str(x) for x in operator_ids)
    if context is None:
        return original

    scores = operator_priority_scores(context)
    indexed = list(enumerate(original))
    scheduled = sorted(
        indexed,
        key=lambda item: (
            -scores.get(item[1].lower(), float("-inf")),
            item[0],
        ),
    )
    result = tuple(x for _, x in scheduled)

    if len(result) != len(original) or sorted(result) != sorted(original):
        raise RuntimeError("Opportunity scheduler violated permutation-only contract")
    return result
