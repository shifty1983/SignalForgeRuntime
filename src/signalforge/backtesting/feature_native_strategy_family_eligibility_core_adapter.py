from __future__ import annotations

"""Backtesting adapter for the canonical feature-native eligibility core.

No strategy-family decision logic belongs here. The adapter only preserves
identity/provenance and delegates eligibility decisions to the core engine.
"""

from collections.abc import Mapping
from typing import Any

from signalforge.engines.strategy_selection.feature_native_strategy_family_eligibility_core import (
    build_feature_native_strategy_family_eligibility,
)


def enrich_row_with_feature_native_strategy_family_eligibility(
    row: Mapping[str, Any],
    *,
    strict_data_gate: bool = True,
) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        raise TypeError("row must be a Mapping")
    eligibility = build_feature_native_strategy_family_eligibility(
        row,
        strict_data_gate=strict_data_gate,
    )
    enriched = dict(row)
    enriched["strategy_family_eligibility_items"] = eligibility["strategy_family_eligibility_items"]
    enriched["strategy_family_eligibility_core_artifact_version"] = eligibility["artifact_version"]
    enriched["strategy_family_eligibility_data_gate_passed"] = eligibility["data_gate_passed"]
    return enriched


__all__ = ["enrich_row_with_feature_native_strategy_family_eligibility"]
