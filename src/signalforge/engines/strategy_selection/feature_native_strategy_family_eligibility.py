from __future__ import annotations

# _FEATURE_NATIVE_STRATEGY_FAMILY_ELIGIBILITY_V1

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from signalforge.engines.strategy_selection.feature_native_strategy_maps import (
    FAMILY_ORDER,
    MAP_STATUS_ORDER,
)


FEATURE_NATIVE_FAMILY_ELIGIBILITY_SCHEMA_VERSION = (
    "signalforge_feature_native_strategy_family_eligibility.v1"
)


def build_signalforge_feature_native_strategy_family_eligibility(
    *,
    feature_row: Mapping[str, Any],
    strategy_evaluations: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    by_family: dict[
        str,
        list[Mapping[str, Any]],
    ] = defaultdict(list)

    for evaluation in strategy_evaluations:
        family = str(
            evaluation.get(
                "strategy_family"
            )
            or ""
        ).strip()

        if family:
            by_family[family].append(
                evaluation
            )

    family_items: list[dict[str, Any]] = []
    feasible_family_scores: dict[
        str,
        float,
    ] = {}

    for family in FAMILY_ORDER:
        evaluations = by_family.get(
            family,
            [],
        )
        feasible = [
            evaluation
            for evaluation in evaluations
            if evaluation.get(
                "is_trainable_candidate"
            )
        ]
        scores = [
            float(
                evaluation.get(
                    "economic_map_score"
                )
                or 0.0
            )
            for evaluation in feasible
        ]
        maximum_score = (
            max(scores)
            if scores
            else None
        )

        if maximum_score is not None:
            feasible_family_scores[
                family
            ] = maximum_score

        family_items.append(
            {
                "strategy_family": family,
                "strategy_count": len(
                    evaluations
                ),
                "feasible_strategy_count": len(
                    feasible
                ),
                "maximum_strategy_score": (
                    maximum_score
                ),
                "average_feasible_strategy_score": (
                    sum(scores) / len(scores)
                    if scores
                    else None
                ),
                "member_strategies": [
                    {
                        "strategy": item.get(
                            "strategy"
                        ),
                        "strategy_map_status": (
                            item.get(
                                "strategy_map_status"
                            )
                        ),
                        "economic_map_score": (
                            item.get(
                                "economic_map_score"
                            )
                        ),
                        "execution_feasible": (
                            item.get(
                                "is_trainable_candidate"
                            )
                        ),
                    }
                    for item in sorted(
                        evaluations,
                        key=lambda value: (
                            MAP_STATUS_ORDER.get(
                                str(
                                    value.get(
                                        "strategy_map_status"
                                    )
                                ),
                                99,
                            ),
                            -float(
                                value.get(
                                    "economic_map_score"
                                )
                                or 0.0
                            ),
                            str(
                                value.get(
                                    "strategy"
                                )
                            ),
                        ),
                    )
                ],
            }
        )

    best_family_score = (
        max(
            feasible_family_scores.values()
        )
        if feasible_family_scores
        else None
    )

    for item in family_items:
        score = item[
            "maximum_strategy_score"
        ]

        if score is None:
            status = "blocked"
        elif (
            best_family_score is not None
            and best_family_score >= 2.0
            and score >= (
                best_family_score - 0.25
            )
        ):
            status = "favored"
        elif score >= 0.0:
            status = "allowed"
        else:
            status = "discouraged"

        item[
            "strategy_family_status"
        ] = status

    statuses = {
        item["strategy_family"]: item[
            "strategy_family_status"
        ]
        for item in family_items
    }

    favored = [
        family
        for family, status
        in statuses.items()
        if status == "favored"
    ]
    allowed = [
        family
        for family, status
        in statuses.items()
        if status == "allowed"
    ]
    discouraged = [
        family
        for family, status
        in statuses.items()
        if status == "discouraged"
    ]
    blocked = [
        family
        for family, status
        in statuses.items()
        if status == "blocked"
    ]

    ready = bool(
        favored
        or allowed
        or discouraged
    )

    return {
        "artifact_type": (
            "signalforge_feature_native_strategy_family_eligibility"
        ),
        "schema_version": (
            FEATURE_NATIVE_FAMILY_ELIGIBILITY_SCHEMA_VERSION
        ),
        "status": (
            "ready"
            if ready
            else "blocked"
        ),
        "is_ready": ready,
        "defined_risk_required": True,
        "defined_risk_only_is_constraint_not_family": True,
        "favored_strategy_families": (
            favored
        ),
        "allowed_strategy_families": (
            allowed
        ),
        "discouraged_strategy_families": (
            discouraged
        ),
        "blocked_strategy_families": (
            blocked
        ),
        "strategy_family_statuses": (
            statuses
        ),
        "strategy_family_items": (
            family_items
        ),
        "policy": {
            "asset_behavior_role": (
                "thesis_score"
            ),
            "option_behavior_role": (
                "structure_suitability_score"
            ),
            "regime_role": (
                "affirm_or_contradict_context_score"
            ),
            "execution_role": (
                "hard_feasibility_gate"
            ),
            "economic_map_score_is_hard_gate": False,
        },
    }
