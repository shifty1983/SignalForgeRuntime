"""Additive prospective producer timing contracts for Wave 2."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from .evidence import TIMING_CLASSES, predictor_eligible


@dataclass(frozen=True)
class ProducerTiming:
    task_id: str
    producer: str
    event_timestamp: datetime | None
    availability_timestamp: datetime | None
    timing_class: str
    predecessor_availability_timestamps: tuple[datetime, ...] = ()

    def __post_init__(self) -> None:
        if self.timing_class not in TIMING_CLASSES:
            raise ValueError("unsupported timing class")
        for value in (self.event_timestamp, self.availability_timestamp):
            if value is not None and value.tzinfo is None:
                raise ValueError("producer timestamps must be timezone-aware")

    def derived_availability(self) -> datetime | None:
        """Return the required lower bound for producer availability.

        The producer's own availability value is the value being validated and
        must not be included in its lower-bound calculation.
        """
        values = list(self.predecessor_availability_timestamps)
        if self.event_timestamp is not None:
            values.append(self.event_timestamp)
        if not values:
            return None
        return max(value.astimezone(timezone.utc) for value in values)

    def eligible(self, cutoff: datetime) -> bool:
        availability = self.derived_availability()
        return self.timing_class in {"PRE_DECISION", "DECISION_TIME"} and predictor_eligible(self.availability_timestamp, cutoff)


def validate_chain(records: Iterable[ProducerTiming], cutoff: datetime) -> list[str]:
    errors = []
    for record in records:
        if record.availability_timestamp is None:
            errors.append(f"{record.task_id}:missing_availability_timestamp")
        if record.derived_availability() is not None and record.availability_timestamp is not None:
            if record.availability_timestamp < record.derived_availability():
                errors.append(f"{record.task_id}:availability_precedes_required_input")
        if record.eligible(cutoff) and record.event_timestamp is None:
            errors.append(f"{record.task_id}:eligible_without_event_timestamp")
    return errors
