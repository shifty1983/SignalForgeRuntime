from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from tools.workflow.historical_replay import sustain103_forecast_binding_qualification_adapter_v100 as adapter
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v100 as transitions


def _isolated_inputs():
    mapping = transitions.effective_source_map()
    permit = {
        "lineage_kind": "JUNE27_EXCEPTIONAL_SUCCESSOR",
        "exception_attempt_id": transitions.ORIGINAL_FAILED_ATTEMPT,
        "source_transition_map_sha256": mapping["effective_map_sha256"],
        "successor_candidate_zip_sha256": transitions.SUCCESSOR_CANDIDATE_SHA256,
    }
    return mapping, permit


def test_authoritative_forecast_binding_is_already_in_frozen_contract_and_verifies_physical_artifact():
    row, manifest, evidence = adapter.verify_authoritative_forecast_binding()
    assert row["binding"]["forecast_binding"] == "EXACT_ACCEPTED_ARTIFACT_CONSUMPTION_ORACLE"
    assert row["binding"]["forecast_explicit_reuse_marker"] is True
    assert manifest["producer_configuration_binding"] == row["binding"]
    assert evidence["date"] == "2023-06-27"
    assert evidence["forecast_sha256"] == "c486174f0f5a71ec2195a9744d3646dcc343ecbc02491c3afee0e984da9ac0dd"
    assert evidence["producer_engine"] == "CalibratedMultiTargetForecastingEngine"
    assert evidence["producer_version"] == "1.4.8"
    assert evidence["chronology_rule"] == "target_end_strictly_before_decision_as_of"
    assert evidence["row_count"] == 965 and evidence["symbol_count"] == 193


def test_actual_production_qualification_passes_using_frozen_binding_and_complete_certificates_only():
    mapping, permit = _isolated_inputs()
    result = adapter.qualify_successor_date(
        date="2023-06-27", successor_lineage=transitions.SUCCESSOR_LINEAGE,
        lease_id="isolated-successor-lease", permit=permit,
        isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=mapping,
    )
    assert result["decision"] == "READ_ONLY_PRODUCTION_QUALIFICATION_PASSED"
    assert len(result["qualification_payload_hashes"]) == 10
    assert result["qualification_payload_hashes"]["valuation_stage08_12.jsonl"] == "4d34f659109516941322176a0c4ab259f0504fd5f01d9525f9ea7083f3082777"
    assert result["qualification_payload_hashes"]["pareto_dispositions.jsonl"] == "ae870c303cd91004bfaa68ed2fa037dc506c58815ccc0834e4c0d52d7dd8e45d"
    assert result["noncertifying_selection_rows_omitted"] == [{
        "decision_date": "2022-06-27",
        "missing_identity_fields": ["forecast_binding", "forecast_explicit_reuse_marker"],
    }]
    assert result["production_authority_granted"] is False
    assert result["historical_reconstruction_executed"] is False
    assert result["production_state_mutated"] is False


def test_incomplete_candidate_is_never_filled_from_june27_binding():
    row, _, _ = adapter.verify_authoritative_forecast_binding()
    sparse = {"decision_date": "2022-06-27", "binding": {
        key: row["binding"][key] for key in adapter.COARSE_FIELDS
    }}
    retained, omitted = adapter.filter_noncertifying_candidates(row, [sparse])
    assert retained == []
    assert omitted == [{"decision_date": "2022-06-27", "missing_identity_fields": [
        "forecast_binding", "forecast_explicit_reuse_marker", "multiplier_registry_binding"
    ]}]
    assert "forecast_binding" not in sparse["binding"]


def test_no_complete_certificate_remains_a_production_qualifier_blocker():
    row, _, _ = adapter.verify_authoritative_forecast_binding()
    _, omitted = adapter.filter_noncertifying_candidates(row, [{
        "decision_date": "2022-06-27",
        "binding": {key: row["binding"][key] for key in adapter.COARSE_FIELDS},
    }])
    assert len(omitted) == 1
    from tools.workflow.historical_replay import production_configuration_qualification_v100 as production_qualification
    with pytest.raises(Exception, match="UNCOVERED_PRODUCER_CONFIGURATION_REQUIRES_TWO_PASS"):
        production_qualification.resolve(row, [], [])


def test_changed_forecast_hash_or_binding_value_is_rejected():
    row, manifest, _ = adapter.verify_authoritative_forecast_binding()
    bad_row = copy.deepcopy(row)
    bad_row["binding"]["forecast_source_sha256"] = "0" * 64
    with pytest.raises(Exception, match="FORECAST_BINDING_HASH_DISAGREEMENT"):
        adapter._verify_forecast_contract(bad_row, manifest)
    bad_row = copy.deepcopy(row)
    bad_row["binding"]["forecast_binding"] = "INFERRED_FROM_NEARBY_DATE"
    with pytest.raises(Exception, match="FORECAST_BINDING_CONTRACT_INVALID"):
        adapter._verify_forecast_contract(bad_row, manifest)


def test_wrong_manifest_date_and_altered_source_map_are_rejected():
    row, manifest, _ = adapter.verify_authoritative_forecast_binding()
    bad_manifest = copy.deepcopy(manifest)
    bad_manifest["decision_date"] = "2023-06-28"
    with pytest.raises(Exception, match="FORECAST_BINDING_DATE_MISMATCH"):
        adapter._verify_forecast_contract(row, bad_manifest)
    mapping, permit = _isolated_inputs()
    altered = dict(mapping)
    altered["effective_map_sha256"] = "0" * 64
    with pytest.raises(Exception, match="EFFECTIVE_SOURCE_MAP_CHANGED"):
        adapter.qualify_successor_date(
            date="2023-06-27", successor_lineage=transitions.SUCCESSOR_LINEAGE,
            lease_id="isolated-successor-lease", permit=permit,
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=altered,
        )


@pytest.mark.parametrize("kwargs, message", [
    ({"date": "2023-06-28"}, "DATE_OUTSIDE_FORECAST_BINDING_SCOPE"),
    ({"isolation_scope": "PRODUCTION"}, "LIVE_SOURCE_AUTHORITY_NOT_GRANTED"),
    ({"lease_id": transitions.ORIGINAL_FAILED_LEASE}, "ORIGINAL_FAILED_LEASE_FORBIDDEN"),
    ({"successor_lineage": "sustain103"}, "WRONG_SUCCESSOR_LINEAGE"),
])
def test_wrong_date_scope_lease_and_lineage_fail_closed(kwargs, message):
    mapping, permit = _isolated_inputs()
    args = {
        "date": "2023-06-27", "successor_lineage": transitions.SUCCESSOR_LINEAGE,
        "lease_id": "isolated-successor-lease", "permit": permit,
        "isolation_scope": "ISOLATED_QUALIFICATION_ONLY", "source_map": mapping,
    }
    args.update(kwargs)
    with pytest.raises(Exception, match=message):
        adapter.qualify_successor_date(**args)


def test_invalid_permit_binding_is_rejected_before_qualification():
    mapping, permit = _isolated_inputs()
    permit["source_transition_map_sha256"] = "0" * 64
    with pytest.raises(Exception, match="SUCCESSOR_PERMIT_SOURCE_MAP_BINDING_REQUIRED"):
        adapter.qualify_successor_date(
            date="2023-06-27", successor_lineage=transitions.SUCCESSOR_LINEAGE,
            lease_id="isolated-successor-lease", permit=permit,
            isolation_scope="ISOLATED_QUALIFICATION_ONLY", source_map=mapping,
        )
