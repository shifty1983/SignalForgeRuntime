from __future__ import annotations

from dataclasses import dataclass
from typing import Final

VERSION: Final[str] = "1.5.57a"
LOCKED_BOUNDED_STRUCTURE_POLICY_ID: Final[str] = "first_touch_bounded_exact"
LOCK_SCOPE: Final[str] = "initial_capital_deployable_bounded_same_expiry_path"
SOURCE_CALIBRATION_VERSION: Final[str] = "1.5.56"


@dataclass(frozen=True)
class LockedBoundedStructurePolicy:
    policy_id: str
    scope: str
    selection_semantics: str
    numeric_thresholds: tuple[str, ...]
    source_calibration_version: str
    policy_locked: bool


_LOCK = LockedBoundedStructurePolicy(
    policy_id=LOCKED_BOUNDED_STRUCTURE_POLICY_ID,
    scope=LOCK_SCOPE,
    selection_semantics=(
        "Use exact v1.5.51 Expectancy ordering within symbol x horizon and "
        "choose the first candidate that is executable at quoted touch and "
        "has same-expiry exact bounded economic max loss."
    ),
    numeric_thresholds=(),
    source_calibration_version=SOURCE_CALIBRATION_VERSION,
    policy_locked=True,
)


def locked_bounded_structure_policy() -> LockedBoundedStructurePolicy:
    """Return the frozen bounded structure-selection policy."""
    return _LOCK


def require_locked_bounded_structure_policy(policy_id: str) -> LockedBoundedStructurePolicy:
    """Fail closed if a caller attempts to substitute another bounded policy."""
    if str(policy_id) != LOCKED_BOUNDED_STRUCTURE_POLICY_ID:
        raise ValueError(
            "SignalForge bounded structure policy is locked to "
            f"{LOCKED_BOUNDED_STRUCTURE_POLICY_ID!r}; received {policy_id!r}."
        )
    return _LOCK
