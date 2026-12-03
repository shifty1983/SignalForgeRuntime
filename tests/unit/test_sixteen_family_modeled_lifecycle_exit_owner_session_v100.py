import json
import shutil
import uuid
from pathlib import Path

import pytest

from tools.workflow.owner_authorization import sixteen_family_modeled_lifecycle_exit_owner_session_v100 as session


def fixture_root():
    root = session.ROOT / session.PKG / "fixtures" / ("owner_" + uuid.uuid4().hex[:12])
    root.mkdir(parents=True)
    (root / "owner_fixture_marker_v100.json").write_text(
        json.dumps({"fixture_only": True, "path": root.name}), encoding="ascii"
    )
    return root


def answers(values):
    iterator = iter(values)
    return lambda _prompt: next(iterator)


def test_fixture_approvals_are_separate_and_duplicate_invocation_is_immutable():
    root = fixture_root()
    try:
        first = session.record(input_fn=answers([
            "ISOLATED TEST OWNER", "APPROVE POLICY_ACCEPTANCE", "policy reason",
            "ISOLATED TEST OWNER", "APPROVE SOURCE_QUALIFICATION", "source reason",
        ]), fixture_root=root)
        assert [x["status"] for x in first["decisions"]] == [
            "OWNER_DECISION_RECORDED_FIXTURE_ONLY", "OWNER_DECISION_RECORDED_FIXTURE_ONLY"]
        verified = session.verify(root)
        assert verified["policy"]["decision"] == "APPROVE"
        assert verified["source"]["decision"] == "APPROVE"
        again = session.record(input_fn=lambda _: pytest.fail("duplicate invocation prompted"), fixture_root=root)
        assert all(x["status"] == "EXISTING_IMMUTABLE_DECISION_PRESERVED" for x in again["decisions"])
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_rejected_policy_is_persisted_as_rejection_not_approval():
    root = fixture_root()
    try:
        session.record(input_fn=answers([
            "ISOLATED TEST OWNER", "REJECT POLICY_ACCEPTANCE", "reject policy",
            "ISOLATED TEST OWNER", "APPROVE SOURCE_QUALIFICATION", "source reason",
        ]), fixture_root=root)
        assert session.verify(root)["policy"]["decision"] == "REJECT"
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_tampered_evidence_binding_is_rejected():
    ev = session.evidence()
    record = session.build("policy", "APPROVE", "ISOLATED TEST OWNER", "fixture", ev, True)
    record["scope"]["evidence"][0]["sha256"] = "0" * 64
    record["record_sha256"] = session.digest(record)
    with pytest.raises(session.Blocked, match="DECISION_EVIDENCE_BINDING_INVALID"):
        session.validate(record, "policy", ev, True)


def test_incomplete_decision_does_not_publish():
    root = fixture_root()
    try:
        with pytest.raises(session.Blocked, match="OWNER_CHOICE_OR_RATIONALE_REQUIRED"):
            session.record(input_fn=answers(["ISOLATED TEST OWNER", "APPROVE POLICY_ACCEPTANCE", ""]), fixture_root=root)
        assert not (root / "policy_acceptance_v100.json").exists()
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_valid_interrupted_pending_record_is_recovered_without_reprompt():
    root = fixture_root()
    try:
        ev = session.evidence()
        pending = root / "policy_acceptance_v100.json.pending"
        rec = session.build("policy", "REJECT", "ISOLATED TEST OWNER", "fixture rejection", ev, True)
        pending.write_bytes((json.dumps(rec, sort_keys=True, indent=2, ensure_ascii=True) + "\n").encode("ascii"))
        result = session.record(input_fn=answers([
            "ISOLATED TEST OWNER", "APPROVE SOURCE_QUALIFICATION", "source reason",
        ]), fixture_root=root)
        assert result["decisions"][0]["status"] == "INTERRUPTED_DECISION_RECOVERED"
        assert session.verify(root)["policy"]["decision"] == "REJECT"
    finally:
        shutil.rmtree(root, ignore_errors=True)
