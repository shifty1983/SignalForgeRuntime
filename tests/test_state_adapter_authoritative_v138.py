from __future__ import annotations

from signalforge.decision_architecture.adapters.state import AlignmentStateAdapter


def test_authoritative_source_method_is_raw_engine_passthrough():
    regime = {"artifact_type": "regime"}
    asset = {"artifact_type": "asset"}
    options = {"artifact_type": "options"}
    expected = {"artifact_type": "alignment", "items": [{"symbol": "SPY"}]}
    calls = []

    def fake_aligner(*, regime_source, asset_behavior_source, options_behavior_source):
        calls.append((regime_source, asset_behavior_source, options_behavior_source))
        return expected

    adapter = AlignmentStateAdapter(aligner=fake_aligner)
    result = adapter.build_alignment_artifact_from_sources(
        regime_source=regime,
        asset_behavior_source=asset,
        options_behavior_source=options,
    )

    assert result is expected
    assert calls == [(regime, asset, options)]
