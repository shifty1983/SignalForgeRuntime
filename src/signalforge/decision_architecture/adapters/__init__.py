"""Adapters from existing SignalForge engines to the six-layer contracts."""

from .state import AlignmentStateAdapter, StateAdapterInputError

__all__ = ["AlignmentStateAdapter", "StateAdapterInputError"]
