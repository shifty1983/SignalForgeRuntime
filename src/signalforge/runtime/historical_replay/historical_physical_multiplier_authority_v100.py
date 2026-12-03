from __future__ import annotations

"""Fail-closed binding for point-in-time physical option multipliers.

Historical replay must receive an explicit, independently sourced multiplier for
every contract it values.  This module deliberately has no default multiplier
and does not consult prospective broker metadata.
"""

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Iterable


class HistoricalMultiplierAuthorityError(ValueError):
    """Raised when a historical multiplier authority is absent or incomplete."""


@dataclass(frozen=True)
class HistoricalMultiplierAuthority:
    contract_identifier: str
    multiplier: float
    deliverable_semantics: str
    standard_adjusted_classification: str
    authority_source: str
    source_sha256: str
    effective_period: str | None = None


def load_historical_multiplier_authority(
    path: Path | None,
    required_contracts: Iterable[str],
    *,
    allow_missing_contracts: bool = False,
    allow_unexpected_contracts: bool = False,
) -> dict[str, HistoricalMultiplierAuthority]:
    """Load an explicit authority and require exact required-contract coverage.

    A missing path, missing fields, duplicate key, non-positive/non-finite
    multiplier, or incomplete coverage is a hard error.  In particular, this
    function never supplies ``100`` (or any other fallback).
    """

    required = {str(value) for value in required_contracts}
    if not required:
        return {}
    if path is None:
        raise HistoricalMultiplierAuthorityError(
            "historical_multiplier_authority_required"
        )
    if not path.is_file():
        raise HistoricalMultiplierAuthorityError(
            f"historical_multiplier_authority_not_found:{path}"
        )

    resolved: dict[str, HistoricalMultiplierAuthority] = {}
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise HistoricalMultiplierAuthorityError(
                    f"invalid_multiplier_authority_jsonl:{line_number}"
                ) from exc
            identifier = row.get("contract_identifier", row.get("contract_id"))
            if not identifier:
                raise HistoricalMultiplierAuthorityError(
                    f"missing_contract_identifier:{line_number}"
                )
            identifier = str(identifier)
            if identifier in resolved:
                raise HistoricalMultiplierAuthorityError(
                    f"duplicate_multiplier_authority:{identifier}"
                )
            required_fields = (
                "multiplier",
                "deliverable_semantics",
                "standard_adjusted_classification",
                "authority_source",
                "source_sha256",
            )
            missing = [field for field in required_fields if not row.get(field)]
            if missing:
                raise HistoricalMultiplierAuthorityError(
                    f"incomplete_multiplier_authority:{identifier}:{','.join(missing)}"
                )
            try:
                multiplier = float(row["multiplier"])
            except (TypeError, ValueError) as exc:
                raise HistoricalMultiplierAuthorityError(
                    f"invalid_multiplier:{identifier}"
                ) from exc
            if not math.isfinite(multiplier) or multiplier <= 0.0:
                raise HistoricalMultiplierAuthorityError(
                    f"invalid_multiplier:{identifier}"
                )
            resolved[identifier] = HistoricalMultiplierAuthority(
                contract_identifier=identifier,
                multiplier=multiplier,
                deliverable_semantics=str(row["deliverable_semantics"]),
                standard_adjusted_classification=str(
                    row["standard_adjusted_classification"]
                ),
                authority_source=str(row["authority_source"]),
                source_sha256=str(row["source_sha256"]),
                effective_period=(
                    str(row["effective_period"])
                    if row.get("effective_period") is not None
                    else None
                ),
            )

    missing = sorted(required - resolved.keys())
    unexpected = sorted(resolved.keys() - required)
    if missing and not allow_missing_contracts:
        raise HistoricalMultiplierAuthorityError(
            f"historical_multiplier_authority_missing:{len(missing)}"
        )
    if unexpected and not allow_unexpected_contracts:
        raise HistoricalMultiplierAuthorityError(
            f"historical_multiplier_authority_unexpected:{len(unexpected)}"
        )
    return resolved
