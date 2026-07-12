"""Compatibility wrapper for the core strategy-candidate owner."""

from __future__ import annotations

from signalforge.engines.strategy_selection import (
    strategy_candidate_rows as _core,
)


# Re-export all historical public and private helpers so
# existing imports continue to resolve during migration.
for _name in dir(_core):
    if not _name.startswith("__"):
        globals()[_name] = getattr(
            _core,
            _name,
        )


__all__ = getattr(
    _core,
    "__all__",
    [
        _name
        for _name in dir(_core)
        if not _name.startswith("_")
    ],
)


def __getattr__(
    name: str,
):
    return getattr(
        _core,
        name,
    )


def __dir__() -> list[str]:
    return sorted(
        set(
            globals()
        )
        | set(
            dir(
                _core
            )
        )
    )
