from __future__ import annotations

"""Date-generic surface eligibility binding for historical replay.

This module owns only eligibility/disposition binding.  It does not calculate
valuation, repair values, or alter Construction output.
"""

import math
from typing import Any, Iterable, Mapping

REQUIRED_SURFACE_FIELDS = (
    "scenario_atm_iv",
    "scenario_skew_25delta",
    "scenario_atm_term_slope_per_year",
)
ALIASES = {
    "scenario_atm_iv": ("scenario_atm_iv", "atm_iv_30d"),
    "scenario_skew_25delta": ("scenario_skew_25delta", "skew_25delta"),
    "scenario_atm_term_slope_per_year": (
        "scenario_atm_term_slope_per_year", "atm_term_slope"
    ),
}


def _value(row: Mapping[str, Any], field: str) -> Any:
    for name in ALIASES[field]:
        if name in row and row[name] not in (None, ""):
            return row[name]
    return None


def classify_surface(row: Mapping[str, Any]) -> dict[str, Any]:
    missing: list[str] = []
    invalid: list[str] = []
    normalized: dict[str, float] = {}
    for field in REQUIRED_SURFACE_FIELDS:
        value = _value(row, field)
        if value is None or value == "":
            missing.append(field)
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            invalid.append(field)
            continue
        if not math.isfinite(number):
            invalid.append(field)
            continue
        if field == "scenario_atm_iv" and number <= 0.0:
            invalid.append(field)
            continue
        # Zero is a valid observed skew/term value; only null/non-finite is
        # incomplete for those fields.
        normalized[field] = number
    reasons = [f"MISSING_{x.upper()}" for x in missing] + [f"INVALID_{x.upper()}" for x in invalid]
    return {
        "status": "SURFACE_COMPLETE" if not reasons else "SURFACE_INCOMPLETE_" + "_AND_".join(reasons),
        "surface_complete": not reasons,
        "required_fields": list(REQUIRED_SURFACE_FIELDS),
        "normalized_values": normalized,
        "missing_fields": missing,
        "invalid_fields": invalid,
    }


def classify_construction(
    *, decision_date: str, construction_rows: Iterable[Mapping[str, Any]], surface_rows: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    surfaces = {str(row.get("symbol") or "").strip().upper(): row for row in surface_rows}
    output = []
    for row in construction_rows:
        symbol = str(row.get("symbol") or "").strip().upper()
        surface = surfaces.get(symbol)
        check = classify_surface(surface or {})
        eligible = bool(surface is not None and check["surface_complete"])
        output.append({
            "decision_date": decision_date,
            "symbol": symbol,
            "structure_key": row.get("candidate_key") or row.get("structure_key"),
            "strategy_operator": row.get("operator_id") or row.get("strategy") or row.get("operator"),
            "construction_valid": True,
            "valuation_disposition": "VALUATION_ELIGIBLE" if eligible else "VALID_CONSTRUCTION_BUT_CURRENTLY_NON_VALUATABLE",
            "valuation_eligible": eligible,
            "surface_eligibility_status": check["status"] if surface is not None else "SURFACE_INCOMPLETE_SYMBOL_SURFACE_MISSING",
            "blocking_surface_fields": check["missing_fields"] + check["invalid_fields"] if surface is not None else list(REQUIRED_SURFACE_FIELDS),
            "surface_key": f"{decision_date}|{symbol}",
            "source_structure_provenance": row.get("provenance") or {},
        })
    return output
