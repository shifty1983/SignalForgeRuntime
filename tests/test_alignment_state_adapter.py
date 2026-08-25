from __future__ import annotations

import inspect
from datetime import datetime, timezone

import pytest

from signalforge.decision_architecture.adapters.state import (
    AlignmentStateAdapter,
    StateAdapterInputError,
    raw_alignment_from_state,
)
from signalforge.decision_architecture.contracts import DecisionContext
from signalforge.engines.alignment.regime_asset_options_alignment import (
    build_signalforge_regime_asset_options_alignment,
)


def _context(**feature_overrides):
    feature_snapshot = {
        "regime_source": {"artifact_type": "regime", "regime_state": "risk_on"},
        "asset_behavior_source": {
            "artifact_type": "asset_behavior",
            "asset_behavior_items": [{"symbol": "SPY"}],
        },
        "options_behavior_source": {
            "artifact_type": "option_behavior",
            "option_behavior_items": [{"symbol": "SPY"}],
        },
    }
    feature_snapshot.update(feature_overrides)
    return DecisionContext(
        as_of=datetime(2026, 7, 10, 20, 0, tzinfo=timezone.utc),
        symbol="SPY",
        decision_id="state-adapter-test",
        feature_snapshot=feature_snapshot,
    )


def test_real_alignment_engine_signature_is_the_current_three_source_contract():
    sig = inspect.signature(build_signalforge_regime_asset_options_alignment)
    required = {
        "regime_source",
        "asset_behavior_source",
        "options_behavior_source",
    }
    assert required.issubset(sig.parameters)


def test_adapter_calls_existing_alignment_engine_once_with_unchanged_sources():
    calls = []

    artifact = {
        "artifact_type": "signalforge_regime_asset_options_alignment",
        "is_ready": True,
        "regime_context": {"regime_state": "risk_on"},
        "regime_asset_options_alignment_items": [
            {
                "symbol": "SPY",
                "regime_state": "risk_on",
                "asset_behavior_state": "constructive",
                "option_behavior_state": "iv_high_liquid",
            }
        ],
    }

    def fake_aligner(*, regime_source, asset_behavior_source, options_behavior_source):
        calls.append(
            {
                "regime_source": regime_source,
                "asset_behavior_source": asset_behavior_source,
                "options_behavior_source": options_behavior_source,
            }
        )
        return artifact

    context = _context()
    adapter = AlignmentStateAdapter(aligner=fake_aligner)

    state = adapter.estimate_state(context)

    assert len(calls) == 1
    assert calls[0]["regime_source"] is context.feature_snapshot["regime_source"]
    assert calls[0]["asset_behavior_source"] is context.feature_snapshot["asset_behavior_source"]
    assert calls[0]["options_behavior_source"] is context.feature_snapshot["options_behavior_source"]

    assert raw_alignment_from_state(state) is artifact
    assert state.regime == "risk_on"
    assert state.features["symbol_alignment_item"]["symbol"] == "SPY"
    assert state.provenance["normalization_only"] is True


def test_direct_engine_result_and_adapter_raw_result_are_exactly_equal():
    context = _context()
    expected = {
        "artifact_type": "alignment",
        "alignment_items": [{"symbol": "SPY", "regime_state": "neutral"}],
    }

    def fake_aligner(**kwargs):
        return expected

    adapter = AlignmentStateAdapter(aligner=fake_aligner)

    direct = fake_aligner(
        regime_source=context.feature_snapshot["regime_source"],
        asset_behavior_source=context.feature_snapshot["asset_behavior_source"],
        options_behavior_source=context.feature_snapshot["options_behavior_source"],
    )
    state = adapter.estimate_state(context)

    assert raw_alignment_from_state(state) == direct


def test_adapter_fails_closed_when_a_required_state_source_is_missing():
    context = _context()
    feature_snapshot = dict(context.feature_snapshot)
    del feature_snapshot["options_behavior_source"]
    context = DecisionContext(
        as_of=context.as_of,
        symbol=context.symbol,
        decision_id=context.decision_id,
        feature_snapshot=feature_snapshot,
    )

    with pytest.raises(StateAdapterInputError, match="options_behavior_source"):
        AlignmentStateAdapter().estimate_state(context)
