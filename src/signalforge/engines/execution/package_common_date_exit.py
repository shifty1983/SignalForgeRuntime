"""Deterministic package-level common-date scheduled-close policy helpers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "signalforge_package_common_date_exit.v1"
POLICY_ID = "scheduled_close_common_date.planning_25pct_fees.v1"
MAX_FORWARD_CALENDAR_DAYS = 10


def parse_date(value: Any) -> date | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def normalize_expirations(legs: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    values = sorted({str(leg.get("expiration") or "").strip()[:10] for leg in legs if str(leg.get("expiration") or "").strip()})
    return tuple(values)


def is_same_expiration(legs: Sequence[Mapping[str, Any]]) -> bool:
    return len(normalize_expirations(legs)) == 1


@dataclass(frozen=True)
class PackageExitSelection:
    quote_date: str
    source_layer_id: str
    days_from_target: int
    target_exact: bool

    def validate(
        self,
        *,
        target_date: str,
        earliest_expiration: str,
        maximum_forward_days: int = MAX_FORWARD_CALENDAR_DAYS,
    ) -> None:
        target = parse_date(target_date)
        quoted = parse_date(self.quote_date)
        expiration = parse_date(earliest_expiration)
        if target is None or quoted is None or expiration is None:
            raise ValueError("target, quote, and expiration dates are required")
        delta = (quoted - target).days
        if delta != self.days_from_target:
            raise ValueError("days_from_target mismatch")
        if delta < 0 or delta > maximum_forward_days:
            raise ValueError("quote date outside target-through-forward window")
        if quoted > expiration:
            raise ValueError("quote date after earliest expiration")
        if self.target_exact != (delta == 0):
            raise ValueError("target_exact mismatch")
        if not self.source_layer_id:
            raise ValueError("source_layer_id required")


def select_target_through_forward_common_date(
    rows: Iterable[Mapping[str, Any]],
    *,
    target_date: str,
    earliest_expiration: str,
    maximum_forward_days: int = MAX_FORWARD_CALENDAR_DAYS,
) -> PackageExitSelection | None:
    """Choose exact target, otherwise earliest common package date after target.

    Prior dates are deliberately prohibited by the lifecycle contract.
    """
    target = parse_date(target_date)
    expiration = parse_date(earliest_expiration)
    if target is None or expiration is None:
        return None
    candidates: list[PackageExitSelection] = []
    for row in rows:
        qdate = str(row.get("common_quote_date") or row.get("quote_date") or "").strip()[:10]
        quoted = parse_date(qdate)
        layer = str(row.get("source_layer_id") or row.get("layer_id") or "").strip()
        if quoted is None or not layer:
            continue
        delta = (quoted - target).days
        if delta < 0 or delta > maximum_forward_days or quoted > expiration:
            continue
        candidate = PackageExitSelection(qdate, layer, delta, delta == 0)
        candidate.validate(
            target_date=target_date,
            earliest_expiration=earliest_expiration,
            maximum_forward_days=maximum_forward_days,
        )
        candidates.append(candidate)
    if not candidates:
        return None
    return min(candidates, key=lambda item: (item.days_from_target, item.source_layer_id))
