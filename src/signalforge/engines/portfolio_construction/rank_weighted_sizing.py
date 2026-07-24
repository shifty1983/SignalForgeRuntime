from __future__ import annotations

# _FEATURE_NATIVE_RANK_WEIGHTED_SIZING_V1

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Optional


SCHEMA_VERSION = "signalforge_feature_native_rank_weighted_sizing.v1"


@dataclass(frozen=True)
class RankSizingPolicy:
    policy_id: str
    method: str
    quartile_multipliers: tuple[float, float, float, float]
    continuous_floor: Optional[float] = None
    duration_factors: tuple[tuple[int, float], ...] = ()
    complexity_rank: int = 1

    def validate(self) -> None:
        if self.method not in {"quartile", "continuous"}:
            raise ValueError("method must be quartile or continuous")

        if len(self.quartile_multipliers) != 4:
            raise ValueError("quartile_multipliers must contain four values")

        if any(
            not 0.0 < value <= 1.0
            for value in self.quartile_multipliers
        ):
            raise ValueError("quartile multipliers must be in (0, 1]")

        if list(self.quartile_multipliers) != sorted(
            self.quartile_multipliers
        ):
            raise ValueError("quartile multipliers must be monotonic")

        if self.method == "continuous":
            if self.continuous_floor is None:
                raise ValueError("continuous policy requires a floor")

            if not 0.0 < self.continuous_floor <= 1.0:
                raise ValueError("continuous floor must be in (0, 1]")

        previous_horizon = 0

        for horizon, factor in self.duration_factors:
            if horizon <= previous_horizon:
                raise ValueError("duration horizons must be increasing")

            if not 0.0 < factor <= 1.0:
                raise ValueError("duration factors must be in (0, 1]")

            previous_horizon = horizon


EQUAL_RISK_CONTROL = RankSizingPolicy(
    policy_id="equal_risk_control",
    method="quartile",
    quartile_multipliers=(1.0, 1.0, 1.0, 1.0),
    complexity_rank=0,
)

GRADUAL_QUARTILE = RankSizingPolicy(
    policy_id="gradual_quartile_025_050_075_100",
    method="quartile",
    quartile_multipliers=(0.25, 0.50, 0.75, 1.00),
    complexity_rank=1,
)

MODERATE_QUARTILE = RankSizingPolicy(
    policy_id="moderate_quartile_050_075_100_100",
    method="quartile",
    quartile_multipliers=(0.50, 0.75, 1.00, 1.00),
    complexity_rank=1,
)

TOP_HEAVY_QUARTILE = RankSizingPolicy(
    policy_id="top_heavy_quartile_025_050_100_100",
    method="quartile",
    quartile_multipliers=(0.25, 0.50, 1.00, 1.00),
    complexity_rank=1,
)

CONTINUOUS_RANK = RankSizingPolicy(
    policy_id="continuous_rank_floor_025",
    method="continuous",
    quartile_multipliers=(0.25, 0.50, 0.75, 1.00),
    continuous_floor=0.25,
    complexity_rank=2,
)

GRADUAL_DURATION_ADJUSTED = RankSizingPolicy(
    policy_id="gradual_quartile_duration_adjusted",
    method="quartile",
    quartile_multipliers=(0.25, 0.50, 0.75, 1.00),
    duration_factors=((5, 1.00), (10, 1.00), (21, 0.75), (45, 0.50)),
    complexity_rank=3,
)

PRESPECIFIED_POLICIES = (
    EQUAL_RISK_CONTROL,
    GRADUAL_QUARTILE,
    MODERATE_QUARTILE,
    TOP_HEAVY_QUARTILE,
    CONTINUOUS_RANK,
    GRADUAL_DURATION_ADJUSTED,
)


