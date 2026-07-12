"""Compatibility CLI for the core strategy-candidate producer."""

from __future__ import annotations

from signalforge.engines.strategy_selection.strategy_candidate_rows_cli import (
    build_parser,
    main,
)


__all__ = [
    "build_parser",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
