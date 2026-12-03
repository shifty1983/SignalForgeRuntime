from __future__ import annotations

from pathlib import Path
import hashlib
import json
import uuid

import pytest

from tools.workflow.owner_authorization import shared_daily_opportunity_interface_source_qualification_v100 as session


ROOT = session.ROOT
PACKAGE = ROOT / session.PACKAGE
FIXTURES = PACKAGE / "fixtures"


def _fixture(name: str) -> Path:
    root = FIXTURES / f"{name}_{uuid.uuid4().hex[:8]}"
    root.mkdir(parents=True)
    (root / "owner_source_qualification_fixture_v100.json").write_text(
        json.dumps({"artifact_type": "SIGNALFORGE_OWNER_SOURCE_QUALIFICATION_FIXTURE",
                    "fixture_id": root.name, "fixture_only": True}, sort_keys=True), encoding="utf-8")
    return root


def _inputs(values):
    iterator = iter(values)
    return lambda prompt: next(iterator)


def _fixture_evidence():
    return session.evidence(ROOT, require_session_validation=False)


def test_production_evidence_physical_bindings_and_charter_authority():
    ev = session.evidence(ROOT, require_session_validation=False)
    assert ev["manifest"]["release_id"] == session.RELEASE_ID
    assert len(ev["files"]) == 22
    assert ev["manifest_physical_sha256"] == session.MANIFEST_PHYSICAL_SHA256
    assert ev["technical_review_sha256"] == session.REVIEW_SHA256
    assert ev["adoption"]["owner"]["full_identity"] == "Tony Greener"
    assert ev["manifest"]["validation"]["recorded_test_count"] == 6


def test_manifest_alteration_duplicate_json_keys_and_physical_evidence_tamper_fail_closed():
    FIXTURES.mkdir(parents=True, exist_ok=True)
    manifest_path = PACKAGE / session.MANIFEST_REL.name
    envelope = json.loads(manifest_path.read_text(encoding="utf-8"))
    encoded = json.dumps(envelope, sort_keys=True, indent=2).encode("ascii") + b"\n"
    assert hashlib.sha256(manifest_path.read_bytes()).hexdigest() == session.MANIFEST_PHYSICAL_SHA256
    altered = FIXTURES / f"altered_manifest_{uuid.uuid4().hex}.json"
    altered.write_bytes(encoded + b" ")
    try:
        with pytest.raises(session.QualificationBlocked, match="PHYSICAL_HASH_MISMATCH"):
            session._load_manifest_at(altered, expected_physical_sha256=session.MANIFEST_PHYSICAL_SHA256)
    finally:
        altered.unlink(missing_ok=True)
    duplicate_key = FIXTURES / f"duplicate_key_{uuid.uuid4().hex}.json"
    duplicate_key.write_text('{"manifest":{},"manifest":{}}', encoding="ascii")
    try:
        with pytest.raises(session.QualificationBlocked, match="DUPLICATE_JSON_KEY"):
            session._read_json(duplicate_key)
    finally:
        duplicate_key.unlink(missing_ok=True)

    rel = f"artifacts/current_run/582_prepare_shared_daily_opportunity_owner_session_v100/fixtures/source_bytes_{uuid.uuid4().hex}.txt"
    target = ROOT / rel
    target.write_text("original", encoding="ascii")
    expected = {rel: {"sha256": hashlib.sha256(b"original").hexdigest(), "bytes": 8}}
    try:
        assert session._verify_file_entries(ROOT, expected)[rel] == expected[rel]["sha256"]
        target.write_text("altered", encoding="ascii")
        with pytest.raises(session.QualificationBlocked, match="PHYSICAL_HASH_OR_SIZE_MISMATCH"):
            session._verify_file_entries(ROOT, expected)
    finally:
        target.unlink(missing_ok=True)


def test_owner_rejection_is_explicitly_recorded_in_fixture_and_independently_verified():
    root = _fixture("reject")
    ev = _fixture_evidence()
    result = session.record(fixture_root=root, input_fn=_inputs([
        session.EXPECTED_FIXTURE_IDENTITY, "REJECT SOURCE_QUALIFICATION", "Fixture rejection rationale."
    ]), _evidence=ev)
    assert result["status"] == "OWNER_SOURCE_QUALIFICATION_RECORDED_FIXTURE_ONLY"
    verified = session.verify(fixture_root=root, _evidence=ev)
    assert verified["decision"] == "REJECT"
    assert verified["physical_sha256"] == result["physical_sha256"]


