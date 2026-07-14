from __future__ import annotations

"""Grouped ranked strategy selection built from the canonical selection helpers.

This module adds no new ranking or eligibility policy. It only groups current
expectancy rows by decision row and calls the existing selection-decision core.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from signalforge.engines.strategy_selection.selection_decision import (
    _is_selectable,
    _rank_tuple,
    _selection_row,
)

CURRENT_DECISION_MODE = "current_decision"
HISTORICAL_REPLAY_MODE = "historical_replay"
SUPPORTED_MODES = (CURRENT_DECISION_MODE, HISTORICAL_REPLAY_MODE)


def _date_text(value: Any) -> str:
    return str(value or "")[:10]


def _group_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    decision_date = _date_text(row.get("decision_date") or row.get("date"))
    symbol = str(row.get("symbol") or "").strip().upper()
    decision_row_id = str(
        row.get("decision_row_id") or f"{decision_date}_{symbol}"
    ).strip()
    return decision_date, symbol, decision_row_id


def build_grouped_ranked_strategy_selection(
    *,
    expectancy_rows: Sequence[Mapping[str, Any]],
    decision_groups: Iterable[Mapping[str, Any]] | None = None,
    minimum_sample_count: int = 20,
    allowed_construction_qualities: Sequence[str] = (),
    mode: str = CURRENT_DECISION_MODE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build one selected/no-trade row per decision group.

    ``decision_groups`` may include decision rows with no generated expectancy
    candidates. Those groups receive an explicit no-trade row rather than
    disappearing from the forward workflow.
    """

    normalized_mode = str(mode or "").strip().lower()
    if normalized_mode not in SUPPORTED_MODES:
        raise ValueError(
            f"Unsupported grouped selection mode: {mode!r}; "
            f"expected one of {SUPPORTED_MODES}"
        )
    if minimum_sample_count < 1:
        raise ValueError("minimum_sample_count must be positive")

    allowed_qualities = tuple(
        str(value)
        for value in allowed_construction_qualities
        if value not in (None, "")
    )

    groups: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in expectancy_rows:
        groups[_group_key(row)].append(row)

    for row in decision_groups or ():
        groups.setdefault(_group_key(row), [])

    output_rows: list[dict[str, Any]] = []
    aggregate_block_counts: Counter[str] = Counter()
    selected_strategy_counts: Counter[str] = Counter()
    selected_count = 0
    no_trade_count = 0

    for key, candidates in sorted(groups.items()):
        selectable: list[Mapping[str, Any]] = []
        rejected_strategy_counts: Counter[str] = Counter()
        rejected_expectancy_counts: Counter[str] = Counter()
        blocked_reason_counts: Counter[str] = Counter()

        for candidate in candidates:
            selectable_state, reasons = _is_selectable(
                candidate,
                minimum_sample_count=minimum_sample_count,
                allowed_construction_qualities=allowed_qualities,
            )
            if selectable_state:
                selectable.append(candidate)
                continue

            rejected_strategy_counts[
                str(candidate.get("strategy") or "missing")
            ] += 1
            rejected_expectancy_counts[
                str(candidate.get("expectancy_state") or "missing")
            ] += 1
            blocked_reason_counts.update(reasons)
            aggregate_block_counts.update(reasons)

        selected = max(selectable, key=_rank_tuple) if selectable else None
        row = _selection_row(
            group_key=key,
            selected=selected,
            candidate_count=len(candidates),
            selectable_count=len(selectable),
            rejected_candidate_count=len(candidates) - len(selectable),
            rejected_strategy_counts=rejected_strategy_counts,
            rejected_expectancy_state_counts=rejected_expectancy_counts,
            blocked_reason_counts=blocked_reason_counts,
            minimum_sample_count=minimum_sample_count,
            allowed_construction_qualities=allowed_qualities,
        )
        row.update(
            {
                "adapter_type": "grouped_ranked_strategy_selection_builder",
                "artifact_type": "signalforge_current_strategy_selection_row"
                if normalized_mode == CURRENT_DECISION_MODE
                else "signalforge_historical_strategy_selection_row",
                "contract": "current_strategy_selection_rows"
                if normalized_mode == CURRENT_DECISION_MODE
                else "historical_strategy_selection_rows",
                "decision_mode": normalized_mode,
                "requires_manual_approval": True,
                "trade_authorization": "not_authorized_by_strategy_selection",
            }
        )
        output_rows.append(row)

        if row.get("selection_state") == "selected":
            selected_count += 1
            selected_strategy_counts[
                str(row.get("selected_strategy") or "missing")
            ] += 1
        else:
            no_trade_count += 1

    blockers: list[str] = []
    if not output_rows:
        blockers.append("no_decision_groups")

    if blockers:
        decision_state = "blocked"
    elif selected_count:
        decision_state = (
            "current_strategy_selection_ready"
            if normalized_mode == CURRENT_DECISION_MODE
            else "historical_strategy_selection_ready"
        )
    else:
        decision_state = "valid_no_trade"

    summary = {
        "adapter_type": "grouped_ranked_strategy_selection_builder",
        "artifact_type": "signalforge_current_strategy_selection_rows"
        if normalized_mode == CURRENT_DECISION_MODE
        else "signalforge_historical_strategy_selection_rows",
        "contract": "current_strategy_selection_rows"
        if normalized_mode == CURRENT_DECISION_MODE
        else "historical_strategy_selection_rows",
        "decision_mode": normalized_mode,
        "decision_state": decision_state,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "input_expectancy_row_count": len(expectancy_rows),
        "decision_group_count": len(groups),
        "output_row_count": len(output_rows),
        "selected_row_count": selected_count,
        "no_trade_row_count": no_trade_count,
        "selected_strategy_counts": dict(sorted(selected_strategy_counts.items())),
        "blocked_reason_counts": dict(sorted(aggregate_block_counts.items())),
        "selection_policy": {
            "minimum_sample_count": minimum_sample_count,
            "allowed_construction_qualities": list(allowed_qualities),
            "ranking_owner": (
                "signalforge.engines.strategy_selection.selection_decision._rank_tuple"
            ),
            "selectability_owner": (
                "signalforge.engines.strategy_selection.selection_decision._is_selectable"
            ),
            "uses_realized_outcome_for_selection": False,
        },
        "requires_manual_approval": True,
        "trade_authorization": "not_authorized_by_strategy_selection",
    }
    return output_rows, summary
