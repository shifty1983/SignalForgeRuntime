from __future__ import annotations

from signalforge.engines.strategy_selection.term_structure_candidate_augmentation import (
    _resolved_asset_behavior_state,
)


def test_resolves_nested_asset_behavior_state() -> None:
    row = {
        "asset_behavior": {
            "source_date": "2025-01-02",
            "source_state": "available",
            "state": "constructive",
        },
    }

    assert (
        _resolved_asset_behavior_state(row)
        == "constructive"
    )


def test_prefers_flat_asset_behavior_state() -> None:
    row = {
        "asset_behavior_state": "defensive",
        "asset_behavior": {
            "state": "constructive",
        },
    }

    assert (
        _resolved_asset_behavior_state(row)
        == "defensive"
    )


def test_returns_empty_for_missing_payload() -> None:
    assert _resolved_asset_behavior_state({}) == ""


def test_tolerates_non_mapping_payload() -> None:
    row = {
        "asset_behavior": "constructive",
    }

    assert _resolved_asset_behavior_state(row) == ""
