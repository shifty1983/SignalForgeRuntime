from __future__ import annotations

from signalforge.engines.strategy_selection.repaired_historical_strategy_candidates_v13_v21 import (
    core_context,
)


def _base_row() -> dict:
    return {
        "symbol": "SPY",
        "date": "2025-01-02",
        "decision_date": "2025-01-02",
        "data_state": "complete",
        "regime": {
            "state": "goldilocks",
        },
        "option_behavior": {
            "state": "iv_high_liquid",
        },
    }


def test_core_context_reads_nested_asset_behavior_state() -> None:
    row = _base_row()

    row["asset_behavior"] = {
        "source_date": "2025-01-02",
        "source_state": "available",
        "state": "constructive",
    }

    context = core_context(row)

    assert context["asset_behavior_state"] == "constructive"


def test_core_context_prefers_flat_asset_behavior_state() -> None:
    row = _base_row()

    row["asset_behavior_state"] = "defensive"

    row["asset_behavior"] = {
        "state": "constructive",
    }

    context = core_context(row)

    assert context["asset_behavior_state"] == "defensive"


def test_core_context_tolerates_non_mapping_asset_behavior() -> None:
    row = _base_row()

    row["asset_behavior"] = "constructive"

    context = core_context(row)

    assert context["asset_behavior_state"] is None