def _number(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None

    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None

    if parsed != parsed or parsed in {float("inf"), float("-inf")}:
        return None

    return parsed


def rank_signal(trade: Mapping[str, Any]) -> float:
    confidence = _number(
        trade.get("selected_confidence_adjusted_expectancy_score")
    )

    if confidence is not None:
        return confidence

    return _number(trade.get("selected_expectancy_score")) or 0.0


def priority_tuple(trade: Mapping[str, Any]) -> tuple[Any, ...]:
    confidence = rank_signal(trade)
    raw_score = _number(trade.get("selected_expectancy_score")) or 0.0
    sample_count = int(
        _number(trade.get("selected_expectancy_sample_count")) or 0
    )
    holding_period = int(trade.get("holding_period_days") or 0)

    return (
        confidence,
        raw_score,
        sample_count,
        -holding_period,
        str(trade.get("symbol") or ""),
        str(trade.get("trade_id") or ""),
    )


def quartile_from_percentile(percentile: float) -> int:
    if percentile <= 0.25:
        return 1

    if percentile <= 0.50:
        return 2

    if percentile <= 0.75:
        return 3

    return 4


def duration_factor(
    holding_period_days: int,
    policy: RankSizingPolicy,
) -> float:
    if not policy.duration_factors:
        return 1.0

    for horizon, factor in policy.duration_factors:
        if holding_period_days <= horizon:
            return factor

    return policy.duration_factors[-1][1]


def multiplier_for_rank(
    *,
    percentile: float,
    quartile: int,
    holding_period_days: int,
    policy: RankSizingPolicy,
) -> float:
    policy.validate()

    if policy.method == "continuous":
        floor = float(policy.continuous_floor or 0.25)
        rank_component = floor + (1.0 - floor) * percentile
    else:
        rank_component = policy.quartile_multipliers[quartile - 1]

    multiplier = rank_component * duration_factor(
        holding_period_days,
        policy,
    )
    return max(0.000001, min(1.0, multiplier))


def apply_rank_weighted_sizing(
    trades: Sequence[Mapping[str, Any]],
    *,
    policy: RankSizingPolicy,
) -> list[dict[str, Any]]:
    policy.validate()
    grouped: defaultdict[date, list[dict[str, Any]]] = defaultdict(list)

    for original in trades:
        trade = dict(original)
        entry_date = trade.get("entry_date")

        if not isinstance(entry_date, date):
            raise ValueError("trade entry_date must be a date")

        grouped[entry_date].append(trade)

    output: list[dict[str, Any]] = []

    for entry_date in sorted(grouped):
        ranked = sorted(
            grouped[entry_date],
            key=priority_tuple,
            reverse=True,
        )
        count = len(ranked)

        for index, trade in enumerate(ranked):
            percentile = 1.0 if count == 1 else 1.0 - index / (count - 1)
            quartile = quartile_from_percentile(percentile)
            holding = int(trade.get("holding_period_days") or 0)
            multiplier = multiplier_for_rank(
                percentile=percentile,
                quartile=quartile,
                holding_period_days=holding,
                policy=policy,
            )
            enriched = dict(trade)
            enriched.update(
                {
                    "rank_sizing_policy_id": policy.policy_id,
                    "rank_signal": rank_signal(trade),
                    "rank_position_within_entry_date": index + 1,
                    "rank_candidate_count_on_entry_date": count,
                    "rank_percentile": percentile,
                    "rank_quartile": quartile,
                    "rank_component_multiplier": (
                        policy.quartile_multipliers[quartile - 1]
                        if policy.method == "quartile"
                        else float(policy.continuous_floor or 0.25)
                        + (1.0 - float(policy.continuous_floor or 0.25))
                        * percentile
                    ),
                    "duration_multiplier": duration_factor(holding, policy),
                    "risk_multiplier": multiplier,
                }
            )
            output.append(enriched)

    return output


def policy_payload(policy: RankSizingPolicy) -> dict[str, Any]:
    policy.validate()
    return {
        "schema_version": SCHEMA_VERSION,
        "policy": asdict(policy),
        "rank_basis": (
            "selected_confidence_adjusted_expectancy_score_then_raw_score_"
            "then_sample_count_then_shorter_holding_period"
        ),
        "current_realized_outcome_used": False,
        "monotonic": True,
    }


def policy_sha256(policy: RankSizingPolicy) -> str:
    encoded = json.dumps(
        policy_payload(policy),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