def test_approve_fixture_duplicate_invocation_preserves_no_replace_record():
    root = _fixture("approve_duplicate")
    ev = _fixture_evidence()
    values = [session.EXPECTED_FIXTURE_IDENTITY, "APPROVE SOURCE_QUALIFICATION", "Fixture approval rationale."]
    first = session.record(fixture_root=root, input_fn=_inputs(values), _evidence=ev)
    path = Path(first["path"])
    before = path.read_bytes()
    second = session.record(fixture_root=root, input_fn=_inputs([]), _evidence=ev)
    assert second["status"] == "EXISTING_IMMUTABLE_DECISION_PRESERVED"
    assert path.read_bytes() == before
    assert session.verify(fixture_root=root, _evidence=ev)["decision"] == "APPROVE"


@pytest.mark.parametrize("values,error", [
    (["", "APPROVE SOURCE_QUALIFICATION", "why"], "OWNER_IDENTITY_MISMATCH"),
    ([session.EXPECTED_FIXTURE_IDENTITY, "APPROVE", "why"], "OWNER_EXPLICIT_SOURCE_CHOICE_REQUIRED"),
    ([session.EXPECTED_FIXTURE_IDENTITY, "APPROVE SOURCE_QUALIFICATION", ""], "OWNER_RATIONALE_REQUIRED"),
])
def test_incomplete_or_nonexplicit_owner_decision_is_not_published(values, error):
    root = _fixture("incomplete")
    with pytest.raises(session.QualificationBlocked, match=error):
        session.record(fixture_root=root, input_fn=_inputs(values), _evidence=_fixture_evidence())
    assert not (root / "source_qualification_v100.json").exists()
    assert not (root / "source_qualification_v100.json.pending").exists()


def test_conflicting_decision_evidence_and_duplicate_evidence_rows_fail_verification():
    root = _fixture("tamper_decision")
    ev = _fixture_evidence()
    first = session.record(fixture_root=root, input_fn=_inputs([
        session.EXPECTED_FIXTURE_IDENTITY, "APPROVE SOURCE_QUALIFICATION", "Fixture rationale."
    ]), _evidence=ev)
    path = Path(first["path"])
    record = json.loads(path.read_text(encoding="ascii"))
    row = record["scope"]["evidence"][0]
    record["scope"]["evidence"].append(dict(row))
    record["record_sha256"] = session._record_digest(record)
    path.write_bytes(session._serialized(record))
    with pytest.raises(session.QualificationBlocked, match="DECISION_EVIDENCE_BINDING_MISMATCH"):
        session.verify(fixture_root=root, _evidence=ev)


def test_valid_interrupted_pending_publication_recovers_atomically_and_corrupt_pending_blocks():
    root = _fixture("interrupted")
    ev = _fixture_evidence()
    decision = session.build_record(choice="APPROVE", identity=session.EXPECTED_FIXTURE_IDENTITY,
                                    rationale="Owner entered this fixture decision before interruption.",
                                    ev=ev, fixture=True)
    pending = root / "source_qualification_v100.json.pending"
    pending.write_bytes(session._serialized(decision))
    recovered = session.record(fixture_root=root, input_fn=_inputs([]), _evidence=ev)
    assert recovered["status"] == "INTERRUPTED_OWNER_DECISION_RECOVERED"
    assert session.verify(fixture_root=root, _evidence=ev)["decision"] == "APPROVE"

    corrupt_root = _fixture("corrupt_pending")
    (corrupt_root / "source_qualification_v100.json.pending").write_text("{}", encoding="ascii")
    with pytest.raises(session.QualificationBlocked, match="DECISION_TYPE_INVALID|DECISION_CANONICAL_DIGEST_INVALID"):
        session.record(fixture_root=corrupt_root, input_fn=_inputs([]), _evidence=ev)


def test_supplemental_integration_manifest_hash_is_pinned_and_tamper_fails():
    ev = _fixture_evidence()
    rel = "artifacts/current_run/581_historical_forecast_opportunity_common_cohort_v100/result_v100.json"
    assert ev["files"][rel] == "cd9caa1e679e229d5e1547f912923c39c53ecb9e8a64657d2e536c69ddd3282b"
    expected = {rel: {"sha256": ev["files"][rel], "bytes": (ROOT / rel).stat().st_size}}
    assert session._verify_file_entries(ROOT, expected)[rel] == ev["files"][rel]
    expected[rel]["sha256"] = "0" * 64
    with pytest.raises(session.QualificationBlocked, match="PHYSICAL_HASH_OR_SIZE_MISMATCH"):
        session._verify_file_entries(ROOT, expected)
