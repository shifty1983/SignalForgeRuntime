from __future__ import annotations

from datetime import datetime, timezone

from signalforge.decision_architecture.adapters.state import AlignmentStateAdapter
from signalforge.decision_architecture.contracts import DecisionContext


def test_current_shadow_uses_existing_adapter_path_with_same_sources():
    regime = {"regime": "x"}
    asset = {"asset": "y"}
    options = {"options": "z"}
    calls = []
    expected = {"artifact_type": "alignment", "value": 123}

    def fake_aligner(*, regime_source, asset_behavior_source, options_behavior_source):
        calls.append((regime_source, asset_behavior_source, options_behavior_source))
        return expected

    context = DecisionContext(
        as_of=datetime(2026, 7, 10, tzinfo=timezone.utc),
        symbol="SPY",
        decision_id="state-shadow-helper-test",
        feature_snapshot={
            "regime_source": regime,
            "asset_behavior_source": asset,
            "options_behavior_source": options,
        },
    )
    result = AlignmentStateAdapter(aligner=fake_aligner).build_alignment_artifact(context)

    assert result is expected
    assert calls == [(regime, asset, options)]
