from __future__ import annotations

from tools.workflow.research_v2.run_bounded_eod_outcome_observation_replay_v100 import (
    _decision_chain_binding_scope,
)


def test_candidate_binding_can_match_verified_physical_chain_hash() -> None:
    assert _decision_chain_binding_scope("a" * 64, "a" * 64, "b" * 64) == (
        "PHYSICAL_COMPRESSED_ARCHIVE"
    )


def test_candidate_binding_can_match_verified_decoded_chain_hash() -> None:
    assert _decision_chain_binding_scope("b" * 64, "a" * 64, "b" * 64) == (
        "DECODED_LOGICAL_STREAM"
    )


def test_candidate_binding_rejects_hash_from_another_artifact() -> None:
    assert _decision_chain_binding_scope("c" * 64, "a" * 64, "b" * 64) == "UNMATCHED"
