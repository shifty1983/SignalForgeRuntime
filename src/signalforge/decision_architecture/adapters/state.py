from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from signalforge.decision_architecture.contracts import DecisionContext, MarketState
from signalforge.engines.alignment.regime_asset_options_alignment import (
    build_signalforge_regime_asset_options_alignment,
)


class StateAdapterInputError(ValueError):
    """Raised when the caller has not supplied the accepted State-source contract."""


AlignmentBuilder = Callable[..., Mapping[str, Any]]


def _require_mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise StateAdapterInputError(f"{name} must be a mapping")
    return value


def _first_mapping(value: Any) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for item in value:
            if isinstance(item, Mapping):
                return item
    return None


def _symbol_from(item: Mapping[str, Any]) -> str | None:
    for key in ("symbol", "ticker", "underlying_symbol", "asset_symbol"):
        value = item.get(key)
        if value is not None and str(value).strip():
            return str(value).strip().upper()
    return None


def _alignment_items(artifact: Mapping[str, Any]) -> Sequence[Mapping[str, Any]]:
    for key in (
        "regime_asset_options_alignment_items",
        "alignment_items",
        "items",
        "rows",
    ):
        value = artifact.get(key)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            return tuple(item for item in value if isinstance(item, Mapping))
    return ()


def _symbol_alignment_item(
    artifact: Mapping[str, Any],
    symbol: str,
) -> Mapping[str, Any] | None:
    wanted = symbol.strip().upper()
    items = _alignment_items(artifact)
    for item in items:
        if _symbol_from(item) == wanted:
            return item
    return _first_mapping(items)


def _regime_label(
    item: Mapping[str, Any] | None,
    artifact: Mapping[str, Any],
) -> str | None:
    candidates: list[Mapping[str, Any]] = []
    if item is not None:
        candidates.append(item)

    regime_context = artifact.get("regime_context")
    if isinstance(regime_context, Mapping):
        candidates.append(regime_context)

    candidates.append(artifact)

    for mapping in candidates:
        for key in (
            "regime_state",
            "regime",
            "regime_label",
            "macro_regime",
            "macro_regime_label",
            "policy_regime",
            "market_regime",
        ):
            value = mapping.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()
    return None


@dataclass(frozen=True)
class AlignmentStateAdapter:
    """Bind the accepted regime/asset/options alignment engine to StateEngine.

    The adapter intentionally performs no file discovery and no State business logic.

    The caller supplies the same three in-memory source payloads already consumed by
    ``build_signalforge_regime_asset_options_alignment``:

    - ``regime_source``
    - ``asset_behavior_source``
    - ``options_behavior_source``

    They are carried in ``DecisionContext.feature_snapshot``. The existing alignment
    engine remains the authority; the adapter only normalizes its output into
    ``MarketState``.
    """

    aligner: AlignmentBuilder = build_signalforge_regime_asset_options_alignment

    def _sources(
        self,
        context: DecisionContext,
    ) -> tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]]:
        snapshot = _require_mapping(context.feature_snapshot, "context.feature_snapshot")

        missing = [
            key
            for key in (
                "regime_source",
                "asset_behavior_source",
                "options_behavior_source",
            )
            if key not in snapshot
        ]
        if missing:
            raise StateAdapterInputError(
                "State adapter requires pre-resolved in-memory sources: "
                + ", ".join(missing)
            )

        return (
            _require_mapping(snapshot["regime_source"], "regime_source"),
            _require_mapping(snapshot["asset_behavior_source"], "asset_behavior_source"),
            _require_mapping(snapshot["options_behavior_source"], "options_behavior_source"),
        )

    def build_alignment_artifact_from_sources(
        self,
        *,
        regime_source: Mapping[str, Any],
        asset_behavior_source: Mapping[str, Any],
        options_behavior_source: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        """Build the accepted whole-universe State alignment from resolved sources."""
        result = self.aligner(
            regime_source=_require_mapping(regime_source, "regime_source"),
            asset_behavior_source=_require_mapping(
                asset_behavior_source, "asset_behavior_source"
            ),
            options_behavior_source=_require_mapping(
                options_behavior_source, "options_behavior_source"
            ),
        )
        if not isinstance(result, Mapping):
            raise TypeError(
                "build_signalforge_regime_asset_options_alignment must return a mapping"
            )
        return result

    def build_alignment_artifact(self, context: DecisionContext) -> Mapping[str, Any]:
        """Call the existing authoritative alignment engine without normalization."""
        regime_source, asset_behavior_source, options_behavior_source = self._sources(context)
        return self.build_alignment_artifact_from_sources(
            regime_source=regime_source,
            asset_behavior_source=asset_behavior_source,
            options_behavior_source=options_behavior_source,
        )

    def estimate_state(self, context: DecisionContext) -> MarketState:
        """Return a six-layer MarketState while preserving the raw engine artifact."""
        artifact = self.build_alignment_artifact(context)
        symbol_item = _symbol_alignment_item(artifact, context.symbol)

        features: dict[str, Any] = {
            # This exact object is retained for parity and downstream migration.
            "raw_alignment_artifact": artifact,
            "symbol_alignment_item": symbol_item,
        }

        return MarketState(
            as_of=context.as_of,
            symbol=context.symbol,
            regime=_regime_label(symbol_item, artifact),
            features=features,
            confidence=None,
            provenance={
                "adapter": "AlignmentStateAdapter",
                "engine_module": (
                    "signalforge.engines.alignment."
                    "regime_asset_options_alignment"
                ),
                "engine_symbol": "build_signalforge_regime_asset_options_alignment",
                "normalization_only": True,
            },
        )


def raw_alignment_from_state(state: MarketState) -> Mapping[str, Any]:
    """Extract the exact wrapped alignment artifact for parity checks."""
    value = state.features.get("raw_alignment_artifact")
    if not isinstance(value, Mapping):
        raise TypeError("MarketState does not contain a raw alignment artifact")
    return value
