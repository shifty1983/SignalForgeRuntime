"""Isolated acceptance checks for the two narrowly approved source transitions."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v100 as resolver
from tools.workflow.historical_replay import failed_lease_source_compatibility_v100 as gate547


def _map_and_permit():
    mapping = resolver.effective_source_map()
    permit = {
        "lineage_kind": "JUNE27_EXCEPTIONAL_SUCCESSOR",
        "exception_attempt_id": resolver.ORIGINAL_FAILED_ATTEMPT,
        "source_transition_map_sha256": mapping["effective_map_sha256"],
        "successor_candidate_zip_sha256": resolver.SUCCESSOR_CANDIDATE_SHA256,
    }
    return mapping, permit


def test_gate547_amendment_is_exact_and_accepted_verifier_passes():
    record = resolver.verify_gate547_transition()
    assert record["original_sha256"] == gate547.OLD_SHA
    assert record["amended_sha256"] == resolver.sha(gate547.CORE)
    assert record["scope"] == "One transaction-load compatibility guard only; calculations and policy unchanged."
    assert gate547.source_matches(gate547.CORE, gate547.OLD_SHA) is True


def test_gate536_successor_decision_is_accepted_test_evidence_only():
    transition = resolver.verify_gate536_test_transition()
    assert transition["registry_sequence"] == 18
    assert transition["candidate_zip_sha256"] == resolver.GATE536_ZIP_SHA256
    assert transition["historical_pin_sha256"] == resolver.GATE536_TEST_OLD_SHA256
    assert transition["test_source_sha256"] == resolver.GATE536_TEST_NEW_SHA256
    assert transition["scope"] == "accepted qualification-test dependency only; no production authority"


def test_effective_map_preserves_historical_pins_and_only_has_two_scoped_overlays():
    mapping = resolver.effective_source_map()
    changed = [row for row in mapping["effective_entries"]
               if row["effective_sha256"] != row["historical_sha256"]]
    assert len(mapping["historical_source_pins"]) == 60
    assert len(changed) == 2
    assert {row["authority"] for row in changed} == {
        "GATE547_EXACT_STORAGE_AMENDMENT", "GATE536_QUALIFICATION_TEST_DEPENDENCY_ONLY"
    }
    assert mapping["production_authority_granted"] is False
    assert mapping["historical_package_manifest_sha256"] == resolver.GATE536_PACKAGE_SHA256


def test_actual_production_resolver_passes_source_transition_guards_then_fails_closed_on_missing_date_config():
    mapping, permit = _map_and_permit()
    with pytest.raises(RuntimeError, match="QUALIFICATION_EVIDENCE_MISSING") as caught:
        resolver.qualify_successor_date(
            "2023-06-27", successor_lineage=resolver.SUCCESSOR_LINEAGE,
            lease_id="isolated-successor-lease", permit=permit,
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=mapping,
        )
    # The unchanged production resolver got past both source-hash comparisons.
    # Its next, independent blocker is missing date/configuration evidence.
    assert isinstance(caught.value.__cause__, KeyError)
    assert caught.value.__cause__.args == ("forecast_binding",)


def test_original_failed_lease_and_historical_lineage_are_rejected():
    mapping, permit = _map_and_permit()
    with pytest.raises(Exception, match="ORIGINAL_FAILED_LEASE_FORBIDDEN"):
        resolver.qualify_successor_date(
            "2023-06-27", successor_lineage=resolver.SUCCESSOR_LINEAGE,
            lease_id=resolver.ORIGINAL_FAILED_LEASE, permit=permit,
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=mapping,
        )
    with pytest.raises(Exception, match="WRONG_SUCCESSOR_LINEAGE"):
        resolver.qualify_successor_date(
            "2023-06-27", successor_lineage="original-sustain103-lineage",
            lease_id="isolated-successor-lease", permit=permit,
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=mapping,
        )


def test_wrong_date_permit_scope_and_missing_isolation_authority_rejected():
    mapping, permit = _map_and_permit()
    with pytest.raises(Exception, match="DATE_OUTSIDE_EXCEPTIONAL_QUALIFICATION_SCOPE"):
        resolver.qualify_successor_date(
            "2023-06-28", successor_lineage=resolver.SUCCESSOR_LINEAGE,
            lease_id="isolated-successor-lease", permit=permit,
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=mapping,
        )
    with pytest.raises(Exception, match="SUCCESSOR_PERMIT_SOURCE_MAP_BINDING_REQUIRED"):
        resolver.qualify_successor_date(
            "2023-06-27", successor_lineage=resolver.SUCCESSOR_LINEAGE,
            lease_id="isolated-successor-lease", permit={**permit, "source_transition_map_sha256": "0" * 64},
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=mapping,
        )
    with pytest.raises(Exception, match="LIVE_SOURCE_AUTHORITY_NOT_GRANTED"):
        resolver.qualify_successor_date(
            "2023-06-27", successor_lineage=resolver.SUCCESSOR_LINEAGE,
            lease_id="isolated-successor-lease", permit=permit,
            isolation_scope="PRODUCTION", source_map=mapping,
        )


def test_corrupt_or_revoked_transition_evidence_fails_closed():
    with patch.object(resolver, "GATE547_AMENDMENT_SHA256", "0" * 64):
        with pytest.raises(Exception, match="GATE547_AMENDMENT_EVIDENCE_CHANGED"):
            resolver.verify_gate547_transition()
    with patch.object(resolver, "GATE536_OWNER_DECISION_SHA256", "0" * 64):
        with pytest.raises(Exception, match="GATE536_OWNER_DECISION_CHANGED"):
            resolver.verify_gate536_test_transition()
    with patch.object(resolver, "GATE536_REGISTRY_HEAD", "0" * 64):
        with pytest.raises(Exception, match="GATE536_REGISTRY_STATE_CHANGED"):
            resolver.verify_gate536_test_transition()


def test_unlisted_changed_file_and_modified_map_are_rejected():
    mapping, permit = _map_and_permit()
    unrelated = ROOT / "src/signalforge/runtime/storage_governed_extent_writer_v100.py"
    assert resolver._transition_match(unrelated, "0" * 64, mapping) is False
    altered = dict(mapping)
    altered["effective_map_sha256"] = "0" * 64
    with pytest.raises(Exception, match="EFFECTIVE_SOURCE_MAP_CHANGED"):
        resolver.qualify_successor_date(
            "2023-06-27", successor_lineage=resolver.SUCCESSOR_LINEAGE,
            lease_id="isolated-successor-lease", permit=permit,
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=altered,
        )
