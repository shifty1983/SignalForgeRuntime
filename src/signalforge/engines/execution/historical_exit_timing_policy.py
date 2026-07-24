"""Pure policy rules for historical exit timing ablations.

The engine selects one common quote date for an already-open structure. It
never discovers files or mutates artifacts. Backtesting adapters supply the
available common-date candidates and use the selected date to value the
position through the core executable-outcome engine.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import date, datetime
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "signalforge_historical_exit_timing_policy.v1"

CALENDAR_PREVIOUS_SESSION = "calendar_previous_market_session"
PRIOR_3 = "prior_common_close_3_calendar_days"
PRIOR_5 = "prior_common_close_5_calendar_days"
PRIOR_10 = "prior_common_close_10_calendar_days"
FORWARD_15 = "late_common_close_15_calendar_days"
FORWARD_20 = "late_common_close_20_calendar_days"


@dataclass(frozen=True)
class TimingPolicy:
    policy_id: str
    direction: str
    maximum_calendar_days: int
    require_previous_market_session: bool = False

    def contract(self) -> dict[str, Any]:
        return asdict(self)


def default_timing_policies() -> tuple[TimingPolicy, ...]:
    return (
        TimingPolicy(CALENDAR_PREVIOUS_SESSION, "prior", 4, True),
        TimingPolicy(PRIOR_3, "prior", 3),
        TimingPolicy(PRIOR_5, "prior", 5),
        TimingPolicy(PRIOR_10, "prior", 10),
        TimingPolicy(FORWARD_15, "forward", 15),
        TimingPolicy(FORWARD_20, "forward", 20),
    )


def timing_policy_accepts_lifecycle(
    *, category: Any, lifecycle_type: Any, policy: TimingPolicy
) -> bool:
    """Return whether a quarantined lifecycle row belongs in this timing ablation.

    Multi-expiration structures require dedicated state machines and cannot be
    valued by a single common-close timing substitution. Debit/credit
    transitions likewise require a separate economic policy.
    """
    category_text = str(category or "").strip()
    lifecycle_text = str(lifecycle_type or "").strip()
    if lifecycle_text == "multi_expiration":
        return False
    if category_text == "execution_price_kind_policy_required":
        return False
    if policy.direction == "prior":
        return category_text == "same_expiration_quote_cessation_review"
    if policy.direction == "forward":
        return category_text in {
            "late_common_quote_policy_review",
            "bounded_extension_policy_candidate",
        }
    raise ValueError(f"Unsupported timing direction: {policy.direction}")


def parse_date(value: Any) -> date | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def as_int(value: Any) -> int | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not number.is_integer():
        return None
    return int(number)


def as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"true", "1", "yes"}


@dataclass(frozen=True)
class TimingCandidate:
    layer_id: str
    layer_type: str
    quote_date: str
    deviation_days: int


def candidates_from_common_date_row(row: Mapping[str, Any]) -> tuple[TimingCandidate, ...]:
    layer_id = str(row.get("layer_id") or "").strip()
    layer_type = str(row.get("layer_type") or "").strip()
    if not layer_id:
        return ()
    values: list[TimingCandidate] = []
    before_days = as_int(row.get("nearest_complete_before_days"))
    before_date = str(row.get("nearest_complete_before") or "").strip()[:10]
    if before_days is not None and before_days >= 0 and parse_date(before_date):
        values.append(TimingCandidate(layer_id, layer_type, before_date, -before_days))
    if as_bool(row.get("target_common_complete")):
        target = str(row.get("target_exit_date") or "").strip()[:10]
        if parse_date(target):
            values.append(TimingCandidate(layer_id, layer_type, target, 0))
    after_days = as_int(row.get("nearest_complete_after_days"))
    after_date = str(row.get("nearest_complete_after") or "").strip()[:10]
    if after_days is not None and after_days >= 0 and parse_date(after_date):
        values.append(TimingCandidate(layer_id, layer_type, after_date, after_days))
    return tuple(values)


def select_timing_candidate(
    candidates: Iterable[TimingCandidate],
    *,
    policy: TimingPolicy,
    decision_date: Any,
    target_exit_date: Any,
    earliest_expiration: Any,
    previous_market_session: Any = None,
    layer_order: Mapping[str, int] | None = None,
) -> TimingCandidate | None:
    decision = parse_date(decision_date)
    target = parse_date(target_exit_date)
    expiration = parse_date(earliest_expiration)
    previous_session = parse_date(previous_market_session)
    if decision is None or target is None:
        return None
    order = layer_order or {}
    accepted: list[TimingCandidate] = []
    for candidate in candidates:
        quoted = parse_date(candidate.quote_date)
        if quoted is None or quoted <= decision:
            continue
        if expiration is not None and quoted > expiration:
            continue
        expected = (quoted - target).days
        if expected != candidate.deviation_days:
            continue
        if policy.direction == "prior":
            if expected >= 0 or abs(expected) > policy.maximum_calendar_days:
                continue
            if policy.require_previous_market_session:
                if previous_session is None or quoted != previous_session:
                    continue
        elif policy.direction == "forward":
            if expected <= 0 or expected > policy.maximum_calendar_days:
                continue
        else:
            raise ValueError(f"Unsupported timing direction: {policy.direction}")
        accepted.append(candidate)
    if not accepted:
        return None
    return min(
        accepted,
        key=lambda item: (
            abs(item.deviation_days),
            0 if item.layer_type == "execution_feature" else 1,
            order.get(item.layer_id, 1_000_000),
            item.layer_id,
        ),
    )
