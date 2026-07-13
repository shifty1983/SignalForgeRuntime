"""Backward-compatible CLI adapter to the core execution translation engine."""

from signalforge.engines.execution.translation_rulebook_cli import main


if __name__ == "__main__":
    raise SystemExit(main())
