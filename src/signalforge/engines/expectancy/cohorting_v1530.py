from __future__ import annotations

"""Ex-ante geometry cohorting for fresh Expectancy evidence.

Cohort assignment uses only information available at candidate construction
time. Historical realized outcomes are never inputs to cohort identity.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Sequence

from .contracts_v1528 import ExpectancyCohortKey


COHORT_ENGINE_ID = "signalforge_expectancy_geometry_cohort_v1530"
COHORT_ENGINE_VERSION = "1.5.30"


@dataclass(frozen=True)
class GeometryDescriptor:
    family_id: str
    unique_expiration_count: int
    min_dte: int
    max_dte: int
    leg_tokens_fine: Sequence[str]
    leg_tokens_coarse: Sequence[str]
    normalized_spacing_tokens: Sequence[str]
    spot_available: bool


def _dte_bucket(days: int) -> str:
    if days <= 7:
        return "dte_00_07"
    if days <= 14:
        return "dte_08_14"
    if days <= 30:
        return "dte_15_30"
    if days <= 60:
        return "dte_31_60"
    if days <= 90:
        return "dte_61_90"
    if days <= 180:
        return "dte_91_180"
    return "dte_181_plus"


def _dte_bucket_coarse(days: int) -> str:
    if days <= 30:
        return "dte_le_30"
    if days <= 60:
        return "dte_31_60"
    return "dte_gt_60"


def _moneyness_bucket(ratio: float | None) -> str:
    if ratio is None:
        return "mny_unknown"
    if ratio < 0.90:
        return "mny_lt_090"
    if ratio < 0.95:
        return "mny_090_095"
    if ratio < 0.98:
        return "mny_095_098"
    if ratio <= 1.02:
        return "mny_098_102"
    if ratio <= 1.05:
        return "mny_102_105"
    if ratio <= 1.10:
        return "mny_105_110"
    return "mny_gt_110"


def _moneyness_bucket_coarse(ratio: float | None) -> str:
    if ratio is None:
        return "mny_unknown"
    if ratio < 0.97:
        return "mny_below"
    if ratio <= 1.03:
        return "mny_near"
    return "mny_above"


def _spacing_bucket(value: float | None) -> str:
    if value is None:
        return "space_unknown"
    if value <= 0.01:
        return "space_le_1pct"
    if value <= 0.025:
        return "space_1_2p5pct"
    if value <= 0.05:
        return "space_2p5_5pct"
    if value <= 0.10:
        return "space_5_10pct"
    return "space_gt_10pct"


def describe_candidate_geometry(
    candidate: Any,
    *,
    underlying_price: float | None,
) -> GeometryDescriptor:
    entry_date = candidate.as_of.date()
    legs = sorted(
        candidate.legs,
        key=lambda leg: (
            str(leg.expiration),
            float(leg.strike),
            str(leg.option_type),
            str(leg.side),
            int(leg.quantity),
        ),
    )
    if not legs:
        raise ValueError("candidate must have at least one leg")

    fine = []
    coarse = []
    dtes = []
    expirations = set()
    strikes_by_expiry: dict[str, list[float]] = {}

    for leg in legs:
        expiry = date.fromisoformat(str(leg.expiration)[:10])
        dte = (expiry - entry_date).days
        dtes.append(dte)
        expirations.add(expiry.isoformat())
        strikes_by_expiry.setdefault(expiry.isoformat(), []).append(float(leg.strike))

        ratio = (
            float(leg.strike) / float(underlying_price)
            if underlying_price is not None and underlying_price > 0
            else None
        )
        prefix = f"{leg.side[0]}{leg.option_type[0]}q{int(leg.quantity)}"
        fine.append(
            f"{prefix}:{_dte_bucket(dte)}:{_moneyness_bucket(ratio)}"
        )
        coarse.append(
            f"{prefix}:{_dte_bucket_coarse(dte)}:{_moneyness_bucket_coarse(ratio)}"
        )

    spacing = []
    for expiry in sorted(strikes_by_expiry):
        unique = sorted(set(strikes_by_expiry[expiry]))
        if len(unique) <= 1:
            continue
        for a, b in zip(unique, unique[1:]):
            normalized = (
                (b - a) / underlying_price
                if underlying_price is not None and underlying_price > 0
                else None
            )
            spacing.append(_spacing_bucket(normalized))

    return GeometryDescriptor(
        family_id=candidate.family_id,
        unique_expiration_count=len(expirations),
        min_dte=min(dtes),
        max_dte=max(dtes),
        leg_tokens_fine=tuple(fine),
        leg_tokens_coarse=tuple(coarse),
        normalized_spacing_tokens=tuple(spacing),
        spot_available=underlying_price is not None and underlying_price > 0,
    )


def cohort_keys(
    candidate: Any,
    *,
    horizon_days: int,
    underlying_price: float | None,
) -> Mapping[str, ExpectancyCohortKey]:
    descriptor = describe_candidate_geometry(
        candidate,
        underlying_price=underlying_price,
    )

    fine_geometry = "|".join(
        [
            f"expn={descriptor.unique_expiration_count}",
            *descriptor.leg_tokens_fine,
            *descriptor.normalized_spacing_tokens,
        ]
    )
    coarse_geometry = "|".join(
        [
            f"expn={descriptor.unique_expiration_count}",
            *descriptor.leg_tokens_coarse,
        ]
    )

    return {
        "fine_geometry": ExpectancyCohortKey(
            family_id=candidate.family_id,
            horizon_days=horizon_days,
            geometry_signature=fine_geometry,
            conditioning_signature=None,
        ),
        "coarse_geometry": ExpectancyCohortKey(
            family_id=candidate.family_id,
            horizon_days=horizon_days,
            geometry_signature=coarse_geometry,
            conditioning_signature=None,
        ),
        "family_horizon": ExpectancyCohortKey(
            family_id=candidate.family_id,
            horizon_days=horizon_days,
            geometry_signature="family_only",
            conditioning_signature=None,
        ),
    }


def cohort_key_string(key: ExpectancyCohortKey) -> str:
    return (
        f"{key.family_id}|h={key.horizon_days}|g={key.geometry_signature}|"
        f"c={key.conditioning_signature or 'none'}"
    )
