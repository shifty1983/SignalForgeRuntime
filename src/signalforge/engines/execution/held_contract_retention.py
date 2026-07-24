"""Held-contract quote-retention helpers.

This module owns deterministic selection of a common executable quote date for
an already-open multi-leg position.  It does not discover artifacts or mutate
canonical data.  Historical adapters may use it to construct a shadow overlay
from retained upstream quotes that were filtered out of an entry-eligibility
execution-feature dataset.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "signalforge_held_contract_retention.v1"


@dataclass(frozen=True)
class CommonDateCandidate:
    layer_id: str
    quote_date: str
    forward_days: int
    target_exact: bool

    def validate(self, *, target_date: str, maximum_forward_days: int) -> None:
        target = parse_date(target_date)
        quoted = parse_date(self.quote_date)
        if target is None or quoted is None:
            raise ValueError("target_date and quote_date must be ISO dates")
        expected = (quoted - target).days
        if expected != self.forward_days:
            raise ValueError("forward_days does not match quote_date minus target_date")
        if expected < 0 or expected > maximum_forward_days:
            raise ValueError("candidate is outside the allowed target-forward window")
        if self.target_exact != (expected == 0):
            raise ValueError("target_exact is inconsistent with forward_days")


def parse_date(value: Any) -> date | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def date_text(value: date | None) -> str:
    return value.isoformat() if value else ""


def as_int(value: Any) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or not number.is_integer():
        return None
    return int(number)


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"true", "1", "yes"}


def normalize_option_symbol(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().upper())


def normalize_right(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"c", "call", "optionright.call", "0"} or text.endswith(".call"):
        return "call"
    if text in {"p", "put", "optionright.put", "1"} or text.endswith(".put"):
        return "put"
    return text


def normalize_strike(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError):
        return text
    if not number.is_finite():
        return text
    if number.is_zero():
        return "0"
    rendered = format(number.normalize(), "f")
    return rendered.rstrip("0").rstrip(".") if "." in rendered else rendered


def contract_key(symbol: Any, expiration: Any, strike: Any, right: Any) -> str:
    return "|".join(
        [
            str(symbol or "").strip().upper(),
            str(expiration or "").strip()[:10],
            normalize_strike(strike),
            normalize_right(right),
        ]
    )


def candidate_from_common_date_row(
    row: Mapping[str, Any],
    *,
    target_date: str,
    maximum_forward_days: int,
) -> CommonDateCandidate | None:
    """Convert one layer-specific continuity row to a strict candidate.

    Only exact target quotes or the first common quote after target through the
    current forward-search limit are accepted.  Pre-target quotes and bounded
    extension dates are deliberately excluded.
    """

    target = parse_date(target_date)
    if target is None:
        return None
    layer_id = str(row.get("layer_id") or "").strip()
    if not layer_id:
        return None

    if as_bool(row.get("target_common_complete")):
        candidate = CommonDateCandidate(
            layer_id=layer_id,
            quote_date=target.isoformat(),
            forward_days=0,
            target_exact=True,
        )
        candidate.validate(target_date=target_date, maximum_forward_days=maximum_forward_days)
        return candidate

    forward_days = as_int(row.get("nearest_complete_after_days"))
    quote_date = str(row.get("nearest_complete_after") or "").strip()[:10]
    if forward_days is None or not quote_date:
        return None
    if forward_days < 0 or forward_days > maximum_forward_days:
        return None
    quoted = parse_date(quote_date)
    if quoted is None or (quoted - target).days != forward_days:
        return None
    candidate = CommonDateCandidate(
        layer_id=layer_id,
        quote_date=quote_date,
        forward_days=forward_days,
        target_exact=forward_days == 0,
    )
    candidate.validate(target_date=target_date, maximum_forward_days=maximum_forward_days)
    return candidate


def choose_preferred_candidate(
    candidates: Iterable[CommonDateCandidate],
    *,
    layer_order: Mapping[str, int] | None = None,
) -> CommonDateCandidate | None:
    order = layer_order or {}
    values = list(candidates)
    if not values:
        return None
    return min(
        values,
        key=lambda item: (
            item.forward_days,
            order.get(item.layer_id, 1_000_000),
            item.layer_id,
        ),
    )


def validate_common_date_against_legs(
    *,
    quote_date: str,
    target_date: str,
    expirations: Sequence[Any],
    maximum_forward_days: int,
) -> bool:
    quoted = parse_date(quote_date)
    target = parse_date(target_date)
    if quoted is None or target is None:
        return False
    forward_days = (quoted - target).days
    if forward_days < 0 or forward_days > maximum_forward_days:
        return False
    parsed_expirations = [parse_date(value) for value in expirations]
    parsed_expirations = [value for value in parsed_expirations if value is not None]
    if parsed_expirations and quoted > min(parsed_expirations):
        return False
    return True


def dte(expiration: Any, quote_date: Any) -> int | None:
    exp = parse_date(expiration)
    quoted = parse_date(quote_date)
    if exp is None or quoted is None:
        return None
    return (exp - quoted).days
