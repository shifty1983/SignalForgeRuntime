from __future__ import annotations

"""Thin historical/backtesting adapter for the canonical core.

No concrete-strategy eligibility policy belongs in this module.
"""

from collections.abc import Mapping
from typing import Any

from signalforge.engines.strategy_selection.canonical_concrete_strategy_eligibility import (
    build_canonical_concrete_strategy_eligibility,
)


def enrich_row_with_canonical_concrete_strategy_eligibility(
    row: Mapping[str, Any],
    *,
    strict_data_gate: bool = True,
) -> dict[str, Any]:
    if not isinstance(row, Mapping):
        raise TypeError("row must be a Mapping")
    result = build_canonical_concrete_strategy_eligibility(
        row,
        strict_data_gate=strict_data_gate,
    )
    enriched = dict(row)
    enriched["concrete_strategy_eligibility_items"] = result["concrete_strategy_eligibility_items"]
    enriched["strategy_family_eligibility_items"] = result["strategy_family_eligibility_items"]
    enriched["canonical_concrete_strategy_eligibility_version"] = result["artifact_version"]
    enriched["canonical_concrete_strategy_data_gate_passed"] = result["data_gate_passed"]
    return enriched


__all__ = ["enrich_row_with_canonical_concrete_strategy_eligibility"]
